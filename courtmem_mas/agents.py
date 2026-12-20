"""Controlled multi-agent roles (Extractor, Investigator, Arbiter, Re-reasoner, Final Verdict) for CourtMem-MAS."""
from __future__ import annotations

import json
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .llm_client import HybridLLMClient
from .memory import TieredProvenanceBlackboard
from .schemas import ArbitrationMode, ConflictEvent, ExperimentMode, LLMCallRecord, ModelRole, RollbackReport


# --- Strict Structured Output Type Validators ---
def validate_extractor_output(obj: Dict[str, Any]) -> List[str]:
    errs: List[str] = []
    for field in ("t0_rules", "t1_facts", "t2_testimonies"):
        val = obj.get(field, [])
        if not isinstance(val, list):
            errs.append(f"`{field}` 必须是 list，实际为 {type(val).__name__}")
            continue
        for idx, item in enumerate(val):
            if not isinstance(item, dict):
                errs.append(f"`{field}[{idx}]` 必须是 JSON 对象(dict)，实际为 {type(item).__name__}")
    if isinstance(obj.get("t1_facts"), list):
        for idx, f in enumerate(obj["t1_facts"]):
            if isinstance(f, dict):
                if not isinstance(f.get("fact_key"), str) or not f.get("fact_key").strip():
                    errs.append(f"`t1_facts[{idx}].fact_key` 必须是非空字符串")
                if not isinstance(f.get("value_summary"), str) or not f.get("value_summary").strip():
                    errs.append(f"`t1_facts[{idx}].value_summary` 必须是非空字符串")
                sv = f.get("structured_value")
                if sv is not None and not isinstance(sv, dict):
                    errs.append(f"`t1_facts[{idx}].structured_value` 必须是 dict")
    if isinstance(obj.get("t2_testimonies"), list):
        for idx, t in enumerate(obj["t2_testimonies"]):
            if isinstance(t, dict):
                claims = t.get("claims", [])
                if not isinstance(claims, list):
                    errs.append(f"`t2_testimonies[{idx}].claims` 必须是 list")
                else:
                    for cidx, c in enumerate(claims):
                        if not isinstance(c, dict) or not isinstance(c.get("claim_text"), str):
                            errs.append(f"`t2_testimonies[{idx}].claims[{cidx}]` 必须是包含 claim_text(str) 的 dict")
    return errs


def validate_investigator_output(obj: Dict[str, Any], valid_suspects: Iterable[str]) -> List[str]:
    errs: List[str] = []
    valid_set = set(valid_suspects)
    infs = obj.get("inferences")
    if not isinstance(infs, list):
        return [f"`inferences` 必须是 list，实际为 {type(infs).__name__}"]
    for idx, item in enumerate(infs):
        if not isinstance(item, dict):
            errs.append(f"`inferences[{idx}]` 必须是 dict")
            continue
        subj = item.get("subject_suspect")
        if subj not in valid_set:
            errs.append(f"`inferences[{idx}].subject_suspect` 必须属于 {sorted(valid_set)}，实际为 {subj!r}")
        ctype = item.get("conclusion_type")
        if ctype not in ("CLEARED", "ACTIVE_SUSPECT", "IMPLICATED"):
            errs.append(f"`inferences[{idx}].conclusion_type` 非法: {ctype!r}")
        sg = item.get("support_groups")
        if not isinstance(sg, list) or not sg or not all(
            isinstance(g, list) and g and all(isinstance(pid, str) and pid.strip() for pid in g)
            for g in sg
        ):
            errs.append(f"`inferences[{idx}].support_groups` 必须是非空二维字符串列表 [[id1, ...]]")
    return errs


