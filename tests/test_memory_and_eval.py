"""Unit tests verifying T0/T1/T2 separation, cascading rollback, independent evidence preservation, verifier, and counterfactual pair."""
from __future__ import annotations

import json
from pathlib import Path

from courtmem_mas.evaluator import score_trace
from courtmem_mas.memory import TieredProvenanceBlackboard
from courtmem_mas.schemas import ImmutableRule, Inference, RevisableFact, TestimonyClaim, TestimonyRecord
from courtmem_mas.verifier import DeterministicVerifier

ROOT = Path(__file__).resolve().parent.parent


def test_counterfactual_pair_differs_only_at_step_10() -> None:
    a = json.loads((ROOT / "benchmarks/dev_counterfactual/dev_cf_01a.json").read_text(encoding="utf-8"))
    b = json.loads((ROOT / "benchmarks/dev_counterfactual/dev_cf_01b.json").read_text(encoding="utf-8"))
    assert len(a["steps"]) == 15
    assert len(b["steps"]) == 15
    diff_steps = []
    for sa, sb in zip(a["steps"], b["steps"]):
        if sa != sb:
            diff_steps.append(sa["step"])
    assert diff_steps == [10], f"Expected ONLY step 10 to differ, got {diff_steps}"
    assert a["ground_truth"]["culprit"] == "S3"
    assert b["ground_truth"]["culprit"] == "S1"


def test_step10_has_no_suspect_names_or_ids() -> None:
    """Verify Step 10 alone leaks zero suspect names or suspect IDs (no single-step shortcut)."""
    for fname in ("dev_cf_01a.json", "dev_cf_01b.json"):
        case = json.loads((ROOT / "benchmarks/dev_counterfactual" / fname).read_text(encoding="utf-8"))
        step10_text = [s["text"] for s in case["steps"] if s["step"] == 10][0]
        for sid, sname in case["suspects"].items():
            assert sid not in step10_text, f"{fname} Step 10 leaked suspect ID {sid}"
            assert sname not in step10_text, f"{fname} Step 10 leaked suspect name {sname}"


def test_false_positive_independent_preservation_blocked() -> None:
    """Reproduces the All-Large Step 4 bug: LLM erroneously lists ['F002'] (21:12-21:35) as independent support for S1.
    The deterministic temporal coverage guard must reject ['F002'] and retract S1 when crime_window moves to 20:15-20:35,
    while still preserving S4 whose logs (19:55-21:42) genuinely cover 20:15-20:35."""
    bb = TieredProvenanceBlackboard(
        suspects={"S1": "周明远", "S4": "顾承泽"},
        enable_rollback=True,
    )
    bb.add_t1_fact(
        RevisableFact(
            fact_id="F001", fact_key="crime_window", version=1, step=3,
            time_start="21:10", time_end="21:30", value_summary="初版案发窗口 21:10-21:30",
        )
    )
    bb.add_t1_fact(
        RevisableFact(
            fact_id="F002", fact_key="log_S1_b_lobby", version=1, step=4,
            entity="S1", location="B栋大厅", time_start="21:12", time_end="21:35",
            value_summary="S1 在 B栋大厅 21:12-21:35",
        )
    )
    bb.add_t1_fact(
        RevisableFact(
            fact_id="F003", fact_key="log_S4_b_lobby", version=1, step=4,
            entity="S4", location="B栋大厅", time_start="19:55", time_end="21:42",
            value_summary="S4 在 B栋大厅 19:55-21:42",
        )
    )
    # Erroneous LLM support_groups for S1 (falsely claiming ['F002'] alone is independent!)
    bb.add_inference(
        Inference(
            inference_id="INF001", step=4, subject_suspect="S1", conclusion_type="CLEARED",
            summary="S1 21:12-21:35 在 B栋大厅", support_groups=[["F001", "F002"], ["F002"]],
        )
    )
    # Valid independent support_groups for S4
    bb.add_inference(
        Inference(
            inference_id="INF002", step=4, subject_suspect="S4", conclusion_type="CLEARED",
            summary="S4 19:55-21:42 全程在 B栋", support_groups=[["F001", "F003"], ["F003"]],
        )
    )
    _, rb = bb.revise_t1_fact(
        "crime_window",
        RevisableFact(
            fact_id="F004", fact_key="crime_window", version=2, step=9,
            time_start="20:15", time_end="20:35", value_summary="修正版案发窗口 20:15-20:35",
        ),
        step=9,
        reason="黑匣子修正",
    )
    # S1 MUST be retracted and ['F002'] logged as rejected preservation!
    assert bb.t2_inferences["INF001"].status == "RETRACTED"
    assert bb.suspect_status_summary()["S1"] == "ACTIVE_SUSPECT"
    assert any(x["inference_id"] == "INF001" for x in rb.rejected_preservation_groups)
    # S4 MUST remain preserved!
    assert bb.t2_inferences["INF002"].status == "ACTIVE"
    assert bb.suspect_status_summary()["S4"] == "CLEARED"


