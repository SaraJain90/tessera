import time
from collections.abc import AsyncIterator
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from tessera.auth.id_token import GoogleKeys, InvalidIdToken, verify_id_token

CLIENT_ID = "tessera-test.apps.googleusercontent.com"
NONCE = "nonce-from-login"

GOOGLE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
ATTACKER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def jwks(*kids: str) -> dict[str, Any]:
    keys = []
    for kid in kids:
        jwk = RSAAlgorithm.to_jwk(GOOGLE_KEY.public_key(), as_dict=True)
        keys.append({**jwk, "kid": kid, "alg": "RS256", "use": "sig"})
    return {"keys": keys}


def id_token(key: Any = GOOGLE_KEY, kid: str = "k1", **overrides: Any) -> str:
    now = int(time.time())
    claims = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "sub": "1234",
        "email": "Aditi@College.edu",
        "email_verified": True,
        "hd": "college.edu",
        "nonce": NONCE,
        "iat": now,
        "exp": now + 3600,
        **overrides,
    }
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": kid})


class FakeGoogle:
    def __init__(self) -> None:
        self.published = jwks("k1")
        self.fetches = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.fetches += 1
        return httpx.Response(200, json=self.published)


@pytest.fixture
def google() -> FakeGoogle:
    return FakeGoogle()


@pytest.fixture
async def keys(google: FakeGoogle) -> AsyncIterator[GoogleKeys]:
    async with httpx.AsyncClient(transport=httpx.MockTransport(google.handler)) as http:
        yield GoogleKeys(http)


async def verify(token: str, keys: GoogleKeys) -> Any:
    return await verify_id_token(token, keys=keys, client_id=CLIENT_ID, nonce=NONCE)


async def test_google_signed_token_gives_lowercased_email_and_domain(keys: GoogleKeys) -> None:
    identity = await verify(id_token(), keys)
    assert (identity.email, identity.hosted_domain) == ("aditi@college.edu", "college.edu")


async def test_gmail_account_has_no_hosted_domain(keys: GoogleKeys) -> None:
    identity = await verify(id_token(email="zoya.guest@gmail.com", hd=None), keys)
    assert identity.hosted_domain is None


@pytest.mark.parametrize(
    "token",
    [
        pytest.param(lambda: id_token(key=ATTACKER_KEY), id="signed-by-another-key"),
        pytest.param(lambda: id_token(aud="someone-elses-app"), id="wrong-audience"),
        pytest.param(lambda: id_token(iss="https://evil.example"), id="wrong-issuer"),
        pytest.param(lambda: id_token(exp=int(time.time()) - 600), id="expired"),
        pytest.param(lambda: id_token(nonce="replayed"), id="wrong-nonce"),
        pytest.param(lambda: id_token(nonce=None), id="missing-nonce"),
        pytest.param(lambda: id_token(email_verified=False), id="email-not-verified"),
        pytest.param(lambda: id_token(email_verified="true"), id="email-verified-as-string"),
        pytest.param(lambda: id_token(email=None), id="missing-email"),
        pytest.param(lambda: id_token(kid="unknown"), id="unknown-key"),
        pytest.param(
            lambda: jwt.encode({"email": "aditi@college.edu"}, None, algorithm="none"),
            id="unsigned",
        ),
        pytest.param(
            lambda: jwt.encode(
                {"aud": CLIENT_ID},
                "a-secret-the-attacker-chose-32b!",
                algorithm="HS256",
                headers={"kid": "k1"},
            ),
            id="hmac-instead-of-rsa",
        ),
    ],
)
async def test_bad_token_is_rejected(token: Any, keys: GoogleKeys) -> None:
    with pytest.raises(InvalidIdToken):
        await verify(token(), keys)


async def test_rotated_key_is_fetched_once(keys: GoogleKeys, google: FakeGoogle) -> None:
    await verify(id_token(), keys)
    google.published = jwks("k1", "k2")
    keys._fetched_at = float("-inf")
    await verify(id_token(kid="k2"), keys)
    await verify(id_token(kid="k2"), keys)
    assert google.fetches == 2


async def test_unknown_keys_cannot_make_us_call_google_repeatedly(
    keys: GoogleKeys, google: FakeGoogle
) -> None:
    for kid in ("x1", "x2", "x3"):
        with pytest.raises(InvalidIdToken):
            await verify(id_token(kid=kid), keys)
    assert google.fetches == 1
