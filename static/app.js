const list = document.querySelector('#document-list');
const messages = document.querySelector('#messages');
const welcome = document.querySelector('#welcome');
const form = document.querySelector('#chat-form');
const question = document.querySelector('#question');
const send = document.querySelector('#send');
const statusPill = document.querySelector('#service-status');
const banner = document.querySelector('#banner');
const sourceDialog = document.querySelector('#source-dialog');
const turns = []; // Browser memory only; refresh clears this conversation.
let busy = false;

function element(tag, className, content) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (content != null) node.textContent = content;
  return node;
}

function showBanner(text) {
  banner.textContent = text || '';
  banner.hidden = !text;
}

async function getJson(path, options = {}) {
  const response = await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...options });
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try { detail = (await response.json()).detail || detail; } catch (_) {}
    throw new Error(detail);
  }
  return response.json();
}

function renderDocuments(items) {
  list.replaceChildren();
  document.querySelector('#doc-count').textContent = String(items.length);
  for (const doc of items) {
    const row = element('div', 'doc-row');
    row.title = `${doc.id} · ${doc.source_file}`;
    row.appendChild(element('span', 'doc-icon', '▤'));
    const main = element('span', 'doc-main');
    main.appendChild(element('strong', '', `${doc.id} · ${doc.title}`));
    main.appendChild(element('small', '', `${doc.revision} · indexed release`));
    row.appendChild(main);
    list.appendChild(row);
  }
}

async function initialize() {
  try {
    const [status, documents] = await Promise.all([getJson('/api/status'), getJson('/api/documents')]);
    renderDocuments(documents.documents);
    document.querySelector('#audit-example').hidden = !status.audit_demo_ready;
    document.querySelector('#audit-new-document').hidden = !status.new_document_demo_ready;
    auditUploadLimitMb = status.audit_upload_limit_mb ?? auditUploadLimitMb;
    document.querySelector('#audit-upload-limit').textContent = `${auditUploadLimitMb} MB maximum`;
    statusPill.textContent = status.ready ? `${status.documents} released procedures indexed` : 'Index unavailable';
    statusPill.classList.toggle('offline', !status.ready);
    if (!status.chat_enabled) showBanner('Search-only mode · Set SPUR_API_KEY on the server for AI-written answers.');
    else if (!status.embedded) showBanner('AI chat is ready. Re-run ingestion with the Spur key to enable semantic search.');
  } catch (error) {
    statusPill.textContent = 'Index unavailable';
    statusPill.classList.add('offline');
    list.replaceChildren(element('p', 'library-empty', 'Run python ingest.py to index the procedures.'));
    showBanner(error.message);
  }
}

function openSource(source) {
  sourceDialog.querySelector('#source-dialog-revision').textContent = `RELEASED PROCEDURE · ${source.document_id} · ${source.revision}`;
  sourceDialog.querySelector('#source-dialog-title').textContent = source.title;
  sourceDialog.querySelector('#source-dialog-file').textContent = source.source_file;
  sourceDialog.querySelector('#source-dialog-section').textContent = source.section;
  sourceDialog.querySelector('#source-dialog-passage').textContent = source.passage ?? source.snippet;
  sourceDialog.showModal();
}

function renderAnswer(bubble, answer, sources) {
  const byNumber = new Map(sources.map(source => [source.number, source]));
  bubble.replaceChildren();
  let cursor = 0;
  for (const match of answer.matchAll(/\[(\d+)\]/g)) {
    const source = byNumber.get(Number(match[1]));
    if (!source) continue;
    bubble.append(answer.slice(cursor, match.index));
    const citation = element('button', 'inline-citation', match[0]);
    citation.type = 'button';
    citation.setAttribute('aria-label', `Open source ${source.number}, ${source.document_id}, ${source.section}`);
    citation.addEventListener('click', () => openSource(source));
    bubble.appendChild(citation);
    cursor = match.index + match[0].length;
  }
  bubble.append(answer.slice(cursor));
}

