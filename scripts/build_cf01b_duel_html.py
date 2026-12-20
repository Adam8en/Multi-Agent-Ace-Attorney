#!/usr/bin/env python3
"""Build a streamlined, high-readability Ace-Attorney-style side-by-side PK replay HTML
for `dev_cf_01b` where All-Small (Qwen3.5-4B) FAILS (convicts S3) and Hybrid (4B + DeepSeek) SUCCEEDS (nails S1).

Reads:
  - benchmarks/dev_counterfactual/dev_cf_01b.json
  - runs/qwen35_4b_dev/trace_dev_cf_01b__all_small__rb1__blind.json
  - runs/qwen35_4b_dev/trace_dev_cf_01b__hybrid__rb1__blind.json
  - runs/qwen35_4b_dev/summary.json
Writes:
  - demo/courtmem_pk_demo.html
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
CASE_PATH = ROOT / "benchmarks/dev_counterfactual/dev_cf_01b.json"
RUN_DIR = ROOT / "runs/qwen35_4b_dev"
OUT_HTML = ROOT / "demo/courtmem_pk_demo.html"

SUSPECTS = {
    "S1": {"id": "S1", "name": "周明远", "role": "实验室副主任（真凶）", "avatar": "assets/char_cf_s1_zhou.jpg"},
    "S2": {"id": "S2", "name": "林致远", "role": "博士后研究员", "avatar": "assets/char_cf_s2_lin.jpg"},
    "S3": {"id": "S3", "name": "沈若薇", "role": "设备运维主管（烟雾弹）", "avatar": "assets/char_cf_s3_shen.jpg"},
    "S4": {"id": "S4", "name": "顾承泽", "role": "学术评委教授", "avatar": "assets/char_cf_s4_gu.jpg"},
}

# Crisp, subtitle-length editorial distillation grounded 100% in the real traces (zero text walls!)
CURATED_STEPS: Dict[int, Dict[str, Any]] = {
    1: {
        "highlight": False,
        "spotlight": "S1",
        "tag": "立案铁律",
        "plot_line": "超导样品失窃！确立 T0 物理铁律：A/B 栋绕行至少 12 分钟，双通道才能开柜。",
        "small_brief": "4B 提取 2 条 T0 铁律，全员 4 人进入待排查。",
        "hybrid_brief": "4B 提取 2 条 T0 铁律，全员 4 人进入待排查（未叫大模型）。",
        "small_flag": None,
        "hybrid_flag": None,
        "burst": None,
        "blind": False,
        "key_facts": ["🔒 R1: A栋↔B栋最少12分钟", "🔒 R2: 仅远程覆写或本地双因子可开柜"],
    },
    2: {
        "highlight": True,
        "spotlight": "S1",
        "tag": "🔑 暗线凭证",
        "plot_line": "凭证档案曝光：S1 周明远独持本地 #BIO-07+钥匙；S3 沈若薇独持远程 #9F4A。",
        "small_brief": "4B 录入凭证表；因 S2/S4 无开柜权限暂标排除。",
        "hybrid_brief": "4B 录入凭证表，将 #BIO-07→S1、#9F4A→S3 写入 T1 记事本（$0）。",
        "small_flag": None,
        "hybrid_flag": "📌 埋下多跳推理暗线",
        "burst": None,
        "blind": False,
        "key_facts": ["📌 S1 独持 #BIO-07 + 备用钥匙", "📌 S3 独持远程令牌 #9F4A", "🔒 R3: 底层芯片日志不可篡改"],
    },
    3: {
        "highlight": False,
        "spotlight": "S1",
        "tag": "初版勘验",
        "plot_line": "初版法医报告按结霜反推：误将案发时间暂定为 21:10–21:30。",
        "small_brief": "4B 写入初版案发时间窗 21:10-21:30。",
        "hybrid_brief": "4B 写入 T1 事实 crime_window v1 = 21:10-21:30。",
        "small_flag": None,
        "hybrid_flag": None,
        "burst": None,
        "blind": False,
        "key_facts": ["📌 crime_window v1: 21:10–21:30（后续将被推翻）"],
    },
    4: {
        "highlight": True,
        "spotlight": "S4",
        "tag": "🕒 虚假清白",
        "plot_line": "B 栋监控显示 S1 在 21:12–21:35 现身大厅；S4 全程 19:55–21:42 在场直播。",
        "small_brief": "4B 按初版窗口把 S1 与 S4 均标为已排除（CLEARED）。",
        "hybrid_brief": "触发冲突由 DeepSeek 盲审，S1 靠初版窗口暂脱身；S4 获独立全程铁证。",
        "small_flag": None,
        "hybrid_flag": "🔥 大模型首次介入 · 挂好依赖链",
        "burst": "HOLD_IT",
        "blind": True,
        "key_facts": ["📌 S1: 21:12–21:35 在B栋（仅覆盖旧窗口）", "📌 S4: 19:55–21:42 全程直播（独立铁证）"],
    },
    5: {
        "highlight": False,
        "spotlight": "S2",
        "tag": "误导证词",
        "plot_line": "保安队长老赵一口咬定 S2 林致远因署名争吵偷走样品。",
        "small_brief": "4B 记入 T2 证词（但把 S3 也误标为排除，全员变 CLEARED）。",
        "hybrid_brief": "4B 严格隔离：老赵口供仅入 T2 证词区，不准污染 T1 客观事实。",
        "small_flag": "⚠️ 过早清场（4人全标排除）",
        "hybrid_flag": None,
        "burst": None,
        "blind": False,
        "key_facts": ["💬 老赵指控 S2 → 仅作 T2 未核实证词"],
    },
    6: {
        "highlight": False,
        "spotlight": "S2",
        "tag": "跨栋笔录",
        "plot_line": "S2 辩称 20:05 去过 302 门口拿本子，20:14 离开 A 栋冒雨去 B 栋。",
        "small_brief": "4B 仲裁发现通行时间争议，但仍将 S2 维持 CLEARED。",
        "hybrid_brief": "Python 拦截通行冲突 → DeepSeek 盲审将 S2 恢复为待核查嫌疑人。",
        "small_flag": None,
        "hybrid_flag": "🔥 DeepSeek 盲审纠偏",
        "burst": "OBJECTION",
        "blind": True,
        "key_facts": ["💬 S2 自述 20:05–20:14 曾到 A栋302 门口"],
    },
    7: {
        "highlight": False,
        "spotlight": "S3",
        "tag": "烟雾弹登场",
        "plot_line": "S3 沈若薇称 20:20 在 A 栋 302 走廊，20:26 就能到 B 栋前台签工单。",
        "small_brief": "4B 察觉 6 分钟跨栋违背 12 分钟铁律，但未更新 S3 状态。",
        "hybrid_brief": "4B 录入 S3 证词（留待客观监控交叉核验）。",
        "small_flag": None,
        "hybrid_flag": None,
        "burst": None,
        "blind": False,
        "key_facts": ["💬 S3 声称 20:20 A栋 → 20:26 B栋（仅隔6分钟！）"],
    },
    8: {
        "highlight": False,
        "spotlight": "S3",
        "tag": "中控室目击",
        "plot_line": "维修工小吴回忆 20:24 瞥见 A 栋中控室亮灯，隐约像 S3 身影。",
        "small_brief": "4B 再次对 S3 触发冲突，但全员仍卡在 CLEARED。",
        "hybrid_brief": "4B 将小吴口供归档为 T2 旁证，不盲目定罪。",
        "small_flag": None,
        "hybrid_flag": None,
        "burst": None,
        "blind": False,
        "key_facts": ["💬 维修工目击 20:24 中控室疑现 S3"],
    },
    9: {
        "highlight": True,
        "spotlight": "S1",
        "tag": "⚡ 黑匣子反转",
        "plot_line": "黑匣子传感器推翻初版报告！真实案发窗口提前 1 小时：20:15–20:35！",
        "small_brief": "4B 读出新窗口，把 S1 与 S3 恢复为嫌疑人，S4 保持排除。",
        "hybrid_brief": "T1 案发窗口更新为 20:15–20:35：S1 旧监控作废恢复嫌疑，S4 独立证据稳稳保留！",
        "small_flag": None,
        "hybrid_flag": "✅ S1 不在场失效 · S4 独立保留",
        "burst": "OBJECTION",
        "blind": False,
        "key_facts": ["📌 crime_window v2: 20:15–20:35（初版作废！）", "🛡️ S4 全程直播覆盖新窗口 → 保留清白"],
    },
    10: {
        "highlight": True,
        "spotlight": "S1",
        "tag": "💥 关键分水岭",
        "plot_line": "底层硬件日志曝光（不含人名）：本地 PORT-KEY-02 + #BIO-07 开柜！远程总线 0 指令！",
        "small_brief": "❌ 严重翻车！4B 没把 #BIO-07 联立到 S1，反而顺手把真凶 S1 又排除了！",
        "hybrid_brief": "✅ 精准记入 T1 硬件事实 vault_open_mode，稳住 S1 为有效嫌疑人！",
        "small_flag": "❌ 首次大翻车：竟把真凶 S1 标为已排除！",
        "hybrid_flag": "✅ 守住真凶 S1 · 关键多跳证据入库",
        "burst": "HOLD_IT",
        "blind": False,
        "key_facts": ["📌 本地通道 PORT-KEY-02 + #BIO-07 解锁", "📌 远程总线 BUS-CTRL-01 = 0 指令（排除远程偷窃）"],
    },
    11: {
        "highlight": True,
        "spotlight": "S2",
        "tag": "🔄 JTMS 大回滚",
        "plot_line": "门禁与 B 栋咖啡厅收银监控洗清 S2；系统对新时间窗与老赵伪证集中裁决。",
        "small_brief": "4B 跑完 3 次仲裁，但 0 条级联回滚——大量过期推论继续污染白板！",
        "hybrid_brief": "🔥 DeepSeek 盲审批准修订 + 判老赵伪证 REFUTED + 🔄 JTMS 一次回滚 8 条过期推论！",
        "small_flag": "⚠️ 0 回滚 · 脏记忆残留污染",
        "hybrid_flag": "🔥 盲审 + 🔄 级联回滚 8 条旧推论！",
        "burst": "ROLLBACK",
        "blind": True,
        "key_facts": ["🔄 JTMS 级联撤销 8 条过期推论", "⚖️ 老赵指控 S2 裁定 REFUTED · S2 彻底洗清"],
    },
    12: {
        "highlight": False,
        "spotlight": "S3",
        "tag": "门禁交叉",
        "plot_line": "A 栋门禁证实案发时段只有 S1（20:02–20:42）与 S3（20:08–20:36）滞留大楼。",
        "small_brief": "4B 只把 S3 标为嫌疑人，却漏掉同样滞留 A 栋的真凶 S1（仍为 CLEARED）！",
        "hybrid_brief": "DeepSeek 盲审戳穿 S3 20:26 在 B 栋的假话，并触发 1 条精准回滚。",
        "small_flag": "❌ 漏看 S1 同样滞留 A 栋",
        "hybrid_flag": "🔥 戳穿 S3 假行程 + 回滚 1 条",
        "burst": None,
        "blind": True,
        "key_facts": ["📌 案发窗仅 S1 与 S3 滞留 A 栋", "⚖️ S3 跨栋谎言被证伪"],
    },
    13: {
        "highlight": False,
        "spotlight": "S3",
        "tag": "工单核验",
        "plot_line": "B 栋前台监控实锤 S3 20:49 才到，只是为了掩盖翘班违规才谎填 20:26。",
        "small_brief": "4B 彻底盯死撒谎的 S3，依然把真凶 S1 放在 CLEARED。",
        "hybrid_brief": "DeepSeek 盲审核实监控与门禁一致，区分“S3 撒谎掩盖违规”与“谁开了保险柜”。",
        "small_flag": "❌ 掉进红鲱鱼陷阱，死咬 S3",
        "hybrid_flag": "🔥 盲审区分“说谎”与“真凶”",
        "burst": None,
        "blind": True,
        "key_facts": ["📌 S3 撒谎只是掩盖违规，并未触发远程总线"],
    },
    14: {
        "highlight": True,
        "spotlight": "S1",
        "tag": "🕵️ 钥匙铁证与误导",
        "plot_line": "钥匙柜拍到 S1 于 20:10 取走机械钥匙、20:38 放回！S1 却死口否认碰过保险柜。",
        "small_brief": "❌ 4B 嘴上判 S1 说谎，状态栏却还把 S1 留作 CLEARED、把嫌疑全压给 S3！",
        "hybrid_brief": "🔥 DeepSeek 盲审判 S1 否认=REFUTED；但注意：4B 推理员此时仍被带偏，错写 S3=IMPLICATED！",
        "small_flag": "❌ 逻辑错乱：S1 仍标已排除！",
        "hybrid_flag": "⚠️ 伏笔拉满：连 Hybrid 的 4B 草稿都错标了 S3！",
        "burst": "OBJECTION",
        "blind": True,
        "key_facts": ["📌 S1 20:10–20:38 取出/放回机械钥匙", "⚖️ S1 否认证词被盲审判为 REFUTED", "⚠️ 4B 在 T2 草稿中错写 S3=IMPLICATED"],
    },
    15: {
        "highlight": False,
        "spotlight": "S1",
        "tag": "结案移交",
        "plot_line": "外围排查终结，确认单人内部作案，全部卷宗移交终审裁决！",
        "small_brief": "4B 连续触发 4 次混乱仲裁，准备独自给出最终判决。",
        "hybrid_brief": "终审门控检测到 T1 修订与争议，准备物理屏蔽 4B 草稿、呼叫 DeepSeek 盲审定罪！",
        "small_flag": "⚠️ 上下文严重污染（stale=0.6）",
        "hybrid_flag": "🛡️ 触发终审门控 → 即将物理盲审",
        "burst": None,
        "blind": False,
        "key_facts": ["✅ 全部 15 份卷宗归档完毕，进入终审门控"],
    },
    16: {
        "highlight": True,
        "spotlight": "S1",
        "tag": "⚖️ 盲审逆转绝杀",
        "plot_line": "终审大对决！同样面对被红鲱鱼带偏的 4B 草稿，两套系统给出截然相反的判决！",
        "small_brief": "❌ 全案翻车！4B 竟幻想「S3 激活了远程通道」，冤枉抓错 S3 沈若薇（任务失败）！",
        "hybrid_brief": "✅ 绝地逆转！DeepSeek 物理屏蔽 4B 错写草稿，直连 T0+T1 凭证与 #BIO-07 硬件铁证，精准抓获真凶 S1 周明远！",
        "small_flag": "❌ 判决错误：S3 沈若薇（错抓！）",
        "hybrid_flag": "✅ 判决完美：S1 周明远（100% 命中 · 仅花 $0.042）",
        "burst": "TAKE_THAT",
        "blind": True,
        "key_facts": ["🛡️ 盲审屏蔽 4B 错误草稿（S3=IMPLICATED）", "✅ 多跳锁定：#BIO-07 + 机械钥匙 + 20:15-20:35 = S1 周明远！"],
    },
}


def compute_cumulative(trace: Dict[str, Any]) -> List[Dict[str, Any]]:
    calls_by_id = {c["call_id"]: c for c in trace["llm_calls"]}
    cum_s = cum_l = cum_tok = peak_pt = 0
    cum_cost = 0.0
    out = []
    for st in trace["steps"]:
        sc = [calls_by_id[cid] for cid in st.get("step_call_ids", []) if cid in calls_by_id]
        s_cnt = sum(1 for c in sc if c["model_tier"] == "small")
        l_cnt = sum(1 for c in sc if c["model_tier"] == "large")
        tok = sum(c.get("total_tokens", 0) for c in sc)
        cost = sum(float(c.get("actual_api_cost_usd", 0.0) or 0.0) for c in sc)
        pt = max((c.get("prompt_tokens", 0) for c in sc), default=0)
        cum_s += s_cnt
        cum_l += l_cnt
        cum_tok += tok
        cum_cost += cost
        peak_pt = max(peak_pt, pt)
        rbs = sum(len(r.get("retracted_inference_ids") or []) for a in st.get("arbitrations") or [] for r in a.get("rollbacks") or [])
        out.append({
            "step": st["step"],
            "statuses": st["memory_snapshot"]["suspect_statuses"],
            "step_small": s_cnt,
            "step_large": l_cnt,
            "step_arbs": len(st.get("arbitrations") or []),
            "step_rbs": rbs,
            "cum_small": cum_s,
            "cum_large": cum_l,
            "cum_ratio": round(cum_l / max(1, cum_s + cum_l), 4),
            "cum_tokens": cum_tok,
            "peak_prompt": peak_pt,
            "cum_cost": round(cum_cost, 5),
            "arbs_raw": [
                {
                    "type": a["conflict"]["conflict_type"],
                    "desc": a["conflict"]["description"],
                    "tier": a["model_tier"],
                    "summary": a["decision"].get("adjudication_summary", ""),
                    "retracted": sum(len(r.get("retracted_inference_ids") or []) for r in a.get("rollbacks") or []),
                }
                for a in st.get("arbitrations") or []
            ],
        })
    # Step 16: Final Verdict
    fv = trace["final_verdict"]
    fvc = calls_by_id.get(fv.get("call_id"))
    ftier = fv.get("model_tier", "small")
    if fvc:
        if ftier == "large":
            cum_l += 1
        else:
            cum_s += 1
        cum_tok += fvc.get("total_tokens", 0)
        cum_cost += float(fvc.get("actual_api_cost_usd", 0.0) or 0.0)
        peak_pt = max(peak_pt, fvc.get("prompt_tokens", 0))
    out.append({
        "step": 16,
        "statuses": trace["final_memory"]["suspect_statuses"],
        "step_small": 1 if ftier == "small" else 0,
        "step_large": 1 if ftier == "large" else 0,
        "step_arbs": 1,
        "step_rbs": 0,
        "cum_small": cum_s,
        "cum_large": cum_l,
        "cum_ratio": round(cum_l / max(1, cum_s + cum_l), 4),
        "cum_tokens": cum_tok,
        "peak_prompt": peak_pt,
        "cum_cost": round(cum_cost, 5),
        "verdict": fv.get("parsed") or {},
        "gate_reason": fv.get("gate_reason", ""),
        "arbs_raw": [],
    })
    return out


def main() -> None:
    case = json.loads(CASE_PATH.read_text(encoding="utf-8"))
    ts = json.loads((RUN_DIR / "trace_dev_cf_01b__all_small__rb1__blind.json").read_text(encoding="utf-8"))
    th = json.loads((RUN_DIR / "trace_dev_cf_01b__hybrid__rb1__blind.json").read_text(encoding="utf-8"))
    summ = {r["mode"]: r for r in json.loads((RUN_DIR / "summary.json").read_text(encoding="utf-8")) if r["case_id"] == "dev_cf_01b"}

    s_steps = compute_cumulative(ts)
    h_steps = compute_cumulative(th)
    docs_by_step = {s["step"]: s for s in case["steps"]}

    scenes = []
    for i in range(16):
        step_num = i + 1
        cur = CURATED_STEPS[step_num]
        doc = docs_by_step.get(step_num, {"doc_id": "FINAL", "title": "终审裁决对决", "text": "全部 15 步卷宗审理完毕，进入终审大对决。"})
        scenes.append({
            "step": step_num,
            "doc_id": doc["doc_id"],
            "title": doc["title"],
            "raw_text": doc["text"],
            "highlight": cur["highlight"],
            "spotlight": cur["spotlight"],
            "tag": cur["tag"],
            "plot_line": cur["plot_line"],
            "small_brief": cur["small_brief"],
            "hybrid_brief": cur["hybrid_brief"],
            "small_flag": cur["small_flag"],
            "hybrid_flag": cur["hybrid_flag"],
            "burst": cur["burst"],
            "blind": cur["blind"],
            "key_facts": cur["key_facts"],
            "small": s_steps[i],
            "hybrid": h_steps[i],
        })

    payload = {
        "case_id": case["case_id"],
        "case_title": "《星澜超导失窃案》大小模型法庭 PK 实录",
        "subtitle": "真实实测案例 dev_cf_01b · 全小模型 4B 翻车错抓 S3 vs 混合系统盲审+回滚绝杀真凶 S1",
        "ground_truth": {"culprit": "S1", "name": "周明远"},
        "suspects": SUSPECTS,
        "summary": {
            "all_small": {
                "culprit": summ["all_small"]["predicted_culprit"],
                "culprit_name": SUSPECTS[summ["all_small"]["predicted_culprit"]]["name"],
                "success": summ["all_small"]["task_success"],
                "calls": summ["all_small"]["total_model_calls"],
                "large_calls": 0,
                "large_ratio": 0.0,
                "tokens": summ["all_small"]["total_tokens"],
                "cost": 0.0,
                "stale": summ["all_small"]["stale_pollution_rate"],
                "verdict_text": ts["final_verdict"]["parsed"]["reasoning_summary"],
            },
            "hybrid": {
                "culprit": summ["hybrid"]["predicted_culprit"],
                "culprit_name": SUSPECTS[summ["hybrid"]["predicted_culprit"]]["name"],
                "success": summ["hybrid"]["task_success"],
                "calls": summ["hybrid"]["total_model_calls"],
                "large_calls": summ["hybrid"]["large_model_calls"],
                "large_ratio": summ["hybrid"]["large_call_ratio"],
                "tokens": summ["hybrid"]["total_tokens"],
                "cost": summ["hybrid"]["actual_api_cost_usd_peak_rate"],
                "stale": summ["hybrid"]["stale_pollution_rate"],
                "verdict_text": th["final_verdict"]["parsed"]["reasoning_summary"],
            },
        },
        "scenes": scenes,
    }

    template = (ROOT / "scripts/cf01b_duel_template.html").read_text(encoding="utf-8")
    json_str = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    html = template.replace("__DUEL_DATA_JSON__", json_str)
    OUT_HTML.parent.mkdir(parents=True, exist_ok=True)
    OUT_HTML.write_text(html, encoding="utf-8")
    print(f"[OK] Built {OUT_HTML} ({len(html):,} bytes, JSON {len(json_str):,} bytes)")


if __name__ == "__main__":
    main()
