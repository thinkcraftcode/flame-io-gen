"""HTTP for Flame's bundled Python, which ships without a usable CA bundle.

Flame's interpreter does not consult the macOS keychain, so a plain
urlopen() to any https host fails with:

    SSLCertVerificationError: unable to get local issuer certificate

and on a facility machine behind TLS-inspecting VPN software (GlobalProtect
and friends) the corporate root is in the keychain and in no file Python
looks at. So the bundle is resolved in order, widest trust last:

  1. SSL_CERT_FILE / REQUESTS_CA_BUNDLE, if the artist set one
  2. ca_bundle in our own config
  3. certifi, if Flame's Python happens to have it
  4. /etc/ssl/cert.pem — Apple's system roots
  5. a bundle exported from the macOS keychains, which is the only one that
     carries a corporate root; cached under ~/.config/flame-io-gen

Verification is never disabled. Client plates are leaving the building over
these connections; an unverified link is not a fix.
"""
from __future__ import annotations
import json
import os
import pathlib
import ssl
import subprocess
import urllib.error
import urllib.request

_CACHE_DIR = pathlib.Path.home() / ".config" / "flame-io-gen"
_KEYCHAIN_BUNDLE = _CACHE_DIR / "ca-bundle.pem"

_context: ssl.SSLContext | None = None
_source: str = "not resolved"


def _export_keychain_roots() -> pathlib.Path | None:
    """Dump the macOS trust store to a PEM bundle. This is what picks up a
    corporate root installed by VPN or MDM software."""
    if os.uname().sysname != "Darwin":
        return None
    keychains = ["/System/Library/Keychains/SystemRootCertificates.keychain",
                 "/Library/Keychains/System.keychain"]
    pems: list[str] = []
    for kc in keychains:
        if not os.path.exists(kc):
            continue
        try:
            out = subprocess.run(
                ["/usr/bin/security", "find-certificate", "-a", "-p", kc],
                capture_output=True, text=True, timeout=60)
            if out.returncode == 0 and "BEGIN CERTIFICATE" in out.stdout:
                pems.append(out.stdout)
        except Exception:
            continue
    if not pems:
        return None
    try:
        _CACHE_DIR.mkdir(parents=True, exist_ok=True)
        _KEYCHAIN_BUNDLE.write_text("\n".join(pems))
        return _KEYCHAIN_BUNDLE
    except Exception:
        return None


def _candidates() -> list[tuple[str, str | None]]:
    cands: list[tuple[str, str | None]] = []
    for var in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE"):
        cands.append((f"${var}", os.environ.get(var)))

    try:
        from . import config
    except ImportError:
        try:
            import config
        except ImportError:
            config = None
    if config is not None:
        try:
            cands.append(("config ca_bundle", config.load().get("ca_bundle") or None))
        except Exception:
            pass

    try:
        import certifi
        cands.append(("certifi", certifi.where()))
    except Exception:
        pass

    cands.append(("/etc/ssl/cert.pem", "/etc/ssl/cert.pem"))
    if _KEYCHAIN_BUNDLE.exists():
        cands.append(("cached keychain bundle", str(_KEYCHAIN_BUNDLE)))
    return cands


def context() -> ssl.SSLContext:
    """A verifying SSL context that actually works inside Flame."""
    global _context, _source
    if _context is not None:
        return _context

    for label, path in _candidates():
        if not path or not os.path.isfile(path):
            continue
        try:
            ctx = ssl.create_default_context(cafile=path)
            _context, _source = ctx, f"{label} ({path})"
            return ctx
        except Exception:
            continue

    exported = _export_keychain_roots()
    if exported:
        try:
            ctx = ssl.create_default_context(cafile=str(exported))
            _context, _source = ctx, f"macOS keychain export ({exported})"
            return ctx
        except Exception:
            pass

    _context = ssl.create_default_context()      # last resort: the default
    _source = "python default (likely to fail in Flame)"
    return _context


def ca_source() -> str:
    context()
    return _source


def reset() -> None:
    """Forget the resolved bundle — used after the artist sets one."""
    global _context, _source
    _context, _source = None, "not resolved"


