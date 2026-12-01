import base64
import hashlib
import hmac
import struct
import time


def totp_secret(secret_key, user_id):
    key = secret_key if isinstance(secret_key, bytes) else str(secret_key).encode("utf-8")
    digest = hmac.new(key, f"uoms:totp:{user_id}".encode("utf-8"), hashlib.sha256).digest()[:20]
    return base64.b32encode(digest).decode("ascii").rstrip("=")


def matching_totp_counter(secret, code, *, now=None, last_counter=None):
    if not isinstance(code, str) or len(code) != 6 or not code.isdigit():
        return None
    try:
        key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    except (ValueError, TypeError):
        return None

    current_counter = int((time.time() if now is None else now) // 30)
    for counter in (current_counter - 1, current_counter, current_counter + 1):
        if counter < 0 or (last_counter is not None and counter <= last_counter):
            continue
        digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
        offset = digest[-1] & 0x0F
        value = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
        expected = f"{value % 1_000_000:06d}"
        if hmac.compare_digest(expected, code):
            return counter
    return None
