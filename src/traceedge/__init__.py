from traceedge.adapters import LangGraphAdapter, OllamaClaimParser, TracedGraph, instrument
from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("traceedge")
except PackageNotFoundError:  # pragma: no cover - source checkout
    __version__ = "0.4.0"

from traceedge.agents import CustomTaskAgent, TaskEnvironment, run_agent_demo
from traceedge.assurance import AssuranceCertificate, AssuranceIssuer, Ed25519Issuer, ed25519_keypair
from traceedge.attribution import (
    AttributionEngine,
    AttributionResult,
    attribute_fields,
    attribute_writes,
    check_procedure,
)
from traceedge.collector import EventCollector
from traceedge.compiler import IncidentCompiler, RegressionCase
from traceedge.contracts import Contract, ContractResult, Observation
from traceedge.evaluator import (
    Claim,
    EvaluationResult,
    Evaluator,
    evaluate_execution,
    evaluate_with_contract,
)
from traceedge.events import AgentEvent
from traceedge.fault_injection import FAULT_TYPES, Fault, FaultInjector
from traceedge.guard import (
    BlockedAction,
    GuardDecision,
    WriteGuard,
    WritePolicy,
    conformal_threshold,
    risk_tier,
    typed_values,
)
from traceedge.replay import (
    Cassette,
    CassetteRecorder,
    CounterfactualComparison,
    CounterfactualRunner,
    ReplayEngine,
)
from traceedge.storage import SQLiteStorage
from traceedge.tracer import Tracer
from traceedge.verifier import ProbeResult, ReadOnlyVerifier, VerifierIdentity

__all__ = [
    "__version__",
    "AgentEvent",
    "AssuranceCertificate",
    "AssuranceIssuer",
    "AttributionEngine",
    "AttributionResult",
    "Cassette",
    "CassetteRecorder",
    "Claim",
    "Contract",
    "CounterfactualComparison",
    "CounterfactualRunner",
    "CustomTaskAgent",
    "Ed25519Issuer",
    "ed25519_keypair",
    "FAULT_TYPES",
    "Fault",
    "FaultInjector",
    "BlockedAction",
    "GuardDecision",
    "WriteGuard",
    "WritePolicy",
    "risk_tier",
    "attribute_fields",
    "attribute_writes",
    "check_procedure",
    "conformal_threshold",
    "typed_values",
    "ContractResult",
    "EvaluationResult",
    "Evaluator",
    "EventCollector",
    "IncidentCompiler",
    "LangGraphAdapter",
    "OllamaClaimParser",
    "Observation",
    "ProbeResult",
    "ReadOnlyVerifier",
    "RegressionCase",
    "ReplayEngine",
    "SQLiteStorage",
    "TaskEnvironment",
    "TracedGraph",
    "Tracer",
    "VerifierIdentity",
    "evaluate_execution",
    "evaluate_with_contract",
    "instrument",
    "run_agent_demo",
]
