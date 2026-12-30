"""OIDC/SAML identity verification. Every case here asserts a REJECTION or a real signature."""
from __future__ import annotations

import base64
import hashlib
import json
from typing import Any

import pytest

from agentguard.enterprise.errors import (
    CryptoBackendUnavailableError,
    InvalidAudienceError,
    InvalidIssuerError,
    JWKSUnavailableError,
    MalformedTokenError,
    SAMLVerificationUnavailableError,
    SignatureVerificationError,
    TokenExpiredError,
    UnknownSigningKeyError,
    UnsupportedAlgorithmError,
)
from agentguard.enterprise.sso import (
    CryptographyVerifier,
    Identity,
    OIDCVerifier,
    RSAPKCS1Verifier,
    SAMLVerifier,
    urllib_jwks_fetcher,
)

# A 2048-bit RSA keypair generated once for this suite. Test-only; never a real key.
N = int(
    "8814d84afabd50210faae58b95203d6b442f9409fb8d2feffb7d90cdd05d67ffbdfdab56"
    "a95e7084a287d6ca29268c907b654fcb02cc1a27daf9fb48b4436e344bbc253184a968c8"
    "24175608ee927bd45b2379b6aa850d36d6c790fc56e5a9c53402d439a060f7d6a316d768"
    "a5c005c7bc0bc6dbec7d7024e999d776bcd586c21381519015f4080f170e61e27b170e19"
    "2c61345c18bd5a44748dbb52c3255baf9649cd4f6944230c77f85dc8e01c649622aacbbe"
    "56780b91ed4c6d20c06c9412f665d000ba4dd65c63c53e4fc07f15c8627e5c34db144bb5"
    "484857da9ed1d4570e58bcc0a779e5aa1167287e135620ea2ef770be51aed52913c73dc5"
    "c5fbc449",
    16,
)
E = 65537
D = int(
    "83957c6c4c3680e3e72d7e16d195422e95d957d1ab4f239a6f59448aef3f52cfe55c03b0"
    "a1c7730f9dc5b238fb3f8e4e2b3394cb9e21d3ecd3fe433053369cbaaebcf84e00947b80"
    "83fd98b0bc5822aafd91b9209b945a69bb976fa7c133044d6ef489584baf581750ce466e"
    "a74f9d873c5b3ae7efae7fa101cd439e4a0c42e7b77f1e7b96b1d8be4b1cb9dfcd9018c9"
    "04ce1b341d45f4dde34f1aa45e23c77bd93885d279bbac85e90a2e5dad5a8f0d68946b47"
    "4c74e7b3d4ab34488c9c919bc2413fe7e9887f9fd660ab53338d7dbdde210254dffddf22"
    "917a992ff9f00a50a04d25fa143a241d7c3cea9ed0dc0e912a0dce81e54a416635838ec4"
    "556a726d",
    16,
)

KID = "test-key-1"
ISSUER = "https://idp.example.com"
AUDIENCE = "agentguard"
JWKS_URL = "https://idp.example.com/.well-known/jwks.json"
NOW = 1_700_000_000.0


