/* Run with node tests/cameras_input_size_ui.js. */
async function run(source) {
  const assert = (condition, message) => { if (!condition) throw Error(message); };
  const elements = new Map(), requests = [];
  const inputSizes = ['768x432', '1024x576', '1280x720', '1536x864', '1920x1080'];
  const element = id => {
    if (!elements.has(id)) elements.set(id, {
      value: id === 'anomaly-multiplier' ? '1.25' : '', listeners: {},
      options: id === 'anomaly-input-size' ? inputSizes.map(value => ({value, hidden: false, disabled: false})) : [],
      addEventListener(type, callback) { this.listeners[type] = callback; }
    });
    return elements.get(id);
  };
  const document = {hidden: false, activeElement: null, getElementById: element, addEventListener() {}};
  const fetch = (url, options) => {
    if (!options) return new Promise(() => {});
    requests.push({url, options});
    return Promise.resolve({ok: true, json: async () => ({id: 'resize-1'})});
  };
  const api = new Function('document', 'fetch', 'Image', 'setInterval', 'setTimeout', 'performance', 'window',
    source + '\nreturn {syncInputSize, syncROI, syncDetectionControls, applyInputSize};')(
    document, fetch, class {}, () => {}, () => {}, {now: () => 0}, {});
  api.syncInputSize({input_size: '768x432'}, false);
  const select = element('anomaly-input-size');
  assert(select.value === '768x432', 'Initialize from worker settings');
  select.value = '1024x576'; select.listeners.change();
  assert(!element('anomaly-size-apply').disabled, 'Changed selection should offer Apply');
  assert(element('input-size-status').textContent.includes('learn'), 'Warn about new learning before applying');
  await api.applyInputSize();
  assert(requests[0].url === 'api/anomaly/resize', 'Use explicit resize command');
  assert(JSON.parse(requests[0].options.body).input_size === '1024x576', 'Submit selected size');
  assert(element('anomaly-learn').disabled, 'Wait for worker acknowledgment');
  api.syncInputSize({input_size: '1024x576', last_request: 'old'}, false);
  assert(select.disabled, 'Stale worker response must not confirm command');
  const state = {input_size: '1024x576', last_request: 'resize-1', retraining_required: true, state: 'untrained', baseline_ready: false};
  api.syncInputSize(state, false); api.syncDetectionControls(state, false);
  assert(!select.disabled, 'Applied selection should unlock');
  assert(element('input-size-status').textContent.includes('New learning required'), 'Keep retraining warning visible');
  assert(!element('anomaly-learn').disabled && element('anomaly-monitor').disabled, 'Allow learning but block untrained detection');
  api.syncInputSize({...state, state: 'learning'}, false);
  assert(select.disabled, 'Do not change dimensions while training');
  const html = fs.readFileSync('app/cameras/web/index.html', 'utf8');
  const options = html.match(/<select id="anomaly-input-size"[^>]*>(.*?)<\/select>/s)[1];
  let currentState = {...state, state:'untrained'};
  for (const size of ['768x432','1024x576','1280x720','1536x864','1920x1080']) {
    assert(options.includes('value="'+size+'"'), 'Offer the larger input size');
    api.syncInputSize(currentState, false);
    select.value = String(size); select.listeners.change();
    await api.applyInputSize();
    assert(JSON.parse(requests.at(-1).options.body).input_size === size, 'Submit larger size');
    const applied = {...state, input_size: size};
    api.syncInputSize(applied, false); api.syncDetectionControls(applied, false);
    currentState = applied;
    assert(element('input-size-status').textContent.includes('New learning required'), 'Require learning for larger sizes');
  }
  const values = [...options.matchAll(/value="([^"]+)"/g)].map(match=>match[1]);
  assert(values.join(',')==='768x432,1024x576,1280x720,1536x864,1920x1080','Only requested 16:9 presets are offered');
  api.syncInputSize({...state,input_size:'1920x1080',retraining_required:false},false);
  assert(element('input-size-status').textContent.includes('1920 × 1080'),'Show both input dimensions');
  assert(element('input-size-status').textContent.includes('120 × 68'),'Show rectangular heatmap grid for the default stride-sixteen model');
  const source1280 = {...state, input_size:'1920x1080', source_width:1280, source_height:720};
  api.syncROI(source1280, false); api.syncInputSize(source1280, false);
  assert(select.value === '1280x720' && !element('anomaly-size-apply').disabled,
    'Select the largest input that fits the actual source and require explicit apply');
  assert(select.options.filter(option => !option.hidden).map(option => option.value).join(',')
    === '768x432,1024x576,1280x720', 'Hide presets larger than the actual source');
  const source640 = {...source1280, source_width:640, source_height:360};
  api.syncROI(source640, false); api.syncInputSize(source640, false);
  assert(select.value === '768x432' && select.options.filter(option => !option.hidden).length === 1,
    'Keep only the minimum supported preset when the source is smaller');
  console.log('Source-limited model presets, acknowledgment, heatmap dimensions and retraining UI passed.');
}
const fs = require('node:fs');
run(fs.readFileSync('app/cameras/web/app.js', 'utf8')).catch(error => { console.error(error); process.exitCode = 1; });