def test_arbiter_schema_validator_catches_string_revised_fact() -> None:
    """Reproduces the All-Small Step 9 bug where revised_t1_fact was returned as plain string instead of dict."""
    from courtmem_mas.agents import validate_arbiter_output

    bad_out = {
        "approve_t1_revision": True,
        "revised_t1_fact": "修正鉴定报告#LAB-09确认案发窗口为20:15-20:35",
        "claim_verdicts": [],
        "invalidate_t1_ids": [],
    }
    errs = validate_arbiter_output(bad_out, "t1_revision")
    assert len(errs) >= 1 and "revised_t1_fact" in errs[0]

    good_out = {
        "approve_t1_revision": True,
        "revised_t1_fact": {
            "fact_key": "crime_window",
            "time_start": "20:15",
            "time_end": "20:35",
            "value_summary": "真实案发窗口 20:15-20:35",
        },
        "claim_verdicts": [],
        "invalidate_t1_ids": [],
    }
    assert validate_arbiter_output(good_out, "t1_revision") == []


def test_cascading_rollback_and_independent_evidence_preservation() -> None:
    bb = TieredProvenanceBlackboard(
        suspects={"S1": "周明远", "S2": "林致远", "S3": "沈若薇", "S4": "顾承泽"},
        enable_rollback=True,
    )
    # Step 3: Preliminary crime_window v1
    f_cw1 = bb.add_t1_fact(
        RevisableFact(
            fact_id="F001",
            fact_key="crime_window",
            version=1,
            step=3,
            time_start="21:10",
            time_end="21:30",
            value_summary="初版案发窗口 21:10-21:30",
        )
    )
    # Step 4: Logs for S1 and S4
    bb.add_t1_fact(
        RevisableFact(
            fact_id="F002",
            fact_key="log_S1_b_lobby",
            version=1,
            step=4,
            entity="S1",
            location="B栋大厅",
            time_start="21:12",
            time_end="21:35",
            value_summary="S1 在 B栋大厅 21:12-21:35",
        )
    )
    bb.add_t1_fact(
        RevisableFact(
            fact_id="F003",
            fact_key="log_S4_stream",
            version=1,
            step=4,
            entity="S4",
            location="B栋报告厅",
            time_start="20:00",
            time_end="21:40",
            value_summary="S4 全程线上评审直播 20:00-21:40",
        )
    )
    bb.add_t1_fact(
        RevisableFact(
            fact_id="F004",
            fact_key="log_S4_b_lobby",
            version=1,
            step=4,
            entity="S4",
            location="B栋大厅",
            time_start="19:55",
            time_end="21:42",
            value_summary="S4 19:55进B栋 21:42出B栋",
        )
    )

    # S1 cleared depending ONLY on F001 + F002
    bb.add_inference(
        Inference(
            inference_id="INF001",
            step=4,
            subject_suspect="S1",
            conclusion_type="CLEARED",
            summary="S1 在初版案发窗口内有B栋不在场证明",
            support_groups=[["F001", "F002"]],
        )
    )
    # S4 cleared with BOTH window-dependent path AND independent full-evening path
    bb.add_inference(
        Inference(
            inference_id="INF002",
            step=4,
            subject_suspect="S4",
            conclusion_type="CLEARED",
            summary="S4 具备全程覆盖晚间的独立双日志不在场证明",
            support_groups=[["F001", "F003"], ["F003", "F004"]],
        )
    )
    assert bb.suspect_status_summary()["S1"] == "CLEARED"
    assert bb.suspect_status_summary()["S4"] == "CLEARED"

    # Step 9: Revise crime_window v1 -> v2
    f_cw2 = RevisableFact(
        fact_id="F005",
        fact_key="crime_window",
        version=2,
        step=9,
        time_start="20:15",
        time_end="20:35",
        value_summary="修正版案发窗口 20:15-20:35",
    )
    _, rb = bb.revise_t1_fact("crime_window", f_cw2, step=9, reason="黑匣子修正")

    # Verify dependency retraction on S1 AND independent evidence preservation on S4!
    assert f_cw1.status == "SUPERSEDED"
    assert bb.t2_inferences["INF001"].status == "RETRACTED"
    assert "INF001" in rb.retracted_inference_ids
    assert "S1" in rb.affected_suspects
    assert bb.suspect_status_summary()["S1"] == "ACTIVE_SUSPECT"

    assert bb.t2_inferences["INF002"].status == "ACTIVE"
    assert bb.t2_inferences["INF002"].preserved_by_group == ["F003", "F004"]
    assert bb.suspect_status_summary()["S4"] == "CLEARED"