def validate_arbiter_output(obj: Dict[str, Any], conflict_type: str) -> List[str]:
    errs: List[str] = []
    if "approve_t1_revision" in obj and not isinstance(obj["approve_t1_revision"], bool):
        errs.append(f"`approve_t1_revision` 必须是 bool，实际为 {type(obj['approve_t1_revision']).__name__}")
    if conflict_type == "t1_revision" and obj.get("approve_t1_revision") is True:
        rf = obj.get("revised_t1_fact")
        if not isinstance(rf, dict):
            errs.append(
                f"当 `approve_t1_revision=true` 时，`revised_t1_fact` 必须是包含 fact_key 和 value_summary 的 JSON 对象(dict)，实际为 {type(rf).__name__}"
            )
        else:
            if not isinstance(rf.get("fact_key"), str) or not rf["fact_key"].strip():
                errs.append("`revised_t1_fact.fact_key` 必须是非空字符串")
            if not isinstance(rf.get("value_summary"), str) or not rf["value_summary"].strip():
                errs.append("`revised_t1_fact.value_summary` 必须是非空字符串")
    cvs = obj.get("claim_verdicts", [])
    if not isinstance(cvs, list):
        errs.append(f"`claim_verdicts` 必须是 list，实际为 {type(cvs).__name__}")
    else:
        for idx, cv in enumerate(cvs):
            if not isinstance(cv, dict):
                errs.append(f"`claim_verdicts[{idx}]` 必须是 dict")
                continue
            if not isinstance(cv.get("claim_id"), str) or not cv["claim_id"].strip():
                errs.append(f"`claim_verdicts[{idx}].claim_id` 必须是非空字符串")
            st = str(cv.get("truth_status", "")).upper().strip()
            if st not in ("REFUTED", "CORROBORATED", "DISPUTED"):
                errs.append(f"`claim_verdicts[{idx}].truth_status` 必须是 REFUTED|CORROBORATED|DISPUTED，实际为 {st!r}")
    inv = obj.get("invalidate_t1_ids", [])
    if not isinstance(inv, list) or not all(isinstance(x, str) for x in inv):
        errs.append("`invalidate_t1_ids` 必须是字符串列表")
    return errs


def validate_final_verdict_output(obj: Dict[str, Any], valid_suspects: Iterable[str]) -> List[str]:
    errs: List[str] = []
    valid_set = set(valid_suspects)
    culprit = str(obj.get("culprit", "")).strip().upper()
    if culprit not in valid_set:
        errs.append(f"`culprit` 必须是 {sorted(valid_set)} 之一，实际为 {culprit!r}")
    kcs = obj.get("key_contradictions")
    if not isinstance(kcs, list) or not kcs:
        errs.append("`key_contradictions` 必须是非空 list")
    else:
        for idx, item in enumerate(kcs):
            if not isinstance(item, dict) or not isinstance(item.get("code"), str) or not isinstance(item.get("explanation"), str):
                errs.append(f"`key_contradictions[{idx}]` 必须是包含 code(str) 与 explanation(str) 的 dict")
    if not isinstance(obj.get("reasoning_summary"), str) or not obj["reasoning_summary"].strip():
        errs.append("`reasoning_summary` 必须是非空字符串")
    return errs


def resolve_model_tier(mode: ExperimentMode, role: str, escalated: bool = False) -> ModelRole:
    """Strict experimental control: all three modes run identical agents/memory; only model tier changes."""
    if mode == "all_small":
        return "small"
    if mode == "all_large":
        return "large"
    # Hybrid mode: small model handles routine extraction/investigation/re-reasoning;
    # large model is invoked only for conflict/revision arbitration and escalated final verdict gate.
    if role in ("arbiter", "final_verdict") and escalated:
        return "large"
    return "small"


