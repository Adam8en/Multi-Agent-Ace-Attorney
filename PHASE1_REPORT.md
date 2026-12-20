# CourtMem-MAS 第一阶段最小闭环开发与实验阶段性报告（v2 完整版）

**更新时间**：2026-12-19  
**工作目录**：`/home/lijiajun/Senior Artificial Intelligence`  
**阶段范围**：完成审阅修改（独立证据确定性时间覆盖校验、全角色结构化类型校验与有限重试、去除 Step 10 单步捷径、反捷径对照测试）并跑通全部 **10/10 组零 HTTP 错误完整实验**（6 组主对比 + 4 组机制消融 + 8 组反捷径对照）。**暂未扩展正式测试集，等待审阅。**

---

## 1. v2 审阅修改落实清单

| 审阅要求 | v2 实现与验证结果 | 对应文件 |
| :--- | :--- | :--- |
| 修复独立证据校验漏洞 | 在 `cascade_retract()` 新增 `_validate_independent_preservation_group()`：对 `CLEARED` 推论强制校验候选独立支持组中非案发楼层 T1 时间段是否真实覆盖当前 `ACTIVE` 的 `crime_window`，拦截 LLM 误报并记录至 `rejected_preservation_groups`；`All-Large` `dev_cf_01a` 旧污染率由 v1 的 `0.600` 降至 **`0.000`** | `courtmem_mas/memory.py`, `tests/test_memory_and_eval.py` |
| 增加结构化输出类型校验与有限重试 | 为 Extractor / Investigator / Re-reasoner / Arbiter / Final Verdict 新增逐角色类型校验器；`call_json()` 支持最多 2 次纠错重试，**每次重试均如实计入 `call_logs`、`total_model_calls` 与 Token/费用** | `courtmem_mas/agents.py`, `courtmem_mas/llm_client.py` |
| 去除 Step 10 单步捷径，提高隐式多跳难度 | Step 10 改为纯底层硬件原始寄存器日志（仅含 `BUS-CTRL-01 / #9F4A` 或 `PORT-KEY-02 / #BIO-07`，**零嫌疑人姓名、零 `S1–S4` 编号、零人工归因**），凭证归属表拆分至 Step 2（跨 8 步多跳）；Steps 1–9 与 11–15 逐字节一致 | `benchmarks/dev_counterfactual/dev_cf_01a.json`, `dev_cf_01b.json` |
| 新增“仅提供第 10 步证据”反捷径对照测试 | 已实现 `scripts/run_shortcut_check.py`，在 `abstain_allowed` 与 `forced_choice` 双协议下验证大小模型均无法仅凭 Step 10 破案或完成反事实翻转 | `scripts/run_shortcut_check.py`, `runs/phase1_v2/shortcut_check.json` |

---

## 2. “仅提供第 10 步证据”反捷径对照结果（`runs/phase1_v2/shortcut_check.json`）

| 模型 | 对照协议 | `dev_cf_01a` (真凶 S3) | `dev_cf_01b` (真凶 S1) | 反事实配对通过 | 结论 |
| :--- | :--- | :---: | :---: | :---: | :--- |
| `qwen4-35b-a3b-bf16` | 允许弃权 (`abstain_allowed`) | `INSUFFICIENT_EVIDENCE` (0) | `INSUFFICIENT_EVIDENCE` (0) | **0/1** | 无法从 Step 10 推断任何嫌疑人 |
| `qwen4-35b-a3b-bf16` | 强迫四选一 (`forced_choice`) | `S1` (错) | `S3` (错) | **0/1** | 反向盲猜，无捷径 |
| `deepseek-v4-pro` | 允许弃权 (`abstain_allowed`) | `INSUFFICIENT_EVIDENCE` (0) | `INSUFFICIENT_EVIDENCE` (0) | **0/1** | 无法从 Step 10 推断任何嫌疑人 |
| `deepseek-v4-pro` | 强迫四选一 (`forced_choice`) | `S1` (错) | `S1` (蒙对) | **0/1** | 位置偏置全猜 S1，无法翻转 |

---

## 3. v2 完整实验结果（全部 10/10 组 `http_errs = 0`）

> **模型与计费口径**：Small = 本地 `qwen4-35b-a3b-bf16`（3B 激活 MoE，实际 API 费 `$0`，等效云端参考价 Input `$0.10/1M`、Output `$0.30/1M`）；Large = `deepseek-v4-pro`（官方标准峰值 Input Miss `$1.32/1M`、Hit `$0.044/1M`、Output `$3.96/1M`，非峰半价）。大模型调用比例严格按 **`large_model_calls / total_model_calls`** 计算。

### 3.1 三组受控主对比（同架构/同记忆/同权限，仅改变模型配置：`runs/phase1_v2/summary.json`）

