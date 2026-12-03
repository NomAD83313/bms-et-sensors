const services = [
  { id: 'usb', name: 'Connected USB Devices', url: '/probe/svcctl', type: 'json', pass: (d) => d && d.status === 'ok', wide: true, group: 'platform' },
  { id: 'host', name: 'Host CPU / RAM', url: '/probe/host', type: 'json', pass: (d) => d && d.status === 'ok' && d.memory, group: 'platform' },
  { id: 'influx', name: 'InfluxDB', url: '/probe/influx', type: 'json', pass: (d) => d && d.status === 'pass', group: 'platform' },
  { id: 'grafana', name: 'Grafana', url: '/probe/grafana', type: 'json', pass: (d) => d && String(d.database).toLowerCase() === 'ok', group: 'platform' },
  { id: 'grafapp', name: 'Graf App Lite', url: '/probe/grafapp', type: 'json', pass: (d) => d && d.status === 'ok', group: 'platform' },
  { id: 'svcctl', name: 'Service Control API', url: '/probe/svcctl', type: 'json', pass: (d) => d && d.status === 'ok', group: 'platform' },
  { id: 'mscl', name: 'MSCL API', url: '/probe/mscl', type: 'json', pass: (d) => d && d.status === 'ok' && !!d.connected, group: 'device' },
  { id: 'redlab', name: 'RedLab', url: '/probe/redlab', type: 'json', pass: (d) => d && (d.status === 'running' || d.status === 'degraded') && !!d.connected, group: 'device' },
  { id: 'almemo', name: 'ALMEMO 2490', url: '/probe/almemo', type: 'json', pass: (d) => d && d.status === 'ok', group: 'device' },
  { id: 'pyrometer', name: 'Pyrometers', url: '/probe/pyrometer', type: 'json', pass: (d) => d && (d.status === 'ok' || d.status === 'degraded') && Array.isArray(d.connected_devices) && d.connected_devices.length > 0, group: 'device' },
  { id: 'messkluppe', name: 'Messkluppe', url: '/probe/messkluppe', type: 'json', pass: (d) => d && d.ok === true, group: 'device' },
  { id: 'vibration', name: 'Vibration (WTVB01)', url: '/probe/vibration', type: 'json', pass: (d) => d && d.status === 'ok', group: 'device' },
  { id: 'cameras', name: 'Cameras', url: '/api/control/cameras', type: 'cameras', group: 'device', wide: true },
];
const controllableTargets = ['redlab', 'almemo', 'mscl', 'pyrometer', 'messkluppe', 'vibration', 'grafana'];
// Camera control rows: the controller's application targets, or one row per camera.
let cameraTargets = [];
let cameraLabels = {};
const targetDisplayNames = {
  redlab: 'RedLab',
  almemo: 'ALMEMO',
  mscl: 'MSCL',
  pyrometer: 'Pyrometers',
  messkluppe: 'Messkluppe',
  vibration: 'WTVB01-485',
  grafana: 'Grafana',
};
const statusLinks = {
  influx: `${window.location.protocol}//${window.location.hostname}:8086`,
  grafana: '/grafana/',
  grafapp: '/graf/',
  svcctl: '#service-control',
  mscl: '/mscl/',
  redlab: '/redlab/',
  almemo: '/almemo/',
  pyrometer: '/pyrometer/',
  messkluppe: '/messkluppe/',
  vibration: '/vibration/',
  cameras: '/cameras/',
};

const platformGrid = document.getElementById('platformGrid');
const deviceGrid = document.getElementById('deviceGrid');
const controlRows = document.getElementById('controlRows');
const ctrlNote = document.getElementById('ctrlNote');
let refreshInFlight = false;
const hostTemperatureHistory = [];

