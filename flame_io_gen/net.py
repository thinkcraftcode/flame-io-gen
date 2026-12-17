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


def request(url, data=None, headers=None, method=None, timeout=300):
    """urlopen with a working CA bundle. Returns (body_bytes, headers)."""
    req = urllib.request.Request(url, data=data, headers=headers or {},
                                 method=method)
    with urllib.request.urlopen(req, timeout=timeout, context=context()) as r:
        return r.read(), r.headers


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