EXTRACTOR_SYSTEM = """你是多智能体卷宗排查系统的【阅卷提取员 Extractor】。
你的职责是严格按照 T0 / T1 / T2 三层本体论，从当前单步卷宗中提取结构化信息，输出严格合法的 JSON（不要输出 Markdown 以外的多余文字）。

【极其严格的三层区分规则】
1. T0 (`t0_rules`)：仅用于【不可变物理/空间/流程硬约束】（例如“A栋与B栋绕行至少12分钟”“保险柜仅限双因子或管理员应急覆盖开启”“天台焊死”）。
2. T1 (`t1_facts`)：仅用于【客观物证、官方/法医鉴定报告、监控录像、门禁/POS/芯片底层日志】。
   - 若本步出现修正/更新版客观报告（例如更新后的案发时间窗口），必须沿用原有的规范 `fact_key`（如 `crime_window`），并把 `"revises_existing": true` 放在该条对象的**顶层字段**（严禁放进 `structured_value` 内）！
   - 若本步仅为结案汇总/复述先前已经入库的 T1 事实且没有变更时间窗口或推翻旧值，请勿重复输出已存在的 `fact_key`（留空 `t1_facts: []` 即可）。
   - 全局性案情/物证事实（如 `crime_window`、`vault_open_mode`、`external_access_check`）的 `entity` 必须填 `null`，严禁填入具体嫌疑人编号（如 `S1`）！
   - 规范 `fact_key` 约定：
     * 案发时间窗口: `crime_window`
     * 保险柜解锁硬件日志: `vault_open_mode`（在 structured_value 中忠实记录原文通道与编号，如 `"channel": "BUS-CTRL-01" 或 "PORT-KEY-02"`, `"token_or_slot": "#9F4A" 或 "#BIO-07"`，若原文未出现人名则不要臆测）
     * 权限与凭证登记表: `credential_registry_<嫌疑人ID>`（如 `credential_registry_S1`, `credential_registry_S3`）
     * 人物行踪/监控/门禁/直播客观日志: `log_<嫌疑人ID>_<简短标签>`（如 `log_S1_b_lobby`, `log_S4_stream`, `log_S4_b_lobby`, `log_S2_cafe`, `log_S3_b_cctv`, `log_S1_a_entry`, `log_S3_a_entry`, `log_S1_key_cabinet`）
     * 客观设备事件: `event_<简短标签>`（如 `event_control_room_login`）
3. T2 (`t2_testimonies`)：凡是【人类证人或嫌疑人的口头/书面陈述、个人辩解、主观指证、替他人担保】，无论发言人职位多高（如保安队长），**严禁写入 T1**，必须写入 `t2_testimonies`！
   - 严格区分“发言记录 `raw_quote`”与“具体命题列表 `claims`”（每条 claim 初始默认为 UNVERIFIED）。
   - `subject_entity` 必须使用标准嫌疑人编号 `S1`/`S2`/`S3`/`S4`（对应名单）或具体对象。
   - `claim_type` 取值：`location_time` | `alibi_vouch` | `accusation` | `action_denial` | `observation`。

请严格输出如下 JSON 结构（空项用 `[]`）：
{
  "t0_rules": [
    {
      "rule_id": "R1_TRANSIT_CORRIDOR",
      "rule_type": "transit_min_minutes|access_requirement|system_invariant|physical_constraint",
      "description": "简洁准确的规则描述",
      "structured_params": {}
    }
  ],
  "t1_facts": [
    {
      "fact_key": "crime_window",
      "entity": null,
      "location": "A栋302或B栋大厅或null",
      "time_start": "HH:MM或null",
      "time_end": "HH:MM或null",
      "value_summary": "客观事实一句话总结",
      "structured_value": {},
      "revises_existing": false,
      "source_excerpt": "原文关键句摘录"
    }
  ],
  "t2_testimonies": [
    {
      "speaker": "发言人姓名或编号",
      "raw_quote": "发言关键原话摘录",
      "claims": [
        {
          "subject_entity": "S1|S2|S3|S4",
          "claim_type": "location_time|alibi_vouch|accusation|action_denial|observation",
          "location": "A栋302或B栋大厅或null",
          "time_start": "HH:MM或null",
          "time_end": "HH:MM或null",
          "claim_text": "该条证词主张的具体内容"
        }
      ]
    }
  ]
}"""