function renderSources(sources) {
  const grid = element('div', 'sources');
  for (const source of sources) {
    const card = element('button', 'source source-open');
    card.type = 'button';
    card.addEventListener('click', () => openSource(source));
    const head = element('span', 'source-head');
    head.appendChild(element('span', '', `[${source.number}] ${source.document_id}`));
    head.appendChild(element('span', '', source.revision));
    card.appendChild(head);
    card.appendChild(element('span', 'source-title', source.title));
    card.appendChild(element('span', 'source-section', source.section));
    card.appendChild(element('span', 'source-snippet', source.snippet));
    card.appendChild(element('span', 'source-file', 'Open passage ↗'));
    grid.appendChild(card);
  }
  return grid;
}

function addMessage(role, content) {
  welcome.hidden = true;
  const row = element('article', `message ${role}`);
  const stack = element('div', 'message-stack');
  if (role === 'assistant') {
    row.appendChild(element('span', 'message-avatar', '✳'));
    stack.appendChild(element('div', 'answer-meta', 'PROCEDURE COMPASS'));
  }
  stack.appendChild(element('div', 'bubble', content));
  row.appendChild(stack);
  messages.appendChild(row);
  row.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  return row;
}

async function ask(text) {
  const content = text.trim();
  if (!content || busy) return;
  busy = true;
  send.disabled = true;
  question.value = '';
  showBanner('');
  addMessage('user', content);
  const previous = turns.slice(-6);
  turns.push({ role: 'user', content });
  const pending = addMessage('assistant', 'Searching the indexed procedures');
  pending.classList.add('thinking');
  try {
    const data = await getJson('/api/chat', {
      method: 'POST', body: JSON.stringify({ question: content, history: previous }),
    });
    pending.classList.remove('thinking');
    renderAnswer(pending.querySelector('.bubble'), data.answer, data.sources ?? []);
    pending.querySelector('.answer-meta').textContent = `PROCEDURE COMPASS · ${data.retrieval_mode}${data.model ? ` · ${data.model}` : ''}`;
    if (data.sources?.length) pending.querySelector('.message-stack').appendChild(renderSources(data.sources));
    if (data.warning) pending.querySelector('.message-stack').appendChild(element('p', 'message-warning', data.warning));
    turns.push({ role: 'assistant', content: data.answer });
  } catch (error) {
    pending.classList.remove('thinking');
    pending.querySelector('.bubble').textContent = `I couldn't complete that request: ${error.message}`;
    if (!question.value) question.value = content;
  } finally {
    busy = false;
    send.disabled = false;
    question.focus();
  }
}

form.addEventListener('submit', event => {
  event.preventDefault();
  ask(question.value);
});
question.addEventListener('keydown', event => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    ask(question.value);
  }
});
document.querySelectorAll('.prompt').forEach(button => button.addEventListener('click', () => ask(button.dataset.question)));
document.querySelector('#new-chat').addEventListener('click', () => {
  if (busy) return;
  turns.length = 0;
  messages.replaceChildren();
  document.querySelector('#audit-panel').hidden = true;
  messages.hidden = false;
  document.querySelector('#composer-wrap').hidden = false;
  welcome.hidden = false;
  question.value = '';
  question.focus();
});

const auditPanel = document.querySelector('#audit-panel');
const auditResult = document.querySelector('#audit-result');
const auditInput = document.querySelector('#audit-file');
const auditSubmit = document.querySelector('#audit-submit');
const demoButtons = document.querySelectorAll('[data-audit-demo]');
let selectedAuditFile = null;
let auditUploadLimitMb = 10;