function mkCard(s) {
  const el = document.createElement('div');
  el.className = `card${s.wide ? ' wide' : ''}`;
  const statusLink = statusLinks[s.id];
  const statusEl = statusLink
    ? `<a class="status warn" id="st-${s.id}" href="${statusLink}" title="Open ${s.name}" aria-label="Open ${s.name}">checking</a>`
    : `<span class="status warn" id="st-${s.id}">checking</span>`;
  el.innerHTML = `
    <div class="name">
      <div class="name-label">
        <strong>${s.name}</strong>
        <span class="name-sub">${s.type === 'json' ? 'structured probe' : 'endpoint reachability'}</span>
      </div>
      ${statusEl}
    </div>
    <div class="details${s.type === 'cameras' ? ' cam-list' : ''}${s.id === 'host' ? ' host-usage' : ''}" id="dt-${s.id}">-</div>
    ${s.id === 'host' ? `
      <div class="host-thermal">
        <div class="host-thermal-reading"><span>CPU temperature</span><strong id="host-temperature">—</strong></div>
        <canvas class="host-temperature-chart" id="host-temperature-chart" width="320" height="48" role="img" aria-label="Recent CPU temperature readings" hidden></canvas>
        <div class="host-thermal-reading" id="host-fan-reading" hidden><span>CPU fan</span><strong id="host-fan-rpm"></strong></div>
      </div>
    ` : ''}
  `;
  if (s.group === 'device') {
    deviceGrid.appendChild(el);
  } else {
    platformGrid.appendChild(el);
  }
}

services.forEach(mkCard);
function mkControlRows() {
  controlRows.innerHTML = '';
  [...controllableTargets, ...cameraTargets].forEach((t) => {
    const row = document.createElement('div');
    row.className = 'ctrl-row';
    const label = targetDisplayNames[t] || cameraLabels[t] || t;
    row.innerHTML = `
      <span class="label">${label}</span>
      <button type="button" data-target="${t}" data-action="start">Start</button>
      <button type="button" data-target="${t}" data-action="stop">Stop</button>
      <button type="button" data-target="${t}" data-action="restart">Restart</button>
      <span class="state" id="ctrl-st-${t}">state: unknown</span>
    `;
    controlRows.appendChild(row);
  });
}

mkControlRows();

function syncCameraControlRows(cameras) {
  const targets = cameras.map((camera) => camera.target);
  const labels = {};
  cameras.forEach((camera) => { labels[camera.target] = camera.label || camera.id; });
  if (JSON.stringify(targets) === JSON.stringify(cameraTargets) && JSON.stringify(labels) === JSON.stringify(cameraLabels)) return;
  cameraLabels = labels;
  cameraTargets = targets;
  mkControlRows();
}

function setCtrlNote(text) {
  ctrlNote.textContent = text;
}

function setTargetState(target, text) {
  const el = document.getElementById(`ctrl-st-${target}`);
  if (el) el.textContent = `state: ${text}`;
}

function setTargetButtons(target, states, paused) {
  const rowButtons = controlRows.querySelectorAll(`button[data-target="${target}"]`);
  if (!rowButtons.length) return;
  const values = Object.values(states || {});
  const hasAny = values.length > 0;
  const runningCount = values.filter((v) => v === 'running').length;
  const allRunning = hasAny && runningCount === values.length;
  const allStoppedOrMissing = hasAny && values.every((v) => ['exited', 'dead', 'created', 'missing', 'removing'].includes(v));
  rowButtons.forEach((btn) => {
    const action = btn.getAttribute('data-action');
    if (action === 'start') btn.disabled = allRunning && !paused;
    if (action === 'stop') btn.disabled = paused || allStoppedOrMissing;
    if (action === 'restart') btn.disabled = !hasAny;
  });
}

function summarizeTargetState(states, paused) {
  const values = Object.values(states || {});
  if (!values.length) return paused ? 'user stopped | unknown' : 'unknown';
  const counts = values.reduce((acc, state) => {
    acc[state] = (acc[state] || 0) + 1;
    return acc;
  }, {});
  const detail = Object.entries(counts).map(([state, count]) => `${state}:${count}`).join(', ');
  if (paused) return `user stopped | ${detail}`;
  if (values.some((v) => v === 'restarting')) return `restarting | ${detail}`;
  if (values.some((v) => v === 'paused')) return `paused | ${detail}`;
  if (values.some((v) => v === 'removing')) return `removing | ${detail}`;
  if (values.some((v) => v === 'dead' || v === 'error')) return `attention | ${detail}`;
  if (values.every((v) => v === 'running')) return values.length === 1 ? 'running' : `running | ${detail}`;
  if (values.every((v) => ['exited', 'created', 'missing'].includes(v))) return `stopped | ${detail}`;
  if (values.some((v) => v === 'running')) return `partial | ${detail}`;
  return detail;
}