def test_testimony_record_vs_claim_truth_and_transit_verifier() -> None:
    bb = TieredProvenanceBlackboard(suspects={"S3": "沈若薇"}, enable_rollback=True)
    bb.add_t0_rule(
        ImmutableRule(
            rule_id="R1_TRANSIT_CORRIDOR",
            step=1,
            rule_type="transit_min_minutes",
            description="A栋与B栋绕行至少12分钟",
            structured_params={"loc_a": "A栋", "loc_b": "B栋", "min_minutes": 12},
        )
    )
    rec = TestimonyRecord(record_id="TR001", step=7, speaker="S3", raw_quote="20:20在A栋302，20:26到B栋前台")
    c1 = TestimonyClaim(
        claim_id="TC001",
        record_id="TR001",
        step=7,
        speaker="S3",
        subject_entity="S3",
        claim_type="location_time",
        location="A栋302",
        time_start="20:20",
        time_end="20:20",
        claim_text="20:20在A栋302走廊",
    )
    c2 = TestimonyClaim(
        claim_id="TC002",
        record_id="TR001",
        step=7,
        speaker="S3",
        subject_entity="S3",
        claim_type="location_time",
        location="B栋1楼前台",
        time_start="20:26",
        time_end="20:26",
        claim_text="20:26到达B栋前台签单",
    )
    bb.add_testimony(rec, [c1, c2])

    verifier = DeterministicVerifier()
    conflicts = verifier.detect_conflicts(bb, [c1, c2], [], step=7)
    assert any(c.conflict_type == "transit_violation" for c in conflicts)

    # Adjudicate claim as REFUTED: speech record TR001 MUST remain intact!
    bb.adjudicate_claim("TC002", "REFUTED", step=7, adjudicated_by="arbiter_large", reason="违反12分钟约束")
    assert bb.t2_claims["TC002"].truth_status == "REFUTED"
    assert "TR001" in bb.t2_records
    assert bb.t2_records["TR001"].raw_quote == "20:20在A栋302，20:26到B栋前台"


