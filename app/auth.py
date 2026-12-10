"""API keys: making them, and hashing them for storage.

The plain key is shown to the agent ONCE, at registration. The database only
ever stores its hash, so a leaked database does not leak working keys.
"""

import hashlib
import secrets

# A recognisable prefix: secret scanners (e.g. GitHub's) can spot a leaked
# key by its shape, and humans can tell what kind of secret it is.
API_KEY_PREFIX = "ag_"

# 32 random bytes = 256 bits: far too many possibilities to guess.
API_KEY_RANDOM_BYTES = 32


def generate_api_key() -> str:
    """Return a new random API key, e.g. "ag_Xb3k9...".

    `secrets` uses the operating system's secure random source. Never use the
    `random` module for secrets: its output can be predicted.
    """
    return API_KEY_PREFIX + secrets.token_urlsafe(API_KEY_RANDOM_BYTES)


def hash_api_key(api_key: str) -> str:
    """Return the SHA-256 fingerprint of a key, as 64 hex characters.

    One-way: the hash cannot be turned back into the key. The same key always
    gives the same hash, so we can hash an incoming key and look it up.
    """
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()



def parse_bearer_token(header: str | None) -> str | None:
    if header is None:
        return None

    parts = header.split(" ")

    if len(parts) != 2:
        return None

    if parts[0].lower() != "bearer":
        return None

    if not parts[1]:
        return None

    return parts[1]

