"""Actor identity via OIDC or SAML. An identity that cannot be verified is rejected.

Stdlib only. RS256 is verified by raw modular exponentiation plus a whole-block
compare of the reconstructed EMSA-PKCS1-v1_5 encoding — `CONSTRAINTS.md` bans
`cryptography` from the core, and no path here degrades to "accept anyway".
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import importlib.util
import json
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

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

DEFAULT_ALGORITHMS: tuple[str, ...] = ("RS256", "RS384", "RS512")

_MIN_MODULUS_BITS = 2048

# DigestInfo prefixes (DER, SHA2 family) for EMSA-PKCS1-v1_5.
_DIGEST_INFO: dict[str, tuple[str, bytes]] = {
    "RS256": ("sha256", bytes.fromhex("3031300d060960864801650304020105000420")),
    "RS384": ("sha384", bytes.fromhex("3041300d060960864801650304020205000430")),
    "RS512": ("sha512", bytes.fromhex("3051300d060960864801650304020305000440")),
}


@dataclass(frozen=True)
class Identity:
    """A verified actor. Constructing one outside a passing verify() is a bug."""

    subject: str
    issuer: str
    audience: str
    method: str
    email: str = ""
    expires_at: float = 0.0
    groups: tuple[str, ...] = ()
    claims: Mapping[str, Any] = field(default_factory=dict)


class SignatureVerifier(Protocol):
    def verify(
        self, alg: str, signing_input: bytes, signature: bytes, jwk: Mapping[str, Any]
    ) -> bool: ...


def _b64url_decode(segment: str) -> bytes:
    pad = "=" * (-len(segment) % 4)
    try:
        return base64.urlsafe_b64decode(segment + pad)
    except (binascii.Error, ValueError) as exc:
        raise MalformedTokenError(f"segment is not valid base64url: {exc}") from exc


def _b64url_uint(value: str) -> int:
    raw = _b64url_decode(value)
    if not raw:
        raise MalformedTokenError("JWK integer parameter is empty")
    return int.from_bytes(raw, "big")


class RSAPKCS1Verifier:
    """RS256/384/512 by `pow(sig, e, n)` and a constant-time compare of the whole block.

    Rebuilding the expected encoding and comparing it entire sidesteps the
    padding-parser bugs (Bleichenbacher '06) that come from walking the
    `00 01 FF.. 00` prefix and trusting whatever follows.
    """

    def verify(
        self, alg: str, signing_input: bytes, signature: bytes, jwk: Mapping[str, Any]
    ) -> bool:
        info = _DIGEST_INFO.get(alg)
        if info is None:
            raise UnsupportedAlgorithmError(f"{alg} is not implemented by RSAPKCS1Verifier")
        hash_name, der_prefix = info
        if str(jwk.get("kty", "")) != "RSA":
            raise SignatureVerificationError(f"JWK kty {jwk.get('kty')!r} is not RSA")
        n = _b64url_uint(str(jwk["n"]))
        e = _b64url_uint(str(jwk["e"]))
        modulus_bits = n.bit_length()
        if modulus_bits < _MIN_MODULUS_BITS:
            raise SignatureVerificationError(
                f"RSA modulus is {modulus_bits} bits, below the {_MIN_MODULUS_BITS}-bit floor"
            )
        k = (modulus_bits + 7) // 8
        if len(signature) != k:
            raise SignatureVerificationError(
                f"signature is {len(signature)} bytes, expected {k} for this modulus"
            )
        digest = hashlib.new(hash_name, signing_input).digest()
        suffix = der_prefix + digest
        if k < len(suffix) + 11:
            raise SignatureVerificationError("modulus too small for this digest")
        expected = b"\x00\x01" + b"\xff" * (k - len(suffix) - 3) + b"\x00" + suffix
        actual = pow(int.from_bytes(signature, "big"), e, n).to_bytes(k, "big")
        return hmac.compare_digest(expected, actual)


class CryptographyVerifier:
    """Delegates to `cryptography`. Its absence is a typed error, never a pass."""

    def __init__(self) -> None:
        # find_spec instead of an import: probing by name keeps this constructor
        # free of a module that may not exist, which is the whole point.
        try:
            found = importlib.util.find_spec("cryptography.hazmat.primitives.asymmetric")
        except (ImportError, ValueError):
            found = None
        if found is None:
            raise CryptoBackendUnavailableError(
                "CryptographyVerifier needs the optional `cryptography` package; "
                "install it or use RSAPKCS1Verifier"
            )

    def verify(
        self, alg: str, signing_input: bytes, signature: bytes, jwk: Mapping[str, Any]
    ) -> bool:
        from cryptography.exceptions import (  # type: ignore[import-not-found]
            InvalidSignature,
        )
        from cryptography.hazmat.primitives import hashes  # type: ignore[import-not-found]
        from cryptography.hazmat.primitives.asymmetric import (  # type: ignore[import-not-found]
            padding,
            rsa,
        )

        info = _DIGEST_INFO.get(alg)
        if info is None:
            raise UnsupportedAlgorithmError(f"{alg} is not implemented by CryptographyVerifier")
        hash_name, _ = info
        numbers = rsa.RSAPublicNumbers(_b64url_uint(str(jwk["e"])), _b64url_uint(str(jwk["n"])))
        key = numbers.public_key()
        if key.key_size < _MIN_MODULUS_BITS:
            raise SignatureVerificationError(f"RSA modulus is {key.key_size} bits")
        try:
            algorithm = getattr(hashes, hash_name.upper())()
            key.verify(signature, signing_input, padding.PKCS1v15(), algorithm)
        except InvalidSignature:
            return False
        return True


def urllib_jwks_fetcher(url: str, *, timeout: float = 5.0) -> Mapping[str, Any]:
    """Fetch a JWKS over HTTPS only — urllib would happily open file:// or http://."""
    if not url.startswith("https://"):
        raise JWKSUnavailableError(f"JWKS URL must be https://, got {url!r}")
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            if resp.status != 200:
                raise JWKSUnavailableError(f"JWKS endpoint returned HTTP {resp.status}")
            body = resp.read()
    except urllib.error.URLError as exc:
        raise JWKSUnavailableError(f"JWKS endpoint unreachable: {exc}") from exc
    except OSError as exc:
        raise JWKSUnavailableError(f"JWKS fetch failed: {exc}") from exc
    try:
        parsed = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise JWKSUnavailableError(f"JWKS body is not JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise JWKSUnavailableError("JWKS body is not a JSON object")
    return parsed


class OIDCVerifier:
    """Verifies an OIDC ID token; returns an Identity only once every check has passed."""

    def __init__(
        self,
        *,
        issuer: str,
        audience: str,
        jwks_url: str,
        fetch_jwks: Callable[[str], Mapping[str, Any]] = urllib_jwks_fetcher,
        verifier: SignatureVerifier | None = None,
        now: Callable[[], float] = time.time,
        leeway_seconds: float = 0.0,
        allowed_algorithms: Sequence[str] = DEFAULT_ALGORITHMS,
        cache_seconds: float = 300.0,
    ) -> None:
        if leeway_seconds < 0:
            raise ValueError("leeway_seconds must be >= 0")
        self._issuer = issuer
        self._audience = audience
        self._jwks_url = jwks_url
        self._fetch_jwks = fetch_jwks
        self._verifier: SignatureVerifier = verifier or RSAPKCS1Verifier()
        self._now = now
        self._leeway = leeway_seconds
        self._allowed = tuple(a for a in allowed_algorithms if a.upper() != "NONE")
        self._cache_seconds = cache_seconds
        self._cached_keys: dict[str, Mapping[str, Any]] = {}
        self._cached_at = 0.0

    def _keys(self, *, force_refresh: bool) -> dict[str, Mapping[str, Any]]:
        fresh = self._cached_keys and self._now() - self._cached_at < self._cache_seconds
        if fresh and not force_refresh:
            return self._cached_keys
        document = self._fetch_jwks(self._jwks_url)
        raw = document.get("keys")
        if not isinstance(raw, list):
            raise JWKSUnavailableError("JWKS document has no `keys` array")
        keys: dict[str, Mapping[str, Any]] = {}
        for item in raw:
            if isinstance(item, dict) and item.get("kid"):
                keys[str(item["kid"])] = item
        if not keys:
            raise JWKSUnavailableError("JWKS contains no keys carrying a `kid`")
        # Only a successful fetch is cached; a failure raised above never poisons the cache.
        self._cached_keys = keys
        self._cached_at = self._now()
        return keys

    def verify(self, id_token: str) -> Identity:
        signing_input, header, payload, signature = self._split(id_token)
        alg = str(header.get("alg", ""))
        if alg not in self._allowed:
            raise UnsupportedAlgorithmError(
                f"alg {alg!r} is not in the allowlist {self._allowed}"
            )
        kid = header.get("kid")
        if not kid:
            raise UnknownSigningKeyError("token header carries no `kid`")
        jwk = self._lookup_key(str(kid))
        if not self._verifier.verify(alg, signing_input, signature, jwk):
            raise SignatureVerificationError(f"signature does not verify under kid {kid!r}")
        self._check_claims(payload)
        aud = payload["aud"]
        return Identity(
            subject=str(payload["sub"]),
            issuer=str(payload["iss"]),
            audience=self._audience if isinstance(aud, list) else str(aud),
            method="oidc",
            email=str(payload.get("email", "")),
            expires_at=float(payload["exp"]),
            groups=tuple(str(g) for g in payload.get("groups", ()) if isinstance(g, str)),
            claims=dict(payload),
        )

    def _lookup_key(self, kid: str) -> Mapping[str, Any]:
        keys = self._keys(force_refresh=False)
        if kid in keys:
            return keys[kid]
        # A rotated key looks exactly like a forged kid until we refetch once.
        keys = self._keys(force_refresh=True)
        if kid not in keys:
            raise UnknownSigningKeyError(f"kid {kid!r} is not in the JWKS")
        return keys[kid]

    @staticmethod
    def _split(id_token: str) -> tuple[bytes, Mapping[str, Any], Mapping[str, Any], bytes]:
        parts = id_token.split(".")
        if len(parts) != 3:
            raise MalformedTokenError(f"expected 3 JWS segments, got {len(parts)}")
        header_seg, payload_seg, signature_seg = parts
        if not signature_seg:
            raise MalformedTokenError("token carries an empty signature segment")
        try:
            header = json.loads(_b64url_decode(header_seg))
            payload = json.loads(_b64url_decode(payload_seg))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise MalformedTokenError(f"segment is not JSON: {exc}") from exc
        if not isinstance(header, dict) or not isinstance(payload, dict):
            raise MalformedTokenError("header and payload must both be JSON objects")
        signing_input = f"{header_seg}.{payload_seg}".encode("ascii")
        return signing_input, header, payload, _b64url_decode(signature_seg)

    def _check_claims(self, payload: Mapping[str, Any]) -> None:
        if str(payload.get("iss", "")) != self._issuer:
            raise InvalidIssuerError(
                f"iss {payload.get('iss')!r} != expected {self._issuer!r}"
            )
        aud = payload.get("aud")
        audiences = aud if isinstance(aud, list) else [aud]
        if self._audience not in [str(a) for a in audiences if a is not None]:
            raise InvalidAudienceError(f"aud {aud!r} does not contain {self._audience!r}")
        exp = payload.get("exp")
        if not isinstance(exp, (int, float)) or isinstance(exp, bool):
            raise TokenExpiredError(f"exp is missing or not numeric: {exp!r}")
        now = self._now()
        if float(exp) <= now - self._leeway:
            raise TokenExpiredError(f"token expired at {float(exp)} (now {now})")
        nbf = payload.get("nbf")
        if isinstance(nbf, (int, float)) and not isinstance(nbf, bool) and (
            float(nbf) > now + self._leeway
        ):
            raise TokenExpiredError(f"token not valid before {float(nbf)} (now {now})")
        if not str(payload.get("sub", "")):
            raise MalformedTokenError("token carries no `sub`")


class SAMLSignatureVerifier(Protocol):
    def verify_signed_assertion(self, document: str) -> str: ...


class SAMLVerifier:
    """Verifies a SAML response via an injected XML-DSig verifier; there is no default.

    AgentGuard does not implement XML-DSig. Canonicalization and reference
    resolution are where SAML libraries get broken, and a hand-rolled one here
    would be a signature-wrapping hole. Claims are read only from the element
    the injected verifier hands back as signed, never by searching the document.
    """

    def __init__(
        self,
        *,
        issuer: str,
        audience: str,
        signature_verifier: SAMLSignatureVerifier | None = None,
        now: Callable[[], float] = time.time,
        leeway_seconds: float = 0.0,
    ) -> None:
        self._issuer = issuer
        self._audience = audience
        self._signature_verifier = signature_verifier
        self._now = now
        self._leeway = leeway_seconds

    def verify(self, saml_response: str) -> Identity:
        if self._signature_verifier is None:
            raise SAMLVerificationUnavailableError(
                "SAMLVerifier needs a signature_verifier; AgentGuard ships no XML-DSig "
                "implementation and will not accept an unverified assertion"
            )
        self._reject_doctype(saml_response)
        signed_assertion = self._signature_verifier.verify_signed_assertion(saml_response)
        self._reject_doctype(signed_assertion)
        try:
            element = ET.fromstring(signed_assertion)
        except ET.ParseError as exc:
            raise MalformedTokenError(f"signed assertion is not well-formed XML: {exc}") from exc
        return self._identity_from(element)

    @staticmethod
    def _reject_doctype(document: str) -> None:
        lowered = document.lower()
        if "<!doctype" in lowered or "<!entity" in lowered:
            raise MalformedTokenError("SAML document declares a DOCTYPE or ENTITY")

    def _identity_from(self, assertion: ET.Element) -> Identity:
        ns = {"saml": "urn:oasis:names:tc:SAML:2.0:assertion"}
        issuer = assertion.findtext("saml:Issuer", default="", namespaces=ns).strip()
        if issuer != self._issuer:
            raise InvalidIssuerError(f"Issuer {issuer!r} != expected {self._issuer!r}")
        audiences = [
            (el.text or "").strip()
            for el in assertion.findall(
                "saml:Conditions/saml:AudienceRestriction/saml:Audience", ns
            )
        ]
        if self._audience not in audiences:
            raise InvalidAudienceError(
                f"Audience {audiences!r} does not contain {self._audience!r}"
            )
        subject = assertion.findtext("saml:Subject/saml:NameID", default="", namespaces=ns).strip()
        if not subject:
            raise MalformedTokenError("signed assertion carries no NameID")
        conditions = assertion.find("saml:Conditions", ns)
        # Matches the OIDC path, which rejects a missing `exp`: an assertion with
        # no stated expiry never stops being valid.
        if conditions is None or not conditions.get("NotOnOrAfter"):
            raise TokenExpiredError("signed assertion states no NotOnOrAfter")
        expires_at = self._parse_instant(conditions.get("NotOnOrAfter"))
        if expires_at <= self._now() - self._leeway:
            raise TokenExpiredError(f"assertion expired at {expires_at}")
        groups = tuple(
            (value.text or "").strip()
            for attr in assertion.findall("saml:AttributeStatement/saml:Attribute", ns)
            if attr.get("Name") in ("groups", "Group", "http://schemas.xmlsoap.org/claims/Group")
            for value in attr.findall("saml:AttributeValue", ns)
        )
        return Identity(
            subject=subject,
            issuer=issuer,
            audience=self._audience,
            method="saml",
            expires_at=expires_at,
            groups=tuple(g for g in groups if g),
        )

    @staticmethod
    def _parse_instant(value: str | None) -> float:
        if not value:
            return 0.0
        from datetime import datetime

        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except ValueError as exc:
            raise MalformedTokenError(f"NotOnOrAfter {value!r} is not an ISO-8601 instant") from exc
