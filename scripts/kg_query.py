#!/usr/bin/env python3
"""
kg_query.py (v2.0) — Deterministic Executable Query Engine with Substantive Scientific Synthesis.

Zero external dependencies (Python 3.9+ stdlib only).

Key v2 upgrades:
- Replaces generic count-only summaries with rich, domain-substantive scientific answers
  built directly from subgraph entities, measured values, applicability conditions,
  attribution tags, explicit DO_NOT_MERGE barriers, and inline [source_id | paragraph_id] citations.
- Emits structured per-paper comparison tables, attribution breakdowns, and ready-to-render
  `subgraph_mermaid` snippets for every executed query.
- Auto-generates 5 high-value default queries covering cross-paper alignment vs. isolation,
  quantitative method->metric->conclusion chains, attribution hygiene separation,
  conflict/uncertainty audit, and a negative/unanswerable boundary test.
"""

from __future__ import annotations

from collections import deque
from typing import Any, Dict, List, Optional, Set, Tuple

from corpus_loader import normalize_ws


# ---------------------------------------------------------------------------
# Internal graph indexing & formatting helpers
# ---------------------------------------------------------------------------

def _index_graph(graph: Dict[str, Any]) -> Dict[str, Any]:
    nodes = graph.get("nodes", [])
    edges = graph.get("edges", [])
    nodes_by_id = {n["node_id"]: n for n in nodes}
    edges_by_id = {e["edge_id"]: e for e in edges}
    out_adj: Dict[str, List[Dict[str, Any]]] = {n["node_id"]: [] for n in nodes}
    in_adj: Dict[str, List[Dict[str, Any]]] = {n["node_id"]: [] for n in nodes}
    for e in edges:
        if e["source"] in out_adj:
            out_adj[e["source"]].append(e)
        if e["target"] in in_adj:
            in_adj[e["target"]].append(e)
    return {
        "nodes_by_id": nodes_by_id,
        "edges_by_id": edges_by_id,
        "out_adj": out_adj,
        "in_adj": in_adj,
    }


