# Literature Knowledge Graph Builder (`literature-kg-builder` v2.0)

A zero-dependency, Agent-callable Skill and deterministic Python toolkit for constructing **verifiable, evidence-bound multi-paper scientific Literature Knowledge Graphs**（阅读15｜文献知识图谱构建）。

---

## 1. Core Methodology & v2 Innovations

1. **Deterministic Pre-Extraction Signal Miner (`scripts/miner.py`)**
   - Runs in <0.5s during `litkg.py inspect` (pure Python stdlib) and hands the Agent `/app/work/mined_brief.md` + `mined_signals.json`:
     - **Acronym & Cross-Paper Homonym Radar**: automatically separates cross-paper canonical merge candidates from **homonym collisions** (same acronym with conflicting expansions across papers).
     - **JATS XML Linearized Formula Diff Table**: displays side-by-side plain text vs. XML `<sub>`/`<sup>`/`<tex-math>` rich formulas from `secondary-publisher.xml`.
     - **Intra-Paper Numerical Discrepancy Radar**: flags differing numbers with matching units between Abstract and Results/Tables in the same paper.
     - **Attribution Hygiene Pre-Tagger**: flags `cited_prior_work` and `hypothesis_or_speculation` sentences before extraction begins.
     - **Shared Sample/Term & Unreported External Reference Scanner**: catches shared generic labels (`Sample S1`) and `Supplementary / Fig. S / data not shown` pointers with exact `(source_id, paragraph_id, quote)`.
2. **Corpus Integrity, Chunked Reading & Metadata Isolation (`scripts/corpus_loader.py` v2)**
   - Reconciles `corpus-manifest.json` and aggregated `material.json` canonical IDs onto `primary-material.json` / `secondary-material.json`, including abstracts, tables, and figure captions.
   - Strictly isolates root `DOI`/`title`/`authors` to the primary paper; deduplicates same-paper multi-format mirrors (JSON + MD + XML) under one `source_id`.
   - Generates per-paper Markdown files (`work/paper_<id>.md`) plus `litkg.py slice` and `litkg.py search` to prevent context overflow on long papers.
3. **Two-Tier Ontology, Smart Verbatim Snapper & True Two-Stage Incremental Update (`scripts/kg_engine.py` v2)**
   - Enforces `canonical_concept` vs. paper-scoped `study_instance` isolation (`instance_of` bridges, zero cross-paper instance overmerges).
   - **Smart Verbatim Quote Auto-Snapper**: normalizes Unicode dashes/quotes/math symbols and snaps minor punctuation slips to exact paragraph substrings (requiring ≥0.88 similarity AND 100% exact numeric preservation), while strictly blocking fabricated quotes or hallucinated numbers.
   - **True Two-Stage Incremental CLI (`build --save-snapshot` → `update --base`)**: mathematically verifies `v1_node_ids_preserved_ratio == 1.0` and writes `incremental_diff.json`.
4. **Substantive Executable Graph Query Engine (`scripts/kg_query.py` v2)**
   - Runs 7 real graph traversal operators producing domain-substantive, citation-backed answers (with side-by-side comparison tables, attribution breakdowns, `subgraph_mermaid`, verbatim quotes, and explicit `indeterminate_or_not_in_corpus` epistemic gaps).
5. **12-Point Verification Gate, Executive Report & Semantic Exports (`scripts/litkg.py` v2)**
   - Exports `result.json`, `verification_report.json`, **`kg_report.md`** (human-readable scientific KG report), `graph.json`, **`graph.jsonld`** (W3C JSON-LD / PROV-O), `nodes.csv`, `edges.csv`, `graph.graphml`, `graph.mmd`, `alignment_report.json`, `incremental_diff.json`, `queries.json`, plus publication-grade `kg_overview.png` + `kg_overview.pdf` at runtime.

---

## 2. Package Structure & Dependencies

```text
.
├── SKILL.md                                  # Concise bilingual v2 workflow, 12-point gate & failure modes
├── metadata.json                             # Machine-readable v2.0.0 skill manifest
├── README.md                                 # Usage, architecture, I/O & methodology guide
├── requirements.txt                          # Python >=3.9 stdlib only (zero mandatory pip deps)
├── scripts/
│   ├── litkg.py                              # Unified CLI (inspect, slice, search, init-skeleton, build, update, query, validate, selftest)
│   ├── corpus_loader.py                      # Multi-format parser, material.json ID reconciler, deduplicator, contract extractor
│   ├── miner.py                              # Deterministic 6-signal pre-extraction scientific miner
│   ├── kg_engine.py                          # Two-tier incremental KG builder/updater, smart verbatim snapper, multi-format exporters
│   └── kg_query.py                           # Deterministic 7-operator query engine with substantive scientific answers
├── schemas/
│   └── litkg_result.schema.json              # Formal JSON Schema (draft 2020-12)
├── references/
│   ├── ontology_and_evidence_rules.md        # Entity/relation taxonomy, attribution matrix, alignment policy
│   └── query_and_output_contract.md          # Query operator templates, contract mirroring, status machine
└── examples/
    └── minimal_example.md                    # Clearly labeled synthetic illustrative call example
```

- **Mandatory dependencies**: **None** (100% Python 3.9+ standard library).
- **Optional runtime enhancements**: `pymupdf` (or `pdftotext`/`pypdf`) for genuine `.pdf` inputs; `matplotlib` for runtime `kg_overview.png` / `kg_overview.pdf` rendering.

---

## 3. Quick Start & Self-Check

Run the built-in zero-side-effect self-test (covers `inspect` + `miner` + two-stage `build -> update` + `query` + `validate`):
```bash
python3 scripts/litkg.py selftest
```

Standard two-stage workflow on `/input`:
```bash
python3 scripts/litkg.py inspect --input /input --work /app/work
python3 scripts/litkg.py init-skeleton --work /app/work --output /app/output
# Read /app/work/mined_brief.md and /app/work/paper_<id>.md (or use `slice`/`search`)
python3 scripts/litkg.py build --work /app/work --extraction /app/work/batch_1.json --output /app/output --save-snapshot /app/work/graph_v1.json
python3 scripts/litkg.py update --work /app/work --base /app/work/graph_v1.json --batch /app/work/batch_2.json --output /app/output --render-preview
python3 scripts/litkg.py query --graph /app/output/graph.json --queries /app/work/queries.json --out /app/output/queries.json --auto-default
python3 scripts/litkg.py validate --work /app/work --output /app/output
```
