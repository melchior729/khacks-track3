"""Index only Avonbrook procedure files into a small, rebuildable SQLite store."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph


ROOT = Path(__file__).resolve().parent


def load_local_env() -> None:
    """Allow a gitignored .env for a one-machine demo; never print its values."""
    env_file = ROOT / ".env"
    if not env_file.is_file():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        if re.fullmatch(r"[A-Z][A-Z0-9_]*", name):
            os.environ.setdefault(name, value.strip().strip('"').strip("'"))


load_local_env()
PACKAGED_SOURCE = ROOT / "data" / "procedures"
EVENT_SOURCE = ROOT.parent / "track3-docs" / "fabieworks" / "Avonbrook" / "06_Quality" / "Procedures"
DEFAULT_SOURCE = PACKAGED_SOURCE if PACKAGED_SOURCE.is_dir() else EVENT_SOURCE
DB_PATH = Path(os.getenv("PROCEDURE_DB", str(ROOT / "data" / "procedures.sqlite")))
SOURCE_DIR = Path(os.getenv("AVONBROOK_PROCEDURES_DIR", str(DEFAULT_SOURCE)))
SPUR_BASE_URL = os.getenv("SPUR_BASE_URL", "https://ai.spuric.com/v1").rstrip("/")
SPUR_EMBED_MODEL = os.getenv("SPUR_EMBED_MODEL", "spur-embed")
DOC_ID_RE = re.compile(r"^(QP-\d+|WPDS-\d+)", re.I)
SECTION_RE = re.compile(r"^\d+(?:\.\d+)*\s+\S")


def revision(file: Path) -> tuple[str, str, tuple[int, ...]]:
    name = file.stem
    is_draft = "DRAFT" in name.upper()
    match = re.search(r"_Rev([A-Z]|\d+)(?:_|$)", name, re.I)
    if match:
        value = match.group(1).upper()
        rank = (2, int(value) if value.isdigit() else ord(value) - ord("A") + 1)
        return f"Rev {value}" + (" (draft)" if is_draft else ""), "draft" if is_draft else "revisioned", rank
    match = re.search(r"_v(\d+)[-_](\d+)", name, re.I)
    if match:
        major, minor = int(match.group(1)), int(match.group(2))
        return f"v{major}.{minor}", "draft", (1, major, minor)
    if is_draft:
        return "Draft (unversioned)", "draft", (0,)
    return "Unspecified", "unknown", (-1,)


def select_sources(source_dir: Path, hold_back: set[str]) -> tuple[list[Path], list[str]]:
    if not source_dir.is_dir():
        raise FileNotFoundError(f"Procedure source folder not found: {source_dir}")
    candidates = list(source_dir.glob("QP-*.docx"))
    candidates += [p for p in source_dir.rglob("WPDS-*.pdf") if "shopcopy" not in p.stem.lower()]
    groups: dict[str, list[Path]] = {}
    for file in candidates:
        match = DOC_ID_RE.match(file.name)
        if match:
            groups.setdefault(match.group(1).upper(), []).append(file)
    selected, notes = [], []
    for doc_id, files in sorted(groups.items()):
        released = [file for file in files if revision(file)[1] == "revisioned"]
        if not released:
            notes.append(f"{doc_id}: no released revision; excluded {len(files)} draft/unknown file(s)")
            continue
        released.sort(key=lambda p: (revision(p)[2], p.name.casefold()), reverse=True)
        index = 1 if doc_id in hold_back and len(released) > 1 else 0
        if doc_id in hold_back and len(released) == 1:
            notes.append(f"{doc_id}: only one released revision; cannot hold back an older one")
        selected.append(released[index])
        if len(files) > 1:
            notes.append(f"{doc_id}: selected {released[index].name}; excluded {len(files)-1} other revision(s) or draft(s)")
    return selected, notes


def docx_blocks(file: Path) -> list[tuple[str, str]]:
    document = Document(file)
    result: list[tuple[str, str]] = []
    for child in document.element.body.iterchildren():
        if child.tag.endswith("}p"):
            paragraph = Paragraph(child, document)
            text = " ".join(paragraph.text.split())
            if text:
                style = paragraph.style.name if paragraph.style else ""
                result.append((text, "heading" if style.startswith("Heading") or SECTION_RE.match(text) else "text"))
        elif child.tag.endswith("}tbl"):
            table = Table(child, document)
            for row in table.rows:
                cells = [" ".join(cell.text.split()) for cell in row.cells]
                text = " | ".join(cell for cell in cells if cell)
                if text:
                    result.append((text, "text"))
    return result


def pdf_blocks(file: Path) -> list[tuple[str, str]]:
    from pypdf import PdfReader

    result = []
    for page_no, page in enumerate(PdfReader(str(file)).pages, 1):
        text = " ".join((page.extract_text() or "").split())
        if text:
            result.append((f"Page {page_no}", "heading"))
            result.append((text, "text"))
    return result


def make_chunks(blocks: list[tuple[str, str]], limit: int = 1250) -> list[tuple[str, str]]:
    chunks: list[tuple[str, str]] = []
    section, pieces, length = "Overview", [], 0

    def flush() -> None:
        nonlocal pieces, length
        if pieces:
            chunks.append((section, "\n".join(pieces)))
            pieces, length = [], 0

    for text, kind in blocks:
        if kind == "heading" and len(text) < 120:
            flush()
            section = text
            continue
        while text:
            room = limit - length
            if room < 180:
                flush()
                room = limit
            if len(text) <= room:
                pieces.append(text)
                length += len(text) + 1
                break
            cut = text.rfind(" ", 0, room)
            if cut < room // 2:
                cut = room
            pieces.append(text[:cut].strip())
            flush()
            text = text[cut:].strip()
    flush()
    return [(heading, body) for heading, body in chunks if len(body) >= 25]


def embed_texts(texts: list[str], api_key: str) -> list[list[float]]:
    import httpx

    vectors: list[list[float]] = []
    with httpx.Client(timeout=60) as client:
        for start in range(0, len(texts), 16):
            response = client.post(
                f"{SPUR_BASE_URL}/embeddings",
                headers={"Authorization": f"Bearer {api_key}"},
                json={"model": SPUR_EMBED_MODEL, "input": texts[start : start + 16]},
            )
            response.raise_for_status()
            data = sorted(response.json()["data"], key=lambda item: item["index"])
            vectors.extend(item["embedding"] for item in data)
    if len(vectors) != len(texts):
        raise ValueError("Embedding response count did not match the chunks")
    return vectors


def build_index(source_dir: Path = SOURCE_DIR, db_path: Path = DB_PATH, hold_back: set[str] | None = None) -> dict:
    hold_back = hold_back or set()
    files, notes = select_sources(source_dir, hold_back)
    if not files:
        raise ValueError("No released QP or WPDS procedure files were found")
    documents, chunks = [], []
    for file in files:
        doc_id = DOC_ID_RE.match(file.name).group(1).upper()
        rev, status, _ = revision(file)
        title = re.sub(r"_(?:Rev[A-Z0-9]+|DRAFT|v\d+[-_]\d+).*", "", file.stem, flags=re.I)
        title = title.removeprefix(doc_id + "_").replace("_", " ")
        blocks = docx_blocks(file) if file.suffix.lower() == ".docx" else pdf_blocks(file)
        selected_chunks = make_chunks(blocks)
        if not selected_chunks:
            notes.append(f"{file.name}: no searchable text extracted")
            continue
        baseline_blocks = json.dumps(blocks) if file.suffix.lower() == ".docx" else None
        documents.append((doc_id, title, rev, status, file.name,
                          hashlib.sha256(file.read_bytes()).hexdigest(), baseline_blocks))
        chunks.extend((doc_id, section, body) for section, body in selected_chunks)

    vectors: list[list[float] | None] = [None] * len(chunks)
    key = os.getenv("SPUR_API_KEY", "").strip()
    if key:
        try:
            vectors = embed_texts([f"{doc_id} {section}\n{body}" for doc_id, section, body in chunks], key)
        except Exception as exc:
            notes.append(f"Embedding unavailable ({type(exc).__name__}); SQLite full-text search remains available")
    else:
        notes.append("SPUR_API_KEY not set: indexed SQLite full-text search; embeddings can be added by re-running ingest")

    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as db:
        db.executescript("""
        DROP TABLE IF EXISTS chunk_fts;
        DROP TABLE IF EXISTS chunks;
        DROP TABLE IF EXISTS documents;
        CREATE TABLE documents (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, revision TEXT NOT NULL,
            status TEXT NOT NULL, source_file TEXT NOT NULL, sha256 TEXT NOT NULL,
            blocks_json TEXT, indexed_at TEXT NOT NULL
        );
        CREATE TABLE chunks (
            id INTEGER PRIMARY KEY, document_id TEXT NOT NULL, section TEXT NOT NULL,
            body TEXT NOT NULL, vector_json TEXT,
            FOREIGN KEY(document_id) REFERENCES documents(id)
        );
        CREATE VIRTUAL TABLE chunk_fts USING fts5(section, body, content='chunks', content_rowid='id');
        """)
        now = datetime.now(timezone.utc).isoformat()
        db.executemany("INSERT INTO documents VALUES (?,?,?,?,?,?,?,?)", [(*row, now) for row in documents])
        for (doc_id, section, body), vector in zip(chunks, vectors):
            cursor = db.execute(
                "INSERT INTO chunks(document_id,section,body,vector_json) VALUES (?,?,?,?)",
                (doc_id, section, body, json.dumps(vector) if vector is not None else None),
            )
            db.execute("INSERT INTO chunk_fts(rowid,section,body) VALUES (?,?,?)", (cursor.lastrowid, section, body))
        db.commit()
    return {"documents": len(documents), "chunks": len(chunks), "embedded": sum(v is not None for v in vectors), "notes": notes}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Index Avonbrook QP/WPDS procedures only")
    parser.add_argument("--hold-back", action="append", default=[], metavar="QP-01",
                        help="Use the previous supplied revision for this document ID, if one exists")
    args = parser.parse_args()
    print(json.dumps(build_index(hold_back={item.upper() for item in args.hold_back}), indent=2))
