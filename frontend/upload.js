// upload.js
(function () {
  const dropzone   = document.getElementById('dropzone');
  const inner      = document.getElementById('dropzone-inner');
  const previewArea = document.getElementById('preview-area');
  const previewVideo = document.getElementById('preview-video');
  const previewName = document.getElementById('preview-name');
  const previewSize = document.getElementById('preview-size');
  const removeBtn  = document.getElementById('remove-file');
  const fileInput  = document.getElementById('file-input');
  const startBtn   = document.getElementById('start-btn');
  const sessionsTbody = document.getElementById('sessions-tbody');

  let selectedFile = null;

  // ── FILE SELECTION ──────────────────────
  fileInput.addEventListener('change', () => handleFile(fileInput.files[0]));

  dropzone.addEventListener('dragover', e => {
    e.preventDefault();
    dropzone.classList.add('drag-over');
  });
  dropzone.addEventListener('dragleave', () => dropzone.classList.remove('drag-over'));
  dropzone.addEventListener('drop', e => {
    e.preventDefault();
    dropzone.classList.remove('drag-over');
    const f = e.dataTransfer.files[0];
    if (f) handleFile(f);
  });

  removeBtn.addEventListener('click', clearFile);

  function handleFile(f) {
    if (!f || !f.type.startsWith('video/')) {
      showToast('Please select a video file.', 'error');
      return;
    }
    selectedFile = f;
    previewVideo.src = URL.createObjectURL(f);
    previewName.textContent = f.name;
    previewSize.textContent = formatBytes(f.size);
    inner.hidden = true;
    previewArea.hidden = false;
    startBtn.disabled = false;
  }

  function clearFile() {
    selectedFile = null;
    previewVideo.src = '';
    inner.hidden = false;
    previewArea.hidden = true;
    startBtn.disabled = true;
    fileInput.value = '';
  }

  // ── MODE TOGGLE ─────────────────────────
  document.querySelectorAll('.toggle-opt').forEach(opt => {
    opt.addEventListener('click', () => {
      document.querySelectorAll('.toggle-opt').forEach(o => o.classList.remove('active'));
      opt.classList.add('active');
    });
  });

  // ── START ANALYSIS ───────────────────────
  startBtn.addEventListener('click', async () => {
    if (!selectedFile) return;
    const prompt    = document.getElementById('prompt-input').value.trim();
    const category  = document.getElementById('category-input').value.trim();

    startBtn.disabled = true;
    startBtn.innerHTML = '⟳ Uploading…';

    try {
      const fd = new FormData();
      fd.append('file', selectedFile);
      fd.append('prompt', prompt);
      fd.append('category', category);

      const res = await api.post('/api/session/start', fd);
      showToast(`Session started: ${res.session_id}`, 'success');
      clearFile();
      pollSessions();
    } catch (err) {
      showToast(`Failed to start: ${err.message}`, 'error');
    } finally {
      startBtn.disabled = false;
      startBtn.innerHTML = '<svg width="16" height="16" viewBox="0 0 16 16"><polygon points="3,1 15,8 3,15" fill="currentColor"/></svg> Start Analysis';
    }
  });

  // ── SESSIONS TABLE ────────────────────────
  async function loadSessions() {
    try {
      const sessions = await api.get('/api/sessions');
      renderSessions(sessions);
    } catch { /* silently fail */ }
  }

  function renderSessions(sessions) {
    if (!sessions.length) {
      sessionsTbody.innerHTML = '<tr class="empty-row"><td colspan="7">No sessions yet — upload a video to begin.</td></tr>';
      return;
    }
    sessionsTbody.innerHTML = sessions
      .sort((a, b) => new Date(b.created_at) - new Date(a.created_at))
      .map(s => `
        <tr>
          <td style="font-family:var(--font-mono);font-size:.75rem;color:var(--text-secondary)">${s.id}</td>
          <td>${escHtml(s.filename)}</td>
          <td>${statusBadge(s.status)}</td>
          <td>
            <div class="progress-bar">
              <div class="progress-bar__fill" style="width:${s.progress}%"></div>
            </div>
            <span style="font-size:.72rem;color:var(--text-dim);margin-left:8px">${s.progress}%</span>
          </td>
          <td style="color:${s.incident_count ? 'var(--red)' : 'var(--text-secondary)'}">${s.incident_count}</td>
          <td style="font-size:.75rem;color:var(--text-secondary)">${formatDate(s.created_at)}</td>
          <td>
            ${s.status === 'processing' ? `<button class="btn-ghost btn-sm" onclick="stopSession('${s.id}')">Stop</button>` : ''}
            <a class="btn-ghost btn-sm" href="analytics.html?session=${s.id}" style="display:inline-flex;text-decoration:none">View</a>
          </td>
        </tr>
      `).join('');
  }

  window.stopSession = async (id) => {
    showToast('Stop not yet implemented — sessions auto-complete.', 'info');
  };

  let pollInterval;
  function pollSessions() {
    clearInterval(pollInterval);
    loadSessions();
    pollInterval = setInterval(loadSessions, 5000);
  }

  pollSessions();

  // ── UTILS ────────────────────────────────
  function formatBytes(b) {
    if (b < 1024) return b + ' B';
    if (b < 1024 ** 2) return (b / 1024).toFixed(1) + ' KB';
    if (b < 1024 ** 3) return (b / 1024 ** 2).toFixed(1) + ' MB';
    return (b / 1024 ** 3).toFixed(2) + ' GB';
  }
  function formatDate(iso) {
    const d = new Date(iso);
    return d.toLocaleDateString() + ' ' + d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  }
  function escHtml(s) {
    return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
  }
})();