function openAudit() {
  welcome.hidden = true;
  messages.hidden = true;
  document.querySelector('#composer-wrap').hidden = true;
  auditPanel.hidden = false;
  auditPanel.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function closeAudit() {
  auditPanel.hidden = true;
  messages.hidden = false;
  document.querySelector('#composer-wrap').hidden = false;
  welcome.hidden = turns.length > 0;
  question.focus();
}

document.querySelector('#audit-launch').addEventListener('click', openAudit);
document.querySelector('#audit-promo').addEventListener('click', openAudit);
document.querySelector('#audit-back').addEventListener('click', closeAudit);
auditInput.addEventListener('change', () => {
  selectedAuditFile = auditInput.files?.[0] || null;
  document.querySelector('#drop-title').textContent = selectedAuditFile?.name || 'Choose or drop a QP .docx file';
});
const dropZone = document.querySelector('#drop-zone');
dropZone.addEventListener('dragover', event => { event.preventDefault(); dropZone.classList.add('dragging'); });
dropZone.addEventListener('dragleave', () => dropZone.classList.remove('dragging'));
dropZone.addEventListener('drop', event => {
  event.preventDefault();
  dropZone.classList.remove('dragging');
  selectedAuditFile = event.dataTransfer?.files?.[0] || null;
  document.querySelector('#drop-title').textContent = selectedAuditFile?.name || 'Choose or drop a QP .docx file';
});

function addAIReview(container, ref, citation) {
  const button = element('button', 'audit-ai-button', 'Check support with AI');
  button.type = 'button';
  const result = element('div', 'audit-ai-result');
  result.setAttribute('role', 'status');
  button.addEventListener('click', async () => {
    button.disabled = true;
    result.textContent = 'Checking the claim against the released passage…';
    try {
      const review = await getJson('/api/audit/reference-check', {
        method: 'POST',
        body: JSON.stringify({
          document_id: ref.document_id,
          indexed_revision: ref.indexed_revision,
          draft_text: citation.draft_text,
        }),
      });
      const label = {supports: 'Supported by this passage', conflicts: 'Conflicts with this passage',
        'insufficient evidence': 'This passage is insufficient'}[review.verdict];
      result.replaceChildren(element('strong', '', label), element('span', '', review.reason));
      if (review.quote) result.appendChild(element('blockquote', '', review.quote));
    } catch (error) {
      result.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
  container.append(button, result);
}

function renderAuditReferences(references, aiAvailable) {
  const refs = element('div', 'audit-references');
  for (const ref of references) {
    const item = element('details', 'audit-reference-details');
    const header = element('summary', `audit-ref ${ref.state.replaceAll(' ', '-')}`);
    const cited = ref.mentioned_revisions.length ? ` · cited ${ref.mentioned_revisions.join(', ')}` : '';
    const available = ref.indexed_revision ? ` · released ${ref.indexed_revision}` : '';
    const status = ref.state === 'indexed' ? 'found in released library' : ref.state;
    header.append(element('strong', '', ref.document_id), element('span', '', status + available + cited));
    item.appendChild(header);
    for (const citation of ref.citations) {
      const example = element('div', 'audit-evidence');
      const pair = element('div', 'audit-evidence-pair');
      const draft = element('div', 'audit-evidence-side');
      draft.append(element('strong', '', `Draft · ${citation.section}`), element('p', '', citation.draft_text));
      const release = element('div', 'audit-evidence-side');
      const passage = citation.evidence;
      if (passage) {
        const version = citation.can_review ? 'Released evidence' : 'Available revision for comparison';
        release.append(
          element('strong', '', `${version} · ${ref.document_id} ${passage.revision} · ${passage.section}`),
          element('small', '', passage.source_file),
          element('p', '', passage.body),
        );
      } else {
        const message = ref.indexed_revision
          ? 'No matching passage was found in the released index.'
          : 'No released procedure is available for this reference.';
        release.append(element('strong', '', 'Released evidence'), element('p', '', message));
      }
      pair.append(draft, release);
      example.appendChild(pair);
      if (citation.can_review && aiAvailable) addAIReview(example, ref, citation);
      item.appendChild(example);
    }
    if (ref.citation_count > ref.citations.length) {
      item.appendChild(element('p', 'audit-empty', `Showing ${ref.citations.length} of ${ref.citation_count} distinct mentions.`));
    }
    refs.appendChild(item);
  }
  return refs;
}

function renderAudit(data) {
  auditResult.replaceChildren();
  const hero = element('div', 'audit-summary');
  const auditLabel = {
    revision: 'NEW REVISION DEMO',
    'new-document': 'NEW DOCUMENT DEMO',
  }[data.example] ?? 'CANDIDATE REVIEW';
  hero.appendChild(element('div', 'eyebrow accent', `${data.document_id} · ${auditLabel}`));
  hero.appendChild(element('h3', '', data.baseline ? `${data.baseline.revision} → ${data.candidate.revision}` : `${data.candidate.revision} · no released baseline`));
  hero.appendChild(element('p', '', data.baseline ? `${data.counts.changed} changed · ${data.counts.added} added · ${data.counts.removed} removed sections` : 'Reference check only · revision comparison unavailable'));
  hero.appendChild(element('small', '', data.baseline ? `Baseline: ${data.baseline.filename} · Candidate: ${data.candidate.filename}` : `Candidate: ${data.candidate.filename}`));
  auditResult.appendChild(hero);
  auditResult.appendChild(element('p', 'audit-decision', data.decision));
  for (const warning of data.warnings) auditResult.appendChild(element('p', 'audit-warning', `⚠ ${warning}`));
  if (data.references.length) {
    auditResult.appendChild(element('h3', 'audit-subhead', 'Procedure references'));
    auditResult.appendChild(element('p', 'audit-empty', 'Open a reference to compare the draft wording with the released evidence.'));
    auditResult.appendChild(renderAuditReferences(data.references, data.ai_review_available));
  }
  if (data.baseline) auditResult.appendChild(element('h3', 'audit-subhead', 'Text changes by section'));
  if (data.baseline && !data.changes.length) auditResult.appendChild(element('p', 'audit-empty', 'No extracted text changes found. Check formatting and file metadata manually.'));
  for (const change of data.changes) {
    const card = element('article', 'change-card');
    const header = element('div', 'change-head');
    header.appendChild(element('strong', '', change.section));
    header.appendChild(element('span', `change-state ${change.status}`, change.status));
    card.appendChild(header);
    const pair = element('div', 'change-pair');
    for (const [label, lines] of [['RELEASED TEXT', change.removed_lines], ['CANDIDATE TEXT', change.added_lines]]) {
      if (!lines?.length) continue;
      const side = element('div', 'change-side');
      side.appendChild(element('small', '', label));
      side.appendChild(element('p', '', lines.join('\n\n')));
      pair.appendChild(side);
    }
    card.appendChild(pair);
    if (change.lines_truncated) card.appendChild(element('p', 'audit-warning', 'Showing the first eight changed lines on each side.'));
    auditResult.appendChild(card);
  }
  if (data.changes_truncated) auditResult.appendChild(element('p', 'audit-warning', 'More changes exist; this demo displays the first 35 sections.'));
}

async function runAudit(url, options) {
  auditSubmit.disabled = true;
  demoButtons.forEach(button => { button.disabled = true; });
  auditResult.replaceChildren(element('p', 'audit-empty', 'Checking the candidate against the released library…'));
  try {
    const data = await getJson(url, options);
    renderAudit(data);
    auditResult.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  } catch (error) {
    auditResult.replaceChildren(element('p', 'audit-warning', error.message));
  } finally {
    auditSubmit.disabled = false;
    demoButtons.forEach(button => { button.disabled = false; });
  }
}

demoButtons.forEach(button => button.addEventListener('click', () => {
  runAudit(`/api/audit/demo?example=${button.dataset.auditDemo}`, { method: 'POST' });
}));
document.querySelector('#audit-form').addEventListener('submit', event => {
  event.preventDefault();
  const file = selectedAuditFile || auditInput.files?.[0];
  if (!file || file.size > auditUploadLimitMb * 1024 * 1024) {
    const message = file ? `Choose a DOCX up to ${auditUploadLimitMb} MB.` : 'Choose a candidate DOCX first.';
    auditResult.replaceChildren(element('p', 'audit-warning', message));
    return;
  }
  runAudit(`/api/audit?filename=${encodeURIComponent(file.name)}`, {
    method: 'POST', headers: { 'Content-Type': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' }, body: file,
  });
});
initialize();
