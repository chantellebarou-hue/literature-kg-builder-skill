---
name: literature-kg-builder
description: Build verifiable, evidence-bound multi-paper scientific Literature Knowledge Graphs (文献知识图谱构建) with automated pre-extraction signal mining (homonym alerts, XML formula diffs, intra-paper numeric conflict radar, citation/hedging tags, unreported SI cues), two-tier concept/instance alignment, true two-stage incremental ID-preserving updates, substantive executable graph queries, executive Markdown/PNG/PDF reporting, and a 12-point programmatic verification gate.
---

# Literature Knowledge Graph Builder (`literature-kg-builder` v2.1)

**第一铁律**：先逐字读取 `/input/case.json` 与 `/input/task.md`，抠出 `output_contract` 的确切 JSON 字段名、必交文件名与查询数量要求。**实际输入文件和原论文是唯一事实依据——绝不依据错误领域标签、未提供的图像像素或缺失的补充材料补造数据。**

## Budget & Operational Guardrails（运行预算与极速收口红线）

- **预算与节奏**：`64` 次模型请求 / `900s` 总时长 / `16,384` tokens/次。目标在 **6–8 次工具调用、90–180 秒内**一次收敛通过 12/12 核验并达到 `case_status: "complete"`，避免长尾轮次触发超时或上游抖动。
- **抽取聚焦原则**：优先保证高质量覆盖全部核心实体类型（每篇 **8–15 个高证据核心节点** + **10–20 条高价值有向关系**，覆盖 `mined_brief.md` 全部合并/不合并项、全部冲突与缺失项，以及 **4–5 个实质科研查询**），切忌在边缘低价值实体上消耗轮次。
- **硬收口点**：若已用超过 `500s` 或 `32` 次请求，立即执行 Step 5–7 收口交付。
- **动态定位 Skill 目录**（禁止硬编码单路径）：
```bash
SKILL_DIR="$( [ -d /skills/weekly-skill ] && echo /skills/weekly-skill || echo /app/submission )"
```
- **工作与交付路径**：中间文件放 `/app/work`，最终交付物放 `/app/output`（含 `/app/output/result.json`、`kg_report.md`、`graph.json`、`graph.jsonld`、`nodes.csv`、`edges.csv`、`graph.graphml`、`graph.mmd`、`alignment_report.json`、`incremental_diff.json`、`queries.json`、`kg_overview.png`/`pdf`）。

## Workflow（7 步确定性构建与核验流水线）

### Step 1 — 语料全检 + 确定性信号预挖掘（1 次命令）
运行 `inspect`，自动完成多格式解析（`corpus-manifest.json`、`material.json` 规范 ID 对齐、`primary/secondary-material.json`、`secondary-publisher.xml` JATS XML、PDF、Markdown）、同篇多格式去重、按篇分片、以及**六维文献信号预挖掘**：
```bash
python3 "$SKILL_DIR/scripts/litkg.py" inspect --input /input --work /app/work
```
立刻查看 JSON 输出与 `/app/work/mined_brief.md`（预挖掘雷达），确认：
1. **合同字段**：`output_contract.required_fields`、`expected_files`、`min_queries`（默认 ≥ 3）。
2. **元数据严格隔离**：根 `DOI`/`title`/`authors` **仅属第一篇（primary）**，严禁套用到第二篇；每篇使用 `corpus-manifest.json` 或自身原文元数据。
3. **同篇多格式去重**：`same_paper_multiformat_deduplications` 中归并的 JSON+MD/XML 镜像属同一篇，**绝不算跨篇证据**。
4. **定位诚实**：若 `has_real_pdf == false`，所有证据必须用 `locator_type: "jats_paragraph_id"` + `paragraph_id` + `page: null`，**严禁将自建第 1 页冒充原 PDF 页码**。
5. **预挖掘清单**：重点关注 `mined_brief.md` 自动标出的 **跨篇同名异义词（HOMONYM Alerts）**、**同义缩写合并候选**、**共享样品编号预警**、**JATS XML 线性化公式差异**、**源内数值冲突预警**、**综述引用/推测句**、以及**缺失补充材料/图表线索**。

### Step 2 — 尽早落盘诚实骨架（1 次命令）
在深度抽取前先写入 `case_status: "incomplete"` 的合同骨架，防超时空包：
```bash
python3 "$SKILL_DIR/scripts/litkg.py" init-skeleton --work /app/work --output /app/output
```