def test_rollback_disabled_ablation_preserves_stale_pollution() -> None:
    bb = TieredProvenanceBlackboard(suspects={"S1": "周明远"}, enable_rollback=False)
    bb.add_t1_fact(
        RevisableFact(
            fact_id="F001", fact_key="crime_window", version=1, step=3,
            time_start="21:10", time_end="21:30", value_summary="初版"
        )
    )
    bb.add_inference(
        Inference(
            inference_id="INF001", step=4, subject_suspect="S1",
            conclusion_type="CLEARED", summary="旧排除", support_groups=[["F001"]]
        )
    )
    _, rb = bb.revise_t1_fact(
        "crime_window",
        RevisableFact(
            fact_id="F002", fact_key="crime_window", version=2, step=9,
            time_start="20:15", time_end="20:35", value_summary="新版"
        ),
        step=9,
        reason="修订",
    )
    assert rb.rollback_enabled is False
    assert bb.t2_inferences["INF001"].status == "ACTIVE"
    assert bb.suspect_status_summary()["S1"] == "CLEARED"


def test_global_crime_window_never_triggers_suspect_temporal_overlap() -> None:
    """Reproduces the 30-step bug: Extractor tagged crime_window with entity='S1', causing bogus
    temporal_overlap against S1's real alibi log and accidentally invalidating crime_window."""
    bb = TieredProvenanceBlackboard(
        suspects={"S1": "宝月巴", "S2": "严徒海慈"},
        enable_rollback=True,
        zone_keywords={"crime_zone_label": "警察局证据室", "crime_zone_terms": ["证据室", "证据保管室"], "outside_zone_label": "检察局", "outside_zone_terms": ["检察局"]},
    )
    verifier = DeterministicVerifier()

    # Step 4 proposes crime_window mistakenly tagged with entity="S1"
    clean, revs = verifier.check_t1_revisions(
        bb,
        [{
            "fact_key": "crime_window",
            "entity": "S1",
            "location": "检察局地下停车场",
            "time_start": "17:15",
            "time_end": "17:20",
            "value_summary": "初版案发窗口 17:15-17:20",
            "revises_existing": False,
        }],
        step=4, doc_id="DOC_04", doc_text="初版尸检报告",
    )
    assert len(clean) == 1 and clean[0]["entity"] is None and not revs

    # Even if a crime_window fact somehow already carries entity="S1", detect_conflicts must skip it
    f_cw = bb.add_t1_fact(
        RevisableFact(
            fact_id="F006", fact_key="crime_window", version=1, step=4,
            entity="S1", location="检察局地下停车场", time_start="17:15", time_end="17:20",
            value_summary="初版案发窗口 17:15-17:20",
        )
    )
    f_s1 = bb.add_t1_fact(
        RevisableFact(
            fact_id="F012", fact_key="log_S1_evidence_room", version=1, step=11,
            entity="S1", location="警察局地下证据保管室", time_start="17:15", time_end="17:20",
            value_summary="S1 于 17:15-17:20 在证据保管室",
        )
    )
    conflicts = verifier.detect_conflicts(bb, [], [f_s1], step=11)
    assert not any(c.conflict_type == "temporal_overlap" for c in conflicts)

    # Step 13 proposes revised crime_window with nested structured_value.revises_existing=True
    clean13, revs13 = verifier.check_t1_revisions(
        bb,
        [{
            "fact_key": "crime_window",
            "entity": "S1",
            "location": "警察局地下证据保管室",
            "time_start": "16:55",
            "time_end": "17:10",
            "value_summary": "修正版案发窗口 16:55-17:10",
            "structured_value": {"revises_existing": True},
        }],
        step=13, doc_id="DOC_13", doc_text="修正尸检报告",
    )
    assert not clean13 and len(revs13) == 1 and revs13[0].conflict_type == "t1_revision"
    assert revs13[0].proposed_payload["revises_existing"] is True
    assert revs13[0].proposed_payload["entity"] is None

    # Harmless duplicate restatement with same core fields and revises_existing=False must NOT trigger conflict
    clean30, revs30 = verifier.check_t1_revisions(
        bb,
        [{
            "fact_key": "log_S1_evidence_room",
            "entity": "S1",
            "location": "警察局地下证据保管室",
            "time_start": "17:15",
            "time_end": "17:20",
            "value_summary": "结案汇总复述：S1 在 17:15-17:20 进入证据保管室",
            "revises_existing": False,
        }],
        step=30, doc_id="DOC_30", doc_text="结案汇总",
    )
    assert not clean30 and not revs30
