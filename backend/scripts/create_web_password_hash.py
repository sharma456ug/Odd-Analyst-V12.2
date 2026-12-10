"""Generate a PBKDF2-SHA256 hash for SNIPER_WEB_PASSWORD_HASH.

Run from backend/: python scripts/create_web_password_hash.py
The plaintext is read without echo and is never written to disk.
"""
import base64
import getpass
import hashlib
import secrets

ROUNDS = 310_000

def encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")

password = getpass.getpass("Command Centre password (14+ characters): ")
confirmation = getpass.getpass("Confirm password: ")
if password != confirmation:
    raise SystemExit("Passwords do not match.")
if len(password) < 14 or len(password) > 1024:
    raise SystemExit("Password must contain 14–1024 characters.")
salt = secrets.token_bytes(16)
digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ROUNDS)
print("\nSNIPER_WEB_PASSWORD_HASH=pbkdf2_sha256$" + str(ROUNDS) + "$" + encode(salt) + "$" + encode(digest))
