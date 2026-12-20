"""Tiered Provenance Blackboard (T0/T1/T2) with JTMS-style cascading rollback & independent support preservation."""
from __future__ import annotations

from copy import deepcopy
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from .schemas import (
    ClaimTruthStatus,
    ImmutableRule,
    Inference,
    RevisableFact,
    RollbackReport,
    TestimonyClaim,
    TestimonyRecord,
)


def _parse_hhmm(value: Optional[str]) -> Optional[int]:
    if not value or not isinstance(value, str):
        return None
    m = re.search(r"\b(\d{1,2}):(\d{2})\b", value.strip())
    if not m:
        return None
    hh, mm = int(m.group(1)), int(m.group(2))
    return hh * 60 + mm if (0 <= hh <= 23 and 0 <= mm <= 59) else None


def _is_outside_crime_building(location: Optional[str], zone_keywords: Optional[Dict[str, List[str]]] = None) -> bool:
    if not location:
        return False
    loc = str(location)
    if zone_keywords:
        outside_kw = zone_keywords.get("outside_zone") or []
        crime_kw = zone_keywords.get("crime_zone") or []
        if any(tok in loc for tok in outside_kw):
            return True
        if any(tok in loc for tok in crime_kw):
            return False
    if any(tok in loc for tok in ("B栋", "咖啡厅", "报告厅", "B楼", "西翼", "主展厅", "咖啡吧", "贵宾室")):
        return True
    if any(tok in loc for tok in ("A栋", "302", "305", "中控室", "A楼", "东翼", "408", "409", "地下安保室")):
        return False
    if "前台" in loc:
        return True
    return True


