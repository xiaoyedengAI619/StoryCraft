#!/usr/bin/env python
"""
Run outline contract regression tests with stable local options.
"""

from __future__ import annotations

import subprocess
import sys


def main() -> int:
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "tests/test_project_outline_contract.py",
        "-q",
        "-p",
        "no:cacheprovider",
    ]
    print("Running:", " ".join(cmd))
    completed = subprocess.run(cmd)
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
