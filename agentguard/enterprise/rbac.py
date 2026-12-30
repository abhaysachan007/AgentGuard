"""Roles over actions. Deny by default: an unknown or absent role grants nothing."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import Enum

from agentguard.enterprise.errors import PermissionDeniedError

WILDCARD = "*"


class Permission(str, Enum):
    EXECUTE = "execute"
    APPROVE = "approve"
    READ_AUDIT = "read_audit"
    PURGE = "purge"
    MANAGE_ROLES = "manage_roles"


@dataclass(frozen=True)
class Role:
    """A named grant. `action_types` narrows EXECUTE and APPROVE; it never widens."""

    name: str
    permissions: frozenset[Permission] = field(default_factory=frozenset)
    action_types: frozenset[str] = field(default_factory=frozenset)

    def covers_action(self, action_type: str) -> bool:
        return WILDCARD in self.action_types or action_type in self.action_types


@dataclass(frozen=True)
class Principal:
    """The actor a decision is made about. Roles are names, resolved against a registry."""

    subject: str
    roles: tuple[str, ...] = ()
    region: str = ""

    @classmethod
    def from_identity(cls, identity: object, *, region: str = "") -> Principal:
        subject = str(getattr(identity, "subject", ""))
        if not subject:
            raise PermissionDeniedError("identity carries no subject; nothing to authorize")
        groups = getattr(identity, "groups", ())
        return cls(subject=subject, roles=tuple(str(g) for g in groups), region=region)


def _role(name: str, perms: Iterable[Permission], actions: Iterable[str]) -> Role:
    return Role(name=name, permissions=frozenset(perms), action_types=frozenset(actions))


DEFAULT_ROLES: tuple[Role, ...] = (
    _role("agent", [Permission.EXECUTE], [WILDCARD]),
    _role("approver", [Permission.APPROVE], [WILDCARD]),
    _role("auditor", [Permission.READ_AUDIT], []),
    _role(
        "operator",
        [Permission.EXECUTE, Permission.APPROVE, Permission.READ_AUDIT, Permission.PURGE],
        [WILDCARD],
    ),
)


class RBAC:
    """Resolves a principal's roles to permissions. Unresolvable names contribute nothing."""

    def __init__(self, roles: Iterable[Role] = DEFAULT_ROLES) -> None:
        registry: dict[str, Role] = {}
        for role in roles:
            if role.name in registry:
                raise ValueError(f"duplicate role name {role.name!r}")
            registry[role.name] = role
        self._roles: Mapping[str, Role] = registry

    @property
    def role_names(self) -> frozenset[str]:
        return frozenset(self._roles)

    def resolve(self, principal: Principal) -> tuple[Role, ...]:
        return tuple(self._roles[name] for name in principal.roles if name in self._roles)

    def permissions(self, principal: Principal) -> frozenset[Permission]:
        granted: set[Permission] = set()
        for role in self.resolve(principal):
            granted |= role.permissions
        return frozenset(granted)

    def has(self, principal: Principal, permission: Permission) -> bool:
        return permission in self.permissions(principal)

    def can_execute(self, principal: Principal, action_type: str) -> bool:
        return self._scoped(principal, Permission.EXECUTE, action_type)

    def can_approve(self, principal: Principal, action_type: str) -> bool:
        return self._scoped(principal, Permission.APPROVE, action_type)

    def can_read_audit(self, principal: Principal) -> bool:
        return self.has(principal, Permission.READ_AUDIT)

    def can_purge(self, principal: Principal) -> bool:
        return self.has(principal, Permission.PURGE)

    def _scoped(self, principal: Principal, permission: Permission, action_type: str) -> bool:
        if not action_type:
            return False
        return any(
            permission in role.permissions and role.covers_action(action_type)
            for role in self.resolve(principal)
        )

    def check_execute(self, principal: Principal, action_type: str) -> None:
        if not self.can_execute(principal, action_type):
            raise PermissionDeniedError(
                f"{principal.subject!r} may not execute {action_type!r} "
                f"(roles {principal.roles or ('<none>',)})"
            )

    def check_approve(self, principal: Principal, action_type: str) -> None:
        if not self.can_approve(principal, action_type):
            raise PermissionDeniedError(
                f"{principal.subject!r} may not approve {action_type!r} "
                f"(roles {principal.roles or ('<none>',)})"
            )

    def check(self, principal: Principal, permission: Permission) -> None:
        if not self.has(principal, permission):
            raise PermissionDeniedError(
                f"{principal.subject!r} lacks {permission.value} "
                f"(roles {principal.roles or ('<none>',)})"
            )
