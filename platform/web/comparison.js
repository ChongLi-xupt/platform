const byId = id => document.getElementById(id);
const form = byId('compare-config');
const field = name => form.elements.namedItem(name);
const states = { queued: '等待', running: '运行中', succeeded: '完成', failed: '失败',
  cancelled: '已取消', interrupted: '已中断' };
const colors = ['#087568', '#265987', '#aa5122', '#7b5295', '#a52f58', '#76610a'];
const plot = createParetoPlot(byId('plot'), byId('reset-view'), point => {
  const { color, ...solution } = point;
  byId('solution').textContent = JSON.stringify(solution, null, 2);
  byId('solution-panel').open = true;
});
const results = new Map();
const hiddenSeries = new Set();
let environment, selected = new URLSearchParams(location.search).get('batch') || '';
let rows = [], refreshInProgress = false;

async function request(path, body) {
  const response = await fetch(path, body ? {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
  } : undefined);
  const data = await response.json();
  if (!response.ok) throw Error(data.error);
  return data;
}

function showError(error) {
  byId('batch-error').textContent = error.message;
  byId('batch-error').hidden = false;
}

function scenarioPreset() {
  const edge = field('algorithm').value === 'Edge-FML';
  const regions = environment.edge_benchmarks[field('scenario').value];
  const fixed = { regions, population: 50, generations: 20, rounds: 5, scenario_seed: 0 };
  for (const [name, value] of Object.entries(fixed)) {
    field(name).readOnly = Boolean(regions);
    if (regions) field(name).value = value;
  }
  byId('protocol').textContent = edge
    ? '所有基线均使用 Edge-FML 场景、目标和约束，在各区域独立运行。代数预算一致，实际目标评估次数可能随算法而异。'
    : '使用原仓库的五个基线实现。各算法共享场景、种群规模和代数，实际目标评估次数可能随机制而异。';
}

function configure() {
  const model = field('algorithm').value;
  const edge = model === 'Edge-FML';
  field('scenario').replaceChildren(...environment.scenarios[model].map(value => new Option(value, value)));
  field('scenario').value = edge ? 'benchmark_small' : 'medium';
  field('generations').value = edge ? 20 : 200;
  field('population').value = edge ? 50 : 80;
  field('scenario_seed').value = 123;
  document.querySelectorAll('.edge-only').forEach(label => { label.hidden = !edge; });
  byId('baselines').replaceChildren(...environment.comparison_baselines[model].map(method => {
    const label = document.createElement('label');
    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.name = 'baseline';
    checkbox.value = method;
    checkbox.checked = true;
    label.append(checkbox, method);
    return label;
  }));
  scenarioPreset();
}

function render() {
  const completed = rows.map(job => results.get(job.id)).filter(Boolean);
  const first = completed[0];
  const regions = byId('compare-region');
  const oldRegion = regions.value;
  regions.replaceChildren(...(first?.regions || []).map(r => new Option('区域 ' + r.region_id, r.region_id)));
  if (Array.from(regions.options).some(option => option.value === oldRegion)) regions.value = oldRegion;
  byId('region-label').hidden = !regions.options.length;
  byId('compare-front').hidden = !regions.options.length;
  const regionId = regions.value;
  const compatible = result => ['model_id','scenario_hash','objectives','reference_points','normalization_bounds',
    'hv_policy','front_policy','feasibility'].every(key => 
    JSON.stringify(result.metadata[key]) === JSON.stringify(first.metadata[key]));
  const series = [];
  byId('compare-rows').replaceChildren(...rows.map((job, index) => {
    const tr = document.createElement('tr');
    const result = results.get(job.id);
    const matching = result && compatible(result);
    const region = matching && result.regions.find(r => String(r.region_id) === regionId);
    const feasible = region ? region.solutions.filter(s => s.feasible) : [];
    if (feasible.length) series.push({ name: job.config.algorithm, color: colors[index], feasible });
    const metrics = region?.metrics;
    const method = document.createElement('th');
    method.scope = 'row';
    const marker = document.createElement('span');
    marker.className = 'series-key';
    marker.style.backgroundColor = colors[index];
    method.append(marker, job.config.algorithm);
    tr.append(method);
    const badge = document.createElement('span');
    badge.className = 'badge';
    badge.dataset.state = job.status;
    badge.textContent = states[job.status] || job.status;
    tr.insertCell().append(badge);
    const cells = [result ? result.algorithm_seconds.toFixed(2) + ' s' : '—',
      result && !matching ? '口径不同' : metrics ? metrics.hv.toFixed(6) : '—',
      metrics ? (100 * metrics.feasible_ratio).toFixed(1) + '%' : '—',
      region ? feasible.length : '—'];
    for (const text of cells) tr.insertCell().textContent = text;
    const link = document.createElement('a');
    link.href = '/?job=' + job.id;
    link.textContent = '查看';
    link.setAttribute('aria-label', '查看 ' + job.config.algorithm + ' 实验记录');
    tr.insertCell().append(link);
    return tr;
  }));
  if (first) {
    byId('compare-units').textContent = first.metadata.objectives.map(o => o.name + '（' + o.unit + '）').join(' · ');
    const labels = ['时延', first.metadata.model_id === 'pfdm-native-resource-proxy-v1' ? '能耗代理' : '能耗', '安全风险'];
    const domain = series.flatMap(({ name, color, feasible }) =>
      feasible.map(solution => ({ ...solution, id: name + ' / ' + solution.id, algorithm: name, color })));
    const updatePlot = () => {
      const visible = domain.filter(point => !hiddenSeries.has(point.algorithm));
      plot.setData(visible, labels, series.length ? '请选择要显示的算法' : '当前区域没有可行解', domain);
    };
    const legend = byId('series-legend');
    legend.querySelectorAll('label').forEach(label => label.remove());
    legend.hidden = !series.length;
    for (const { name, color } of series) {
      const label = document.createElement('label');
      const checkbox = document.createElement('input');
      const marker = document.createElement('span');
      marker.className = 'series-key';
      marker.style.backgroundColor = color;
      checkbox.type = 'checkbox';
      checkbox.checked = !hiddenSeries.has(name);
      checkbox.onchange = () => {
        if (checkbox.checked) hiddenSeries.delete(name);
        else hiddenSeries.add(name);
        updatePlot();
        byId('solution').textContent = '尚未选择方案';
        byId('solution-panel').open = false;
      };
      label.append(checkbox, marker, name);
      legend.append(label);
    }
    updatePlot();
    byId('solution').textContent = '尚未选择方案';
    byId('solution-panel').open = false;
  }
}

