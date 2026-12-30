"""AgentGuard: idempotency SDK for AI agents."""
from agentguard import (
    canonicalizers as canonicalizers,
)
from agentguard import (
    canonicalizers_ext as canonicalizers_ext,
)
from agentguard.aguard import AsyncGuard
from agentguard.approval import (
    ApprovalRequest,
    ApprovalResult,
    AutoApprove,
    CallbackApproval,
    EmailApproval,
    SlackApproval,
    WebhookApproval,
)
from agentguard.audit import JSONLSink, MemorySink
from agentguard.audit_v1 import HashChainSink, verify_chain
from agentguard.decorator import idempotent
from agentguard.errors import (
    AgentGuardError,
    ApprovalError,
    CanonicalizerError,
    DuplicateBlockedError,
    InFlightTimeoutError,
    PolicyError,
    StoreError,
    StorePersistError,
)
from agentguard.fingerprint import fingerprint, register_canonicalizer
from agentguard.guard import DuplicateBlocked, Guard
from agentguard.policy import ActionPolicy, Policy, load_policy, load_policy_str
from agentguard.semantic import SemanticMatcher
from agentguard.store import Record, SQLiteStore, Status, Store

__version__ = "1.0.0"

__all__ = [
    "ActionPolicy",
    "AgentGuardError",
    "ApprovalError",
    "ApprovalRequest",
    "ApprovalResult",
    "AsyncGuard",
    "AutoApprove",
    "CallbackApproval",
    "CanonicalizerError",
    "DuplicateBlocked",
    "DuplicateBlockedError",
    "EmailApproval",
    "Guard",
    "HashChainSink",
    "InFlightTimeoutError",
    "JSONLSink",
    "MemorySink",
    "Policy",
    "PolicyError",
    "Record",
    "SQLiteStore",
    "SemanticMatcher",
    "SlackApproval",
    "Status",
    "Store",
    "StoreError",
    "StorePersistError",
    "WebhookApproval",
    "fingerprint",
    "idempotent",
    "load_policy",
    "load_policy_str",
    "register_canonicalizer",
    "verify_chain",
]
