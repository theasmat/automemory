"""A long task's hidden test: every part's hidden test must pass."""
import os
import subprocess
import sys
from pathlib import Path


def chain(parts):
    here = Path(__file__).resolve().parent
    bad = []
    for part in parts:
        r = subprocess.run([sys.executable, str(here / f"{part}.hidden.py")], capture_output=True, text=True, env=os.environ, timeout=600)
        print(f"{'PASS' if r.returncode == 0 else 'FAIL'}  {part}")
        if r.returncode != 0:
            print(r.stdout[-600:] + r.stderr[-300:])
            bad.append(part)
    sys.exit(1 if bad else 0)
