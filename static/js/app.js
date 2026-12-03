(() => {
  async function getJson(url) {
    const response = await fetch(url, { headers: { Accept: 'application/json' } });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || 'Could not load data.');
    return payload;
  }

  function drawChart(canvasId, emptyId, readings, key, color, suffix = '') {
    const canvas = document.getElementById(canvasId);
    if (!canvas) return;
    const empty = document.getElementById(emptyId);
    const points = readings
      .filter((item) => item[key] !== null && item[key] !== undefined && item[key] !== '')
      .map((item) => ({ value: Number(item[key]), date: item.created_at }))
      .filter((item) => Number.isFinite(item.value));
    if (!points.length) {
      canvas.hidden = true;
      if (empty) empty.classList.add('visible');
      return;
    }
    canvas.hidden = false;
    if (empty) empty.classList.remove('visible');
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const ratio = window.devicePixelRatio || 1;
    canvas.width = Math.round(rect.width * ratio);
    canvas.height = Math.round(rect.height * ratio);
    const context = canvas.getContext('2d');
    context.scale(ratio, ratio);
    const width = rect.width;
    const height = rect.height;
    const left = 34;
    const right = 9;
    const top = 14;
    const bottom = 23;
    const plotWidth = width - left - right;
    const plotHeight = height - top - bottom;
    const values = points.map((point) => point.value);
    let min = Math.min(...values);
    let max = Math.max(...values);
    if (min === max) { min -= 5; max += 5; }
    const padding = (max - min) * 0.18;
    min = Math.max(0, min - padding);
    max += padding;

    context.font = '10px DM Sans, Segoe UI, sans-serif';
    context.textAlign = 'right';
    context.textBaseline = 'middle';
    context.strokeStyle = '#edf0f5';
    context.fillStyle = '#98a2b0';
    context.lineWidth = 1;
    for (let tick = 0; tick <= 3; tick += 1) {
      const y = top + (plotHeight * tick) / 3;
      const value = max - ((max - min) * tick) / 3;
      context.beginPath();
      context.moveTo(left, y);
      context.lineTo(width - right, y);
      context.stroke();
      context.fillText(`${Math.round(value)}${suffix}`, left - 6, y);
    }

    context.beginPath();
    points.forEach((point, index) => {
      const x = left + (points.length === 1 ? plotWidth / 2 : (plotWidth * index) / (points.length - 1));
      const y = top + plotHeight - ((point.value - min) / (max - min)) * plotHeight;
      if (index === 0) context.moveTo(x, y);
      else context.lineTo(x, y);
    });
    context.strokeStyle = color;
    context.lineWidth = 2;
    context.lineJoin = 'round';
    context.stroke();

    const last = points[points.length - 1];
    const lastX = left + (points.length === 1 ? plotWidth / 2 : plotWidth);
    const lastY = top + plotHeight - ((last.value - min) / (max - min)) * plotHeight;
    context.beginPath();
    context.arc(lastX, lastY, 3, 0, Math.PI * 2);
    context.fillStyle = color;
    context.fill();
    context.textAlign = 'left';
    context.textBaseline = 'top';
    context.fillStyle = '#98a2b0';
    context.fillText(new Date(points[0].date).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }), left, height - 15);
    const endLabel = new Date(last.date).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    context.textAlign = 'right';
    context.fillText(endLabel, width - right, height - 15);
  }

  function drawAxesChart(canvasId, emptyId, readings, keys) {
    const canvas = document.getElementById(canvasId);
    if (!canvas) return;
    const empty = document.getElementById(emptyId);
    const colors = ['#e66c72', '#5584d5', '#8a6dd7'];
    const series = keys.map((key, index) => ({ key, color: colors[index] }));
    const points = readings.filter((item) =>
      series.some(({ key }) => item[key] !== null && item[key] !== undefined)
    );
    if (!points.length) {
      canvas.hidden = true;
      if (empty) empty.classList.add('visible');
      return;
    }
    canvas.hidden = false;
    if (empty) empty.classList.remove('visible');
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const ratio = window.devicePixelRatio || 1;
    canvas.width = Math.round(rect.width * ratio);
    canvas.height = Math.round(rect.height * ratio);
    const context = canvas.getContext('2d');
    context.scale(ratio, ratio);
    const width = rect.width;
    const height = rect.height;
    const left = 40;
    const right = 9;
    const top = 14;
    const bottom = 23;
    const plotWidth = width - left - right;
    const plotHeight = height - top - bottom;
    const values = points.flatMap((point) => series
      .map(({ key }) => point[key])
      .filter((value) => value !== null && value !== undefined)
      .map(Number)
      .filter(Number.isFinite));
    let min = Math.min(...values);
    let max = Math.max(...values);
    if (min === max) { min -= 1; max += 1; }
    const padding = (max - min) * 0.12;
    min -= padding;
    max += padding;

    context.font = '10px DM Sans, Segoe UI, sans-serif';
    context.textAlign = 'right';
    context.textBaseline = 'middle';
    context.strokeStyle = '#edf0f5';
    context.fillStyle = '#98a2b0';
    context.lineWidth = 1;
    for (let tick = 0; tick <= 3; tick += 1) {
      const y = top + (plotHeight * tick) / 3;
      const value = max - ((max - min) * tick) / 3;
      context.beginPath();
      context.moveTo(left, y);
      context.lineTo(width - right, y);
      context.stroke();
      context.fillText(value.toFixed(1), left - 6, y);
    }

    series.forEach(({ key, color }) => {
      const validPoints = points.filter((point) =>
        point[key] !== null && point[key] !== undefined && Number.isFinite(Number(point[key]))
      );
      if (!validPoints.length) return;
      context.beginPath();
      validPoints.forEach((point, index) => {
        const sourceIndex = points.indexOf(point);
        const x = left + (points.length === 1 ? plotWidth / 2 : (plotWidth * sourceIndex) / (points.length - 1));
        const y = top + plotHeight - ((Number(point[key]) - min) / (max - min)) * plotHeight;
        if (index === 0) context.moveTo(x, y);
        else context.lineTo(x, y);
      });
      context.strokeStyle = color;
      context.lineWidth = 1.8;
      context.lineJoin = 'round';
      context.stroke();
    });

    context.textAlign = 'left';
    context.textBaseline = 'top';
    context.fillStyle = '#98a2b0';
    context.fillText(new Date(points[0].created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }), left, height - 15);
    context.textAlign = 'right';
    context.fillText(new Date(points[points.length - 1].created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }), width - right, height - 15);
  }

  function renderAlerts(alerts) {
    const list = document.getElementById('alerts-list');
    if (!list) return;
    if (!alerts.length) {
      list.innerHTML = '<p class="muted">No alerts yet. Your configured thresholds will be checked when readings arrive.</p>';
      return;
    }
    list.innerHTML = alerts.map((alert) => {
      const delivery = alert.delivery_status === 'sent' ? 'Email sent'
        : alert.delivery_status === 'failed' ? 'Email delivery failed'
          : 'Email not configured';
      const source = alert.alert_type === 'manual' ? 'Manual alert' : 'Sensor threshold';
      const sourceLabel = alert.source && alert.source !== 'Manual alert' ? ` · ${escapeHtml(alert.source)}` : '';
      return `<div class="alert-row"><span class="alert-mark">!</span><div class="alert-copy"><strong>${escapeHtml(alert.message)}</strong><small>${escapeHtml(source)}${sourceLabel} · ${formatDate(alert.created_at)}</small></div><span class="alert-status">${delivery}</span></div>`;
    }).join('');
  }

  function drawActivity(activity) {
    const canvas = document.getElementById('activity-chart');
    if (!canvas) return;
    const empty = document.getElementById('activity-empty');
    const totals = new Map(activity.map((item) => [item.day, Number(item.shakes)]));
    const today = new Date();
    const days = [];
    for (let offset = 6; offset >= 0; offset -= 1) {
      const date = new Date(Date.UTC(today.getFullYear(), today.getMonth(), today.getDate() - offset));
      const key = date.toISOString().slice(0, 10);
      days.push({ key, label: date.toLocaleDateString([], { weekday: 'short', timeZone: 'UTC' }), value: totals.get(key) || 0 });
    }
    const hasActivity = days.some((day) => day.value > 0);
    if (!hasActivity) {
      canvas.hidden = true;
      if (empty) empty.classList.add('visible');
      return;
    }
    canvas.hidden = false;
    if (empty) empty.classList.remove('visible');
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const ratio = window.devicePixelRatio || 1;
    canvas.width = Math.round(rect.width * ratio);
    canvas.height = Math.round(rect.height * ratio);
    const context = canvas.getContext('2d');
    context.scale(ratio, ratio);
    const width = rect.width;
    const height = rect.height;
    const top = 14;
    const bottom = 25;
    const max = Math.max(1, ...days.map((day) => day.value));
    const slot = width / days.length;
    const barWidth = Math.min(30, slot * 0.48);
    context.font = '10px Segoe UI, sans-serif';
    context.textAlign = 'center';
    context.textBaseline = 'bottom';
    days.forEach((day, index) => {
      const x = slot * index + slot / 2;
      const barHeight = (height - top - bottom) * (day.value / max);
      context.fillStyle = day.value ? '#71a2e8' : '#edf1f7';
      context.beginPath();
      context.roundRect(x - barWidth / 2, height - bottom - barHeight, barWidth, Math.max(3, barHeight), 5);
      context.fill();
      context.fillStyle = '#8d98a9';
      context.textBaseline = 'top';
      context.fillText(day.label, x, height - bottom + 7);
    });
  }

  function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, (char) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[char]);
  }

  function formatDate(value) {
    return value ? new Date(value).toLocaleString() : '—';
  }

  function updateShakeAlert(summary) {
    const banner = document.getElementById('shake-alert-banner');
    if (!banner) return;
    const reading = summary.latest;
    const fresh = reading?.created_at
      && Date.now() - new Date(reading.created_at).getTime() < 30_000;
    const alertIntervalSeconds = Number(summary.shake_alert_interval_seconds) || 10;
    const active = summary.shake_alerts_enabled
      && reading?.shake_active
      && Number(reading.shake_duration_ms) >= alertIntervalSeconds * 1000
      && fresh;
    const incidentId = reading?.shake_incident_id || '';
    let dismissedId = '';
    try {
      dismissedId = window.localStorage.getItem('pulsewatch-dismissed-shake') || '';
    } catch {
      dismissedId = '';
    }
    const visible = Boolean(active && incidentId && incidentId !== dismissedId);
    banner.hidden = !visible;
    document.body.classList.toggle('shake-alert-active', visible);
    banner.dataset.incidentId = incidentId;
    if (!visible) return;
    const seconds = Math.floor(Number(reading.shake_duration_ms) / 1000);
    document.getElementById('shake-alert-detail').textContent =
      `The watch has detected movement for ${seconds} seconds. Your alert interval is ${alertIntervalSeconds} seconds.`;
    document.getElementById('shake-alert-emails').textContent =
      `Up to 3 email notifications are sent, one every ${alertIntervalSeconds} seconds.`;
  }

  function updateHeartRange(summary, reading) {
    const meter = document.getElementById('heart-range-meter');
    if (!meter) return;
    const low = Number(summary.heart_rate_low);
    const high = Number(summary.heart_rate_high);
    const rate = reading?.heart_rate == null ? NaN : Number(reading.heart_rate);
    const fill = document.getElementById('heart-range-fill');
    const status = document.getElementById('heart-range-status');
    document.getElementById('heart-range-low').textContent = low;
    document.getElementById('heart-range-high').textContent = high;
    meter.setAttribute('aria-valuemin', low);
    meter.setAttribute('aria-valuemax', high);
    if (!Number.isFinite(rate)) {
      meter.removeAttribute('aria-valuenow');
      meter.className = 'heart-range-meter';
      fill.style.width = '0%';
      status.textContent = 'Waiting for a valid sensor reading';
      return;
    }

    meter.setAttribute('aria-valuenow', rate);
    const position = Math.max(0, Math.min(100, ((rate - low) / (high - low)) * 100));
    fill.style.width = `${position}%`;
    meter.className = `heart-range-meter ${rate < low ? 'low' : rate > high ? 'high' : 'in-range'}`;
    status.textContent = rate < low ? 'Below your set range'
      : rate > high ? 'Above your set range' : 'Within your set range';
    const heart = document.getElementById('watch-heart');
    if (heart) heart.style.setProperty('--beat-duration', `${Math.max(0.4, Math.min(2.5, 60 / rate))}s`);
  }

  function setSensorStatus(elementId, ready, fresh) {
    const element = document.getElementById(elementId);
    if (!element) return;
    element.textContent = ready === false ? 'Not detected'
      : ready === true ? fresh ? 'Ready · live data' : 'Connected · waiting for fresh data'
        : 'Waiting for device status';
    element.classList.toggle('sensor-state-ready', ready === true && fresh);
    element.classList.toggle('sensor-state-missing', ready === false);
  }

  function updateSensorCards(summary, reading, readingFresh) {
    const latest = reading || {};
    const sensorFresh = Boolean(summary.device?.online && readingFresh);
    const rate = latest.heart_rate == null ? NaN : Number(latest.heart_rate);
    const low = Number(summary.heart_rate_low);
    const high = Number(summary.heart_rate_high);
    document.getElementById('sensor-heart-rate').textContent = Number.isFinite(rate) ? Math.round(rate) : '--';
    document.getElementById('sensor-spo2').textContent = latest.spo2 ?? '--';
    document.getElementById('max30102-time').textContent = latest.created_at
      ? `Updated ${formatDate(latest.created_at)}${sensorFresh ? '' : ' · stale'}`
      : 'Waiting for sensor data';
    setSensorStatus('max30102-status', latest.max30102_ready, sensorFresh);
    const diagnostic = document.getElementById('max30102-diagnostic');
    const sampleCount = latest.max30102_sample_count;
    const irAverage = latest.max30102_ir_average;
    const explanations = {
      sensor_not_detected: 'MAX30102 was not detected. Check its power, shared ground, SDA/SCL wiring, and I2C address.',
      sample_timeout: `The sensor supplied only ${sampleCount ?? 0}/100 samples. Check I2C wiring and power; see Serial Monitor for details.`,
      no_finger: `The sensor sees too little reflected IR (average ${irAverage ?? 'unknown'}). Place a finger flat over the sensor and keep it still.`,
      invalid_result: 'The sensor has a signal, but the algorithm rejected this sample. Keep your finger still and snug over the sensor; allow several sample windows.',
      heart_rate_only: 'Heart rate is available; oxygen estimate did not pass the sensor algorithm quality check.',
      spo2_only: 'Oxygen estimate is available; heart rate did not pass the sensor algorithm quality check.',
      ok: 'Valid MAX30102 values received from the current sample.',
    };
    diagnostic.textContent = latest.max30102_ready == null
      ? 'This ESP32 upload does not report MAX30102 diagnostics. Upload the current firmware, then check Serial Monitor at 115200 baud.'
      : latest.max30102_ready === false
        ? explanations.sensor_not_detected
        : explanations[latest.max30102_diagnostic] || 'Sensor detected; waiting for a valid measurement. Keep your finger still on the sensor.';
    setSensorStatus('mpu6050-status', latest.mpu6050_ready, sensorFresh);
    setSensorStatus('oled-status', latest.oled_ready, sensorFresh);

    const axes = ['accel_x', 'accel_y', 'accel_z'].map((key) =>
      latest[key] == null ? null : Number(latest[key])
    );
    ['accel-x', 'accel-y', 'accel-z'].forEach((id, index) => {
      document.getElementById(id).textContent = axes[index] == null || !Number.isFinite(axes[index])
        ? '—' : axes[index].toFixed(2);
    });
    const rotation = ['gyro_x', 'gyro_y', 'gyro_z'].map((key) =>
      latest[key] == null ? null : Number(latest[key])
    );
    ['gyro-x', 'gyro-y', 'gyro-z'].forEach((id, index) => {
      document.getElementById(id).textContent =
        rotation[index] == null || !Number.isFinite(rotation[index])
          ? '—' : rotation[index].toFixed(3);
    });
    document.getElementById('sensor-shakes').textContent = summary.shakes_24h;
    document.getElementById('motion-state').textContent = latest.shake_active ? 'Motion active'
      : latest.mpu6050_ready === false ? 'Sensor unavailable' : sensorFresh ? 'Still' : 'Waiting';
    document.getElementById('oled-heart-rate').textContent = Number.isFinite(rate) ? Math.round(rate) : '--';
    document.getElementById('oled-spo2').textContent = latest.spo2 ?? '--';
    document.getElementById('oled-axes').textContent = axes.every(Number.isFinite)
      ? axes.map((value) => value.toFixed(1)).join(' / ') : '-- / -- / --';
    document.getElementById('oled-moves').textContent = summary.shakes_24h;
    document.getElementById('oled-link').textContent = summary.device?.online ? 'ONLINE' : 'OFFLINE';

    const liquid = document.getElementById('heart-liquid');
    const heart = document.querySelector('.liquid-heart');
    if (liquid && heart && Number.isFinite(rate)) {
      const fill = Math.max(0, Math.min(1, (rate - low) / Math.max(1, high - low)));
      const y = 88 - fill * 66;
      liquid.setAttribute('y', y.toFixed(1));
      liquid.setAttribute('height', (100 - y).toFixed(1));
      heart.classList.toggle('heart-beating', sensorFresh);
      heart.style.setProperty('--liquid-beat-duration', `${Math.max(0.4, Math.min(2.5, 60 / rate))}s`);
    } else if (heart) {
      heart.classList.remove('heart-beating');
    }
  }

  async function refreshDashboard() {
    const [summary, history] = await Promise.all([getJson('/api/summary'), getJson('/api/history?days=1')]);
    const latest = summary.latest;
    const readingDate = latest?.created_at ? new Date(latest.created_at) : null;
    const readingAge = readingDate ? Date.now() - readingDate.getTime() : Infinity;
    const readingFresh = readingAge >= 0 && readingAge < 30_000;
    document.getElementById('heart-rate').textContent = latest?.heart_rate ?? '--';
    document.getElementById('spo2').textContent = latest?.spo2 ?? '--';
    document.getElementById('heart-rate-time').textContent = latest
      ? `Last received ${formatDate(latest.created_at)}${readingFresh ? '' : ' · stale'}`
      : 'Waiting for a reading';
    const readingState = document.getElementById('reading-state');
    readingState.textContent = readingFresh ? 'LIVE' : latest ? 'STALE' : 'WAITING';
    readingState.classList.toggle('stale', Boolean(latest && !readingFresh));
    document.getElementById('shake-count').textContent = summary.shakes_24h;
    document.getElementById('reading-count').textContent = `${summary.readings_24h} readings received in 24 hours`;
    document.getElementById('watch-heart-rate').textContent = latest?.heart_rate ?? '--';
    document.getElementById('watch-spo2').textContent = latest?.spo2 == null ? '--%' : `${latest.spo2}%`;
    document.getElementById('watch-shakes').textContent = summary.shakes_24h;
    const status = document.getElementById('device-status');
    const online = Boolean(summary.device?.online);
    status.classList.toggle('online', Boolean(online));
    status.classList.toggle('offline', Boolean(summary.device && !online));
    status.lastElementChild.textContent = !summary.device ? 'No device paired'
      : online ? `Connected · ${summary.device.name}` : `No recent data · ${summary.device.name}`;
    document.getElementById('watch-status').textContent = online ? 'LIVE MONITORING'
      : summary.device ? 'OFFLINE' : 'WAITING';
    updateHeartRange(summary, readingFresh ? latest : null);
    updateSensorCards(summary, latest, readingFresh);
    document.getElementById('shake-week').textContent = summary.shakes_7d;
    document.getElementById('reading-week').textContent = summary.readings_7d;
    drawActivity(summary.activity_7d);
    updateShakeAlert(summary);
    drawChart('heart-chart', 'heart-empty', history.readings, 'heart_rate', '#e66c72', '');
    drawChart('spo2-chart', 'spo2-empty', history.readings, 'spo2', '#5584d5', '%');
    drawAxesChart('accel-chart', 'accel-empty', history.readings, ['accel_x', 'accel_y', 'accel_z']);
    drawAxesChart('gyro-chart', 'gyro-empty', history.readings, ['gyro_x', 'gyro_y', 'gyro_z']);
    renderAlerts(summary.alerts);
  }

  async function refreshHistory() {
    const select = document.getElementById('history-days');
    if (!select) return;
    const days = Number(select.value);
    const data = await getJson(`/api/history?days=${days}`);
    const readings = data.readings;
    document.getElementById('history-count').textContent = readings.length;
    document.getElementById('history-shakes').textContent = readings.reduce((sum, item) => sum + Number(item.shake_delta || 0), 0);
    document.getElementById('history-period').textContent = days;
    drawChart('history-heart-chart', 'history-heart-empty', readings, 'heart_rate', '#e66c72', '');
    drawChart('history-spo2-chart', 'history-spo2-empty', readings, 'spo2', '#5584d5', '%');
    drawAxesChart('history-accel-chart', 'history-accel-empty', readings, ['accel_x', 'accel_y', 'accel_z']);
    drawAxesChart('history-gyro-chart', 'history-gyro-empty', readings, ['gyro_x', 'gyro_y', 'gyro_z']);
    const body = document.getElementById('history-rows');
    const rows = [...readings].reverse().slice(0, 100);
    body.innerHTML = rows.length ? rows.map((item) => {
      const axes = [item.accel_x, item.accel_y, item.accel_z]
        .map((value) => value == null ? '—' : Number(value).toFixed(2)).join(' / ');
      const rotation = [item.gyro_x, item.gyro_y, item.gyro_z]
        .map((value) => value == null ? '—' : Number(value).toFixed(3)).join(' / ');
      let payload = {};
      try {
        payload = JSON.parse(item.payload_json || '{}');
      } catch {
        payload = { error: 'Stored payload is invalid JSON' };
      }
      return `<tr><td>${escapeHtml(formatDate(item.created_at))}</td><td>${item.heart_rate ?? '—'}${item.heart_rate == null ? '' : ' BPM'}</td><td>${item.spo2 == null ? '—' : `${item.spo2}%`}</td><td>${escapeHtml(axes)}</td><td>${escapeHtml(rotation)}</td><td>${Number(item.shake_delta || 0)}</td><td><details class="payload-details"><summary>View data</summary><pre>${escapeHtml(JSON.stringify(payload, null, 2))}</pre></details></td></tr>`;
    }).join('')
      : '<tr><td colspan="7" class="muted">No readings in this period.</td></tr>';
    const eventRows = data.device_events || [];
    const eventBody = document.getElementById('device-event-rows');
    eventBody.innerHTML = eventRows.length ? [...eventRows].reverse().map((event) => {
      const label = event.event_type === 'connected' ? 'Connected' : 'Disconnected';
      return `<tr><td>${escapeHtml(formatDate(event.created_at))}</td><td>${escapeHtml(event.device_name)}</td><td><span class="connection-event ${event.event_type}">${label}</span></td><td>${escapeHtml(event.details)}</td></tr>`;
    }).join('') : '<tr><td colspan="4" class="muted">No connection events in this period.</td></tr>';
  }

  if (document.body.dataset.page === 'dashboard') {
    const update = () => refreshDashboard().catch(() => {
      const status = document.getElementById('device-status');
      status.classList.add('offline');
      status.lastElementChild.textContent = 'Could not refresh data';
    });
    update();
    window.setInterval(update, 5000);
  }
  if (document.body.dataset.page === 'history') {
    const select = document.getElementById('history-days');
    const update = () => refreshHistory().catch(() => {
      document.getElementById('history-rows').innerHTML = '<tr><td colspan="7" class="muted">History could not be loaded. Refresh the page to try again.</td></tr>';
    });
    select.addEventListener('change', update);
    update();
  }

  if (document.body.dataset.page === 'alerts') {
    getJson('/api/alerts').then((data) => {
      const list = document.getElementById('all-alerts-list');
      document.getElementById('alerts-total').textContent = data.alerts.length;
      if (!data.alerts.length) {
        list.innerHTML = '<p class="muted">No alerts have been raised yet.</p>';
        return;
      }
      list.innerHTML = data.alerts.map((alert) => {
        const status = alert.delivery_status === 'sent' ? 'Email sent'
          : alert.delivery_status === 'failed' ? 'Email delivery failed'
            : 'Email not configured';
        const kind = alert.alert_type === 'manual' ? 'Manual alert' : 'Sensor threshold';
        const source = alert.source && alert.source !== 'Manual alert' ? ` · ${escapeHtml(alert.source)}` : '';
        return `<article class="full-alert-row"><span class="alert-mark">!</span><div class="alert-copy"><strong>${escapeHtml(alert.message)}</strong><small>${escapeHtml(kind)}${source} · ${formatDate(alert.created_at)}</small></div><span class="alert-status">${status}</span></article>`;
      }).join('');
    }).catch(() => {
      document.getElementById('all-alerts-list').innerHTML = '<p class="muted">Alerts could not be loaded. Refresh the page to try again.</p>';
    });
  }

  document.querySelectorAll('[data-raise-alert]').forEach((button) => {
    button.addEventListener('click', async () => {
      const confirmed = window.confirm(
        'Raise an alert? Smart Guard AI will email the configured alert recipient if SMTP is configured. This does not contact emergency services.'
      );
      if (!confirmed) return;
      const feedback = document.getElementById('alert-feedback');
      button.disabled = true;
      button.textContent = 'Sending…';
      feedback.textContent = '';
      try {
        const response = await fetch('/api/raise-alert', {
          method: 'POST',
          headers: {
            'Accept': 'application/json',
            'X-CSRF-Token': document.querySelector('meta[name="csrf-token"]').content,
          },
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || 'Could not raise alert.');
        feedback.textContent = result.message;
        feedback.className = `alert-feedback ${result.delivery_status === 'sent' ? 'success' : 'warning'}`;
        const summary = await getJson('/api/summary');
        renderAlerts(summary.alerts);
      } catch (error) {
        feedback.textContent = error.message || 'Could not raise alert. Try again.';
        feedback.className = 'alert-feedback error';
      } finally {
        button.disabled = false;
        button.innerHTML = 'Raise an alert <span aria-hidden="true">↗</span>';
      }
    });
  });

  document.querySelectorAll('[data-ack-shake]').forEach((button) => {
    button.addEventListener('click', () => {
      const incidentId = document.getElementById('shake-alert-banner')
        ?.dataset.incidentId;
      if (incidentId) {
        try {
          window.localStorage.setItem('pulsewatch-dismissed-shake', incidentId);
        } catch {
          // The current page still dismisses the banner when storage is disabled.
        }
      }
      const banner = document.getElementById('shake-alert-banner');
      if (banner) banner.hidden = true;
      document.body.classList.remove('shake-alert-active');
    });
  });

  document.querySelectorAll('[data-copy]').forEach((button) => {
    button.addEventListener('click', async () => {
      const target = document.getElementById(button.dataset.copy);
      try {
        await navigator.clipboard.writeText(target.textContent.trim());
        button.textContent = 'Copied';
      } catch {
        button.textContent = 'Select and copy';
      }
    });
  });
})();