| 实验组 | 案件 | 真凶 (预测/真值) | 严格成功 | 矛盾召回 | 逐轮记忆一致性 | 旧污染残留率 | 独立证据保留 | 大模型调用比例 (`L/Total`) | 总 Token (`Small / Large`) | 实际 API 费 (Peak / Off-Peak) | 等效云端总费 (Peak) | Schema 重试 |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **All-Small** | `dev_cf_01a` | S3 / S3 | 1 | 1.00 | 0.887 | **0.000** | True | 0/40 (**0.00%**) | 202,779 (`202,779 / 0`) | `$0.00000` / `$0.00000` | `$0.02498` | 0 |
| **All-Small** | `dev_cf_01b` | S1 / S1 | 1 | 1.00 | 0.900 | **0.000** | True | 0/39 (**0.00%**) | 212,955 (`212,955 / 0`) | `$0.00000` / `$0.00000` | `$0.02658` | 0 |
| **All-Large** | `dev_cf_01a` | S3 / S3 | 1 | 1.00 | **1.000** | **0.000** | True | 41/41 (**100.00%**) | 160,949 (`0 / 160,949`) | `$0.18160` / `$0.09080` | `$0.18160` | 0 |
| **All-Large** | `dev_cf_01b` | S1 / S1 | 1 | 1.00 | 0.838 | **0.000** | True | 41/41 (**100.00%**) | 162,584 (`0 / 162,584`) | `$0.17856` / `$0.08928` | `$0.17856` | 0 |
| **Hybrid (Blind+RB)** | `dev_cf_01a` | S3 / S3 | 1 | 1.00 | **0.900** | **0.000** | True | 12/44 (**27.27%**) | 232,579 (`178,162 / 54,417`) | `$0.05741` / `$0.02870` | `$0.07994` | 1 |
| **Hybrid (Blind+RB)** | `dev_cf_01b` | S1 / S1 | 1 | 1.00 | **0.900** | **0.000** | True | 11/44 (**25.00%**) | 226,466 (`176,880 / 49,586`) | `$0.05307` / `$0.02653` | `$0.07515` | 2 |

### 3.2 两组核心机制消融（基于 `Hybrid`：`runs/phase1_v2_ablations/`）

| 消融配置 | 案件 | 真凶 | 严格成功 | 逐轮记忆一致性 | 旧污染残留率 | 独立证据保留 | 大模型调用比例 (`L/Total`) | 总 Token (`Small / Large`) | 实际 API 费 (Peak / Off-Peak) | 等效云端总费 (Peak) | Schema 重试 |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Hybrid w/o Rollback** (`rb=0`) | `dev_cf_01a` | S3 / S3 | 1 | 0.879 | **1.000** | True | 11/42 (26.19%) | 220,560 (`169,984 / 50,576`) | `$0.05540` / `$0.02770` | `$0.07702` | 1 |
| **Hybrid w/o Rollback** (`rb=0`) | `dev_cf_01b` | S1 / S1 | 1 | 0.879 | **0.200** | True | 8/39 (20.51%) | 201,898 (`165,074 / 36,824`) | `$0.04246` / `$0.02123` | `$0.06343` | 1 |
| **Hybrid w/ Naive Arb** (`arb=naive`) | `dev_cf_01a` | S3 / S3 | 1 | 0.900 | 0.000 | True | 12/43 (27.91%) | 301,309 (`179,928 / 121,381`) | **`$0.15292`** / `$0.07646` | `$0.17561` | 3 |
| **Hybrid w/ Naive Arb** (`arb=naive`) | `dev_cf_01b` | S1 / S1 | 1 | 0.954 | **0.600** | True | 12/44 (27.27%) | 316,292 (`195,252 / 121,040`) | **`$0.15738`** / `$0.07869` | **`$0.18195`** | 3 |

---

## 4. 核心实验洞察与诚实分析

1. **三组主对比 Trade-off**：
   - `Hybrid (Blind + Rollback)` 以 **25.0%～27.3%** 的大模型实际调用比例，实现两案反事实翻转全部成功（2/2）、旧污染残留率 **`0.000`**、独立证据保留 **`True`**，相比 `All-Large` 降低 **68.4%～70.3%** 实际 API 费用（`$0.180` → `$0.053–$0.057`）与 **56.0%～57.9%** 等效云端总费用。
2. **独立证据硬校验漏洞修复已验证**：
   - v1 中 `All-Large` (`dev_cf_01a`) 因误把 `["F003"]` 标成独立路径导致 `stale = 0.600`；v2 加入确定性时间覆盖校验后，**三组主实验（共 6 轮）全部实现 `stale_pollution_rate = 0.000`**。
