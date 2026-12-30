"""RBAC denies by default. Every grant must be traceable to a role that exists."""
from __future__ import annotations

import pytest

from agentguard.enterprise.errors import PermissionDeniedError
from agentguard.enterprise.rbac import (
    DEFAULT_ROLES,
    RBAC,
    Permission,
    Principal,
    Role,
)
from agentguard.enterprise.sso import Identity

CHARGE = "charge_card"
EMAIL = "send_email"


def test_unknown_role_gets_zero_permissions() -> None:
    rbac = RBAC()
    who = Principal(subject="agent-7", roles=("superuser", "root", "admin"))
    assert rbac.permissions(who) == frozenset()
    assert rbac.resolve(who) == ()
    assert rbac.can_execute(who, CHARGE) is False
    assert rbac.can_approve(who, CHARGE) is False
    assert rbac.can_read_audit(who) is False
    assert rbac.can_purge(who) is False


def test_no_roles_at_all_gets_zero_permissions() -> None:
    rbac = RBAC()
    assert rbac.permissions(Principal(subject="nobody")) == frozenset()


def test_one_known_role_among_unknown_ones_grants_only_its_own() -> None:
    rbac = RBAC()
    who = Principal(subject="agent-7", roles=("auditor", "root"))
    assert rbac.permissions(who) == frozenset({Permission.READ_AUDIT})
    assert rbac.can_execute(who, CHARGE) is False


def test_agent_may_execute_but_not_approve_or_read_audit() -> None:
    rbac = RBAC()
    who = Principal(subject="agent-7", roles=("agent",))
    assert rbac.can_execute(who, CHARGE) is True
    assert rbac.can_approve(who, CHARGE) is False
    assert rbac.can_read_audit(who) is False


def test_approver_may_approve_but_not_execute() -> None:
    rbac = RBAC()
    who = Principal(subject="pat", roles=("approver",))
    assert rbac.can_approve(who, CHARGE) is True
    assert rbac.can_execute(who, CHARGE) is False


def test_auditor_may_read_the_trail_only() -> None:
    rbac = RBAC()
    who = Principal(subject="audit-bot", roles=("auditor",))
    assert rbac.can_read_audit(who) is True
    assert rbac.can_purge(who) is False
    assert rbac.can_execute(who, CHARGE) is False


def test_action_scoped_role_does_not_cover_other_actions() -> None:
    rbac = RBAC([Role("mailer", frozenset({Permission.EXECUTE}), frozenset({EMAIL}))])
    who = Principal(subject="agent-7", roles=("mailer",))
    assert rbac.can_execute(who, EMAIL) is True
    assert rbac.can_execute(who, CHARGE) is False


def test_empty_action_type_is_never_executable() -> None:
    rbac = RBAC()
    assert rbac.can_execute(Principal(subject="a", roles=("operator",)), "") is False


def test_role_with_permission_but_no_actions_cannot_execute_anything() -> None:
    rbac = RBAC([Role("hollow", frozenset({Permission.EXECUTE}), frozenset())])
    who = Principal(subject="agent-7", roles=("hollow",))
    assert Permission.EXECUTE in rbac.permissions(who)
    assert rbac.can_execute(who, CHARGE) is False


def test_check_execute_raises_with_the_roles_named() -> None:
    rbac = RBAC()
    with pytest.raises(PermissionDeniedError, match="charge_card"):
        rbac.check_execute(Principal(subject="agent-7", roles=("auditor",)), CHARGE)


def test_check_execute_passes_for_a_granted_principal() -> None:
    RBAC().check_execute(Principal(subject="agent-7", roles=("agent",)), CHARGE)


def test_check_approve_raises_for_an_executor() -> None:
    with pytest.raises(PermissionDeniedError):
        RBAC().check_approve(Principal(subject="agent-7", roles=("agent",)), CHARGE)


def test_check_permission_raises_for_a_missing_one() -> None:
    with pytest.raises(PermissionDeniedError, match="purge"):
        RBAC().check(Principal(subject="agent-7", roles=("agent",)), Permission.PURGE)


def test_roles_accumulate_across_several_grants() -> None:
    rbac = RBAC()
    who = Principal(subject="pat", roles=("agent", "approver", "auditor"))
    assert rbac.permissions(who) == frozenset(
        {Permission.EXECUTE, Permission.APPROVE, Permission.READ_AUDIT}
    )


def test_duplicate_role_names_are_rejected_at_construction() -> None:
    with pytest.raises(ValueError, match="duplicate role"):
        RBAC([Role("agent"), Role("agent")])


def test_an_empty_registry_grants_nothing_to_a_default_role_name() -> None:
    rbac = RBAC([])
    assert rbac.role_names == frozenset()
    assert rbac.permissions(Principal(subject="a", roles=("operator",))) == frozenset()


def test_default_roles_never_include_manage_roles() -> None:
    granted = {p for role in DEFAULT_ROLES for p in role.permissions}
    assert Permission.MANAGE_ROLES not in granted


def test_principal_from_identity_uses_token_groups_as_role_names() -> None:
    identity = Identity(
        subject="agent-7", issuer="https://idp", audience="agentguard",
        method="oidc", groups=("agent", "root"),
    )
    who = Principal.from_identity(identity, region="eu-west-1")
    assert who.subject == "agent-7"
    assert who.roles == ("agent", "root")
    assert who.region == "eu-west-1"
    rbac = RBAC()
    assert rbac.permissions(who) == frozenset({Permission.EXECUTE})


def test_principal_from_identity_rejects_a_subjectless_identity() -> None:
    class _Blank:
        subject = ""
        groups: tuple[str, ...] = ()

    with pytest.raises(PermissionDeniedError):
        Principal.from_identity(_Blank())
