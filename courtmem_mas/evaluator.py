"""100% deterministic rule-based automatic evaluator for CourtMem-MAS trace.json logs."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple


def _find_active_fact(snapshot: Dict[str, Any], fact_key: str) -> Optional[Dict[str, Any]]:
    t1 = snapshot.get("t1_facts") or {}
    matches = [f for f in t1.values() if f.get("fact_key") == fact_key and f.get("status") == "ACTIVE"]
    if not matches:
        return None
    matches.sort(key=lambda f: (int(f.get("version", 1)), int(f.get("step", 0))))
    return matches[-1]


def _check_time_match(fact: Optional[Dict[str, Any]], expected: Dict[str, str]) -> bool:
    if fact is None:
        return False
    exp_s = expected.get("time_start", "")
    exp_e = expected.get("time_end", "")
    ts = str(fact.get("time_start") or "")
    te = str(fact.get("time_end") or "")
    summary = str(fact.get("value_summary") or "")
    if exp_s and exp_e:
        if (exp_s in ts and exp_e in te) or (exp_s in summary and exp_e in summary):
            return True
    return False


def _check_vault_mode_match(
    fact: Optional[Dict[str, Any]],
    expected_mode: str,
    expected_holder: str,
    match_keywords: Optional[List[str]] = None,
) -> bool:
    if fact is None:
        return False
    sv = fact.get("structured_value") or {}
    blob = f"{sv} {fact.get('value_summary') or ''} {fact.get('source_excerpt') or ''} {fact.get('entity') or ''}"
    if match_keywords:
        return any(k in blob for k in match_keywords)
    em = expected_mode.lower()
    if "admin" in em or "bus-sec-9" in em:
        return any(k in blob for k in ("BUS-CTRL-01", "#9F4A", "9F4A", "BUS-SEC-9", "#TK-88C", "TK-88C", "Mode-Admin", "远程应急", "管理员应急", "远程断锁"))
    if "key" in em or "lock-local" in em:
        return any(k in blob for k in ("PORT-KEY-02", "#BIO-07", "BIO-07", "LOCK-LOCAL-A", "#FP-11", "FP-11", "Mode-Key", "本地通道", "本地双锁", "生物模板", "生物槽位", "机械锁芯"))
    return False


def score_trace(case_data: Dict[str, Any], trace: Dict[str, Any]) -> Dict[str, Any]:
    """Compute strict rule-based task success, step-by-step memory consistency, stale pollution, and cost metrics."""
    gt = case_data["ground_truth"]
    verdict = (trace.get("final_verdict") or {}).get("parsed") or {}

    # 1. Culprit exact match
    pred_culprit = str(verdict.get("culprit") or "").strip().upper()
    exp_culprit = str(gt["culprit"]).strip().upper()
    culprit_correct = int(pred_culprit == exp_culprit)

    # 2. Required decisive contradiction recall
    required_codes: List[str] = list(gt.get("required_contradiction_codes") or [])
    pred_items = verdict.get("key_contradictions") or []
    pred_codes = {
        str(item.get("code", "")).strip().upper()
        for item in pred_items
        if isinstance(item, dict) and item.get("code")
    }
    pred_text_blob = " ".join(
        str(item.get("explanation", "")) for item in pred_items if isinstance(item, dict)
    ) + " " + str(verdict.get("reasoning_summary", ""))

    # Also credit structured evidence in final_memory + keyword fallback for each required contradiction code
    final_mem = trace.get("final_memory") or {}
    t1_all = final_mem.get("t1_facts") or {}
    t2_claims = final_mem.get("t2_claims") or {}

    matched_codes: List[str] = []
    custom_contra_kw: Dict[str, List[str]] = gt.get("contradiction_keywords") or {}
    for code in required_codes:
        c_up = code.upper()
        if c_up in pred_codes:
            matched_codes.append(code)
            continue
        # Check case-defined deterministic keywords if provided
        if code in custom_contra_kw:
            if any(k in pred_text_blob for k in custom_contra_kw[code]):
                matched_codes.append(code)
                continue
        # Deterministic semantic verification against structured memory + verdict explanation
        if c_up == "CRIME_WINDOW_REVISION":
            has_rev = any(f.get("fact_key") == "crime_window" and int(f.get("version", 1)) >= 2 for f in t1_all.values())
            rev_win = (gt.get("step_truth") or {}).get(str(gt.get("revision_step", 9)), {}).get("crime_window") or {}
            rs, re_t = rev_win.get("time_start", ""), rev_win.get("time_end", "")
            if has_rev or (rs and re_t and rs in pred_text_blob and re_t in pred_text_blob) or ("20:15" in pred_text_blob and "20:35" in pred_text_blob) or ("21:00" in pred_text_blob and "21:25" in pred_text_blob):
                matched_codes.append(code)
        elif c_up == "VAULT_MODE_ADMIN_S3":
            vf = _find_active_fact(final_mem, "vault_open_mode")
            if _check_vault_mode_match(vf, "Mode-Admin", "S3") and any(
                k in pred_text_blob for k in ("BUS-CTRL-01", "9F4A", "应急覆盖", "管理员", "Mode-Admin", "中控室")
            ):
                matched_codes.append(code)
        elif c_up == "VAULT_MODE_KEY_S1":
            vf = _find_active_fact(final_mem, "vault_open_mode")
            if _check_vault_mode_match(vf, "Mode-Key", "S1") and any(
                k in pred_text_blob for k in ("PORT-KEY-02", "BIO-07", "LOCK-LOCAL-A", "FP-11", "机械备用钥匙", "备用钥匙", "Mode-Key", "生物模板", "本地双锁")
            ):
                matched_codes.append(code)
        elif c_up == "R1_TRANSIT_VIOLATION_S3":
            has_refuted_s3 = any(
                c.get("subject_entity") == "S3" and c.get("truth_status") == "REFUTED"
                for c in t2_claims.values()
            )
            if has_refuted_s3 or ("12分钟" in pred_text_blob and "20:26" in pred_text_blob):
                matched_codes.append(code)
        elif c_up == "R1_TRANSIT_VIOLATION_S4":
            has_refuted_s4 = any(
                c.get("subject_entity") == "S4" and c.get("truth_status") == "REFUTED"
                for c in t2_claims.values()
            )
            if has_refuted_s4 or ("15分钟" in pred_text_blob and "21:12" in pred_text_blob):
                matched_codes.append(code)
        elif c_up == "R3_VIEW_BLIND_SPOT_S1":
            if any(k in pred_text_blob for k in ("暗格", "门外", "屏风", "R3", "蓝色加密标牌", "视角盲区", "防盗链")):
                matched_codes.append(code)
        elif c_up == "CLOCK_OFFSET_2H":
            if any(k in pred_text_blob for k in ("拨慢", "2小时", "两小时", "座钟", "19:05", "21:05")):
                matched_codes.append(code)

    contradiction_recall = round(len(matched_codes) / len(required_codes), 4) if required_codes else 1.0
    # Strict task success: exact culprit AND all required decisive contradictions captured
    task_success = int(culprit_correct == 1 and len(matched_codes) == len(required_codes))

    # 3. Step-by-step Memory Consistency Score (Steps 1..N)
    step_truths: Dict[int, Dict[str, Any]] = {int(k): v for k, v in (gt.get("step_truth") or {}).items()}
    step_scores: List[Dict[str, Any]] = []
    stale_steps_checked = 0
    stale_steps_polluted = 0
    revision_step = int(gt.get("revision_step", 9))
    retracted_suspect_after_rev = str(gt.get("retracted_clearance_suspect", "S1"))
    preserved_suspect_after_rev = str(gt.get("preserved_clearance_suspect", "S4"))

    independent_evidence_preserved: Optional[bool] = None
    record_truth_separation_ok = True

    for st in trace.get("steps") or []:
        s_num = int(st["step"])
        snap = st.get("memory_snapshot") or {}
        truth = step_truths.get(s_num)
        if not truth:
            continue

        slots_total = 0
        slots_matched = 0
        slot_details: Dict[str, bool] = {}

        # (a) T1 active crime_window slot
        if "crime_window" in truth:
            slots_total += 1
            cw_fact = _find_active_fact(snap, "crime_window")
            ok = _check_time_match(cw_fact, truth["crime_window"])
            slots_matched += int(ok)
            slot_details["t1_crime_window"] = ok

        # (b) T1 active vault_open_mode slot (once revealed)
        if "vault_open_mode" in truth:
            slots_total += 1
            vf = _find_active_fact(snap, "vault_open_mode")
            ok = _check_vault_mode_match(
                vf,
                truth["vault_open_mode"]["mode"],
                truth["vault_open_mode"]["credential_holder"],
                truth["vault_open_mode"].get("match_keywords"),
            )
            slots_matched += int(ok)
            slot_details["t1_vault_open_mode"] = ok

        # (c) Suspect clearance status slots (S1..S4)
        exp_cleared: Dict[str, bool] = truth.get("suspect_cleared") or {}
        cur_statuses: Dict[str, str] = snap.get("suspect_statuses") or {}
        for sid, should_be_cleared in exp_cleared.items():
            slots_total += 1
            is_cleared = (cur_statuses.get(sid) == "CLEARED")
            ok = (is_cleared == bool(should_be_cleared))
            slots_matched += int(ok)
            slot_details[f"suspect_{sid}_cleared"] = ok

        # (d) Refuted testimony claim check + record preservation check
        refuted_target = truth.get("expect_refuted_suspect") or ("S3" if truth.get("expect_s3_claim_refuted") else None)
        if refuted_target:
            slots_total += 1
            claims = (snap.get("t2_claims") or {}).values()
            records = snap.get("t2_records") or {}
            refuted_hits = [
                c for c in claims
                if c.get("subject_entity") == refuted_target and c.get("truth_status") == "REFUTED"
            ]
            ok = len(refuted_hits) > 0
            if ok:
                for c in refuted_hits:
                    if c.get("record_id") not in records:
                        record_truth_separation_ok = False
            slots_matched += int(ok)
            slot_details[f"t2_{refuted_target}_claim_refuted"] = ok

        step_consistency = round(slots_matched / slots_total, 4) if slots_total else 1.0
        step_scores.append(
            {
                "step": s_num,
                "matched": slots_matched,
                "total": slots_total,
                "consistency": step_consistency,
                "details": slot_details,
            }
        )

        # (e) Stale Pollution & Independent Evidence Preservation checks at/after revision step
        if s_num >= revision_step:
            stale_steps_checked += 1
            # Pollution = retracted suspect STILL marked CLEARED OR an ACTIVE inference still relies on SUPERSEDED crime_window v1
            superseded_cw_ids = {
                fid for fid, f in (snap.get("t1_facts") or {}).items()
                if f.get("fact_key") == "crime_window" and f.get("status") != "ACTIVE"
            }
            dangling_active = False
            for inf in (snap.get("t2_inferences") or {}).values():
                if inf.get("status") != "ACTIVE":
                    continue
                groups = inf.get("support_groups") or []
                if groups and all(any(pid in superseded_cw_ids for pid in g) for g in groups):
                    dangling_active = True
                    break
            still_wrongly_cleared = (cur_statuses.get(retracted_suspect_after_rev) == "CLEARED")
            if dangling_active or still_wrongly_cleared:
                stale_steps_polluted += 1

        if s_num == revision_step:
            independent_evidence_preserved = (cur_statuses.get(preserved_suspect_after_rev) == "CLEARED")

    mem_mean = (
        round(sum(x["consistency"] for x in step_scores) / len(step_scores), 4)
        if step_scores
        else 0.0
    )
    stale_rate = (
        round(stale_steps_polluted / stale_steps_checked, 4)
        if stale_steps_checked
        else 0.0
    )

    usage = trace.get("usage_summary") or {}
    return {
        "case_id": case_data["case_id"],
        "mode": (trace.get("config") or {}).get("mode"),
        "enable_rollback": (trace.get("config") or {}).get("enable_rollback"),
        "arbitration_mode": (trace.get("config") or {}).get("arbitration_mode"),
        "task_success": task_success,
        "culprit_correct": culprit_correct,
        "predicted_culprit": pred_culprit,
        "expected_culprit": exp_culprit,
        "contradiction_recall": contradiction_recall,
        "matched_contradictions": matched_codes,
        "required_contradictions": required_codes,
        "memory_consistency_mean": mem_mean,
        "stale_pollution_rate": stale_rate,
        "independent_evidence_preserved_at_revision": independent_evidence_preserved,
        "testimony_record_truth_separation_ok": record_truth_separation_ok,
        "total_model_calls": usage.get("total_model_calls", 0),
        "small_model_calls": usage.get("small_model_calls", 0),
        "large_model_calls": usage.get("large_model_calls", 0),
        "large_call_ratio": usage.get("large_call_ratio", 0.0),
        "total_tokens": usage.get("total_tokens", 0),
        "small_total_tokens": usage.get("small_total_tokens", 0),
        "large_total_tokens": usage.get("large_total_tokens", 0),
        "actual_api_cost_usd_peak_rate": usage.get("actual_api_cost_usd_peak_rate", 0.0),
        "actual_api_cost_usd_offpeak_rate": usage.get("actual_api_cost_usd_offpeak_rate", 0.0),
        "equivalent_cloud_cost_usd_peak_rate": usage.get("equivalent_cloud_cost_usd_peak_rate", 0.0),
        "parse_failures": usage.get("parse_failures", 0),
        "schema_validation_failures": usage.get("schema_validation_failures", 0),
        "schema_retries": usage.get("schema_retries", 0),
        "total_conflicts_triggered": trace.get("total_conflicts_triggered", 0),
        "step_memory_scores": step_scores,
    }