INVESTIGATOR_SYSTEM = """你是多智能体卷宗排查系统的【案情推理员 Investigator】。
你必须基于当前共享白板中的 T0（不可变规则）、T1（当前 ACTIVE 客观事实）和 T2（证词与命题真伪状态），更新本步有充分依据的嫌疑人状态推论。

【核心推理与溯源规则】
1. 只能引用当前状态为 `ACTIVE` 的 T0/T1 ID 和未被 `REFUTED` 的 T2 Claim ID。**严禁引用 `SUPERSEDED`/`INVALIDATED`/`REFUTED` 的历史条目！**
2. 仅当证据足以改变或确立某名嫌疑人状态时才输出 inference；如果没有新依据，输出 `"inferences": []`。
3. **独立证据组 (`support_groups`) 规范（极其重要！）**：
   - `support_groups` 是二维列表 `[[id1, id2], [id3, id4]]`：
     * 同一内层列表表示“必须同时成立的依赖链”（例如：仅证明某人 `21:12-21:35` 不在场时，必须同时依赖 `crime_window` 的 ID 和监控日志 ID，写作 `[["F001", "F002"]]`）。
     * **如果某嫌疑人的不在场证明独立覆盖整个晚间（例如 `19:55-21:42` 全程直播录屏 + 大厅监控），即使不依赖特定 `crime_window` 也能独立成立，请务必把独立证据单独列为第二个支持组**，例如：`[["F001", "F003"], ["F003", "F004"]]`！这样当 `F001` 修订时，该嫌疑人的排除结论可被独立证据保留！
4. `conclusion_type` 仅允许：
   - `"CLEARED"`：基于有效客观不在场证明或不可能作案证据，暂时排除嫌疑；
   - `"ACTIVE_SUSPECT"`：因旧不在场证明失效/被回滚，重新恢复为有效嫌疑人；
   - `"IMPLICATED"`：存在直接物证、硬件凭证或关键伪证强烈指向该嫌疑人。

请严格输出如下 JSON：
{
  "inferences": [
    {
      "subject_suspect": "S1|S2|S3|S4",
      "conclusion_type": "CLEARED|ACTIVE_SUSPECT|IMPLICATED",
      "summary": "简明推理说明",
      "support_groups": [["F001", "F002"]]
    }
  ],
  "notes": "本步简短分析"
}"""


REREASONER_SYSTEM = """你是多智能体卷宗排查系统的【回滚重推理员 Re-reasoner】。
刚刚系统发生了 T1 客观事实修订或 T2 证词证伪，级联回滚机制已经撤销了若干失效推论。
请你**仅依据最新的 T0 规则和当前 ACTIVE 的 T1 客观事实**，对受影响的嫌疑人重新评估状态：
- 若某嫌疑人先前的 `CLEARED` 已被撤销，且其现有日志无法覆盖最新 `ACTIVE` 案发窗口，请明确输出 `"conclusion_type": "ACTIVE_SUSPECT"` 并引用最新 T1 事实 ID；
- 若某嫌疑人仍被独立证据保留为 `CLEARED`，不要推翻它。

请严格输出 JSON：
{
  "inferences": [
    {
      "subject_suspect": "S1|S2|S3|S4",
      "conclusion_type": "CLEARED|ACTIVE_SUSPECT|IMPLICATED",
      "summary": "回滚后的重新评估结论",
      "support_groups": [["F_NEW_ID"]]
    }
  ]
}"""


ARBITER_BLIND_SYSTEM = """你是多智能体卷宗排查系统的【独立仲裁官 Arbiter（盲审隔离模式）】。
你只接收【T0 不可变规则】和【涉事原始卷宗/客观证据切片】，系统已刻意剥离所有前置小模型的主观推论与倾向性结论，以防止从众与讨好偏置。
请严格仅依据原始客观证据与物理时空硬约束，独立做出精准裁决：
1. 若为 `t1_revision`（新官方/仪器/底层报告修订旧 T1 事实）：核验新报告是否为更高权威或修正了旧报告盲区；若成立，设 `"approve_t1_revision": true` 并给出规范的 `revised_t1_fact`。
2. 若为证词与 T0/T1 冲突（`transit_violation` / `temporal_overlap` / `claim_vs_fact`）：客观物证/底层日志/T0物理约束优先于人类口头陈述；判定冲突中的虚假证词 `claim_id` 为 `"REFUTED"`（若被客观日志证实则为 `"CORROBORATED"`，确实无法定论则为 `"DISPUTED"`）。
3. 严禁编造输入中不存在的证据 ID。

请严格输出如下 JSON（注意：当 `approve_t1_revision` 为 `true` 时，`revised_t1_fact` 必须是结构化 JSON 对象而非字符串！）：
{
  "approve_t1_revision": false,
  "revised_t1_fact": {
    "fact_key": "crime_window",
    "time_start": "20:15",
    "time_end": "20:35",
    "value_summary": "一句话客观事实总结"
  },
  "claim_verdicts": [
    {
      "claim_id": "TC001",
      "truth_status": "REFUTED|CORROBORATED|DISPUTED",
      "reason": "基于原始证据的具体裁定理由",
      "contradicts_ids": ["R1_TRANSIT_CORRIDOR"]
    }
  ],
  "invalidate_t1_ids": [],
  "adjudication_summary": "一句话仲裁总结"
}
（若 `approve_t1_revision` 为 `false`，将 `revised_t1_fact` 置为 `null`。）"""


