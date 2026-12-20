# Multi-Agent Ace Attorney (`CourtMem-MAS`)

**大小模型混合的多智能体协同与记忆管理系统（《高级人工智能》课程项目）**

> 以《逆转裁判》式长周期多线索卷宗排查（15–30 步）为实验场，用本地免费小模型（`Qwen3.5-4B`）承担 70%–85% 常规阅卷与状态维护，仅在确定性冲突、客观事实修订与高风险终审门控处动态调度大模型（`DeepSeek-V4-Pro`）进行**物理证据隔离盲审**，配合 **T0/T1/T2 三层溯源共享记事本** 与 **JTMS 级联回滚算法**，在严格控制成本的前提下大幅提升长程推理准确率与记忆一致性。

---

## ✨ 核心机制一览

```mermaid
flowchart LR
    Doc["📄 卷宗步进流 (15–30 步)"] --> Ext["🤖 阅卷提取员 Extractor<br/>(本地小模型 Qwen3.5-4B)"]
    Ext --> BB["📋 三层溯源共享记事本<br/>T0 铁律 | T1 版本事实 | T2 证词与推论"]
    BB --> Ver["⚙️ Python 确定性校验器<br/>T1修订 / 跨楼通行 / 同人异地 / 证词撞墙"]
    Ver -- "无硬冲突" --> Inv["🤖 案情推理员 Investigator<br/>(本地小模型 4B · 写 DNF 依赖组)"]
    Ver -- "触发硬冲突" --> Arb["🔥 盲审仲裁官 Blind Arbiter<br/>(DeepSeek-V4-Pro · 屏蔽 T2 主观推论)"]
    Arb --> RB["🔄 JTMS 级联回滚引擎<br/>撤销失效推论 + 硬校验保留独立证据"]
    RB --> RR["🤖 重推理员 Re-reasoner (4B)"] --> Inv
    Inv --> Gate{"⚖️ 终审门控<br/>多嫌疑人 / 争议 / T1修订?"}
    Gate -- "是" --> FV["🔥 终审盲审定罪 (DeepSeek)<br/>仅读干净 T0 + T1 + T2 证词"]
    Gate -- "否" --> FVS["🤖 小模型直接结案 (4B)"]
```

1. **三层结构化共享记忆（`T0 / T1 / T2`）**：
   - **T0（不可变规则）**：物理/时空/权限硬约束，由 Extractor 从前序卷宗动态抽取并置顶只读锚定，长对话不遗忘。
   - **T1（可修订客观事实）**：官方报告、监控录像与底层硬件日志，支持 `v1 -> v2` 版本演进与 `SUPERSEDED` 历史留痕。
   - **T2（证词与主观推论隔离）**：严格分离不可变发言历史记录 `TestimonyRecord` 与命题真伪状态 `TestimonyClaim`（`UNVERIFIED / CORROBORATED / REFUTED / DISPUTED`），并将小模型主观推论 `Inference` 单独隔离在 `T2_INFERENCE` 层。
2. **神经符号协同 JTMS 级联回滚与独立证据保留**：
   - 每条推论以析取范式（DNF）`support_groups: [[id1, id2], [id3, id4]]` 挂载依赖证据链；当某条 T1 事实被修订或证词被证伪时，Python 引擎沿依赖图自动撤销全部失效推论（`RETRACTED`），并通过**确定性时间区间覆盖校验**防止 LLM 虚假“独立保留”。
3. **动态调度（确定性硬冲突 + 终审门控）**：
   - 平时常规提取、推理、重推理全部走本地免费 `Qwen3.5-4B`；仅在硬冲突或终审高风险门控命中时升级调用 `DeepSeek-V4-Pro`。
4. **物理级证据隔离盲审（防 RLHF 讨好 / 从众偏差）**：
   - 调用大模型仲裁或终审时，代码直接物理剥离小模型生成的 `T2_INFERENCE` 主观推论草稿，仅提供干净的 `T0 + T1 + 涉事原始证据切片`，从根源阻断小模型错判带偏大模型；同时内置 `blind / prompt_only / naive` 与 `enable_rollback` 消融开关。

---

## 🎮 交互式逆转裁判风法庭可视化 Demo

仓库 [`demo/`](demo/) 内置两套可直接本地打开的交互式 HTML 回放演示（含离线高清赛璐璐动漫角色立绘，零外部 CDN 依赖）：

