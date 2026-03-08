// ─── State ────────────────────────────────────────────────────────────────────
let currentTab = 'issues';
let currentIssueFilter = 'pending';
let currentIssueId = null;

let issues = [];
let projects = [];
let accounts = [];
let templates = [];
let keywords = [];

// ─── Init ─────────────────────────────────────────────────────────────────────
async function init() {
  setupNav();
  setupMobile();

  await Promise.all([
    loadStats(),
    loadIssues(),
    loadProjects(),
    loadAccounts(),
    loadTemplates(),
    loadKeywords(),
  ]);

  loadAIStatus();

  // Auto-refresh every 30s
  setInterval(async () => {
    await loadStats();
    await loadIssues();
  }, 30000);

  // AI status refresh every 60s
  setInterval(loadAIStatus, 60000);
}

// ─── Navigation ───────────────────────────────────────────────────────────────
function setupNav() {
  document.querySelectorAll('[data-tab]').forEach(el => {
    el.addEventListener('click', () => switchTab(el.dataset.tab));
  });

  document.querySelectorAll('.filter-tab').forEach(btn => {
    btn.addEventListener('click', () => {
      currentIssueFilter = btn.dataset.filter;
      document.querySelectorAll('.filter-tab').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      renderIssues();
    });
  });
}

function switchTab(tab) {
  currentTab = tab;

  document.querySelectorAll('[data-tab]').forEach(el => {
    el.classList.toggle('active', el.dataset.tab === tab);
  });

  document.querySelectorAll('.panel').forEach(p => p.classList.remove('active'));
  const panel = document.getElementById(`panel-${tab}`);
  if (panel) panel.classList.add('active');

  if (tab === 'ai') { loadAIStatus(); loadAISettings(); }
}

// ─── Mobile sidebar ───────────────────────────────────────────────────────────
function setupMobile() {
  const hamburger = document.getElementById('hamburger');
  const sidebar = document.getElementById('sidebar');
  const overlay = document.getElementById('sidebarOverlay');

  function openSidebar() {
    sidebar.classList.add('open');
    overlay.classList.add('open');
  }

  function closeSidebar() {
    sidebar.classList.remove('open');
    overlay.classList.remove('open');
  }

  hamburger.addEventListener('click', openSidebar);
  overlay.addEventListener('click', closeSidebar);

  // Close sidebar when a nav item is clicked on mobile
  document.querySelectorAll('.nav-item').forEach(el => {
    el.addEventListener('click', () => {
      if (window.innerWidth <= 768) closeSidebar();
    });
  });
}

// ─── Stats ────────────────────────────────────────────────────────────────────
async function loadStats() {
  try {
    const data = await api('/api/stats');
    document.getElementById('stat-pending').textContent  = data.pending ?? 0;
    document.getElementById('stat-resolved').textContent = (data.approved ?? 0) + (data.completed ?? 0);
    document.getElementById('stat-projects').textContent = data.active_projects ?? 0;
    document.getElementById('stat-accounts').textContent = data.active_accounts ?? 0;

    const pending = data.pending ?? 0;
    updateBadge(pending);
  } catch (e) {
    console.error('loadStats:', e);
  }
}

function updateBadge(count) {
  const badge = document.getElementById('nav-badge');
  const bnavBadge = document.getElementById('bnav-badge');

  if (count > 0) {
    const label = count > 99 ? '99+' : String(count);
    badge.textContent = label;
    badge.classList.add('visible');
    if (bnavBadge) { bnavBadge.textContent = label; bnavBadge.classList.add('visible'); }
  } else {
    badge.classList.remove('visible');
    if (bnavBadge) bnavBadge.classList.remove('visible');
  }
}

// ─── Issues ───────────────────────────────────────────────────────────────────
async function loadIssues() {
  try {
    const data = await api('/api/issues');
    issues = data.issues || [];
    renderIssues();
  } catch (e) {
    console.error('loadIssues:', e);
  }
}

function renderIssues() {
  const container = document.getElementById('issues-list');
  const filtered = issues.filter(i => i.status === currentIssueFilter);

  if (filtered.length === 0) {
    container.innerHTML = `
      <div class="empty-state">
        <div class="empty-state-icon">📭</div>
        <div class="empty-state-title">No ${currentIssueFilter} issues</div>
        <div class="empty-state-sub">${currentIssueFilter === 'pending' ? 'The worker will detect new issues automatically' : 'Issues will appear here after you process them'}</div>
      </div>`;
    return;
  }

  container.innerHTML = filtered.map(issue => renderIssueCard(issue)).join('');
}