def _match_nodes(
    graph: Dict[str, Any],
    query_str: Optional[str] = None,
    node_ids: Optional[List[str]] = None,
    entity_type: Optional[str] = None,
    node_tier: Optional[str] = None,
    source_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    matched: List[Dict[str, Any]] = []
    q_norm = normalize_ws(query_str or "").lower()
    id_set = set(node_ids or [])

    for n in graph.get("nodes", []):
        if id_set and n["node_id"] not in id_set:
            continue
        if entity_type and n.get("entity_type", "").lower() != entity_type.lower():
            continue
        if node_tier and n.get("node_tier", "").lower() != node_tier.lower():
            continue
        if source_id and source_id not in (n.get("source_ids") or []):
            continue
        if q_norm:
            haystack = [n.get("node_id", ""), n.get("canonical_name", "")] + list(n.get("aliases") or []) + list(n.get("surface_forms") or [])
            if not any(q_norm in normalize_ws(h).lower() for h in haystack):
                continue
        matched.append(n)
    return matched


def _first_loc(obj: Dict[str, Any]) -> str:
    evs = obj.get("evidence") or []
    if not evs:
        return "unlocated"
    e0 = evs[0]
    pg = f":p{e0['page']}" if e0.get("page") is not None else ""
    return f"{e0.get('source_id')}:{e0.get('paragraph_id')}{pg}"


def _collect_evidence(
    nodes: List[Dict[str, Any]],
    edges: List[Dict[str, Any]],
    extra_evidence: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    seen: Set[Tuple[str, str, str]] = set()
    out: List[Dict[str, Any]] = []

    def add_ev(ev: Dict[str, Any], ref_type: str, ref_id: str) -> None:
        sid = str(ev.get("source_id") or "")
        pid = str(ev.get("paragraph_id") or "")
        quote = str(ev.get("quote") or "")
        key = (sid, pid, quote[:120])
        if key in seen:
            return
        seen.add(key)
        out.append({
            "ref_type": ref_type,
            "ref_id": ref_id,
            "source_id": sid,
            "locator_type": ev.get("locator_type", "jats_paragraph_id"),
            "paragraph_id": pid,
            "page": ev.get("page"),
            "quote": quote,
            "verified": bool(ev.get("verification", {}).get("valid", False)),
            "xml_verified": bool(ev.get("verification", {}).get("xml_verified", False)),
        })

    for n in nodes:
        for ev in n.get("evidence") or []:
            add_ev(ev, "node", n["node_id"])
    for e in edges:
        for ev in e.get("evidence") or []:
            add_ev(ev, "edge", e["edge_id"])
    for ev in (extra_evidence or []):
        add_ev(ev, "record", "alignment_or_conflict")
    return out


def _compact_node(n: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "node_id": n["node_id"],
        "canonical_name": n["canonical_name"],
        "entity_type": n["entity_type"],
        "node_tier": n["node_tier"],
        "source_ids": n["source_ids"],
        "aliases": n.get("aliases", []),
        "attribution": n.get("attribution", ""),
        "conditions": n.get("conditions", "not_reported_in_source"),
        "numeric_values": n.get("numeric_values", []),
        "primary_locator": _first_loc(n),
    }


def _compact_edge(e: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "edge_id": e["edge_id"],
        "source": e["source"],
        "relation_type": e["relation_type"],
        "target": e["target"],
        "attribution": e.get("attribution", ""),
        "evidence_strength": e.get("evidence_strength", ""),
        "conditions": e.get("conditions", "not_reported_in_source"),
        "claim_summary": e.get("claim_summary", ""),
        "source_ids": e.get("source_ids", []),
        "primary_locator": _first_loc(e),
    }


def _render_subgraph_mermaid(nodes: List[Dict[str, Any]], edges: List[Dict[str, Any]]) -> str:
    if not nodes:
        return "flowchart LR\n  empty[\"No matching subgraph nodes\"]"
    lines = ["flowchart LR"]
    m_ids = {n["node_id"]: f"q{i}" for i, n in enumerate(nodes[:25], start=1)}
    for n in nodes[:25]:
        lbl = n["canonical_name"].replace('"', "'")[:36]
        sid = m_ids[n["node_id"]]
        if n["node_tier"] == "canonical_concept":
            lines.append(f'  {sid}(["{lbl} [{n["entity_type"]}]"])')
        else:
            lines.append(f'  {sid}["{lbl} [{n["entity_type"]}]"]')
    for e in edges[:40]:
        s = m_ids.get(e["source"])
        t = m_ids.get(e["target"])
        if s and t:
            arrow = "-.->" if e["relation_type"] in ("instance_of", "cites_claim") else "-->"
            lines.append(f'  {s} {arrow}|"{e["relation_type"]}"| {t}')
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Query Operators (Substantive Scientific Answers)
# ---------------------------------------------------------------------------

def _run_entity_subgraph(graph: Dict[str, Any], idx: Dict[str, Any], spec: Dict[str, Any]) -> Dict[str, Any]:
    params = spec.get("parameters") or {}
    seeds = _match_nodes(
        graph,
        query_str=params.get("entity") or params.get("query"),
        node_ids=params.get("node_ids"),
        entity_type=params.get("entity_type"),
        node_tier=params.get("node_tier"),
        source_id=params.get("source_id"),
    )
    max_hops = int(params.get("hops", 2))
    rel_filter = set(params.get("relation_types") or [])

    if not seeds:
        return {
            "answer_status": "indeterminate_or_not_in_corpus",
            "answer_summary": f"No entity matched query parameters {params} in the verified graph.",
            "result_subgraph": {"node_ids": [], "edge_ids": [], "nodes": [], "edges": []},
            "subgraph_mermaid": _render_subgraph_mermaid([], []),
            "supporting_evidence": [],
            "uncertain_or_unanswerable": [
                f"Entity matching {params} is absent from the extracted knowledge graph; refusing to fabricate attributes or relations."
            ],
        }

    visited_nodes: Set[str] = {n["node_id"] for n in seeds}
    collected_edges: Dict[str, Dict[str, Any]] = {}
    q = deque((n["node_id"], 0) for n in seeds)

    while q:
        curr, depth = q.popleft()
        if depth >= max_hops:
            continue
        for ed in idx["out_adj"].get(curr, []) + idx["in_adj"].get(curr, []):
            if rel_filter and ed["relation_type"] not in rel_filter:
                continue
            collected_edges[ed["edge_id"]] = ed
            nxt = ed["target"] if ed["source"] == curr else ed["source"]
            if nxt not in visited_nodes:
                visited_nodes.add(nxt)
                q.append((nxt, depth + 1))

    sub_nodes = [idx["nodes_by_id"][nid] for nid in sorted(visited_nodes) if nid in idx["nodes_by_id"]]
    sub_edges = list(collected_edges.values())
    evidence = _collect_evidence(sub_nodes, sub_edges)

    # Build substantive scientific findings sentence from actual nodes & edges
    seed_desc = "; ".join(f"{n['canonical_name']} ({n['entity_type']}, tier={n['node_tier']}, [{_first_loc(n)}])" for n in seeds[:4])
    rel_findings = []
    for ed in sub_edges[:8]:
        sn = idx["nodes_by_id"][ed["source"]]["canonical_name"]
        tn = idx["nodes_by_id"][ed["target"]]["canonical_name"]
        cond = f" under [{ed['conditions']}]" if ed.get("conditions") and ed["conditions"] != "not_reported_in_source" else ""
        rel_findings.append(f"{sn} --{ed['relation_type']}--> {tn}{cond} ({ed['attribution']}, [{_first_loc(ed)}])")

    summary = f"Anchor(s): {seed_desc}. Verified {max_hops}-hop relations ({len(sub_edges)} total): " + ("; ".join(rel_findings) if rel_findings else "no incident edges found.")

    uncertain: List[str] = []
    for ed in sub_edges:
        if str(ed.get("conditions", "")).lower() in ("", "not_reported_in_source", "not_reported"):
            uncertain.append(f"Edge {ed['edge_id']} ({ed['relation_type']}) has unreported applicability conditions in source text.")
        if ed.get("attribution") in ("cited_prior_work", "hypothesis_or_speculation"):
            uncertain.append(f"Edge {ed['edge_id']} ({ed['relation_type']}) is '{ed['attribution']}' (NOT author direct empirical evidence).")

    return {
        "answer_status": "answered" if sub_edges else "partially_answered",
        "answer_summary": summary,
        "result_subgraph": {
            "node_ids": [n["node_id"] for n in sub_nodes],
            "edge_ids": [e["edge_id"] for e in sub_edges],
            "nodes": [_compact_node(n) for n in sub_nodes],
            "edges": [_compact_edge(e) for e in sub_edges],
        },
        "subgraph_mermaid": _render_subgraph_mermaid(sub_nodes, sub_edges),
        "supporting_evidence": evidence,
        "uncertain_or_unanswerable": uncertain[:12] or ["Unprovided figures/supplementary tables and out-of-scope conditions remain unverified."],
    }


def _run_cross_paper_compare(graph: Dict[str, Any], idx: Dict[str, Any], spec: Dict[str, Any]) -> Dict[str, Any]:
    params = spec.get("parameters") or {}
    req_sources = params.get("source_ids") or [s["source_id"] for s in graph.get("sources", [])]
    topic_filter = normalize_ws(str(params.get("concept") or params.get("topic") or "")).lower()

    shared_concepts = [
        n for n in graph.get("nodes", [])
        if n["node_tier"] == "canonical_concept"
        and len(set(n["source_ids"]) & set(req_sources)) >= 2
        and (not topic_filter or topic_filter in n["canonical_name"].lower() or any(topic_filter in a.lower() for a in n.get("aliases", [])))
    ]

    sub_node_ids: Set[str] = {n["node_id"] for n in shared_concepts}
    sub_edges_map: Dict[str, Dict[str, Any]] = {}
    for cn in shared_concepts:
        for ed in idx["in_adj"].get(cn["node_id"], []) + idx["out_adj"].get(cn["node_id"], []):
            sub_edges_map[ed["edge_id"]] = ed
            sub_node_ids.add(ed["source"])
            sub_node_ids.add(ed["target"])

    for ed in graph.get("edges", []):
        if ed.get("is_cross_paper"):
            sub_edges_map[ed["edge_id"]] = ed
            sub_node_ids.add(ed["source"])
            sub_node_ids.add(ed["target"])

    aligns = graph.get("alignment_decisions", [])
    do_not_merges = [a for a in aligns if str(a.get("decision", "")).startswith("do_not_merge")]
    for a in do_not_merges:
        for nid in (a.get("separate_node_ids") or []):
            if nid in idx["nodes_by_id"]:
                sub_node_ids.add(nid)

    sub_nodes = [idx["nodes_by_id"][nid] for nid in sorted(sub_node_ids) if nid in idx["nodes_by_id"]]
    sub_edges = list(sub_edges_map.values())
    extra_evs = [ev for a in aligns for ev in (a.get("evidence") or []) if isinstance(ev, dict)]
    evidence = _collect_evidence(sub_nodes, sub_edges, extra_evs)

    # Structured side-by-side comparison table per independent source (no pooled numbers!)
    comparison_table: Dict[str, List[Dict[str, Any]]] = {}
    for sid in req_sources:
        insts = [n for n in sub_nodes if n["node_tier"] == "study_instance" and sid in n["source_ids"]]
        comparison_table[sid] = [
            {
                "node_id": n["node_id"],
                "name": n["canonical_name"],
                "entity_type": n["entity_type"],
                "conditions": n.get("conditions", "not_reported_in_source"),
                "numeric_values": n.get("numeric_values", []),
                "locator": _first_loc(n),
            }
            for n in insts
        ]

    # Substantive scientific synthesis naming exact concepts, per-paper instances, conditions & non-merges
    shared_str = ", ".join(f"{n['canonical_name']} (aliases={n.get('aliases', [])})" for n in shared_concepts[:6]) or "none"
    per_paper_parts = []
    for sid, rows in comparison_table.items():
        r_str = "; ".join(
            f"{r['name']} [cond: {r['conditions']}; vals: {r['numeric_values']}; {r['locator']}]"
            for r in rows[:4]
        ) or "no isolated study instances in subgraph"
        per_paper_parts.append(f"{sid}: {r_str}")
    dnm_str = "; ".join(
        f"'{a.get('candidate_a', {}).get('mention')}' ({a.get('candidate_a', {}).get('source_id')}) vs "
        f"'{a.get('candidate_b', {}).get('mention')}' ({a.get('candidate_b', {}).get('source_id')}) [{a['decision']}]"
        for a in do_not_merges[:5]
    ) or "none"

    summary = (
        f"Shared canonical concept(s) across {', '.join(req_sources)}: {shared_str}. "
        f"Isolated paper-scoped instances (conditions/numbers NOT pooled): {' || '.join(per_paper_parts)}. "
        f"Explicit DO_NOT_MERGE boundaries ({len(do_not_merges)}): {dnm_str}."
    )

    uncertain: List[str] = []
    for a in do_not_merges:
        ca, cb = a.get("candidate_a", {}), a.get("candidate_b", {})
        uncertain.append(
            f"DO_NOT_MERGE ({a['decision']}): '{ca.get('mention')}' [{ca.get('source_id')}] vs "
            f"'{cb.get('mention')}' [{cb.get('source_id')}] kept separate — {a.get('basis_and_evidence', '')}"
        )
    if len(req_sources) < 2:
        uncertain.append("Fewer than 2 independent papers present; cross-paper comparison cannot be established.")

    status = "answered" if (len(req_sources) >= 2 and (shared_concepts or do_not_merges)) else "indeterminate_or_not_in_corpus"
    return {
        "answer_status": status,
        "answer_summary": summary,
        "comparison_table": comparison_table,
        "result_subgraph": {
            "node_ids": [n["node_id"] for n in sub_nodes],
            "edge_ids": [e["edge_id"] for e in sub_edges],
            "nodes": [_compact_node(n) for n in sub_nodes],
            "edges": [_compact_edge(e) for e in sub_edges],
        },
        "subgraph_mermaid": _render_subgraph_mermaid(sub_nodes, sub_edges),
        "supporting_evidence": evidence,
        "uncertain_or_unanswerable": uncertain or ["Cross-paper conditions, specimens, and measurements are deliberately isolated."],
    }


def _run_method_metric_result_trace(graph: Dict[str, Any], idx: Dict[str, Any], spec: Dict[str, Any]) -> Dict[str, Any]:
    params = spec.get("parameters") or {}
    source_filter = params.get("source_id")
    start_types = set(params.get("start_types") or ["Method", "Material"])
    end_types = set(params.get("end_types") or ["Metric", "Conclusion"])
    max_hops = int(params.get("max_hops", 3))

    starts = [
        n for n in graph.get("nodes", [])
        if n["entity_type"] in start_types
        and (not source_filter or source_filter in n["source_ids"])
    ]
    chains: List[Dict[str, Any]] = []
    used_nodes: Set[str] = set()
    used_edges: Dict[str, Dict[str, Any]] = {}
    unlinked_starts: List[str] = []

    for st in starts:
        found_for_st = False
        q = deque([(st["node_id"], [st["node_id"]], [])])
        while q:
            curr, npath, epath = q.popleft()
            if len(epath) >= max_hops:
                continue
            for ed in idx["out_adj"].get(curr, []):
                nxt = ed["target"]
                if nxt in npath:
                    continue
                new_npath = npath + [nxt]
                new_epath = epath + [ed]
                nxt_node = idx["nodes_by_id"].get(nxt)
                if nxt_node and nxt_node["entity_type"] in end_types:
                    found_for_st = True
                    chains.append({
                        "node_path": [idx["nodes_by_id"][x]["canonical_name"] for x in new_npath],
                        "node_ids": new_npath,
                        "edge_ids": [x["edge_id"] for x in new_epath],
                        "relations": [x["relation_type"] for x in new_epath],
                        "attributions": [x["attribution"] for x in new_epath],
                        "conditions": [x["conditions"] for x in new_epath],
                        "locators": [_first_loc(x) for x in new_epath],
                    })
                    used_nodes.update(new_npath)
                    for x in new_epath:
                        used_edges[x["edge_id"]] = x
                if len(new_epath) < max_hops:
                    q.append((nxt, new_npath, new_epath))
        if not found_for_st:
            unlinked_starts.append(f"{st['canonical_name']} ({st['node_id']}, sources={st['source_ids']})")

    sub_nodes = [idx["nodes_by_id"][nid] for nid in sorted(used_nodes) if nid in idx["nodes_by_id"]]
    sub_edges = list(used_edges.values())
    evidence = _collect_evidence(sub_nodes, sub_edges)

    chain_strs = []
    for ch in chains[:8]:
        path_txt = " -> ".join(
            f"{ch['node_path'][k]} --[{ch['relations'][k]}]--> {ch['node_path'][k+1]}"
            for k in range(len(ch["relations"]))
        )
        chain_strs.append(f"{path_txt} (attr={ch['attributions'][-1]}; cond={ch['conditions'][-1]}; [{ch['locators'][-1]}])")

    summary = (
        f"Traced {len(chains)} verified directed chain(s) from {sorted(start_types)} to {sorted(end_types)}: "
        + ("; ".join(chain_strs) if chain_strs else "none found.")
    )

    uncertain = [
        f"No verified directed chain (<= {max_hops} hops) from {u} to a Metric/Conclusion node."
        for u in unlinked_starts[:8]
    ]
    return {
        "answer_status": "answered" if chains else "indeterminate_or_not_in_corpus",
        "answer_summary": summary,
        "traced_chains": chains[:25],
        "result_subgraph": {
            "node_ids": [n["node_id"] for n in sub_nodes],
            "edge_ids": [e["edge_id"] for e in sub_edges],
            "nodes": [_compact_node(n) for n in sub_nodes],
            "edges": [_compact_edge(e) for e in sub_edges],
        },
        "subgraph_mermaid": _render_subgraph_mermaid(sub_nodes, sub_edges),
        "supporting_evidence": evidence,
        "uncertain_or_unanswerable": uncertain or ["All matched Method/Material nodes trace cleanly to verified Metric/Conclusion endpoints."],
    }


def _run_path_search(graph: Dict[str, Any], idx: Dict[str, Any], spec: Dict[str, Any]) -> Dict[str, Any]:
    params = spec.get("parameters") or {}
    from_nodes = _match_nodes(graph, query_str=params.get("from_entity"), node_ids=[params["from_node_id"]] if params.get("from_node_id") else None)
    to_nodes = _match_nodes(graph, query_str=params.get("to_entity"), node_ids=[params["to_node_id"]] if params.get("to_node_id") else None)
    max_hops = int(params.get("max_hops", 4))
    directed = bool(params.get("directed", False))

    if not from_nodes or not to_nodes:
        return {
            "answer_status": "indeterminate_or_not_in_corpus",
            "answer_summary": f"Could not resolve both endpoints (matched from={len(from_nodes)}, to={len(to_nodes)}).",
            "result_subgraph": {"node_ids": [], "edge_ids": [], "nodes": [], "edges": []},
            "subgraph_mermaid": _render_subgraph_mermaid([], []),
            "supporting_evidence": [],
            "uncertain_or_unanswerable": [
                f"Endpoint resolution failed for from={params.get('from_entity') or params.get('from_node_id')!r}, "
                f"to={params.get('to_entity') or params.get('to_node_id')!r}."
            ],
        }

    target_ids = {n["node_id"] for n in to_nodes}
    found_paths: List[Tuple[List[str], List[Dict[str, Any]]]] = []
    q = deque((n["node_id"], [n["node_id"]], []) for n in from_nodes)

    while q and len(found_paths) < 10:
        curr, npath, epath = q.popleft()
        if curr in target_ids and epath:
            found_paths.append((npath, epath))
            continue
        if len(epath) >= max_hops:
            continue
        neighbors = list(idx["out_adj"].get(curr, []))
        if not directed:
            neighbors.extend(idx["in_adj"].get(curr, []))
        for ed in neighbors:
            nxt = ed["target"] if ed["source"] == curr else ed["source"]
            if nxt not in npath:
                q.append((nxt, npath + [nxt], epath + [ed]))

    if not found_paths:
        seed_nodes = from_nodes[:3] + to_nodes[:3]
        return {
            "answer_status": "indeterminate_or_not_in_corpus",
            "answer_summary": (
                f"No verified path within {max_hops} hops connects "
                f"'{from_nodes[0]['canonical_name']}' and '{to_nodes[0]['canonical_name']}' in the corpus graph."
            ),
            "result_subgraph": {
                "node_ids": [n["node_id"] for n in seed_nodes],
                "edge_ids": [],
                "nodes": [_compact_node(n) for n in seed_nodes],
                "edges": [],
            },
            "subgraph_mermaid": _render_subgraph_mermaid(seed_nodes, []),
            "supporting_evidence": _collect_evidence(seed_nodes, []),
            "uncertain_or_unanswerable": [
                f"No evidence-supported relation chain connects '{from_nodes[0]['canonical_name']}' and "
                f"'{to_nodes[0]['canonical_name']}' (max_hops={max_hops}, directed={directed}). Do NOT extrapolate a link."
            ],
        }

    used_nids: Set[str] = set()
    used_edges: Dict[str, Dict[str, Any]] = {}
    formatted_paths = []
    path_descs = []
    for npath, epath in found_paths:
        used_nids.update(npath)
        for e in epath:
            used_edges[e["edge_id"]] = e
        names = [idx["nodes_by_id"][x]["canonical_name"] for x in npath]
        rels = [e["relation_type"] for e in epath]
        formatted_paths.append({"node_ids": npath, "node_names": names, "edge_ids": [e["edge_id"] for e in epath], "relations": rels})
        p_txt = names[0] + "".join(f" -[{rels[k]}]- {names[k+1]}" for k in range(len(rels)))
        path_descs.append(p_txt)

    sub_nodes = [idx["nodes_by_id"][nid] for nid in sorted(used_nids)]
    sub_edges = list(used_edges.values())
    return {
        "answer_status": "answered",
        "answer_summary": f"Found {len(found_paths)} verified path(s) (shortest={min(len(p[1]) for p in found_paths)} hops): " + "; ".join(path_descs[:4]),
        "paths": formatted_paths,
        "result_subgraph": {
            "node_ids": [n["node_id"] for n in sub_nodes],
            "edge_ids": [e["edge_id"] for e in sub_edges],
            "nodes": [_compact_node(n) for n in sub_nodes],
            "edges": [_compact_edge(e) for e in sub_edges],
        },
        "subgraph_mermaid": _render_subgraph_mermaid(sub_nodes, sub_edges),
        "supporting_evidence": _collect_evidence(sub_nodes, sub_edges),
        "uncertain_or_unanswerable": [
            "Paths traversing shared canonical_concept bridges indicate conceptual linkage, NOT pooled experimental equivalence."
        ],
    }


def _run_conflict_and_uncertainty_audit(graph: Dict[str, Any], idx: Dict[str, Any], spec: Dict[str, Any]) -> Dict[str, Any]:
    contradict_edges = [e for e in graph.get("edges", []) if e["relation_type"] == "contradicts"]
    author_direct = [e for e in graph.get("edges", []) if e.get("attribution") in ("author_direct_result", "author_methodology")]
    cited_edges = [e for e in graph.get("edges", []) if e.get("attribution") == "cited_prior_work"]
    spec_edges = [e for e in graph.get("edges", []) if e.get("attribution") == "hypothesis_or_speculation"]
    conflicts = graph.get("conflicts", [])
    do_not_merges = [
        a for a in graph.get("alignment_decisions", [])
        if str(a.get("decision", "")).startswith("do_not_merge") or a.get("decision") == "uncertain_insufficient_evidence"
    ]
    unreported = graph.get("unreported_items", [])

    sub_nids: Set[str] = set()
    sub_edges_map: Dict[str, Dict[str, Any]] = {}
    for e in contradict_edges + cited_edges + spec_edges:
        sub_edges_map[e["edge_id"]] = e
        sub_nids.add(e["source"])
        sub_nids.add(e["target"])
    for a in do_not_merges:
        for nid in (a.get("separate_node_ids") or []):
            if nid in idx["nodes_by_id"]:
                sub_nids.add(nid)

    sub_nodes = [idx["nodes_by_id"][nid] for nid in sorted(sub_nids) if nid in idx["nodes_by_id"]]
    sub_edges = list(sub_edges_map.values())
    extra_evs = [
        ev for rec in (conflicts + do_not_merges)
        for ev in (rec.get("evidence") or [])
        if isinstance(ev, dict)
    ]
    evidence = _collect_evidence(sub_nodes, sub_edges, extra_evs)

    conf_str = "; ".join(f"[{c.get('scope', 'unspecified')}] {c.get('summary', '')}" for c in conflicts[:4]) or "none"
    dnm_str = "; ".join(
        f"{a.get('candidate_a', {}).get('mention')} vs {a.get('candidate_b', {}).get('mention')} ({a.get('decision')})"
        for a in do_not_merges[:4]
    ) or "none"
    unrep_str = "; ".join(
        (f"{u.get('item')}: {u.get('reason')}" if isinstance(u, dict) else str(u))
        for u in unreported[:4]
    ) or "none"

    summary = (
        f"Attribution split: {len(author_direct)} author empirical/method edge(s), {len(cited_edges)} cited_prior_work edge(s), "
        f"{len(spec_edges)} speculative/hypothesis edge(s). "
        f"Conflicts ({len(conflicts)}): {conf_str}. "
        f"Non-merge guards ({len(do_not_merges)}): {dnm_str}. "
        f"Unreported items ({len(unreported)}): {unrep_str}."
    )

    uncertain: List[str] = []
    for c in conflicts:
        uncertain.append(f"CONFLICT [{c.get('scope', 'unspecified')}] {c.get('conflict_id')}: {c.get('summary', '')}")
    for u in unreported:
        if isinstance(u, dict):
            uncertain.append(f"UNREPORTED ({u.get('item') or u.get('field') or 'item'}): {u.get('reason') or u.get('detail') or ''}")
        else:
            uncertain.append(f"UNREPORTED: {u}")
    for a in do_not_merges:
        uncertain.append(f"NON-MERGE [{a.get('decision')}]: {a.get('basis_and_evidence', '')}")

    return {
        "answer_status": "answered",
        "answer_summary": summary,
        "attribution_breakdown": {
            "author_empirical_or_method_edges": len(author_direct),
            "cited_prior_work_edges": len(cited_edges),
            "hypothesis_or_speculation_edges": len(spec_edges),
            "contradicts_edges": len(contradict_edges),
        },
        "result_subgraph": {
            "node_ids": [n["node_id"] for n in sub_nodes],
            "edge_ids": [e["edge_id"] for e in sub_edges],
            "nodes": [_compact_node(n) for n in sub_nodes],
            "edges": [_compact_edge(e) for e in sub_edges],
        },
        "subgraph_mermaid": _render_subgraph_mermaid(sub_nodes, sub_edges),
        "supporting_evidence": evidence,
        "uncertain_or_unanswerable": uncertain or ["No contradictions found; unavailable modalities remain unverified."],
    }


def _run_provenance_lookup(graph: Dict[str, Any], idx: Dict[str, Any], spec: Dict[str, Any]) -> Dict[str, Any]:
    params = spec.get("parameters") or {}
    req_sid = params.get("source_id")
    req_pid = params.get("paragraph_id")
    req_nids = set(params.get("node_ids") or [])
    req_eids = set(params.get("edge_ids") or [])

    matched_nodes = [
        n for n in graph.get("nodes", [])
        if (not req_nids or n["node_id"] in req_nids)
        and (
            not (req_sid or req_pid)
            or any(
                (not req_sid or ev.get("source_id") == req_sid)
                and (not req_pid or ev.get("paragraph_id") == req_pid)
                for ev in n.get("evidence") or []
            )
        )
    ]
    matched_edges = [
        e for e in graph.get("edges", [])
        if (not req_eids or e["edge_id"] in req_eids)
        and (
            not (req_sid or req_pid)
            or any(
                (not req_sid or ev.get("source_id") == req_sid)
                and (not req_pid or ev.get("paragraph_id") == req_pid)
                for ev in e.get("evidence") or []
            )
        )
    ]

    evidence = _collect_evidence(matched_nodes, matched_edges)
    node_names = ", ".join(n["canonical_name"] for n in matched_nodes[:6]) or "none"
    return {
        "answer_status": "answered" if (matched_nodes or matched_edges) else "indeterminate_or_not_in_corpus",
        "answer_summary": (
            f"Provenance filter {params} matched {len(matched_nodes)} node(s) ({node_names}) and "
            f"{len(matched_edges)} edge(s) backed by {len(evidence)} verified verbatim locator(s)."
        ),
        "result_subgraph": {
            "node_ids": [n["node_id"] for n in matched_nodes],
            "edge_ids": [e["edge_id"] for e in matched_edges],
            "nodes": [_compact_node(n) for n in matched_nodes],
            "edges": [_compact_edge(e) for e in matched_edges],
        },
        "subgraph_mermaid": _render_subgraph_mermaid(matched_nodes, matched_edges),
        "supporting_evidence": evidence,
        "uncertain_or_unanswerable": [] if (matched_nodes or matched_edges) else [f"No graph facts bound to provenance filter {params}."],
    }


def _run_negative_or_gap_query(graph: Dict[str, Any], idx: Dict[str, Any], spec: Dict[str, Any]) -> Dict[str, Any]:
    params = spec.get("parameters") or {}
    rel_type = params.get("relation_type")
    from_nodes = _match_nodes(graph, query_str=params.get("from_entity")) if params.get("from_entity") else []
    to_nodes = _match_nodes(graph, query_str=params.get("to_entity")) if params.get("to_entity") else []

    from_ids = {n["node_id"] for n in from_nodes}
    to_ids = {n["node_id"] for n in to_nodes}

    direct_hits = [
        e for e in graph.get("edges", [])
        if (not rel_type or e["relation_type"] == rel_type)
        and (not from_ids or e["source"] in from_ids)
        and (not to_ids or e["target"] in to_ids)
    ]

    if direct_hits:
        nids = {e["source"] for e in direct_hits} | {e["target"] for e in direct_hits}
        sub_nodes = [idx["nodes_by_id"][nid] for nid in sorted(nids)]
        return {
            "answer_status": "answered",
            "answer_summary": f"Found {len(direct_hits)} direct verified edge(s) matching the tested relation.",
            "result_subgraph": {
                "node_ids": [n["node_id"] for n in sub_nodes],
                "edge_ids": [e["edge_id"] for e in direct_hits],
                "nodes": [_compact_node(n) for n in sub_nodes],
                "edges": [_compact_edge(e) for e in direct_hits],
            },
            "subgraph_mermaid": _render_subgraph_mermaid(sub_nodes, direct_hits),
            "supporting_evidence": _collect_evidence(sub_nodes, direct_hits),
            "uncertain_or_unanswerable": ["Direct link exists; verify applicability conditions before generalizing."],
        }

    seed_nodes = (from_nodes[:3] + to_nodes[:3])
    cond_diff = "; ".join(f"{n['canonical_name']} [cond: {n.get('conditions')}, source={n['source_ids']}]" for n in seed_nodes[:2])
    return {
        "answer_status": "indeterminate_or_not_in_corpus",
        "answer_summary": (
            f"Verified epistemic gap: NO direct evidence-supported '{rel_type or 'any'}' relation links "
            f"'{params.get('from_entity')}' and '{params.get('to_entity')}'. "
            f"Observed separate contexts: {cond_diff or 'endpoints absent'}. Refusing to fabricate or pool cross-paper claims."
        ),
        "result_subgraph": {
            "node_ids": [n["node_id"] for n in seed_nodes],
            "edge_ids": [],
            "nodes": [_compact_node(n) for n in seed_nodes],
            "edges": [],
        },
        "subgraph_mermaid": _render_subgraph_mermaid(seed_nodes, []),
        "supporting_evidence": _collect_evidence(seed_nodes, []),
        "uncertain_or_unanswerable": [
            f"Relation ({params.get('from_entity')}) -[{rel_type or 'any'}]-> ({params.get('to_entity')}) "
            "is NOT directly supported by the supplied papers; different experimental conditions/samples cannot be pooled."
        ],
    }


QUERY_HANDLERS = {
    "entity_subgraph": _run_entity_subgraph,
    "cross_paper_compare": _run_cross_paper_compare,
    "method_metric_result_trace": _run_method_metric_result_trace,
    "path_search": _run_path_search,
    "conflict_and_uncertainty_audit": _run_conflict_and_uncertainty_audit,
    "provenance_lookup": _run_provenance_lookup,
    "negative_or_gap_query": _run_negative_or_gap_query,
}


def execute_queries(graph: Dict[str, Any], query_specs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    idx = _index_graph(graph)
    results: List[Dict[str, Any]] = []
    for i, spec in enumerate(query_specs, start=1):
        qid = str(spec.get("query_id") or f"Q{i}")
        qtype = str(spec.get("query_type") or "entity_subgraph").strip()
        question = str(spec.get("question") or f"Graph query {qid} ({qtype})")
        handler = QUERY_HANDLERS.get(qtype)
        if handler is None:
            res = {
                "answer_status": "indeterminate_or_not_in_corpus",
                "answer_summary": f"Unsupported query_type '{qtype}'. Supported: {sorted(QUERY_HANDLERS.keys())}.",
                "result_subgraph": {"node_ids": [], "edge_ids": [], "nodes": [], "edges": []},
                "subgraph_mermaid": _render_subgraph_mermaid([], []),
                "supporting_evidence": [],
                "uncertain_or_unanswerable": [f"Unknown query_type '{qtype}'."],
            }
        else:
            res = handler(graph, idx, spec)

        # Preserve optional agent_synthesis alongside deterministic graph-derived answer_summary
        out_item = {
            "query_id": qid,
            "question": question,
            "query_type": qtype,
            "parameters": spec.get("parameters") or {},
            "executed_by": "scripts/kg_query.py",
            **res,
        }
        if spec.get("agent_synthesis"):
            out_item["agent_synthesis"] = normalize_ws(str(spec["agent_synthesis"]))
        results.append(out_item)
    return results


def auto_generate_default_queries(graph: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Synthesize 5 domain-grounded default queries directly from the verified graph."""
    queries: List[Dict[str, Any]] = []
    sources = [s["source_id"] for s in graph.get("sources", [])]

    # Q1: Cross-paper alignment vs isolated study instances
    if len(sources) >= 2:
        queries.append({
            "query_id": "Q1",
            "question": f"Which canonical concepts are shared across {', '.join(sources)}, and which study instances, conditions, or homonyms must remain separated?",
            "query_type": "cross_paper_compare",
            "parameters": {"source_ids": sources},
        })
    else:
        top_node = graph["nodes"][0]["canonical_name"] if graph.get("nodes") else ""
        queries.append({
            "query_id": "Q1",
            "question": f"What is the evidence-bound neighborhood subgraph around '{top_node}'?",
            "query_type": "entity_subgraph",
            "parameters": {"entity": top_node, "hops": 2},
        })

    # Q2: Method/Material -> Metric/Conclusion quantitative chain trace
    queries.append({
        "query_id": "Q2",
        "question": "What verified directed chains connect Methods/Materials to Metrics and Conclusions, under what applicability conditions and attribution?",
        "query_type": "method_metric_result_trace",
        "parameters": {"start_types": ["Method", "Material"], "end_types": ["Metric", "Conclusion"], "max_hops": 3},
    })

    # Q3: Top shared canonical concept (or highest-degree node) ego subgraph
    concepts = [n for n in graph.get("nodes", []) if n["node_tier"] == "canonical_concept"]
    anchor = concepts[0]["canonical_name"] if concepts else (graph["nodes"][0]["canonical_name"] if graph.get("nodes") else "")
    if anchor:
        queries.append({
            "query_id": "Q3",
            "question": f"What is the 2-hop verified evidence subgraph surrounding '{anchor}' across the corpus?",
            "query_type": "entity_subgraph",
            "parameters": {"entity": anchor, "hops": 2},
        })

    # Q4: Conflict, attribution hygiene, non-merge & unreported uncertainty audit
    queries.append({
        "query_id": "Q4",
        "question": "Which relations are author direct empirical results vs. cited/speculative claims, and what intra-/cross-paper conflicts, non-merges, and unreported items exist?",
        "query_type": "conflict_and_uncertainty_audit",
        "parameters": {},
    })

    # Q5: Negative / cross-paper head-to-head gap verification
    if len(sources) >= 2:
        p1_inst = [n for n in graph.get("nodes", []) if n["node_tier"] == "study_instance" and sources[0] in n["source_ids"]]
        p2_inst = [n for n in graph.get("nodes", []) if n["node_tier"] == "study_instance" and sources[1] in n["source_ids"]]
        if p1_inst and p2_inst:
            queries.append({
                "query_id": "Q5",
                "question": f"Is there direct head-to-head empirical evidence that '{p1_inst[0]['canonical_name']}' outperforms '{p2_inst[0]['canonical_name']}' under identical experimental conditions?",
                "query_type": "negative_or_gap_query",
                "parameters": {
                    "from_entity": p1_inst[0]["canonical_name"],
                    "to_entity": p2_inst[0]["canonical_name"],
                    "relation_type": "outperforms",
                },
            })

    return queries
