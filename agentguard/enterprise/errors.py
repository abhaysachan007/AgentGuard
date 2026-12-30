"""Typed errors for the enterprise layer. Every rejection has a name, never a silent pass."""
from __future__ import annotations

from agentguard.errors import AgentGuardError


class EnterpriseError(AgentGuardError):
    """Base for identity, authorization, and data-lifecycle failures."""


class IdentityError(EnterpriseError):
    """An actor's identity could not be verified. The actor is rejected."""


class MalformedTokenError(IdentityError):
    """Token is not a well-formed JWS: wrong segment count, bad base64, or bad JSON."""


class UnsupportedAlgorithmError(IdentityError):
    """Token's `alg` is not in the configured allowlist."""


class UnknownSigningKeyError(IdentityError):
    """Token's `kid` is absent from the JWKS. An unknown key is an unverifiable token."""


class SignatureVerificationError(IdentityError):
    """Signature did not verify against the JWKS key."""


class TokenExpiredError(IdentityError):
    """`exp` is in the past, or absent — a token without an expiry never verifies."""


class InvalidIssuerError(IdentityError):
    """`iss` does not match the configured issuer."""


class InvalidAudienceError(IdentityError):
    """`aud` does not contain the configured audience."""


class JWKSUnavailableError(IdentityError):
    """JWKS endpoint could not be reached or returned something unusable."""


class CryptoBackendUnavailableError(IdentityError):
    """A verifier needing `cryptography` was asked to run and the package is absent."""


class SAMLVerificationUnavailableError(IdentityError):
    """No XML-DSig verifier was injected. AgentGuard does not ship one."""


class AuthorizationError(EnterpriseError):
    """Base for RBAC denials."""


class PermissionDeniedError(AuthorizationError):
    """Principal lacks the permission for this action. Deny by default."""


class DataResidencyError(EnterpriseError):
    """A reader in region A asked for a record tagged region B, or tagged nothing."""


class RetentionError(EnterpriseError):
    """A purge could not be carried out safely."""