| 可视化页面 | 对应案例 | 核心亮点 |
| :--- | :--- | :--- |
| **[`demo/courtmem_pk_demo.html`](demo/courtmem_pk_demo.html)**（推荐先看！） | `dev_cf_01b`《星澜超导失窃案》（15 步） | **极简 7 幕精华左右 PK 对决**：直观展示全小模型 4B 如何在第 10 步误排除真凶并最终冤枉 `S3 ❌`，而混合系统通过 **JTMS 回滚 8 条脏推论 + 物理盲审屏蔽 4B 错草稿**绝地翻盘锁死真凶 `S1 ✅`（大模型占比 `24.4%`，仅花 `\$0.042`） |
| **[`demo/rise_from_ashes_replay.html`](demo/rise_from_ashes_replay.html)** | `stress_rise_from_ashes_30step`《复苏的逆转》严徒海慈篇（30 步 / 8,825 字） | **30 步极限压测全轨迹回放**：逐幕展示大小模型分工、第 13 步尸检反转与精准回滚、共享三层白板实时演进，以及 `Hybrid` vs `All-Small` 30 步并排对比矩阵 |

本地预览方式：
```bash
cd demo
python3 -m http.server 8765
# 浏览器打开:
#   http://localhost:8765/courtmem_pk_demo.html
#   http://localhost:8765/rise_from_ashes_replay.html
```

---

## 📊 阶段性真实实验结果

### 1. 7 个脱敏跨行业样本汇总（`Qwen/Qwen3.5-4B` vs `Hybrid: 4B + DeepSeek-V4-Pro`）

涵盖反事实对照对（`dev_cf_01a/b`）、医疗冷链（`pilot_med_01`）、金融托管（`pilot_fin_02`）、文物古籍（`pilot_museum_03`）、海运走私（`pilot_ship_04`）及 24 步换皮压测（`stress_ace_24step`），所有脱敏样本均通过单步捷径排查（`0/16` 命中）。

| 实验组 | 真凶准确率 | 严格任务成功率 | 大模型调用占比 (`large/total`) | 平均单案 API 费用（高峰 / 夜间） | HTTP 报错 |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **All-Small (`Qwen3.5-4B`)** | 3 / 7 (**42.9%**) | 3 / 7 (**42.9%**) | 0.00% | \$0.000 | 0 |
| **Hybrid (`4B + DeepSeek-V4-Pro`)** | **7 / 7 (100.0%)** | **6 / 7 (85.7%)** | **28.85%** (105 / 364) | **\$0.0605 / \$0.0303** | 0 |

### 2. 30 步《复苏的逆转》极限压测（8,825 字 · 修复后 `v2`）

| 指标 | All-Small (`Qwen3.5-4B`) | Hybrid (`4B + DeepSeek-V4-Pro`) |
| :--- | :---: | :---: |
| 真凶判定（标准=`S2` 严徒海慈） | `S2` ✅ | `S2` ✅ |
| 第 13 步尸检反转精准回滚（撤 `S2` / 保 `S5`） | 否（受原名先验记忆剧透影响，第 5 步未排除 `S2`） | **是**（第 5 步 `S2→CLEARED`，第 13 步回滚 2 条推论恢复 `S2` 并保留 `S5`） |
| 记忆一致性均值 / 过期推论残留 (`stale`) | 0.801 / **0.000** | **0.838** / **0.000** |
| 大模型调用占比 | 0 / 73 (0.00%) | **12 / 76 (15.79%)** |
| 峰值单次上下文（上限 32,768） | 17,760 tokens | **14,954 tokens** |
| 实际 API 费用（高峰 / 夜间半价） | \$0.000 | **\$0.056 / \$0.028** |

> **方法论实证发现**：30 步原名复刻压测直接抓到了 4B 小模型的**预训练先验污染效应**（嘴上承认第 5 步直播覆盖案发窗口，却仍死咬反派严徒海慈），对比脱敏集 42.9% 的真实准确率，证明正式评测集必须严格执行**人名与行业换皮脱敏**。

---

## 📁 仓库结构

