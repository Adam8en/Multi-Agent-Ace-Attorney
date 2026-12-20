"""End-to-end 15-step CourtMem-MAS case orchestrator producing full trace.json logs."""
from __future__ import annotations

import datetime as dt
from typing import Any, Dict, List, Optional

from .agents import run_arbiter, run_extractor, run_final_verdict, run_investigator, run_rereasoner
from .llm_client import HybridLLMClient
from .memory import TieredProvenanceBlackboard
from .schemas import (
    ArbitrationMode,
    ConflictEvent,
    ExperimentMode,
    ImmutableRule,
    Inference,
    RevisableFact,
    RollbackReport,
    TestimonyClaim,
    TestimonyRecord,
)
from .verifier import DeterministicVerifier


def _apply_arbiter_decision(
    bb: TieredProvenanceBlackboard,
    conflict: ConflictEvent,
    decision: Dict[str, Any],
    verifier_tier: str,
    step: int,
) -> List[RollbackReport]:
    reports: List[RollbackReport] = []

    # 1. Handle T1 revision approval
    if conflict.conflict_type == "t1_revision":
        approved = bool(decision.get("approve_t1_revision", False))
        rev_payload = decision.get("revised_t1_fact") or conflict.proposed_payload
        if approved and isinstance(rev_payload, dict) and rev_payload.get("fact_key"):
            fkey = str(rev_payload["fact_key"]).strip()
            new_fact = RevisableFact(
                fact_id=bb.next_id("F"),
                fact_key=fkey,
                version=1,  # overwritten by revise_t1_fact
                step=step,
                value_summary=str(rev_payload.get("value_summary") or conflict.proposed_payload.get("value_summary", "")),
                entity=rev_payload.get("entity"),
                location=rev_payload.get("location"),
                time_start=rev_payload.get("time_start"),
                time_end=rev_payload.get("time_end"),
                structured_value=rev_payload.get("structured_value") or conflict.proposed_payload.get("structured_value") or {},
                status="ACTIVE",
                verified_by=f"arbiter_{verifier_tier}",
                source_doc_id=f"DOC_{step:02d}",
                source_excerpt=str(rev_payload.get("source_excerpt") or conflict.proposed_payload.get("source_excerpt", "")),
            )
            _, rb = bb.revise_t1_fact(
                fact_key=fkey,
                new_fact=new_fact,
                step=step,
                reason=str(decision.get("adjudication_summary") or conflict.description),
            )
            reports.append(rb)

    # 2. Handle explicit T1 invalidations
    for fid in decision.get("invalidate_t1_ids") or []:
        if isinstance(fid, str) and fid in bb.t1_facts:
            rb = bb.invalidate_t1_fact(
                fid, step=step, reason=str(decision.get("adjudication_summary") or conflict.description)
            )
            reports.append(rb)

    # 3. Handle T2 claim truth adjudications (speech record stays intact!)
    for cv in decision.get("claim_verdicts") or []:
        if not isinstance(cv, dict):
            continue
        cid = str(cv.get("claim_id", "")).strip()
        status = str(cv.get("truth_status", "")).upper().strip()
        if cid in bb.t2_claims and status in ("REFUTED", "CORROBORATED", "DISPUTED"):
            rb = bb.adjudicate_claim(
                claim_id=cid,
                new_status=status,  # type: ignore[arg-type]
                step=step,
                adjudicated_by=f"arbiter_{verifier_tier}",
                reason=str(cv.get("reason") or decision.get("adjudication_summary") or ""),
                contradicts_ids=[str(x) for x in (cv.get("contradicts_ids") or []) if x],
            )
            if rb.trigger_ids:
                reports.append(rb)

    return reports