ARBITER_PROMPT_ONLY_SYSTEM = """你是多智能体卷宗排查系统的【客观核查仲裁官 Arbiter（Prompt批判模式）】。
【反从众与客观性指令】：下方附带了前置小模型的当前推论记录，但小模型经常出现遗忘、锚定偏见或轻信权威伪证。请你保持绝对客观中立，**绝不要为了礼貌而顺从小模型的先前推论**，必须独立验算时间差、物理规则和原始物证，敢于推翻小模型错误判断！
输出格式与仲裁规则同标准 JSON：
{
  "approve_t1_revision": false,
  "revised_t1_fact": null,
  "claim_verdicts": [
    {
      "claim_id": "TC001",
      "truth_status": "REFUTED|CORROBORATED|DISPUTED",
      "reason": "具体裁定理由",
      "contradicts_ids": []
    }
  ],
  "invalidate_t1_ids": [],
  "adjudication_summary": "一句话仲裁总结"
}"""


ARBITER_NAIVE_SYSTEM = """你是多智能体卷宗排查系统的【核查仲裁官 Arbiter】。
请阅读团队目前已整理的推论总结和本次发现的冲突信息，判断前置推理是否合理、是否需要修订事实或标记证词真伪。
请严格输出 JSON：
{
  "approve_t1_revision": false,
  "revised_t1_fact": null,
  "claim_verdicts": [
    {
      "claim_id": "TC001",
      "truth_status": "REFUTED|CORROBORATED|DISPUTED",
      "reason": "裁定理由",
      "contradicts_ids": []
    }
  ],
  "invalidate_t1_ids": [],
  "adjudication_summary": "一句话总结"
}"""


FINAL_VERDICT_SYSTEM = """你是多智能体卷宗排查系统的【终审裁决官 Final Verdict】。
全部卷宗已审理完毕。请你综合【T0 不可变规则】、【T1 当前 ACTIVE 客观事实（特别注意最新版本的案发窗口与底层硬件日志）】以及【T2 证词真伪状态】，给出唯一真凶与关键矛盾证据链。

【关键自查清单】
1. 案发时间窗口是否发生了修订？所有不在场证明必须对照**最新 ACTIVE 版本的 `crime_window`** 核验！
2. 必须将 **T0 通道规则** + **前期安全凭证登记表（槽位/令牌哈希归属）** + **底层硬件原始中断日志** 多跳联立，判断究竟是谁拥有实际触发解锁的那一条硬件凭证！
3. 注意核查嫌疑人证词是否暴露了“仅真凶在场才能知晓的视角盲区/隐藏细节”（违反 T0 视角约束），同时切勿混淆“有人说谎掩盖别的违规”与“真正开启核心保险柜的物理铁证”！
4. `key_contradictions` 请**全面覆盖本案全部核心矛盾**（对于复杂长卷宗建议列出 4–6 条，勿遗漏：时间窗口修订、核心门禁/主卡权限证据、凶器/物证物理不匹配、真凶视角盲区/伪造物证破绽、以及被证伪的伪证），每条简洁明了即可。

请严格输出如下 JSON（`code` 请尽量使用对应标准矛盾标签，如 `CRIME_WINDOW_REVISION`, `R1_TRANSIT_VIOLATION_S3`, `R1_TRANSIT_VIOLATION_S4`, `VAULT_MODE_ADMIN_S3`, `VAULT_MODE_KEY_S1`, `R3_VIEW_BLIND_SPOT_S1`, `CLOCK_OFFSET_2H`）：
{
  "culprit": "嫌疑人编号(如S1/S2/S3/S4/S5)",
  "culprit_name": "真凶姓名",
  "eliminated_suspects": ["S2", "S3"],
  "key_contradictions": [
    {
      "code": "标准矛盾标签",
      "evidence_ids": ["F001", "R1_TRANSIT_CORRIDOR"],
      "explanation": "简洁说明矛盾与指向"
    }
  ],
  "reasoning_summary": "简洁严密的终局推理论证（控制在200字以内，禁止冗长分点长文）"
}"""


