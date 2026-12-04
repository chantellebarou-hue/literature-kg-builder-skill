#!/usr/bin/env python3
"""
corpus_loader.py (v2.0) — Deterministic Multi-Format Scientific Corpus Inspector & Indexer.

Zero external dependencies (Python 3.9+ stdlib only; optional pymupdf/pdftotext for PDFs).

Key guarantees:
1. Never assumes content from top-level domain labels; reads actual input files.
2. Strictly isolates paper-level metadata (root DOI/title/authors belong to primary paper,
   never blindly copied onto secondary papers).
3. Cross-links aggregated `material.json` indices onto `primary-material.json` /
   `secondary-material.json` so organizer-canonical `source_id` and JATS `paragraph_id`
   identifiers are 100% preserved.
4. Deduplicates multiple file formats of the SAME paper (e.g. JSON + Markdown + JATS XML)
   under one canonical_source_id so format mirrors are never counted as cross-paper evidence.
5. Extracts paragraphs, abstracts, sections, tables, and figure captions across diverse
   JSON/JATS-XML/PDF/Markdown schemas while preserving raw XML formulas (`sub`/`sup`/`tex-math`).
6. Enforces strict locator honesty: distinguishes JATS paragraph_id, genuine PDF page, and
   section/line locators; never fabricates PDF page numbers when no real PDF exists.
7. Deeply parses `output_contract` (including JSON Schema, nested fields, and explicit
   filenames mentioned in `task.md`).
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Text normalization & fingerprinting helpers
# ---------------------------------------------------------------------------

def normalize_ws(text: str) -> str:
    """Collapse whitespace and normalize Unicode NFKC for matching."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\u00a0", " ").replace("\u200b", "").replace("\ufeff", "")
    return re.sub(r"\s+", " ", text).strip()


def normalize_doi(doi: Optional[str]) -> str:
    if not doi or not isinstance(doi, str):
        return ""
    d = doi.strip().lower()
    d = re.sub(r"^https?://(dx\.)?doi\.org/", "", d)
    d = re.sub(r"^doi:\s*", "", d)
    return d.strip().rstrip(".")


def normalize_title(title: Optional[str]) -> str:
    if not title or not isinstance(title, str):
        return ""
    t = unicodedata.normalize("NFKC", title).lower()
    t = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def text_shingles(text: str, k: int = 5) -> set:
    tokens = re.findall(r"[a-z0-9\u4e00-\u9fff]+", normalize_ws(text).lower())
    if len(tokens) < k:
        return set(tokens)
    return {" ".join(tokens[i:i + k]) for i in range(0, min(len(tokens) - k + 1, 1000))}


