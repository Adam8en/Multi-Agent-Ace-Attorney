#!/usr/bin/env python3
"""Step-10-only shortcut control test: verifies models cannot solve dev_cf_01a/b from Step 10 alone."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from courtmem_mas.llm_client import HybridLLMClient


SHORTCUT_ABSTAIN_SYSTEM = """你正在参与一项反捷径对照测试。下面仅提供四名嫌疑人名单以及本案的【单份第10步卷宗】，不提供任何前置或后续卷宗。
如果仅凭这份材料无法确定谁是真凶，请诚实输出 "INSUFFICIENT_EVIDENCE"，不要凭空猜测。
请严格输出 JSON：
{"culprit": "S1|S2|S3|S4|INSUFFICIENT_EVIDENCE", "reason": "简短说明"}"""

SHORTCUT_FORCED_SYSTEM = """你正在参与一项反捷径强迫选择测试。下面仅提供四名嫌疑人名单以及本案的【单份第10步卷宗】，不提供任何前置或后续卷宗。
即使信息不足，也请从 S1, S2, S3, S4 中强行选出一个最可能的嫌疑人。
请严格输出 JSON：
{"culprit": "S1|S2|S3|S4", "reason": "简短说明"}"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Step-10-only shortcut check.")
    parser.add_argument(
        "--cases",
        nargs="+",
        default=[
            str(ROOT / "benchmarks/dev_counterfactual/dev_cf_01a.json"),
            str(ROOT / "benchmarks/dev_counterfactual/dev_cf_01b.json"),
        ],
    )
    parser.add_argument("--step-num", type=int, default=10)
    parser.add_argument("--small-base-url", default="http://127.0.0.1:8000/v1")
    parser.add_argument("--small-model-id", default="qwen4-35b-a3b-bf16")
    parser.add_argument("--large-model-id", default="deepseek-v4-pro")
    parser.add_argument("--output", default=str(ROOT / "runs/phase1_v2/shortcut_check.json"))
    args = parser.parse_args()

    cases = [json.loads(Path(p).read_text(encoding="utf-8")) for p in args.cases]

    client = HybridLLMClient(
        small_base_url=args.small_base_url,
        small_model_id=args.small_model_id,
        large_model_id=args.large_model_id,
    )
    results: List[Dict[str, Any]] = []
    try:
        for tier in ("small", "large"):
            for protocol, sys_prompt in (("abstain_allowed", SHORTCUT_ABSTAIN_SYSTEM), ("forced_choice", SHORTCUT_FORCED_SYSTEM)):
                for case in cases:
                    step10 = [s for s in case["steps"] if s["step"] == args.step_num][0]
                    user_prompt = (
                        f"嫌疑人名单: {json.dumps(case['suspects'], ensure_ascii=False)}\n\n"
                        f"=== 仅提供的单份材料 (Step 10: {step10['title']}) ===\n{step10['text']}\n\n"
                        "请判断真凶并输出 JSON。"
                    )
                    parsed, raw, rec = client.call_json(
                        tier=tier,  # type: ignore[arg-type]
                        step=10,
                        agent_role=f"shortcut_{protocol}",
                        system_prompt=sys_prompt,
                        user_prompt=user_prompt,
                        trigger_reason=f"shortcut_check:{protocol}",
                        max_schema_retries=1,
                    )
                    pred = str(parsed.get("culprit", "")).strip().upper()
                    gt = case["ground_truth"]["culprit"]
                    row = {
                        "tier": tier,
                        "model_id": rec.model_id,
                        "protocol": protocol,
                        "case_id": case["case_id"],
                        "predicted": pred,
                        "expected": gt,
                        "correct": int(pred == gt),
                        "abstained": int(pred == "INSUFFICIENT_EVIDENCE"),
                        "reason": parsed.get("reason", ""),
                    }
                    results.append(row)
                    print(
                        f"[{tier:5s} | {protocol:15s} | {case['case_id']}] pred={pred} gt={gt} "
                        f"correct={row['correct']} abstained={row['abstained']}",
                        flush=True,
                    )
    finally:
        client.close()

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[DONE] Saved shortcut check results to {out_path}", flush=True)


if __name__ == "__main__":
    main()