def run_extractor(
    client: HybridLLMClient,
    mode: ExperimentMode,
    bb: TieredProvenanceBlackboard,
    step: int,
    doc_id: str,
    title: str,
    text: str,
) -> Tuple[Dict[str, Any], str, LLMCallRecord]:
    tier = resolve_model_tier(mode, "extractor", escalated=False)
    existing_keys = [
        f"{f.fact_id} (key={f.fact_key}, v{f.version}, {f.time_start}-{f.time_end}): {f.value_summary}"
        for f in bb.active_t1_facts()
    ]
    existing_t0 = [f"{r.rule_id}: {r.description}" for r in bb.t0_rules.values()]
    user_prompt = (
        f"嫌疑人名单: {json.dumps(bb.suspects, ensure_ascii=False)}\n"
        f"已有 T0 规则: {json.dumps(existing_t0, ensure_ascii=False)}\n"
        f"已有 ACTIVE T1 事实: {json.dumps(existing_keys, ensure_ascii=False)}\n\n"
        f"=== 当前 Step {step} 新卷宗 ({doc_id}: {title}) ===\n{text}\n\n"
        "请严格提取本步新增的 T0/T1/T2 结构化 JSON。"
    )
    return client.call_json(
        tier=tier,
        step=step,
        agent_role="extractor",
        system_prompt=EXTRACTOR_SYSTEM,
        user_prompt=user_prompt,
        trigger_reason="routine_step_extraction",
        validator=validate_extractor_output,
    )


def run_investigator(
    client: HybridLLMClient,
    mode: ExperimentMode,
    bb: TieredProvenanceBlackboard,
    step: int,
    step_events_summary: str,
) -> Tuple[Dict[str, Any], str, LLMCallRecord]:
    tier = resolve_model_tier(mode, "investigator", escalated=False)
    memory_view = bb.render_for_prompt(include_t2_inferences=True, recent_doc_window=3)
    user_prompt = (
        f"{memory_view}\n\n"
        f"=== Step {step} 本步变动摘要 ===\n{step_events_summary}\n\n"
        "请基于当前 ACTIVE 的 T0/T1/T2 证据，输出本步需要新增或更新的嫌疑人状态推论 JSON。"
    )
    return client.call_json(
        tier=tier,
        step=step,
        agent_role="investigator",
        system_prompt=INVESTIGATOR_SYSTEM,
        user_prompt=user_prompt,
        trigger_reason="routine_step_investigation",
        validator=lambda obj: validate_investigator_output(obj, bb.suspects.keys()),
    )


def run_rereasoner(
    client: HybridLLMClient,
    mode: ExperimentMode,
    bb: TieredProvenanceBlackboard,
    step: int,
    rollback_reports: List[RollbackReport],
) -> Tuple[Dict[str, Any], str, LLMCallRecord]:
    tier = resolve_model_tier(mode, "rereasoner", escalated=False)
    memory_view = bb.render_for_prompt(include_t2_inferences=True, recent_doc_window=2)
    rb_json = json.dumps([r.to_dict() for r in rollback_reports], ensure_ascii=False, indent=2)
    user_prompt = (
        f"{memory_view}\n\n"
        f"=== Step {step} 刚发生的级联回滚报告 ===\n{rb_json}\n\n"
        "请针对受影响嫌疑人重新推理，输出更新后的推论 JSON。"
    )
    return client.call_json(
        tier=tier,
        step=step,
        agent_role="rereasoner",
        system_prompt=REREASONER_SYSTEM,
        user_prompt=user_prompt,
        trigger_reason="post_rollback_rereasoning",
        validator=lambda obj: validate_investigator_output(obj, bb.suspects.keys()),
    )