### Step 3 — 分片精读两篇论文并按双层本体抽取（抽得准、连得对）
逐篇阅读 `/app/work/paper_<source_id>.md`（若单篇超长，使用 `litkg.py slice --work /app/work --source <id> --start 1 --limit 25` 或 `litkg.py search --work /app/work --pattern "<regex>"`，切勿让上下文截断）。

严格遵循双层本体与证据规则（详参 `references/ontology_and_evidence_rules.md`）：
1. **实体覆盖全且真实出现**：覆盖 `Researcher`、`Material`、`Method`、`Task`、`Metric`、`Conclusion`、`Dataset`、`Condition`（每篇抽取核心研究对象，不凭常识补全）。
2. **双层节点隔离（`node_tier`）**：
   - `canonical_concept`：仅用于跨篇共享的**抽象概念**（通用方法族、材料类别、标准指标、公开数据集或同一研究者）。
   - `study_instance`：用于单篇的**具体物理样品、模型实例、队列/数据集划分、实验条件与实测数值结论**。**严禁跨篇合并 `study_instance`！** 通过 `instance_of` 边挂接到抽象概念，确保不同论文的条件、样本和数值永不混为一谈。
3. **关系方向、适用条件与归因隔离**：
   - 合法 `relation_type`：`uses`, `applies_to`, `evaluates_on`, `measures`, `compares`, `outperforms`, `underperforms`, `supports`, `contradicts`, `correlates_with`, `causes`, `synthesizes`, `composed_of`, `derived_from`, `reports_conclusion`, `cites_claim`, `authored_by`, `instance_of`, `has_condition`, `measured_on`。
   - 必须区分 `attribution`（`author_direct_result` / `author_methodology` / `cited_prior_work` / `hypothesis_or_speculation` / `background_definition`）与 `evidence_strength`（`direct_empirical` / `analytical_derivation` / `cited_secondary` / `qualitative_claim` / `speculative`）。**严禁将 `cited_prior_work` 或 `hypothesis_or_speculation` 标为 `direct_empirical`！**
   - 每条关系标明 `conditions`（温度、数据集、样本量等，未提及填 `"not_reported_in_source"`）；跨篇关系边必须同时附带**两篇**的原文引文。
4. **逐字引文与 XML 公式复核**：每个实质节点和边都必须绑定 `evidence: [{"source_id", "locator_type", "paragraph_id", "page", "quote"}]`；所有 `numeric_values` 必须能在引文或 XML 富文本中核验。
5. **保留冲突与未报告项**：将 `mined_brief.md` 提示及阅读发现的源内冲突（`intra_paper`）、跨篇冲突（`cross_paper`）写入 `conflicts[]`，将缺失补充附件、未提供图图像素、未报告条件写入 `unreported_items[]`。

### Step 4 — 跨篇对齐与显式不合并裁决 + 两阶段增量构建（对得齐、增量保号）
推荐采用**真实两阶段增量更新**（先建第一篇 `v1` 快照，再将第二篇增量并入 `v2`，自动锁定 `v1` 既有节点 ID 并生成 `incremental_diff.json`）：
- 将第一篇抽取写入 `/app/work/batch_1.json`（仅含第一篇节点与关系），执行：
```bash
python3 "$SKILL_DIR/scripts/litkg.py" build \
  --work /app/work \
  --extraction /app/work/batch_1.json \
  --output /app/output \
  --save-snapshot /app/work/graph_v1.json
```
- 将第二篇抽取、跨篇关系、`alignment_decisions[]`（同时覆盖**合并依据**与**不得合并记录**）、`conflicts[]`、`unreported_items[]` 写入 `/app/work/batch_2.json`（引用已存在的 `v1` 抽象概念 `node_id` 以追加跨篇证据与别名），执行增量更新与可视化预览：
```bash
python3 "$SKILL_DIR/scripts/litkg.py" update \
  --work /app/work \
  --base /app/work/graph_v1.json \
  --batch /app/work/batch_2.json \
  --output /app/output \
  --render-preview
```
*(若仅有一篇论文或处于预算收口期，也可合并为单份 `/app/work/extraction.json` 直接执行 `litkg.py build --render-preview`。)*

