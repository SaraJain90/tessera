import time
from dataclasses import dataclass

import httpx
import jwt

CERTS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")

# A token naming an unknown key makes us fetch Google's keys again. Without a floor, anyone
# could make every sign-in attempt call Google.
MIN_REFETCH_SECONDS = 300

# WSL and laptop clocks drift after sleep. A minute of slack keeps a fresh token from looking
# issued in the future.
CLOCK_LEEWAY_SECONDS = 60


class InvalidIdToken(Exception):
    pass


@dataclass(frozen=True)
class GoogleIdentity:
    email: str
    hosted_domain: str | None


class GoogleKeys:
    """Google's public signing keys, fetched again when a token names one we haven't seen."""

    def __init__(self, http: httpx.AsyncClient, url: str = CERTS_URL) -> None:
        self._http = http
        self._url = url
        self._keys: dict[str, jwt.PyJWK] = {}
        self._fetched_at = float("-inf")

    async def get(self, kid: str) -> jwt.PyJWK:
        if kid not in self._keys and time.monotonic() - self._fetched_at > MIN_REFETCH_SECONDS:
            response = await self._http.get(self._url)
            response.raise_for_status()
            self._keys = {k.key_id: k for k in jwt.PyJWKSet.from_dict(response.json()).keys}
            self._fetched_at = time.monotonic()
        try:
            return self._keys[kid]
        except KeyError:
            raise InvalidIdToken("unknown signing key") from None


async def verify_id_token(
    token: str, *, keys: GoogleKeys, client_id: str, nonce: str
) -> GoogleIdentity:
    try:
        kid = jwt.get_unverified_header(token).get("kid")
        if not isinstance(kid, str):
            raise InvalidIdToken("no key id")
        claims = jwt.decode(
            token,
            (await keys.get(kid)).key,
            algorithms=["RS256"],
            audience=client_id,
            issuer=GOOGLE_ISSUERS,
            leeway=CLOCK_LEEWAY_SECONDS,
            options={"require": ["iss", "aud", "exp", "iat", "email"]},
        )
    except jwt.PyJWTError as e:
        raise InvalidIdToken(str(e)) from e

    if claims.get("nonce") != nonce:
        raise InvalidIdToken("nonce mismatch")
    if claims.get("email_verified") is not True:
        raise InvalidIdToken("email not verified")
    return GoogleIdentity(email=claims["email"].lower(), hosted_domain=claims.get("hd"))