async function controlFetch(path, options = {}) {
  const res = await fetch(path, options);
  if (!res.ok) {
    const body = await res.text();
    throw new Error(`HTTP ${res.status}: ${body.slice(0, 160)}`);
  }
  return res.json();
}

async function refreshControlStates() {
  try {
    const data = await controlFetch('/api/control/services', { cache: 'no-store' });
    const svc = data.services || {};
    const pauses = data.manual_pauses || {};
    [...controllableTargets, ...cameraTargets].forEach((target) => {
      const states = svc[target] || {};
      const paused = !!pauses[target];
      setTargetState(target, summarizeTargetState(states, paused));
      setTargetButtons(target, states, paused);
    });
  } catch (e) {
    [...controllableTargets, ...cameraTargets].forEach((target) => {
      setTargetState(target, 'unavailable');
      setTargetButtons(target, {});
    });
  }
}

function setState(id, level, text, details, data = null) {
  const st = document.getElementById(`st-${id}`);
  const dt = document.getElementById(`dt-${id}`);
  st.className = `status ${level}`;
  st.textContent = text;
  dt.textContent = details;
  if (id === 'host') {
    renderHostTemperature(data?.cpu_temperature_c);
    renderHostFanSpeed(data?.cpu_fan_rpm);
  }
}

function renderHostFanSpeed(rpm) {
  const available = Number.isInteger(rpm) && rpm >= 0;
  document.getElementById('host-fan-reading').hidden = !available;
  document.getElementById('host-fan-rpm').textContent = available ? `${rpm.toLocaleString()} RPM` : '';
}

function renderHostTemperature(value) {
  const temperature = Number.isFinite(value) ? value : null;
  document.getElementById('host-temperature').textContent = temperature === null ? 'Unavailable' : `${temperature.toFixed(1)} °C`;

  const maxSamples = 30;
  hostTemperatureHistory.push(temperature);
  if (hostTemperatureHistory.length > maxSamples) hostTemperatureHistory.shift();
  const readings = hostTemperatureHistory.filter((sample) => sample !== null);
  const chart = document.getElementById('host-temperature-chart');
  chart.hidden = readings.length === 0;
  if (chart.hidden) return;

  const min = Math.min(...readings);
  const max = Math.max(...readings);
  chart.setAttribute('aria-label', `Recent CPU temperature readings, ${min.toFixed(1)} to ${max.toFixed(1)} °C`);
  const context = chart.getContext('2d');
  if (!context) return;
  const range = Math.max(max - min, 10);
  const lower = (min + max - range) / 2;
  context.clearRect(0, 0, chart.width, chart.height);
  context.strokeStyle = context.fillStyle = getComputedStyle(chart).color;
  context.lineWidth = 2;
  context.beginPath();
  const lastIndex = hostTemperatureHistory.length - 1;
  const sampleWidth = (chart.width - 6) / Math.max(lastIndex, 1);
  let previous = null;
  hostTemperatureHistory.forEach((sample, index) => {
    if (sample === null) {
      previous = null;
      return;
    }
    const x = chart.width - 3 - (lastIndex - index) * sampleWidth;
    const y = chart.height - 3 - (sample - lower) * (chart.height - 6) / range;
    if (previous) context.lineTo(x, y);
    else context.moveTo(x, y);
    previous = { x, y };
  });
  context.stroke();
  if (previous) {
    context.beginPath();
    context.arc(previous.x, previous.y, 2.5, 0, 2 * Math.PI);
    context.fill();
  }
}

function yn(v) {
  return v ? 'yes' : 'no';
}

