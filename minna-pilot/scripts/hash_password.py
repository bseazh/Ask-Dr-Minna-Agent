#!/usr/bin/env python3
from __future__ import annotations

import getpass
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.security import hash_password  # noqa: E402


def main() -> None:
    password = getpass.getpass("Admin password: ")
    confirm = getpass.getpass("Confirm password: ")
    if not password or password != confirm:
        raise SystemExit("Passwords are empty or do not match")
    print(hash_password(password))


if __name__ == "__main__":
    main()