function renderIssueCard(issue) {
  const isPending = issue.status === 'pending';
  const typeClass = issue.is_urgent ? 'urgent' : (issue.issue_type || 'complaint');
  const conf = Math.round((issue.confidence || 0) * 100);
  const ago = timeAgo(issue.created_at);

  return `
    <div class="issue-card ${issue.is_urgent ? 'urgent' : ''}">
      <div class="issue-top">
        <span class="issue-author">@${esc(issue.tweet_author)}</span>
        <span class="badge ${typeClass}">${esc(issue.issue_type)}</span>
        ${issue.is_urgent ? '<span class="urgent-tag">🔥 Urgent</span>' : ''}
        <span class="confidence-pill">${conf}% confidence</span>
      </div>
      <p class="issue-text">${esc(issue.tweet_text)}</p>
      <div class="issue-bottom">
        <div class="issue-meta">
          <span class="issue-project">${esc(issue.project_handle)}</span>
          <span class="issue-time">${ago}</span>
        </div>
        <div class="issue-actions">
          <a href="${esc(issue.tweet_url)}" target="_blank" rel="noopener" class="btn-link">↗ View</a>
          ${isPending ? `
            <button class="btn btn-success" onclick="openActionModal(${issue.id})">↩ Reply</button>
            <button class="btn btn-ghost" onclick="justApprove(${issue.id})" title="Mark approved for AI learning without sending a response">✓ AI Learn</button>
            <button class="btn btn-danger" onclick="rejectIssue(${issue.id})">✗ Reject</button>
          ` : `<span class="badge ${issue.status}">${issue.status}</span>`}
        </div>
      </div>
    </div>`;
}

// ─── Projects ─────────────────────────────────────────────────────────────────
async function loadProjects() {
  try {
    const data = await api('/api/projects');
    projects = data.projects || [];
    renderProjects();
  } catch (e) {
    console.error('loadProjects:', e);
  }
}

function renderProjects() {
  const el = document.getElementById('projects-list');

  if (projects.length === 0) {
    el.innerHTML = `
      <div class="empty-state">
        <div class="empty-state-icon">📁</div>
        <div class="empty-state-title">No projects yet</div>
        <div class="empty-state-sub">Add a project to start monitoring Twitter mentions</div>
      </div>`;
    return;
  }

  el.innerHTML = projects.map(p => `
    <div class="list-card">
      <div class="list-card-icon">📁</div>
      <div class="list-card-body">
        <div class="list-card-title">${esc(p.name)}</div>
        <div class="list-card-sub">@${esc(p.handle)}${p.description ? ' · ' + esc(p.description) : ''}</div>
      </div>
      <div class="list-card-actions">
        <label class="toggle" title="${p.enabled ? 'Disable' : 'Enable'}">
          <input type="checkbox" ${p.enabled ? 'checked' : ''} onchange="toggleProject('${esc(p.handle)}', this.checked)">
          <span class="toggle-slider"></span>
        </label>
        <button class="btn btn-danger" onclick="deleteProject('${esc(p.handle)}')">Delete</button>
      </div>
    </div>`).join('');
}

async function addProject() {
  const name   = val('proj-name');
  const handle = val('proj-handle').replace(/^@/, '');
  const desc   = val('proj-desc');

  if (!name || !handle) return toast('Name and handle are required', 'error');

  try {
    await api('/api/projects', 'POST', { name, handle, description: desc });
    closeModal('overlay-project');
    clearInputs(['proj-name', 'proj-handle', 'proj-desc']);
    await loadProjects();
    await loadStats();
    toast('Project added', 'success');
  } catch (e) {
    toast(e.message || 'Failed to add project', 'error');
  }
}

async function toggleProject(handle, enabled) {
  try {
    await api(`/api/projects/${encodeURIComponent(handle)}`, 'PUT', { enabled: enabled ? 1 : 0 });
    await loadProjects();
    await loadStats();
  } catch (e) {
    toast('Failed to update project', 'error');
  }
}