function summarizeJson(id, data) {
  if (!data || typeof data !== 'object') return 'No data';
  if (id === 'host') {
    const m = data.memory || {};
    return `CPU ${data.cpu_percent ?? '-'}% | RAM ${m.used_mb ?? '-'}/${m.total_mb ?? '-'} MB (${m.used_pct ?? '-'}%)`;
  }
  if (id === 'mscl') {
    const connected = yn(!!data.connected);
    const paused = yn(!!data.stream_paused);
    const q = data.stream_queue_depth ?? '-';
    const pingAge = data.ping_age_sec ?? '-';
    return `Connected: ${connected} | Stream paused: ${paused} | Queue: ${q} | Ping age: ${pingAge}s`;
  }
  if (id === 'usb') {
    const items = Array.isArray(data.usb_devices) ? data.usb_devices : [];
    if (!items.length) return 'No external USB devices';
    return items.map((item) => `${item.vendor_id}:${item.product_id} ${item.manufacturer || ''} ${item.product || ''}`.trim()).join('\n');
  }
  if (id === 'influx') {
    return `Status: ${data.status ?? '-'} | Version: ${data.version ?? '-'}`;
  }
  if (id === 'grafana') {
    return `Database: ${data.database ?? '-'} | Version: ${data.version ?? '-'}`;
  }
  if (id === 'grafapp') {
    return `Status: ${data.status ?? '-'} | Bucket: ${data.influx_bucket ?? '-'} | Org: ${data.influx_org ?? '-'}`;
  }
  if (id === 'redlab') {
    const channels = Array.isArray(data.last_channels) ? data.last_channels.length : 0;
    const skipped = data.skipped_channels ?? 0;
    const mode = data.read_mode ?? '-';
    const hz = data.loop_hz ?? '-';
    return `State: ${data.status ?? '-'} | Connected: ${yn(!!data.connected)} | Influx OK: ${yn(!!data.influx_ok)} | Channels: ${channels} | Skipped: ${skipped} | Mode: ${mode} | Hz: ${hz}`;
  }
  if (id === 'svcctl') {
    const targets = Array.isArray(data.targets) ? data.targets.join(', ') : '-';
    const pauses = data.manual_pauses || {};
    const pausedTargets = Object.keys(pauses);
    return `Status: ${data.status ?? '-'} | Targets: ${targets} | User stopped: ${pausedTargets.length ? pausedTargets.join(', ') : 'none'}`;
  }
  if (id === 'pyrometer') {
    const devices = data.devices || {};
    const lines = Object.values(devices).map((item) => {
      const targetHz = item.logging_target_hz ?? '-';
      const loggedHz = item.effective_logged_hz ?? '-';
      return `${item.display_name || item.device_name || 'device'}: state=${item.status ?? '-'} port=${item.port ?? '-'} present=${yn(!!item.port_present)} connected=${yn(!!item.connected)} TObj=${item.object_temperature_c ?? item.last_measurement_c ?? '-'} C target=${targetHz} Hz logged=${loggedHz} Hz`;
    });
    return lines.length ? lines.join('\n') : 'No pyrometer devices configured';
  }
  if (id === 'messkluppe') {
    return `Mode: ${data.fake_mode ? 'fake' : 'real'} | Running: ${yn(!!data.collector_running)} | Influx: ${yn(!!data.influx_configured)} | Packets: ${data.packets_received ?? 0} | Writes: ${data.records_written ?? 0} | Errors: ${data.last_error || 'none'}`;
  }
  if (id === 'vibration') {
    return `Status: ${data.status ?? '-'} | Port: ${data.port || 'not selected'} @ ${data.baud ?? '-'} | Online: ${data.sensors_online ?? 0}/${data.sensors_enabled ?? 0} | Cycle: ${data.cycle_ms ?? '-'} ms | Errors: ${data.last_error || 'none'}`;
  }
  if (id === 'cameras' || id === 'camera') {
    const score = Number.isFinite(data.analysis_score) && Number.isFinite(data.analysis_threshold)
      ? ` | Score: ${data.analysis_score.toFixed(2)} / ${data.analysis_threshold.toFixed(2)}` : '';
    const quality = data.preview_quality;
    const stream = quality ? `\nStream: ${quality.state} | Decoder errors: ${quality.decoder_errors} | Excluded frames: ${quality.discarded_frames}` : '';
    return `Recorder: ${data.service ?? '-'} | Detection: ${data.analysis_state ?? 'offline'} | Mode: ${data.recording_mode ?? '-'}\nBaseline: ${data.baseline_ready ? 'ready' : 'not learned'} | Saved clips: ${Array.isArray(data.clips) ? data.clips.length : 0}\nEvent window: ${data.pre_seconds ?? '-'}s before / ${data.post_seconds ?? '-'}s after${score}${stream}`;
  }
  return JSON.stringify(data);
}