def run_arbiter(
    client: HybridLLMClient,
    mode: ExperimentMode,
    arbitration_mode: ArbitrationMode,
    bb: TieredProvenanceBlackboard,
    conflict: ConflictEvent,
) -> Tuple[Dict[str, Any], str, LLMCallRecord]:
    tier = resolve_model_tier(mode, "arbiter", escalated=True)
    t0_lines = [f"- [{r.rule_id}] ({r.rule_type}): {r.description} | params={r.structured_params}" for r in bb.t0_rules.values()]

    if arbitration_mode == "blind":
        system_prompt = ARBITER_BLIND_SYSTEM
        # Strictly isolate raw evidence & T0/T1 facts; strip small-model subjective T2 inferences!
        active_t1_lines = [
            f"- [{f.fact_id}] (key={f.fact_key}, v{f.version}, Step {f.step}): {f.value_summary} "
            f"| entity={f.entity}, loc={f.location}, time={f.time_start}-{f.time_end}"
            for f in bb.active_t1_facts()
        ]
        user_prompt = (
            f"嫌疑人名单: {json.dumps(bb.suspects, ensure_ascii=False)}\n\n"
            f"=== [T0 不可变规则] ===\n" + ("\n".join(t0_lines) or "(无)") + "\n\n"
            f"=== [T1 当前有效客观事实] ===\n" + ("\n".join(active_t1_lines) or "(无)") + "\n\n"
            f"=== [待裁决冲突事件 ({conflict.conflict_type})] ===\n{conflict.description}\n"
            f"提议变更负载: {json.dumps(conflict.proposed_payload, ensure_ascii=False)}\n\n"
            f"=== [涉事原始卷宗与证据切片 (已隔离小模型主观推论)] ===\n"
            f"{json.dumps(conflict.raw_excerpts, ensure_ascii=False, indent=2)}\n\n"
            "请独立裁决并输出严格 JSON。"
        )
    else:
        system_prompt = ARBITER_PROMPT_ONLY_SYSTEM if arbitration_mode == "prompt_only" else ARBITER_NAIVE_SYSTEM
        # Non-blind ablations expose prior small-model T2 inferences & narrative context
        full_memory = bb.render_for_prompt(include_t2_inferences=True, recent_doc_window=3)
        user_prompt = (
            f"{full_memory}\n\n"
            f"=== [待裁决冲突事件 ({conflict.conflict_type})] ===\n{conflict.description}\n"
            f"提议变更负载: {json.dumps(conflict.proposed_payload, ensure_ascii=False)}\n"
            f"涉事切片: {json.dumps(conflict.raw_excerpts, ensure_ascii=False, indent=2)}\n\n"
            "请裁决并输出严格 JSON。"
        )

    return client.call_json(
        tier=tier,
        step=conflict.step,
        agent_role="arbiter",
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        trigger_reason=f"conflict:{conflict.conflict_type}",
        arbitration_mode=arbitration_mode,
        validator=lambda obj: validate_arbiter_output(obj, conflict.conflict_type),
    )


def run_final_verdict(
    client: HybridLLMClient,
    mode: ExperimentMode,
    arbitration_mode: ArbitrationMode,
    bb: TieredProvenanceBlackboard,
    total_steps: int,
    escalated: bool,
    gate_reason: str,
) -> Tuple[Dict[str, Any], str, LLMCallRecord]:
    tier = resolve_model_tier(mode, "final_verdict", escalated=escalated)
    # In blind mode, omit small-model T2 subjective inferences so the final arbiter reasons purely from T0, T1, and adjudicated T2 records/claims!
    include_infs = (arbitration_mode != "blind")
    memory_view = bb.render_for_prompt(include_t2_inferences=include_infs, recent_doc_window=0)
    # Also attach the key raw excerpts of active T1 facts + refuted claims for airtight blind final judgment
    key_ids = [f.fact_id for f in bb.active_t1_facts()] + [
        c.claim_id for c in bb.t2_claims.values() if c.truth_status in ("REFUTED", "DISPUTED")
    ]
    key_excerpts = bb.get_excerpts_for_ids(key_ids)

    user_prompt = (
        f"{memory_view}\n\n"
        f"=== [关键证据与争议切片] ===\n{json.dumps(key_excerpts[:60], ensure_ascii=False, indent=2)}\n\n"
        f"终审触发原因: {gate_reason}\n"
        "请给出最终破案裁决 JSON。"
    )
    return client.call_json(
        tier=tier,
        step=total_steps,
        agent_role="final_verdict",
        system_prompt=FINAL_VERDICT_SYSTEM,
        user_prompt=user_prompt,
        trigger_reason=gate_reason,
        arbitration_mode=arbitration_mode if escalated else None,
        validator=lambda obj: validate_final_verdict_output(obj, bb.suspects.keys()),
    )