async function deleteProject(handle) {
  if (!confirm(`Delete project @${handle}? This cannot be undone.`)) return;
  try {
    await api(`/api/projects/${encodeURIComponent(handle)}`, 'DELETE');
    await loadProjects();
    await loadStats();
    toast('Project deleted', 'success');
  } catch (e) {
    toast('Failed to delete project', 'error');
  }
}

// ─── Accounts ─────────────────────────────────────────────────────────────────
async function loadAccounts() {
  try {
    const data = await api('/api/accounts');
    accounts = data.accounts || [];
    renderAccounts();
  } catch (e) {
    console.error('loadAccounts:', e);
  }
}

function renderAccounts() {
  const el = document.getElementById('accounts-list');

  if (accounts.length === 0) {
    el.innerHTML = `
      <div class="empty-state">
        <div class="empty-state-icon">👤</div>
        <div class="empty-state-title">No accounts yet</div>
        <div class="empty-state-sub">Add a Twitter account to use for replying, quoting, or DMing</div>
      </div>`;
    return;
  }

  el.innerHTML = accounts.map(a => `
    <div class="list-card">
      <div class="list-card-icon">👤</div>
      <div class="list-card-body">
        <div class="list-card-title">@${esc(a.handle)}</div>
        <div class="list-card-sub">${a.proxy ? '🔒 Proxy configured' : 'No proxy'}</div>
      </div>
      <div class="list-card-actions">
        <label class="toggle">
          <input type="checkbox" ${a.enabled ? 'checked' : ''} onchange="toggleAccount('${esc(a.handle)}', this.checked)">
          <span class="toggle-slider"></span>
        </label>
        <button class="btn btn-danger" onclick="deleteAccount('${esc(a.handle)}')">Delete</button>
      </div>
    </div>`).join('');
}

async function addAccount() {
  const handle     = val('acc-handle').replace(/^@/, '');
  const auth_token = val('acc-auth-token');
  const ct0        = val('acc-ct0');
  const proxy      = val('acc-proxy');

  if (!handle || !auth_token || !ct0) return toast('Handle, auth_token and ct0 are required', 'error');

  try {
    await api('/api/accounts', 'POST', { handle, auth_token, ct0, proxy });
    closeModal('overlay-account');
    clearInputs(['acc-handle', 'acc-auth-token', 'acc-ct0', 'acc-proxy']);
    await loadAccounts();
    await loadStats();
    toast('Account added', 'success');
  } catch (e) {
    toast(e.message || 'Failed to add account', 'error');
  }
}

async function toggleAccount(handle, enabled) {
  try {
    await api(`/api/accounts/${encodeURIComponent(handle)}`, 'PUT', { enabled: enabled ? 1 : 0 });
    await loadAccounts();
  } catch (e) {
    toast('Failed to update account', 'error');
  }
}

async function deleteAccount(handle) {
  if (!confirm(`Delete account @${handle}?`)) return;
  try {
    await api(`/api/accounts/${encodeURIComponent(handle)}`, 'DELETE');
    await loadAccounts();
    await loadStats();
    toast('Account deleted', 'success');
  } catch (e) {
    toast('Failed to delete account', 'error');
  }
}

// ─── Templates ────────────────────────────────────────────────────────────────
async function loadTemplates() {
  try {
    const data = await api('/api/templates');
    templates = data.templates || [];
    renderTemplates();
  } catch (e) {
    console.error('loadTemplates:', e);
  }
}

function renderTemplates() {
  const el = document.getElementById('templates-list');

  if (templates.length === 0) {
    el.innerHTML = `
      <div class="empty-state">
        <div class="empty-state-icon">📝</div>
        <div class="empty-state-title">No templates yet</div>
        <div class="empty-state-sub">Add response templates to speed up your support workflow</div>
      </div>`;
    return;
  }

  el.innerHTML = templates.map(t => `
    <div class="template-card">
      <div class="template-header">
        <span class="template-name">${esc(t.name)}</span>
        <span class="badge ${esc(t.category)}">${esc(t.category)}</span>
      </div>
      <div class="template-content">${esc(t.content)}</div>
      <div class="template-footer">
        <button class="btn btn-danger" onclick="deleteTemplate(${t.id})">Delete</button>
      </div>
    </div>`).join('');
}