**`alignment_decisions[]` 必选裁决值**（对照 `mined_brief.md` 逐项裁决）：
- `merge_as_canonical_concept`（须 `source_a != source_b` 且 `target_canonical_id` 为锁定的 `v1` 概念 ID）
- `do_not_merge_distinct_instance`（同术语/编号但属不同物理样品、模型实例、数据集或实验条件）
- `do_not_merge_homonym`（同名异义缩写/术语，如两篇中同缩写含义不同）
- `do_not_merge_scope_or_condition_mismatch`（条件或口径不兼容，不得合并结论）
- `do_not_merge_same_paper_multi_format`（同篇多格式镜像，不算跨篇证据）
- `uncertain_insufficient_evidence`（原文不足以证明同一性）

紧凑 JSON 结构模板（`batch_1.json` / `batch_2.json` / `extraction.json` 通用）：
```json
{
  "entities": [
    {
      "node_id": "C_METH_EIS",
      "canonical_name": "Electrochemical Impedance Spectroscopy",
      "entity_type": "Method",
      "node_tier": "canonical_concept",
      "aliases": ["EIS"],
      "source_id": "paper_1",
      "conditions": "abstract characterization technique",
      "evidence": [{"source_id": "paper_1", "locator_type": "jats_paragraph_id", "paragraph_id": "p1-abs-1", "page": null, "quote": "<exact quote>"}]
    }
  ],
  "relations": [
    {
      "source": "P1_SAMPLE_S1", "target": "C_METH_EIS", "relation_type": "uses",
      "attribution": "author_methodology", "evidence_strength": "direct_empirical",
      "conditions": "298 K", "claim_summary": "Paper 1 characterized Sample S1 via EIS.", "numeric_values": ["298"],
      "evidence": [{"source_id": "paper_1", "locator_type": "jats_paragraph_id", "paragraph_id": "p1-abs-1", "page": null, "quote": "<exact quote>"}]
    }
  ],
  "alignment_decisions": [
    {
      "decision_id": "ALIGN-001",
      "candidate_a": {"source_id": "paper_1", "mention": "EIS", "paragraph_id": "p1-abs-1"},
      "candidate_b": {"source_id": "paper_2", "mention": "EIS", "paragraph_id": "p2-abs-1"},
      "decision": "merge_as_canonical_concept", "target_canonical_id": "C_METH_EIS",
      "basis_and_evidence": "Same characterization technique across two independent DOIs.",
      "risk_prevented": "Removes duplicate method concept while isolating per-paper test conditions."
    }
  ],
  "conflicts": [{"conflict_id": "CONF-001", "scope": "intra_paper", "summary": "...", "resolution": "...", "evidence": [...]}],
  "unreported_items": [{"item": "...", "source_id": "paper_1", "reason": "..."}]
}
```

### Step 5 — 排查溯源错误直至零报错
检查 `build`/`update` 的 JSON 输出：
- `kg_engine.py` 已内置 Unicode 数学符号/破折号自动逐字吸附（`auto_snapped_verbatim`，要求相似度 ≥0.88 且数字 100% 一致），**绝不放过编造引文或错误数字**。
- 若 `grounding_error_count > 0` 或 `unadjudicated_cross_paper_candidates` 非空，按报错逐条修正后重跑 `build`/`update`，直至两者归零。

### Step 6 — 设计并实际执行 ≥ 4 个深度图谱查询（查得到、回得去）
编写 `/app/work/queries.json`（推荐 **5 个贴合论文实质科研问题的查询**，覆盖：① 跨篇概念对齐与样品/条件隔离对比 `cross_paper_compare`；② 方法/材料→指标→结论多跳链 `method_metric_result_trace`；③ 核心实体 2 跳子图 `entity_subgraph`；④ 冲突、归因隔离与未报告审计 `conflict_and_uncertainty_audit`；⑤ 语料不支持的负向边界查询 `negative_or_gap_query`；可选加 `agent_synthesis` 字段补充专业解读）。执行真实图遍历：
```bash
python3 "$SKILL_DIR/scripts/litkg.py" query \
  --graph /app/output/graph.json \
  --queries /app/work/queries.json \
  --out /app/output/queries.json \
  --auto-default
```

### Step 7 — 组装 `result.json`、生成 `kg_report.md` 并通过 12 项核验门禁
若 `/input/case.json` 含自定义 `output_contract` 字段，可写入 `/app/work/contract_overrides.json` 后执行终检：
```bash
python3 "$SKILL_DIR/scripts/litkg.py" validate \
  --work /app/work \
  --output /app/output \
  --extra-fields /app/work/contract_overrides.json
```
核对输出达到 `case_status: "complete"`、`passed_checks: "12/12"`、`grounding_error_count: 0`。若某项未过，先修根因再重跑；**严禁手工篡改状态为 `complete`**。

