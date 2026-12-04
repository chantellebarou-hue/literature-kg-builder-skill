# Minimal Illustrative Call Example (v2.0)

> **[ILLUSTRATIVE SYNTHETIC EXAMPLE ONLY]**  
> All papers, DOIs, numbers, and graph entities below are purely fictional synthetic placeholders illustrating the v2 interface (`inspect` + `miner` + two-stage `build -> update` + `query` + `validate`). This is **NOT** a formal test case or prepared answer.

---

## 1. Synthetic Two-Paper Input Layout (`/tmp/demo_input/`)

```text
/tmp/demo_input/
├── case.json               # case_id, root primary metadata, output_contract
├── task.md                 # Task instructions & constraints
├── corpus-manifest.json    # Two independent DOIs & licenses
├── primary-material.json   # Synthetic Paper 1 (JATS paragraph_ids)
└── secondary-material.json # Synthetic Paper 2 (JATS paragraph_ids)
```

---

## 2. Exact v2 Two-Stage Incremental CLI Invocation

```bash
SKILL_DIR="/skills/weekly-skill"

# Step 1: Inspect corpus + mine homonyms/merges/XML diffs/conflicts/unreported cues
python3 "$SKILL_DIR/scripts/litkg.py" inspect --input /tmp/demo_input --work /tmp/demo_work

# Step 2: Persist early honest `incomplete` skeleton
python3 "$SKILL_DIR/scripts/litkg.py" init-skeleton --work /tmp/demo_work --output /tmp/demo_output

# Step 3–4a: Build v1 graph from Paper 1 & save locked v1 snapshot
python3 "$SKILL_DIR/scripts/litkg.py" build \
  --work /tmp/demo_work \
  --extraction /tmp/demo_work/batch_1.json \
  --output /tmp/demo_output \
  --save-snapshot /tmp/demo_work/graph_v1.json

# Step 4b: True incremental update merging Paper 2 + alignments + conflicts into locked v1
python3 "$SKILL_DIR/scripts/litkg.py" update \
  --work /tmp/demo_work \
  --base /tmp/demo_work/graph_v1.json \
  --batch /tmp/demo_work/batch_2.json \
  --output /tmp/demo_output \
  --render-preview

# Step 6: Execute >=3 real graph queries with substantive scientific answers
python3 "$SKILL_DIR/scripts/litkg.py" query \
  --graph /tmp/demo_output/graph.json \
  --queries /tmp/demo_work/queries.json \
  --out /tmp/demo_output/queries.json \
  --auto-default

# Step 7: Generate kg_report.md, assemble result.json & pass 12-point verification gate
python3 "$SKILL_DIR/scripts/litkg.py" validate \
  --work /tmp/demo_work \
  --output /tmp/demo_output
```

---

## 3. Illustrative v2 Output Excerpt (SYNTHETIC DEMO)

```json
{
  "schema_version": "litkg-result/v2",
  "case_id": "selftest-v2-demo",
  "status": "complete",
  "parse_status": "ok",
  "case_status": "complete",
  "incremental_update_log": {
    "preserved_existing_ids_verified": true,
    "incremental_diff": {
      "mode": "two_stage_incremental_update",
      "base_node_count": 3,
      "final_node_count": 5,
      "v1_node_ids_preserved_ratio": 1.0,
      "nodes_reused_or_evidence_appended": ["C_DFT"]
    }
  },
  "executed_queries": [
    {
      "query_id": "Q1",
      "query_type": "cross_paper_compare",
      "executed_by": "scripts/kg_query.py",
      "answer_status": "answered",
      "answer_summary": "Shared canonical concept(s) across paper_1, paper_2: Density Functional Theory (aliases=['DFT']). Isolated paper-scoped instances (conditions/numbers NOT pooled): paper_1: Catalyst Alpha (Paper 1) [cond: 300 K, CO2 reduction; vals: ['92.4', '300']; paper_1:p1-1] || paper_2: Catalyst Beta (Paper 2) [cond: 350 K; vals: ['81.0', '350']; paper_2:p2-1]."
    }
  ],
  "verification": {
    "parse_status": "ok",
    "case_status": "complete",
    "passed_count": 12,
    "total_checks": 12,
    "grounding_error_count": 0
  }
}
```

## 4. Zero-Side-Effect Self-Test
```bash
python3 "$SKILL_DIR/scripts/litkg.py" selftest
```
Expected: exit code `0`, `"case_status": "complete"`, `"passed_checks": "12/12"`.