def jaccard_similarity(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


def strip_xml_ns(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


# ---------------------------------------------------------------------------
# JATS / Publisher XML parsing (preserves formulas, sub/sup, tables, figures)
# ---------------------------------------------------------------------------

def _serialize_inline_math(elem: ET.Element) -> str:
    """Serialize an XML element while preserving sub/sup and tex-math markup."""
    parts: List[str] = []
    if elem.text:
        parts.append(elem.text)
    for child in elem:
        local = strip_xml_ns(child.tag)
        inner = _serialize_inline_math(child)
        if local == "sub":
            parts.append(f"_{{{inner}}}")
        elif local == "sup":
            parts.append(f"^{{{inner}}}")
        elif local in ("tex-math", "inline-formula", "disp-formula"):
            tex = child.find(".//{*}tex-math")
            if tex is not None and (tex.text or "").strip():
                parts.append(f" [MATH: {normalize_ws(tex.text or '')}] ")
            else:
                parts.append(inner)
        else:
            parts.append(inner)
        if child.tail:
            parts.append(child.tail)
    return "".join(parts)


def parse_jats_xml(xml_path: Path) -> Dict[str, Any]:
    """Parse a JATS/NLM/TEI publisher XML file into metadata + structured paragraphs/tables/figures."""
    result: Dict[str, Any] = {
        "file": str(xml_path),
        "parsed_ok": False,
        "error": None,
        "doi": "",
        "title": "",
        "authors": [],
        "paragraphs": [],
        "tables": [],
        "figures": [],
    }
    try:
        tree = ET.parse(str(xml_path))
        root = tree.getroot()
    except Exception as exc:
        result["error"] = f"XML parse error: {exc}"
        return result

    for el in root.iter():
        local = strip_xml_ns(el.tag)
        if local == "article-id" and el.attrib.get("pub-id-type", "").lower() == "doi":
            result["doi"] = normalize_ws("".join(el.itertext()))
            break
        if local == "idno" and el.attrib.get("type", "").lower() == "doi":
            result["doi"] = normalize_ws("".join(el.itertext()))
            break

    for el in root.iter():
        if strip_xml_ns(el.tag) in ("article-title", "title"):
            t = normalize_ws("".join(el.itertext()))
            if t and not result["title"]:
                result["title"] = t
                break

    for el in root.iter():
        if strip_xml_ns(el.tag) == "contrib" and el.attrib.get("contrib-type", "author") == "author":
            surname = ""
            given = ""
            for sub in el.iter():
                sl = strip_xml_ns(sub.tag)
                if sl == "surname":
                    surname = normalize_ws("".join(sub.itertext()))
                elif sl == "given-names":
                    given = normalize_ws("".join(sub.itertext()))
            full = f"{given} {surname}".strip()
            if full:
                result["authors"].append(full)

    p_counter = 0

    def walk(node: ET.Element, current_sec: str = "body") -> None:
        nonlocal p_counter
        local = strip_xml_ns(node.tag)
        sec_label = current_sec
        if local == "abstract":
            sec_label = "Abstract"
        elif local == "sec":
            for ch in node:
                if strip_xml_ns(ch.tag) == "title":
                    t = normalize_ws("".join(ch.itertext()))
                    if t:
                        sec_label = t
                    break
        elif local == "table-wrap":
            tid = node.attrib.get("id", f"table-{len(result['tables']) + 1}")
            label, caption = "", ""
            for ch in node:
                cl = strip_xml_ns(ch.tag)
                if cl == "label":
                    label = normalize_ws("".join(ch.itertext()))
                elif cl == "caption":
                    caption = normalize_ws("".join(ch.itertext()))
            raw_t = normalize_ws("".join(node.itertext()))[:5000]
            rich_t = normalize_ws(_serialize_inline_math(node))[:5000]
            result["tables"].append({
                "table_id": tid,
                "label": label,
                "caption": caption,
                "raw_text": raw_t,
                "rich_text": rich_t,
            })
            # Also expose table caption/text as a citable unit so table-only numbers are groundable!
            if raw_t:
                result["paragraphs"].append({
                    "paragraph_id": tid,
                    "section": f"Table ({label or tid})",
                    "text": raw_t,
                    "rich_text": rich_t,
                    "has_formula_or_script": raw_t != rich_t,
                    "locator_type": "jats_paragraph_id",
                    "unit_kind": "table",
                    "page": None,
                })
            return
        elif local == "fig":
            fid = node.attrib.get("id", f"fig-{len(result['figures']) + 1}")
            label, caption = "", ""
            for ch in node:
                cl = strip_xml_ns(ch.tag)
                if cl == "label":
                    label = normalize_ws("".join(ch.itertext()))
                elif cl == "caption":
                    caption = normalize_ws("".join(ch.itertext()))
            result["figures"].append({
                "fig_id": fid,
                "label": label,
                "caption": caption,
            })
            if caption:
                result["paragraphs"].append({
                    "paragraph_id": fid,
                    "section": f"Figure Caption ({label or fid})",
                    "text": f"{label}: {caption}".strip(": "),
                    "rich_text": normalize_ws(_serialize_inline_math(node)),
                    "has_formula_or_script": any(
                        strip_xml_ns(s.tag) in ("sub", "sup", "inline-formula", "tex-math")
                        for s in node.iter()
                    ),
                    "locator_type": "jats_paragraph_id",
                    "unit_kind": "figure_caption",
                    "page": None,
                })
            return

        if local == "p":
            p_counter += 1
            plain = normalize_ws("".join(node.itertext()))
            rich = normalize_ws(_serialize_inline_math(node))
            has_math = any(
                strip_xml_ns(sub.tag) in ("sub", "sup", "inline-formula", "disp-formula", "tex-math", "math")
                for sub in node.iter()
            )
            pid = (
                node.attrib.get("id")
                or node.attrib.get("{http://www.w3.org/XML/1998/namespace}id")
                or f"xml-p-{p_counter}"
            )
            if plain:
                result["paragraphs"].append({
                    "paragraph_id": pid,
                    "section": sec_label,
                    "text": plain,
                    "rich_text": rich,
                    "has_formula_or_script": has_math,
                    "locator_type": "jats_paragraph_id",
                    "unit_kind": "paragraph",
                    "page": None,
                })
            return

        for child in node:
            walk(child, sec_label)

    walk(root)
    result["parsed_ok"] = True
    return result


# ---------------------------------------------------------------------------
# PDF extraction (graceful fallback: pymupdf -> pdftotext -> pypdf)
# ---------------------------------------------------------------------------

def parse_pdf(pdf_path: Path) -> Dict[str, Any]:
    """Extract per-page text from a real PDF file with honest failure diagnostics."""
    out: Dict[str, Any] = {
        "file": str(pdf_path),
        "parsed_ok": False,
        "extractor": None,
        "page_count": 0,
        "paragraphs": [],
        "warnings": [],
        "error": None,
    }
    try:
        try:
            import pymupdf as fitz_mod  # type: ignore
        except ImportError:
            import fitz as fitz_mod  # type: ignore
        doc = fitz_mod.open(str(pdf_path))
        out["extractor"] = "pymupdf"
        out["page_count"] = len(doc)
        for idx, page in enumerate(doc, start=1):
            raw = page.get_text("text") or ""
            blocks = [b.strip() for b in re.split(r"\n\s*\n", raw) if b.strip()]
            if len(normalize_ws(raw)) < 20:
                out["warnings"].append(f"Page {idx} has <20 chars extracted (possibly scanned/image-only; OCR may be needed).")
            for b_idx, blk in enumerate(blocks, start=1):
                out["paragraphs"].append({
                    "paragraph_id": f"p{idx}-b{b_idx}",
                    "section": f"Page {idx}",
                    "text": normalize_ws(blk),
                    "raw_text": blk,
                    "locator_type": "pdf_page",
                    "unit_kind": "paragraph",
                    "page": idx,
                })
        doc.close()
        out["parsed_ok"] = True
        return out
    except ImportError:
        pass
    except Exception as exc:
        out["warnings"].append(f"pymupdf failed: {exc}")

    pdftotext_bin = shutil.which("pdftotext")
    if pdftotext_bin:
        try:
            proc = subprocess.run(
                [pdftotext_bin, "-layout", str(pdf_path), "-"],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                out["extractor"] = "pdftotext"
                pages = proc.stdout.split("\x0c")
                if pages and not pages[-1].strip():
                    pages = pages[:-1]
                out["page_count"] = len(pages)
                for idx, raw in enumerate(pages, start=1):
                    blocks = [b.strip() for b in re.split(r"\n\s*\n", raw) if b.strip()]
                    if len(normalize_ws(raw)) < 20:
                        out["warnings"].append(f"Page {idx} has <20 chars extracted.")
                    for b_idx, blk in enumerate(blocks, start=1):
                        out["paragraphs"].append({
                            "paragraph_id": f"p{idx}-b{b_idx}",
                            "section": f"Page {idx}",
                            "text": normalize_ws(blk),
                            "raw_text": blk,
                            "locator_type": "pdf_page",
                            "unit_kind": "paragraph",
                            "page": idx,
                        })
                out["parsed_ok"] = True
                return out
        except Exception as exc:
            out["warnings"].append(f"pdftotext failed: {exc}")

    try:
        import pypdf  # type: ignore
        reader = pypdf.PdfReader(str(pdf_path))
        out["extractor"] = "pypdf"
        out["page_count"] = len(reader.pages)
        for idx, page in enumerate(reader.pages, start=1):
            raw = page.extract_text() or ""
            blocks = [b.strip() for b in re.split(r"\n\s*\n", raw) if b.strip()]
            for b_idx, blk in enumerate(blocks, start=1):
                out["paragraphs"].append({
                    "paragraph_id": f"p{idx}-b{b_idx}",
                    "section": f"Page {idx}",
                    "text": normalize_ws(blk),
                    "raw_text": blk,
                    "locator_type": "pdf_page",
                    "unit_kind": "paragraph",
                    "page": idx,
                })
        out["parsed_ok"] = True
        return out
    except Exception as exc:
        out["error"] = f"All PDF extractors failed ({exc}); install pymupdf/pypdf or pdftotext."
        return out


# ---------------------------------------------------------------------------
# Deep JSON / Markdown / Text material parsers
# ---------------------------------------------------------------------------

def _append_para(
    paragraphs: List[Dict[str, Any]],
    seen_pids: set,
    source_id: str,
    pid: str,
    section: str,
    raw_text: str,
    locator_type: str = "jats_paragraph_id",
    page: Optional[int] = None,
    unit_kind: str = "paragraph",
) -> None:
    norm = normalize_ws(raw_text)
    if not norm:
        return
    clean_pid = str(pid).strip() or f"p-{len(paragraphs) + 1}"
    if clean_pid in seen_pids:
        clean_pid = f"{clean_pid}_{len(paragraphs) + 1}"
    seen_pids.add(clean_pid)
    paragraphs.append({
        "source_id": source_id,
        "paragraph_id": clean_pid,
        "section": section or "body",
        "text": norm,
        "raw_text": raw_text,
        "locator_type": locator_type,
        "unit_kind": unit_kind,
        "page": page if locator_type == "pdf_page" else None,
    })


def _extract_paragraphs_from_json_obj(
    data: Any, default_source_id: str
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Deeply extract metadata, abstracts, paragraphs, sections, tables, and figure captions."""
    meta: Dict[str, Any] = {
        "source_id": default_source_id,
        "doi": "",
        "title": "",
        "authors": [],
        "license": "",
        "year": None,
        "journal": "",
    }
    paragraphs: List[Dict[str, Any]] = []
    seen_pids: set = set()

    if isinstance(data, dict):
        # Unwrap single wrapper container if top-level holds article/document/paper/material
        for wrap_key in ("article", "document", "paper", "material", "content"):
            if isinstance(data.get(wrap_key), dict) and not any(
                k in data for k in ("paragraphs", "sections", "chunks", "segments", "body_paragraphs", "blocks", "body_text")
            ):
                inner = dict(data[wrap_key])
                for mk in ("source_id", "paper_id", "doc_id", "id", "doi", "DOI", "title", "authors", "license", "year", "journal"):
                    if mk in data and mk not in inner:
                        inner[mk] = data[mk]
                data = inner
                break

        meta_block = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        meta["source_id"] = str(
            data.get("source_id") or meta_block.get("source_id")
            or data.get("paper_id") or meta_block.get("paper_id")
            or data.get("doc_id") or meta_block.get("doc_id")
            or default_source_id
        )
        meta["doi"] = str(data.get("doi") or data.get("DOI") or meta_block.get("doi") or meta_block.get("DOI") or "")
        meta["title"] = str(data.get("title") or data.get("paper_title") or meta_block.get("title") or "")
        authors = data.get("authors") or data.get("author") or meta_block.get("authors") or []
        if isinstance(authors, str):
            meta["authors"] = [a.strip() for a in re.split(r"[;,]", authors) if a.strip()]
        elif isinstance(authors, list):
            meta["authors"] = [
                a.get("name") or f"{a.get('given', '')} {a.get('family', '')}".strip() or str(a)
                if isinstance(a, dict) else str(a)
                for a in authors
            ]
        meta["license"] = str(data.get("license") or meta_block.get("license") or "")
        meta["year"] = data.get("year") or meta_block.get("year")
        meta["journal"] = str(data.get("journal") or data.get("venue") or meta_block.get("journal") or "")

        # 1. Abstract if stored separately
        abs_val = data.get("abstract") or data.get("abstract_paragraphs")
        if isinstance(abs_val, str) and abs_val.strip():
            _append_para(paragraphs, seen_pids, meta["source_id"], "abstract-1", "Abstract", abs_val, unit_kind="abstract")
        elif isinstance(abs_val, list):
            for idx, item in enumerate(abs_val, start=1):
                if isinstance(item, dict):
                    txt = str(item.get("text") or item.get("content") or "")
                    pid = str(item.get("paragraph_id") or item.get("jats_id") or item.get("id") or f"abstract-{idx}")
                    src = str(item.get("source_id") or item.get("paper_id") or meta["source_id"])
                    _append_para(paragraphs, seen_pids, src, pid, "Abstract", txt, unit_kind="abstract")
                elif isinstance(item, str):
                    _append_para(paragraphs, seen_pids, meta["source_id"], f"abstract-{idx}", "Abstract", item, unit_kind="abstract")

        # 2. Primary paragraph/block/body_text arrays
        para_lists = None
        for key in ("paragraphs", "body_paragraphs", "body_text", "blocks", "chunks", "segments", "passages", "records", "items"):
            val = data.get(key)
            if isinstance(val, list) and val:
                para_lists = val
                break

        if para_lists is not None:
            for idx, item in enumerate(para_lists, start=1):
                if isinstance(item, dict):
                    txt = str(item.get("text") or item.get("content") or item.get("body") or item.get("paragraph") or "").strip()
                    if not txt:
                        continue
                    pid = str(
                        item.get("paragraph_id")
                        or item.get("jats_id")
                        or item.get("pid")
                        or item.get("para_id")
                        or item.get("block_id")
                        or item.get("id")
                        or f"p-{idx}"
                    )
                    sec = str(item.get("section") or item.get("section_title") or item.get("heading") or "body")
                    src = str(item.get("source_id") or item.get("paper_id") or item.get("doc_id") or meta["source_id"])
                    page_val = item.get("page")
                    loc_type = str(
                        item.get("locator_type")
                        or ("pdf_page" if isinstance(page_val, int) and item.get("is_pdf_page") else "jats_paragraph_id")
                    )
                    _append_para(paragraphs, seen_pids, src, pid, sec, txt, loc_type, page_val)
                elif isinstance(item, str) and item.strip():
                    _append_para(paragraphs, seen_pids, meta["source_id"], f"p-{idx}", "body", item)

        # 3. Sections tree
        if isinstance(data.get("sections"), list):
            p_idx = len(paragraphs)
            for s_idx, sec in enumerate(data["sections"], start=1):
                if not isinstance(sec, dict):
                    continue
                sec_name = str(sec.get("title") or sec.get("heading") or sec.get("name") or f"Section {s_idx}")
                sec_paras = sec.get("paragraphs") or sec.get("blocks") or sec.get("content") or sec.get("text") or []
                if isinstance(sec_paras, str):
                    sec_paras = [p.strip() for p in re.split(r"\n\s*\n", sec_paras) if p.strip()]
                for p in sec_paras:
                    p_idx += 1
                    if isinstance(p, dict):
                        txt = str(p.get("text") or p.get("content") or "").strip()
                        pid = str(p.get("paragraph_id") or p.get("jats_id") or p.get("id") or f"sec{s_idx}-p{p_idx}")
                        src = str(p.get("source_id") or meta["source_id"])
                    else:
                        txt = str(p).strip()
                        pid = f"sec{s_idx}-p{p_idx}"
                        src = meta["source_id"]
                    _append_para(paragraphs, seen_pids, src, pid, sec_name, txt)

        # 4. Fallback plain full_text / text
        if not paragraphs:
            body = data.get("full_text") or data.get("text") or data.get("body") or ""
            if isinstance(body, str) and body.strip():
                for idx, chunk in enumerate(re.split(r"\n\s*\n", body), start=1):
                    _append_para(paragraphs, seen_pids, meta["source_id"], f"p-{idx}", "body", chunk)

        # 5. Tables & Figure captions (citable evidence units!)
        if isinstance(data.get("tables"), list):
            for t_idx, tbl in enumerate(data["tables"], start=1):
                if isinstance(tbl, dict):
                    tid = str(tbl.get("table_id") or tbl.get("id") or f"table-{t_idx}")
                    cap = str(tbl.get("caption") or tbl.get("title") or "")
                    rows_txt = ""
                    if isinstance(tbl.get("text"), str):
                        rows_txt = tbl["text"]
                    elif isinstance(tbl.get("rows"), list):
                        headers = tbl.get("headers") or tbl.get("columns") or []
                        lines = [" | ".join(str(h) for h in headers)] if headers else []
                        for r in tbl["rows"][:40]:
                            lines.append(" | ".join(str(c) for c in r) if isinstance(r, list) else json.dumps(r, ensure_ascii=False))
                        rows_txt = "; ".join(lines)
                    combined = f"{cap}. {rows_txt}".strip(". ")
                    _append_para(paragraphs, seen_pids, meta["source_id"], tid, f"Table ({tid})", combined, unit_kind="table")

        for fig_key in ("figures", "figure_captions"):
            if isinstance(data.get(fig_key), list):
                for f_idx, fg in enumerate(data[fig_key], start=1):
                    if isinstance(fg, dict):
                        fid = str(fg.get("fig_id") or fg.get("figure_id") or fg.get("id") or f"fig-{f_idx}")
                        cap = str(fg.get("caption") or fg.get("text") or "")
                        lbl = str(fg.get("label") or fid)
                        if cap:
                            _append_para(paragraphs, seen_pids, meta["source_id"], fid, f"Figure Caption ({lbl})", f"{lbl}: {cap}", unit_kind="figure_caption")

    elif isinstance(data, list):
        for idx, item in enumerate(data, start=1):
            if isinstance(item, dict):
                txt = str(item.get("text") or item.get("content") or item.get("paragraph") or "").strip()
                if not txt:
                    continue
                pid = str(item.get("paragraph_id") or item.get("jats_id") or item.get("id") or f"p-{idx}")
                src = str(item.get("source_id") or item.get("paper_id") or item.get("doc_id") or default_source_id)
                sec = str(item.get("section") or item.get("section_title") or "body")
                _append_para(paragraphs, seen_pids, src, pid, sec, txt)

    return meta, paragraphs


def parse_markdown_or_text(path: Path, source_id: str) -> Dict[str, Any]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    lines = raw.splitlines()
    title = ""
    current_sec = "body"
    paragraphs: List[Dict[str, Any]] = []
    buf: List[str] = []
    start_line = 1
    p_idx = 0

    def flush(end_line: int) -> None:
        nonlocal p_idx, buf
        txt = normalize_ws(" ".join(buf))
        if txt:
            p_idx += 1
            paragraphs.append({
                "source_id": source_id,
                "paragraph_id": f"md-p-{p_idx}",
                "section": current_sec,
                "text": txt,
                "raw_text": "\n".join(buf),
                "locator_type": "section_line_range",
                "unit_kind": "paragraph",
                "line_range": [start_line, end_line],
                "page": None,
            })
        buf = []

    for lineno, line in enumerate(lines, start=1):
        m = re.match(r"^(#{1,6})\s+(.*)$", line.strip())
        if m:
            flush(lineno - 1)
            heading = m.group(2).strip()
            if len(m.group(1)) == 1 and not title:
                title = heading
            current_sec = heading
            start_line = lineno + 1
        elif not line.strip():
            flush(lineno - 1)
            start_line = lineno + 1
        else:
            if not buf:
                start_line = lineno
            buf.append(line.strip())
    flush(len(lines))

    doi_match = re.search(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b", raw[:4000])
    return {
        "source_id": source_id,
        "title": title,
        "doi": doi_match.group(1).rstrip(".,;)") if doi_match else "",
        "authors": [],
        "paragraphs": paragraphs,
    }


# ---------------------------------------------------------------------------
# Deep Output Contract Extractor (case.json + JSON Schema + task.md)
# ---------------------------------------------------------------------------

def extract_output_contract(case_data: Dict[str, Any], task_md: str) -> Dict[str, Any]:
    """Extract required/optional output fields, expected filenames, and constraints."""
    contract: Dict[str, Any] = {
        "case_id": str(case_data.get("case_id") or case_data.get("id") or "unknown_case"),
        "required_fields": [],
        "optional_fields": [],
        "expected_files": [],
        "min_queries": 3,
        "raw_output_contract": case_data.get("output_contract"),
        "task_constraints_detected": [],
    }

    req_set: List[str] = []
    opt_set: List[str] = []
    files_set: List[str] = []

    def add_unique(lst: List[str], val: str) -> None:
        v = str(val).strip()
        if v and v not in lst:
            lst.append(v)

    oc = case_data.get("output_contract")
    if isinstance(oc, dict):
        # JSON Schema form: {"required": [...], "properties": {...}}
        if isinstance(oc.get("required"), list):
            for x in oc["required"]:
                add_unique(req_set, x)
        if isinstance(oc.get("required_fields"), list):
            for x in oc["required_fields"]:
                add_unique(req_set, x)
        if isinstance(oc.get("properties"), dict):
            for k in oc["properties"].keys():
                if k not in req_set:
                    add_unique(opt_set, k)
        if isinstance(oc.get("fields"), dict):
            for k, v in oc["fields"].items():
                if isinstance(v, dict) and v.get("required", True):
                    add_unique(req_set, k)
                else:
                    add_unique(opt_set, k)
        elif isinstance(oc.get("fields"), list):
            for x in oc["fields"]:
                add_unique(req_set, x)

        if not req_set:
            skip = {"schema_version", "description", "notes", "format", "files", "expected_files", "outputs", "type", "properties", "required"}
            for k in oc.keys():
                if k not in skip:
                    add_unique(req_set, k)

        if isinstance(oc.get("optional_fields"), list):
            for x in oc["optional_fields"]:
                add_unique(opt_set, x)
        for fk in ("expected_files", "files", "artifacts", "outputs"):
            val = oc.get(fk)
            if isinstance(val, list):
                for item in val:
                    if isinstance(item, str):
                        add_unique(files_set, item)
                    elif isinstance(item, dict) and (item.get("path") or item.get("filename")):
                        add_unique(files_set, str(item.get("path") or item.get("filename")))
        if isinstance(oc.get("min_queries"), int):
            contract["min_queries"] = max(3, oc["min_queries"])

    elif isinstance(oc, list):
        for x in oc:
            add_unique(req_set, x)

    # Scan task.md for explicitly named output artifacts under /app/output/
    for m in re.finditer(r"/app/output/([A-Za-z0-9_.\-/]+\.(?:json|csv|md|graphml|mmd|jsonld|png|pdf))", task_md):
        add_unique(files_set, m.group(1))

    contract["required_fields"] = req_set
    contract["optional_fields"] = [x for x in opt_set if x not in req_set]
    contract["expected_files"] = files_set

    combined_text = task_md + "\n" + json.dumps(case_data, ensure_ascii=False)
    checks = [
        ("two_independent_papers", r"两篇独立|secondary-material|corpus-manifest"),
        ("jats_paragraph_id_no_pdf_page", r"JATS段落ID|本包无PDF页码|不得把自建页面1称原PDF页"),
        ("root_meta_primary_only", r"根DOI/title/authors属于第一篇|不得套到第二篇"),
        ("min_3_executed_queries", r"至少\s*3\s*个.*查询|at least 3.*quer"),
        ("record_merge_and_non_merge", r"不得合并|合并依据|do_not_merge|non_merge"),
        ("xml_linearized_formula_check", r"secondary-publisher\.xml|行内公式|上下标被线性化"),
        ("no_image_pixels_or_supplements", r"不提供图像像素|补充附件|底层临床或实验数据"),
        ("same_paper_multiformat_not_cross_paper", r"只存在同篇多种文件格式不算跨篇证据"),
    ]
    for tag, pattern in checks:
        if re.search(pattern, combined_text, re.IGNORECASE):
            contract["task_constraints_detected"].append(tag)

    return contract


# ---------------------------------------------------------------------------
# Main corpus inspection & canonicalization pipeline
# ---------------------------------------------------------------------------

def inspect_input_dir(input_dir: Path) -> Dict[str, Any]:
    """
    Scan input_dir completely, parse all corpus materials, reconcile with corpus-manifest.json
    and material.json canonical IDs, deduplicate same-paper multi-format mirrors, isolate
    per-paper metadata, and produce a complete index.
    """
    if not input_dir.exists():
        return {
            "parse_status": "failed",
            "error": f"Input directory does not exist: {input_dir}",
            "case_id": "unknown",
            "sources": [],
            "paragraphs_by_source": {},
        }

    all_files = sorted(p for p in input_dir.rglob("*") if p.is_file())
    rel_inventory = [
        {
            "rel_path": str(p.relative_to(input_dir)).replace("\\", "/"),
            "size_bytes": p.stat().st_size,
            "suffix": p.suffix.lower(),
            "sha256": sha256_file(p),
        }
        for p in all_files
    ]

    case_json_path = input_dir / "case.json"
    task_md_path = input_dir / "task.md"
    case_data: Dict[str, Any] = {}
    task_md = ""
    warnings: List[str] = []

    if case_json_path.exists():
        try:
            case_data = json.loads(case_json_path.read_text(encoding="utf-8"))
        except Exception as exc:
            warnings.append(f"Failed to parse case.json: {exc}")
    else:
        warnings.append("Missing /input/case.json; inferring case structure from directory.")

    if task_md_path.exists():
        task_md = task_md_path.read_text(encoding="utf-8", errors="replace")
    else:
        warnings.append("Missing /input/task.md.")

    contract = extract_output_contract(case_data, task_md)

    root_primary_meta = {
        "doi": str(case_data.get("doi") or case_data.get("DOI") or ""),
        "title": str(case_data.get("title") or ""),
        "authors": case_data.get("authors") or [],
        "note": "Root DOI/title/authors belong ONLY to the primary paper; never apply to secondary papers.",
    }

    # Parse corpus-manifest.json if present
    manifest_candidates = [p for p in all_files if p.name.lower() == "corpus-manifest.json"]
    manifest_data: Optional[Dict[str, Any]] = None
    manifest_sources: List[Dict[str, Any]] = []
    if manifest_candidates:
        try:
            raw_m = json.loads(manifest_candidates[0].read_text(encoding="utf-8"))
            if isinstance(raw_m, dict):
                manifest_data = raw_m
                for key in ("papers", "sources", "documents", "corpus", "items", "entries", "records"):
                    val = raw_m.get(key)
                    if isinstance(val, list):
                        manifest_sources = val
                        break
                    if isinstance(val, dict):
                        manifest_sources = [
                            dict(v, source_id=v.get("source_id") or k) if isinstance(v, dict) else {"source_id": k, "value": v}
                            for k, v in val.items()
                        ]
                        break
            elif isinstance(raw_m, list):
                manifest_sources = raw_m
                manifest_data = {"papers": raw_m}
        except Exception as exc:
            warnings.append(f"Failed to parse corpus-manifest.json: {exc}")

    skip_names = {"case.json", "task.md", "corpus-manifest.json", "resources.yaml", "resources.yml"}
    raw_docs: List[Dict[str, Any]] = []
    xml_docs: Dict[str, Dict[str, Any]] = {}
    aggregated_material_paras: List[Dict[str, Any]] = []
    has_real_pdf = False

    # Parse XML files first
    for p in all_files:
        if p.suffix.lower() == ".xml":
            parsed_xml = parse_jats_xml(p)
            rel = str(p.relative_to(input_dir)).replace("\\", "/")
            parsed_xml["rel_path"] = rel
            xml_docs[rel] = parsed_xml
            if not parsed_xml["parsed_ok"]:
                warnings.append(f"XML parse issue in {rel}: {parsed_xml['error']}")

    # Parse JSON, PDF, MD, TXT
    for p in all_files:
        rel = str(p.relative_to(input_dir)).replace("\\", "/")
        name_l = p.name.lower()
        if name_l in skip_names:
            continue
        suf = p.suffix.lower()

        if suf == ".json":
            try:
                jdata = json.loads(p.read_text(encoding="utf-8"))
            except Exception as exc:
                warnings.append(f"JSON parse error in {rel}: {exc}")
                continue

            if name_l == "material.json":
                _, paras = _extract_paragraphs_from_json_obj(jdata, default_source_id="material")
                distinct_srcs = {x["source_id"] for x in paras if x.get("source_id")}
                if len(distinct_srcs) > 1 or any(
                    f.name.lower() in ("primary-material.json", "secondary-material.json")
                    for f in all_files
                ):
                    aggregated_material_paras.extend(paras)
                    continue
                meta, paras = _extract_paragraphs_from_json_obj(jdata, default_source_id="primary")
                raw_docs.append({
                    "rel_path": rel,
                    "format": "json",
                    "source_id": meta["source_id"],
                    "doi": meta["doi"],
                    "title": meta["title"],
                    "authors": meta["authors"],
                    "license": meta["license"],
                    "paragraphs": paras,
                    "is_primary_file": True,
                })
            else:
                default_sid = (
                    "primary" if "primary" in name_l
                    else "secondary" if "secondary" in name_l
                    else p.stem
                )
                meta, paras = _extract_paragraphs_from_json_obj(jdata, default_source_id=default_sid)
                raw_docs.append({
                    "rel_path": rel,
                    "format": "json",
                    "source_id": meta["source_id"],
                    "doi": meta["doi"],
                    "title": meta["title"],
                    "authors": meta["authors"],
                    "license": meta["license"],
                    "paragraphs": paras,
                    "is_primary_file": "primary" in name_l,
                })

        elif suf == ".pdf":
            has_real_pdf = True
            pdf_res = parse_pdf(p)
            if not pdf_res["parsed_ok"]:
                warnings.append(f"PDF parse error in {rel}: {pdf_res['error']}")
            warnings.extend([f"{rel}: {w}" for w in pdf_res["warnings"]])
            raw_docs.append({
                "rel_path": rel,
                "format": "pdf",
                "source_id": p.stem,
                "doi": "",
                "title": p.stem,
                "authors": [],
                "license": "",
                "page_count": pdf_res["page_count"],
                "extractor": pdf_res["extractor"],
                "paragraphs": [dict(para, source_id=p.stem) for para in pdf_res["paragraphs"]],
                "is_primary_file": False,
            })

        elif suf in (".md", ".txt"):
            md_res = parse_markdown_or_text(p, source_id=p.stem)
            raw_docs.append({
                "rel_path": rel,
                "format": suf.lstrip("."),
                "source_id": md_res["source_id"],
                "doi": md_res["doi"],
                "title": md_res["title"],
                "authors": md_res["authors"],
                "license": "",
                "paragraphs": md_res["paragraphs"],
                "is_primary_file": "primary" in name_l,
            })

    if not raw_docs and aggregated_material_paras:
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for para in aggregated_material_paras:
            grouped.setdefault(para["source_id"], []).append(para)
        for sid, plist in grouped.items():
            raw_docs.append({
                "rel_path": "material.json",
                "format": "json",
                "source_id": sid,
                "doi": "",
                "title": "",
                "authors": [],
                "license": "",
                "paragraphs": plist,
                "is_primary_file": sid in ("primary", "paper_1", "paper-1"),
            })

    for rel, xdoc in xml_docs.items():
        if xdoc["parsed_ok"] and xdoc["paragraphs"]:
            raw_docs.append({
                "rel_path": rel,
                "format": "jats_xml",
                "source_id": Path(rel).stem,
                "doi": xdoc["doi"],
                "title": xdoc["title"],
                "authors": xdoc["authors"],
                "license": "",
                "paragraphs": [dict(para, source_id=Path(rel).stem) for para in xdoc["paragraphs"]],
                "xml_tables": xdoc["tables"],
                "xml_figures": xdoc["figures"],
                "is_primary_file": "primary" in rel.lower(),
            })

    # Reconcile aggregated material.json canonical IDs onto raw_docs by exact text prefix
    mat_index_by_prefix: Dict[str, Dict[str, str]] = {}
    for mp in aggregated_material_paras:
        pref = normalize_ws(mp.get("text", "")).lower()[:120]
        if pref and mp.get("source_id") and mp.get("paragraph_id"):
            mat_index_by_prefix[pref] = {
                "source_id": mp["source_id"],
                "paragraph_id": mp["paragraph_id"],
            }

    format_priority = {"json": 0, "jats_xml": 1, "pdf": 2, "md": 3, "txt": 4}
    raw_docs.sort(key=lambda d: (format_priority.get(d["format"], 9), 0 if d["is_primary_file"] else 1, d["rel_path"]))

    # Map corpus-manifest entries
    manifest_by_path: Dict[str, Dict[str, Any]] = {}
    manifest_by_sid: Dict[str, Dict[str, Any]] = {}
    manifest_by_doi: Dict[str, Dict[str, Any]] = {}
    for idx, entry in enumerate(manifest_sources, start=1):
        if not isinstance(entry, dict):
            continue
        sid = str(entry.get("source_id") or entry.get("paper_id") or entry.get("id") or f"paper_{idx}")
        entry = dict(entry, _canonical_sid=sid)
        manifest_by_sid[sid.lower()] = entry
        ndoi = normalize_doi(entry.get("doi") or entry.get("DOI"))
        if ndoi:
            manifest_by_doi[ndoi] = entry
        for fk in ("file", "path", "material_file", "material_path", "json_path", "json_file", "xml_path", "publisher_xml", "source_file"):
            v = entry.get(fk)
            if isinstance(v, str) and v.strip():
                manifest_by_path[v.replace("\\", "/").lstrip("./").lower()] = entry
                manifest_by_path[Path(v).name.lower()] = entry

    canonical_sources: List[Dict[str, Any]] = []
    dedup_records: List[Dict[str, Any]] = []

    for doc in raw_docs:
        rel_l = doc["rel_path"].lower()
        name_l = Path(doc["rel_path"]).name.lower()
        ndoi = normalize_doi(doc.get("doi"))
        ntitle = normalize_title(doc.get("title"))
        full_text = " ".join(p["text"] for p in doc["paragraphs"][:50])
        shingles = text_shingles(full_text)

        # If material.json assigned a canonical source_id for these paragraphs, adopt it when manifest doesn't override
        mat_sid_votes: Dict[str, int] = {}
        for p in doc["paragraphs"]:
            hit = mat_index_by_prefix.get(normalize_ws(p.get("text", "")).lower()[:120])
            if hit:
                mat_sid_votes[hit["source_id"]] = mat_sid_votes.get(hit["source_id"], 0) + 1
                if p["paragraph_id"].startswith(("p-", "md-p-", "xml-p-")):
                    p["paragraph_id"] = hit["paragraph_id"]

        m_entry = (
            manifest_by_path.get(rel_l)
            or manifest_by_path.get(name_l)
            or (manifest_by_doi.get(ndoi) if ndoi else None)
            or manifest_by_sid.get(doc["source_id"].lower())
        )
        if not m_entry and mat_sid_votes:
            top_mat_sid = max(mat_sid_votes.items(), key=lambda kv: kv[1])[0]
            m_entry = manifest_by_sid.get(top_mat_sid.lower())
            if doc["source_id"] in ("primary", "secondary") or doc["source_id"] == Path(doc["rel_path"]).stem:
                doc["source_id"] = top_mat_sid

        if m_entry:
            doc["source_id"] = m_entry["_canonical_sid"]
            if not doc["doi"] and (m_entry.get("doi") or m_entry.get("DOI")):
                doc["doi"] = str(m_entry.get("doi") or m_entry.get("DOI"))
                ndoi = normalize_doi(doc["doi"])
            if not doc["title"] and m_entry.get("title"):
                doc["title"] = str(m_entry["title"])
                ntitle = normalize_title(doc["title"])
            if not doc["authors"] and m_entry.get("authors"):
                doc["authors"] = m_entry["authors"]
            if not doc["license"] and m_entry.get("license"):
                doc["license"] = str(m_entry["license"])

        # Same-paper multi-format deduplication
        matched_src = None
        match_reason = ""
        for existing in canonical_sources:
            e_doi = normalize_doi(existing["doi"])
            e_title = normalize_title(existing["title"])
            sim = jaccard_similarity(shingles, existing["_shingles"])
            if m_entry and existing["source_id"] == m_entry["_canonical_sid"]:
                matched_src = existing
                match_reason = "corpus_manifest_same_source_id"
                break
            if ndoi and e_doi and ndoi == e_doi:
                matched_src = existing
                match_reason = f"identical_doi:{ndoi}"
                break
            if ntitle and e_title and len(ntitle) >= 15 and ntitle == e_title:
                matched_src = existing
                match_reason = "identical_normalized_title"
                break
            if sim >= 0.50:
                matched_src = existing
                match_reason = f"high_text_overlap_jaccard={sim:.3f}"
                break

        if matched_src is not None:
            matched_src["auxiliary_files"].append({
                "rel_path": doc["rel_path"],
                "format": doc["format"],
                "match_reason": match_reason,
            })
            if doc["format"] == "jats_xml":
                xml_by_pid = {p["paragraph_id"]: p for p in doc["paragraphs"]}
                xml_by_norm = {normalize_ws(p["text"]).lower()[:110]: p for p in doc["paragraphs"] if p.get("text")}
                xml_shingles = [(p, text_shingles(p.get("text", ""), k=3)) for p in doc["paragraphs"]]
                matched_src["xml_verification_file"] = doc["rel_path"]
                matched_src["xml_tables"] = doc.get("xml_tables", [])
                matched_src["xml_figures"] = doc.get("xml_figures", [])
                existing_pids = {ep["paragraph_id"] for ep in matched_src["paragraphs"]}
                for ep in matched_src["paragraphs"]:
                    xp = xml_by_pid.get(ep["paragraph_id"])
                    if xp is None and ep.get("text"):
                        xp = xml_by_norm.get(normalize_ws(ep["text"]).lower()[:110])
                    if xp is None and ep.get("text"):
                        ep_sh = text_shingles(ep["text"], k=3)
                        best_p, best_s = None, 0.0
                        for cand_p, cand_sh in xml_shingles:
                            sc = jaccard_similarity(ep_sh, cand_sh)
                            if sc > best_s:
                                best_s, best_p = sc, cand_p
                        if best_s >= 0.45:
                            xp = best_p
                    if xp:
                        ep["xml_rich_text"] = xp.get("rich_text", "")
                        ep["has_formula_or_script"] = xp.get("has_formula_or_script", False)
                # Append XML-only tables/figure captions if missing from JSON
                for xp in doc["paragraphs"]:
                    if xp.get("unit_kind") in ("table", "figure_caption") and xp["paragraph_id"] not in existing_pids:
                        cp = dict(xp, source_id=matched_src["source_id"], xml_rich_text=xp.get("rich_text", ""))
                        matched_src["paragraphs"].append(cp)
                        matched_src["paragraph_count"] = len(matched_src["paragraphs"])
            dedup_records.append({
                "file": doc["rel_path"],
                "format": doc["format"],
                "merged_into_canonical_source_id": matched_src["source_id"],
                "reason": match_reason,
                "warning": "Same paper in multiple file formats — MUST NOT be treated as cross-paper evidence.",
            })
            continue

        # Root metadata belongs ONLY to primary paper!
        is_primary = doc["is_primary_file"] or (len(canonical_sources) == 0 and not manifest_sources)
        if is_primary:
            if not doc["doi"] and root_primary_meta["doi"]:
                doc["doi"] = root_primary_meta["doi"]
            if not doc["title"] and root_primary_meta["title"]:
                doc["title"] = root_primary_meta["title"]
            if not doc["authors"] and root_primary_meta["authors"]:
                doc["authors"] = root_primary_meta["authors"]

        canon_sid = doc["source_id"]
        existing_sids = {s["source_id"] for s in canonical_sources}
        if canon_sid in existing_sids:
            canon_sid = f"{canon_sid}_{len(canonical_sources) + 1}"

        clean_paras = []
        for p in doc["paragraphs"]:
            cp = dict(p)
            cp["source_id"] = canon_sid
            if not has_real_pdf and cp.get("locator_type") == "pdf_page":
                cp["locator_type"] = "jats_paragraph_id"
                cp["page"] = None
            clean_paras.append(cp)

        canonical_sources.append({
            "source_id": canon_sid,
            "role": "primary" if is_primary else "secondary",
            "primary_file": doc["rel_path"],
            "format": doc["format"],
            "doi": doc["doi"],
            "title": doc["title"],
            "authors": doc["authors"],
            "license": doc["license"],
            "locator_type": "pdf_page" if doc["format"] == "pdf" else ("jats_paragraph_id" if doc["format"] in ("json", "jats_xml") else "section_line_range"),
            "has_pdf_pages": doc["format"] == "pdf",
            "page_count": doc.get("page_count"),
            "paragraph_count": len(clean_paras),
            "auxiliary_files": [],
            "xml_verification_file": doc["rel_path"] if doc["format"] == "jats_xml" else None,
            "xml_tables": doc.get("xml_tables", []),
            "xml_figures": doc.get("xml_figures", []),
            "paragraphs": clean_paras,
            "_shingles": shingles,
        })

    if aggregated_material_paras:
        dedup_records.append({
            "file": "material.json",
            "format": "json_aggregated_index",
            "merged_into_canonical_source_id": "multiple:" + ",".join(s["source_id"] for s in canonical_sources),
            "reason": "aggregated_paragraph_index_covering_primary_and_secondary",
            "warning": "Aggregated index file; individual paper provenance must use each paper's canonical source_id.",
        })

    unavailable_modalities: List[str] = []
    if not has_real_pdf:
        unavailable_modalities.append("pdf_pages (no original PDF provided; use JATS paragraph_id, never fabricate page 1)")
    image_exts = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp"}
    if not any(p.suffix.lower() in image_exts for p in all_files):
        unavailable_modalities.append("figure_image_pixels (no figure images supplied; do not infer numerical values from unrendered figures)")
    if not any("supp" in p.name.lower() or "appendix" in p.name.lower() for p in all_files):
        unavailable_modalities.append("supplementary_attachments (not supplied; mark references to SI/supplements as unreported)")
    if not any(p.suffix.lower() in (".csv", ".tsv", ".xlsx", ".parquet", ".h5") for p in all_files):
        unavailable_modalities.append("raw_experimental_or_clinical_tables (underlying datasets not supplied)")

    sources_summary: List[Dict[str, Any]] = []
    paragraphs_by_source: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for src in canonical_sources:
        sid = src["source_id"]
        paragraphs_by_source[sid] = {}
        for para in src["paragraphs"]:
            paragraphs_by_source[sid][para["paragraph_id"]] = para
        s_clean = {k: v for k, v in src.items() if not k.startswith("_") and k != "paragraphs"}
        sources_summary.append(s_clean)

    parse_status = "ok"
    if not canonical_sources:
        parse_status = "failed"
    elif warnings:
        parse_status = "partial" if any("error" in w.lower() for w in warnings) else "ok"

    return {
        "schema_version": "litkg-corpus-index/v2",
        "parse_status": parse_status,
        "case_id": contract["case_id"],
        "input_dir": str(input_dir),
        "file_inventory": rel_inventory,
        "output_contract": contract,
        "root_primary_metadata_hint": root_primary_meta,
        "has_corpus_manifest": manifest_data is not None,
        "has_real_pdf": has_real_pdf,
        "independent_paper_count": len(sources_summary),
        "sources": sources_summary,
        "same_paper_multiformat_deduplications": dedup_records,
        "unavailable_modalities": unavailable_modalities,
        "warnings": warnings,
        "paragraphs_by_source": paragraphs_by_source,
    }


def write_per_paper_markdowns(corpus_index: Dict[str, Any], work_dir: Path) -> Dict[str, str]:
    """Write separate per-paper Markdown reading files so long corpora never overflow context."""
    written: Dict[str, str] = {}
    for src in corpus_index.get("sources", []):
        sid = src["source_id"]
        safe_sid = re.sub(r"[^A-Za-z0-9_.\-]", "_", sid)
        out_p = work_dir / f"paper_{safe_sid}.md"
        lines: List[str] = [
            f"# Paper `{sid}` ({src['role']})",
            f"- **File**: `{src['primary_file']}` ({src['format']})",
            f"- **DOI**: `{src.get('doi') or 'not_reported'}`",
            f"- **Title**: {src.get('title') or 'not_reported'}",
            f"- **Authors**: {', '.join(src.get('authors') or []) or 'not_reported'}",
            f"- **Locator**: `{src['locator_type']}` (`has_pdf_pages={src['has_pdf_pages']}`)",
            f"- **Paragraphs/Units**: {src['paragraph_count']}",
            "",
        ]
        paras = corpus_index.get("paragraphs_by_source", {}).get(sid, {})
        for pid, p in paras.items():
            page_tag = f" | page={p['page']}" if p.get("page") is not None else ""
            lines.append(f"### [{sid} | {pid} | {p.get('section', 'body')}{page_tag}]")
            lines.append(p.get("text", ""))
            if p.get("has_formula_or_script") and p.get("xml_rich_text") and p["xml_rich_text"] != p.get("text", ""):
                lines.append(f"> **[XML Formula/Script Check]**: {p['xml_rich_text']}")
            lines.append("")
        out_p.write_text("\n".join(lines), encoding="utf-8")
        written[sid] = str(out_p)
    return written