def run_case(
    case_data: Dict[str, Any],
    client: HybridLLMClient,
    mode: ExperimentMode = "hybrid",
    enable_rollback: bool = True,
    arbitration_mode: ArbitrationMode = "blind",
) -> Dict[str, Any]:
    """Execute a complete 15-step case under the specified controlled configuration and return full trace dict."""
    client.reset_logs()
    suspects: Dict[str, str] = case_data["suspects"]
    steps: List[Dict[str, Any]] = case_data["steps"]

    bb = TieredProvenanceBlackboard(
        suspects=suspects,
        enable_rollback=enable_rollback,
        zone_keywords=case_data.get("zone_keywords"),
    )
    verifier = DeterministicVerifier()
    step_traces: List[Dict[str, Any]] = []
    all_conflicts: List[Dict[str, Any]] = []

    for step_obj in steps:
        step_num = int(step_obj["step"])
        doc_id = str(step_obj.get("doc_id") or f"DOC_{step_num:02d}")
        title = str(step_obj.get("title", ""))
        text = str(step_obj["text"])
        bb.register_document(step_num, doc_id, title, text)

        step_calls_start = len(client.call_logs)
        step_conflicts: List[ConflictEvent] = []
        step_arbitrations: List[Dict[str, Any]] = []
        step_rollbacks: List[RollbackReport] = []
        new_facts: List[RevisableFact] = []
        new_claims: List[TestimonyClaim] = []

        # 1. Extractor
        ext_json, ext_raw, ext_rec = run_extractor(client, mode, bb, step_num, doc_id, title, text)

        # 1a. Commit T0 immutable rules
        for r in ext_json.get("t0_rules") or []:
            if not isinstance(r, dict) or not r.get("rule_id") or not r.get("description"):
                continue
            bb.add_t0_rule(
                ImmutableRule(
                    rule_id=str(r["rule_id"]).strip(),
                    step=step_num,
                    rule_type=str(r.get("rule_type") or "physical_constraint"),
                    description=str(r["description"]).strip(),
                    structured_params=r.get("structured_params") if isinstance(r.get("structured_params"), dict) else {},
                    source_doc_id=doc_id,
                )
            )

        # 1b. Separate clean new T1 facts vs T1 revision proposals
        proposed_t1 = [x for x in (ext_json.get("t1_facts") or []) if isinstance(x, dict)]
        clean_t1, rev_conflicts = verifier.check_t1_revisions(bb, proposed_t1, step_num, doc_id, text)

        for item in clean_t1:
            f = RevisableFact(
                fact_id=bb.next_id("F"),
                fact_key=str(item["fact_key"]).strip(),
                version=1,
                step=step_num,
                value_summary=str(item.get("value_summary", "")).strip(),
                entity=item.get("entity"),
                location=item.get("location"),
                time_start=item.get("time_start"),
                time_end=item.get("time_end"),
                structured_value=item.get("structured_value") if isinstance(item.get("structured_value"), dict) else {},
                status="ACTIVE",
                verified_by=f"extractor_{ext_rec.model_tier}",
                source_doc_id=doc_id,
                source_excerpt=str(item.get("source_excerpt", "")),
            )
            bb.add_t1_fact(f)
            new_facts.append(f)

        # 1c. Commit T2 testimonies (separating immutable TestimonyRecord from TestimonyClaim)
        for t_item in ext_json.get("t2_testimonies") or []:
            if not isinstance(t_item, dict):
                continue
            speaker = str(t_item.get("speaker") or "未知证人").strip()
            raw_quote = str(t_item.get("raw_quote") or "").strip()
            rec_id = bb.next_id("TR")
            t_rec = TestimonyRecord(
                record_id=rec_id,
                step=step_num,
                speaker=speaker,
                raw_quote=raw_quote,
                source_doc_id=doc_id,
            )
            claims_for_rec: List[TestimonyClaim] = []
            for c_item in t_item.get("claims") or []:
                if not isinstance(c_item, dict) or not c_item.get("claim_text"):
                    continue
                claim = TestimonyClaim(
                    claim_id=bb.next_id("TC"),
                    record_id=rec_id,
                    step=step_num,
                    speaker=speaker,
                    subject_entity=str(c_item.get("subject_entity") or speaker).strip(),
                    claim_type=str(c_item.get("claim_type") or "observation").strip(),
                    claim_text=str(c_item["claim_text"]).strip(),
                    location=c_item.get("location"),
                    time_start=c_item.get("time_start"),
                    time_end=c_item.get("time_end"),
                    truth_status="UNVERIFIED",
                )
                claims_for_rec.append(claim)
                new_claims.append(claim)
            if raw_quote or claims_for_rec:
                bb.add_testimony(t_rec, claims_for_rec)

        # 2. Arbitrate T1 revision conflicts FIRST (triggers cascading rollback if approved)
        for c in rev_conflicts:
            step_conflicts.append(c)
            arb_json, arb_raw, arb_rec = run_arbiter(client, mode, arbitration_mode, bb, c)
            rbs = _apply_arbiter_decision(bb, c, arb_json, arb_rec.model_tier, step_num)
            step_rollbacks.extend(rbs)
            step_arbitrations.append(
                {
                    "conflict": c.to_dict(),
                    "decision": arb_json,
                    "raw_response": arb_raw,
                    "call_id": arb_rec.call_id,
                    "model_tier": arb_rec.model_tier,
                    "rollbacks": [r.to_dict() for r in rbs],
                }
            )
            # Track newly created revised fact for conflict checks below
            fkey = str(c.proposed_payload.get("fact_key", ""))
            rev_f = bb.active_t1_by_key(fkey)
            if rev_f and rev_f.step == step_num and rev_f not in new_facts:
                new_facts.append(rev_f)

        # 3. Deterministic hard conflict checks (transit violation, temporal overlap, claim vs fact)
        hard_conflicts = verifier.detect_conflicts(bb, new_claims, new_facts, step_num)
        for c in hard_conflicts:
            step_conflicts.append(c)
            arb_json, arb_raw, arb_rec = run_arbiter(client, mode, arbitration_mode, bb, c)
            rbs = _apply_arbiter_decision(bb, c, arb_json, arb_rec.model_tier, step_num)
            step_rollbacks.extend(rbs)
            step_arbitrations.append(
                {
                    "conflict": c.to_dict(),
                    "decision": arb_json,
                    "raw_response": arb_raw,
                    "call_id": arb_rec.call_id,
                    "model_tier": arb_rec.model_tier,
                    "rollbacks": [r.to_dict() for r in rbs],
                }
            )

        # 4. Re-reasoning pass if cascading rollback retracted any inferences (only when rollback actually retracted!)
        retracted_reports = [r for r in step_rollbacks if r.retracted_inference_ids]
        rereason_output: Optional[Dict[str, Any]] = None
        if retracted_reports:
            rr_json, rr_raw, rr_rec = run_rereasoner(client, mode, bb, step_num, retracted_reports)
            rereason_output = {"parsed": rr_json, "raw": rr_raw, "call_id": rr_rec.call_id}
            for inf_item in rr_json.get("inferences") or []:
                if not isinstance(inf_item, dict):
                    continue
                subj = str(inf_item.get("subject_suspect", "")).strip()
                ctype = str(inf_item.get("conclusion_type", "")).strip()
                if subj in suspects and ctype in ("CLEARED", "ACTIVE_SUSPECT", "IMPLICATED"):
                    bb.add_inference(
                        Inference(
                            inference_id=bb.next_id("INF"),
                            step=step_num,
                            subject_suspect=subj,
                            conclusion_type=ctype,  # type: ignore[arg-type]
                            summary=str(inf_item.get("summary", "")).strip(),
                            support_groups=inf_item.get("support_groups") or [],
                            author_model=rr_rec.model_id,
                        )
                    )

        # 5. Routine Investigator step
        events_summary = (
            f"新增 T1 事实 {len(new_facts)} 条, 新增 T2 证词命题 {len(new_claims)} 条, "
            f"触发冲突仲裁 {len(step_conflicts)} 次, 级联撤销推论 {sum(len(r.retracted_inference_ids) for r in step_rollbacks)} 条。"
        )
        inv_json, inv_raw, inv_rec = run_investigator(client, mode, bb, step_num, events_summary)
        for inf_item in inv_json.get("inferences") or []:
            if not isinstance(inf_item, dict):
                continue
            subj = str(inf_item.get("subject_suspect", "")).strip()
            ctype = str(inf_item.get("conclusion_type", "")).strip()
            if subj in suspects and ctype in ("CLEARED", "ACTIVE_SUSPECT", "IMPLICATED"):
                bb.add_inference(
                    Inference(
                        inference_id=bb.next_id("INF"),
                        step=step_num,
                        subject_suspect=subj,
                        conclusion_type=ctype,  # type: ignore[arg-type]
                        summary=str(inf_item.get("summary", "")).strip(),
                        support_groups=inf_item.get("support_groups") or [],
                        author_model=inv_rec.model_id,
                    )
                )

        all_conflicts.extend([c.to_dict() for c in step_conflicts])
        print(
            f"    [Step {step_num:02d}/{len(steps)}] conflicts={len(step_conflicts)} "
            f"retracted={sum(len(r.retracted_inference_ids) for r in step_rollbacks)} "
            f"statuses={bb.suspect_status_summary()}",
            flush=True,
        )
        step_traces.append(
            {
                "step": step_num,
                "doc_id": doc_id,
                "title": title,
                "extractor": {"parsed": ext_json, "raw": ext_raw, "call_id": ext_rec.call_id},
                "conflicts": [c.to_dict() for c in step_conflicts],
                "arbitrations": step_arbitrations,
                "rollbacks": [r.to_dict() for r in step_rollbacks],
                "rereasoning": rereason_output,
                "investigator": {"parsed": inv_json, "raw": inv_raw, "call_id": inv_rec.call_id},
                "step_call_ids": [c.call_id for c in client.call_logs[step_calls_start:]],
                "memory_snapshot": bb.snapshot(),
            }
        )

    # 6. Final Verdict Gate after Step 15
    statuses = bb.suspect_status_summary()
    non_cleared = [sid for sid, st in statuses.items() if st != "CLEARED"]
    disputed_claims = [c.claim_id for c in bb.t2_claims.values() if c.truth_status == "DISPUTED"]
    had_revisions = any(f.version > 1 for f in bb.t1_facts.values())

    escalate_final = (len(non_cleared) != 1) or bool(disputed_claims) or had_revisions
    gate_reasons: List[str] = []
    if len(non_cleared) != 1:
        gate_reasons.append(f"remaining_non_cleared_suspects={non_cleared}")
    if disputed_claims:
        gate_reasons.append(f"disputed_claims={disputed_claims}")
    if had_revisions:
        gate_reasons.append("case_contained_t1_revisions")
    gate_reason = "final_verdict_gate:" + (",".join(gate_reasons) if gate_reasons else "single_suspect_routine")

    verdict_json, verdict_raw, verdict_rec = run_final_verdict(
        client=client,
        mode=mode,
        arbitration_mode=arbitration_mode,
        bb=bb,
        total_steps=len(steps),
        escalated=escalate_final,
        gate_reason=gate_reason,
    )

    return {
        "schema_version": "courtmem_trace_v1",
        "timestamp": dt.datetime.now().astimezone().isoformat(),
        "case_id": case_data["case_id"],
        "case_title": case_data["title"],
        "config": {
            "mode": mode,
            "enable_rollback": enable_rollback,
            "arbitration_mode": arbitration_mode,
            "small_model_id": client.small_model_id,
            "large_model_id": client.large_model_id,
            "small_enable_thinking": client.small_enable_thinking,
        },
        "usage_summary": client.usage_summary(),
        "total_conflicts_triggered": len(all_conflicts),
        "rollback_history": [r.to_dict() for r in bb.rollback_history],
        "final_verdict": {
            "parsed": verdict_json,
            "raw": verdict_raw,
            "call_id": verdict_rec.call_id,
            "model_tier": verdict_rec.model_tier,
            "escalated": escalate_final,
            "gate_reason": gate_reason,
        },
        "llm_calls": [c.to_dict() for c in client.call_logs],
        "steps": step_traces,
        "final_memory": bb.snapshot(),
    }
