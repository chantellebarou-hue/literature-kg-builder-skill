#!/usr/bin/env python3
"""
litkg.py (v2.0) — Unified Zero-Dependency CLI for Evidence-Bound Literature Knowledge Graphs.

Subcommands:
  inspect        Inspect /input, deduplicate multi-format mirrors, parse JATS XML/JSON/PDF/MD,
                 write work/corpus_index.json, per-paper work/paper_<id>.md, work/mined_signals.json,
                 and work/mined_brief.md (homonym/merge/XML-formula/conflict/attribution/SI radar).
  slice          Read paginated or section-filtered slices of any indexed paper (no context overflow).
  search         Regex/keyword search across indexed paragraphs returning exact locators & XML math.
  init-skeleton  Save an early, honest `incomplete` /app/output/result.json carrying contract keys.
  build          Build verified two-tier KG from extraction JSON; export JSON, JSON-LD, CSV, GraphML,
                 Mermaid, alignment_report.json, incremental_diff.json, and optional PNG/PDF preview.
  update         True two-stage incremental update: ingest batch_2.json into a locked v1 graph snapshot,
                 preserving 100% of existing node IDs and emitting incremental_diff.json.
  query          Execute real graph queries over graph.json with substantive scientific answers.
  validate       Generate executive /app/output/kg_report.md, mirror all output_contract keys at root
                 of /app/output/result.json, run 12-point verification gate, and compute honest status.
  selftest       Zero-side-effect self-test covering inspect, miner, two-stage build->update, query, validate.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from corpus_loader import inspect_input_dir, write_per_paper_markdowns  # noqa: E402
from kg_engine import build_knowledge_graph, export_graph_artifacts  # noqa: E402
from kg_query import auto_generate_default_queries, execute_queries  # noqa: E402
from miner import mine_corpus_signals, render_mined_brief  # noqa: E402


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Compact reading overview & Executive KG Report generator
# ---------------------------------------------------------------------------

def render_reading_brief(
    corpus_index: Dict[str, Any],
    per_paper_files: Dict[str, str],
    signals: Dict[str, Any],
    max_inline_paras: int = 18,
    max_chars_per_para: int = 1200,
) -> str:
    """Compact top-level index pointing to per-paper files & pre-mined signals."""
    oc = corpus_index.get("output_contract") or {}
    sc = signals.get("summary_counts") or {}
    lines: List[str] = [
        f"# Corpus Reading Index — Case `{corpus_index.get('case_id')}`",
        "",
        f"- **Parse status**: `{corpus_index.get('parse_status')}` | **Independent papers**: `{corpus_index.get('independent_paper_count')}` | **Has real PDF**: `{corpus_index.get('has_real_pdf')}`",
        f"- **Pre-mined signals**: homonyms=`{sc.get('homonym_alerts', 0)}`, merge_candidates=`{sc.get('canonical_merge_candidates', 0)}`, xml_diffs=`{sc.get('xml_formula_diffs', 0)}`, intra_conflicts=`{sc.get('intra_paper_numeric_alerts', 0)}`, cited_cues=`{sc.get('cited_prior_work_sentences', 0)}`, unreported_cues=`{sc.get('unreported_external_cues', 0)}` (see `work/mined_brief.md`)",
        f"- **Output contract required fields**: `{oc.get('required_fields')}` | **Expected files**: `{oc.get('expected_files')}` | **Min queries**: `{oc.get('min_queries', 3)}`",
        f"- **Constraints detected**: `{oc.get('task_constraints_detected')}`",
        "",
    ]

    if corpus_index.get("same_paper_multiformat_deduplications"):
        lines.append("## Same-Paper Multi-Format Deduplications (NOT Cross-Paper Evidence!)")
        for d in corpus_index["same_paper_multiformat_deduplications"]:
            lines.append(f"- `{d['file']}` ({d['format']}) -> `{d['merged_into_canonical_source_id']}` ({d['reason']})")
        lines.append("")

    if corpus_index.get("unavailable_modalities"):
        lines.append("## Unavailable Modalities (DO NOT Fabricate)")
        for um in corpus_index["unavailable_modalities"]:
            lines.append(f"- {um}")
        lines.append("")

    lines.append("## Independent Papers & Chunked Reading Files")
    total_paras = sum(s.get("paragraph_count", 0) for s in corpus_index.get("sources", []))
    for src in corpus_index.get("sources", []):
        sid = src["source_id"]
        lines.append(
            f"- **`{sid}`** ({src['role']}, `{src['format']}`, locator=`{src['locator_type']}`, "
            f"units={src['paragraph_count']}): DOI=`{src.get('doi') or 'not_reported'}` | "
            f"Title={src.get('title') or 'not_reported'} | File: `{per_paper_files.get(sid, '')}`"
        )
    lines.append("")

    # Inline full text ONLY when corpus is concise; for long corpora point to per-paper files & slice CLI
    if total_paras <= max_inline_paras:
        lines.append("## Full Indexed Paragraphs (Compact Corpus)")
        for src in corpus_index.get("sources", []):
            sid = src["source_id"]
            lines.append(f"\n### Source `{sid}`")
            for pid, p in corpus_index.get("paragraphs_by_source", {}).get(sid, {}).items():
                page_tag = f" | page={p['page']}" if p.get("page") is not None else ""
                lines.append(f"**[{sid} | {pid} | {p.get('section', 'body')}{page_tag}]**")
                txt = p.get("text", "")
                lines.append(txt[:max_chars_per_para] + (" ..." if len(txt) > max_chars_per_para else ""))
                if p.get("has_formula_or_script") and p.get("xml_rich_text"):
                    lines.append(f"> *[XML Formula/Script Check]*: {p['xml_rich_text'][:max_chars_per_para]}")
                lines.append("")
    else:
        lines.append(
            f"> Corpus has {total_paras} paragraphs (> {max_inline_paras}). Read per-paper files listed above "
            "or use `litkg.py slice --work /app/work --source <id> --start 1 --limit 25` and `litkg.py search`."
        )
    return "\n".join(lines)


def render_executive_kg_report(
    corpus_index: Dict[str, Any],
    graph: Dict[str, Any],
    queries: List[Dict[str, Any]],
    verification: Dict[str, Any],
) -> str:
    """Render a comprehensive, human-readable Markdown report at /app/output/kg_report.md."""
    prov = graph.get("provenance_audit") or {}
    inc = graph.get("incremental_update_log") or {}
    diff = inc.get("incremental_diff") or {}
    lines: List[str] = [
        f"# Literature Knowledge Graph Report — `{corpus_index.get('case_id')}`",
        "",
        f"- **Case Status**: `{verification['case_status']}` | **Parse Status**: `{verification['parse_status']}` | **Verification Gate**: `{verification['passed_count']}/{verification['total_checks']}` passed",
        f"- **Graph Scale**: `{prov.get('node_count', 0)}` nodes (`{prov.get('canonical_concept_count', 0)}` canonical concepts, `{prov.get('study_instance_count', 0)}` paper-scoped study instances), `{prov.get('edge_count', 0)}` directed edges",
        f"- **Evidence Grounding**: `{prov.get('node_evidence_items_valid', 0)}/{prov.get('node_evidence_items_total', 0)}` node quotes verified, `{prov.get('edge_evidence_items_valid', 0)}/{prov.get('edge_evidence_items_total', 0)}` edge quotes verified, `{prov.get('numeric_checks_passed', 0)}/{prov.get('numeric_checks_total', 0)}` numbers verified, `{prov.get('xml_formula_verified_evidence_count', 0)}` XML-checked",
        "",
        "## 1. Corpus Sources & Metadata Isolation",
        "",
        "| Source ID | Role | Format | DOI | Title | Locator Type | Units | XML Verification |",
        "|---|---|---|---|---|---|---:|---|",
    ]
    for s in corpus_index.get("sources", []):
        lines.append(
            f"| `{s['source_id']}` | {s['role']} | {s['format']} | `{s.get('doi') or 'not_reported'}` | "
            f"{(s.get('title') or 'not_reported')[:70]} | `{s['locator_type']}` | {s['paragraph_count']} | `{s.get('xml_verification_file') or 'none'}` |"
        )
    if corpus_index.get("same_paper_multiformat_deduplications"):
        lines.append("\n**Same-Paper Multi-Format Deduplications (Excluded from Cross-Paper Evidence):**")
        for d in corpus_index["same_paper_multiformat_deduplications"]:
            lines.append(f"- `{d['file']}` ({d['format']}) -> `{d['merged_into_canonical_source_id']}` ({d['reason']})")

    lines.extend([
        "",
        "## 2. Entity Inventory (Two-Tier: Canonical Concepts vs. Isolated Study Instances)",
        "",
        "| Node ID | Name | Type | Tier | Sources | Conditions | Primary Locator & Verbatim Quote |",
        "|---|---|---|---|---|---|---|",
    ])
    for n in graph.get("nodes", []):
        ev0 = (n.get("evidence") or [{}])[0]
        loc = f"`{ev0.get('source_id')}:{ev0.get('paragraph_id')}`"
        q = str(ev0.get("quote", "")).replace("|", "/").replace("\n", " ")[:95]
        cond = str(n.get("conditions", "")).replace("|", "/")[:45]
        lines.append(
            f"| `{n['node_id']}` | {n['canonical_name'][:48]} | {n['entity_type']} | `{n['node_tier']}` | "
            f"{', '.join(n['source_ids'])} | {cond} | {loc} \"{q}\" |"
        )

    lines.extend([
        "",
        "## 3. Directed Relations (Attribution, Strength & Conditions)",
        "",
        "| Edge ID | Source -> Relation -> Target | Attribution | Strength | Conditions | Locator |",
        "|---|---|---|---|---|---|",
    ])
    for e in graph.get("edges", []):
        ev0 = (e.get("evidence") or [{}])[0]
        loc = f"`{ev0.get('source_id')}:{ev0.get('paragraph_id')}`"
        cond = str(e.get("conditions", "")).replace("|", "/")[:45]
        lines.append(
            f"| `{e['edge_id']}` | `{e['source']}` --**{e['relation_type']}**--> `{e['target']}` | "
            f"`{e['attribution']}` | `{e['evidence_strength']}` | {cond} | {loc} |"
        )

    lines.extend([
        "",
        "## 4. Cross-Paper Entity Alignment & Explicit Non-Merge Decisions",
        "",
        "| Decision ID | Candidate A | Candidate B | Decision | Basis & Risk Prevented |",
        "|---|---|---|---|---|",
    ])
    for a in graph.get("alignment_decisions", []):
        ca, cb = a.get("candidate_a", {}), a.get("candidate_b", {})
        a_str = f"`{ca.get('source_id')}`: {ca.get('mention')}"
        b_str = f"`{cb.get('source_id')}`: {cb.get('mention')}"
        basis = str(a.get("basis_and_evidence", "")).replace("|", "/")[:120]
        lines.append(f"| `{a.get('decision_id')}` | {a_str} | {b_str} | `{a.get('decision')}` | {basis} |")

    lines.extend(["", "## 5. Executed Graph Queries & Verifiable Answers", ""])
    for q in queries:
        lines.append(f"### {q['query_id']}: {q['question']}")
        lines.append(f"- **Operator**: `{q['query_type']}` | **Status**: `{q['answer_status']}` | **Subgraph**: `{len(q['result_subgraph']['node_ids'])}` nodes, `{len(q['result_subgraph']['edge_ids'])}` edges")
        lines.append(f"- **Grounded Answer**: {q['answer_summary']}")
        if q.get("agent_synthesis"):
            lines.append(f"- **Synthesis**: {q['agent_synthesis']}")
        if q.get("supporting_evidence"):
            lines.append("- **Supporting Verbatim Evidence**:")
            for ev in q["supporting_evidence"][:6]:
                lines.append(f"  - `[{ev['source_id']} | {ev['paragraph_id']}]` \"{ev['quote'][:160]}\"")
        if q.get("uncertain_or_unanswerable"):
            lines.append("- **Epistemic Boundaries / Uncertain or Unanswerable**:")
            for u in q["uncertain_or_unanswerable"][:5]:
                lines.append(f"  - {u}")
        lines.append("")

    lines.extend([
        "## 6. Conflicts, Unreported Items & Incremental Update Audit",
        "",
        f"- **Incremental mode**: `{diff.get('mode', 'sequential')}` | **Existing v1 IDs preserved**: `{inc.get('preserved_existing_ids_verified')}` (`ratio={diff.get('v1_node_ids_preserved_ratio', 1.0)}`) | **Change records**: `{len(inc.get('change_records') or [])}`",
    ])
    if graph.get("conflicts"):
        lines.append("\n**Conflicts Preserved:**")
        for c in graph["conflicts"]:
            lines.append(f"- `{c.get('conflict_id')}` [{c.get('scope')}]: {c.get('summary')} *(Resolution: {c.get('resolution', 'kept separate')})*")
    if graph.get("unreported_items"):
        lines.append("\n**Unreported Items:**")
        for u in graph["unreported_items"]:
            if isinstance(u, dict):
                lines.append(f"- **{u.get('item')}** (`{u.get('source_id', 'corpus')}`): {u.get('reason')}")
            else:
                lines.append(f"- {u}")
    if corpus_index.get("unavailable_modalities"):
        lines.append("\n**Unavailable Modalities:**")
        for um in corpus_index["unavailable_modalities"]:
            lines.append(f"- {um}")

    lines.extend([
        "",
        "## 7. 12-Point Programmatic Verification Gate",
        "",
        "| Check | Status | Detail |",
        "|---|---|---|",
    ])
    for c in verification.get("checks", []):
        st = "PASS" if c["passed"] else "FAIL"
        lines.append(f"| `{c['check_id']}` | **{st}** | {str(c['detail']).replace('|', '/')} |")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Output contract smart key mapper
# ---------------------------------------------------------------------------

def map_contract_fields(
    base_result: Dict[str, Any],
    contract: Dict[str, Any],
    graph: Optional[Dict[str, Any]],
    queries: Optional[List[Dict[str, Any]]],
    overrides: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    out = dict(base_result)
    req_fields = list(contract.get("required_fields") or [])
    opt_fields = list(contract.get("optional_fields") or [])

    g = graph or {}
    q_list = queries or []
    semantic_values: Dict[str, Any] = {
        "case_id": out.get("case_id"),
        "status": out.get("status"),
        "case_status": out.get("case_status"),
        "parse_status": out.get("parse_status"),
        "summary": out.get("summary"),
        "answer": out.get("summary"),
        "sources": out.get("sources"),
        "corpus": out.get("sources"),
        "papers": out.get("sources"),
        "knowledge_graph": {"nodes": g.get("nodes", []), "edges": g.get("edges", []), "sources": g.get("sources", [])},
        "graph": {"nodes": g.get("nodes", []), "edges": g.get("edges", []), "sources": g.get("sources", [])},
        "nodes": g.get("nodes", []),
        "entities": g.get("nodes", []),
        "edges": g.get("edges", []),
        "relations": g.get("edges", []),
        "triples": [
            {
                "edge_id": e["edge_id"], "source": e["source"], "relation_type": e["relation_type"], "target": e["target"],
                "attribution": e.get("attribution"), "evidence_strength": e.get("evidence_strength"),
                "conditions": e.get("conditions"), "evidence": e.get("evidence"),
            }
            for e in g.get("edges", [])
        ],
        "alignment": g.get("alignment_decisions", []),
        "entity_alignment": g.get("alignment_decisions", []),
        "alignment_decisions": g.get("alignment_decisions", []),
        "non_merge_records": [a for a in g.get("alignment_decisions", []) if str(a.get("decision", "")).startswith("do_not_merge")],
        "merge_records": [a for a in g.get("alignment_decisions", []) if a.get("decision") == "merge_as_canonical_concept"],
        "queries": q_list,
        "query_results": q_list,
        "executed_queries": q_list,
        "evidence": out.get("evidence_index", []),
        "provenance": out.get("evidence_index", []),
        "conflicts": g.get("conflicts", []),
        "uncertainty": out.get("uncertainty"),
        "unreported_items": g.get("unreported_items", []),
        "missing_information": g.get("unreported_items", []),
        "change_records": (g.get("incremental_update_log") or {}).get("change_records", []),
        "incremental_update": g.get("incremental_update_log", {}),
        "incremental_update_log": g.get("incremental_update_log", {}),
        "incremental_diff": (g.get("incremental_update_log") or {}).get("incremental_diff", {}),
        "artifacts": out.get("artifacts", {}),
        "exported_files": out.get("artifacts", {}),
        "verification": out.get("verification", {}),
    }

    for field in req_fields + opt_fields:
        if field in out and out[field] is not None:
            continue
        low = field.lower().strip()
        if low in semantic_values and semantic_values[low] is not None:
            out[field] = semantic_values[low]
        elif overrides and field in overrides:
            out[field] = overrides[field]
        elif field in req_fields:
            out[field] = None

    if overrides:
        for k, v in overrides.items():
            if k not in ("verification", "parse_status"):
                out[k] = v

    return out


# ---------------------------------------------------------------------------
# 12-Point Programmatic Verification Gate
# ---------------------------------------------------------------------------

def run_12_point_verification(
    corpus_index: Dict[str, Any],
    graph: Dict[str, Any],
    queries: List[Dict[str, Any]],
    result_obj: Dict[str, Any],
    output_dir: Path,
) -> Dict[str, Any]:
    checks: List[Dict[str, Any]] = []
    contract = corpus_index.get("output_contract") or {}
    req_fields = list(contract.get("required_fields") or [])
    min_queries = max(3, int(contract.get("min_queries") or 3))
    prov = graph.get("provenance_audit") or {}
    align_audit = graph.get("alignment_audit") or {}
    inc_log = graph.get("incremental_update_log") or {}
    nodes = graph.get("nodes") or []
    edges = graph.get("edges") or []
    sources = corpus_index.get("sources") or []

    def add_check(cid: str, passed: bool, severity: str, detail: str, evidence: Any = None) -> None:
        checks.append({"check_id": cid, "passed": bool(passed), "severity": severity, "detail": detail, "evidence": evidence})

    # 1. Contract keys coverage
    missing_req = [f for f in req_fields if f not in result_obj or result_obj[f] is None]
    add_check(
        "1_contract_keys_coverage",
        len(missing_req) == 0,
        "hard",
        f"All {len(req_fields)} required output_contract fields populated." if not missing_req else f"Missing/null required contract fields: {missing_req}",
        {"required_fields": req_fields, "missing_fields": missing_req},
    )

    # 2. Corpus source isolation
    meta_issues = prov.get("metadata_isolation_issues") or []
    covered_sources = {sid for n in nodes for sid in n.get("source_ids", [])}
    expected_sources = {s["source_id"] for s in sources}
    uncovered_sources = sorted(expected_sources - covered_sources)
    add_check(
        "2_corpus_source_isolation",
        len(meta_issues) == 0 and len(uncovered_sources) == 0 and len(expected_sources) >= 1,
        "hard",
        "All independent papers covered with isolated metadata (zero DOI/title bleed)."
        if (not meta_issues and not uncovered_sources and expected_sources)
        else f"Metadata issues={meta_issues}; uncovered sources={uncovered_sources}",
        {"expected_sources": sorted(expected_sources), "covered_sources": sorted(covered_sources), "metadata_issues": meta_issues},
    )

    # 3. Node evidence grounding
    n_total = len(nodes)
    n_ok = int(prov.get("nodes_with_verified_evidence", 0))
    n_ev_valid = int(prov.get("node_evidence_items_valid", 0))
    n_ev_total = int(prov.get("node_evidence_items_total", 0))
    add_check(
        "3_node_evidence_grounding",
        n_total > 0 and n_ok == n_total and n_ev_valid == n_ev_total,
        "hard",
        f"{n_ok}/{n_total} nodes grounded; {n_ev_valid}/{n_ev_total} node quote bindings verified verbatim (auto-snapped={prov.get('auto_snapped_quote_count', 0)}).",
        {"nodes_total": n_total, "nodes_verified": n_ok, "evidence_valid": n_ev_valid, "evidence_total": n_ev_total},
    )

    # 4. Edge evidence grounding
    e_total = len(edges)
    e_ok = int(prov.get("edges_with_verified_evidence", 0))
    e_ev_valid = int(prov.get("edge_evidence_items_valid", 0))
    e_ev_total = int(prov.get("edge_evidence_items_total", 0))
    add_check(
        "4_edge_evidence_grounding",
        e_total > 0 and e_ok == e_total and e_ev_valid == e_ev_total,
        "hard",
        f"{e_ok}/{e_total} edges grounded; {e_ev_valid}/{e_ev_total} edge quote bindings verified verbatim.",
        {"edges_total": e_total, "edges_verified": e_ok, "evidence_valid": e_ev_valid, "evidence_total": e_ev_total},
    )

    # 5. Numeric grounding
    num_total = int(prov.get("numeric_checks_total", 0))
    num_ok = int(prov.get("numeric_checks_passed", 0))
    add_check(
        "5_numeric_grounding",
        num_ok == num_total,
        "hard",
        f"{num_ok}/{num_total} declared numeric values verified in verbatim quotes / XML.",
        {"passed": num_ok, "total": num_total, "xml_verified_count": prov.get("xml_formula_verified_evidence_count", 0)},
    )

    # 6. Locator honesty
    locator_errs = [e for e in (prov.get("grounding_errors") or []) if "Locator dishonesty" in e]
    add_check(
        "6_locator_honesty",
        len(locator_errs) == 0,
        "hard",
        "Zero fabricated PDF page numbers; all locators match corpus locator_type."
        if not locator_errs else f"Locator violations: {locator_errs}",
        {"has_real_pdf": corpus_index.get("has_real_pdf"), "violations": locator_errs},
    )

    # 7. Attribution & evidence strength hygiene
    attr_errs = [e for e in (prov.get("grounding_errors") or []) if "Attribution hygiene violation" in e]
    add_check(
        "7_attribution_strength_hygiene",
        len(attr_errs) == 0,
        "hard",
        "Zero cited_prior_work or speculative claims promoted to direct_empirical."
        if not attr_errs else f"Attribution violations: {attr_errs}",
        {"violations": attr_errs},
    )

    # 8. Alignment & non-merge integrity
    overmerge_errs = [
        e for e in (prov.get("grounding_errors") or [])
        if "Overmerge violation" in e or "same-paper multi-format" in e or "Cross-paper edge" in e
    ]
    unadj = align_audit.get("unadjudicated_cross_paper_candidates") or []
    need_align = len(expected_sources) >= 2
    align_present = (len(graph.get("alignment_decisions") or []) > 0) if need_align else True
    add_check(
        "8_alignment_and_non_merge_integrity",
        len(overmerge_errs) == 0 and align_present and len(unadj) == 0,
        "hard",
        (
            f"Alignment decisions={align_audit.get('total_alignment_decisions', 0)} "
            f"(merged={align_audit.get('merged_count', 0)}, do_not_merge={align_audit.get('do_not_merge_count', 0)}), "
            f"0 overmerge errors, 0 unadjudicated cross-paper candidates."
        )
        if (not overmerge_errs and align_present and not unadj)
        else f"overmerge_errs={len(overmerge_errs)}, align_present={align_present}, unadjudicated={len(unadj)}",
        {
            "overmerge_errors": overmerge_errs,
            "alignment_summary": {k: v for k, v in align_audit.items() if k != "unadjudicated_cross_paper_candidates"},
            "unadjudicated_count": len(unadj),
        },
    )

    # 9. Incremental update ID stability
    id_stable = bool(inc_log.get("preserved_existing_ids_verified", False))
    has_changes = len(inc_log.get("change_records") or []) > 0
    add_check(
        "9_incremental_id_stability",
        id_stable and has_changes,
        "hard",
        f"Existing node IDs preserved across {len(inc_log.get('batches') or [])} batch(es); {len(inc_log.get('change_records') or [])} change records logged.",
        {"batches": inc_log.get("batches"), "diff": inc_log.get("incremental_diff")},
    )

    # 10. Executed queries verified
    node_id_set = {n["node_id"] for n in nodes}
    edge_id_set = {e["edge_id"] for e in edges}
    valid_queries = 0
    query_issues: List[str] = []
    for q in queries:
        if q.get("executed_by") != "scripts/kg_query.py":
            query_issues.append(f"{q.get('query_id')}: not executed by scripts/kg_query.py")
            continue
        sub = q.get("result_subgraph") or {}
        bad_n = [x for x in (sub.get("node_ids") or []) if x not in node_id_set]
        bad_e = [x for x in (sub.get("edge_ids") or []) if x not in edge_id_set]
        if bad_n or bad_e:
            query_issues.append(f"{q.get('query_id')}: references non-existent graph IDs bad_nodes={bad_n}, bad_edges={bad_e}")
            continue
        if q.get("answer_status") == "answered" and not q.get("supporting_evidence"):
            query_issues.append(f"{q.get('query_id')}: answered without supporting_evidence")
            continue
        valid_queries += 1
    add_check(
        "10_executed_queries_verified",
        valid_queries >= min_queries and len(query_issues) == 0,
        "hard",
        f"{valid_queries}/{len(queries)} real graph queries verified (min required={min_queries})."
        if not query_issues else f"Query issues: {query_issues}",
        {"valid_queries": valid_queries, "min_required": min_queries, "issues": query_issues},
    )

    # 11. Conflicts, unreported items & unavailable modalities explicitly recorded
    has_unrep_field = isinstance(graph.get("unreported_items"), list)
    has_conf_field = isinstance(graph.get("conflicts"), list)
    has_unavail_field = isinstance(corpus_index.get("unavailable_modalities"), list)
    add_check(
        "11_conflicts_and_unreported_recorded",
        has_unrep_field and has_conf_field and has_unavail_field,
        "hard",
        f"Conflicts={len(graph.get('conflicts') or [])}, unreported_items={len(graph.get('unreported_items') or [])}, "
        f"unavailable_modalities={len(corpus_index.get('unavailable_modalities') or [])}.",
        None,
    )

    # 12. Exported artifacts exist and are non-empty
    required_artifacts = [
        "graph.json", "graph.jsonld", "nodes.csv", "edges.csv",
        "graph.graphml", "graph.mmd", "alignment_report.json",
        "incremental_diff.json", "queries.json", "kg_report.md",
    ]
    missing_art = [a for a in required_artifacts if not (output_dir / a).exists() or (output_dir / a).stat().st_size == 0]
    add_check(
        "12_exported_artifacts_valid",
        len(missing_art) == 0,
        "hard",
        f"All {len(required_artifacts)} graph/semantic/query/report artifacts exported and non-empty."
        if not missing_art else f"Missing or empty artifacts: {missing_art}",
        {"required_artifacts": required_artifacts, "missing": missing_art},
    )

    hard_failed = [c for c in checks if c["severity"] == "hard" and not c["passed"]]
    parse_status = corpus_index.get("parse_status", "failed")
    if parse_status == "failed":
        case_status = "failed"
        reason = corpus_index.get("error") or "Corpus parsing failed."
    elif len(hard_failed) == 0 and len(prov.get("grounding_errors") or []) == 0:
        case_status = "complete"
        reason = "All 12 programmatic verification checks passed with 100% verbatim evidence grounding."
    elif n_ok > 0 and valid_queries > 0:
        case_status = "partial"
        reason = f"{len(hard_failed)} hard verification check(s) failed: {[c['check_id'] for c in hard_failed]}."
    else:
        case_status = "incomplete"
        reason = f"Insufficient verified outputs; failed checks: {[c['check_id'] for c in hard_failed]}."

    return {
        "verified_at": _utc_now(),
        "parse_status": parse_status,
        "case_status": case_status,
        "status_reason": reason,
        "passed_count": sum(1 for c in checks if c["passed"]),
        "total_checks": len(checks),
        "hard_failed_ids": [c["check_id"] for c in hard_failed],
        "grounding_error_count": len(prov.get("grounding_errors") or []),
        "grounding_errors": prov.get("grounding_errors") or [],
        "grounding_warnings": prov.get("grounding_warnings") or [],
        "checks": checks,
    }


# ---------------------------------------------------------------------------
# Publication-grade runtime PNG + PDF preview renderer (optional matplotlib)
# ---------------------------------------------------------------------------

def try_render_visual_previews(graph: Dict[str, Any], out_dir: Path) -> Dict[str, str]:
    """Render publication-grade kg_overview.png and kg_overview.pdf if matplotlib is available."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.lines import Line2D
    except Exception:
        return {}

    try:
        return _render_visual_previews_impl(graph, out_dir, plt, Line2D)
    except Exception:
        return {}


