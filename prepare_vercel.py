"""Stage a clean deployment directory with server-side demo data."""

import shutil
import sqlite3
import tempfile
from pathlib import Path

from audit import DEMO_PATH, new_document_demo_path
from ingest import DB_PATH, ROOT


def prepare() -> None:
    if not DB_PATH.is_file() or not DEMO_PATH.is_file():
        raise SystemExit("Run python ingest.py and python make_demo_candidate.py first.")
    new_document = new_document_demo_path()
    if not new_document.is_file():
        raise SystemExit("The supplied QP-01 draft is missing from the procedures folder.")
    with sqlite3.connect(f"{DB_PATH.resolve().as_uri()}?mode=ro", uri=True) as db:
        columns = {column[1] for column in db.execute("PRAGMA table_info(documents)")}
        if "blocks_json" not in columns:
            raise SystemExit("Run python ingest.py to add the portable audit baseline.")
        baseline = db.execute("SELECT revision, blocks_json FROM documents WHERE id = 'QP-04'").fetchone()
        if not baseline or baseline[0] != "Rev A" or not baseline[1]:
            raise SystemExit("The QP-04 Rev A demo baseline is missing from the index.")

    destination = Path(tempfile.mkdtemp(prefix="vercel-", dir=ROOT / "data"))
    (destination / "data").mkdir()
    for name in ("app.py", "audit.py", "ingest.py", "requirements.txt", "vercel.json"):
        shutil.copy2(ROOT / name, destination / name)
    shutil.copytree(ROOT / "static", destination / "static")
    shutil.copy2(DB_PATH, destination / "data" / "procedures.sqlite")
    for sample in (DEMO_PATH, new_document):
        shutil.copy2(sample, destination / "data" / sample.name)
    print(destination)


if __name__ == "__main__":
    prepare()
