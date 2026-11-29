"""In-memory candidate revision comparison; no approval or baseline mutation."""

from __future__ import annotations

import difflib
import hashlib
import io
import json
import re
import sqlite3
from pathlib import Path

from ingest import DB_PATH, SOURCE_DIR, docx_blocks, revision


ID_RE = re.compile(r"\b(QP-\d{2}|WPDS-\d{2})\b", re.I)
FIRST_SECTION_RE = re.compile(r"^(?:[1-9](?:\.\d+)*\.?\s+\S|(?:purpose|scope|overview|introduction)\b)", re.I)
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
DEMO_FILENAME = "QP-04_Nonconformity_and_Corrective_Action_RevB_DRAFT_DEMO.docx"
DEMO_PATH = Path(__file__).resolve().parent / "data" / DEMO_FILENAME
NEW_DOCUMENT_DEMO_FILENAME = "QP-01_Control_of_Documented_Information_DRAFT_v0-2.docx"
REF_RE = re.compile(
    r"\b(QP-\d{2}|WPDS-\d{2})\b(?:\s*[-,:()]?\s*(?:Rev(?:ision)?\.?\s*([A-Z0-9]+)|v\s*(\d+[.-]\d+)))?",
    re.I,
)
SENTENCE_BREAK = re.compile(r"(?<!(?i:rev)\.)(?<=[.!?])\s+(?=[A-Z])")
LOCATOR_RE = re.compile(r"^[\s,(:–-]*(§|section\b|page\b)\s*(\d+(?:\.\d+)*)\b", re.I)
REFERENCE_STOP_WORDS = set(
    "the this that with from have will shall must should when where which and for qms rev version "
    "under using see refer follow required procedure".split()
)


def new_document_demo_path() -> Path:
    staged = DEMO_PATH.parent / NEW_DOCUMENT_DEMO_FILENAME
    return staged if staged.is_file() else SOURCE_DIR / NEW_DOCUMENT_DEMO_FILENAME


def section_map(blocks: list[tuple[str, str]]) -> dict[str, str]:
    sections: dict[str, list[str]] = {"Front matter": []}
    current = "Front matter"
    for text, kind in blocks:
        begins_body = current != "Front matter" or FIRST_SECTION_RE.match(text)
        if kind == "heading" and len(text) < 120 and begins_body:
            current = text
            sections.setdefault(current, [])
        else:
            sections[current].append(text)
    return {name: "\n".join(parts).strip() for name, parts in sections.items()}


def cited_revision(match: re.Match) -> str | None:
    if match.group(2):
        return f"Rev {match.group(2).upper()}"
    if match.group(3):
        return "v" + match.group(3).replace("-", ".")
    return None


def evidence_terms(text: str) -> set[str]:
    return {
        token.removesuffix("s") for token in re.findall(r"[^\W\d_]{3,}", text.casefold())
        if token not in REFERENCE_STOP_WORDS
    }


def reference_evidence(db: sqlite3.Connection, document_id: str, candidate: str) -> dict | None:
    match = next((ref for ref in REF_RE.finditer(candidate) if ref.group(1).upper() == document_id), None)
    if match is None:
        return None
    locator = LOCATOR_RE.match(candidate[match.end():])
    terms = evidence_terms(REF_RE.sub("", candidate))
    rows = db.execute("""
        SELECT c.section, c.body, d.title, d.revision, d.source_file
        FROM chunks c JOIN documents d ON d.id = c.document_id
        WHERE d.id = ? AND d.status = 'revisioned'
        ORDER BY c.id
    """, (document_id,)).fetchall()

    best, best_score = None, 0
    for row in rows:
        section = row["section"]
        if locator:
            prefix = "Page " if locator[1].lower() == "page" else ""
            if not re.match(rf"^{prefix}{re.escape(locator[2])}(?:\s|$)", section, re.I):
                continue
        elif section == "Overview" or ID_RE.match(section) or "revision history" in section.casefold():
            continue
        score = len(terms & evidence_terms(row["body"])) + len(terms & evidence_terms(section))
        if score > best_score or (locator and best is None):
            best, best_score = row, score
    return dict(best) if best is not None else None


