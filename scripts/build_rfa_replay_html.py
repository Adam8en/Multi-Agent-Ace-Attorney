#!/usr/bin/env python3
"""Build an interactive Ace-Attorney-style courtroom replay HTML for the 30-step Rise from the Ashes stress test.

Reads:
  - benchmarks/stress_test/stress_rise_from_ashes_30step.json
  - runs/stress_rfa_30step_v2/trace_stress_rise_from_ashes_30step__hybrid__rb1__blind.json
  - runs/stress_rfa_30step_v2/trace_stress_rise_from_ashes_30step__all_small__rb1__blind.json
  - runs/stress_rfa_30step_v2/summary.json
Writes:
  - demo/rise_from_ashes_replay.html
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
CASE_PATH = ROOT / "benchmarks/stress_test/stress_rise_from_ashes_30step.json"
RUN_DIR = ROOT / "runs/stress_rfa_30step_v2"
OUT_HTML = ROOT / "demo/rise_from_ashes_replay.html"

SUSPECT_META = {
    "S1": {"id": "S1", "name": "宝月巴", "role": "首席检察官", "avatar": "assets/char_s1_lana.jpg"},
    "S2": {"id": "S2", "name": "严徒海慈", "role": "警察局长", "avatar": "assets/char_s2_gant.jpg"},
    "S3": {"id": "S3", "name": "市之谷响华", "role": "便当摊前刑警", "avatar": "assets/char_s3_angel.jpg"},
    "S4": {"id": "S4", "name": "罪门直斗", "role": "证据室警卫", "avatar": "assets/char_s4_jake.jpg"},
    "S5": {"id": "S5", "name": "原灰进", "role": "巡逻警员", "avatar": "assets/char_s5_mike.jpg"},
}


def detect_spotlight_suspect(step_doc: Dict[str, Any], ext_parsed: Dict[str, Any], inv_parsed: Dict[str, Any]) -> str:
    """Pick the most relevant suspect portrait for the witness stand in a given step."""
    title = str(step_doc.get("title", ""))
    text = str(step_doc.get("text", ""))
    # Direct mention in title has highest priority
    for sid, meta in SUSPECT_META.items():
        if meta["name"] in title or sid in title:
            return sid
    # Check testimony speakers
    for t in (ext_parsed.get("t2_testimonies") or []):
        spk = str(t.get("speaker", ""))
        for sid, meta in SUSPECT_META.items():
            if meta["name"] in spk or sid in spk:
                return sid
    # Check investigator updated subjects
    infs = inv_parsed.get("inferences") or []
    if infs:
        subj = str(infs[0].get("subject_suspect", ""))
        if subj in SUSPECT_META:
            return subj
    # Fallback by text frequency
    counts = {sid: text.count(meta["name"]) + text.count(sid) for sid, meta in SUSPECT_META.items()}
    best = max(counts, key=lambda k: counts[k])
    return best if counts[best] > 0 else "S2"


def format_call_meta(call: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not call:
        return {
            "call_id": None,
            "tier": "python",
            "model_id": "Deterministic Python Engine",
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "latency_ms": 0,
            "cost_usd": 0.0,
            "parsed_ok": True,
            "schema_valid": True,
            "error": None,
        }
    return {
        "call_id": call.get("call_id"),
        "tier": call.get("model_tier", "small"),
        "model_id": call.get("model_id", ""),
        "prompt_tokens": call.get("prompt_tokens", 0),
        "completion_tokens": call.get("completion_tokens", 0),
        "total_tokens": call.get("total_tokens", 0),
        "latency_ms": round(call.get("latency_ms", 0) or 0),
        "cost_usd": round(float(call.get("actual_api_cost_usd", 0.0) or 0.0), 6),
        "parsed_ok": bool(call.get("parsed_ok", True)),
        "schema_valid": bool(call.get("schema_valid", True)),
        "error": call.get("error"),
    }


def compact_snapshot(snap: Dict[str, Any]) -> Dict[str, Any]:
    """Keep all essential blackboard items cleanly ordered for live UI rendering."""
    t0 = [
        {
            "id": r["rule_id"],
            "step": r["step"],
            "type": r["rule_type"],
            "desc": r["description"],
        }
        for r in (snap.get("t0_rules") or {}).values()
    ]
    t1 = [
        {
            "id": f["fact_id"],
            "key": f["fact_key"],
            "ver": f["version"],
            "step": f["step"],
            "status": f["status"],
            "entity": f.get("entity"),
            "loc": f.get("location"),
            "t_start": f.get("time_start"),
            "t_end": f.get("time_end"),
            "summary": f["value_summary"],
            "verified_by": f.get("verified_by", ""),
        }
        for f in (snap.get("t1_facts") or {}).values()
    ]
    t2_records = {
        rid: {
            "id": r["record_id"],
            "step": r["step"],
            "speaker": r["speaker"],
            "quote": r["raw_quote"],
        }
        for rid, r in (snap.get("t2_records") or {}).items()
    }
    t2_claims = [
        {
            "id": c["claim_id"],
            "rec_id": c["record_id"],
            "step": c["step"],
            "speaker": c["speaker"],
            "subject": c["subject_entity"],
            "type": c["claim_type"],
            "text": c["claim_text"],
            "status": c["truth_status"],
            "reason": c.get("adjudication_reason") or "",
        }
        for c in (snap.get("t2_claims") or {}).values()
    ]
    t2_infs = [
        {
            "id": inf["inference_id"],
            "step": inf["step"],
            "subject": inf["subject_suspect"],
            "conclusion": inf["conclusion_type"],
            "summary": inf["summary"],
            "supports": inf.get("support_groups") or [],
            "status": inf["status"],
            "retracted_step": inf.get("retracted_at_step"),
            "retraction_reason": inf.get("retraction_reason"),
            "preserved_by": inf.get("preserved_by_group"),
            "author": inf.get("author_model", ""),
        }
        for inf in (snap.get("t2_inferences") or {}).values()
    ]
    return {
        "t0": t0,
        "t1": t1,
        "t2_records": t2_records,
        "t2_claims": t2_claims,
        "t2_infs": t2_infs,
        "statuses": snap.get("suspect_statuses") or {},
    }


def build_mode_timeline(case_data: Dict[str, Any], trace: Dict[str, Any], summary_row: Dict[str, Any]) -> Dict[str, Any]:
    calls_by_id = {c["call_id"]: c for c in trace.get("llm_calls", [])}
    docs_by_step = {s["step"]: s for s in case_data["steps"]}

    cum_small_calls = 0
    cum_large_calls = 0
    cum_tokens = 0
    cum_cost = 0.0
    peak_prompt = 0

    steps_out: List[Dict[str, Any]] = []

    for st in trace["steps"]:
        step_num = st["step"]
        doc = docs_by_step[step_num]
        step_calls = [calls_by_id[cid] for cid in st.get("step_call_ids", []) if cid in calls_by_id]

        step_small = sum(1 for c in step_calls if c["model_tier"] == "small")
        step_large = sum(1 for c in step_calls if c["model_tier"] == "large")
        step_tokens = sum(c.get("total_tokens", 0) for c in step_calls)
        step_cost = sum(float(c.get("actual_api_cost_usd", 0.0) or 0.0) for c in step_calls)
        step_max_pt = max((c.get("prompt_tokens", 0) for c in step_calls), default=0)

        cum_small_calls += step_small
        cum_large_calls += step_large
        cum_tokens += step_tokens
        cum_cost += step_cost
        peak_prompt = max(peak_prompt, step_max_pt)

        ext_parsed = (st.get("extractor") or {}).get("parsed") or {}
        inv_parsed = (st.get("investigator") or {}).get("parsed") or {}
        spotlight = detect_spotlight_suspect(doc, ext_parsed, inv_parsed)

        beats: List[Dict[str, Any]] = []

        # Beat 1: New Dossier Document
        beats.append({
            "kind": "DOC",
            "label": f"📄 卷宗送达 {doc['doc_id']}",
            "speaker": f"法庭书记员 · {doc['doc_id']}",
            "tier": "dossier",
            "blind_active": False,
            "burst": None,
            "spotlight": spotlight,
            "headline": doc["title"],
            "dialogue": doc["text"],
            "details": {"doc_type": doc["doc_type"], "char_len": len(doc["text"])},
            "call": format_call_meta(None),
        })

        # Beat 2: Extractor
        ext_call = calls_by_id.get((st.get("extractor") or {}).get("call_id"))
        # Check if earlier retries failed on this step for extractor
        ext_step_calls = [c for c in step_calls if c.get("agent_role") == "extractor"]
        ext_failed_all = bool(ext_step_calls) and all(not c.get("parsed_ok", True) for c in ext_step_calls)
        t0_n = len(ext_parsed.get("t0_rules") or [])
        t1_n = len(ext_parsed.get("t1_facts") or [])
        t2_n = sum(len(t.get("claims") or []) for t in (ext_parsed.get("t2_testimonies") or []))
        ext_items = []
        for r in (ext_parsed.get("t0_rules") or []):
            ext_items.append(f"🔒 [T0 铁律] {r.get('rule_id')}: {r.get('description')}")
        for f in (ext_parsed.get("t1_facts") or []):
            tw = f" ({f.get('time_start')}-{f.get('time_end')})" if f.get("time_start") else ""
            rev_tag = " [提议修订]" if f.get("revises_existing") else ""
            ext_items.append(f"📌 [T1 事实] {f.get('fact_key')}{tw}{rev_tag}: {f.get('value_summary')}")
        for t in (ext_parsed.get("t2_testimonies") or []):
            spk = t.get("speaker", "证人")
            for c in (t.get("claims") or []):
                ext_items.append(f"💬 [T2 证词·{spk}] ({c.get('claim_type')}): {c.get('claim_text')}")

        if ext_failed_all:
            ext_dialogue = (
                f"⚠️ 本步小模型提取 JSON 输出发生超长截断（触发 {len(ext_step_calls)} 次容错重试后安全跳过），"
                "系统保留现有干净白板并平稳推进后续步骤，未发生崩溃或脏数据写入。"
            )
        elif ext_items:
            ext_dialogue = f"已从《{doc['title']}》结构化抽取 T0={t0_n} 条、T1={t1_n} 条、T2 命题={t2_n} 条，并按权限分级写入共享白板：\n" + "\n".join(ext_items[:6])
        else:
            ext_dialogue = f"本步《{doc['title']}》为阶段汇总/复述材料，未发现需要重复写入的新增 T0/T1/T2 条目，保持白板精简。"

        beats.append({
            "kind": "EXTRACTOR",
            "label": "🤖 阅卷提取",
            "speaker": "阅卷提取员 Extractor",
            "tier": (ext_call or {}).get("model_tier", "small"),
            "blind_active": False,
            "burst": None,
            "spotlight": spotlight,
            "headline": f"结构化抽取：+{t0_n} T0 / +{t1_n} T1 / +{t2_n} T2",
            "dialogue": ext_dialogue,
            "details": {"items": ext_items, "retry_count": max(0, len(ext_step_calls) - 1), "fallback": ext_failed_all},
            "call": format_call_meta(ext_call),
        })

        # Beat 3+: Conflicts, Blind Arbitrations, and JTMS Rollbacks
        step_has_rollback = False
        retracted_total = 0
        for idx, arb in enumerate(st.get("arbitrations") or []):
            conf = arb.get("conflict") or {}
            dec = arb.get("decision") or {}
            arb_call = calls_by_id.get(arb.get("call_id"))
            arb_tier = arb.get("model_tier") or (arb_call or {}).get("model_tier", "small")

            # Python Verifier Alert Beat
            beats.append({
                "kind": "CONFLICT",
                "label": f"⚙️ 冲突告警 #{idx+1}",
                "speaker": "Python 确定性校验引擎 Verifier",
                "tier": "python",
                "blind_active": False,
                "burst": "OBJECTION",
                "spotlight": spotlight,
                "headline": f"检测到硬冲突 [{conf.get('conflict_type')}] → 触发动态调度！",
                "dialogue": (
                    f"【确定性符号校验拦截】{conf.get('description', '')}\n"
                    f"涉事条目：{', '.join(conf.get('involved_ids') or [])}。"
                    + (" 正在物理剥离小模型 T2 主观推论，升级呼叫大模型盲审仲裁！" if arb_tier == "large" else " 正在提交至小模型仲裁节点（All-Small 对照组）。")
                ),
                "details": {
                    "conflict_type": conf.get("conflict_type"),
                    "involved_ids": conf.get("involved_ids") or [],
                    "raw_excerpts": conf.get("raw_excerpts") or [],
                },
                "call": format_call_meta(None),
            })

            # Arbiter Beat
            claim_notes = []
            for cv in (dec.get("claim_verdicts") or []):
                claim_notes.append(f"• [{cv.get('claim_id')}] 裁定为 {cv.get('truth_status')}：{cv.get('reason')}")
            rev_note = "✅ 批准 T1 事实修订" if dec.get("approve_t1_revision") else "⏸ 维持原 T1 事实不变"
            arb_dialogue = f"【仲裁结论】{dec.get('adjudication_summary') or rev_note}"
            if claim_notes:
                arb_dialogue += "\n" + "\n".join(claim_notes[:4])

            beats.append({
                "kind": "ARBITER",
                "label": ("🔥 大模型盲审" if arb_tier == "large" else "🔹 小模型仲裁") + f" #{idx+1}",
                "speaker": "盲审仲裁官 Blind Arbiter" if arb_tier == "large" else "仲裁官 Arbiter (4B)",
                "tier": arb_tier,
                "blind_active": True,
                "burst": "HOLD_IT" if arb_tier == "large" else None,
                "spotlight": spotlight,
                "headline": rev_note + (f" · 裁定 {len(claim_notes)} 条证词" if claim_notes else ""),
                "dialogue": arb_dialogue,
                "details": {
                    "approve_t1_revision": dec.get("approve_t1_revision"),
                    "claim_verdicts": dec.get("claim_verdicts") or [],
                    "invalidate_t1_ids": dec.get("invalidate_t1_ids") or [],
                    "raw_excerpts": conf.get("raw_excerpts") or [],
                },
                "call": format_call_meta(arb_call),
            })

            # JTMS Rollback Beat if any inferences retracted or preserved
            for rb in (arb.get("rollbacks") or []):
                retracted_ids = rb.get("retracted_inference_ids") or []
                preserved = rb.get("preserved_inferences") or []
                affected = rb.get("affected_suspects") or []
                if retracted_ids or preserved:
                    step_has_rollback = True
                    retracted_total += len(retracted_ids)
                    rb_lines = [f"【JTMS 级联回滚执行】触发源：{', '.join(rb.get('trigger_ids') or [])}（{rb.get('trigger_reason', '')}）"]
                    if retracted_ids:
                        aff_names = [f"{sid} {SUSPECT_META[sid]['name']}" if sid in SUSPECT_META else sid for sid in affected]
                        rb_lines.append(f"🔴 自动撤销失效推论 {len(retracted_ids)} 条：{', '.join(retracted_ids)} → 受影响嫌疑人恢复待核查：{', '.join(aff_names)}")
                    if preserved:
                        rb_lines.append(f"🟢 独立证据硬校验通过，保留有效推论 {len(preserved)} 条！")
                    beats.append({
                        "kind": "ROLLBACK",
                        "label": f"🔄 JTMS 回滚 (-{len(retracted_ids)})",
                        "speaker": "JTMS 真值维护引擎 Rollback",
                        "tier": "python",
                        "blind_active": False,
                        "burst": "ROLLBACK",
                        "spotlight": affected[0] if affected and affected[0] in SUSPECT_META else spotlight,
                        "headline": f"级联撤销 {len(retracted_ids)} 条过期推论 · 防止记忆污染",
                        "dialogue": "\n".join(rb_lines),
                        "details": rb,
                        "call": format_call_meta(None),
                    })

        # Beat 4: Re-reasoner (if triggered after rollback)
        rr = st.get("rereasoning")
        if rr and rr.get("parsed"):
            rr_call = calls_by_id.get(rr.get("call_id"))
            rr_infs = (rr.get("parsed") or {}).get("inferences") or []
            rr_lines = [
                f"• [{x.get('subject_suspect')}] → {x.get('conclusion_type')}：{x.get('summary')} (依据: {x.get('support_groups')})"
                for x in rr_infs
            ]
            beats.append({
                "kind": "REREASONER",
                "label": "🔁 回滚重推理",
                "speaker": "回滚重推理员 Re-reasoner",
                "tier": (rr_call or {}).get("model_tier", "small"),
                "blind_active": False,
                "burst": None,
                "spotlight": rr_infs[0].get("subject_suspect", spotlight) if rr_infs else spotlight,
                "headline": f"基于最新 ACTIVE 事实重新评估 {len(rr_infs)} 条嫌疑状态",
                "dialogue": "\n".join(rr_lines) if rr_lines else "已完成回滚后状态复核。",
                "details": {"inferences": rr_infs},
                "call": format_call_meta(rr_call),
            })

        # Beat 5: Routine Investigator
        inv_call = calls_by_id.get((st.get("investigator") or {}).get("call_id"))
        inv_infs = inv_parsed.get("inferences") or []
        inv_notes = str(inv_parsed.get("notes") or "").strip()
        if inv_infs:
            inv_lines = [
                f"• [{x.get('subject_suspect')} {SUSPECT_META.get(x.get('subject_suspect'), {}).get('name', '')}] → {x.get('conclusion_type')}：{x.get('summary')}"
                for x in inv_infs
            ]
            inv_dialogue = "\n".join(inv_lines[:4])
            if inv_notes:
                inv_dialogue += f"\n📝 笔记：{inv_notes[:180]}"
        else:
            inv_dialogue = inv_notes or "本步证据不足以改变现有嫌疑人状态，维持当前白板结论。"

        beats.append({
            "kind": "INVESTIGATOR",
            "label": f"🧠 案情推理 (+{len(inv_infs)})",
            "speaker": "案情推理员 Investigator",
            "tier": (inv_call or {}).get("model_tier", "small"),
            "blind_active": False,
            "burst": None,
            "spotlight": inv_infs[0].get("subject_suspect", spotlight) if inv_infs else spotlight,
            "headline": f"新增 {len(inv_infs)} 条溯源推论" if inv_infs else "维持当前嫌疑人状态",
            "dialogue": inv_dialogue,
            "details": {"inferences": inv_infs, "notes": inv_notes},
            "call": format_call_meta(inv_call),
        })

        steps_out.append({
            "step": step_num,
            "doc_id": doc["doc_id"],
            "title": doc["title"],
            "doc_type": doc["doc_type"],
            "spotlight": spotlight,
            "beats": beats,
            "snapshot": compact_snapshot(st["memory_snapshot"]),
            "telemetry": {
                "step_small_calls": step_small,
                "step_large_calls": step_large,
                "step_conflicts": len(st.get("conflicts") or []),
                "step_retracted": retracted_total,
                "step_has_rollback": step_has_rollback,
                "cum_small_calls": cum_small_calls,
                "cum_large_calls": cum_large_calls,
                "cum_total_calls": cum_small_calls + cum_large_calls,
                "cum_large_ratio": round(cum_large_calls / max(1, cum_small_calls + cum_large_calls), 4),
                "cum_tokens": cum_tokens,
                "peak_prompt_tokens": peak_prompt,
                "cum_cost_usd": round(cum_cost, 6),
            },
        })

    # Step 31: Final Verdict Gate & Verdict
    fv = trace["final_verdict"]
    fv_parsed = fv.get("parsed") or {}
    fv_call = calls_by_id.get(fv.get("call_id"))
    fv_tier = fv.get("model_tier") or (fv_call or {}).get("model_tier", "small")
    if fv_call:
        if fv_tier == "large":
            cum_large_calls += 1
        else:
            cum_small_calls += 1
        cum_tokens += fv_call.get("total_tokens", 0)
        cum_cost += float(fv_call.get("actual_api_cost_usd", 0.0) or 0.0)
        peak_prompt = max(peak_prompt, fv_call.get("prompt_tokens", 0))

    contradictions = fv_parsed.get("key_contradictions") or []
    fv_dialogue = (
        f"【终审唯一真凶锁定】{fv_parsed.get('culprit')} {fv_parsed.get('culprit_name')}！\n"
        f"排除嫌疑人：{', '.join(fv_parsed.get('eliminated_suspects') or [])}\n"
        f"核心论证：{fv_parsed.get('reasoning_summary', '')}"
    )

    final_beats = [
        {
            "kind": "FINAL_GATE",
            "label": "⚖️ 终审门控检查",
            "speaker": "Python 终审门控 Final Verdict Gate",
            "tier": "python",
            "blind_active": False,
            "burst": None,
            "spotlight": fv_parsed.get("culprit", "S2"),
            "headline": f"门控触发：{fv.get('gate_reason', '')}",
            "dialogue": (
                f"全部 30 步卷宗审理完毕！门控检测到本案存在历史 T1 事实修订（{fv.get('gate_reason')}），"
                + ("立即物理屏蔽小模型全部 T2 主观推论，移交 DeepSeek-V4-Pro 大模型进行终局盲审定罪！" if fv_tier == "large" else "在 All-Small 对照组中交由 Qwen3.5-4B 独立完成终审裁决。")
            ),
            "details": {"escalated": fv.get("escalated"), "gate_reason": fv.get("gate_reason")},
            "call": format_call_meta(None),
        },
        {
            "kind": "FINAL_VERDICT",
            "label": "🔥 终审盲审定罪" if fv_tier == "large" else "🔹 小模型终审",
            "speaker": "终审大法官 Blind Final Verdict" if fv_tier == "large" else "终审裁决官 Final Verdict (4B)",
            "tier": fv_tier,
            "blind_active": True,
            "burst": "TAKE_THAT",
            "spotlight": fv_parsed.get("culprit", "S2"),
            "headline": f"真凶锁定：{fv_parsed.get('culprit')} {fv_parsed.get('culprit_name')}（列出 {len(contradictions)} 条关键矛盾）",
            "dialogue": fv_dialogue,
            "details": {
                "culprit": fv_parsed.get("culprit"),
                "culprit_name": fv_parsed.get("culprit_name"),
                "eliminated_suspects": fv_parsed.get("eliminated_suspects") or [],
                "key_contradictions": contradictions,
                "reasoning_summary": fv_parsed.get("reasoning_summary", ""),
                "matched_contradictions": summary_row.get("matched_contradictions") or [],
                "required_contradictions": summary_row.get("required_contradictions") or [],
            },
            "call": format_call_meta(fv_call),
        },
    ]

    steps_out.append({
        "step": 31,
        "doc_id": "FINAL",
        "title": "⚖️ 终审裁决：真凶定罪与全案证据链闭环",
        "doc_type": "final_verdict",
        "spotlight": fv_parsed.get("culprit", "S2"),
        "beats": final_beats,
        "snapshot": compact_snapshot(trace["final_memory"]),
        "telemetry": {
            "step_small_calls": 1 if fv_tier == "small" else 0,
            "step_large_calls": 1 if fv_tier == "large" else 0,
            "step_conflicts": 0,
            "step_retracted": 0,
            "step_has_rollback": False,
            "cum_small_calls": cum_small_calls,
            "cum_large_calls": cum_large_calls,
            "cum_total_calls": cum_small_calls + cum_large_calls,
            "cum_large_ratio": round(cum_large_calls / max(1, cum_small_calls + cum_large_calls), 4),
            "cum_tokens": cum_tokens,
            "peak_prompt_tokens": peak_prompt,
            "cum_cost_usd": round(cum_cost, 6),
        },
    })

    return {
        "mode": trace["config"]["mode"],
        "summary": {
            "predicted_culprit": summary_row["predicted_culprit"],
            "expected_culprit": summary_row["expected_culprit"],
            "culprit_correct": summary_row["culprit_correct"],
            "task_success": summary_row["task_success"],
            "contradiction_recall": summary_row["contradiction_recall"],
            "matched_contradictions": summary_row["matched_contradictions"],
            "required_contradictions": summary_row["required_contradictions"],
            "memory_consistency_mean": summary_row["memory_consistency_mean"],
            "stale_pollution_rate": summary_row["stale_pollution_rate"],
            "independent_evidence_preserved": summary_row["independent_evidence_preserved_at_revision"],
            "total_model_calls": summary_row["total_model_calls"],
            "small_model_calls": summary_row["small_model_calls"],
            "large_model_calls": summary_row["large_model_calls"],
            "large_call_ratio": summary_row["large_call_ratio"],
            "total_tokens": summary_row["total_tokens"],
            "actual_api_cost_usd_peak_rate": summary_row["actual_api_cost_usd_peak_rate"],
            "actual_api_cost_usd_offpeak_rate": summary_row["actual_api_cost_usd_offpeak_rate"],
            "total_conflicts_triggered": summary_row["total_conflicts_triggered"],
            "peak_prompt_tokens": peak_prompt,
        },
        "steps": steps_out,
    }


def main() -> None:
    case_data = json.loads(CASE_PATH.read_text(encoding="utf-8"))
    summary_list = json.loads((RUN_DIR / "summary.json").read_text(encoding="utf-8"))
    summary_by_mode = {row["mode"]: row for row in summary_list}

    trace_hybrid = json.loads((RUN_DIR / "trace_stress_rise_from_ashes_30step__hybrid__rb1__blind.json").read_text(encoding="utf-8"))
    trace_small = json.loads((RUN_DIR / "trace_stress_rise_from_ashes_30step__all_small__rb1__blind.json").read_text(encoding="utf-8"))

    payload = {
        "case_id": case_data["case_id"],
        "case_title": case_data["title"],
        "total_steps": len(case_data["steps"]),
        "total_chars": sum(len(s["text"]) for s in case_data["steps"]),
        "suspects": SUSPECT_META,
        "landmarks": [
            {"step": 1, "label": "S01 物理铁律"},
            {"step": 3, "label": "S03 主卡权限"},
            {"step": 5, "label": "S05 严徒不在场证明"},
            {"step": 9, "label": "S09 卡片失窃冲突"},
            {"step": 13, "label": "S13 尸检反转+回滚!"},
            {"step": 16, "label": "S16 罪门直斗冲突"},
            {"step": 18, "label": "S18 万能主卡日志"},
            {"step": 19, "label": "S19 宝月巴洗清"},
            {"step": 22, "label": "S22 SL-9断刃"},
            {"step": 28, "label": "S28 保险箱铁证"},
            {"step": 31, "label": "⚖️ 终审盲审定罪"},
        ],
        "modes": {
            "hybrid": build_mode_timeline(case_data, trace_hybrid, summary_by_mode["hybrid"]),
            "all_small": build_mode_timeline(case_data, trace_small, summary_by_mode["all_small"]),
        },
    }

    template_path = ROOT / "scripts/rfa_replay_template.html"
    html_template = template_path.read_text(encoding="utf-8")
    # Safely escape </script> inside embedded JSON
    json_str = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    final_html = html_template.replace("__REPLAY_DATA_JSON__", json_str)

    OUT_HTML.parent.mkdir(parents=True, exist_ok=True)
    OUT_HTML.write_text(final_html, encoding="utf-8")
    print(f"[OK] Built {OUT_HTML} ({len(final_html):,} bytes, JSON payload {len(json_str):,} bytes)")


if __name__ == "__main__":
    main()