function summarizeText(id, text) {
  const t = String(text || '').trim();
  if (!t) return 'No data';
  return t.slice(0, 120).replace(/\s+/g, ' ');
}

async function fetchWithTimeout(url, options = {}, timeoutMs = 2500) {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...options, signal: controller.signal });
  } finally {
    clearTimeout(timeoutId);
  }
}

function serviceIsPaused(target, sharedResponses) {
  if (!target) return false;
  const svcctlData = sharedResponses.get('/probe/svcctl-data');
  return !!(svcctlData && svcctlData.manual_pauses && svcctlData.manual_pauses[target]);
}

function cameraHealthy(d) {
  return !!d && ['paused', 'buffering', 'saving_event', 'recording'].includes(d.service)
    && !['recovering', 'unavailable'].includes(d.preview_quality?.state)
    && (d.recording_mode !== 'anomaly'
      || ['normal', 'suspect', 'anomaly', 'paused', 'learning', 'training'].includes(d.analysis_state));
}

// One camera: badge text, severity and detail text from its dashboard status.
function judgeCamera(data) {
  const details = summarizeJson('camera', data);
  const ok = cameraHealthy(data);
  if (ok && data.recording_mode === 'anomaly') {
    if (data.analysis_state === 'anomaly') return { level: 'warn', badge: 'anomaly', details };
    if (data.service === 'paused' && ['paused', 'learning', 'training'].includes(data.analysis_state)) {
      return { level: 'warn', badge: data.analysis_state, details };
    }
  }
  return { level: ok ? 'ok' : 'warn', badge: ok ? 'up' : 'degraded', details };
}

async function probeOneCamera(camera, pauses) {
  if (pauses[camera.target]) {
    return { camera, level: 'warn', badge: 'paused', details: 'User stopped from Service Control' };
  }
  try {
    const res = await fetchWithTimeout(camera.status_url, { cache: 'no-store' });
    if (!res.ok) return { camera, level: 'err', badge: 'down', details: `HTTP ${res.status}` };
    return { camera, ...judgeCamera(JSON.parse((await res.text()) || '{}')) };
  } catch (e) {
    return { camera, level: 'err', badge: 'down', details: e.message || 'request failed' };
  }
}

const BADGE_SEVERITY = { anomaly: 3, degraded: 2, learning: 1, training: 1, paused: 0 };

function overallCameraState(results) {
  if (!results.length) return { level: 'warn', badge: 'no cameras' };
  const failed = results.filter((r) => r.level === 'err');
  if (failed.length) return { level: 'err', badge: 'down' };
  const warned = results.filter((r) => r.level === 'warn')
    .sort((a, b) => (BADGE_SEVERITY[b.badge] ?? 1) - (BADGE_SEVERITY[a.badge] ?? 1));
  if (warned.length) return { level: 'warn', badge: warned[0].badge };
  return { level: 'ok', badge: 'up' };
}

function renderCameraList(results) {
  const st = document.getElementById('st-cameras');
  const dt = document.getElementById('dt-cameras');
  const overall = overallCameraState(results);
  st.className = `status ${overall.level}`;
  st.textContent = overall.badge;
  const activeCamera = results.find((result) => result.level === overall.level && result.badge === overall.badge)?.camera;
  st.href = activeCamera?.path || '/cameras/';
  st.title = `Open ${activeCamera?.label || activeCamera?.id || 'Cameras'}`;
  st.setAttribute('aria-label', `${st.title}: ${overall.badge}`);
  dt.textContent = '';
  results.forEach((result) => {
    const line = document.createElement('div');
    line.className = 'cam-line';
    const name = document.createElement('a');
    name.className = 'cam-name';
    name.href = result.camera.path;
    name.textContent = result.camera.label || result.camera.id;
    const badge = document.createElement('a');
    badge.className = `status ${result.level}`;
    badge.textContent = result.badge;
    badge.href = result.camera.path;
    badge.title = `Open ${name.textContent}`;
    badge.setAttribute('aria-label', `${badge.title}: ${result.badge}`);
    const text = document.createElement('span');
    text.className = 'cam-text';
    text.textContent = result.details;
    line.appendChild(name);
    line.appendChild(badge);
    line.appendChild(text);
    dt.appendChild(line);
  });
  const note = document.createElement('div');
  note.className = 'cam-note';
  note.textContent = 'Analysis: one shared worker for all cameras';
  dt.appendChild(note);
}

