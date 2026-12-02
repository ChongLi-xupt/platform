const $ = selector => document.querySelector(selector);
const states = { queued: '等待', running: '运行中', succeeded: '完成', failed: '失败',
  cancelled: '已取消', interrupted: '已中断' };
const activeStates = ['queued', 'running'];
const numericFields = ['seed', 'scenario_seed', 'population', 'generations', 'rounds', 'regions'];
const field = name => $('#config').elements.namedItem(name);
const labelJob = job => [job.config.algorithm || '历史结果', job.config.scenario].filter(Boolean).join(' · ');
let env, jobs = [], current, result, selectedRegion, pollingId, currentStatus;
const checked = new Set();
const customBudget = {};
const presetFields = ['regions', 'population', 'generations', 'rounds', 'scenario_seed'];

async function api(path, body) {
  const response = await fetch(path, body === undefined ? {} : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
  });
  const value = await response.json();
  if (!response.ok) throw Error(value.error || '请求失败');
  return value;
}

function message(text, error = false) {
  const notice = $('#message');
  notice.textContent = text;
  notice.hidden = !text;
  notice.classList.toggle('error', error);
}

function handle(action) {
  return async (...args) => {
    try { await action(...args); }
    catch (error) { message(error.message, true); }
  };
}

function configure() {
  const algorithm = field('algorithm').value;
  const edge = algorithm === 'Edge-FML';
  field('scenario').replaceChildren(...env.scenarios[algorithm].map(value => new Option(value, value)));
  field('scenario').value = edge ? 'benchmark_small' : 'medium';
  $('#generation-label span').textContent = edge ? '每轮本地代数' : '迭代代数';
  document.querySelectorAll('.edge-only').forEach(el => { el.hidden = !edge; });
  updateScenario();
}

function updateScenario() {
  const regions = env.edge_benchmarks[field('scenario').value];
  const preset = { regions, population: 50, generations: 20, rounds: 5, scenario_seed: 0 };
  for (const name of presetFields) {
    const input = field(name);
    if (!input.readOnly) customBudget[name] = input.value;
    input.readOnly = Boolean(regions);
    input.value = regions ? preset[name] : customBudget[name];
  }
  $('#method-note').textContent = regions
    ? '原始基准 · ' + regions + ' 区域 · 种群 50 · 5 轮 × 20 代'
    : field('population').value + ' 个体 · ' + field('generations').value +
      (field('algorithm').value === 'Edge-FML' ? ' 代/轮 × ' + field('rounds').value + ' 轮' : ' 代');
}

function setBadge(node, state) {
  node.className = 'badge';
  node.dataset.state = state;
  node.textContent = states[state] || state;
}

function updateSelection() {
  $('#selection-bar').hidden = !checked.size;
  $('#selection-count').textContent = '已选 ' + checked.size + ' 项';
  $('#compare').disabled = checked.size < 2 || checked.size > 10;
}

function renderJobs() {
  const search = $('#job-filter').value.trim().toLowerCase().split(/\s+/);
  const nodes = jobs.filter(job => {
    const haystack = [labelJob(job), states[job.status], job.origin === 'historical_import' ? '历史导入' : '',
      job.batch_id ? '算法对比' : ''].join(' ').toLowerCase();
    return search.every(term => haystack.includes(term));
  }).map(job => {
    const row = document.createElement('div');
    row.className = 'job' + (job.id === current ? ' selected' : '');
    const check = document.createElement('input');
    check.type = 'checkbox';
    check.value = job.id;
    check.checked = checked.has(job.id);
    check.disabled = job.status !== 'succeeded';
    check.setAttribute('aria-label', '选择比较 ' + labelJob(job) + ' ' + new Date(job.created).toLocaleString());
    check.onchange = () => {
      if (check.checked) checked.add(job.id);
      else checked.delete(job.id);
      updateSelection();
    };
    const button = document.createElement('button');
    button.type = 'button';
    if (job.id === current) button.setAttribute('aria-current', 'true');
    const title = document.createElement('span');
    title.className = 'job-title';
    title.textContent = labelJob(job);
    const meta = document.createElement('span');
    meta.className = 'job-meta';
    const date = new Date(job.created);
    const origin = job.origin === 'historical_import' ? ' · 历史导入' : job.batch_id ? ' · 对比批次' : '';
    meta.textContent = date.toLocaleString('zh-CN', { hour12: false }) + origin;
    const status = document.createElement('span');
    setBadge(status, job.status);
    button.append(title, meta);
    button.onclick = handle(() => load(job.id, true));
    row.append(check, button, status);
    return row;
  });
  if (!nodes.length) {
    const empty = document.createElement('p');
    empty.className = 'muted';
    empty.textContent = jobs.length ? '没有匹配的记录' : '还没有实验记录';
    nodes.push(empty);
  }
  $('#jobs').replaceChildren(...nodes);
  updateSelection();
}