```text
courtmem_mas/                  # 核心多智能体与记忆管理框架
  schemas.py                   # T0/T1/T2 数据结构、冲突事件、回滚报告与调用遥测
  memory.py                    # 三层溯源黑板 + JTMS 级联回滚 + 确定性时间覆盖保留校验
  verifier.py                  # 确定性符号校验器（T1 修订拦截、物理通行、异地重叠、证词冲突）
  llm_client.py                # 本地 vLLM + DeepSeek API 统一客户端、JSON 校验重试与计费核算
  agents.py                    # Extractor / Investigator / Re-reasoner / Blind Arbiter / Final Verdict
  runner.py                    # 端到端多步编排与完整 trace.json 落盘
  evaluator.py                 # 100% 规则脚本自动评分器（任务成功率、记忆一致性、stale 污染率）
benchmarks/                    # 统一案件 Schema 与开发/压测样本库
  case_schema.json             # 案件 JSON 规范模板
  dev_counterfactual/          # 15 步反事实对照案（dev_cf_01a / dev_cf_01b）
  dev_pilot/                   # 4 个跨行业脱敏样本（医疗 / 金融 / 文物 / 海运）
  stress_test/                 # 24 步换皮压测 + 30 步《复苏的逆转》极限压测
demo/                          # 交互式法庭审理可视化网页与本地立绘资源
  courtmem_pk_demo.html        # 极简 7 幕 PK 对决版（dev_cf_01b）
  rise_from_ashes_replay.html  # 30 步《复苏的逆转》全流程回放版
  assets/                      # 高清赛璐璐动漫法庭背景与角色立绘
scripts/                       # 实验运行、防捷径检测、评分与可视化构建脚本
  run_experiment.py            # 统一批跑 All-Small / All-Large / Hybrid 与消融实验
  run_shortcut_check.py        # 单步防捷径盲测验证脚本
  score_traces.py              # 独立自动评分复核脚本
  build_cf01b_duel_html.py     # 生成极简 PK 可视化网页
  build_rfa_replay_html.py     # 生成 30 步全轨迹可视化网页
tests/
  test_memory_and_eval.py      # 8 项核心记忆、回滚、校验器与反事实单测
runs/*/summary.json            # 各阶段实测汇总指标 JSON
PHASE1_REPORT.md               # 第一阶段详细技术与实验报告
```

---

## 🚀 快速开始

### 1. 安装依赖并运行单元测试

```bash
pip install -r requirements.txt
PYTHONPATH=. pytest -v tests/test_memory_and_eval.py
```

### 2. 配置大小模型接口

- **大模型（DeepSeek API）**：通过环境变量配置密钥（切勿将密钥提交至仓库）：
  ```bash
  export DEEPSEEK_API_KEY="your-deepseek-api-key"
  export DEEPSEEK_BASE_URL="https://api.deepseek.com"
  ```
- **本地小模型（vLLM OpenAI 兼容接口）**：启动 `Qwen/Qwen3.5-4B`（或任意 OpenAI 兼容本地小模型），例如：
  ```bash
  vllm serve Qwen/Qwen3.5-4B --served-model-name qwen3.5-4b --port 8108 --max-model-len 32768
  ```

### 3. 运行三组主对比与消融实验

```bash
# 运行 All-Small / All-Large / Hybrid 三组主实验
python scripts/run_experiment.py \
  --cases benchmarks/dev_counterfactual/dev_cf_01a.json benchmarks/dev_counterfactual/dev_cf_01b.json \
  --modes all_small all_large hybrid \
  --enable-rollback --arbitration-mode blind \
  --small-base-url http://127.0.0.1:8108/v1 \
  --small-model-id qwen3.5-4b \
  --large-model-id deepseek-v4-pro \
  --output-dir runs/my_experiment

# 消融 1：关闭 JTMS 级联回滚
python scripts/run_experiment.py \
  --cases benchmarks/dev_counterfactual/dev_cf_01b.json \
  --modes hybrid --disable-rollback --arbitration-mode blind \
  --small-base-url http://127.0.0.1:8108/v1 \
  --output-dir runs/my_ablations --tag no_rollback

# 消融 2：关闭物理盲审（暴露小模型主观推论，测试 RLHF 讨好风险）
python scripts/run_experiment.py \
  --cases benchmarks/dev_counterfactual/dev_cf_01b.json \
  --modes hybrid --enable-rollback --arbitration-mode naive \
  --small-base-url http://127.0.0.1:8108/v1 \
  --output-dir runs/my_ablations --tag naive_arb
```

### 4. 单步防捷径体检与独立复核评分

```bash
# 检查新构造案例是否存在单步捷径泄露
python scripts/run_shortcut_check.py --cases benchmarks/dev_pilot/*.json --small-base-url http://127.0.0.1:8108/v1

# 对已有 trace.json 重新运行确定性自动评分
python scripts/score_traces.py runs/my_experiment/trace_*.json
```