class HTTPError(RuntimeError):
    """An HTTP failure that keeps the service's structured reply.

    Services say precisely what is wrong — which field, and why. Raising only
    a formatted string throws that away and leaves the caller retrying blind.
    """

    def __init__(self, status: int, message: str, body: str):
        super().__init__(f"HTTP {status}: {message}")
        self.status = status
        self.message = message
        self.body = body

    def payload(self) -> dict:
        try:
            parsed = json.loads(self.body)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}

    def field_problems(self) -> dict:
        """{field: [messages]} from the service's own validation errors.

        Every message is kept. Venice reports two problems for one field
        ("must be a positive number", "must not exceed 300 seconds"); keeping
        only the last one hid the message that explained the failure.
        """
        out: dict = {}

        def add(name, message):
            if not name or not message:
                return
            bucket = out.setdefault(str(name), [])
            if message not in bucket:
                bucket.append(str(message))

        data = self.payload()
        for issue in data.get("issues", []) or []:
            if isinstance(issue, dict):
                path = issue.get("path") or []
                add(".".join(str(x) for x in path), issue.get("message", ""))
        details = data.get("details", {})
        if isinstance(details, dict):
            for name, info in details.items():
                if name.startswith("_") or not isinstance(info, dict):
                    continue
                for message in info.get("_errors") or []:
                    add(name, message)
        return out

    def describe(self) -> str:
        """One readable line per field, or the service's own message."""
        problems = self.field_problems()
        if problems:
            return f"HTTP {self.status}: " + "; ".join(
                f"{field}: {' / '.join(msgs)}" for field, msgs in problems.items())
        data = self.payload()
        policy = data.get("provider_content_policy")
        if isinstance(policy, dict) and policy.get("message"):
            return f"HTTP {self.status}: {policy['message']}"
        return f"HTTP {self.status}: {self.message}"


# Every exchange is recorded so a failure can be written to the job log. An
# HTTP error carries the service's own message in its body; without it all you
# get is "HTTP Error 400: Bad Request", which says nothing.
LOG: list[dict] = []
_MAX_LOG = 20


def _record(url, sent, ok, detail):
    LOG.append({"url": url, "request": sent, "ok": ok,
                "response": detail[:4000] if isinstance(detail, str) else detail})
    del LOG[:-_MAX_LOG]


def dump() -> str:
    """The exchanges so far, with keys and inline media stripped."""
    import re
    text = json.dumps(LOG, indent=2, default=str)
    text = re.sub(r'(key=)[^&"\s]+', r'\1<redacted>', text)
    text = re.sub(r'(Bearer )[^"\s]+', r'\1<redacted>', text)
    return re.sub(r'(data:video/[a-z0-9]+;base64,)[A-Za-z0-9+/=]+',
                  r'\1<video bytes omitted>', text)


def _summarise(data):
    if not data:
        return None
    try:
        parsed = json.loads(data)
    except Exception:
        return f"<{len(data)} bytes>"
    if isinstance(parsed, dict):           # keep the shape, drop the payload
        for k, v in list(parsed.items()):
            if isinstance(v, str) and len(v) > 300:
                parsed[k] = f"<{len(v)} chars omitted>"
    return parsed


def request(url, data=None, headers=None, method=None, timeout=300,
            record=True):
    """urlopen with a working CA bundle. Returns (body_bytes, headers).

    record=False skips logging a *successful* exchange — used while polling,
    where hundreds of identical replies would push the request that matters
    out of the log. Failures are always recorded.
    """
    req = urllib.request.Request(url, data=data, headers=headers or {},
                                 method=method)
    sent = _summarise(data)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=context()) as r:
            body = r.read()
            if record:
                _record(url, sent, True, body[:2000].decode("utf-8", "replace"))
            return body, r.headers
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        try:
            msg = json.loads(body)["error"]
            msg = msg.get("message", msg) if isinstance(msg, dict) else msg
        except Exception:
            msg = body[:500] or exc.reason
        _record(url, sent, False, body)
        raise HTTPError(exc.code, str(msg), body) from None
    except Exception as exc:
        _record(url, sent, False, f"{type(exc).__name__}: {exc}")
        raise


def note(label: str, detail) -> None:
    """Put a milestone in the exchange log (e.g. each new polling state)."""
    _record(label, None, True, detail if isinstance(detail, str)
            else json.dumps(detail, default=str))


def explain(exc: Exception) -> str:
    """Turn an SSL failure into something actionable."""
    text = str(exc)
    if "CERTIFICATE_VERIFY_FAILED" not in text:
        return text
    return (f"{text}\n\n"
            f"TLS verification failed. CA bundle in use: {ca_source()}\n"
            "Flame's Python does not read the macOS keychain. If this machine "
            "is behind TLS-inspecting VPN software, its root certificate must "
            "be in the bundle.\n"
            "Fix: export the root to a .pem and set its path as 'ca_bundle' "
            "in ~/.config/flame-io-gen/config.json, or set SSL_CERT_FILE in "
            "Flame's launch environment.")
