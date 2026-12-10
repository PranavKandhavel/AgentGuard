"""JWT access tokens: short-lived, signed passes that say "this is agent X".

A JWT has three parts, separated by dots:  header.payload.signature
  header    {"alg": "HS256", "typ": "JWT"}                (base64, NOT secret)
  payload   {"sub": "demo_agent", "exp": ..., "iat": ...}  (base64, NOT secret)
  signature HMAC-SHA256(header.payload, JWT_SECRET)         (only we can make it)
Anyone can READ a JWT. Only someone with JWT_SECRET can MAKE a valid one,
and changing a single character of the payload breaks the signature.
"""

from datetime import UTC, datetime, timedelta

import jwt

# The ONE algorithm we accept. Passing a fixed list when decoding is what
# stops the famous "alg: none" attack (a token that claims to need no signature).
ALGORITHM = "HS256"

# Short on purpose: a stolen token stops working soon.
TOKEN_LIFETIME = timedelta(minutes=15)


def create_access_token(agent_name: str, secret: str, lifetime: timedelta = TOKEN_LIFETIME) -> str:
    """Return a signed JWT that says "this is agent_name", valid for `lifetime`."""
    now = datetime.now(UTC)
    payload = {
        "sub": agent_name,       # subject: who the token is about
        "iat": now,              # issued at
        "exp": now + lifetime,   # expires at: PyJWT rejects the token after this
    }
    return jwt.encode(payload, secret, algorithm=ALGORITHM)


def read_access_token(token: str, secret: str) -> str | None:
    """Return the agent name inside a valid token, or None if anything is wrong.

    PyJWT checks the signature and the expiry time for us. Any failure
    (expired, tampered, wrong secret, wrong algorithm, garbage) -> None.
    """
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],
            options={"require": ["sub", "iat", "exp"]},
        )
    except jwt.InvalidTokenError:  # parent of ExpiredSignatureError, InvalidSignatureError, ...
        return None
    return payload["sub"]
