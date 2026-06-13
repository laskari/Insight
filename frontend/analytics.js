// analytics.js
(function () {
  Chart.defaults.color = '#7a9cc0';
  Chart.defaults.borderColor = '#1e3050';

  let windowChart, alertChart, severityChart;
  let allIncidents = [];
  let activeSev = '';

  // ── CHARTS ───────────────────────────────
  windowChart = new Chart(document.getElementById('window-chart'), {
    type: 'bar',
    data: { labels: [], datasets: [{ label: 'Detections', data: [], backgroundColor: 'rgba(0,229,255,.55)', borderRadius: 4 }] },
    options: {
      responsive: true,
      plugins: { legend: { display: false } },
      scales: {
        x: { grid: { color: '#1e3050' }, ticks: { color: '#7a9cc0', font: { size: 10 } } },
        y: { grid: { color: '#1e3050' }, ticks: { color: '#7a9cc0' }, beginAtZero: true },
      },
    },
  });

  alertChart = new Chart(document.getElementById('alert-chart'), {
    type: 'doughnut',
    data: { labels: [], datasets: [{ data: [], backgroundColor: ['#ff4b4b','#ffb300','#00e5ff','#00e676','#8b5cf6'] }] },
    options: {
      responsive: true,
      plugins: {
        legend: { position: 'bottom', labels: { color: '#7a9cc0', font: { size: 11 }, padding: 12 } },
      },
      cutout: '65%',
    },
  });

  severityChart = new Chart(document.getElementById('severity-chart'), {
    type: 'doughnut',
    data: {
      labels: ['High', 'Medium', 'Low'],
      datasets: [{ data: [0, 0, 0], backgroundColor: ['#ff4b4b', '#ffb300', '#00e676'] }],
    },
    options: {
      responsive: true,
      plugins: { legend: { position: 'bottom', labels: { color: '#7a9cc0', font: { size: 11 }, padding: 12 } } },
      cutout: '65%',
    },
  });

  // ── FILTERS ──────────────────────────────
  const params = new URLSearchParams(location.search);
  const sessionParam = params.get('session');

  const sessionFilter = document.getElementById('session-filter');
  const severityFilter = document.getElementById('severity-filter');

  document.querySelectorAll('.filter-tab').forEach(tab => {
    tab.addEventListener('click', () => {
      document.querySelectorAll('.filter-tab').forEach(t => t.classList.remove('active'));
      tab.classList.add('active');
      activeSev = tab.dataset.sev;
      renderIncidentGrid();
    });
  });

  sessionFilter.addEventListener('change', loadData);
  severityFilter.addEventListener('change', loadData);

  // ── LOAD DATA ────────────────────────────
  async function loadData() {
    try {
      const [analytics, sessions, incidents] = await Promise.all([
        api.get('/api/analytics'),
        api.get('/api/sessions'),
        api.get('/api/incidents'),
      ]);

      // Populate session dropdown
      populateSessionFilter(sessions);

      // Filter by session from URL
      let filteredIncidents = incidents;
      const selSession = sessionFilter.value || sessionParam;
      if (selSession) filteredIncidents = filteredIncidents.filter(i => i.session_id === selSession);
      const selSev = severityFilter.value;
      if (selSev) filteredIncidents = filteredIncidents.filter(i => i.severity === selSev);

      allIncidents = filteredIncidents;

      // Window chart from processing log
      const log = analytics.processing_log || [];
      windowChart.data.labels = log.map(l => fmtTime(l.time));
      windowChart.data.datasets[0].data = log.map(l => l.detect_count);
      windowChart.update();

      // Alert type chart
      const alertTypes = analytics.alert_types || {};
      const atEntries = Object.entries(alertTypes).slice(0, 5);
      alertChart.data.labels = atEntries.map(([k]) => k.slice(0, 20));
      alertChart.data.datasets[0].data = atEntries.map(([, v]) => v);
      alertChart.update();

      // Severity chart
      const high   = filteredIncidents.filter(i => i.severity === 'high').length;
      const medium = filteredIncidents.filter(i => i.severity === 'medium').length;
      const low    = filteredIncidents.filter(i => i.severity === 'low').length;
      severityChart.data.datasets[0].data = [high, medium, low];
      severityChart.update();

      // Processing log table
      renderLog(log);

      // Incident count badge
      document.getElementById('incident-count-badge').textContent = `${filteredIncidents.length} incident${filteredIncidents.length !== 1 ? 's' : ''}`;

      // Incident grid
      renderIncidentGrid();
    } catch (err) {
      console.error('Analytics load error:', err);
    }
  }

  function populateSessionFilter(sessions) {
    const existing = [...sessionFilter.options].map(o => o.value);
    sessions.forEach(s => {
      if (!existing.includes(s.id)) {
        const opt = document.createElement('option');
        opt.value = s.id;
        opt.textContent = `${s.filename.slice(0,20)} (${s.id.slice(0,6)})`;
        sessionFilter.appendChild(opt);
      }
    });
    if (sessionParam && !sessionFilter.value) sessionFilter.value = sessionParam;
  }

  function renderLog(log) {
    const tbody = document.getElementById('log-tbody');
    if (!log.length) {
      tbody.innerHTML = '<tr class="empty-row"><td colspan="3">No processing log yet.</td></tr>';
      return;
    }
    tbody.innerHTML = log.slice(-30).reverse().map(l => `
      <tr>
        <td>${fmtTime(l.time)}</td>
        <td>${l.detect_count}</td>
        <td style="color:var(--text-secondary);font-family:var(--font-display)">${escHtml(l.summary?.slice(0,100) || '—')}</td>
      </tr>
    `).join('');
  }

  // ── INCIDENT GRID ────────────────────────
  function renderIncidentGrid() {
    const grid = document.getElementById('incident-grid');
    let list = allIncidents;
    if (activeSev) list = list.filter(i => i.severity === activeSev);

    if (!list.length) {
      grid.innerHTML = `
        <div class="incident-empty">
          <svg width="48" height="48" viewBox="0 0 48 48" fill="none">
            <circle cx="24" cy="24" r="22" stroke="#334" stroke-width="2" stroke-dasharray="5 4"/>
            <path d="M24 14v10M24 30v2" stroke="#556" stroke-width="2.5" stroke-linecap="round"/>
          </svg>
          <p>No incidents${activeSev ? ` with severity "${activeSev}"` : ''} detected yet.</p>
          <p class="sub">Incidents will appear here as videos are analyzed.</p>
        </div>`;
      return;
    }

    grid.innerHTML = list.map(inc => `
      <div class="incident-card incident-card--${inc.severity || 'low'}" 
           data-id="${inc.id}" onclick="openIncident('${inc.id}')">
        <div class="incident-card__thumb">
          ${inc.has_thumbnail
            ? `<img src="data:image/jpeg;base64,${inc.annotated_frame?.replace(/\.\.\.$/, '') || ''}" alt="incident" onerror="this.style.display='none'" />`
            : `<div class="incident-card__thumb-placeholder">
                <svg width="28" height="28" viewBox="0 0 28 28" fill="none"><rect x="3" y="6" width="22" height="16" rx="2" stroke="#334" stroke-width="1.5"/><path d="M10 9l8 5-8 5V9z" fill="#334"/></svg>
                <span>Clip available</span>
              </div>`
          }
          <div class="incident-card__play">
            <svg width="36" height="36" viewBox="0 0 36 36" fill="none">
              <circle cx="18" cy="18" r="17" fill="rgba(0,0,0,.6)" stroke="#00e5ff" stroke-width="1.5"/>
              <polygon points="14,11 26,18 14,25" fill="#00e5ff"/>
            </svg>
          </div>
        </div>
        <div class="incident-card__body">
          <div class="incident-card__row">
            <span class="incident-card__type">${escHtml(inc.type || 'detection')}</span>
            ${severityBadge(inc.severity)}
          </div>
          <p class="incident-card__detail">${escHtml(inc.detail?.slice(0,90) || '—')}</p>
          <div class="incident-card__row">
            <span class="incident-card__time">@ ${inc.timestamp_label || '00:00'}</span>
            <span style="font-size:.72rem;color:var(--text-dim)">${formatDate(inc.created_at)}</span>
          </div>
        </div>
      </div>
    `).join('');
  }

  // ── MODAL ────────────────────────────────
  window.openIncident = async (id) => {
    try {
      const inc = await api.get(`/api/incidents/${id}`);
      document.getElementById('modal-title').textContent   = `${inc.type || 'Detection'} Incident`;
      document.getElementById('modal-ts').textContent      = inc.timestamp_label || fmtTime(inc.timestamp);
      document.getElementById('modal-type').textContent    = inc.type || 'detection';
      document.getElementById('modal-session').textContent = inc.session_id?.slice(0,8);
      document.getElementById('modal-sev').innerHTML       = severityBadge(inc.severity);
      document.getElementById('modal-summary').textContent = inc.analytics?.summary || 'No summary available.';
      document.getElementById('modal-raw').textContent     = JSON.stringify(inc.analytics || {}, null, 2).slice(0, 800);

      const vid = document.getElementById('modal-video');
      vid.src = api.clipUrl(inc.id);

      document.getElementById('modal-backdrop').hidden = false;
      document.body.style.overflow = 'hidden';
    } catch (err) {
      showToast(`Could not load incident: ${err.message}`, 'error');
    }
  };

  document.getElementById('modal-close').addEventListener('click', closeModal);
  document.getElementById('modal-backdrop').addEventListener('click', e => {
    if (e.target === document.getElementById('modal-backdrop')) closeModal();
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') closeModal(); });

  function closeModal() {
    document.getElementById('modal-backdrop').hidden = true;
    document.body.style.overflow = '';
    const vid = document.getElementById('modal-video');
    vid.pause();
    vid.src = '';
  }

  // ── UTILS ────────────────────────────────
  function fmtTime(sec) {
    const m = Math.floor(sec / 60), s = Math.floor(sec % 60);
    return `${String(m).padStart(2,'0')}:${String(s).padStart(2,'0')}`;
  }
  function formatDate(iso) {
    if (!iso) return '—';
    return new Date(iso).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' });
  }
  function escHtml(s) {
    return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
  }

  // ── INIT ─────────────────────────────────
  loadData();
  setInterval(loadData, 10_000);
})();
