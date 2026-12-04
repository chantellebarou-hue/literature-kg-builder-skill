# Ontology, Evidence Binding & Entity Alignment Specification

This reference defines the exact schema rules enforced programmatically by `scripts/kg_engine.py` and `scripts/litkg.py validate`.

---

## 1. Entity Types (`entity_type`)

Extract ONLY objects explicitly grounded in the source texts — never complete missing objects from background knowledge or domain labels.

| Entity Type | Scope & Examples | Default Tier |
|---|---|---|
| `Researcher` | Paper authors, cited researchers, consortiums, laboratories | `canonical_concept` (when uniquely identifiable) or `study_instance` |
| `Material` | Chemical compounds, catalysts, alloys, polymers, drugs, biological samples, cell lines, patient cohorts | Abstract chemical/material family → `canonical_concept`; paper-specific physical sample/batch → `study_instance` |
| `Method` | Algorithms, neural architectures, experimental protocols, characterization assays, simulation methods | General method class (e.g., DFT, XRD, PCR) → `canonical_concept`; paper-specific trained checkpoint / exact setup → `study_instance` |
| `Task` | Scientific objective, clinical endpoint, prediction benchmark, catalytic reaction | Shared problem class → `canonical_concept`; paper-specific experimental task setup → `study_instance` |
| `Metric` | Quantitative properties, performance metrics, physical observables, clinical outcomes | General metric definition → `canonical_concept`; paper-specific measured numeric value → `study_instance` |
| `Conclusion` | Specific empirical findings, causal mechanisms, comparative claims, negative results | Always `study_instance` (paper-scoped — never pool conclusions across papers!) |
| `Dataset` | Named benchmarks, clinical registries, experimental datasets or splits | Shared named public benchmark → `canonical_concept`; paper-specific cohort/split → `study_instance` |
| `Condition` | Temperature, pressure, pH, dosage, hyperparameters, sample size, baseline configuration | Always `study_instance` |

---

## 2. Two-Tier Node Architecture (`node_tier`)

A core failure mode in multi-paper knowledge graphs is **over-merging**: collapsing two papers' distinct physical specimens, trained models, experimental setups, or numerical results into one node simply because they share a generic term (e.g., "catalyst", "XRD", "ResNet", "control group").

We solve this structurally via two tiers:
1. **`canonical_concept`**: Represents an abstract, paper-independent scientific concept (e.g., `"Density Functional Theory"`, `"X-ray Diffraction"`, `"Faradaic Efficiency"`). May hold evidence from multiple **independent** papers when explicitly justified in `alignment_decisions`.
2. **`study_instance`**: Represents a paper-scoped realization (e.g., `"Paper 1 Catalyst Alpha (300 K)"`, `"Paper 2 Cohort B (n=120)"`, `"Paper 1 DFT PBE+U Calculation"`).
   - **Hard invariant**: A `study_instance` node MAY ONLY bind evidence from ONE `source_id`. `kg_engine.py` rejects any attempt to merge `study_instance` nodes across papers!
   - Link each `study_instance` to its abstract concept via an explicit directed `instance_of` edge.

---

## 3. Relation Taxonomy & Attribution Matrix

### Directed Relation Types (`relation_type`)
- **Methodology & usage**: `uses`, `applies_to`, `evaluates_on`, `has_condition`, `measured_on`
- **Quantitative & analytical**: `measures`, `compares`, `outperforms`, `underperforms`, `correlates_with`, `causes`
- **Material / structural**: `synthesizes`, `composed_of`, `derived_from`, `instance_of`
- **Epistemic / discourse**: `reports_conclusion`, `supports`, `contradicts`, `cites_claim`, `authored_by`

### Attribution × Evidence Strength Matrix (Enforced by `kg_engine.py`)