def _render_visual_previews_impl(graph: Dict[str, Any], out_dir: Path, plt: Any, Line2D: Any) -> Dict[str, str]:

    nodes = graph.get("nodes", [])
    edges = graph.get("edges", [])
    if not nodes:
        return {}

    sources = [s["source_id"] for s in graph.get("sources", [])]
    fig, ax = plt.subplots(figsize=(14.5, 8.2), dpi=150)
    ax.set_facecolor("#f8fafc")

    ax.axvspan(-1.62, -0.58, color="#e8f5e9", alpha=0.55, zorder=0)
    ax.axvspan(-0.48, 0.48, color="#e3f2fd", alpha=0.65, zorder=0)
    ax.axvspan(0.58, 1.62, color="#fff3e0", alpha=0.55, zorder=0)

    s1_lbl = sources[0] if len(sources) >= 1 else "Paper 1"
    s2_lbl = sources[1] if len(sources) >= 2 else "Secondary Sources"
    ax.text(-1.10, 1.24, f"Source: {s1_lbl}\n(Isolated Study Instances)", ha="center", va="center", fontsize=10, fontweight="bold", color="#1b5e20")
    ax.text(0.0, 1.24, "Canonical Concepts\n(Justified Cross-Paper Bridges)", ha="center", va="center", fontsize=10, fontweight="bold", color="#0d47a1")
    ax.text(1.10, 1.24, f"Source: {s2_lbl}\n(Isolated Study Instances)", ha="center", va="center", fontsize=10, fontweight="bold", color="#e65100")

    cols: Dict[str, List[Dict[str, Any]]] = {"p1": [], "concept": [], "p2": []}
    for n in nodes[:36]:
        if n["node_tier"] == "canonical_concept":
            cols["concept"].append(n)
        elif sources and sources[0] in n["source_ids"]:
            cols["p1"].append(n)
        else:
            cols["p2"].append(n)

    pos: Dict[str, Tuple[float, float]] = {}
    for col_x, key in [(-1.10, "p1"), (0.0, "concept"), (1.10, "p2")]:
        items = cols[key]
        for idx_i, n in enumerate(items):
            y = 0.88 - idx_i * (1.76 / max(1, len(items) - 1)) if len(items) > 1 else 0.0
            pos[n["node_id"]] = (col_x, y)

    for e in edges[:60]:
        if e["source"] not in pos or e["target"] not in pos:
            continue
        x1, y1 = pos[e["source"]]
        x2, y2 = pos[e["target"]]
        if e["relation_type"] == "instance_of":
            col, ls = "#1565c0", "--"
        elif e["relation_type"] == "contradicts":
            col, ls = "#c62828", "-"
        elif e["relation_type"] == "cites_claim" or e.get("attribution") == "hypothesis_or_speculation":
            col, ls = "#8e24aa", ":"
        elif e["relation_type"] == "compares":
            col, ls = "#d84315", "-."
        else:
            col, ls = "#37474f", "-"
        same_col = abs(x1 - x2) < 0.1
        rad = (0.34 if x1 < 0 else -0.34) if same_col else (-0.16 if e["relation_type"] == "compares" else 0.08)
        ax.annotate(
            "", xy=(x2, y2), xytext=(x1, y1),
            arrowprops=dict(arrowstyle="-|>", color=col, lw=1.3, ls=ls, connectionstyle=f"arc3,rad={rad}", shrinkA=16, shrinkB=16, alpha=0.80),
            zorder=2,
        )
        mx = (x1 - 0.34 if x1 < 0 else x1 + 0.34) if same_col else (0.0 if e["relation_type"] == "compares" else (x1 + x2) / 2)
        my = ((y1 + y2) / 2) if same_col else ((max(y1, y2) + 0.20) if e["relation_type"] == "compares" else ((y1 + y2) / 2 + 0.05))
        ax.text(mx, my, e["relation_type"], fontsize=6.8, ha="center", va="center", color=col, bbox=dict(boxstyle="round,pad=0.12", fc="white", ec="none", alpha=0.82), zorder=3)

    # Render explicit DO_NOT_MERGE barrier lines
    b_idx = 0
    for a in graph.get("alignment_decisions", []):
        if str(a.get("decision", "")).startswith("do_not_merge") and len(a.get("separate_node_ids") or []) == 2:
            na, nb = a["separate_node_ids"]
            if na in pos and nb in pos:
                x1, y1 = pos[na]
                x2, y2 = pos[nb]
                rad = -0.10 if b_idx == 0 else 0.05
                ax.annotate(
                    "", xy=(x2, y2), xytext=(x1, y1),
                    arrowprops=dict(arrowstyle="<->", color="#c62828", lw=1.8, ls=":", connectionstyle=f"arc3,rad={rad}", shrinkA=16, shrinkB=16, alpha=0.85),
                    zorder=2,
                )
                ax.text(
                    0.0, (y1 + y2) / 2 + 0.13,
                    f"DO NOT MERGE ({a['decision'].replace('do_not_merge_', '')})",
                    fontsize=7.2, fontweight="bold", color="#b71c1c", ha="center",
                    bbox=dict(boxstyle="round,pad=0.18", fc="#ffebee", ec="#c62828", lw=0.8), zorder=6,
                )
                b_idx += 1

    color_map = {"canonical_concept": "#1976d2", "p1": "#2e7d32", "p2": "#ef6c00"}
    for n in nodes[:36]:
        if n["node_id"] not in pos:
            continue
        x, y = pos[n["node_id"]]
        c = color_map["canonical_concept"] if n["node_tier"] == "canonical_concept" else (color_map["p1"] if (sources and sources[0] in n["source_ids"]) else color_map["p2"])
        ax.scatter([x], [y], s=320, color=c, edgecolors="white", linewidths=1.8, zorder=4)
        short = n["canonical_name"][:32] + ("..." if len(n["canonical_name"]) > 32 else "")
        ax.text(x, y - 0.11, f"{short}\n[{n['entity_type']}]", fontsize=7.0, ha="center", va="top", fontweight="bold", color="#1e293b", bbox=dict(boxstyle="round,pad=0.18", fc="white", ec=c, lw=0.8, alpha=0.92), zorder=5)

    legend_elems = [
        Line2D([0], [0], color="#37474f", lw=1.5, label="Empirical / Method Relation"),
        Line2D([0], [0], color="#1565c0", lw=1.5, ls="--", label="instance_of (Tier Bridge)"),
        Line2D([0], [0], color="#8e24aa", lw=1.5, ls=":", label="Cited / Speculative"),
        Line2D([0], [0], color="#c62828", lw=1.8, ls=":", label="DO NOT MERGE / Contradicts"),
    ]
    ax.legend(handles=legend_elems, loc="lower center", ncol=4, frameon=True, facecolor="white", fontsize=8, bbox_to_anchor=(0.5, -0.02))
    ax.set_xlim(-1.68, 1.68)
    ax.set_ylim(-1.32, 1.40)
    ax.axis("off")
    ax.set_title(f"Evidence-Bound Two-Tier Literature KG ({graph.get('case_id')}) — {len(nodes)} nodes, {len(edges)} edges", fontsize=11.5, fontweight="bold", pad=8)
    plt.tight_layout()

    out_dir.mkdir(parents=True, exist_ok=True)
    out_png = out_dir / "kg_overview.png"
    out_pdf = out_dir / "kg_overview.pdf"
    plt.savefig(str(out_png), dpi=150)
    plt.savefig(str(out_pdf))
    plt.close(fig)
    return {"kg_overview_png": str(out_png), "kg_overview_pdf": str(out_pdf)}


