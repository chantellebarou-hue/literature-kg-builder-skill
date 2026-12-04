# Query Operators, Templates & Output Contract Guide

## 1. Seven Executable Graph Query Operators (`scripts/kg_query.py`)

Provide `/app/work/queries.json` as `{"queries": [ ... ]}` with **at least 3 (recommended 4–5)** domain-tailored queries. Run:
```bash
python3 "$SKILL_DIR/scripts/litkg.py" query \
  --graph /app/output/graph.json \
  --queries /app/work/queries.json \
  --out /app/output/queries.json
```

### Operator Reference & Copy-Paste Templates

1. **`cross_paper_compare`** — Compare shared canonical concepts, isolated study instances, cross-paper relations, and `do_not_merge` boundaries across independent papers:
```json
{
  "query_id": "Q1",
  "question": "Which concepts are shared between paper_1 and paper_2, and which samples/conditions must remain separate?",
  "query_type": "cross_paper_compare",
  "parameters": { "source_ids": ["paper_1", "paper_2"] }
}
```

2. **`method_metric_result_trace`** — Trace directed multi-hop chains from `Method`/`Material` to `Metric`/`Conclusion`, preserving applicability conditions and flagging unlinked methods:
```json
{
  "query_id": "Q2",
  "question": "Which methods and materials connect to measured metrics and conclusions, under what conditions?",
  "query_type": "method_metric_result_trace",
  "parameters": { "start_types": ["Method", "Material"], "end_types": ["Metric", "Conclusion"], "max_hops": 3 }
}
```

3. **`entity_subgraph`** — Extract a k-hop ego subgraph around a target entity/alias/type with full provenance:
```json
{
  "query_id": "Q3",
  "question": "What is the 2-hop verified subgraph around Density Functional Theory?",
  "query_type": "entity_subgraph",
  "parameters": { "entity": "DFT", "hops": 2 }
}
```

4. **`path_search`** — Find shortest verified simple paths (or prove disconnection!) between two entities:
```json
{
  "query_id": "Q4",
  "question": "Is there a verified path linking Paper 1's material and Paper 2's conclusion?",
  "query_type": "path_search",
  "parameters": { "from_entity": "Catalyst Alpha", "to_entity": "Selectivity", "max_hops": 4, "directed": false }
}
```

5. **`conflict_and_uncertainty_audit`** — Collect all `contradicts` edges, intra-/cross-paper conflicts, cited/speculative claims, `do_not_merge` decisions, and `unreported_items`:
```json
{
  "query_id": "Q5",
  "question": "Which claims are contradictory, cited-only/speculative, explicitly non-merged, or unreported?",
  "query_type": "conflict_and_uncertainty_audit",
  "parameters": {}
}
```

6. **`provenance_lookup`** — Reverse-index nodes and edges back to a specific `source_id`, `paragraph_id`, or ID set:
```json
{
  "query_id": "Q6",
  "question": "Which graph facts originate from paper_2 paragraph sec2-p3?",
  "query_type": "provenance_lookup",
  "parameters": { "source_id": "paper_2", "paragraph_id": "sec2-p3" }
}
```

7. **`negative_or_gap_query`** — Explicitly test a scientifically plausible relation NOT supported by the corpus to demonstrate epistemic honesty (`indeterminate_or_not_in_corpus`):
```json
{
  "query_id": "Q7",
  "question": "Do the papers provide direct head-to-head evidence that Sample A outperforms Sample B under identical conditions?",
  "query_type": "negative_or_gap_query",
  "parameters": { "from_entity": "Sample A", "to_entity": "Sample B", "relation_type": "outperforms" }
}
```

---

## 2. Output Contract Mapping & Root-Level Mirroring

`scripts/litkg.py validate` reads `output_contract` from `/input/case.json` and automatically mirrors semantic equivalents at the root of `/app/output/result.json` so downstream evaluators find keys regardless of nesting expectations:
- `nodes` / `entities`, `edges` / `relations` / `triples`, `knowledge_graph` / `graph`
- `alignment` / `entity_alignment` / `alignment_decisions` / `merge_records` / `non_merge_records`
- `queries` / `query_results` / `executed_queries`
- `evidence` / `provenance`, `sources` / `corpus` / `papers`
- `conflicts`, `uncertainty`, `unreported_items` / `missing_information`
- `change_records`, `incremental_update` / `incremental_update_log`
- `artifacts` / `exported_files`, `verification`

If `/input/case.json` defines any custom contract key not in the semantic map, supply a JSON object via `--extra-fields /app/work/contract_overrides.json`. Never leave required contract fields `null` if extractable; if genuinely unanswerable from the corpus, write a structured missing-information explanation and let `validate` record honest status.

---

## 3. Honest Status State Machine

Status is **strictly derived from verification**, never optimistically hardcoded:

| `parse_status` | `case_status` | Condition |
|---|---|---|
| `ok` or `partial` | `complete` | All 12 programmatic checks pass AND `grounding_error_count == 0` |
| `ok` or `partial` | `partial` | Verified graph and ≥1 valid query exist, but ≥1 hard check or grounding error remains (all failed check IDs listed) |
| `ok` or `partial` | `incomplete` | Early skeleton OR insufficient verified nodes/queries |
| `failed` | `failed` | Input corpus missing or unparseable; exact error and human-handoff point reported |