class TieredProvenanceBlackboard:
    """Structured shared memory strictly separating T0 rules, T1 revisable facts, and T2 records/claims/inferences."""

    def __init__(
        self,
        suspects: Dict[str, str],
        enable_rollback: bool = True,
        zone_keywords: Optional[Dict[str, List[str]]] = None,
    ) -> None:
        self.suspects: Dict[str, str] = dict(suspects)  # e.g., {"S1": "周明远", ...}
        self.enable_rollback: bool = enable_rollback
        self.zone_keywords: Optional[Dict[str, List[str]]] = zone_keywords

        # T0: Immutable rules
        self.t0_rules: Dict[str, ImmutableRule] = {}
        # T1: Revisable facts (keep ALL versions for full provenance & audit)
        self.t1_facts: Dict[str, RevisableFact] = {}
        # T2: Strictly separated testimony speech records, claim truth statuses, and inferences
        self.t2_records: Dict[str, TestimonyRecord] = {}
        self.t2_claims: Dict[str, TestimonyClaim] = {}
        self.t2_inferences: Dict[str, Inference] = {}

        # Raw step document store for blind evidence isolation
        self.doc_store: Dict[str, Dict[str, Any]] = {}
        # Step-by-step snapshots and rollback history
        self.rollback_history: List[RollbackReport] = []
        self._id_counters: Dict[str, int] = {"F": 0, "TR": 0, "TC": 0, "INF": 0}

    def next_id(self, prefix: str) -> str:
        self._id_counters[prefix] = self._id_counters.get(prefix, 0) + 1
        return f"{prefix}{self._id_counters[prefix]:03d}"

    def register_document(self, step: int, doc_id: str, title: str, text: str) -> None:
        self.doc_store[doc_id] = {"step": step, "doc_id": doc_id, "title": title, "text": text}

    # --- T0 Operations ---
    def add_t0_rule(self, rule: ImmutableRule) -> ImmutableRule:
        if rule.rule_id in self.t0_rules:
            return self.t0_rules[rule.rule_id]
        self.t0_rules[rule.rule_id] = rule
        return rule

    # --- T1 Operations ---
    def active_t1_by_key(self, fact_key: str) -> Optional[RevisableFact]:
        matches = [f for f in self.t1_facts.values() if f.fact_key == fact_key and f.status == "ACTIVE"]
        if not matches:
            return None
        matches.sort(key=lambda f: (f.version, f.step))
        return matches[-1]

    def active_t1_facts(self) -> List[RevisableFact]:
        return [f for f in self.t1_facts.values() if f.status == "ACTIVE"]

    def add_t1_fact(self, fact: RevisableFact) -> RevisableFact:
        self.t1_facts[fact.fact_id] = fact
        return fact

    def revise_t1_fact(
        self,
        fact_key: str,
        new_fact: RevisableFact,
        step: int,
        reason: str,
    ) -> Tuple[RevisableFact, RollbackReport]:
        """Supersede the currently active T1 fact with the same fact_key and run cascading rollback."""
        old_fact = self.active_t1_by_key(fact_key)
        triggered_ids: List[str] = []
        if old_fact is not None:
            new_fact.version = old_fact.version + 1
            new_fact.supersedes_id = old_fact.fact_id
            old_fact.status = "SUPERSEDED"
            old_fact.superseded_by_id = new_fact.fact_id
            triggered_ids.append(old_fact.fact_id)
        else:
            new_fact.version = 1

        self.t1_facts[new_fact.fact_id] = new_fact
        report = self.cascade_retract(triggered_ids, step=step, reason=reason)
        return new_fact, report

    def invalidate_t1_fact(self, fact_id: str, step: int, reason: str) -> RollbackReport:
        if fact_id in self.t1_facts and self.t1_facts[fact_id].status == "ACTIVE":
            self.t1_facts[fact_id].status = "INVALIDATED"
            return self.cascade_retract([fact_id], step=step, reason=reason)
        return RollbackReport(step=step, trigger_ids=[], trigger_reason=reason, rollback_enabled=self.enable_rollback)

    # --- T2 Operations ---
    def add_testimony(self, record: TestimonyRecord, claims: List[TestimonyClaim]) -> None:
        self.t2_records[record.record_id] = record
        for claim in claims:
            claim.record_id = record.record_id
            self.t2_claims[claim.claim_id] = claim

    def adjudicate_claim(
        self,
        claim_id: str,
        new_status: ClaimTruthStatus,
        step: int,
        adjudicated_by: str,
        reason: str,
        contradicts_ids: Optional[List[str]] = None,
        corroborated_by_ids: Optional[List[str]] = None,
    ) -> RollbackReport:
        """Update the propositional truth value of a T2 claim without altering the immutable TestimonyRecord."""
        claim = self.t2_claims.get(claim_id)
        if claim is None:
            return RollbackReport(step=step, trigger_ids=[], trigger_reason=reason, rollback_enabled=self.enable_rollback)
        claim.truth_status = new_status
        claim.adjudicated_by = adjudicated_by
        claim.adjudication_reason = reason
        if contradicts_ids:
            for cid in contradicts_ids:
                if cid not in claim.contradicts_ids:
                    claim.contradicts_ids.append(cid)
        if corroborated_by_ids:
            for cid in corroborated_by_ids:
                if cid not in claim.corroborated_by_ids:
                    claim.corroborated_by_ids.append(cid)
        if new_status == "REFUTED":
            return self.cascade_retract([claim_id], step=step, reason=f"Claim {claim_id} REFUTED: {reason}")
        return RollbackReport(step=step, trigger_ids=[], trigger_reason=reason, rollback_enabled=self.enable_rollback)

    def add_inference(self, inf: Inference) -> Inference:
        # Normalize support_groups: if flat list of strings passed accidentally, wrap as single group
        norm_groups: List[List[str]] = []
        for g in inf.support_groups:
            if isinstance(g, str):
                norm_groups.append([g])
            elif isinstance(g, list) and g:
                norm_groups.append([str(x) for x in g if x])
        inf.support_groups = norm_groups

        # If an inference for the same suspect with identical conclusion_type & step exists, keep cleanly;
        # if a newer re-reasoning inference updates suspect status, supersede older contradictory status on that suspect.
        if inf.conclusion_type in ("CLEARED", "ACTIVE_SUSPECT", "IMPLICATED"):
            for existing in self.t2_inferences.values():
                if (
                    existing.status == "ACTIVE"
                    and existing.subject_suspect == inf.subject_suspect
                    and existing.conclusion_type in ("CLEARED", "ACTIVE_SUSPECT", "IMPLICATED")
                    and existing.conclusion_type != inf.conclusion_type
                    and inf.step >= existing.step
                ):
                    # Only supersede if the new inference isn't purely weaker NOTE
                    if inf.conclusion_type == "CLEARED" or existing.conclusion_type != "CLEARED":
                        existing.status = "SUPERSEDED"

        self.t2_inferences[inf.inference_id] = inf
        return inf

    # --- JTMS Cascading Rollback & Independent Support Preservation ---
    def _is_premise_valid(self, pid: str, broken_ids: Set[str]) -> bool:
        if pid in broken_ids:
            return False
        if pid in self.t0_rules:
            return True
        if pid in self.t1_facts:
            return self.t1_facts[pid].status == "ACTIVE"
        if pid in self.t2_claims:
            return self.t2_claims[pid].truth_status in ("UNVERIFIED", "CORROBORATED", "DISPUTED")
        if pid in self.t2_inferences:
            return self.t2_inferences[pid].status == "ACTIVE"
        # Allow referencing a fact_key directly (e.g., if model wrote fact_key instead of fact_id)
        active_by_key = self.active_t1_by_key(pid)
        if active_by_key is not None:
            return active_by_key.fact_id not in broken_ids
        # Unknown premise ID cannot safely support preservation
        return False

    def _collect_all_broken_ids(self) -> Set[str]:
        broken: Set[str] = set()
        for fid, f in self.t1_facts.items():
            if f.status in ("SUPERSEDED", "INVALIDATED"):
                broken.add(fid)
        for cid, c in self.t2_claims.items():
            if c.truth_status == "REFUTED":
                broken.add(cid)
        for iid, inf in self.t2_inferences.items():
            if inf.status in ("RETRACTED", "SUPERSEDED"):
                broken.add(iid)
        return broken

    def _validate_independent_preservation_group(
        self,
        inf: Inference,
        group: List[str],
        broken_ids: Set[str],
    ) -> Tuple[bool, str]:
        """Deterministic guard: prevent false-positive independent preservation of time-bounded alibis."""
        # Only applies when preserving a CLEARED inference while an ACTIVE crime_window exists
        if inf.conclusion_type != "CLEARED":
            return True, "non_cleared_inference"

        cw = self.active_t1_by_key("crime_window")
        if cw is None:
            return True, "no_active_crime_window"
        cw_s, cw_e = _parse_hhmm(cw.time_start), _parse_hhmm(cw.time_end)
        if cw_s is None or cw_e is None:
            return True, "crime_window_unbounded"

        # Inspect ACTIVE T1 facts in this candidate surviving support group
        t1_items: List[RevisableFact] = []
        for pid in group:
            if pid in self.t1_facts and self.t1_facts[pid].status == "ACTIVE" and pid not in broken_ids:
                t1_items.append(self.t1_facts[pid])
            else:
                by_key = self.active_t1_by_key(pid)
                if by_key is not None and by_key.fact_id not in broken_ids:
                    t1_items.append(by_key)

        if not t1_items:
            return False, "no_active_t1_evidence_in_group"

        # Non-alibi exclusion facts (e.g., vault hardware mode excluding suspect) do not require time coverage
        has_non_alibi_exclusion = any(
            f.fact_key == "vault_open_mode" or (f.time_start is None and f.time_end is None)
            for f in t1_items
        )
        if has_non_alibi_exclusion:
            return True, "non_alibi_objective_exclusion"

        # Collect verified non-crime-building intervals for the suspect
        intervals: List[Tuple[int, int]] = []
        for f in t1_items:
            if f.entity and f.entity != inf.subject_suspect:
                continue
            fs, fe = _parse_hhmm(f.time_start), _parse_hhmm(f.time_end)
            if fs is None or fe is None:
                continue
            if fe < fs:
                fe = fs
            if _is_outside_crime_building(f.location, self.zone_keywords) or _is_outside_crime_building(f.value_summary, self.zone_keywords):
                intervals.append((fs, fe))

        if not intervals:
            return False, (
                f"group {group} lacks verified outside-building time interval covering "
                f"active crime_window {cw.time_start}-{cw.time_end}"
            )

        # Merge overlapping/contiguous intervals and check full coverage of [cw_s, cw_e]
        intervals.sort()
        merged: List[Tuple[int, int]] = []
        for s, e in intervals:
            if not merged or s > merged[-1][1] + 5:
                merged.append((s, e))
            else:
                merged[-1] = (merged[-1][0], max(merged[-1][1], e))

        for ms, me in merged:
            if ms <= cw_s and me >= cw_e:
                return True, f"verified_interval_covers_{cw.time_start}_{cw.time_end}"

        return False, (
            f"alibi intervals {intervals} in group {group} do NOT cover active crime_window "
            f"{cw.time_start}-{cw.time_end} ({cw_s}-{cw_e})"
        )

    def cascade_retract(self, trigger_ids: List[str], step: int, reason: str) -> RollbackReport:
        """Propagate invalidation across T2 inferences with deterministically verified independent support preservation."""
        report = RollbackReport(
            step=step,
            trigger_ids=list(trigger_ids),
            trigger_reason=reason,
            rollback_enabled=self.enable_rollback,
        )
        if not trigger_ids:
            return report

        if not self.enable_rollback:
            self.rollback_history.append(report)
            return report

        broken_ids = self._collect_all_broken_ids() | set(trigger_ids)
        changed = True
        preserved_seen: Set[str] = set()

        while changed:
            changed = False
            for inf in self.t2_inferences.values():
                if inf.status != "ACTIVE":
                    continue
                if not inf.support_groups:
                    continue

                hit_groups = [g for g in inf.support_groups if any(pid in broken_ids for pid in g)]
                if not hit_groups:
                    continue

                candidate_intact_groups = [
                    g for g in inf.support_groups
                    if all(self._is_premise_valid(pid, broken_ids) for pid in g)
                ]
                verified_intact_groups: List[List[str]] = []
                for g in candidate_intact_groups:
                    ok, vreason = self._validate_independent_preservation_group(inf, g, broken_ids)
                    if ok:
                        verified_intact_groups.append(g)
                    else:
                        report.rejected_preservation_groups.append(
                            {
                                "inference_id": inf.inference_id,
                                "subject_suspect": inf.subject_suspect,
                                "rejected_group": g,
                                "reason": vreason,
                            }
                        )

                if verified_intact_groups:
                    # Deterministically verified Independent Evidence Preservation!
                    inf.preserved_by_group = verified_intact_groups[0]
                    if inf.inference_id not in preserved_seen:
                        preserved_seen.add(inf.inference_id)
                        report.preserved_inferences.append(
                            {
                                "inference_id": inf.inference_id,
                                "subject_suspect": inf.subject_suspect,
                                "conclusion_type": inf.conclusion_type,
                                "broken_groups": hit_groups,
                                "surviving_independent_group": verified_intact_groups[0],
                            }
                        )
                else:
                    # Dependency Retraction!
                    inf.status = "RETRACTED"
                    inf.retracted_at_step = step
                    inf.retraction_reason = f"Cascading rollback from {sorted(set(trigger_ids))}: {reason}"
                    broken_ids.add(inf.inference_id)
                    report.retracted_inference_ids.append(inf.inference_id)
                    if inf.subject_suspect and inf.subject_suspect not in report.affected_suspects:
                        report.affected_suspects.append(inf.subject_suspect)
                    changed = True

        self.rollback_history.append(report)
        return report

    # --- Derived Suspect Status View ---
    def suspect_status_summary(self) -> Dict[str, str]:
        """Compute current derived status per suspect from ACTIVE inferences."""
        statuses: Dict[str, str] = {sid: "ACTIVE_SUSPECT" for sid in self.suspects}
        # Evaluate in chronological order of active inferences
        active_infs = sorted(
            [inf for inf in self.t2_inferences.values() if inf.status == "ACTIVE"],
            key=lambda x: (x.step, x.inference_id),
        )
        for inf in active_infs:
            if inf.subject_suspect in statuses and inf.conclusion_type in ("CLEARED", "ACTIVE_SUSPECT", "IMPLICATED"):
                statuses[inf.subject_suspect] = inf.conclusion_type
        return statuses

    def get_excerpts_for_ids(self, item_ids: List[str]) -> List[Dict[str, Any]]:
        """Retrieve clean raw document excerpts corresponding to involved IDs (for blind arbitration)."""
        doc_ids: List[str] = []
        excerpts: List[Dict[str, Any]] = []
        seen_keys: Set[Tuple[str, str]] = set()

        for pid in item_ids:
            if pid in self.t0_rules:
                r = self.t0_rules[pid]
                key = ("T0", r.rule_id)
                if key not in seen_keys:
                    seen_keys.add(key)
                    excerpts.append({"id": r.rule_id, "tier": "T0", "step": r.step, "text": r.description})
                if r.source_doc_id:
                    doc_ids.append(r.source_doc_id)
            elif pid in self.t1_facts:
                f = self.t1_facts[pid]
                key = ("T1", f.fact_id)
                if key not in seen_keys:
                    seen_keys.add(key)
                    excerpts.append(
                        {
                            "id": f.fact_id,
                            "tier": "T1",
                            "step": f.step,
                            "fact_key": f.fact_key,
                            "version": f.version,
                            "status": f.status,
                            "text": f.source_excerpt or f.value_summary,
                        }
                    )
                if f.source_doc_id:
                    doc_ids.append(f.source_doc_id)
            elif pid in self.t2_claims:
                c = self.t2_claims[pid]
                rec = self.t2_records.get(c.record_id)
                key = ("T2_CLAIM", c.claim_id)
                if key not in seen_keys:
                    seen_keys.add(key)
                    excerpts.append(
                        {
                            "id": c.claim_id,
                            "tier": "T2_CLAIM",
                            "step": c.step,
                            "speaker": c.speaker,
                            "truth_status": c.truth_status,
                            "raw_quote": rec.raw_quote if rec else c.claim_text,
                            "claim_text": c.claim_text,
                        }
                    )
                if rec and rec.source_doc_id:
                    doc_ids.append(rec.source_doc_id)

        for did in dict.fromkeys(doc_ids):
            if did in self.doc_store:
                d = self.doc_store[did]
                key = ("DOC", did)
                if key not in seen_keys:
                    seen_keys.add(key)
                    excerpts.append(
                        {
                            "id": did,
                            "tier": "RAW_DOC",
                            "step": d["step"],
                            "title": d["title"],
                            "text": d["text"],
                        }
                    )
        return excerpts

    # --- Compact Structured Prompt Rendering ---
    def render_for_prompt(self, include_t2_inferences: bool = True, recent_doc_window: int = 3) -> str:
        """Render T0 pinned at head, T1 active facts, and T2 records/claims/inferences cleanly."""
        lines: List[str] = []
        lines.append("=== [嫌疑人名单] ===")
        for sid, name in self.suspects.items():
            lines.append(f"- {sid}: {name}")

        lines.append("\n=== [T0 不可变规则与物理硬约束 (永不失效)] ===")
        if not self.t0_rules:
            lines.append("(暂无)")
        for r in self.t0_rules.values():
            lines.append(f"- [{r.rule_id}] (Step {r.step}, {r.rule_type}): {r.description} | params={r.structured_params}")

        lines.append("\n=== [T1 当前有效客观事实 (可修订账本)] ===")
        active_facts = self.active_t1_facts()
        if not active_facts:
            lines.append("(暂无)")
        for f in active_facts:
            time_str = f" {f.time_start}-{f.time_end}" if (f.time_start or f.time_end) else ""
            loc_str = f" @{f.location}" if f.location else ""
            ent_str = f" [{f.entity}]" if f.entity else ""
            lines.append(
                f"- [{f.fact_id}] (key={f.fact_key}, v{f.version}, Step {f.step}, ACTIVE){ent_str}{loc_str}{time_str}: {f.value_summary}"
            )

        superseded = [f for f in self.t1_facts.values() if f.status != "ACTIVE"]
        if superseded:
            lines.append("\n=== [T1 已作废/被修订历史事实 (禁止继续作为有效前提)] ===")
            for f in superseded:
                lines.append(
                    f"- [{f.fact_id}] (key={f.fact_key}, v{f.version}, {f.status}, replaced_by={f.superseded_by_id}): {f.value_summary}"
                )

        lines.append("\n=== [T2 证词记录与命题真伪分离区] ===")
        if not self.t2_claims:
            lines.append("(暂无)")
        for c in self.t2_claims.values():
            rec = self.t2_records.get(c.record_id)
            quote = rec.raw_quote if rec else c.claim_text
            time_str = f" {c.time_start}-{c.time_end}" if (c.time_start or c.time_end) else ""
            loc_str = f" @{c.location}" if c.location else ""
            lines.append(
                f"- [{c.claim_id}] (record={c.record_id}, Step {c.step}, 发言人={c.speaker}, 涉及={c.subject_entity}, "
                f"真伪状态={c.truth_status}){loc_str}{time_str}: 声称「{c.claim_text}」 | 原话摘录:「{quote[:100]}」"
            )

        if include_t2_inferences:
            lines.append("\n=== [T2 当前推论与嫌疑人状态] ===")
            active_infs = [i for i in self.t2_inferences.values() if i.status == "ACTIVE"]
            if not active_infs:
                lines.append("(暂无有效推论)")
            for inf in active_infs:
                pres = f" [独立证据保留:{inf.preserved_by_group}]" if inf.preserved_by_group else ""
                lines.append(
                    f"- [{inf.inference_id}] (Step {inf.step}, {inf.subject_suspect} -> {inf.conclusion_type}, "
                    f"support_groups={inf.support_groups}){pres}: {inf.summary}"
                )
            retracted = [i for i in self.t2_inferences.values() if i.status == "RETRACTED"]
            if retracted:
                lines.append("\n--- [已回滚撤销的旧推论] ---")
                for inf in retracted[-8:]:
                    lines.append(
                        f"- [{inf.inference_id}] ({inf.subject_suspect} {inf.conclusion_type}, RETRACTED@Step {inf.retracted_at_step}): {inf.retraction_reason}"
                    )
            lines.append(f"\n当前嫌疑人派生状态: {self.suspect_status_summary()}")

        if recent_doc_window > 0 and self.doc_store:
            recent_docs = sorted(self.doc_store.values(), key=lambda d: d["step"])[-recent_doc_window:]
            lines.append(f"\n=== [最近 {len(recent_docs)} 步原始卷宗窗口] ===")
            for d in recent_docs:
                lines.append(f"[Step {d['step']} {d['doc_id']} - {d['title']}] {d['text']}")

        return "\n".join(lines)

    def snapshot(self) -> Dict[str, Any]:
        return {
            "t0_rules": {k: v.to_dict() for k, v in self.t0_rules.items()},
            "t1_facts": {k: v.to_dict() for k, v in self.t1_facts.items()},
            "t2_records": {k: v.to_dict() for k, v in self.t2_records.items()},
            "t2_claims": {k: v.to_dict() for k, v in self.t2_claims.items()},
            "t2_inferences": {k: v.to_dict() for k, v in self.t2_inferences.items()},
            "suspect_statuses": self.suspect_status_summary(),
        }