async function addTemplate() {
  const name     = val('tmpl-name');
  const category = val('tmpl-category');
  const content  = val('tmpl-content');

  if (!name || !content) return toast('Name and content are required', 'error');

  try {
    await api('/api/templates', 'POST', { name, category, content });
    closeModal('overlay-template');
    clearInputs(['tmpl-name', 'tmpl-content']);
    await loadTemplates();
    toast('Template added', 'success');
  } catch (e) {
    toast(e.message || 'Failed to add template', 'error');
  }
}

async function deleteTemplate(id) {
  if (!confirm('Delete this template?')) return;
  try {
    await api(`/api/templates/${id}`, 'DELETE');
    await loadTemplates();
    toast('Template deleted', 'success');
  } catch (e) {
    toast('Failed to delete template', 'error');
  }
}

// ─── Keywords ─────────────────────────────────────────────────────────────────
async function loadKeywords() {
  try {
    const data = await api('/api/keywords');
    keywords = data.keywords || [];
    renderKeywords();
  } catch (e) {
    console.error('loadKeywords:', e);
  }
}

function renderKeywords() {
  const container = document.getElementById('keywords-container');

  if (keywords.length === 0) {
    container.innerHTML = `
      <div class="empty-state">
        <div class="empty-state-icon">🔍</div>
        <div class="empty-state-title">No keywords yet</div>
        <div class="empty-state-sub">Add keywords to help the AI classify tweets correctly</div>
      </div>`;
    return;
  }

  const grouped = {};
  for (const kw of keywords) {
    if (!grouped[kw.category]) grouped[kw.category] = [];
    grouped[kw.category].push(kw);
  }

  const order = ['urgent', 'complaint', 'question', 'positive'];
  const sorted = order.filter(c => grouped[c]).concat(Object.keys(grouped).filter(c => !order.includes(c)));

  container.innerHTML = sorted.map(cat => `
    <div class="keywords-section" style="margin-bottom:16px">
      <div class="keywords-category-header">${esc(cat)}</div>
      <div class="keywords-chips" style="margin-top:8px">
        ${grouped[cat].map(kw => `
          <span class="keyword-chip ${esc(cat)}">
            ${esc(kw.keyword)}
            <button class="chip-remove" onclick="deleteKeyword(${kw.id})" title="Remove">×</button>
          </span>`).join('')}
      </div>
    </div>`).join('');
}

async function addKeyword() {
  const keyword  = val('kw-text').toLowerCase();
  const category = val('kw-category');

  if (!keyword) return toast('Please enter a keyword', 'error');

  try {
    await api('/api/keywords', 'POST', { keyword, category });
    closeModal('overlay-keyword');
    clearInputs(['kw-text']);
    await loadKeywords();
    await loadAIStatus();
    toast('Keyword added', 'success');
  } catch (e) {
    toast(e.message || 'Failed to add keyword', 'error');
  }
}

async function deleteKeyword(id) {
  try {
    await api(`/api/keywords/${id}`, 'DELETE');
    await loadKeywords();
    await loadAIStatus();
    toast('Keyword removed', 'success');
  } catch (e) {
    toast('Failed to delete keyword', 'error');
  }
}

// ─── Issue Actions ────────────────────────────────────────────────────────────
function openActionModal(issueId) {
  const issue = issues.find(i => i.id === issueId);
  if (!issue) return;

  currentIssueId = issueId;

  document.getElementById('action-author').textContent = `@${issue.tweet_author}`;
  document.getElementById('action-text').textContent = issue.tweet_text;

  // Populate template select
  const sel = document.getElementById('action-template');
  sel.innerHTML = '<option value="">— Select a template —</option>' +
    templates
      .filter(t => !issue.issue_type || t.category === issue.issue_type || t.category === 'complaint')
      .map(t => `<option value="${t.id}">${esc(t.name)} (${esc(t.category)})</option>`)
      .join('');

  document.getElementById('action-message').value = '';

  showModal('overlay-action');
}

function applyTemplate() {
  const issue = issues.find(i => i.id === currentIssueId);
  const templateId = parseInt(document.getElementById('action-template').value);
  if (!templateId || !issue) return;

  const tmpl = templates.find(t => t.id === templateId);
  if (!tmpl) return;

  const message = tmpl.content
    .replace(/{user}/g, issue.tweet_author)
    .replace(/{support}/g, 'support');

  document.getElementById('action-message').value = message;
}

