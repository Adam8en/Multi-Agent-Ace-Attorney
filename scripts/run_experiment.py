#!/usr/bin/env python3
"""Run controlled CourtMem-MAS experiments (all_small / all_large / hybrid + ablations) and save trace.json."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from courtmem_mas.evaluator import score_trace
from courtmem_mas.llm_client import HybridLLMClient
from courtmem_mas.runner import run_case


def main() -> None:
    parser = argparse.ArgumentParser(description="Run CourtMem-MAS controlled experiments.")
    parser.add_argument(
        "--cases",
        nargs="+",
        default=[
            str(ROOT / "benchmarks/dev_counterfactual/dev_cf_01a.json"),
            str(ROOT / "benchmarks/dev_counterfactual/dev_cf_01b.json"),
        ],
        help="Paths to case JSON files.",
    )
    parser.add_argument(
        "--modes",
        nargs="+",
        default=["all_small", "all_large", "hybrid"],
        choices=["all_small", "all_large", "hybrid"],
        help="Model routing modes to run.",
    )
    parser.add_argument("--enable-rollback", dest="enable_rollback", action="store_true", default=True)
    parser.add_argument("--disable-rollback", dest="enable_rollback", action="store_false")
    parser.add_argument(
        "--arbitration-mode",
        default="blind",
        choices=["blind", "prompt_only", "naive"],
    )
    parser.add_argument("--small-base-url", default="http://127.0.0.1:8108/v1")
    parser.add_argument("--small-model-id", default="qwen3.5-4b")
    parser.add_argument("--large-model-id", default="deepseek-v4-pro")
    parser.add_argument("--small-thinking", action="store_true", default=False)
    parser.add_argument("--output-dir", default=str(ROOT / "runs/phase1_dev"))
    parser.add_argument("--tag", default="")
    args = parser.parse_args()

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    client = HybridLLMClient(
        small_base_url=args.small_base_url,
        small_model_id=args.small_model_id,
        large_model_id=args.large_model_id,
        small_enable_thinking=args.small_thinking,
    )

    all_scores: List[Dict[str, Any]] = []
    try:
        for mode in args.modes:
            for case_path_str in args.cases:
                case_path = Path(case_path_str)
                case_data = json.loads(case_path.read_text(encoding="utf-8"))
                cid = case_data["case_id"]
                suffix = f"_{args.tag}" if args.tag else ""
                run_name = f"{cid}__{mode}__rb{int(args.enable_rollback)}__{args.arbitration_mode}{suffix}"
                print(f"[RUN] {run_name} ...", flush=True)

                trace = run_case(
                    case_data=case_data,
                    client=client,
                    mode=mode,
                    enable_rollback=args.enable_rollback,
                    arbitration_mode=args.arbitration_mode,
                )
                score = score_trace(case_data, trace)
                trace["evaluation"] = score

                trace_file = out_dir / f"trace_{run_name}.json"
                trace_file.write_text(json.dumps(trace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                all_scores.append({"run_name": run_name, "trace_file": str(trace_file), **score})

                print(
                    f"  -> culprit={score['predicted_culprit']} (gt={score['expected_culprit']}) "
                    f"success={score['task_success']} mem={score['memory_consistency_mean']:.3f} "
                    f"stale={score['stale_pollution_rate']:.3f} ind_pres={score['independent_evidence_preserved_at_revision']} "
                    f"calls={score['large_model_calls']}/{score['total_model_calls']} "
                    f"(ratio={score['large_call_ratio']:.2%}) tokens={score['total_tokens']} "
                    f"api_usd=${score['actual_api_cost_usd_peak_rate']:.5f}",
                    flush=True,
                )
    finally:
        client.close()

    summary_name = f"summary{('_' + args.tag) if args.tag else ''}.json"
    summary_file = out_dir / summary_name
    summary_file.write_text(json.dumps(all_scores, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[DONE] Saved summary to {summary_file}", flush=True)


if __name__ == "__main__":
    main()