async function refresh() {
  if (refreshInProgress) return;
  refreshInProgress = true;
  try {
    const jobs = await request('/api/jobs');
    const batches = new Map();
    for (const job of jobs.filter(job => job.batch_id).reverse()) {
      if (!batches.has(job.batch_id)) batches.set(job.batch_id, []);
      batches.get(job.batch_id).push(job);
    }
    if (!batches.has(selected)) selected = Array.from(batches.keys()).at(-1) || '';
    const picker = byId('batch');
    const ids = Array.from(batches.keys()).reverse();
    const unchanged = ids.length === picker.options.length &&
      ids.every((id, index) => id === picker.options[index].value);
    if (!unchanged) picker.replaceChildren(...ids.map(id => {
      const first = batches.get(id)[0];
      return new Option(first.config.algorithm + ' · ' + first.config.scenario + ' · ' +
        new Date(first.created).toLocaleString(), id);
    }));
    picker.disabled = !ids.length;
    picker.value = selected;
    const requestedBatch = selected;
    const next = batches.get(requestedBatch) || [];
    await Promise.all(next.filter(job => job.status === 'succeeded' && !results.has(job.id)).map(async job => {
      results.set(job.id, await request('/api/jobs/' + job.id + '/result'));
    }));
    if (selected !== requestedBatch) return;
    if (JSON.stringify(next) !== JSON.stringify(rows)) {
      rows = next;
      render();
    }
    byId('cancel-batch').hidden = !rows.some(job => ['queued', 'running'].includes(job.status));
    const finished = rows.filter(job => !['queued', 'running'].includes(job.status)).length;
    const status = '已结束 ' + finished + ' / ' + rows.length;
    byId('batch-progress').hidden = byId('batch-table').hidden = !rows.length;
    byId('batch-empty').hidden = !!rows.length;
    byId('progress').max = rows.length || 1;
    byId('progress').value = finished;
    if (byId('batch-message').textContent !== status) byId('batch-message').textContent = status;
  } finally {
    refreshInProgress = false;
  }
}

field('algorithm').onchange = configure;
field('scenario').onchange = scenarioPreset;
byId('compare-region').onchange = render;
byId('batch').onchange = event => {
  selected = event.target.value;
  hiddenSeries.clear();
  history.replaceState(null, '', '?batch=' + selected);
  byId('batch-error').hidden = true;
  refresh().catch(showError);
};
byId('cancel-batch').onclick = async event => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    await request('/api/comparison/cancel', { id: selected });
    await refresh();
  } catch (error) { showError(error); }
  finally { button.disabled = false; }
};
form.onsubmit = async event => {
  event.preventDefault();
  const submit = event.submitter;
  submit.disabled = true;
  byId('batch-error').hidden = true;
  try {
    const { baseline, ...config } = Object.fromEntries(new FormData(form));
    for (const key of ['seed', 'scenario_seed', 'population', 'generations', 'rounds', 'regions']) config[key] = Number(config[key]);
    const baselines = new FormData(form).getAll('baseline');
    const batch = await request('/api/comparison', { config, baselines });
    selected = batch.id;
    hiddenSeries.clear();
    history.replaceState(null, '', '?batch=' + selected);
    await refresh();
    byId('batch-results').focus();
  } catch (error) { showError(error); }
  finally { submit.disabled = false; }
};
request('/api/environment').then(data => {
  environment = data;
  configure();
  form.querySelector('button').disabled = false;
  setInterval(() => refresh().catch(showError), 2500);
  return refresh();
}).catch(showError);