async function sendAction() {
  const actionType = document.getElementById('action-type').value;
  const message    = document.getElementById('action-message').value.trim();

  if (!message) return toast('Please enter a message', 'error');

  const btn = document.getElementById('send-btn');
  btn.disabled = true;
  btn.textContent = 'Sending...';

  try {
    await api(`/api/issues/${currentIssueId}/action`, 'POST', {
      action_type: actionType,
      message
    });

    closeModal('overlay-action');
    await loadIssues();
    await loadStats();
    await loadAIStatus();
    toast('Response sent successfully', 'success');
  } catch (e) {
    toast(e.message || 'Failed to send response', 'error');
  } finally {
    btn.disabled = false;
    btn.textContent = '✓ Send Response';
  }
}

async function justApprove(id) {
  try {
    await api(`/api/issues/${id}/approve`, 'POST');
    await loadIssues();
    await loadStats();
    await loadAIStatus();
    toast('Approved for AI learning — no response sent', 'success');
  } catch (e) {
    toast(e.message || 'Failed to approve issue', 'error');
  }
}

async function rejectIssue(id) {
  if (!confirm('Reject this issue? This will teach the AI it was not relevant.')) return;

  try {
    await api(`/api/issues/${id}/reject`, 'POST', { reason: '' });
    await loadIssues();
    await loadStats();
    await loadAIStatus();
    toast('Issue rejected — AI updated', 'success');
  } catch (e) {
    toast('Failed to reject issue', 'error');
  }
}