| `attribution` | Meaning | Allowed `evidence_strength` | Forbidden |
|---|---|---|---|
| `author_direct_result` | Measured, observed, or proven directly by the paper's own experiments/derivations | `direct_empirical`, `analytical_derivation`, `qualitative_claim` | — |
| `author_methodology` | Experimental/computational design choices executed by the authors | `direct_empirical`, `analytical_derivation`, `qualitative_claim` | — |
| `cited_prior_work` | Claims attributed to external citations in Introduction / Related Work / Discussion | `cited_secondary`, `qualitative_claim` | **`direct_empirical` (HARD ERROR)** |
| `hypothesis_or_speculation` | Proposed mechanisms, conjectures, future work ("may", "suggests", "likely") | `speculative`, `qualitative_claim` | **`direct_empirical` (HARD ERROR)** |
| `background_definition` | Textbook or standard definitional statements | `qualitative_claim`, `cited_secondary` | — |

### Cross-Paper Relation Rule
Any edge connecting two `study_instance` nodes from different papers (e.g., `supports`, `contradicts`, `compares`) MUST supply verbatim evidence bindings from **BOTH** papers so that neither paper's claim is silently projected onto the other.

---

## 4. Provenance, Locator Honesty & XML Formula Verification

1. **Every substantive node and edge** must carry at least one evidence object:
   ```json
   {
     "source_id": "<canonical paper source_id>",
     "locator_type": "jats_paragraph_id | pdf_page | section_line_range",
     "paragraph_id": "<exact ID from corpus_index.json>",
     "page": null,
     "quote": "<exact verbatim substring from that paragraph>"
   }
   ```
2. **Root metadata isolation**: Root `doi`/`title`/`authors` in `/input/case.json` belong exclusively to Paper 1 (`primary-material`). Secondary papers use only their own metadata from `corpus-manifest.json`, `secondary-material.json`, or `secondary-publisher.xml`.
3. **No fabricated PDF pages**: When `has_real_pdf == false`, `locator_type` MUST be `"jats_paragraph_id"` (or `"section_line_range"` for standalone Markdown) and `page` MUST be `null`. Calling a synthetic page 1 an original PDF page fails Check 6 (`6_locator_honesty`).
4. **Numeric grounding & XML formula cross-check**: Every number declared in `numeric_values` or `attributes` is verified programmatically against its verbatim quote. When plain text linearizes inline math/subscripts/superscripts (e.g., `H2O` or `10-3`), `corpus_loader.py` extracts `<sub/>`, `<sup/>`, and `<tex-math>` from `secondary-publisher.xml` (or any JATS XML) into `xml_rich_text` for verification.
5. **Unavailable modalities**: Never infer numbers from unrendered figure pixels, missing supplementary files, or unprovided raw clinical/experimental tables. Record them explicitly in `unreported_items`.

---

## 5. Cross-Paper Alignment & Non-Merge Decision Policy

Every cross-paper candidate pair (identical surface form, casing variant, acronym/full-name pair, synonym, or shared generic method/material term) MUST be adjudicated in `alignment_decisions[]`:

| Decision Value | When to Use | Required Fields |
|---|---|---|
| `merge_as_canonical_concept` | Two independent papers (`source_a != source_b`) refer to the exact same abstract scientific concept/method/material class/metric/researcher | `target_canonical_id` (locked `v1` ID), `basis_and_evidence`, quotes from both papers |
| `do_not_merge_distinct_instance` | Same generic term (e.g., "catalyst", "sample A", "CNN model") denotes distinct physical specimens, checkpoints, cohorts, or experimental runs across papers | `separate_node_ids: [id_a, id_b]`, `basis_and_evidence`, `risk_prevented` |
| `do_not_merge_homonym` | Same abbreviation/symbol means completely different things (e.g., "MS" = Mass Spectrometry vs Multiple Sclerosis) | `separate_node_ids: [id_a, id_b]`, `basis_and_evidence`, `risk_prevented` |
| `do_not_merge_scope_or_condition_mismatch` | Similar metrics/claims measured under incompatible temperatures, assays, baselines, or populations | `separate_node_ids: [id_a, id_b]`, `basis_and_evidence`, `risk_prevented` |
| `do_not_merge_same_paper_multi_format` | Same paper provided as JSON + Markdown or JSON + XML (deduplicated under one `source_id`) | `basis_and_evidence` stating format mirrors are NOT cross-paper evidence |
| `uncertain_insufficient_evidence` | Source texts do not provide enough identifying details to prove identity or distinctness | `separate_node_ids: [id_a, id_b]`, `basis_and_evidence` |