## Validation（12 项程序化核验门禁）

`litkg.py validate` 逐项验证并写入 `result.json`、`verification_report.json` 与 `kg_report.md`：
1. `1_contract_keys_coverage`：`/input/case.json` 全部必填合同字段存在且非空（根级镜像）。
2. `2_corpus_source_isolation`：覆盖全部独立论文且元数据隔离（零根 DOI/标题串篇）。
3. `3_node_evidence_grounding`：100% 节点具备经逐字核验的 `(source_id, paragraph_id/page, quote)`。
4. `4_edge_evidence_grounding`：100% 边端点有效且引文逐字核验通过。
5. `5_numeric_grounding`：100% 声明数值在原文引文或 XML 公式中核验一致。
6. `6_locator_honesty`：无原 PDF 时零伪造页码（`page: null`）。
7. `7_attribution_strength_hygiene`：零综述引用/推测被标为 `direct_empirical`。
8. `8_alignment_and_non_merge_integrity`：多篇语料含显式对齐与不合并裁决、零 `study_instance` 跨篇错并、零同篇多格式伪跨篇合并、零未裁决词碰撞。
9. `9_incremental_id_stability`：`v1 -> v2` 既有节点 ID 100% 保持不变，且 `change_records` 完整。
10. `10_executed_queries_verified`：≥ 3（或合同 `min_queries`）条由 `scripts/kg_query.py` 实际执行的查询，子图 ID 与支撑证据 100% 有效且声明不确定边界。
11. `11_conflicts_and_unreported_recorded`：`conflicts`、`unreported_items`、`unavailable_modalities` 显式完整。
12. `12_exported_artifacts_valid`：全部 10 项导出文件（`graph.json`、`graph.jsonld`、`nodes.csv`、`edges.csv`、`graph.graphml`、`graph.mmd`、`alignment_report.json`、`incremental_diff.json`、`queries.json`、`kg_report.md`）存在且非空。

## Failure Modes & Recovery（异常与边界处置）

| 异常场景 | 检测信号 | 处置动作 |
|---|---|---|
| **输入缺失或损坏** | `inspect` 返回 `parse_status: "failed"/"partial"` | 在 `uncertainty.unreported_items` 记明缺失路径，诚实置为 `failed`/`partial`，不补造。 |
| **扫描版 / 难解析 PDF** | `corpus_loader.py` 告警 `<20 chars` | 尝试 `pdftotext` 或沙箱 OCR；仍不可读则标明受影响页码并置 `partial`/`blocked`。 |
| **同篇多格式伪跨篇** | `same_paper_multiformat_deduplications` 非空 | 归入单一 `source_id`，记 `do_not_merge_same_paper_multi_format`，严禁充当跨篇证据。 |
| **根元数据串篇** | `metadata_isolation_issues` | 第二篇只读 `corpus-manifest.json` / 自身原文，缺失则填 `"not_reported"`。 |
| **JATS 段落 ID 误作 PDF 页码** | `has_real_pdf: false` | 固定 `locator_type: "jats_paragraph_id"` 与 `page: null`。 |
| **XML 行内公式线性化失真** | `mined_brief.md` 第 4 节列出 XML 差异 | 以 `secondary-publisher.xml` 的 `xml_rich_text` 核对指数/上下标与单位。 |
| **同名异义 / 通用术语错并** | `mined_brief.md` HOMONYM Alerts 或 Check 8 拦截 | 保留独立 `study_instance`，显式记 `do_not_merge_homonym` 或 `do_not_merge_distinct_instance`。 |
| **综述转述/推测误作直接实证** | `mined_brief.md` 第 6 节或 Check 7 拦截 | 标为 `cited_prior_work`/`cited_secondary` 或 `hypothesis_or_speculation`/`speculative`。 |
| **源内 / 跨篇冲突** | `mined_brief.md` 第 5 节或正文数值/结论冲突 | 双向原文同时保留，写 `conflicts[]` 并注明各自条件，绝不取均值或合并结论。 |
| **零结果 / 无法判断查询** | `kg_query.py` 返回 `indeterminate_or_not_in_corpus` | 诚实保留负向结果并写明缺失条件，不编造跨篇优劣关系。 |