// ─── AI Status ────────────────────────────────────────────────────────────────
async function loadAIStatus() {
  try {
    const [health, ai] = await Promise.all([
      api('/api/health'),
      api('/api/ai/status')
    ]);

    // Sidebar status dots
    setDot('dot-worker', health.worker_running ? 'green pulse' : 'red');
    document.getElementById('lbl-worker').textContent = `Worker: ${health.worker_running ? 'Running' : 'Stopped'}`;
    setDot('dot-telegram', health.telegram_connected ? 'green' : 'yellow');
    document.getElementById('lbl-telegram').textContent = `Telegram: ${health.telegram_connected ? 'Connected' : 'Disconnected'}`;

    // AI Status panel
    const indicator = document.getElementById('ai-indicator');
    const title     = document.getElementById('ai-status-title');
    const sub       = document.getElementById('ai-status-sub');

    const dbSamples    = ai.training_samples_in_db ?? 0;
    const minPerClass  = ai.min_samples_per_class  ?? 10;
    const baseModel    = ai.base_model   || 'all-MiniLM-L6-v2';
    const modelType    = ai.model_type   || 'sentence-transformers';

    if (ai.is_fitted) {
      indicator.className = 'ai-indicator trained';
      indicator.textContent = '✓';
      title.textContent = 'ML Model Active';
      sub.textContent = `${modelType} (${baseModel}) · trained on ${ai.total_samples} balanced examples · keywords as fallback`;
    } else if (dbSamples >= minPerClass) {
      indicator.className = 'ai-indicator untrained';
      indicator.textContent = '⟳';
      title.textContent = 'Ready to Train';
      sub.textContent = `${dbSamples} examples collected — need ${minPerClass} per issue type to activate ML. Click Retrain Now.`;
    } else {
      indicator.className = 'ai-indicator untrained';
      indicator.textContent = '⚠';
      title.textContent = 'Keyword-Only Mode';
      sub.textContent = `Smart ML activates when you have ${minPerClass} approved examples per issue type. Currently using keyword rules.`;
    }

    document.getElementById('ai-model-type').textContent  = ai.is_fitted ? `${modelType} · ${baseModel}` : 'Keyword rules only';
    document.getElementById('ai-model-samples').textContent = ai.is_fitted ? ai.total_samples : '—';
    document.getElementById('ai-last-retrain').textContent  = ai.last_retrained ? timeAgo(ai.last_retrained) : 'Never';
    document.getElementById('ai-worker').textContent        = ai.worker_running ? '🟢 Running' : '🔴 Stopped';

    // ── Per-label training data breakdown ──────────────────────────────────
    const labelCounts = ai.training_label_counts || {};
    const pillsEl     = document.getElementById('train-label-pills');
    const msgEl       = document.getElementById('train-status-msg');
    const biasEl      = document.getElementById('ai-bias-warning');

    const LABEL_COLORS = {
      complaint: 'var(--danger)',
      question:  'var(--primary)',
      urgent:    'var(--warning)',
      skip:      'var(--text-dim)',
    };

    const entries = Object.entries(labelCounts);
    if (entries.length === 0) {
      pillsEl.innerHTML = '<span style="color:var(--text-dim);font-size:12px">No training data yet — approve or reject issues to begin</span>';
      msgEl.textContent = 'Keyword-only mode active. Approve issues to build training data.';
      if (biasEl) biasEl.style.display = 'none';
    } else {
      pillsEl.innerHTML = entries.map(([label, count]) => {
        const color  = LABEL_COLORS[label] || 'var(--text-muted)';
        const isSkip = label === 'skip';
        const ok     = !isSkip && count >= minPerClass;
        const badge  = isSkip ? '' : ok
          ? ` <span style="color:var(--success)">✓</span>`
          : ` <span style="color:var(--warning)">(need ${minPerClass - count} more)</span>`;
        return `<span style="background:rgba(255,255,255,0.05);border:1px solid ${color};border-radius:20px;padding:4px 12px;font-size:12px;color:${color};white-space:nowrap">${label}: ${count}${badge}</span>`;
      }).join('');

      const nonSkip    = entries.filter(([l]) => l !== 'skip');
      const minNonSkip = nonSkip.length ? Math.min(...nonSkip.map(([, c]) => c)) : 0;
      const skipCount  = labelCounts.skip || 0;
      const skipCap    = minNonSkip * 2;

      if (nonSkip.length === 0) {
        msgEl.textContent = 'No approved issues yet. Approve issues so the AI learns what to detect.';
        if (biasEl) biasEl.style.display = 'none';
      } else if (minNonSkip < minPerClass) {
        msgEl.textContent = `Keyword-only mode. Need ${minPerClass} approved examples per issue type to activate ML.`;
        if (biasEl) biasEl.style.display = 'none';
      } else if (skipCount > skipCap) {
        msgEl.textContent = `ML ready. Skip data (${skipCount}) will be auto-capped to ${skipCap} on retrain to prevent bias.`;
        if (biasEl) biasEl.style.display = '';
      } else {
        msgEl.textContent = 'Training data balanced. Click Retrain Now to activate the ML model.';
        if (biasEl) biasEl.style.display = 'none';
      }
    }

    // ── Keyword bars ───────────────────────────────────────────────────────
    const kw = ai.keyword_counts || {};
    const maxKw = Math.max(kw.complaint || 0, kw.question || 0, kw.urgent || 0, kw.positive || 0, 1);
    for (const cat of ['complaint', 'question', 'urgent', 'positive']) {
      const count = kw[cat] || 0;
      const el = document.getElementById(`kbar-${cat}`);
      const fill = document.getElementById(`kbar-fill-${cat}`);
      if (el) el.textContent = count;
      if (fill) fill.style.width = `${Math.round((count / maxKw) * 100)}%`;
    }

  } catch (e) {
    console.error('loadAIStatus:', e);
  }
}

async function loadAISettings() {
  try {
    const s = await api('/api/ai/settings');
    const slider  = document.getElementById('threshold-slider');
    const display = document.getElementById('threshold-display');
    const freq    = document.getElementById('retrain-freq');
    if (slider)  slider.value = s.confidence_threshold;
    if (display) display.textContent = parseFloat(s.confidence_threshold).toFixed(2);
    if (freq)    freq.value = s.retrain_every_polls;
  } catch (e) {
    console.error('loadAISettings:', e);
  }
}

async function saveAISettings() {
  const threshold = parseFloat(document.getElementById('threshold-slider').value);
  const freq      = parseInt(document.getElementById('retrain-freq').value);

  try {
    await api('/api/ai/settings', 'POST', {
      confidence_threshold: threshold,
      retrain_every_polls: freq,
    });
    toast('AI settings saved', 'success');
    await loadAIStatus();
  } catch (e) {
    toast(e.message || 'Failed to save settings', 'error');
  }
}

async function triggerRetrain() {
  const btn = document.getElementById('retrain-btn');
  btn.disabled = true;
  btn.textContent = '⟳ Retraining...';

  try {
    const res = await api('/api/retrain', 'POST');
    toast(res.message || 'Retrain triggered', res.success ? 'success' : 'info');
    await loadAIStatus();
  } catch (e) {
    toast(e.message || 'Retrain failed', 'error');
  } finally {
    btn.disabled = false;
    btn.textContent = '↺ Retrain Now';
  }
}

