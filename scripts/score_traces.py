#!/usr/bin/env python3
"""Standalone deterministic auto-scorer for any CourtMem-MAS trace.json file."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from courtmem_mas.evaluator import score_trace


def main() -> None:
    parser = argparse.ArgumentParser(description="Score CourtMem-MAS trace.json files deterministically.")
    parser.add_argument("--cases-dir", default=str(ROOT / "benchmarks/dev_counterfactual"))
    parser.add_argument("traces", nargs="+", help="One or more trace_*.json paths.")
    args = parser.parse_args()

    cases_by_id: Dict[str, dict] = {}
    for p in Path(args.cases_dir).glob("*.json"):
        d = json.loads(p.read_text(encoding="utf-8"))
        if "case_id" in d:
            cases_by_id[d["case_id"]] = d

    rows = []
    for tpath in args.traces:
        trace = json.loads(Path(tpath).read_text(encoding="utf-8"))
        cid = trace["case_id"]
        if cid not in cases_by_id:
            raise SystemExit(f"Case {cid} not found in {args.cases_dir}")
        res = score_trace(cases_by_id[cid], trace)
        rows.append({"trace": Path(tpath).name, **res})

    print(json.dumps(rows, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