async function probeCameras(s) {
  try {
    const res = await fetchWithTimeout(s.url, { cache: 'no-store' });
    if (!res.ok) {
      setState(s.id, 'err', 'down', `Camera list unavailable: HTTP ${res.status}`);
      return;
    }
    const list = await res.json();
    const cameras = Array.isArray(list.cameras) ? list.cameras : [];
    syncCameraControlRows(list.control_targets || cameras);
    if (list.success === false) {
      setState(s.id, 'err', 'down', 'Camera application is stopped or unavailable');
      return;
    }
    const pauses = list.manual_pauses || {};
    const results = await Promise.all(cameras.map((camera) => probeOneCamera(camera, pauses)));
    renderCameraList(results);
  } catch (e) {
    setState(s.id, 'err', 'down', e.message || 'request failed');
  }
}

async function probe(s, sharedResponses) {
  if (s.type === 'cameras') return probeCameras(s);
  try {
    if (serviceIsPaused(s.target, sharedResponses)) {
      setState(s.id, 'warn', 'paused', 'User stopped from Service Control');
      return;
    }
    let cached = sharedResponses.get(s.url);
    if (!cached) {
      cached = fetchWithTimeout(s.url, { cache: 'no-store' })
        .then(async (res) => ({
          ok: res.ok,
          status: res.status,
          text: await res.text(),
        }));
      sharedResponses.set(s.url, cached);
    }
    const res = await cached;
    if (!res.ok) {
      setState(s.id, 'err', 'down', `HTTP ${res.status}`);
      return;
    }

    if (s.type === 'json') {
      const data = JSON.parse(res.text || '{}');
      const ok = s.pass(data);
      const details = summarizeJson(s.id, data);
      setState(s.id, ok ? 'ok' : 'warn', ok ? 'up' : 'degraded', details, data);
    } else {
      const text = res.text;
      const ok = s.pass(text);
      const details = summarizeText(s.id, text);
      setState(s.id, ok ? 'ok' : 'warn', ok ? 'up' : 'degraded', details);
    }
  } catch (e) {
    setState(s.id, 'err', 'down', e.message || 'request failed');
  }
}

async function refreshAll() {
  if (refreshInFlight) return;
  refreshInFlight = true;
  try {
    const sharedResponses = new Map();
    try {
      const svcctlRes = await fetchWithTimeout('/probe/svcctl', { cache: 'no-store' });
      if (svcctlRes.ok) {
        sharedResponses.set('/probe/svcctl-data', await svcctlRes.json());
      }
    } catch (_e) {
      // Individual probes still render their own failure states.
    }
    await Promise.all(services.map((service) => probe(service, sharedResponses)));
    await refreshControlStates();
    document.getElementById('updated').textContent = `updated: ${new Date().toLocaleTimeString()}`;
  } finally {
    refreshInFlight = false;
  }
}

controlRows.addEventListener('click', async (e) => {
  const btn = e.target.closest('button[data-target][data-action]');
  if (!btn) return;
  const target = btn.getAttribute('data-target');
  const action = btn.getAttribute('data-action');
  const label = targetDisplayNames[target] || cameraLabels[target] || target;
  try {
    setCtrlNote(`Executing: ${action} ${label}...`);
    await controlFetch(`/api/control/services/${target}/${action}`, { method: 'POST' });
    await refreshAll();
    setCtrlNote(`Done: ${action} ${label}`);
  } catch (err) {
    setCtrlNote(`Error: ${err.message || err}`);
  }
});

refreshAll();
document.getElementById('refreshNow').addEventListener('click', refreshAll);
setInterval(refreshAll, 10000);
