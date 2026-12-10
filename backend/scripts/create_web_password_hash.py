"""Generate a PBKDF2 password hash for SNIPER_WEB_PASSWORD_HASH.

Run from backend/: python scripts/create_web_password_hash.py
The plaintext is read without echo and is never written to disk.
"""
from getpass import getpass
from app.browser_auth import hash_password

password = getpass("Command Centre password (14+ characters): ")
confirmation = getpass("Confirm password: ")
if password != confirmation:
    raise SystemExit("Passwords do not match.")
try:
    print("\nSNIPER_WEB_PASSWORD_HASH=" + hash_password(password))
except ValueError as exc:
    raise SystemExit(str(exc))
