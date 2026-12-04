#!/usr/bin/env python3
"""
miner.py — Deterministic Pre-Extraction Scientific Signal Miner (Pure Python Stdlib).

Automatically mines multi-paper corpora BEFORE the LLM Agent begins extraction, giving
massive quality, efficiency, and innovation gains over an unassisted Base Agent:
1. Acronym <-> Full-Name extraction per paper, automatically detecting:
   - Cross-paper synonym/canonical merge candidates (same acronym, matching expansion)
   - Cross-paper HOMONYM alerts (same acronym, DIFFERENT expansions across papers!)
2. JATS XML linearized formula / subscript / superscript diff table.
3. Quantitative measurements & units inventory + intra-paper discrepancy radar
   (flags when Abstract vs Results/Table report differing numbers for the same unit/context).
4. Attribution & epistemic stance pre-tagger (cited_prior_work vs hypothesis_or_speculation
   vs author_empirical sentences).
5. Cross-paper shared scientific term & chemical formula overlap radar.
6. Unreported / missing external reference detector (Supplementary, Fig. S, data not shown,
   unrendered Figure N mentions) with exact (source_id, paragraph_id, quote).
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, Dict, List, Set, Tuple

from corpus_loader import normalize_ws

# Patterns
ACRONYM_DEF_RE = re.compile(
    r"([A-Za-z][A-Za-z0-9\-\s/]{3,65}?)\s*\(\s*([A-Z][A-Za-z0-9\-]{1,12})\s*\)"
)
REVERSE_ACR_RE = re.compile(
    r"\b([A-Z][A-Z0-9\-]{1,10})\s*\(\s*([A-Za-z][A-Za-z0-9\-\s/]{4,60}?)\s*\)"
)
CHEM_FORMULA_RE = re.compile(r"\b(?:[A-Z][a-z]?\d*){2,}\b")
QUANT_UNIT_RE = re.compile(
    r"(?<![A-Za-z0-9_])([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*"
    r"(%|°C|℃|K|mS\s*cm-?1|S\s*cm-?1|mA\s*cm-?2|mV|V|eV|meV|nm|µm|μm|mm|cm|mg|g|kg|mol|mM|µM|μM|M|Pa|kPa|MPa|GPa|atm|bar|Hz|kHz|MHz|GHz|s|ms|min|h|hr|hours|days|wt%|at%|ppm|ppb|mAh\s*g-?1|W\s*kg-?1|m2\s*g-?1|C|F|J|kJ|kcal|AU|a\.u\.)\b"
)
UNREPORTED_CUE_RE = re.compile(
    r"\b(supplementary\s+(?:material|information|figure|fig\.?|table|data|file|note|section)s?|"
    r"supporting\s+information|fig(?:ure)?\.?\s*s\d+|table\s*s\d+|appendix\s*[a-z0-9]*|"
    r"data\s+not\s+shown|not\s+reported|not\s+measured|not\s+tested|not\s+available|"
    r"available\s+upon\s+request|beyond\s+the\s+scope)\b",
    re.IGNORECASE,
)
CITATION_CUE_RE = re.compile(
    r"(\b[A-Z][a-z]+\s+et\s+al\.|\bprior\s+work\b|\bprevious(?:ly)?\s+(?:reported|shown|demonstrated|studies)\b|"
    r"\baccording\s+to\b|\[\d+(?:[,\-–]\s*\d+)*\]|\(\s*[A-Z][a-z]+(?:\s+et\s+al\.)?,?\s*(?:19|20)\d{2}[a-z]?\s*\))",
    re.IGNORECASE,
)
SPECULATION_CUE_RE = re.compile(
    r"\b(hypothesize|hypothesis|may\s+(?:be|have|suppress|cause|improve|reduce|lead|indicate)|"
    r"might\s+(?:be|have|cause|improve)|could\s+(?:be|potentially|explain)|"
    r"suggests?\s+that|speculate|plausible|likely\s+(?:due|to)|potentially|future\s+work)\b",
    re.IGNORECASE,
)
EMPIRICAL_CUE_RE = re.compile(
    r"\b(we\s+(?:synthesized|measured|observed|evaluated|tested|trained|found|demonstrated|achieved|prepared|characterized)|"
    r"our\s+(?:results|experiments|measurements|model|method|study)|achieved|yielded|exhibited|showed\s+an?|confirmed)\b",
    re.IGNORECASE,
)

STOP_TERMS: Set[str] = {
    "the", "and", "for", "with", "that", "this", "from", "were", "was", "are", "have", "has",
    "been", "their", "which", "using", "used", "based", "between", "after", "before", "under",
    "table", "figure", "fig", "section", "paper", "study", "work", "results", "result",
    "method", "methods", "model", "models", "data", "analysis", "abstract", "introduction",
    "conclusion", "discussion", "however", "therefore", "although", "whereas", "while",
    "high", "low", "higher", "lower", "significant", "different", "similar", "total", "mean",
    "both", "also", "these", "those", "such", "more", "most", "other", "than", "into", "over",
}

GENERIC_ACRONYM_SKIP: Set[str] = {"FIG", "TAB", "EQ", "REF", "SEC", "ET", "AL", "USA", "UK", "EU", "SI"}


def _split_sentences(text: str) -> List[str]:
    if not text:
        return []
    parts = re.split(r"(?<=[.!?。！？])\s+(?=[A-Z0-9\u4e00-\u9fff])", text)
    return [normalize_ws(s) for s in parts if len(normalize_ws(s)) >= 12]


def _clean_expansion(raw: str, acronym: str) -> str:
    """Trim leading prepositions/clauses from a matched acronym expansion."""
    words = [w for w in re.split(r"\s+", raw.strip()) if w]
    acr_letters = [c.lower() for c in acronym if c.isalpha()]
    if not words:
        return ""
    # Try to align right-most window matching the first letter of the acronym
    if acr_letters:
        first_c = acr_letters[0]
        # Prefer shortest reasonable window starting with first_c whose length >= len(acr_letters) - 1
        max_w = min(len(words), max(len(acr_letters) + 3, 5))
        for start in range(len(words) - 1, max(-1, len(words) - max_w - 1), -1):
            w0 = re.sub(r"^[^A-Za-z]+", "", words[start]).lower()
            if w0.startswith(first_c) and (len(words) - start) >= max(1, len(acr_letters) - 1):
                cand = " ".join(words[start:])
                return re.sub(r"^[,;:\s]+|[,;:\s]+$", "", cand)
    # Fallback: take last min(len(acr)+2, 5) words
    tail = words[-min(len(words), max(len(acr_letters) + 1, 3)):]
    return re.sub(r"^[,;:\s]+|[,;:\s]+$", "", " ".join(tail))


def _norm_expansion(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def mine_corpus_signals(corpus_index: Dict[str, Any]) -> Dict[str, Any]:
    """Run all 6 deterministic miners over corpus_index."""
    sources = corpus_index.get("sources", [])
    paras_by_src = corpus_index.get("paragraphs_by_source", {})

    # 1. Acronym mining per source
    acronyms_by_src: Dict[str, Dict[str, List[Dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    # 2. XML formula / script diffs
    xml_formula_diffs: List[Dict[str, Any]] = []
    # 3. Quantitative measurements
    measurements: List[Dict[str, Any]] = []
    # 4. Attribution / stance highlights
    cited_sentences: List[Dict[str, Any]] = []
    speculative_sentences: List[Dict[str, Any]] = []
    # 5. Terms & chemical formulas per source
    terms_by_src: Dict[str, Dict[str, List[Tuple[str, str]]]] = defaultdict(lambda: defaultdict(list))
    # 6. Unreported / external SI references
    unreported_cues: List[Dict[str, Any]] = []

    for src in sources:
        sid = src["source_id"]
        pmap = paras_by_src.get(sid, {})
        for pid, p in pmap.items():
            text = (p.get("text", "") or "")[:12000]
            sec = p.get("section", "body")

            # 1a. Acronyms: Full Name (ACR)
            for m in ACRONYM_DEF_RE.finditer(text):
                acr = m.group(2).strip()
                if acr.upper() in GENERIC_ACRONYM_SKIP or acr.isdigit() or len(acr) < 2:
                    continue
                exp = _clean_expansion(m.group(1), acr)
                if len(exp) >= 4 and exp.lower() != acr.lower():
                    acronyms_by_src[sid][acr].append({
                        "expansion": exp,
                        "source_id": sid,
                        "paragraph_id": pid,
                        "section": sec,
                        "quote": normalize_ws(m.group(0))[-120:],
                    })
            for m in REVERSE_ACR_RE.finditer(text):
                acr = m.group(1).strip()
                exp = normalize_ws(m.group(2))
                if acr.upper() in GENERIC_ACRONYM_SKIP or len(exp) < 4:
                    continue
                if acr not in acronyms_by_src[sid]:
                    acronyms_by_src[sid][acr].append({
                        "expansion": exp,
                        "source_id": sid,
                        "paragraph_id": pid,
                        "section": sec,
                        "quote": normalize_ws(m.group(0))[:120],
                    })

            # 2. XML linearized formula diffs
            xml_rich = p.get("xml_rich_text", "")
            if xml_rich and p.get("has_formula_or_script") and normalize_ws(xml_rich) != normalize_ws(text):
                xml_formula_diffs.append({
                    "source_id": sid,
                    "paragraph_id": pid,
                    "section": sec,
                    "plain_text_excerpt": text[:280],
                    "xml_structured_excerpt": xml_rich[:320],
                    "note": "Inline formula/subscript/superscript linearized in plain text; verify numbers/units against XML.",
                })

            # 3. Quantitative measurements + units
            for sent in _split_sentences(text):
                for qm in QUANT_UNIT_RE.finditer(sent):
                    val_str = qm.group(1)
                    unit_str = normalize_ws(qm.group(2))
                    measurements.append({
                        "source_id": sid,
                        "paragraph_id": pid,
                        "section": sec,
                        "value": val_str,
                        "unit": unit_str,
                        "quote": sent[:220],
                    })

                # 4. Attribution / epistemic stance classification
                has_cit = bool(CITATION_CUE_RE.search(sent))
                has_spec = bool(SPECULATION_CUE_RE.search(sent))
                has_emp = bool(EMPIRICAL_CUE_RE.search(sent))
                if has_cit:
                    cited_sentences.append({
                        "source_id": sid,
                        "paragraph_id": pid,
                        "section": sec,
                        "quote": sent[:220],
                        "also_has_author_cue": has_emp,
                    })
                if has_spec:
                    speculative_sentences.append({
                        "source_id": sid,
                        "paragraph_id": pid,
                        "section": sec,
                        "quote": sent[:220],
                    })

                # 6. Unreported / missing external refs
                um = UNREPORTED_CUE_RE.search(sent)
                if um:
                    unreported_cues.append({
                        "source_id": sid,
                        "paragraph_id": pid,
                        "section": sec,
                        "cue": um.group(0),
                        "quote": sent[:220],
                    })

            # 5. Surface scientific terms (chemical formulas, acronyms, named labels like Sample S1)
            for fm in CHEM_FORMULA_RE.finditer(text):
                tok = fm.group(0)
                if any(c.isdigit() for c in tok) and len(tok) >= 3:
                    terms_by_src[sid][tok].append((pid, text[max(0, fm.start() - 25):min(len(text), fm.end() + 35)]))
            for nm in re.finditer(r"\b(?:Sample|Catalyst|Model|Cohort|Group|Specimen|Device|Dataset|Method|Alloy|Compound)\s+[A-Za-z0-9\-]{1,12}\b", text):
                tok = normalize_ws(nm.group(0))
                terms_by_src[sid][tok].append((pid, text[max(0, nm.start() - 20):min(len(text), nm.end() + 40)]))
            for am in re.finditer(r"\b[A-Z]{2,8}(?:-\d+)?\b", text):
                tok = am.group(0)
                if tok not in GENERIC_ACRONYM_SKIP:
                    terms_by_src[sid][tok].append((pid, text[max(0, am.start() - 20):min(len(text), am.end() + 40)]))

    # Cross-paper acronym comparison -> Synonym merge candidates vs HOMONYM alerts!
    homonym_alerts: List[Dict[str, Any]] = []
    canonical_merge_candidates: List[Dict[str, Any]] = []
    src_ids = [s["source_id"] for s in sources]

    if len(src_ids) >= 2:
        all_acrs: Set[str] = set()
        for sid in src_ids:
            all_acrs.update(acronyms_by_src[sid].keys())
            for tok in terms_by_src[sid].keys():
                if tok.isupper() and 2 <= len(tok) <= 8:
                    all_acrs.add(tok)

        for acr in sorted(all_acrs):
            present_in = [sid for sid in src_ids if acr in acronyms_by_src[sid] or acr in terms_by_src[sid]]
            if len(present_in) < 2:
                continue
            s1, s2 = present_in[0], present_in[1]
            e1_list = acronyms_by_src[s1].get(acr, [])
            e2_list = acronyms_by_src[s2].get(acr, [])
            if e1_list and e2_list:
                exp1 = e1_list[0]["expansion"]
                exp2 = e2_list[0]["expansion"]
                toks1 = set(_norm_expansion(exp1).split()) - STOP_TERMS
                toks2 = set(_norm_expansion(exp2).split()) - STOP_TERMS
                overlap = (len(toks1 & toks2) / max(1, len(toks1 | toks2))) if (toks1 and toks2) else 0.0
                if overlap >= 0.45:
                    canonical_merge_candidates.append({
                        "term": acr,
                        "source_a": {"source_id": s1, "expansion": exp1, "paragraph_id": e1_list[0]["paragraph_id"], "quote": e1_list[0]["quote"]},
                        "source_b": {"source_id": s2, "expansion": exp2, "paragraph_id": e2_list[0]["paragraph_id"], "quote": e2_list[0]["quote"]},
                        "suggested_decision": "merge_as_canonical_concept",
                        "reason": f"Matching acronym '{acr}' with compatible expansion across independent papers (token overlap={overlap:.2f}).",
                    })
                else:
                    homonym_alerts.append({
                        "term": acr,
                        "source_a": {"source_id": s1, "expansion": exp1, "paragraph_id": e1_list[0]["paragraph_id"], "quote": e1_list[0]["quote"]},
                        "source_b": {"source_id": s2, "expansion": exp2, "paragraph_id": e2_list[0]["paragraph_id"], "quote": e2_list[0]["quote"]},
                        "suggested_decision": "do_not_merge_homonym",
                        "reason": f"HOMONYM COLLISION: '{acr}' expands to '{exp1}' in {s1} vs '{exp2}' in {s2}!",
                    })
            elif e1_list or e2_list:
                defined_in = s1 if e1_list else s2
                bare_in = s2 if e1_list else s1
                def_item = (e1_list or e2_list)[0]
                bare_hits = terms_by_src[bare_in].get(acr, [])
                if bare_hits:
                    canonical_merge_candidates.append({
                        "term": acr,
                        "source_a": {"source_id": defined_in, "expansion": def_item["expansion"], "paragraph_id": def_item["paragraph_id"], "quote": def_item["quote"]},
                        "source_b": {"source_id": bare_in, "expansion": f"(bare acronym {acr})", "paragraph_id": bare_hits[0][0], "quote": normalize_ws(bare_hits[0][1])},
                        "suggested_decision": "verify_merge_or_homonym",
                        "reason": f"Defined as '{def_item['expansion']}' in {defined_in} and used as bare '{acr}' in {bare_in}; verify same concept before merging.",
                    })

        # Shared instance/sample/chemical-formula surface radar
        shared_surface_alerts: List[Dict[str, Any]] = []
        all_surf = set()
        for sid in src_ids:
            all_surf.update(terms_by_src[sid].keys())
        seen_acrs = {x["term"] for x in homonym_alerts + canonical_merge_candidates}
        for tok in sorted(all_surf):
            if tok in seen_acrs:
                continue
            present = [sid for sid in src_ids if tok in terms_by_src[sid]]
            if len(present) >= 2:
                is_sample_lbl = bool(re.match(r"^(?:Sample|Catalyst|Model|Cohort|Group|Specimen|Device|Alloy)\s+", tok))
                shared_surface_alerts.append({
                    "term": tok,
                    "sources": [
                        {"source_id": sid, "paragraph_id": terms_by_src[sid][tok][0][0], "excerpt": normalize_ws(terms_by_src[sid][tok][0][1])}
                        for sid in present[:3]
                    ],
                    "suggested_decision": "do_not_merge_distinct_instance" if is_sample_lbl else "adjudicate_concept_vs_instance",
                    "warning": (
                        "Generic specimen/model label shared across papers — almost certainly DISTINCT physical instances (DO NOT MERGE)!"
                        if is_sample_lbl else
                        "Shared term/formula across papers — merge abstract concept only if justified; keep paper-specific samples/conditions separate."
                    ),
                })
    else:
        shared_surface_alerts = []

    # Intra-paper numerical discrepancy radar (same source, same unit, differing values in Abstract vs Results/Table)
    intra_paper_numeric_alerts: List[Dict[str, Any]] = []
    by_src_unit: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
    for m in measurements:
        u_key = re.sub(r"\s+", "", m["unit"].lower())
        by_src_unit[(m["source_id"], u_key)].append(m)

    for (sid, u_key), items in by_src_unit.items():
        abs_items = [x for x in items if "abstract" in x["section"].lower()]
        body_items = [x for x in items if "abstract" not in x["section"].lower()]
        if not abs_items or not body_items:
            continue
        for ai in abs_items:
            for bi in body_items:
                try:
                    va, vb = float(ai["value"]), float(bi["value"])
                except ValueError:
                    continue
                if va != vb and max(abs(va), abs(vb)) > 0:
                    rel_diff = abs(va - vb) / max(abs(va), abs(vb))
                    if 0.005 <= rel_diff <= 0.25:
                        intra_paper_numeric_alerts.append({
                            "source_id": sid,
                            "unit": ai["unit"],
                            "abstract_value": ai["value"],
                            "abstract_paragraph_id": ai["paragraph_id"],
                            "body_value": bi["value"],
                            "body_paragraph_id": bi["paragraph_id"],
                            "body_section": bi["section"],
                            "relative_diff_pct": round(rel_diff * 100, 2),
                            "abstract_quote": ai["quote"],
                            "body_quote": bi["quote"],
                            "note": "Close but non-identical numbers with same unit in Abstract vs Body/Results — inspect for intra-paper discrepancy!",
                        })

    return {
        "schema_version": "litkg-mined-signals/v1",
        "case_id": corpus_index.get("case_id", "unknown"),
        "summary_counts": {
            "homonym_alerts": len(homonym_alerts),
            "canonical_merge_candidates": len(canonical_merge_candidates),
            "shared_surface_alerts": len(shared_surface_alerts),
            "xml_formula_diffs": len(xml_formula_diffs),
            "measurements_extracted": len(measurements),
            "intra_paper_numeric_alerts": len(intra_paper_numeric_alerts),
            "cited_prior_work_sentences": len(cited_sentences),
            "speculative_sentences": len(speculative_sentences),
            "unreported_external_cues": len(unreported_cues),
        },
        "homonym_alerts": homonym_alerts,
        "canonical_merge_candidates": canonical_merge_candidates,
        "shared_surface_alerts": shared_surface_alerts[:30],
        "xml_formula_diffs": xml_formula_diffs[:30],
        "intra_paper_numeric_alerts": intra_paper_numeric_alerts[:20],
        "cited_prior_work_sentences": cited_sentences[:40],
        "speculative_sentences": speculative_sentences[:40],
        "unreported_external_cues": unreported_cues[:40],
        "measurements_sample": measurements[:80],
    }


def render_mined_brief(signals: Dict[str, Any]) -> str:
    """Render a compact, ultra-high-signal Markdown cheat-sheet for the LLM Agent."""
    sc = signals["summary_counts"]
    lines: List[str] = [
        f"# Pre-Mined Scientific Signals — Case `{signals.get('case_id')}`",
        "",
        f"> Auto-mined deterministically from raw corpus files: "
        f"**{sc['homonym_alerts']}** homonym alert(s), "
        f"**{sc['canonical_merge_candidates']}** merge candidate(s), "
        f"**{sc['shared_surface_alerts']}** shared surface alert(s), "
        f"**{sc['xml_formula_diffs']}** XML formula diff(s), "
        f"**{sc['intra_paper_numeric_alerts']}** intra-paper numeric alert(s), "
        f"**{sc['cited_prior_work_sentences']}** citation sentence(s), "
        f"**{sc['speculative_sentences']}** hedging/speculation sentence(s), "
        f"**{sc['unreported_external_cues']}** unreported/SI cue(s).",
        "",
    ]

    if signals["homonym_alerts"]:
        lines.append("## 1. Cross-Paper HOMONYM Alerts (MUST Record as `do_not_merge_homonym`!)")
        for h in signals["homonym_alerts"]:
            lines.append(
                f"- **`{h['term']}`**: `{h['source_a']['source_id']}:{h['source_a']['paragraph_id']}` = *{h['source_a']['expansion']}* "
                f"VS `{h['source_b']['source_id']}:{h['source_b']['paragraph_id']}` = *{h['source_b']['expansion']}*"
            )
        lines.append("")

    if signals["canonical_merge_candidates"]:
        lines.append("## 2. Cross-Paper Canonical Merge Candidates (Verify & Record in `alignment_decisions`)")
        for c in signals["canonical_merge_candidates"]:
            lines.append(
                f"- **`{c['term']}`** ({c['suggested_decision']}): "
                f"`{c['source_a']['source_id']}:{c['source_a']['paragraph_id']}` ({c['source_a']['expansion']}) <-> "
                f"`{c['source_b']['source_id']}:{c['source_b']['paragraph_id']}` ({c['source_b']['expansion']})"
            )
        lines.append("")

    if signals["shared_surface_alerts"]:
        lines.append("## 3. Shared Surface Terms / Sample Labels (Watch for `do_not_merge_distinct_instance`!)")
        for s in signals["shared_surface_alerts"][:15]:
            locs = ", ".join(f"{x['source_id']}:{x['paragraph_id']}" for x in s["sources"])
            lines.append(f"- **`{s['term']}`** [{locs}] -> `{s['suggested_decision']}`: {s['warning']}")
        lines.append("")

    if signals["xml_formula_diffs"]:
        lines.append("## 4. JATS XML Formula / Subscript / Superscript Verification Table")
        for x in signals["xml_formula_diffs"][:15]:
            lines.append(f"- **`{x['source_id']}:{x['paragraph_id']}`** ({x['section']}):")
            lines.append(f"  - Plain: `{x['plain_text_excerpt'][:180]}`")
            lines.append(f"  - XML  : `{x['xml_structured_excerpt'][:200]}`")
        lines.append("")

    if signals["intra_paper_numeric_alerts"]:
        lines.append("## 5. Potential Intra-Paper Numerical Discrepancies (Verify for `conflicts[]`!)")
        for a in signals["intra_paper_numeric_alerts"][:10]:
            lines.append(
                f"- **`{a['source_id']}`** ({a['unit']}): Abstract `{a['abstract_paragraph_id']}` = `{a['abstract_value']}` "
                f"vs {a['body_section']} `{a['body_paragraph_id']}` = `{a['body_value']}` (diff {a['relative_diff_pct']}%)"
            )
        lines.append("")

    if signals["cited_prior_work_sentences"] or signals["speculative_sentences"]:
        lines.append("## 6. Attribution Hygiene Cues (DO NOT Label `direct_empirical`!)")
        for c in signals["cited_prior_work_sentences"][:10]:
            lines.append(f"- [CITED `{c['source_id']}:{c['paragraph_id']}`] {c['quote']}")
        for sp in signals["speculative_sentences"][:10]:
            lines.append(f"- [SPECULATIVE `{sp['source_id']}:{sp['paragraph_id']}`] {sp['quote']}")
        lines.append("")

    if signals["unreported_external_cues"]:
        lines.append("## 7. Unreported / Missing External Reference Cues (Record in `unreported_items[]`)")
        for u in signals["unreported_external_cues"][:15]:
            lines.append(f"- [`{u['source_id']}:{u['paragraph_id']}` | cue=`{u['cue']}`] {u['quote']}")
        lines.append("")

    return "\n".join(lines)