async function clearResolvedIssues() {
  if (!confirm('This will permanently delete all approved, rejected, and completed issues.\n\nAre you sure?')) return;

  try {
    const res = await api('/api/issues/resolved', 'DELETE');
    toast(res.message || 'Resolved issues cleared', 'success');
    await loadIssues();
    await loadStats();
  } catch (e) {
    toast(e.message || 'Failed to clear resolved issues', 'error');
  }
}

async function clearTrainingData() {
  if (!confirm('This will delete ALL training data and reset the AI to keyword-only mode.\n\nAre you sure?')) return;

  const btn = document.getElementById('clear-training-btn');
  btn.disabled = true;
  btn.textContent = '⟳ Clearing...';

  try {
    const res = await api('/api/training-data', 'DELETE');
    toast(res.message || 'Training data cleared', 'success');
    await loadAIStatus();
  } catch (e) {
    toast(e.message || 'Failed to clear training data', 'error');
  } finally {
    btn.disabled = false;
    btn.textContent = '🗑 Clear Training Data';
  }
}

// ─── Refresh All ──────────────────────────────────────────────────────────────
async function refreshAll() {
  await Promise.all([
    loadStats(),
    loadIssues(),
    loadProjects(),
    loadAccounts(),
    loadTemplates(),
    loadKeywords(),
    loadAIStatus(),
  ]);
  toast('Dashboard refreshed', 'info');
}

// ─── Modals ───────────────────────────────────────────────────────────────────
function showModal(overlayId) {
  document.getElementById(overlayId).classList.add('open');
}

function closeModal(overlayId) {
  document.getElementById(overlayId).classList.remove('open');
}

// Close on overlay click
document.querySelectorAll('.modal-overlay').forEach(overlay => {
  overlay.addEventListener('click', e => {
    if (e.target === overlay) overlay.classList.remove('open');
  });
});

// ─── Toast Notifications ──────────────────────────────────────────────────────
function toast(message, type = 'info') {
  const wrap = document.getElementById('toast-wrap');
  const icon = { success: '✓', error: '✗', info: 'ℹ' }[type] || 'ℹ';

  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.innerHTML = `<span class="toast-icon">${icon}</span><span class="toast-text">${esc(message)}</span>`;
  wrap.appendChild(el);

  setTimeout(() => {
    el.style.opacity = '0';
    el.style.transform = 'translateY(4px)';
    el.style.transition = 'all 0.3s';
    setTimeout(() => el.remove(), 300);
  }, 3500);
}

// ─── Helpers ──────────────────────────────────────────────────────────────────
async function api(path, method = 'GET', body = null) {
  const opts = {
    method,
    headers: { 'Content-Type': 'application/json' },
  };
  if (body) opts.body = JSON.stringify(body);

  const res = await fetch(path, opts);
  const json = await res.json().catch(() => ({}));

  if (!res.ok) {
    throw new Error(json.detail || `HTTP ${res.status}`);
  }

  return json;
}

function val(id) {
  return (document.getElementById(id)?.value || '').trim();
}

function clearInputs(ids) {
  ids.forEach(id => {
    const el = document.getElementById(id);
    if (el) el.value = '';
  });
}

function esc(str) {
  if (str == null) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function setDot(id, classes) {
  const el = document.getElementById(id);
  if (el) el.className = `dot ${classes}`;
}

function timeAgo(iso) {
  if (!iso) return '—';
  // SQLite stores CURRENT_TIMESTAMP as "YYYY-MM-DD HH:MM:SS" (UTC, no timezone marker).
  // Normalize to proper ISO 8601 UTC so Date parses it correctly in all browsers.
  const normalized = iso.includes('T') ? iso : iso.replace(' ', 'T') + 'Z';
  const diff = Date.now() - new Date(normalized).getTime();
  if (isNaN(diff) || diff < 0) return 'just now';
  const m = Math.floor(diff / 60000);
  if (m < 1)  return 'just now';
  if (m < 60) return `${m}m ago`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h ago`;
  const d = Math.floor(h / 24);
  return `${d}d ago`;
}

// ─── Boot ─────────────────────────────────────────────────────────────────────
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init);
} else {
  init();
}