def b64u(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def int_b64u(value: int) -> str:
    return b64u(value.to_bytes((value.bit_length() + 7) // 8, "big"))


def jwks(kid: str = KID, *, n: int = N, e: int = E) -> dict[str, object]:
    return {"keys": [{"kty": "RSA", "kid": kid, "alg": "RS256", "use": "sig",
                      "n": int_b64u(n), "e": int_b64u(e)}]}


def sign(signing_input: bytes, *, d: int = D, n: int = N) -> bytes:
    k = (n.bit_length() + 7) // 8
    der = bytes.fromhex("3031300d060960864801650304020105000420")
    suffix = der + hashlib.sha256(signing_input).digest()
    em = b"\x00\x01" + b"\xff" * (k - len(suffix) - 3) + b"\x00" + suffix
    return pow(int.from_bytes(em, "big"), d, n).to_bytes(k, "big")


def make_token(*, header: dict[str, object] | None = None,
               payload: dict[str, object] | None = None,
               signature: bytes | None = None) -> str:
    hdr = {"alg": "RS256", "kid": KID, "typ": "JWT"}
    hdr.update(header or {})
    body: dict[str, object] = {
        "iss": ISSUER, "aud": AUDIENCE, "sub": "agent-7",
        "exp": NOW + 600, "iat": NOW - 10, "email": "agent7@example.com",
    }
    body.update(payload or {})
    h, p = b64u(json.dumps(hdr).encode()), b64u(json.dumps(body).encode())
    sig = signature if signature is not None else sign(f"{h}.{p}".encode("ascii"))
    return f"{h}.{p}.{b64u(sig)}"


def verifier(*, document: object = None, fetch_error: Exception | None = None,
             **kwargs: object) -> OIDCVerifier:
    calls: list[str] = []

    def fetch(url: str) -> dict[str, object]:
        calls.append(url)
        if fetch_error is not None:
            raise fetch_error
        return document if isinstance(document, dict) else jwks()

    v = OIDCVerifier(
        issuer=ISSUER, audience=AUDIENCE, jwks_url=JWKS_URL,
        fetch_jwks=fetch, now=lambda: NOW, **kwargs,  # type: ignore[arg-type]
    )
    v.fetch_calls = calls  # type: ignore[attr-defined]
    return v


# --- the happy path, so the rejections below mean something -------------------


def test_valid_token_yields_identity() -> None:
    identity = verifier().verify(make_token())
    assert isinstance(identity, Identity)
    assert identity.subject == "agent-7"
    assert identity.issuer == ISSUER
    assert identity.audience == AUDIENCE
    assert identity.method == "oidc"
    assert identity.email == "agent7@example.com"


def test_list_audience_containing_ours_is_accepted() -> None:
    token = make_token(payload={"aud": ["other", AUDIENCE]})
    assert verifier().verify(token).subject == "agent-7"


def test_groups_land_on_the_identity() -> None:
    token = make_token(payload={"groups": ["agent", "auditor"]})
    assert verifier().verify(token).groups == ("agent", "auditor")


# --- required rejections ------------------------------------------------------


def test_expired_token_is_rejected() -> None:
    with pytest.raises(TokenExpiredError):
        verifier().verify(make_token(payload={"exp": NOW - 1}))


def test_wrong_audience_token_is_rejected() -> None:
    with pytest.raises(InvalidAudienceError):
        verifier().verify(make_token(payload={"aud": "someone-else"}))


def test_bad_signature_is_rejected() -> None:
    good = make_token()
    head, payload, sig = good.split(".")
    flipped = bytearray(base64.urlsafe_b64decode(sig + "=" * (-len(sig) % 4)))
    flipped[-1] ^= 0x01
    with pytest.raises(SignatureVerificationError):
        verifier().verify(f"{head}.{payload}.{b64u(bytes(flipped))}")


def test_payload_tampered_under_original_signature_is_rejected() -> None:
    head, payload, sig = make_token().split(".")
    body = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    body["sub"] = "root"
    with pytest.raises(SignatureVerificationError):
        verifier().verify(f"{head}.{b64u(json.dumps(body).encode())}.{sig}")


def test_alg_none_is_rejected() -> None:
    with pytest.raises(UnsupportedAlgorithmError):
        verifier().verify(make_token(header={"alg": "none"}, signature=b"\x00"))


def test_hs256_against_a_jwks_is_rejected() -> None:
    with pytest.raises(UnsupportedAlgorithmError):
        verifier().verify(make_token(header={"alg": "HS256"}))


def test_unknown_kid_is_rejected() -> None:
    with pytest.raises(UnknownSigningKeyError):
        verifier().verify(make_token(header={"kid": "attacker-key"}))


def test_missing_kid_is_rejected() -> None:
    head = b64u(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    payload = b64u(json.dumps({"iss": ISSUER, "aud": AUDIENCE, "sub": "x",
                               "exp": NOW + 60}).encode())
    sig = b64u(sign(f"{head}.{payload}".encode("ascii")))
    with pytest.raises(UnknownSigningKeyError):
        verifier().verify(f"{head}.{payload}.{sig}")


def test_wrong_issuer_is_rejected() -> None:
    with pytest.raises(InvalidIssuerError):
        verifier().verify(make_token(payload={"iss": "https://evil.example.com"}))


def test_missing_exp_is_rejected() -> None:
    head = b64u(json.dumps({"alg": "RS256", "kid": KID}).encode())
    payload = b64u(json.dumps({"iss": ISSUER, "aud": AUDIENCE, "sub": "x"}).encode())
    sig = b64u(sign(f"{head}.{payload}".encode("ascii")))
    with pytest.raises(TokenExpiredError):
        verifier().verify(f"{head}.{payload}.{sig}")


def test_non_numeric_exp_is_rejected() -> None:
    with pytest.raises(TokenExpiredError):
        verifier().verify(make_token(payload={"exp": "soon"}))


def test_nbf_in_the_future_is_rejected() -> None:
    with pytest.raises(TokenExpiredError):
        verifier().verify(make_token(payload={"nbf": NOW + 300}))


def test_missing_sub_is_rejected() -> None:
    with pytest.raises(MalformedTokenError):
        verifier().verify(make_token(payload={"sub": ""}))


@pytest.mark.parametrize("token", ["", "a.b", "a.b.c.d", "not-a-token", "a.b.", "!!.!!.!!"])
def test_malformed_tokens_are_rejected(token: str) -> None:
    with pytest.raises(MalformedTokenError):
        verifier().verify(token)


def test_jwks_unreachable_is_rejected_not_bypassed() -> None:
    v = verifier(fetch_error=JWKSUnavailableError("network down"))
    with pytest.raises(JWKSUnavailableError):
        v.verify(make_token())


def test_failed_jwks_fetch_is_never_cached() -> None:
    state = {"fail": True}

    def fetch(url: str) -> dict[str, object]:
        if state["fail"]:
            raise JWKSUnavailableError("down")
        return jwks()

    v = OIDCVerifier(issuer=ISSUER, audience=AUDIENCE, jwks_url=JWKS_URL,
                     fetch_jwks=fetch, now=lambda: NOW)
    with pytest.raises(JWKSUnavailableError):
        v.verify(make_token())
    state["fail"] = False
    assert v.verify(make_token()).subject == "agent-7"


def test_jwks_without_keys_array_is_rejected() -> None:
    with pytest.raises(JWKSUnavailableError):
        verifier(document={"not_keys": []}).verify(make_token())


def test_jwks_with_no_kid_bearing_keys_is_rejected() -> None:
    document = {"keys": [{"kty": "RSA", "n": int_b64u(N), "e": int_b64u(E)}]}
    with pytest.raises(JWKSUnavailableError):
        verifier(document=document).verify(make_token())


def test_non_rsa_jwk_is_rejected() -> None:
    document = {"keys": [{"kty": "oct", "kid": KID, "k": b64u(b"secret")}]}
    with pytest.raises(SignatureVerificationError):
        verifier(document=document).verify(make_token())


def test_short_modulus_is_rejected() -> None:
    small_n, small_e = (1 << 1023) | 1, 65537
    document = {"keys": [{"kty": "RSA", "kid": KID,
                          "n": int_b64u(small_n), "e": int_b64u(small_e)}]}
    with pytest.raises(SignatureVerificationError, match="bits"):
        verifier(document=document).verify(make_token())


def test_signature_of_wrong_length_is_rejected() -> None:
    head, payload, _ = make_token().split(".")
    with pytest.raises(SignatureVerificationError, match="bytes"):
        verifier().verify(f"{head}.{payload}.{b64u(b'short')}")


def test_rotated_kid_triggers_exactly_one_refetch() -> None:
    v = verifier()
    v.verify(make_token())
    before = len(v.fetch_calls)  # type: ignore[attr-defined]
    with pytest.raises(UnknownSigningKeyError):
        v.verify(make_token(header={"kid": "rotated"}))
    assert len(v.fetch_calls) == before + 1  # type: ignore[attr-defined]


def test_negative_leeway_is_rejected() -> None:
    with pytest.raises(ValueError, match="leeway"):
        OIDCVerifier(issuer=ISSUER, audience=AUDIENCE, jwks_url=JWKS_URL, leeway_seconds=-1.0)


# --- verifier internals -------------------------------------------------------


def test_rsa_verifier_accepts_its_own_signature() -> None:
    jwk: Any = jwks()["keys"][0]  # type: ignore[index]
    data = b"header.payload"
    assert RSAPKCS1Verifier().verify("RS256", data, sign(data), jwk) is True


def test_rsa_verifier_rejects_a_different_message() -> None:
    jwk: Any = jwks()["keys"][0]  # type: ignore[index]
    assert RSAPKCS1Verifier().verify("RS256", b"other", sign(b"data"), jwk) is False


def test_rsa_verifier_refuses_an_algorithm_it_does_not_implement() -> None:
    jwk: Any = jwks()["keys"][0]  # type: ignore[index]
    with pytest.raises(UnsupportedAlgorithmError):
        RSAPKCS1Verifier().verify("ES256", b"x", b"y", jwk)


def test_cryptography_verifier_absence_is_a_typed_error() -> None:
    try:
        import cryptography  # noqa: F401
    except ImportError:
        with pytest.raises(CryptoBackendUnavailableError):
            CryptographyVerifier()
    else:
        pytest.skip("cryptography is installed; the absent-backend path cannot be exercised")


def test_jwks_fetcher_refuses_non_https() -> None:
    for url in ("http://idp.example.com/jwks", "file:///etc/passwd", "ftp://x/y"):
        with pytest.raises(JWKSUnavailableError, match="https"):
            urllib_jwks_fetcher(url)


# --- SAML ---------------------------------------------------------------------

ASSERTION = """<saml:Assertion xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion">
  <saml:Issuer>{issuer}</saml:Issuer>
  <saml:Subject><saml:NameID>agent-7</saml:NameID></saml:Subject>
  <saml:Conditions NotOnOrAfter="2099-01-01T00:00:00Z">
    <saml:AudienceRestriction><saml:Audience>{audience}</saml:Audience></saml:AudienceRestriction>
  </saml:Conditions>
  <saml:AttributeStatement>
    <saml:Attribute Name="groups"><saml:AttributeValue>agent</saml:AttributeValue></saml:Attribute>
  </saml:AttributeStatement>
</saml:Assertion>"""


class _StubDSig:
    """Stands in for a real XML-DSig library; returns the element it deems signed."""

    def __init__(self, signed: str) -> None:
        self._signed = signed

    def verify_signed_assertion(self, document: str) -> str:
        return self._signed


def test_saml_without_a_verifier_refuses_rather_than_trusting() -> None:
    v = SAMLVerifier(issuer=ISSUER, audience=AUDIENCE)
    with pytest.raises(SAMLVerificationUnavailableError):
        v.verify(ASSERTION.format(issuer=ISSUER, audience=AUDIENCE))


def test_saml_with_a_verifier_returns_identity() -> None:
    signed = ASSERTION.format(issuer=ISSUER, audience=AUDIENCE)
    v = SAMLVerifier(issuer=ISSUER, audience=AUDIENCE, signature_verifier=_StubDSig(signed),
                     now=lambda: NOW)
    identity = v.verify(signed)
    assert identity.subject == "agent-7"
    assert identity.method == "saml"
    assert identity.groups == ("agent",)


def test_saml_claims_come_from_the_signed_element_not_the_envelope() -> None:
    signed = ASSERTION.format(issuer=ISSUER, audience=AUDIENCE)
    envelope = ASSERTION.format(issuer=ISSUER, audience=AUDIENCE).replace("agent-7", "root")
    v = SAMLVerifier(issuer=ISSUER, audience=AUDIENCE, signature_verifier=_StubDSig(signed),
                     now=lambda: NOW)
    assert v.verify(envelope).subject == "agent-7"


def test_saml_doctype_is_rejected_before_parsing() -> None:
    poisoned = '<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]>' + ASSERTION.format(
        issuer=ISSUER, audience=AUDIENCE
    )
    v = SAMLVerifier(issuer=ISSUER, audience=AUDIENCE, signature_verifier=_StubDSig(poisoned))
    with pytest.raises(MalformedTokenError, match="DOCTYPE"):
        v.verify(poisoned)


def test_saml_wrong_audience_is_rejected() -> None:
    signed = ASSERTION.format(issuer=ISSUER, audience="other-sp")
    v = SAMLVerifier(issuer=ISSUER, audience=AUDIENCE, signature_verifier=_StubDSig(signed),
                     now=lambda: NOW)
    with pytest.raises(InvalidAudienceError):
        v.verify(signed)


def test_saml_wrong_issuer_is_rejected() -> None:
    signed = ASSERTION.format(issuer="https://evil.example.com", audience=AUDIENCE)
    v = SAMLVerifier(issuer=ISSUER, audience=AUDIENCE, signature_verifier=_StubDSig(signed),
                     now=lambda: NOW)
    with pytest.raises(InvalidIssuerError):
        v.verify(signed)


def test_saml_expired_assertion_is_rejected() -> None:
    signed = ASSERTION.format(issuer=ISSUER, audience=AUDIENCE).replace(
        "2099-01-01T00:00:00Z", "2001-01-01T00:00:00Z"
    )
    v = SAMLVerifier(issuer=ISSUER, audience=AUDIENCE, signature_verifier=_StubDSig(signed),
                     now=lambda: NOW)
    with pytest.raises(TokenExpiredError):
        v.verify(signed)


def test_none_cannot_be_re_enabled_via_allowed_algorithms() -> None:
    """Defense in depth: a caller who explicitly allows "none" still gets nothing.

    The constructor strips it, so a misconfigured deployment cannot turn an
    unsigned token into a trusted identity.
    """
    v = verifier(allowed_algorithms=["RS256", "none"])
    with pytest.raises(UnsupportedAlgorithmError):
        v.verify(make_token(header={"alg": "none"}, signature=b"\x00"))


def test_alg_none_mixed_casing_is_rejected() -> None:
    for spelling in ("None", "NONE", "nOnE"):
        with pytest.raises(UnsupportedAlgorithmError):
            verifier().verify(make_token(header={"alg": spelling}, signature=b"\x00"))


def test_saml_assertion_without_an_expiry_is_rejected() -> None:
    """Matches the OIDC rule: no stated expiry means the credential never expires."""
    signed = ASSERTION.format(issuer=ISSUER, audience=AUDIENCE).replace(
        ' NotOnOrAfter="2099-01-01T00:00:00Z"', ""
    )
    v = SAMLVerifier(issuer=ISSUER, audience=AUDIENCE, signature_verifier=_StubDSig(signed),
                     now=lambda: NOW)
    with pytest.raises(TokenExpiredError, match="NotOnOrAfter"):
        v.verify(signed)