async function refresh() {
  jobs = await api('/api/jobs');
  renderJobs();
}

async function load(id, focus = false) {
  current = id;
  result = selectedRegion = currentStatus = null;
  $('#result').hidden = $('#region-label').hidden = true;
  $('#empty').hidden = false;
  $('#empty').textContent = '正在读取实验记录…';
  $('#run-context').hidden = $('#run-status').hidden = $('#cancel').hidden = true;
  $('#log').textContent = '正在读取日志…';
  $('#log-panel').open = false;
  message('');
  renderJobs();
  if (focus) {
    history.replaceState(null, '', '/?job=' + id);
    $('#results').focus();
  }
  await poll();
}

async function poll() {
  const id = current;
  if (!id || pollingId === id) return;
  pollingId = id;
  try {
    const path = '/api/jobs/' + id;
    const [job, log] = await Promise.all([api(path), api(path + '/log')]);
    if (current !== id) return;
    const previous = jobs.find(j => j.id === id);
    if (!previous || previous.status !== job.status) await refresh();
    if (current !== id) return;
    currentStatus = job.status;
    $('#run-context').textContent = labelJob(job) + (job.origin === 'historical_import' ? ' · 历史导入' : '');
    $('#run-context').hidden = $('#run-status').hidden = false;
    setBadge($('#run-status'), job.status);
    $('#cancel').hidden = !activeStates.includes(job.status);
    $('#empty').textContent = job.error || {
      queued: '实验已排队，等待运行。',
      running: '实验正在运行，可在下方查看日志。',
      failed: '实验未生成结果，请查看日志。',
      cancelled: '实验已取消。',
      interrupted: '实验已中断。',
      succeeded: '正在读取结果…'
    }[job.status];
    if (job.status === 'failed') $('#log-panel').open = true;
    $('#log').textContent = log.text || '暂无日志';
    if (job.status !== 'succeeded' || result) return;
    const value = await api(path + '/result');
    if (current !== id) return;
    result = value;
    $('#result').hidden = $('#region-label').hidden = false;
    $('#empty').hidden = true;
    $('#region').replaceChildren(...result.regions.map(r => new Option('区域 ' + r.region_id, r.region_id)));
    $('#region').disabled = !result.regions.length;
    $('#metadata').textContent = JSON.stringify({
      metadata: result.metadata, provenance: result.provenance, config: result.config,
      clusters: result.clusters, round_trace: result.round_trace
    }, null, 2);
    $('#json').href = path + '/export';
    $('#csv').href = path + '/csv';
    render();
  } finally {
    if (pollingId === id) pollingId = null;
  }
}

function objectiveLabels() {
  return ['时延', result?.metadata.model_id === 'pfdm-native-resource-proxy-v1' ? '能耗代理' : '能耗', '安全风险'];
}

const chart = createParetoPlot($('#plot'), $('#reset-view'), solution => {
  $('#decision').textContent = JSON.stringify(solution, null, 2);
});

function metric(value, digits, scale = 1, unit = '') {
  return Number.isFinite(value) ? (value * scale).toFixed(digits) + unit : '—';
}

