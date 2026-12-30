"""Enterprise layer: identity, authorization, and data lifecycle.

Imports with no third-party packages present. Nothing here is imported by the
engine; `Guard` stays unaware of who the actor is unless a deployer wires it up.
"""
from __future__ import annotations

from agentguard.enterprise.errors import (
    AuthorizationError,
    CryptoBackendUnavailableError,
    DataResidencyError,
    EnterpriseError,
    IdentityError,
    InvalidAudienceError,
    InvalidIssuerError,
    JWKSUnavailableError,
    MalformedTokenError,
    PermissionDeniedError,
    RetentionError,
    SAMLVerificationUnavailableError,
    SignatureVerificationError,
    TokenExpiredError,
    UnknownSigningKeyError,
    UnsupportedAlgorithmError,
)
from agentguard.enterprise.rbac import DEFAULT_ROLES, RBAC, Permission, Principal, Role
from agentguard.enterprise.retention import (
    DictPurgeableStore,
    PurgeableStore,
    PurgeReport,
    ResidencyIndex,
    ResidencyReader,
    RetentionPolicy,
    purge_audit,
    purge_dedup,
    verify_chain_with_purges,
)
from agentguard.enterprise.sso import (
    CryptographyVerifier,
    Identity,
    OIDCVerifier,
    RSAPKCS1Verifier,
    SAMLVerifier,
    SignatureVerifier,
)

__all__ = [
    "DEFAULT_ROLES",
    "RBAC",
    "AuthorizationError",
    "CryptoBackendUnavailableError",
    "CryptographyVerifier",
    "DataResidencyError",
    "DictPurgeableStore",
    "EnterpriseError",
    "Identity",
    "IdentityError",
    "InvalidAudienceError",
    "InvalidIssuerError",
    "JWKSUnavailableError",
    "MalformedTokenError",
    "OIDCVerifier",
    "Permission",
    "PermissionDeniedError",
    "Principal",
    "PurgeReport",
    "PurgeableStore",
    "RSAPKCS1Verifier",
    "ResidencyIndex",
    "ResidencyReader",
    "RetentionError",
    "RetentionPolicy",
    "Role",
    "SAMLVerificationUnavailableError",
    "SAMLVerifier",
    "SignatureVerificationError",
    "SignatureVerifier",
    "TokenExpiredError",
    "UnknownSigningKeyError",
    "UnsupportedAlgorithmError",
    "purge_audit",
    "purge_dedup",
    "verify_chain_with_purges",
]
