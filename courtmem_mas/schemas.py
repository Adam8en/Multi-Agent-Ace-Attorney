"""Core data schemas for CourtMem-MAS (T0/T1/T2 memory, cases, traces, and evaluation)."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Literal, Optional


TierType = Literal["T0", "T1", "T2"]
FactStatus = Literal["ACTIVE", "SUPERSEDED", "INVALIDATED"]
ClaimTruthStatus = Literal["UNVERIFIED", "CORROBORATED", "REFUTED", "DISPUTED"]
InferenceStatus = Literal["ACTIVE", "RETRACTED", "SUPERSEDED"]
ConclusionType = Literal["CLEARED", "ACTIVE_SUSPECT", "IMPLICATED", "NOTE"]
ModelRole = Literal["small", "large"]
ExperimentMode = Literal["all_small", "all_large", "hybrid"]
ArbitrationMode = Literal["blind", "prompt_only", "naive"]


@dataclass
class ImmutableRule:
    """T0: Immutable physical/procedural rules pinned at prompt head."""

    rule_id: str
    step: int
    rule_type: str  # transit_min_minutes | access_requirement | system_invariant | physical_constraint
    description: str
    structured_params: Dict[str, Any] = field(default_factory=dict)
    source_doc_id: str = ""
    tier: Literal["T0"] = "T0"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class RevisableFact:
    """T1: Verified but revisable objective facts (e.g., forensic reports, logs)."""

    fact_id: str
    fact_key: str
    version: int
    step: int
    value_summary: str
    entity: Optional[str] = None
    location: Optional[str] = None
    time_start: Optional[str] = None  # "HH:MM"
    time_end: Optional[str] = None    # "HH:MM"
    structured_value: Dict[str, Any] = field(default_factory=dict)
    status: FactStatus = "ACTIVE"
    supersedes_id: Optional[str] = None
    superseded_by_id: Optional[str] = None
    verified_by: str = "extractor"
    source_doc_id: str = ""
    source_excerpt: str = ""
    tier: Literal["T1"] = "T1"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class TestimonyRecord:
    """T2 (Record): Immutable historical speech event ('Witness W said X at Step t')."""

    record_id: str
    step: int
    speaker: str
    raw_quote: str
    source_doc_id: str = ""
    tier: Literal["T2_RECORD"] = "T2_RECORD"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class TestimonyClaim:
    """T2 (Claim): Propositional truth value of a testimony content, tracked separately from the speech record."""

    claim_id: str
    record_id: str
    step: int
    speaker: str
    subject_entity: str
    claim_type: str  # location_time | alibi_vouch | accusation | action_denial | observation
    claim_text: str
    location: Optional[str] = None
    time_start: Optional[str] = None
    time_end: Optional[str] = None
    truth_status: ClaimTruthStatus = "UNVERIFIED"
    adjudicated_by: Optional[str] = None
    adjudication_reason: Optional[str] = None
    contradicts_ids: List[str] = field(default_factory=list)
    corroborated_by_ids: List[str] = field(default_factory=list)
    tier: Literal["T2_CLAIM"] = "T2_CLAIM"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Inference:
    """T2 (Inference): Derived conclusion with DNF support_groups enabling retraction & independent preservation."""

    inference_id: str
    step: int
    subject_suspect: str
    conclusion_type: ConclusionType
    summary: str
    # Each inner list is a conjunctive support path; multiple inner lists are INDEPENDENT support paths.
    support_groups: List[List[str]] = field(default_factory=list)
    status: InferenceStatus = "ACTIVE"
    retracted_at_step: Optional[int] = None
    retraction_reason: Optional[str] = None
    preserved_by_group: Optional[List[str]] = None
    author_model: str = ""
    tier: Literal["T2_INFERENCE"] = "T2_INFERENCE"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ConflictEvent:
    """Deterministic or uncertainty-driven trigger requiring arbitration."""

    conflict_id: str
    step: int
    conflict_type: str  # t1_revision | transit_violation | temporal_overlap | claim_vs_fact | self_consistency_disagreement | final_verdict_gate
    severity: Literal["hard", "soft"]
    description: str
    involved_ids: List[str] = field(default_factory=list)
    involved_entities: List[str] = field(default_factory=list)
    proposed_payload: Dict[str, Any] = field(default_factory=dict)
    raw_excerpts: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class RollbackReport:
    """Audit record of a cascading retraction pass."""

    step: int
    trigger_ids: List[str]
    trigger_reason: str
    rollback_enabled: bool
    retracted_inference_ids: List[str] = field(default_factory=list)
    preserved_inferences: List[Dict[str, Any]] = field(default_factory=list)
    rejected_preservation_groups: List[Dict[str, Any]] = field(default_factory=list)
    affected_suspects: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class LLMCallRecord:
    """Exact telemetry for a single LLM API call."""

    call_id: int
    step: int
    agent_role: str          # extractor | investigator | investigator_sc | arbiter | rereasoner | final_verdict
    model_tier: ModelRole    # "small" | "large"
    model_id: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cache_hit_tokens: int = 0
    cache_miss_tokens: int = 0
    reasoning_tokens: int = 0
    latency_ms: float = 0.0
    actual_api_cost_usd: float = 0.0
    equivalent_cloud_cost_usd: float = 0.0
    trigger_reason: str = ""
    arbitration_mode: Optional[str] = None
    parsed_ok: bool = True
    schema_valid: bool = True
    retry_attempt: int = 0
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