function render() {
  selectedRegion = result.regions.find(r => String(r.region_id) === $('#region').value);
  const feasible = selectedRegion?.solutions.filter(s => s.feasible) || [];
  const metrics = selectedRegion?.metrics;
  const labels = objectiveLabels();
  $('#stats').replaceChildren(...[
    ['可行解数量', selectedRegion ? feasible.length : '—'],
    ['种群可行率', metric(metrics?.feasible_ratio, 1, 100, '%')],
    ['HV', metric(metrics?.hv, 6)],
    ['算法用时', metric(result.algorithm_seconds, 2, 1, ' s')]
  ].map(([title, value]) => {
    const stat = document.createElement('div');
    stat.className = 'stat';
    stat.textContent = title;
    const number = document.createElement('strong');
    number.textContent = value;
    stat.append(number);
    return stat;
  }));
  $('#energy-weight').textContent = labels[1] + '偏好';
  $('#metric-labels').textContent = result.metadata.objectives.map((o, i) =>
    labels[i] + ' · ' + o.name + '（' + o.unit + '）').join(' / ');
  $('#decision').textContent = '尚未选择方案';
  $('#recommend').disabled = !feasible.length;
  chart.setData(feasible, labels, selectedRegion ? undefined : '此实验没有区域结果');
}

$('#config').onsubmit = handle(async event => {
  event.preventDefault();
  const button = event.submitter;
  const config = Object.fromEntries(new FormData(event.target));
  for (const key of numericFields) config[key] = Number(config[key]);
  button.disabled = true;
  try {
    const job = await api('/api/jobs', config);
    await load(job.id, true);
  } finally { button.disabled = false; }
});
$('#refresh').onclick = handle(refresh);
$('#job-filter').oninput = renderJobs;
$('#clear-selection').onclick = () => { checked.clear(); renderJobs(); };
$('#region').onchange = render;
$('#recommend').onclick = handle(async () => {
  const value = await api('/api/jobs/' + current + '/recommend', {
    region_id: selectedRegion.region_id, weights: [...document.querySelectorAll('.weight')].map(x => Number(x.value))
  });
  $('#decision').textContent = value ? JSON.stringify(value, null, 2) : '该区域没有可行解';
});
$('#cancel').onclick = handle(async () => {
  await api('/api/jobs/' + current + '/cancel', {});
  await poll();
  await refresh();
});
$('#import').onclick = handle(async () => {
  const file = $('#file').files[0];
  if (!file) throw Error('请选择 JSON 文件');
  const job = await api('/api/import', { source: $('#source').value, result: JSON.parse(await file.text()) });
  await load(job.id, true);
});
$('#compare').onclick = handle(async () => {
  const data = await api('/api/compare', { ids: [...checked] });
  const table = document.createElement('table');
  table.className = 'compare-table';
  const header = table.createTHead().insertRow();
  for (const title of ['实验', '区域', 'HV', '可行率']) {
    const th = document.createElement('th');
    th.scope = 'col';
    th.textContent = title;
    header.append(th);
  }
  const tbody = table.createTBody();
  data.ids.forEach((id, index) => {
    const job = jobs.find(j => j.id === id);
    for (const region of data.regions[index]) {
      const row = tbody.insertRow();
      const link = document.createElement('a');
      link.href = '/?job=' + id;
      link.textContent = job ? labelJob(job) : id;
      if (job) link.title = new Date(job.created).toLocaleString();
      row.insertCell().append(link);
      for (const cell of [region.region_id, metric(region.metrics?.hv, 6),
        metric(region.metrics?.feasible_ratio, 1, 100, '%')]) row.insertCell().textContent = cell;
    }
  });
  $('#comparison').className = 'table-scroll';
  $('#comparison').replaceChildren(table);
  $('#saved-comparison').hidden = false;
  $('#saved-comparison').focus();
});

handle(async () => {
  env = await api('/api/environment');
  $('#environment').textContent = '本机服务 · 在线';
  configure();
  field('algorithm').onchange = configure;
  field('scenario').onchange = updateScenario;
  for (const name of ['population', 'generations', 'rounds']) field(name).onchange = updateScenario;
  $('#config button[type=submit]').disabled = false;
  await refresh();
  const job = new URLSearchParams(location.search).get('job');
  const recent = jobs.find(j => activeStates.includes(j.status)) ||
    jobs.find(j => j.status === 'succeeded' && j.origin === 'live');
  if (job || recent) await load(job || recent.id);
  setInterval(handle(async () => {
    if (activeStates.includes(currentStatus)) await poll();
  }), 2500);
})();

