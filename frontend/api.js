// api.js — shared API client
const API_BASE = 'http://127.0.0.1:8000';

const api = {
  async get(path) {
    const r = await fetch(API_BASE + path);
    if (!r.ok) throw new Error(`GET ${path} → ${r.status}`);
    return r.json();
  },
  async post(path, body, opts = {}) {
    const r = await fetch(API_BASE + path, {
      method: 'POST',
      ...opts,
      body,
    });
    if (!r.ok) throw new Error(`POST ${path} → ${r.status}`);
    return r.json();
  },
  async delete(path) {
    const r = await fetch(API_BASE + path, { method: 'DELETE' });
    if (!r.ok) throw new Error(`DELETE ${path} → ${r.status}`);
    return r.json();
  },
  clipUrl(incidentId) {
    return `${API_BASE}/api/incidents/${incidentId}/clip`;
  },
};

// ─── TOAST ──────────────────────────────
function showToast(msg, type = 'info', duration = 3500) {
  const c = document.getElementById('toast-container');
  if (!c) return;
  const t = document.createElement('div');
  t.className = `toast toast--${type}`;
  t.textContent = msg;
  c.appendChild(t);
  setTimeout(() => t.remove(), duration);
}

// ─── API STATUS CHECK ────────────────────
async function checkApiStatus() {
  const dot = document.getElementById('api-status-dot');
  const lbl = document.getElementById('api-status-label');
  try {
    await fetch(API_BASE + '/api/analytics', { signal: AbortSignal.timeout(3000) });
    if (dot) { dot.className = 'status-dot online'; }
    if (lbl) lbl.textContent = 'API online';
  } catch {
    if (dot) { dot.className = 'status-dot offline'; }
    if (lbl) lbl.textContent = 'API offline';
  }
}

checkApiStatus();
setInterval(checkApiStatus, 10_000);

// ─── BADGE HELPER ────────────────────────
function severityBadge(sev) {
  return `<span class="badge badge--${sev || 'low'}">${sev || 'low'}</span>`;
}
function statusBadge(status) {
  return `<span class="badge badge--${status}">${status}</span>`;
}
