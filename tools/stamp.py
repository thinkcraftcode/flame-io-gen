#!/usr/bin/env python3
"""Stamp the current git describe into compat.BUILD, so the self test always
names the code that is actually loaded. Run before committing."""
import pathlib, re, subprocess

root = pathlib.Path(__file__).resolve().parent.parent
desc = subprocess.run(["git", "describe", "--always", "--dirty"],
                      cwd=root, capture_output=True, text=True).stdout.strip()
date = subprocess.run(["git", "log", "-1", "--format=%cd", "--date=short"],
                      cwd=root, capture_output=True, text=True).stdout.strip()
stamp = f"{desc} ({date})" if date else desc

p = root / "flame_io_gen" / "compat.py"
s = p.read_text()
s = re.sub(r'^BUILD = ".*"', f'BUILD = "{stamp}"', s, count=1, flags=re.M)
p.write_text(s)
print(f"stamped {stamp}")