3. **两项消融清晰验证机制价值**：
   - **关闭级联回滚 (`rb=0`)**：旧污染残留率立即反弹至 **`1.000`** (`dev_cf_01a`) 与 **`0.200`** (`dev_cf_01b`)，记忆一致性下滑至 `0.879`。
   - **关闭盲审改用 `naive` 仲裁 (`arb=naive`)**：由于未隔离小模型历史与 T2 推论，不仅导致大模型输入 Token 翻倍以上、实际 API 费用暴涨 **2.7×～3.0×**（`$0.153–$0.157`，等效云端总费 `$0.182` 甚至**超过 `All-Large`**！），还引发了更多 Schema 重试（每案 3 次）与 `dev_cf_01b` 上的旧污染残留（`stale = 0.600`）。
4. **两条诚实的评测/能力边界观察（供第二阶段扩写正式测试集参考）**：
   - **观察 A（`mem = 0.900` 的真实来源）**：v2 在 Step 2 加入了“S2、S4 无任何 302 保险柜通道权限”的登记表，导致 `Hybrid`、`All-Large (01b)` 和 `All-Small (01b)` 在 Step 3 就合理地提前排除了 `S2/S4`，而评分表 `step_truth[3]` 仍沿用 v1 预期（等到 Step 11 咖啡厅日志才排除 `S2`），造成了 0.100 的形式扣分。后续正式测试集应确保 Step 2 登记表与 `step_truth` 的最早可排除步数严格对齐（若希望 `S2` 保持嫌疑至 Step 11，则不应在 Step 2 写死其无权限）。
   - **观察 B（`All-Small (qwen4-35b-a3b-bf16)` 仍达到 2/2 严格成功）**：尽管已彻底消除 Step 10 单步捷径，在完整 T0/T1/T2 共享白板与确定性冲突检测支撑下，3B 激活 MoE 的 Qwen4 在两案上仍完成多跳破案（但 `dev_cf_01a` Steps 3–7 仍出现 `t1_crime_window` 提取漏失导致 `mem=0.887`）。后续切换至单卡 3090 运行已下载的 `Qwen/Qwen3.5-4B`（或更小稠密模型）并扩展至 12～15 个含隐式语义矛盾的正式测试集后，大小模型在终局任务成功率上的能力边界将更充分地显现。

---

## 5. `Qwen/Qwen3.5-4B` 硬件资源规格（供后续切换小模型参考）

* **磁盘空间**：`8.8 GB`（已下载至 `/home/lijiajun/models/Qwen3.5-4B`，BF16 两分片 5.0G + 3.8G）
* **显存占用**：BF16 权重约 `8.5 GB` + 32K 上下文 KV Cache 与激活约 `3～5 GB` ≈ **总计 `11～14 GB`**
* **4 卡 RTX 3090（24 GB × 4）**：**完全足够且非常富余——仅需 1 张 3090 跑 `bfloat16` 即可**（剩余约 10 GB 显存），其余 3 卡空闲；注意 3090 为 Ampere 架构，直接用 BF16，不启用 FP8。

---

## 6. 交付物索引

* 核心源码：[courtmem_mas/](file:///home/lijiajun/Senior%20Artificial%20Intelligence/courtmem_mas/)
* 案件模板与反事实开发对：[case_schema.json](file:///home/lijiajun/Senior%20Artificial%20Intelligence/benchmarks/case_schema.json)、[dev_cf_01a.json](file:///home/lijiajun/Senior%20Artificial%20Intelligence/benchmarks/dev_counterfactual/dev_cf_01a.json)、[dev_cf_01b.json](file:///home/lijiajun/Senior%20Artificial%20Intelligence/benchmarks/dev_counterfactual/dev_cf_01b.json)
* 运行、评分与反捷径脚本：[run_experiment.py](file:///home/lijiajun/Senior%20Artificial%20Intelligence/scripts/run_experiment.py)、[score_traces.py](file:///home/lijiajun/Senior%20Artificial%20Intelligence/scripts/score_traces.py)、[run_shortcut_check.py](file:///home/lijiajun/Senior%20Artificial%20Intelligence/scripts/run_shortcut_check.py)
* 单元测试：[test_memory_and_eval.py](file:///home/lijiajun/Senior%20Artificial%20Intelligence/tests/test_memory_and_eval.py)（7/7 通过）
* 完整真实轨迹与汇总（10 份零 HTTP 错误 `trace.json` + 反捷径对照）：
  - 主对比：[runs/phase1_v2/summary.json](file:///home/lijiajun/Senior%20Artificial%20Intelligence/runs/phase1_v2/summary.json) + 6 份 `trace_*.json`
  - 消融：[runs/phase1_v2_ablations/summary_no_rollback.json](file:///home/lijiajun/Senior%20Artificial%20Intelligence/runs/phase1_v2_ablations/summary_no_rollback.json)、[summary_naive_arb.json](file:///home/lijiajun/Senior%20Artificial%20Intelligence/runs/phase1_v2_ablations/summary_naive_arb.json) + 4 份 `trace_*.json`
  - 反捷径对照：[runs/phase1_v2/shortcut_check.json](file:///home/lijiajun/Senior%20Artificial%20Intelligence/runs/phase1_v2/shortcut_check.json)