# ---------------------------------------------------------------------------
# Subcommand Implementations
# ---------------------------------------------------------------------------

def cmd_inspect(args: argparse.Namespace) -> int:
    input_dir = Path(args.input)
    work_dir = Path(args.work)
    work_dir.mkdir(parents=True, exist_ok=True)

    index = inspect_input_dir(input_dir)
    idx_path = work_dir / "corpus_index.json"
    idx_path.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")

    per_paper_files = write_per_paper_markdowns(index, work_dir)
    signals = mine_corpus_signals(index)
    sig_path = work_dir / "mined_signals.json"
    sig_path.write_text(json.dumps(signals, ensure_ascii=False, indent=2), encoding="utf-8")

    mined_md_path = work_dir / "mined_brief.md"
    mined_md_path.write_text(render_mined_brief(signals), encoding="utf-8")

    brief_path = work_dir / "reading_brief.md"
    brief_path.write_text(render_reading_brief(index, per_paper_files, signals), encoding="utf-8")

    summary = {
        "command": "inspect",
        "parse_status": index["parse_status"],
        "case_id": index["case_id"],
        "independent_paper_count": index["independent_paper_count"],
        "sources": [
            {
                "source_id": s["source_id"],
                "role": s["role"],
                "format": s["format"],
                "doi": s["doi"],
                "title": s["title"],
                "locator_type": s["locator_type"],
                "paragraph_count": s["paragraph_count"],
                "xml_verification_file": s["xml_verification_file"],
                "reading_file": per_paper_files.get(s["source_id"]),
            }
            for s in index["sources"]
        ],
        "same_paper_multiformat_deduplications": index["same_paper_multiformat_deduplications"],
        "output_contract": index["output_contract"],
        "unavailable_modalities": index["unavailable_modalities"],
        "mined_signals_summary": signals["summary_counts"],
        "warnings": index["warnings"],
        "paths": {
            "corpus_index": str(idx_path),
            "reading_brief": str(brief_path),
            "mined_signals": str(sig_path),
            "mined_brief": str(mined_md_path),
            "per_paper_markdowns": per_paper_files,
        },
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if index["parse_status"] != "failed" else 2


def cmd_slice(args: argparse.Namespace) -> int:
    work_dir = Path(args.work)
    index = json.loads((work_dir / "corpus_index.json").read_text(encoding="utf-8"))
    pmap = index.get("paragraphs_by_source", {}).get(args.source)
    if pmap is None:
        print(json.dumps({"error": f"Unknown source '{args.source}'. Valid: {sorted(index.get('paragraphs_by_source', {}).keys())}"}))
        return 2
    items = list(pmap.values())
    if args.section:
        sec_l = args.section.lower()
        items = [p for p in items if sec_l in p.get("section", "").lower()]
    start = max(1, int(args.start))
    limit = max(1, int(args.limit))
    window = items[start - 1:start - 1 + limit]
    out = {
        "source_id": args.source,
        "total_matching_paragraphs": len(items),
        "returned_range": [start, start + len(window) - 1] if window else [],
        "paragraphs": [
            {
                "paragraph_id": p["paragraph_id"],
                "section": p.get("section"),
                "page": p.get("page"),
                "text": p.get("text"),
                "xml_rich_text": p.get("xml_rich_text") if p.get("has_formula_or_script") else None,
            }
            for p in window
        ],
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    work_dir = Path(args.work)
    index = json.loads((work_dir / "corpus_index.json").read_text(encoding="utf-8"))
    pat = re.compile(args.pattern, re.IGNORECASE)
    hits = []
    for sid, pmap in index.get("paragraphs_by_source", {}).items():
        if args.source and sid != args.source:
            continue
        for pid, p in pmap.items():
            txt = p.get("text", "")
            m = pat.search(txt)
            if m:
                hits.append({
                    "source_id": sid,
                    "paragraph_id": pid,
                    "section": p.get("section"),
                    "page": p.get("page"),
                    "excerpt": txt[max(0, m.start() - 100):min(len(txt), m.end() + 140)],
                    "xml_rich_text": p.get("xml_rich_text")[:240] if p.get("has_formula_or_script") and p.get("xml_rich_text") else None,
                })
                if len(hits) >= int(args.limit):
                    break
    print(json.dumps({"pattern": args.pattern, "hit_count": len(hits), "hits": hits}, ensure_ascii=False, indent=2))
    return 0


def cmd_init_skeleton(args: argparse.Namespace) -> int:
    work_dir = Path(args.work)
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    idx_path = work_dir / "corpus_index.json"
    if not idx_path.exists():
        print(json.dumps({"error": f"Missing {idx_path}; run `inspect` first."}))
        return 2
    corpus_index = json.loads(idx_path.read_text(encoding="utf-8"))
    contract = corpus_index.get("output_contract") or {}

    base = {
        "case_id": corpus_index.get("case_id", "unknown"),
        "status": "incomplete",
        "parse_status": corpus_index.get("parse_status", "partial"),
        "case_status": "incomplete",
        "status_reason": "Early skeleton generated before entity/relation extraction and verification.",
        "summary": "Skeleton initialized; extraction and graph query execution pending.",
        "sources": corpus_index.get("sources", []),
        "unavailable_modalities": corpus_index.get("unavailable_modalities", []),
        "uncertainty": {"unavailable_modalities": corpus_index.get("unavailable_modalities", []), "unreported_items": [], "conflicts": []},
        "verification": {"case_status": "incomplete", "passed_count": 0, "total_checks": 12},
    }
    skel = map_contract_fields(base, contract, graph=None, queries=None)
    res_path = output_dir / "result.json"
    res_path.write_text(json.dumps(skel, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"command": "init-skeleton", "result_path": str(res_path), "case_status": "incomplete"}, indent=2))
    return 0


def _emit_build_summary(cmd_name: str, graph: Dict[str, Any], exported: Dict[str, str]) -> int:
    audit = graph["provenance_audit"]
    align_audit = graph["alignment_audit"]
    diff = (graph.get("incremental_update_log") or {}).get("incremental_diff") or {}
    out = {
        "command": cmd_name,
        "case_id": graph["case_id"],
        "node_count": audit["node_count"],
        "edge_count": audit["edge_count"],
        "canonical_concept_count": audit["canonical_concept_count"],
        "study_instance_count": audit["study_instance_count"],
        "nodes_verified": f"{audit['nodes_with_verified_evidence']}/{audit['node_count']}",
        "edges_verified": f"{audit['edges_with_verified_evidence']}/{audit['edge_count']}",
        "numeric_checks": f"{audit['numeric_checks_passed']}/{audit['numeric_checks_total']}",
        "xml_formula_verified_evidence_count": audit["xml_formula_verified_evidence_count"],
        "auto_snapped_quote_count": audit.get("auto_snapped_quote_count", 0),
        "incremental_diff": diff,
        "alignment_summary": {k: v for k, v in align_audit.items() if k != "unadjudicated_cross_paper_candidates"},
        "unadjudicated_cross_paper_candidates": align_audit["unadjudicated_cross_paper_candidates"],
        "grounding_error_count": len(audit["grounding_errors"]),
        "grounding_errors": audit["grounding_errors"],
        "grounding_warnings": audit["grounding_warnings"],
        "exported_artifacts": exported,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if len(audit["grounding_errors"]) == 0 else 1


def cmd_build(args: argparse.Namespace) -> int:
    work_dir = Path(args.work)
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    corpus_index = json.loads((work_dir / "corpus_index.json").read_text(encoding="utf-8"))
    extraction = json.loads(Path(args.extraction).read_text(encoding="utf-8"))

    graph = build_knowledge_graph(extraction, corpus_index, base_graph=None)
    exported = export_graph_artifacts(graph, output_dir)

    if args.save_snapshot:
        snap_p = Path(args.save_snapshot)
        snap_p.parent.mkdir(parents=True, exist_ok=True)
        snap_p.write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")
        exported["snapshot"] = str(snap_p)

    if args.render_preview:
        exported.update(try_render_visual_previews(graph, output_dir))

    return _emit_build_summary("build", graph, exported)


def cmd_update(args: argparse.Namespace) -> int:
    """True two-stage incremental update: ingest new paper batch into locked v1 base graph."""
    work_dir = Path(args.work)
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    corpus_index = json.loads((work_dir / "corpus_index.json").read_text(encoding="utf-8"))
    base_graph = json.loads(Path(args.base).read_text(encoding="utf-8"))
    batch_ext = json.loads(Path(args.batch).read_text(encoding="utf-8"))

    graph = build_knowledge_graph(batch_ext, corpus_index, base_graph=base_graph)
    exported = export_graph_artifacts(graph, output_dir)

    if args.render_preview:
        exported.update(try_render_visual_previews(graph, output_dir))

    return _emit_build_summary("update", graph, exported)


def cmd_query(args: argparse.Namespace) -> int:
    graph_path = Path(args.graph)
    graph = json.loads(graph_path.read_text(encoding="utf-8"))

    query_specs: List[Dict[str, Any]] = []
    if args.queries and Path(args.queries).exists():
        raw_q = json.loads(Path(args.queries).read_text(encoding="utf-8"))
        if isinstance(raw_q, dict) and isinstance(raw_q.get("queries"), list):
            query_specs.extend(raw_q["queries"])
        elif isinstance(raw_q, list):
            query_specs.extend(raw_q)

    if args.auto_default or not query_specs:
        existing_ids = {q.get("query_id") for q in query_specs}
        for dq in auto_generate_default_queries(graph):
            if dq["query_id"] not in existing_ids:
                query_specs.append(dq)

    executed = execute_queries(graph, query_specs)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps({"case_id": graph.get("case_id"), "query_count": len(executed), "queries": executed}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps({
        "command": "query",
        "query_count": len(executed),
        "out_path": str(out_path),
        "statuses": [
            {
                "query_id": q["query_id"],
                "query_type": q["query_type"],
                "answer_status": q["answer_status"],
                "evidence_count": len(q["supporting_evidence"]),
                "summary_preview": q["answer_summary"][:160],
            }
            for q in executed
        ],
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    work_dir = Path(args.work)
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    corpus_index = json.loads((work_dir / "corpus_index.json").read_text(encoding="utf-8"))
    graph = json.loads((output_dir / "graph.json").read_text(encoding="utf-8"))
    q_payload = json.loads((output_dir / "queries.json").read_text(encoding="utf-8")) if (output_dir / "queries.json").exists() else {"queries": []}
    queries = q_payload.get("queries", []) if isinstance(q_payload, dict) else q_payload

    overrides: Optional[Dict[str, Any]] = None
    if args.extra_fields and Path(args.extra_fields).exists():
        overrides = json.loads(Path(args.extra_fields).read_text(encoding="utf-8"))

    # Render visual previews if missing and matplotlib is available
    if not (output_dir / "kg_overview.png").exists():
        try_render_visual_previews(graph, output_dir)

    # Build deduplicated master evidence index
    evidence_index: List[Dict[str, Any]] = []
    seen_ev = set()
    for n in graph.get("nodes", []):
        for ev in n.get("evidence", []):
            key = (ev.get("source_id"), ev.get("paragraph_id"), str(ev.get("quote", ""))[:100])
            if key not in seen_ev:
                seen_ev.add(key)
                evidence_index.append({
                    "source_id": ev.get("source_id"),
                    "locator_type": ev.get("locator_type"),
                    "paragraph_id": ev.get("paragraph_id"),
                    "page": ev.get("page"),
                    "quote": ev.get("quote"),
                    "verified": bool(ev.get("verification", {}).get("valid")),
                })
    for e in graph.get("edges", []):
        for ev in e.get("evidence", []):
            key = (ev.get("source_id"), ev.get("paragraph_id"), str(ev.get("quote", ""))[:100])
            if key not in seen_ev:
                seen_ev.add(key)
                evidence_index.append({
                    "source_id": ev.get("source_id"),
                    "locator_type": ev.get("locator_type"),
                    "paragraph_id": ev.get("paragraph_id"),
                    "page": ev.get("page"),
                    "quote": ev.get("quote"),
                    "verified": bool(ev.get("verification", {}).get("valid")),
                })

    # Pre-write executive report so check 12 validates its existence, then refresh with final verification table!
    report_path = output_dir / "kg_report.md"
    report_path.write_text("# Pending final verification\n", encoding="utf-8")

    artifacts = {}
    for fname in [
        "graph.json", "graph.jsonld", "nodes.csv", "edges.csv", "graph.graphml",
        "graph.mmd", "alignment_report.json", "incremental_diff.json",
        "queries.json", "kg_report.md", "kg_overview.png", "kg_overview.pdf",
    ]:
        p = output_dir / fname
        if p.exists():
            artifacts[fname] = str(p)

    # Mirror any contract-declared expected filenames pointing to standard artifacts
    contract = corpus_index.get("output_contract") or {}
    alias_files = {
        "knowledge_graph.json": "graph.json",
        "query_results.json": "queries.json",
        "alignment.json": "alignment_report.json",
        "report.md": "kg_report.md",
    }
    for exp_f in (contract.get("expected_files") or []):
        bn = Path(exp_f).name
        if bn in alias_files and not (output_dir / bn).exists() and (output_dir / alias_files[bn]).exists():
            (output_dir / bn).write_text((output_dir / alias_files[bn]).read_text(encoding="utf-8"), encoding="utf-8")
            artifacts[bn] = str(output_dir / bn)

    prov = graph["provenance_audit"]
    summary_text = (
        f"Constructed an evidence-bound two-tier Literature Knowledge Graph for case '{corpus_index.get('case_id')}' "
        f"covering {len(corpus_index.get('sources', []))} independent paper(s): "
        f"{prov['node_count']} node(s) ({prov['canonical_concept_count']} canonical concepts, "
        f"{prov['study_instance_count']} isolated study instances), {prov['edge_count']} directed edge(s), "
        f"{len(graph.get('alignment_decisions', []))} alignment/non-merge decision(s), "
        f"{len(graph.get('conflicts', []))} conflict record(s), and {len(queries)} executed graph query/queries."
    )

    base_result: Dict[str, Any] = {
        "schema_version": "litkg-result/v2",
        "case_id": corpus_index.get("case_id", "unknown"),
        "status": "incomplete",
        "parse_status": corpus_index.get("parse_status", "ok"),
        "case_status": "incomplete",
        "summary": summary_text,
        "sources": corpus_index.get("sources", []),
        "same_paper_multiformat_deduplications": corpus_index.get("same_paper_multiformat_deduplications", []),
        "knowledge_graph": {
            "node_count": prov["node_count"],
            "edge_count": prov["edge_count"],
            "nodes": graph.get("nodes", []),
            "edges": graph.get("edges", []),
        },
        "alignment_decisions": graph.get("alignment_decisions", []),
        "alignment_audit": graph.get("alignment_audit", {}),
        "executed_queries": queries,
        "evidence_index": evidence_index,
        "uncertainty": {
            "unavailable_modalities": corpus_index.get("unavailable_modalities", []),
            "conflicts": graph.get("conflicts", []),
            "unreported_items": graph.get("unreported_items", []),
        },
        "change_records": (graph.get("incremental_update_log") or {}).get("change_records", []),
        "incremental_update_log": graph.get("incremental_update_log", {}),
        "artifacts": artifacts,
    }

    assembled = map_contract_fields(base_result, contract, graph=graph, queries=queries, overrides=overrides)
    ver = run_12_point_verification(corpus_index, graph, queries, assembled, output_dir)
    assembled["parse_status"] = ver["parse_status"]
    assembled["case_status"] = ver["case_status"]
    assembled["status"] = ver["case_status"]
    assembled["status_reason"] = ver["status_reason"]
    assembled["verification"] = ver

    # Write final human-readable kg_report.md with complete verification scorecard
    report_path.write_text(render_executive_kg_report(corpus_index, graph, queries, ver), encoding="utf-8")
    if (output_dir / "report.md").exists():
        (output_dir / "report.md").write_text(report_path.read_text(encoding="utf-8"), encoding="utf-8")

    res_path = output_dir / "result.json"
    res_path.write_text(json.dumps(assembled, ensure_ascii=False, indent=2), encoding="utf-8")
    ver_path = output_dir / "verification_report.json"
    ver_path.write_text(json.dumps(ver, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps({
        "command": "validate",
        "case_id": assembled["case_id"],
        "parse_status": ver["parse_status"],
        "case_status": ver["case_status"],
        "passed_checks": f"{ver['passed_count']}/{ver['total_checks']}",
        "hard_failed_ids": ver["hard_failed_ids"],
        "grounding_error_count": ver["grounding_error_count"],
        "result_path": str(res_path),
        "kg_report_path": str(report_path),
        "verification_report_path": str(ver_path),
    }, ensure_ascii=False, indent=2))
    return 0 if ver["case_status"] == "complete" else 1


def cmd_selftest(_args: argparse.Namespace) -> int:
    """Zero-side-effect smoke test covering inspect + miner + two-stage build->update + query + validate."""
    with tempfile.TemporaryDirectory(prefix="litkg_selftest_v2_") as td:
        root = Path(td)
        inp, wrk, out = root / "input", root / "work", root / "output"
        inp.mkdir()

        (inp / "case.json").write_text(json.dumps({
            "case_id": "selftest-v2-demo",
            "doi": "10.0000/demo.primary",
            "title": "Demo Paper One",
            "authors": ["Alice Smith"],
            "output_contract": {"required_fields": ["case_id", "status", "knowledge_graph", "alignment_decisions", "executed_queries", "uncertainty", "change_records"]},
        }), encoding="utf-8")
        (inp / "task.md").write_text("Smoke test task with JATS段落ID and 至少3个查询.", encoding="utf-8")
        (inp / "corpus-manifest.json").write_text(json.dumps({
            "papers": [
                {"source_id": "paper_1", "doi": "10.0000/demo.primary", "title": "Demo Paper One", "authors": ["Alice Smith"], "file": "primary-material.json"},
                {"source_id": "paper_2", "doi": "10.0000/demo.secondary", "title": "Demo Paper Two", "authors": ["Bob Jones"], "file": "secondary-material.json"},
            ]
        }), encoding="utf-8")
        (inp / "primary-material.json").write_text(json.dumps({
            "source_id": "paper_1",
            "paragraphs": [
                {"paragraph_id": "p1-1", "section": "Results", "text": "Catalyst Alpha achieved 92.4% Faradaic efficiency for CO2 reduction at 300 K using density functional theory (DFT)."}
            ]
        }), encoding="utf-8")
        (inp / "secondary-material.json").write_text(json.dumps({
            "source_id": "paper_2",
            "paragraphs": [
                {"paragraph_id": "p2-1", "section": "Results", "text": "Using DFT calculations, Catalyst Beta reached 81.0% selectivity at 350 K; raw cycling data are in Supplementary Table S1."}
            ]
        }), encoding="utf-8")

        idx = inspect_input_dir(inp)
        sigs = mine_corpus_signals(idx)
        assert sigs["summary_counts"]["canonical_merge_candidates"] >= 1
        assert sigs["summary_counts"]["unreported_external_cues"] >= 1
        wrk.mkdir()
        (wrk / "corpus_index.json").write_text(json.dumps(idx, ensure_ascii=False, indent=2), encoding="utf-8")

        # Two-stage incremental build (v1 = paper_1, v2 = update with paper_2)
        batch1 = {
            "entities": [
                {"node_id": "C_DFT", "canonical_name": "Density Functional Theory", "entity_type": "Method", "node_tier": "canonical_concept", "aliases": ["DFT"], "source_id": "paper_1",
                 "evidence": [{"source_id": "paper_1", "paragraph_id": "p1-1", "quote": "using density functional theory (DFT)"}]},
                {"node_id": "P1_CAT", "canonical_name": "Catalyst Alpha (Paper 1)", "entity_type": "Material", "node_tier": "study_instance", "source_id": "paper_1",
                 "conditions": "300 K, CO2 reduction", "numeric_values": ["92.4", "300"],
                 "evidence": [{"source_id": "paper_1", "paragraph_id": "p1-1", "quote": "Catalyst Alpha achieved 92.4% Faradaic efficiency for CO2 reduction at 300 K"}]},
                {"node_id": "P1_MET", "canonical_name": "Faradaic efficiency 92.4% (Paper 1)", "entity_type": "Metric", "node_tier": "study_instance", "source_id": "paper_1",
                 "numeric_values": ["92.4"], "evidence": [{"source_id": "paper_1", "paragraph_id": "p1-1", "quote": "92.4% Faradaic efficiency"}]},
            ],
            "relations": [
                {"source": "P1_CAT", "target": "P1_MET", "relation_type": "measures", "attribution": "author_direct_result", "evidence_strength": "direct_empirical",
                 "conditions": "300 K", "numeric_values": ["92.4"], "evidence": [{"source_id": "paper_1", "paragraph_id": "p1-1", "quote": "Catalyst Alpha achieved 92.4% Faradaic efficiency for CO2 reduction at 300 K"}]},
                {"source": "P1_CAT", "target": "C_DFT", "relation_type": "uses", "attribution": "author_methodology", "evidence_strength": "direct_empirical",
                 "conditions": "screening", "evidence": [{"source_id": "paper_1", "paragraph_id": "p1-1", "quote": "using density functional theory (DFT)"}]},
            ],
        }
        g_v1 = build_knowledge_graph(batch1, idx, base_graph=None)

        batch2 = {
            "entities": [
                {"node_id": "C_DFT", "canonical_name": "Density Functional Theory", "entity_type": "Method", "node_tier": "canonical_concept", "aliases": ["DFT"], "source_id": "paper_2",
                 "evidence": [{"source_id": "paper_2", "paragraph_id": "p2-1", "quote": "Using DFT calculations"}]},
                {"node_id": "P2_CAT", "canonical_name": "Catalyst Beta (Paper 2)", "entity_type": "Material", "node_tier": "study_instance", "source_id": "paper_2",
                 "conditions": "350 K", "numeric_values": ["81.0", "350"],
                 "evidence": [{"source_id": "paper_2", "paragraph_id": "p2-1", "quote": "Catalyst Beta reached 81.0% selectivity at 350 K"}]},
                {"node_id": "P2_MET", "canonical_name": "Selectivity 81.0% (Paper 2)", "entity_type": "Metric", "node_tier": "study_instance", "source_id": "paper_2",
                 "numeric_values": ["81.0"], "evidence": [{"source_id": "paper_2", "paragraph_id": "p2-1", "quote": "81.0% selectivity"}]},
            ],
            "relations": [
                {"source": "P2_CAT", "target": "P2_MET", "relation_type": "measures", "attribution": "author_direct_result", "evidence_strength": "direct_empirical",
                 "conditions": "350 K", "numeric_values": ["81.0"], "evidence": [{"source_id": "paper_2", "paragraph_id": "p2-1", "quote": "Catalyst Beta reached 81.0% selectivity at 350 K"}]},
                {"source": "P2_CAT", "target": "C_DFT", "relation_type": "uses", "attribution": "author_methodology", "evidence_strength": "direct_empirical",
                 "conditions": "350 K study", "evidence": [{"source_id": "paper_2", "paragraph_id": "p2-1", "quote": "Using DFT calculations, Catalyst Beta"}]},
            ],
            "alignment_decisions": [
                {"decision_id": "A1", "candidate_a": {"source_id": "paper_1", "mention": "density functional theory (DFT)"}, "candidate_b": {"source_id": "paper_2", "mention": "DFT"},
                 "decision": "merge_as_canonical_concept", "target_canonical_id": "C_DFT", "basis_and_evidence": "Same method across independent papers; preserved locked v1 ID C_DFT."},
                {"decision_id": "A2", "candidate_a": {"source_id": "paper_1", "mention": "Catalyst Alpha"}, "candidate_b": {"source_id": "paper_2", "mention": "Catalyst Beta"},
                 "decision": "do_not_merge_distinct_instance", "separate_node_ids": ["P1_CAT", "P2_CAT"], "basis_and_evidence": "Distinct catalysts and temperatures (300 K vs 350 K)."},
            ],
            "unreported_items": [{"item": "Supplementary Table S1 cycling data", "source_id": "paper_2", "reason": "Supplement not supplied."}],
        }
        g_v2 = build_knowledge_graph(batch2, idx, base_graph=g_v1)
        assert g_v2["incremental_update_log"]["incremental_diff"]["v1_node_ids_preserved_ratio"] == 1.0
        export_graph_artifacts(g_v2, out)
        qs = execute_queries(g_v2, auto_generate_default_queries(g_v2))
        (out / "queries.json").write_text(json.dumps({"queries": qs}, ensure_ascii=False, indent=2), encoding="utf-8")

        return cmd_validate(argparse.Namespace(work=str(wrk), output=str(out), extra_fields=None))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="LitKG v2 — Evidence-Bound Literature Knowledge Graph CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ins = sub.add_parser("inspect", help="Inspect /input, write corpus_index.json, per-paper MDs & mined_signals")
    p_ins.add_argument("--input", required=True)
    p_ins.add_argument("--work", required=True)
    p_ins.set_defaults(func=cmd_inspect)

    p_sl = sub.add_parser("slice", help="Read paginated or section-filtered paragraphs from one paper")
    p_sl.add_argument("--work", required=True)
    p_sl.add_argument("--source", required=True)
    p_sl.add_argument("--section", default=None)
    p_sl.add_argument("--start", type=int, default=1)
    p_sl.add_argument("--limit", type=int, default=25)
    p_sl.set_defaults(func=cmd_slice)

    p_sr = sub.add_parser("search", help="Regex/keyword search across indexed paragraphs")
    p_sr.add_argument("--work", required=True)
    p_sr.add_argument("--pattern", required=True)
    p_sr.add_argument("--source", default=None)
    p_sr.add_argument("--limit", type=int, default=20)
    p_sr.set_defaults(func=cmd_search)

    p_sk = sub.add_parser("init-skeleton", help="Write early honest incomplete result.json skeleton")
    p_sk.add_argument("--work", required=True)
    p_sk.add_argument("--output", required=True)
    p_sk.set_defaults(func=cmd_init_skeleton)

    p_bld = sub.add_parser("build", help="Build verified two-tier KG and export JSON/JSON-LD/CSV/GraphML/Mermaid")
    p_bld.add_argument("--work", required=True)
    p_bld.add_argument("--extraction", required=True)
    p_bld.add_argument("--output", required=True)
    p_bld.add_argument("--save-snapshot", default=None, help="Optional path to save v1 snapshot JSON for two-stage update")
    p_bld.add_argument("--render-preview", action="store_true", help="Render kg_overview.png and kg_overview.pdf")
    p_bld.set_defaults(func=cmd_build)

    p_upd = sub.add_parser("update", help="True incremental update: merge batch_2 into locked v1 base graph")
    p_upd.add_argument("--work", required=True)
    p_upd.add_argument("--base", required=True, help="Path to locked v1 graph JSON snapshot")
    p_upd.add_argument("--batch", required=True, help="Path to incremental batch extraction JSON")
    p_upd.add_argument("--output", required=True)
    p_upd.add_argument("--render-preview", action="store_true", help="Render kg_overview.png and kg_overview.pdf")
    p_upd.set_defaults(func=cmd_update)

    p_q = sub.add_parser("query", help="Execute real graph queries against graph.json")
    p_q.add_argument("--graph", required=True)
    p_q.add_argument("--queries", default=None)
    p_q.add_argument("--out", required=True)
    p_q.add_argument("--auto-default", action="store_true", help="Append default 5-query suite")
    p_q.set_defaults(func=cmd_query)

    p_val = sub.add_parser("validate", help="Generate kg_report.md, assemble result.json, run 12-point gate")
    p_val.add_argument("--work", required=True)
    p_val.add_argument("--output", required=True)
    p_val.add_argument("--extra-fields", default=None, help="Optional JSON mapping extra output_contract fields")
    p_val.set_defaults(func=cmd_validate)

    p_st = sub.add_parser("selftest", help="Run zero-side-effect v2 self-test in temporary directory")
    p_st.set_defaults(func=cmd_selftest)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
