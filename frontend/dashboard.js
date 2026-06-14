// dashboard.js
(function () {
  // Chart defaults
  Chart.defaults.color = '#7a9cc0';
  Chart.defaults.borderColor = '#1e3050';
  Chart.defaults.font.family = "'Inter', system-ui, sans-serif";

  let timelineChart, frequencyChart;

  // ── TIMELINE CHART ───────────────────────
  timelineChart = new Chart(document.getElementById('timeline-chart'), {
    type: 'line',
    data: {
      labels: [],
      datasets: [{
        label: 'Detections',
        data: [],
        borderColor: '#00e5ff',
        backgroundColor: 'rgba(0,229,255,.08)',
        fill: true,
        tension: 0.4,
        pointBackgroundColor: '#00e5ff',
        pointRadius: 4,
        borderWidth: 2,
      }],
    },
    options: {
      responsive: true,
      plugins: { legend: { display: false } },
      scales: {
        x: { grid: { color: '#1e3050' }, ticks: { color: '#7a9cc0', font: { size: 11 } } },
        y: { grid: { color: '#1e3050' }, ticks: { color: '#7a9cc0', font: { size: 11 } }, beginAtZero: true },
      },
    },
  });

  // ── FREQUENCY CHART ─────────────────────
  frequencyChart = new Chart(document.getElementById('frequency-chart'), {
    type: 'bar',
    data: { labels: [], datasets: [{ data: [], backgroundColor: [] }] },
    options: {
      indexAxis: 'y',
      responsive: true,
      plugins: { legend: { display: false } },
      scales: {
        x: { grid: { color: '#1e3050' }, ticks: { color: '#7a9cc0', font: { size: 11 } }, beginAtZero: true },
        y: { grid: { display: false }, ticks: { color: '#e8f0fe', font: { size: 12 } } },
      },
    },
  });

  const COLORS = ['#00e5ff','#ffb300','#00e676','#ff4b4b','#8b5cf6','#fb923c'];

  // ── DATA LOAD ────────────────────────────
  async function loadDashboard() {
    try {
      const [analytics, sessions, incidents] = await Promise.all([
        api.get('/api/analytics'),
        api.get('/api/sessions'),
        api.get('/api/incidents'),
      ]);

      // KPIs
      const elFrames = document.getElementById('kpi-frames');
      if (elFrames) elFrames.textContent = analytics.total_frames_processed.toLocaleString();

      const elIncidents = document.getElementById('kpi-incidents');
      if (elIncidents) elIncidents.textContent = analytics.total_incidents;

      const active = sessions.filter(s => s.status === 'processing').length;
      const elSessions = document.getElementById('kpi-sessions');
      if (elSessions) elSessions.textContent = active;

      const topObj = Object.entries(analytics.object_frequency || {})
        .sort((a, b) => b[1] - a[1])[0];
      const elTopObject = document.getElementById('kpi-top-object');
      if (elTopObject) elTopObject.textContent = topObj ? topObj[0] : '—';

      // Timeline chart
      const tl = analytics.detections_over_time || [];
      timelineChart.data.labels   = tl.map(p => fmtTime(p.time));
      timelineChart.data.datasets[0].data = tl.map(p => p.count);
      timelineChart.update();

      // Frequency chart
      const freq = Object.entries(analytics.object_frequency || {})
        .sort((a, b) => b[1] - a[1]).slice(0, 8);
      frequencyChart.data.labels = freq.map(([k]) => k);
      frequencyChart.data.datasets[0].data = freq.map(([, v]) => v);
      frequencyChart.data.datasets[0].backgroundColor = freq.map((_, i) => COLORS[i % COLORS.length]);
      frequencyChart.update();

      // Alert feed
      renderAlertFeed(incidents.slice(0, 12));

      // Live preview & Person Count
      const processing = sessions.filter(s => s.status === 'processing');
      let livePersons = '—';
      if (processing.length) {
        const sess = processing[0];
        try {
          const status = await api.get(`/api/session/${sess.id}/status`);
          renderLivePreview(status.last_window);
          if (status.last_window?.analytics?.counts) {
            livePersons = status.last_window.analytics.counts.person || 0;
          }
        } catch {}
      }
      document.getElementById('kpi-live-persons').textContent = livePersons;
      document.getElementById('kpi-date').textContent = new Date().toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' });
    } catch (err) {
      console.error('Dashboard load error:', err);
    }
  }

  function renderAlertFeed(incidents) {
    const feed = document.getElementById('alert-feed');
    if (!incidents.length) {
      feed.innerHTML = '<p class="empty-msg">No alerts yet.</p>';
      return;
    }
    const icons = { high: '🔴', medium: '🟡', low: '🟢', detection: '📡' };
    feed.innerHTML = incidents.map(inc => `
      <div class="alert-item alert-item--${inc.severity || 'low'}">
        <span class="alert-item__icon">${icons[inc.severity] || '📡'}</span>
        <div class="alert-item__body">
          <p class="alert-item__title">${escHtml(inc.type || 'Detection')} — ${escHtml(inc.detail || '')}</p>
          <p class="alert-item__meta">${inc.timestamp_label || '00:00'} · Session ${inc.session_id?.slice(0,8)}</p>
        </div>
        ${severityBadge(inc.severity)}
      </div>
    `).join('');
  }

  function renderLivePreview(window) {
    const el = document.getElementById('live-preview');
    if (!window) {
      el.innerHTML = '<div class="live-preview__empty">Waiting for analysis window…</div>';
      return;
    }
    const frames = (window.locate_results || []).filter(r => r.annotated_frame);
    const analytics = window.analytics || {};
    el.innerHTML = `
      <div>
        <p style="font-size:.75rem;color:var(--text-secondary);margin-bottom:10px">
          Window @ ${fmtTime(window.timestamp)} · ${frames.length} annotated frames
        </p>
        <div class="preview-frames">
          ${frames.slice(0, 5).map(r =>
            `<img src="data:image/jpeg;base64,${r.annotated_frame}" alt="frame" />`
          ).join('')}
        </div>
        ${analytics.summary ? `<p class="preview-analytics">AI: ${escHtml(analytics.summary.slice(0,200))}</p>` : ''}
      </div>
    `;
  }

  function fmtTime(sec) {
    const m = Math.floor(sec / 60), s = Math.floor(sec % 60);
    return `${String(m).padStart(2,'0')}:${String(s).padStart(2,'0')}`;
  }
  function escHtml(s) {
    return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
  }

  document.getElementById('refresh-btn').addEventListener('click', loadDashboard);

  loadDashboard();
  setInterval(loadDashboard, 8000);
})();
