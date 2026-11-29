# Procedure Compass — Track B hackathon prototype

A small, source-grounded chat and candidate-revision comparison over the fictitious Avonbrook Precision Works quality procedures. It borrows the **architecture pattern** of ISO Recall—controlled source selection → extraction → SQLite search/vector index → cited answer—but is independent code and data. Chat history is kept only in the browser tab and disappears on refresh. There is no user account or conversation database.

## Run on a host with the private data bundle

Clone this repository and copy the **`data/` folder** from the separate `track3-host-data` bundle into the checkout next to `app.py`:

```text
khacks-track3/
  app.py
  .env.example
  data/
    procedures.sqlite
    QP-04_Nonconformity_and_Corrective_Action_RevB_DRAFT_DEMO.docx
    procedures/
      QP-*.docx
      Welding/WPDS-07_Rev2.pdf
```

Use Python 3.12 and run these commands from the checkout:

```text
python -m pip install -r requirements.txt
python -m uvicorn app:app --host 127.0.0.1 --port 8765
```

Open `http://127.0.0.1:8765/`. The supplied SQLite index already contains seven released procedures and 76 embeddings. Both audit examples run from the bundle without rebuilding. For a server behind a reverse proxy, bind Uvicorn to `0.0.0.0` and use the port your host expects.

For AI features, copy `.env.example` to `.env`, set `SPUR_API_KEY` to your own key, and restart the app. You can also set it in the host’s server environment. Keep the bundle and `.env` off GitHub.

### Rebuild from the supplied procedures

The app detects `data/procedures/` automatically. For another location, set `AVONBROOK_PROCEDURES_DIR` to the supplied Avonbrook `06_Quality/Procedures` folder. In the original hackathon layout, a folder named `track3-docs` next to the checkout is also detected. Set `PROCEDURE_DB` if you need to store the SQLite index outside `data/procedures.sqlite`.

Run `python ingest.py` to rebuild the index and `python make_demo_candidate.py` to regenerate the QP-04 Rev B draft. Run ingestion with the Spur key configured to generate vectors. Without a key, the rebuilt index uses SQLite keyword search.

The app works in clearly labelled **search-only mode** without a key. Chat and optional audit review use `spur-qwen2.5-7b`, and semantic search uses `spur-embed`. Override `SPUR_CHAT_MODEL` or `SPUR_EMBED_MODEL` if the account's model catalog differs. The [Spur API](https://ai.spuric.com/docs) is OpenAI-compatible at `https://ai.spuric.com/v1`. Check `GET /v1/models` for the model IDs available to your key.

## Demo walkthrough

1. Ask Recall who attaches the red HOLD tag and opens an NCR under QP-04. Open the citation to see released Rev A and the source passage.
2. Run the QP-04 revision audit to see changed sections and revision mismatches. Expand QP-12 and ask for an AI check to see the difference between a matching revision and a passage that supports the draft’s claim.
3. Run the QP-01 new document audit. Expand QP-14 to see that it appears in a numbering example and has no entry in the released index.

Click an answer citation or source card to read the indexed passage and see its released revision, filename, and section or PDF page.

Open **Compare a revision** for two examples. **Run new revision demo** compares released QP-04 Rev A with a sample Rev B draft and shows matching, mismatched and missing references. **Run new document demo** checks references in the supplied QP-01 draft v0.2. QP-01 has no released baseline, so this example shows a reference check without a section comparison.

The same audit accepts a candidate `QP-xx*.docx` through the file picker or drop area. It compares extracted text by section against the indexed released baseline and checks cited procedure IDs and exact revision labels. When a baseline is unavailable, it still checks references. Uploads are processed in memory. A reviewer checks whether the cited content supports the proposed step and reviews formatting, images and approval.

Expand a reference to compare the draft wording with a passage from the released procedure. A cited section or PDF page narrows the lookup when specified. Select **Check support with AI** to send the selected draft wording and released passage to Spur for a second opinion. The initial audit and evidence lookup work locally without inference. The optional check applies to the selected passage and leaves the release decision with the reviewer.

## Scope and revision policy

Only released `QP-*.docx` and canonical `WPDS-*.pdf` files under the supplied `06_Quality/Procedures` folder are indexed. For this mock dataset, an explicit `Rev` filename without `DRAFT` is the release indicator. A production system should read approval status from its document register. The WPDS shop copy, drafts, manuals, records, HR files, supplier files, and ISO standard PDFs are excluded from the index. The source filenames and exact revisions are shown with every retrieved passage. The original documents and generated index are kept in the separate data bundle and ignored by Git.

When multiple released revisions of one procedure exist, ingestion selects the newest recognized revision. To keep an older released baseline for the audit demo, run `python ingest.py --hold-back QP-04` (replace the ID as needed); this selects the previous supplied released revision **only if one exists**. In the current supplied procedure folder, each ID has just one revision. QP-01, QP-02, QP-08, and QP-10 are draft-only and are excluded from chat and the library; they can be uploaded to the audit screen for a reference check, which clearly reports that no released comparison baseline exists. No revision is fabricated or silently mislabelled.

## Architecture

```text
Private Avonbrook procedure folder (DOCX/PDF)
  → deterministic ID/revision selection + section extraction
  → SQLite documents/chunks + FTS5 + optional embedding vectors
  → FastAPI retrieval and Spur chat completion
  → browser-only conversation with numbered source passages
```

SQLite stores vectors as JSON for a tiny corpus and scores them in Python. This intentionally avoids a separate vector service. The API never sends the Spur key to the browser. The demo does not serve the raw dataset files for download. Answers are research assistance, not an ISO 9001 compliance determination; a quality professional remains responsible for decisions.

## What we'd build next

- **Jump from a passage to the original document.** Extend the citation viewer so authorized reviewers can open the controlled file at the cited PDF page or the corresponding section in a Word or Markdown procedure.
- **Create and revise procedures in the app.** Make Procedure Compass the controlled place to start a new procedure or revise a released one. Let authors edit the draft, record why it changed, and rerun the comparison and reference checks as they work. Track the review and sign-off, and publish the approved revision to Recall after a human reviewer releases it.
- **Store procedure text as versioned Markdown.** Keep approved procedures and their linked images in a controlled Git repository, with metadata for document ID, revision, status, and owner, plus stable section links. Generate the PDF view from the same approved Markdown and index that revision so agents can retrieve and cite it.
- **Expand audit checks and storage.** Check cited sections and related evidence such as inspection, training, and calibration records. Add paragraph and cell comparisons, image change detection, and optional AI summaries for reviewers. Move the document registry, revision history, and embeddings from SQLite to PostgreSQL with pgvector as the collection grows.

## Deploy to Vercel

Run `python prepare_vercel.py` from a checkout with the private data bundle, or after rebuilding the index and generating the sample draft. It prints an ignored staging folder that contains the application, read-only SQLite snapshot and the two audit examples. Run the Vercel CLI from that folder. The snapshot and drafts are server files and have no download routes. The procedure archive and local `.env` are excluded from the staging folder.

Sign in with `npx vercel@latest login`, link the stage with `npx vercel@latest link`, and set `SPUR_API_KEY` as a sensitive server environment variable in the Vercel project. Run `npx vercel@latest deploy --prod` and use the public production domain in the submission. The frontend calls relative `/api/` URLs, so the page and API use the same origin under any deployment hostname. The hosted upload limit is 4 MB to fit Vercel's request cap. The local limit is 10 MB.