def collect_references(db: sqlite3.Connection, document_id: str, sections: dict[str, str]) -> list[dict]:
    known = {row["id"]: row["revision"] for row in db.execute("SELECT id, revision FROM documents")}
    mentions: dict[str, list[dict]] = {}
    for section, body in sections.items():
        for line in [section, *body.splitlines()]:
            for sentence in SENTENCE_BREAK.split(line):
                for match in REF_RE.finditer(sentence):
                    ref_id = match.group(1).upper()
                    if ref_id == document_id:
                        continue
                    start = max(0, match.start() - 400)
                    citation = {
                        "section": section,
                        "draft_text": sentence[start:start + 1000],
                        "mentioned_revision": cited_revision(match),
                    }
                    group = mentions.setdefault(ref_id, [])
                    if citation not in group:
                        group.append(citation)

    references = []
    for ref_id, citations in sorted(mentions.items()):
        indexed_rev = known.get(ref_id)
        specified = sorted({cite["mentioned_revision"] for cite in citations if cite["mentioned_revision"]})
        if indexed_rev is None:
            state = "not in released library"
        elif any(value.casefold() != indexed_rev.casefold() for value in specified):
            state = "revision mismatch"
        else:
            state = "indexed"

        # Show explicitly versioned citations first. The status above still covers every occurrence.
        examples = sorted(citations, key=lambda cite: not cite["mentioned_revision"])[:3]
        for cite in examples:
            cite["evidence"] = reference_evidence(db, ref_id, cite["draft_text"]) if indexed_rev else None
            expected = cite["mentioned_revision"]
            cite["can_review"] = bool(
                cite["evidence"] and (expected is None or expected.casefold() == indexed_rev.casefold())
            )
        references.append({
            "document_id": ref_id, "state": state, "mentioned_revisions": specified,
            "indexed_revision": indexed_rev, "citations": examples, "citation_count": len(citations),
        })
    return references


def audit_candidate(filename: str, content: bytes) -> dict:
    safe_name = Path(filename).name
    if not re.match(r"^QP-\d{2}.*\.docx$", safe_name, re.I):
        raise ValueError("Upload a QP-xx Word procedure (.docx) with its ID in the filename")
    if not content or len(content) > MAX_UPLOAD_BYTES:
        raise ValueError("Choose a non-empty DOCX up to 10 MB")
    doc_id = re.match(r"^(QP-\d{2})", safe_name, re.I).group(1).upper()
    try:
        candidate_blocks = docx_blocks(io.BytesIO(content))
    except Exception as exc:
        raise ValueError("The uploaded file could not be read as a DOCX") from exc
    if not candidate_blocks:
        raise ValueError("The uploaded DOCX contains no extractable text")
    first_text = " ".join(text for text, _ in candidate_blocks[:8])
    internal_id = ID_RE.search(first_text)
    warnings = []
    if internal_id and internal_id.group(1).upper() != doc_id:
        warnings.append(f"Filename says {doc_id}, but the opening text mentions {internal_id.group(1).upper()}; verify identity manually.")

    if not DB_PATH.is_file():
        raise FileNotFoundError("The released procedure index is unavailable")
    candidate_sections = section_map(candidate_blocks)
    with sqlite3.connect(f"{DB_PATH.resolve().as_uri()}?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        baseline = db.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
        references = collect_references(db, doc_id, candidate_sections)
    candidate_rev, _, candidate_rank = revision(Path(safe_name))
    changes = []
    baseline_info = None
    if baseline:
        if "blocks_json" in baseline.keys() and baseline["blocks_json"]:
            baseline_blocks = json.loads(baseline["blocks_json"])
        else:
            baseline_file = SOURCE_DIR / baseline["source_file"]
            if not baseline_file.is_file():
                raise FileNotFoundError("The indexed baseline source file is unavailable")
            baseline_content = baseline_file.read_bytes()
            if hashlib.sha256(baseline_content).hexdigest() != baseline["sha256"]:
                raise FileNotFoundError("The baseline source changed after ingestion. Rebuild the index.")
            baseline_blocks = docx_blocks(io.BytesIO(baseline_content))
        baseline_rev, _, baseline_rank = revision(Path(baseline["source_file"]))
        baseline_info = {"filename": baseline["source_file"], "revision": baseline_rev}
        if candidate_rank <= baseline_rank:
            warnings.append("The candidate filename does not indicate a newer revision than the indexed baseline.")
        old = section_map(baseline_blocks)
        new = candidate_sections
        for name in dict.fromkeys([*old, *new]):
            before, after = old.get(name, ""), new.get(name, "")
            if before == after:
                continue
            status = "added" if not before else "removed" if not after else "changed"
            delta = list(difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=0))
            removed = [line[1:] for line in delta[2:] if line.startswith("-")]
            added = [line[1:] for line in delta[2:] if line.startswith("+")]
            changes.append({
                "section": name,
                "status": status,
                "before": before[:420] + ("…" if len(before) > 420 else ""),
                "after": after[:420] + ("…" if len(after) > 420 else ""),
                "diff": "\n".join(delta[2:14]),
                "removed_lines": removed[:8],
                "added_lines": added[:8],
                "lines_truncated": len(removed) > 8 or len(added) > 8,
            })
    else:
        warnings.append(f"No released baseline exists for {doc_id}. References were checked, but a revision comparison is unavailable.")

    counts = {state: sum(item["status"] == state for item in changes)
              for state in ("added", "removed", "changed")}
    return {
        "document_id": doc_id,
        "baseline": baseline_info,
        "candidate": {"filename": safe_name, "revision": candidate_rev},
        "counts": counts,
        "changes": changes[:35],
        "changes_truncated": len(changes) > 35,
        "references": references,
        "warnings": warnings,
        "decision": "Review required — this comparison is not an approval or compliance determination.",
    }
