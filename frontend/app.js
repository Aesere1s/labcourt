(function () {
  const steps = [
    { key: 'files', number: '01', label: '文件上传' },
    { key: 'rule', number: '02', label: '论文规则' },
    { key: 'mapping', number: '03', label: '数据映射' },
    { key: 'run', number: '04', label: '复算任务' },
    { key: 'results', number: '05', label: '差异结果' },
    { key: 'decision', number: '06', label: '用户决策' },
    { key: 'export', number: '07', label: '报告导出' }
  ];

  const $ = (selector) => document.querySelector(selector);
  const esc = (value) => String(value ?? '').replace(/[&<>'"]/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[char]));
  const fmt = (value, digits = 4) => {
    if (value === null || value === undefined || value === '') return '—';
    const number = Number(value);
    return Number.isFinite(number) ? number.toLocaleString('zh-CN', { maximumFractionDigits: digits }) : esc(value);
  };
  const pct = (value) => {
    if (value === null || value === undefined || value === '') return '—';
    const number = Number(value);
    return Number.isFinite(number) ? `${number.toFixed(3)}%` : '—';
  };

  const statusMeta = {
    not_created: ['尚未创建', 'neutral'], uploading: ['上传中', 'active'], uploaded: ['已上传', 'ok'], extracting: ['规则提取中', 'active'],
    awaiting_rule_confirmation: ['等待规则确认', 'warn'], awaiting_field_mapping: ['等待字段映射', 'warn'], queued: ['排队中', 'active'], processing: ['处理中', 'active'],
    completed: ['复算完成', 'ok'], awaiting_user_decision: ['等待用户决策', 'warn'], exportable: ['可以导出', 'ok'], export_blocked: ['导出被阻止', 'error'],
    failed: ['处理失败', 'error'], cancelled: ['已取消', 'neutral'], extracted: ['已提取，待确认', 'warn'], needs_context: ['缺少上下文', 'error'],
    confirmed: ['已确认，可执行', 'ok'], running: ['正在计算', 'active'], passed: ['在当前容差内', 'ok'], different: ['存在差异', 'error'],
    not_evaluable: ['未核验', 'error'], suspended: ['已挂起复核', 'warn'], idle: ['等待提交', 'neutral'], ready: ['已就绪', 'ok'], blocked: ['导出被阻止', 'error'],
    generating: ['生成中', 'active'], not_started: ['未开始', 'neutral'], saved: ['已保存', 'ok'], failed_export: ['导出失败', 'error']
  };

  const pageParams = new URLSearchParams(window.location.search);
  const requestedTaskId = pageParams.get('task_id');
  let taskId = requestedTaskId || (pageParams.get('mode') === 'http' ? '' : 'task_demo_001');
  const apiProfile = pageParams.get('profile') || 'paperprobe-v2';
  const openWebUiBase = pageParams.get('webui') || localStorage.getItem('paperprobe.openWebUiBase') || 'http://127.0.0.1:5175/';
  const paperApiBase = pageParams.get('paper_api') || pageParams.get('api') || localStorage.getItem('paperprobe.paperApiBase') || 'http://127.0.0.1:8000';
  let api = pageParams.get('mode') === 'http'
    ? window.PaperProbeApi.createHttpApi({ baseUrl: pageParams.get('api') || undefined, profile: apiProfile, taskId, evidenceId: pageParams.get('evidence_id') || undefined })
    : window.PaperProbeApi.createMockApi('normal');
  const paperRecordApi = window.PaperProbeApi.createHttpApi({ baseUrl: paperApiBase, profile: 'legacy-record' }).paperRecords;
  let data = null;
  let activeStep = 'files';
  let busy = false;
  let selectedResultId = null;
  let exportPreview = null;
  let evidenceSearch = '';
  let loadError = null;
  let paperRecord = null;
  let paperRecordBusy = false;
  let paperRecordError = '';
  let paperRecordFile = null;
  let selectedPaperField = '';
  let rangeDrag = null;
  $('#scenarioSelect').disabled = api.mode === 'http';

  function buildWorkbenchUrl() {
    const url = new URL(window.location.href);
    url.search = '';
    url.hash = '';
    if (data?.task?.task_id) url.searchParams.set('task_id', data.task.task_id);
    if (api.mode === 'http') {
      url.searchParams.set('mode', 'http');
      const apiBase = pageParams.get('api') || localStorage.getItem('paperprobe.apiBase');
      if (apiBase) url.searchParams.set('api', apiBase);
      if (apiProfile) url.searchParams.set('profile', apiProfile);
      if (data?.task?.evidence_id) url.searchParams.set('evidence_id', data.task.evidence_id);
      if (openWebUiBase) url.searchParams.set('webui', openWebUiBase);
    }
    return url.toString();
  }

  function buildOpenWebUiUrl() {
    if (!data?.task?.evidence_id) throw new Error('当前任务没有 evidence_id');
    const url = new URL(openWebUiBase, window.location.href);
    if (!/^https?:$/.test(url.protocol)) throw new Error('Open WebUI 地址必须使用 http 或 https');
    const question = `请查询证据编号 ${data.task.evidence_id} 的论文数据核验结果，说明复算值、差异和导出状态。`;
    url.searchParams.set('q', question);
    url.searchParams.set('labcourt_evidence_id', data.task.evidence_id);
    url.searchParams.set('labcourt_question', question);
    url.searchParams.set('labcourt_task_id', data.task.task_id || '');
    url.searchParams.set('labcourt_workbench_url', buildWorkbenchUrl());
    return url.toString();
  }

  window.PaperProbeWorkbench = {
    version: 'stage15',
    getWorkbenchUrl: () => buildWorkbenchUrl(),
    getOpenWebUiUrl: () => buildOpenWebUiUrl()
  };

  function normalizeStateShape(value) {
    const source = value && typeof value === 'object' ? value : {};
    const state = source.task || source.paper || source.rule ? { ...source } : source.task_id ? { task: source } : { ...source };
    state.task = state.task && typeof state.task === 'object' && !Array.isArray(state.task) ? state.task : {};
    state.paper = state.paper && typeof state.paper === 'object' && !Array.isArray(state.paper) ? state.paper : {};
    state.rule = state.rule && typeof state.rule === 'object' && !Array.isArray(state.rule) ? state.rule : {};
    state.rule.paper_source = state.rule.paper_source && typeof state.rule.paper_source === 'object' && !Array.isArray(state.rule.paper_source) ? state.rule.paper_source : {};
    state.rule.tolerance = state.rule.tolerance && typeof state.rule.tolerance === 'object' && !Array.isArray(state.rule.tolerance) ? state.rule.tolerance : {};
    state.rule.variables = Array.isArray(state.rule.variables) ? state.rule.variables.filter((item) => item && typeof item === 'object') : [];
    state.rule.conditions = Array.isArray(state.rule.conditions) ? state.rule.conditions : [];
    state.datasets = Array.isArray(state.datasets) ? state.datasets.filter((item) => item && typeof item === 'object').map((item) => ({ ...item, columns: Array.isArray(item.columns) ? item.columns.filter((column) => column && typeof column === 'object') : [], rows: Array.isArray(item.rows) ? item.rows.filter(Array.isArray) : [] })) : [];
    state.mappings = Array.isArray(state.mappings) ? state.mappings.filter((item) => item && typeof item === 'object').map((item) => ({ ...item, source: typeof item.source === 'string' ? item.source : '', unit: typeof item.unit === 'string' ? item.unit : '' })) : [];
    state.errors = Array.isArray(state.errors) ? state.errors.filter((item) => item && typeof item === 'object') : [];
    state.run = state.run && typeof state.run === 'object' && !Array.isArray(state.run) ? state.run : {};
    const normalizeResult = (item) => {
      if (!item || typeof item !== 'object' || Array.isArray(item)) return null;
      const source = item.source && typeof item.source === 'object' && !Array.isArray(item.source) ? item.source : {};
      const calculation = item.calculation && typeof item.calculation === 'object' && !Array.isArray(item.calculation) ? item.calculation : {};
      const difference = item.difference && typeof item.difference === 'object' && !Array.isArray(item.difference) ? item.difference : {};
      return { ...item, source: { ...source, files: Array.isArray(source.files) ? source.files : [], columns: Array.isArray(source.columns) ? source.columns : [], row_range: Array.isArray(source.row_range) ? source.row_range : [] }, calculation: { ...calculation, steps: Array.isArray(calculation.steps) ? calculation.steps : [] }, difference };
    };
    state.results = Array.isArray(state.results) ? state.results.map(normalizeResult).filter(Boolean) : [];
    state.result = normalizeResult(state.result);
    if (!state.results.length && state.result) state.results = [state.result];
    if (!state.result && state.results.length) state.result = state.results[0];
    state.exports = state.exports && typeof state.exports === 'object' && !Array.isArray(state.exports) ? state.exports : {};
    state.exports.report = state.exports.report && typeof state.exports.report === 'object' ? state.exports.report : { status: 'not_started' };
    state.exports.evidence = state.exports.evidence && typeof state.exports.evidence === 'object' ? state.exports.evidence : { status: 'not_started' };
    state.exports.csv = state.exports.csv && typeof state.exports.csv === 'object' ? state.exports.csv : { status: 'blocked', eligible: false, blocked_reasons: [] };
    state.exports.csv.blocked_reasons = Array.isArray(state.exports.csv.blocked_reasons) ? state.exports.csv.blocked_reasons : [];
    return state;
  }

  function pill(status, fallback = status) {
    const item = statusMeta[status] || [fallback, 'neutral'];
    return `<span class="status-pill ${item[1]}">${esc(item[0])}</span>`;
  }

  function exportPill(status) {
    if (status === 'failed') return pill('failed_export');
    if (status === 'generating' || status === 'pending') return pill('generating');
    if (status === 'blocked') return pill('blocked');
    if (status === 'not_started') return pill('not_started');
    return pill(status);
  }

  function stepState(key) {
    if (!data) return 'active';
    if (key === 'files') return data.paper.parse_status === 'ready' && data.datasets.every((item) => item.processing_status === 'ready') ? 'complete' : 'warn';
    if (key === 'rule') return ['confirmed', 'running', 'passed', 'different', 'suspended'].includes(data.rule.status) ? 'complete' : data.rule.status === 'needs_context' ? 'error' : 'warn';
    if (key === 'mapping') return data.mappings.length > 0 && data.mappings.every((item) => item.status === 'confirmed') ? 'complete' : data.mappings.some((item) => item.status === 'invalid') ? 'error' : 'warn';
    if (key === 'run') return data.run.status === 'completed' ? 'complete' : data.run.status === 'processing' ? 'active' : data.task.status === 'failed' ? 'error' : 'warn';
    if (key === 'results') return data.result ? (data.result.status === 'different' ? 'warn' : 'complete') : data.task.status === 'failed' ? 'error' : 'warn';
    if (key === 'decision') return data.decision || data.result?.status === 'passed' ? 'complete' : data.result?.status === 'different' ? 'warn' : 'warn';
    if (key === 'export') return data.exports?.csv?.eligible || data.exports?.evidence?.status === 'ready' ? 'complete' : 'warn';
    return 'warn';
  }

  function renderNav() {
    $('#stepNavItems').innerHTML = steps.map((step) => {
      const state = stepState(step.key);
      return `<button class="step-button ${activeStep === step.key ? 'active' : ''}" type="button" data-step="${step.key}" aria-current="${activeStep === step.key ? 'step' : 'false'}">
        <span class="step-number">${step.number}</span><span class="step-name">${step.label}</span><span class="step-state ${state}" aria-label="${state}"></span>
      </button>`;
    }).join('');
  }

  function renderHeader() {
    if (!data) return;
    $('#taskChip').textContent = `TASK / ${data.task.task_id}`;
    $('#ruleVersion').textContent = `RULE / ${data.rule.version || '—'}`;
    const taskStatus = statusMeta[data.task.status] || [data.task.status, 'neutral'];
    $('#systemMessage').textContent = `${taskStatus[0]} · ${data.scenario_label}`;
    $('#systemLed').className = `system-led ${taskStatus[1] === 'error' ? 'error' : taskStatus[1] === 'ok' ? 'ok' : ''}`;
    $('#agentMeta').textContent = data.task.evidence_id ? `当前证据 ${data.task.evidence_id} · 可带入 Open WebUI 只读查询` : '完成核验后可把 evidence_id 带入 Open WebUI';
    $('#scenarioSelect').disabled = api.mode === 'http';
    $('#scenarioSelect').value = data.scenario;
  }

  function renderFiles() {
    const paper = data.paper;
    const paperDoi = paper.doi || '—';
    const paperStatus = paper.parse_status === 'failed' ? 'failed' : paper.parse_status === 'ready' ? 'ready' : 'extracting';
    const intakeAction = api.mode === 'http'
      ? '<span class="form-hint">HTTP 模式请从下方选择文件并在预览窗口点击“上传到后端”。</span>'
      : '<button class="button button-primary" type="button" data-action="simulate-upload">模拟接收文件</button>';
    return `<div class="page-kicker">01 / FILE INTAKE</div>
      <h1 class="page-title">把核验材料放在同一张工作台。</h1>
      <p class="page-intro">先上传论文和数据文件。页面只做格式与处理状态提示，规则提取和数据判断由后端返回。</p>
      <div class="section-grid">
        <section class="card pad">
          <div class="section-heading"><h3>当前文件</h3><span class="mono">${data.datasets.length + 1} FILES</span></div>
          <div class="file-list">
            <div class="file-row"><div class="file-icon">PDF</div><div><div class="file-name">${esc(paper.file_name || 'paper.pdf')}</div><div class="file-meta">DOI ${esc(paper.doi)} · ${paper.parse_status === 'ready' ? '解析完成' : '解析失败'}</div></div>${pill(paperStatus)}</div>
            ${data.datasets.map((file) => `<div class="file-row"><div class="file-icon">CSV</div><div><div class="file-name">${esc(file.file_name)}</div><div class="file-meta">${esc(file.size_label)} · ${esc(file.checksum)}</div></div>${pill(file.processing_status, '处理中')}</div>`).join('')}
          </div>
          ${paper.parse_error ? `<div class="error-box" style="margin-top:13px">${esc(paper.parse_error)}</div>` : ''}
          <div class="row-actions">${intakeAction}<button class="button button-quiet" type="button" data-action="go-rule">查看规则</button></div>
        </section>
        <section class="lcd-panel" data-signature="lcd-status-screen">
          <div class="lcd-label">TASK READOUT / MATERIALS</div>
          <div class="lcd-value ${paperStatus === 'failed' ? 'orange' : ''}">${paperStatus === 'failed' ? 'BLOCKED' : 'READY'}</div>
          <div class="lcd-meta"><span>${data.datasets.length} DATA SOURCES</span><span>${esc(data.rule.paper_source?.figure || 'WAVEFORM')}</span></div>
          <div class="lcd-meta" style="margin-top:24px"><span>DOI</span><span>${esc(paperDoi === '—' ? paperDoi : paperDoi.slice(-8))}</span></div>
        </section>
      </div>
      <div class="section-heading"><h3>上传说明</h3><span class="mono">INPUT CONTRACT</span></div>
      <div class="section-grid wide">
        <section class="card pad"><div class="upload-slot"><div><strong>论文 PDF</strong><p>选择已下载的论文 PDF。解析状态由后端更新。</p><button class="button button-small" type="button" data-stage7-upload="paper">选择论文</button></div></div></section>
        <section class="card pad"><div class="upload-slot"><div><strong>CSV / 表格</strong><p>上传后显示列名、类型、单位和前几行数据。</p><button class="button button-small" type="button" data-action="go-mapping">查看数据映射</button></div></div></section>
      </div>`;
  }

  function ruleFormulaHtml(rule) {
    let formula = esc(rule.formula);
    rule.variables.forEach((variable) => {
      const token = esc(variable.symbol);
      formula = formula.split(token).join(`<button class="formula-token" type="button" data-variable="${esc(variable.symbol)}">${token}</button>`);
    });
    return formula;
  }

  function renderRule() {
    const rule = data.rule;
    const source = rule.paper_source || {};
    const missingSource = !source.section || !source.figure || !source.quote;
    const pendingCount = rule.status === 'confirmed' ? 0 : 1;
    const conflictCount = data.errors.filter((error) => error.code !== 'MOCK_SCENARIO').length;
    return `<div class="page-kicker">02 / PAPER RULE</div>
      <h1 class="page-title">确认论文规则，再开始复算。</h1>
      <p class="page-intro">论文原文、结构化执行定义和后端结果分层显示。结构化规则在确认前不会进入计算。</p>
      ${rule.status === 'needs_context' ? `<div class="error-box" style="margin-top:20px">${esc(data.errors[0]?.message || '当前规则缺少上下文，请补充来源、变量或单位。')}</div>` : ''}
      <section class="card pad" style="margin-top:20px">
        <div class="rule-header"><div><div class="eyebrow">RULE / ${esc(rule.version)}</div><h2 class="card-title" style="margin-top:7px">${esc(rule.target)}</h2></div>${pill(rule.status)}</div>
        <div class="rule-review-strip"><span class="mono">${pendingCount} 条规则待确认</span><span class="${missingSource ? 'warning-text' : 'ok-text'}">${missingSource ? '缺少来源字段' : '论文出处已挂接'}</span>${conflictCount ? `<span class="warning-text">${conflictCount} 条冲突提示</span>` : '<span class="ok-text">未发现后端冲突</span>'}</div>
        <div class="formula-box formula-interactive">${ruleFormulaHtml(rule)}</div>
        <p class="formula-note">${esc(rule.formula_text)}</p>
        <div class="rule-source-card"><div><div class="detail-label">PAPER SOURCE / ${esc(source.figure || '未提供图号')}</div><div class="detail-value">${esc(source.section || '章节未提供')} · 页码 ${source.page ?? '未提供'}</div></div><button class="button button-small button-quiet" type="button" data-action="open-source">跳转来源</button><p class="detail-quote">${esc(source.quote || '当前规则没有返回论文原文片段。')}</p></div>
        <div class="callout" style="margin-top:13px">${api.mode === 'http' ? '当前为氙气波形单数据集峰值规则；页面不把项目冻结的规则描述成论文逐字引文。执行前需由用户确认公式、变量、单位和区间。' : '论文原文中的“factor 12”是参考结论。上方积分比是基于论文上下文与数据文件整理出的结构化执行定义，执行前需要用户确认。'}</div>
        <div class="section-heading"><h3>适用条件</h3><span class="mono">${rule.conditions.length} CONDITIONS</span></div>
        <div class="conditions">${rule.conditions.map((condition) => `<span class="condition">${esc(condition)}</span>`).join('')}</div>
        <div class="section-heading"><h3>变量和数据列</h3><span class="mono">VARIABLE MAP</span></div>
        <table class="variable-table"><thead><tr><th>变量</th><th>含义</th><th>单位</th><th>来源列</th><th>状态</th></tr></thead><tbody>${rule.variables.map((variable) => `<tr data-variable="${esc(variable.symbol)}"><td class="variable-symbol">${esc(variable.symbol)}</td><td>${esc(variable.meaning)}</td><td class="unit">${esc(variable.unit)}</td><td class="mono">${esc(variable.source)}</td><td>${pill(variable.status, '已映射')}</td></tr>`).join('')}</tbody></table>
        ${rule.status === 'confirmed' ? '<div class="rule-confirmed-note">✓ 规则确认已保存，可在任务历史和证据包中回溯。</div>' : ''}
        <div class="row-actions"><button class="button button-primary" type="button" data-action="confirm-rule" ${rule.status === 'confirmed' ? 'disabled' : ''}>${rule.status === 'confirmed' ? '规则已确认' : '确认这条核验规则'}</button><button class="button button-quiet" type="button" data-action="open-source">查看论文出处</button></div>
      </section>`;
  }

  function mappingValidation(mapping) {
    if (!mapping.source) return { ok: false, message: '请选择数据列' };
    const variable = data.rule.variables.find((item) => item.symbol === mapping.variable);
    const sourceValue = String(mapping.source || '');
    const parts = sourceValue.split(' / ');
    const dataset = parts.length > 1
      ? data.datasets.find((item) => item.file_name === parts[0])
      : data.datasets.find((item) => item.columns?.some((column) => column.name === mapping.source));
    const column = dataset?.columns?.find((item) => item.name === (parts.length > 1 ? parts[1] : mapping.source));
    const expectedColumn = mapping.variable === 'dt' ? 'dt' : 'counts';
    if (!column) return { ok: false, message: '数据列不存在' };
    if (column.name !== expectedColumn) return { ok: false, message: `类型不匹配，应选择 ${expectedColumn}` };
    const unitMatches = mapping.variable === 'dt' ? column.unit === 'ns' : /counts/i.test(column.unit || '') && /ns/i.test(column.unit || '');
    if (!unitMatches) return { ok: false, message: `单位不匹配，应为 ${mapping.variable === 'dt' ? 'ns' : 'counts / ns / 100 UV'}` };
    const duplicate = data.mappings.some((item) => item.id !== mapping.id && item.source && item.source === mapping.source);
    if (duplicate) return { ok: false, message: '该数据列已被重复映射' };
    return { ok: mapping.status === 'confirmed', message: mapping.status === 'confirmed' ? '' : (mapping.note || '等待确认') };
  }

  function mappingPreflight() {
    const range = data.range_selection || {};
    const mappingIssues = data.mappings.map(mappingValidation).filter((result) => !result.ok);
    const rangeDomain = data.datasets.map((dataset) => dataset.data_range).filter((value) => Array.isArray(value) && value.length >= 2);
    const minRange = rangeDomain.length ? Math.max(...rangeDomain.map((value) => Number(value[0]))) : null;
    const maxRange = rangeDomain.length ? Math.min(...rangeDomain.map((value) => Number(value[1]))) : null;
    const validRange = Number.isFinite(Number(range.start)) && Number.isFinite(Number(range.end)) && Number(range.start) < Number(range.end) && (minRange === null || Number(range.start) >= minRange) && (maxRange === null || Number(range.end) <= maxRange);
    return [
      { label: '规则已确认', ok: data.rule.status === 'confirmed', detail: data.rule.status === 'confirmed' ? '规则版本已锁定' : '先完成论文规则确认' },
      { label: '必填变量已映射', ok: data.mappings.length > 0 && data.mappings.every((mapping) => mapping.status === 'confirmed' && mapping.source), detail: data.mappings.every((mapping) => mapping.status === 'confirmed') ? '3 / 3 个变量已映射' : '仍有变量等待选择数据列' },
      { label: '数据类型匹配', ok: mappingIssues.length === 0, detail: mappingIssues.length === 0 ? 'dt 和 counts 均匹配论文变量' : mappingIssues[0].message },
      { label: '单位可识别', ok: data.mappings.every((mapping) => mapping.unit), detail: data.mappings.every((mapping) => mapping.unit) ? '单位已显示' : '存在未识别单位' },
      { label: '数据区间完整', ok: validRange, detail: validRange ? `${range.start} → ${range.end} ${range.unit || 'ns'}` : minRange !== null ? `请选择 ${minRange} → ${maxRange} ${range.unit || 'ns'} 范围内的区间` : '请选择完整时间范围' },
      { label: '文件处理完成', ok: data.paper.parse_status === 'ready' && data.datasets.every((dataset) => dataset.processing_status === 'ready'), detail: '论文和数据文件均已就绪' },
      { label: '没有后端阻断错误', ok: data.errors.filter((error) => error.code !== 'MOCK_SCENARIO').length === 0 && !data.mappings.some((mapping) => mapping.status === 'invalid'), detail: data.errors.length || data.mappings.some((mapping) => mapping.status === 'invalid') ? '请处理页面中的阻断提示' : '当前没有阻断错误' }
    ];
  }

  function renderDatasetPreview(dataset) {
    const columns = dataset.columns || [];
    return `<section class="dataset-preview-card"><div class="dataset-preview-head"><div><div class="eyebrow">${esc(dataset.source_type || 'DATA')} / PREVIEW</div><h3>${esc(dataset.file_name)}</h3></div><span class="status-pill ok">${esc(dataset.processing_status || 'ready')}</span></div><div class="dataset-meta-grid"><div><span>来源文件</span><strong>${esc(dataset.file_name)}</strong></div><div><span>空值数量</span><strong>${dataset.null_count ?? '未提供'}</strong></div><div><span>数据范围</span><strong>${dataset.data_range ? `${esc(dataset.data_range[0])} → ${esc(dataset.data_range[1])}` : '未提供'}</strong></div><div><span>当前工作表</span><strong>${esc(dataset.sheet_name || '默认工作表')}</strong></div></div><div class="dataset-columns">${columns.map((column) => `<div class="dataset-column"><strong>${esc(column.name)}</strong><span>${esc(column.type)} · ${esc(column.unit || '单位未提供')}</span><small>示例值 ${esc(column.example || '—')}</small></div>`).join('')}</div><div class="mini-preview-table"><table><thead><tr>${columns.map((column) => `<th>${esc(column.name)}</th>`).join('')}</tr></thead><tbody>${(dataset.rows || []).slice(0, 3).map((row) => `<tr>${row.map((value) => `<td>${esc(value)}</td>`).join('')}</tr>`).join('')}</tbody></table></div></section>`;
  }

  function rangeChartDomain() {
    const ranges = data.datasets.map((dataset) => dataset.data_range).filter((range) => Array.isArray(range) && range.length >= 2);
    if (!ranges.length) return { min: -9, max: 269 };
    return {
      min: Math.max(...ranges.map((range) => Number(range[0]))),
      max: Math.min(...ranges.map((range) => Number(range[1])))
    };
  }

  function waveformSvg(range = data.range_selection || {}) {
    const domain = rangeChartDomain();
    const left = 40;
    const right = 680;
    const span = Math.max(Number.EPSILON, domain.max - domain.min);
    const valueToX = (value) => left + ((Number(value) - domain.min) / span) * (right - left);
    const start = Math.max(left, Math.min(right, valueToX(range.start ?? domain.min)));
    const end = Math.max(left, Math.min(right, valueToX(range.end ?? domain.max)));
    const selectionX = Math.min(start, end);
    const selectionWidth = Math.max(1, Math.abs(end - start));
    return `<svg class="waveform-svg range-chart" data-range-chart role="group" aria-label="拖动选择共同时间区间，或使用下方开始和结束输入框" viewBox="0 0 700 170" preserveAspectRatio="none"><line x1="40" y1="145" x2="680" y2="145" stroke="#8d8c84" stroke-width="1"/><line x1="40" y1="20" x2="40" y2="145" stroke="#8d8c84" stroke-width="1"/><line x1="40" y1="105" x2="680" y2="105" stroke="#d7d6cf" stroke-width="1"/><line x1="40" y1="65" x2="680" y2="65" stroke="#d7d6cf" stroke-width="1"/><path d="M40 138 L85 130 L130 133 L175 110 L220 72 L265 52 L310 58 L355 76 L400 92 L445 105 L490 111 L535 119 L580 124 L625 128 L680 132" fill="none" stroke="#171817" stroke-width="2"/><path d="M40 130 L85 121 L130 112 L175 80 L220 42 L265 25 L310 30 L355 46 L400 59 L445 73 L490 84 L535 94 L580 105 L625 112 L680 120" fill="none" stroke="#ed5b24" stroke-width="2"/><rect class="range-selection-fill" data-range-fill x="${selectionX}" y="20" width="${selectionWidth}" height="125"/><rect class="range-selection-plane" data-range-plane x="40" y="18" width="640" height="128" fill="transparent"/><line x1="40" y1="145" x2="680" y2="145" stroke="#8d8c84" stroke-width="1"/><text x="40" y="162" fill="#65655f" font-size="10" font-family="IBM Plex Mono">${esc(domain.min)} ${esc(range.unit || 'ns')}</text><text x="620" y="162" fill="#65655f" font-size="10" font-family="IBM Plex Mono">${esc(domain.max)} ${esc(range.unit || 'ns')}</text><text x="8" y="26" fill="#65655f" font-size="10" font-family="IBM Plex Mono">counts</text></svg>`;
  }

  function renderPaperRecord() {
    const record = paperRecord;
    if (!record) {
      return `<section class="paper-record-card paper-record-workbench"><div class="eyebrow">PAPER RECORD / LABCOURT</div><h3>纸面原图复核</h3><p>上传单页 PNG 或 JPEG。旧 LabCourt 服务负责图像识别、字段复算、来源坐标和复核记录。纸面核验结果会单独显示，当前规则是否关联由后端契约决定。</p><label class="paper-record-file"><span>${paperRecordFile ? esc(paperRecordFile.name) : '选择纸面记录图片'}</span><input type="file" accept="image/png,image/jpeg,.png,.jpg,.jpeg" data-paper-record-file /></label><div class="row-actions"><button class="button button-primary" type="button" data-action="upload-paper-record" ${paperRecordFile && !paperRecordBusy ? '' : 'disabled'}>上传并识别</button>${paperRecordBusy ? '<span class="status-pill active">正在处理</span>' : '<span class="status-pill neutral">尚未上传</span>'}</div>${paperRecordError ? `<div class="error-box" role="alert">${esc(paperRecordError)}</div>` : ''}<div class="paper-record-contract-note">旧 LabCourt 使用化学实验记录字段。它会保留原图、识别值和人工修改历史，不会自动并入 Figure 8 论文任务。</div></section>`;
    }
    const image = record.image || {};
    const fields = Array.isArray(record.fields) ? record.fields : [];
    const selected = fields.find((field) => field.key === selectedPaperField) || fields[0];
    const overlay = selected && Array.isArray(selected.bbox) && selected.bbox.length === 4
      ? `<rect x="${Number(selected.bbox[0])}" y="${Number(selected.bbox[1])}" width="${Math.max(1, Number(selected.bbox[2]) - Number(selected.bbox[0]))}" height="${Math.max(1, Number(selected.bbox[3]) - Number(selected.bbox[1]))}" fill="rgba(237,91,36,.16)" stroke="#ed5b24" stroke-width="4" vector-effect="non-scaling-stroke"/>`
      : '';
    const check = record.check || {};
    const review = record.review_case || {};
    return `<section class="paper-record-card paper-record-workbench"><div class="eyebrow">PAPER RECORD / ${esc(record.evidence_id || record.doc_id || '')}</div><div class="paper-record-heading"><div><h3>纸面原图复核</h3><p>${esc(record.audit_meta?.original_filename || '已上传记录')} · ${esc(record.audit_meta?.ocr?.status || 'OCR 状态未提供')}</p></div><button class="button button-small button-quiet" type="button" data-action="clear-paper-record">更换图片</button></div>${paperRecordError ? `<div class="error-box" role="alert">${esc(paperRecordError)}</div>` : ''}<div class="paper-record-inspector"><div class="paper-record-image-wrap">${image.width && image.height ? `<div class="paper-record-image-stage"><img src="${esc(paperRecordApi.imageUrl(record.doc_id))}" alt="纸面实验记录原图" /><svg class="paper-record-bbox" viewBox="0 0 ${Number(image.width)} ${Number(image.height)}" role="img" aria-label="${overlay ? '所选字段在原图中的位置' : '所选字段未定位'}">${overlay}</svg></div>` : '<div class="upload-empty">后端没有返回原图尺寸。</div>'}<p>${selected && overlay ? `已定位 ${esc(selected.key)} · [${selected.bbox.map((value) => esc(value)).join(', ')}]` : `${esc(selected?.key || '字段')}：未定位（无坐标，不绘制定位框）`}</p></div><div class="paper-record-fields">${fields.map((field) => `<article class="paper-record-field ${selected?.key === field.key ? 'selected' : ''}" data-paper-field-row data-field-key="${esc(field.key)}"><button class="paper-record-field-select" type="button" data-action="select-paper-field" data-field-key="${esc(field.key)}"><strong>${esc(field.key)}</strong><span class="status-pill ${field.status === 'confirmed' ? 'ok' : field.status === 'needs_review' ? 'warn' : 'neutral'}">${esc(field.status || '待核对')}</span></button><div class="paper-record-field-meta">原始值 ${esc(field.original_value ?? field.raw_text ?? '未提供')} · 坐标 ${Array.isArray(field.bbox) ? `[${field.bbox.map((value) => esc(value)).join(', ')}]` : '未定位'}</div><div class="paper-record-field-edit"><input data-paper-field-value aria-label="${esc(field.key)} 当前值" value="${esc(field.value ?? '')}" /><button class="button button-small button-quiet" type="button" data-action="save-paper-field" data-field-key="${esc(field.key)}" ${paperRecordBusy ? 'disabled' : ''}>保存修改</button><button class="button button-small" type="button" data-action="confirm-paper-field" data-field-key="${esc(field.key)}" ${paperRecordBusy || field.value == null || field.value === '' ? 'disabled' : ''}>确认此值</button></div></article>`).join('')}</div></div><div class="paper-record-check"><span class="status-pill ${check.status === 'passed' ? 'ok' : check.status === 'failed' ? 'error' : 'warn'}">${esc(check.status || '等待字段确认')}</span><span>记录值 ${fmt(check.observed_value, 4)} ${esc(check.unit || '')}</span><span>后端复算值 ${fmt(check.expected_value, 4)} ${esc(check.unit || '')}</span><span>差异 ${pct(check.diff_pct)}</span></div><p class="paper-record-reason">${esc(check.reason || review.reason || '复算解释和准入条件以后端返回为准。')}</p><label class="paper-record-reason-label">复核备注<textarea data-paper-review-reason placeholder="填写修正依据或挂起原因">${esc(review.reason || '')}</textarea></label><div class="row-actions"><button class="button button-quiet" type="button" data-action="review-paper-record" data-review-action="resolve" ${paperRecordBusy || check.status !== 'passed' ? 'disabled' : ''}>确认并解决</button><button class="button button-outline" type="button" data-action="review-paper-record" data-review-action="suspend" ${paperRecordBusy ? 'disabled' : ''}>挂起复核</button></div><div class="paper-record-contract-note">纸面记录由独立的 LabCourt 接口处理。它没有自动绑定到当前论文规则或 Figure 8 计算任务。</div></section>`;
  }

  function renderMapping() {
    const range = data.range_selection || { start: -9, end: 269, unit: 'ns', column: 'dt', status: 'confirmed' };
    const checks = mappingPreflight();
    const ready = checks.every((check) => check.ok);
    const options = data.datasets.flatMap((dataset) => (dataset.columns || []).map((column) => ({ value: `${dataset.file_name} / ${column.name}`, label: `${dataset.file_name} / ${column.name}`, unit: column.unit || '单位未提供' })));
    return `<div class="page-kicker">03 / DATA MAPPING</div>
      <h1 class="page-title">让每个变量都回到数据列。</h1>
      <p class="page-intro">自动匹配只提供候选。用户确认列、单位和共同时间区间后，后端才允许创建复算任务。</p>
      <div class="mapping-preview-grid">${data.datasets.map(renderDatasetPreview).join('')}</div>
      <section class="chart-card" data-signature="waveform-display" style="margin-top:20px"><div class="chart-toolbar"><span>WAVEFORM / FIGURE 8</span><span>dt ∈ [${esc(range.start)}, ${esc(range.end)}] ${esc(range.unit || 'ns')}</span></div>${waveformSvg()}<div class="chart-legend"><span class="legend-item"><i class="legend-line dark"></i>before</span><span class="legend-item"><i class="legend-line"></i>during</span><span class="muted">图表用于选择和说明数据范围，计算由后端完成。</span></div></section>
      <div class="section-heading"><h3>变量映射</h3><span class="mono">${data.mappings.filter((mapping) => mapping.status === 'confirmed').length} / ${data.mappings.length} MAPPED</span></div>
      <section class="card pad"><table class="mapping-table"><thead><tr><th>论文变量</th><th>数据列选择</th><th>单位</th><th>区间</th><th>状态</th></tr></thead><tbody>${data.mappings.map((mapping) => { const mappingSource = String(mapping.source || ''); const selected = mapping.status === 'invalid' ? '' : (mappingSource.includes(' / ') ? mappingSource : (options.find((option) => option.value.endsWith(` / ${mappingSource}`))?.value || '')); const validation = mappingValidation(mapping); const invalid = !validation.ok; return `<tr class="${invalid ? 'mapping-row-invalid' : ''}"><td class="variable-symbol">${esc(mapping.variable)}</td><td><select class="mapping-select" data-mapping-source="${esc(mapping.id)}"><option value="">选择数据列</option>${options.map((option) => `<option value="${esc(option.value)}" data-unit="${esc(option.unit)}" ${option.value === selected ? 'selected' : ''}>${esc(option.label)}</option>`).join('')}</select></td><td class="unit" data-mapping-unit="${esc(mapping.id)}">${esc(mapping.unit || '未识别')}</td><td class="mono">${esc(range.start)} → ${esc(range.end)} ${esc(range.unit || 'ns')}</td><td>${invalid ? `<span class="mapping-error">${esc(validation.message)}</span>` : pill(mapping.status, '已确认')}</td></tr>`; }).join('')}</tbody></table><div class="mapping-conversion-note">单位转换：当前案例的规则单位和数据单位一致，页面不执行数值转换。</div></section>
      <section class="range-card"><div><div class="eyebrow">RANGE SELECTION / ${esc(range.column || 'dt')}</div><h3>选择共同时间区间</h3><p>范围只作为后端筛选条件保存，浏览器不会执行积分或科学计算。</p></div><div class="range-controls"><label>开始 <input type="number" step="any" data-range-field="start" value="${esc(range.start)}" /></label><label>结束 <input type="number" step="any" data-range-field="end" value="${esc(range.end)}" /></label><label>单位 <select data-range-field="unit"><option value="ns" ${range.unit === 'ns' ? 'selected' : ''}>ns</option><option value="us" ${range.unit === 'us' ? 'selected' : ''}>μs</option></select></label></div></section>
      <section class="mapping-preflight"><div class="section-heading"><h3>提交前检查</h3><span class="mono">${checks.filter((check) => check.ok).length} / ${checks.length} READY</span></div><div class="preflight-list">${checks.map((check) => `<div class="preflight-row ${check.ok ? 'ok' : 'blocked'}"><span class="preflight-mark">${check.ok ? '✓' : '!'}</span><strong>${esc(check.label)}</strong><span>${esc(check.detail)}</span></div>`).join('')}</div></section>
      <section class="paper-record-card"><div class="eyebrow">PAPER RECORD MAPPING / OPTIONAL</div><h3>纸面记录字段</h3><p>当前演示任务没有返回 OCR 或纸面记录字段。接入后端后，这里会展示识别值、原图位置、异常和用户确认状态。</p><span class="status-pill neutral">未提供</span></section>
      <div class="row-actions"><button class="button button-primary" type="button" data-action="confirm-mapping" ${ready ? '' : 'disabled'}>${ready ? '确认字段映射' : '完成检查后继续'}</button><button class="button button-quiet" type="button" data-action="go-files">查看文件</button></div>`;
  }

  function renderRun() {
    const readyRule = data.rule.status === 'confirmed';
    const readyMapping = data.mappings.every((mapping) => mapping.status === 'confirmed');
    const readyRange = data.range_selection?.status === 'confirmed';
    const ready = readyRule && readyMapping && readyRange;
    const run = data.run || {};
    const progress = run.progress || 0;
    const runStatus = statusMeta[run.status] || [run.status || 'idle', 'neutral'];
    const canStart = ready && ['idle', 'queued'].includes(run.status) && !['processing', 'completed'].includes(data.task.status);
    const runAction = run.status === 'processing'
      ? '<button class="button button-outline" type="button" data-action="cancel-run">取消当前任务</button>'
      : run.status === 'failed' || run.status === 'cancelled'
        ? '<button class="button button-primary" type="button" data-action="retry-run">重新运行</button>'
        : run.status === 'completed'
          ? '<button class="button button-primary" type="button" disabled>任务已完成</button>'
        : `<button class="button button-primary" type="button" data-action="run-task" ${canStart ? '' : 'disabled'}>${canStart ? '提交复算任务' : '完成检查后提交'}</button>`;
    return `<div class="page-kicker">04 / DETERMINISTIC RUN</div>
      <h1 class="page-title">把确认过的规则交给后端。</h1>
      <p class="page-intro">复算任务由后端创建和执行。页面展示后端状态，不自行估算科研计算进度。</p>
      <section class="run-summary-card" style="margin-top:20px"><div class="section-heading"><h3>任务提交摘要</h3><span class="mono">${esc(data.task.task_id)}</span></div><div class="run-summary-grid"><div><span>规则</span><strong>${esc(data.rule.version)}</strong></div><div><span>数据文件</span><strong>${data.datasets.map((dataset) => esc(dataset.dataset_id)).join(' · ')}</strong></div><div><span>字段映射</span><strong>${data.mappings.length} 个必填变量</strong></div><div><span>数据区间</span><strong>${esc(data.range_selection?.start)} → ${esc(data.range_selection?.end)} ${esc(data.range_selection?.unit || 'ns')}</strong></div><div><span>纸面记录</span><strong>未提供</strong></div><div><span>运行编号</span><strong>${esc(run.run_id || '待创建')}</strong></div></div></section>
      <div class="section-grid" style="margin-top:16px"><section class="card pad"><div class="section-heading"><h3>提交前检查</h3><span class="mono">PRE-FLIGHT</span></div><div class="check-list"><div class="check-row"><span>论文规则已确认</span><span class="${readyRule ? 'check-ok' : 'check-blocked'}">${readyRule ? 'READY' : 'BLOCKED'}</span></div><div class="check-row"><span>必填变量已映射</span><span class="${readyMapping ? 'check-ok' : 'check-blocked'}">${readyMapping ? 'READY' : 'BLOCKED'}</span></div><div class="check-row"><span>共同 dt 区间完整</span><span class="${readyRange ? 'check-ok' : 'check-blocked'}">${readyRange ? 'READY' : 'BLOCKED'}</span></div><div class="check-row"><span>当前没有重复运行</span><span class="${run.status === 'processing' ? 'check-blocked' : 'check-ok'}">${run.status === 'processing' ? 'RUNNING' : 'READY'}</span></div></div><div class="row-actions">${runAction}<button class="button button-quiet" type="button" data-action="refresh-run">刷新状态</button><button class="button button-quiet" type="button" data-action="go-mapping">返回映射</button></div></section><section class="lcd-panel" data-signature="lcd-run-screen"><div class="lcd-label">RUN STATUS / BACKEND</div><div class="lcd-value ${run.status === 'processing' || run.status === 'failed' ? 'orange' : ''}">${run.status === 'processing' ? `${progress}%` : run.status === 'completed' ? 'DONE' : run.status === 'failed' ? 'FAIL' : run.status === 'cancelled' ? 'STOP' : 'WAIT'}</div><div class="progress-track"><div class="progress-value" style="width:${progress}%"></div></div><div class="run-meta"><span>${esc(run.current_step || '等待提交')}</span><span>${pill(run.status || 'idle', runStatus[0])}</span></div></section></div>
      <section class="run-status-detail"><div class="section-heading"><h3>后端状态明细</h3><span class="mono">${esc(runStatus[0])}</span></div><div class="run-detail-grid"><div><span>当前文件</span><strong>${esc(run.current_file || '等待后端返回')}</strong></div><div><span>当前规则</span><strong>${esc(run.current_rule || data.rule.rule_id)}</strong></div><div><span>当前数据范围</span><strong>${esc(run.current_range ? `${run.current_range.start} → ${run.current_range.end} ${run.current_range.unit}` : '等待后端返回')}</strong></div><div><span>失败原因</span><strong>${esc(run.failure_reason || '—')}</strong></div></div>${run.retryable ? '<div class="run-retry-note">后端允许重新运行。重新运行前请确认规则、映射和区间没有被修改。</div>' : ''}</section>`;
  }

  function resultRows() {
    if (!data) return [];
    if (Array.isArray(data.results) && data.results.length) return data.results;
    return data.result ? [data.result] : [];
  }

  function resultDetail(result) {
    const source = result.source || {};
    const paperSource = data.rule.paper_source || {};
    const variables = result.variables || { dt: `${source.row_range?.[0] ?? '—'} → ${source.row_range?.[1] ?? '—'} ns`, counts_before: '由 waveform_before.csv / counts 提供', counts_during: '由 waveform_during.csv / counts 提供' };
    return `<section class="result-detail-card"><div class="section-heading"><h3>结果详情</h3>${pill(result.status)}</div><div class="result-detail-head"><div><div class="eyebrow">RESULT / ${esc(result.result_id || '—')}</div><h3>${esc(data.rule.target)}</h3></div><span class="mono">${esc(data.rule.version)}</span></div><div class="result-detail-grid"><div><span>论文出处</span><strong>${esc(paperSource.figure || '未提供图号')} · ${esc(paperSource.section || '章节未提供')} · 页码 ${paperSource.page ?? '未提供'}</strong></div><div><span>数据来源</span><strong>${esc((source.files || []).join(' + ') || '未提供')}</strong></div><div><span>原始记录位置</span><strong>${source.row_range ? `行/区间 ${esc(source.row_range.join(' → '))} · ${esc(source.point_count || '—')} 个点` : '未提供'}</strong></div><div><span>数据列和版本</span><strong>${esc((source.columns || []).join(' / ') || '未提供')} · ${esc(data.datasets.map((dataset) => dataset.checksum).join(' · '))}</strong></div></div><div class="result-detail-columns"><div><div class="detail-label">VARIABLE VALUES</div><ul class="modal-list">${Object.entries(variables).map(([key, value]) => `<li><strong>${esc(key)}</strong> · ${esc(value)}</li>`).join('')}</ul></div><div><div class="detail-label">CALCULATION STEPS</div><ol class="calculation-steps">${(result.calculation?.steps || []).map((step) => `<li>${esc(step)}</li>`).join('')}</ol></div></div><div class="result-paper-quote"><div class="detail-label">PAPER EXCERPT</div><blockquote>${esc(paperSource.quote || '当前没有返回论文原文片段。')}</blockquote></div><div class="result-detail-waveform">${waveformSvg()}</div>${result.suggestion ? `<div class="callout" style="margin-top:13px"><strong>后端处理建议</strong><br>${esc(result.suggestion)}</div>` : '<div class="success-box" style="margin-top:13px">后端没有返回额外处理建议。</div>'}<div class="row-actions"><button class="button button-quiet" type="button" data-action="open-source">定位论文来源</button><button class="button button-quiet" type="button" data-action="go-mapping">查看数据映射</button></div></section>`;
  }

  function renderResults() {
    const results = resultRows();
    if (!results.length || data.run.status !== 'completed') return `<div class="page-kicker">05 / RESULT REVIEW</div><h1 class="page-title">结果会在复算完成后出现。</h1><div class="empty-state" style="margin-top:22px"><div><strong>${data.task.status === 'failed' ? '当前任务失败' : data.run.status === 'processing' ? '复算处理中' : '尚未生成结果'}</strong><p>${esc(data.run.failure_reason || data.errors[0]?.message || '先确认规则、完成字段映射并提交复算任务。')}</p><button class="button button-primary" type="button" data-action="go-run" style="margin-top:14px">返回复算任务</button></div></div>`;
    const selected = results.find((result) => result.result_id === selectedResultId) || results[0];
    selectedResultId = selected.result_id;
    const counts = { passed: results.filter((result) => result.status === 'passed').length, different: results.filter((result) => result.status === 'different').length, unable: results.filter((result) => result.status === 'not_evaluable').length, pending: results.filter((result) => result.status === 'different' && !result.user_decision_status).length };
    return `<div class="page-kicker">05 / RESULT REVIEW</div><h1 class="page-title">结果和来源，放在同一行上。</h1><p class="page-intro">每个数值都带有规则、数据文件和来源区间。差异描述保留后端事实，不直接宣布论文错误。</p><div class="result-summary-grid" style="margin-top:20px"><div><span>规则总数</span><strong>${results.length}</strong></div><div><span>数据点总数</span><strong>${fmt(results.reduce((total, result) => total + (result.source?.point_count || 0), 0), 0)}</strong></div><div><span>通过</span><strong class="green">${counts.passed}</strong></div><div><span>存在差异</span><strong class="red">${counts.different}</strong></div><div><span>无法判断</span><strong>${counts.unable}</strong></div><div><span>待处理</span><strong class="${counts.pending ? 'red' : 'green'}">${counts.pending}</strong></div><div><span>任务状态</span><strong>${pill(data.task.status)}</strong></div></div><div class="section-heading"><h3>结果表</h3><span class="mono">${results.length} RESULTS</span></div><section class="result-table-card"><div class="result-table-wrap"><table class="result-table"><thead><tr><th>结果编号</th><th>规则</th><th>数据区间</th><th>论文值</th><th>复算值</th><th>纸面值</th><th>绝对差异</th><th>相对差异</th><th>状态</th><th>用户处理</th></tr></thead><tbody>${results.map((result) => `<tr class="${result.result_id === selected.result_id ? 'selected' : ''}" data-result-id="${esc(result.result_id)}"><td class="mono">${esc(result.result_id)}</td><td>${esc(data.rule.target)}</td><td class="mono">${esc(result.source?.row_range?.join(' → ') || '—')}</td><td>${fmt(result.reported_value, 4)}</td><td>${fmt(result.recomputed_value, 4)}</td><td>${fmt(result.paper_record_value, 4)}</td><td>${fmt(result.difference?.absolute, 4)}</td><td>${pct(result.difference?.relative_pct)}</td><td>${pill(result.status)}</td><td>${pill(result.user_decision_status || 'pending', result.user_decision_status ? '已处理' : '待处理')}</td></tr>`).join('')}</tbody></table></div><div class="result-table-note">点击一行查看公式、变量、来源位置、复算步骤和后端建议。</div></section>${resultDetail(selected)}<div class="row-actions"><button class="button button-primary" type="button" data-action="go-decision">${counts.different ? '处理差异结果' : '查看导出状态'}</button><button class="button button-quiet" type="button" data-action="open-source">查看来源详情</button></div>`;
  }

  function renderDecision() {
    const results = resultRows();
    const pendingResults = results.filter((result) => result.status === 'different' && !result.user_decision_status);
    if (!results.length || data.run.status !== 'completed') return `<div class="page-kicker">06 / HUMAN DECISION</div><h1 class="page-title">等待结果后再做决定。</h1><div class="empty-state" style="margin-top:22px"><div><strong>当前没有待处理结果</strong><p>复算完成且后端返回需要处理的差异后，这里会显示决策选项。</p><button class="button button-primary" data-action="go-results" style="margin-top:14px">查看复算结果</button></div></div>`;
    if (!pendingResults.length) {
      const latestDecision = data.decision;
      const passedCount = results.filter((result) => result.status === 'passed').length;
      return `<div class="page-kicker">06 / HUMAN DECISION</div><h1 class="page-title">当前差异均已处理。</h1><p class="page-intro">用户决策记录已保存，论文参考值和原始记录值保持不变。</p><section class="decision-card decision-complete"><div class="rule-header"><div><div class="eyebrow">DECISION STATUS</div><h2 class="card-title" style="margin-top:7px">${latestDecision ? esc(latestDecision.decision_label || latestDecision.decision) : '无需人工裁决'}</h2></div>${pill(latestDecision?.status || 'ready')}</div>${latestDecision ? `<div class="decision-audit-grid"><div><span>决策编号</span><strong>${esc(latestDecision.decision_id || '—')}</strong></div><div><span>处理人</span><strong>${esc(latestDecision.operator_name || '—')}</strong></div><div><span>提交时间</span><strong>${esc(latestDecision.created_at ? new Date(latestDecision.created_at).toLocaleString('zh-CN') : '—')}</strong></div><div><span>备注</span><strong>${esc(latestDecision.note || '—')}</strong></div>${latestDecision.corrected_value !== undefined && latestDecision.corrected_value !== null ? `<div><span>用户修正值</span><strong>${fmt(latestDecision.corrected_value, 6)}</strong></div>` : ''}</div>` : `<div class="success-box" style="margin-top:14px">${passedCount} 条结果已在后端容差范围内，无需额外决策。</div>`}<div class="decision-export-status"><div>核验报告 ${pill(data.exports.report?.status || 'not_started')}</div><div>evidence.json ${pill(data.exports.evidence?.status || 'not_started')}</div><div>正式 CSV ${pill(data.exports.csv?.status || 'blocked')}</div></div><div class="row-actions"><button class="button button-primary" type="button" data-action="go-export">查看报告与导出状态</button><button class="button button-quiet" type="button" data-action="go-results">返回结果</button></div></section>`;
    }
    const selected = pendingResults.find((result) => result.result_id === selectedResultId) || pendingResults[0];
    selectedResultId = selected.result_id;
    return `<div class="page-kicker">06 / HUMAN DECISION</div><h1 class="page-title">明确选择这条差异的处理方式。</h1><p class="page-intro">决策会写入任务历史并回到报告和证据包。页面不会自动覆盖论文值或纸面原值。</p>${pendingResults.length > 1 ? `<label class="decision-result-picker">待处理结果<select data-decision-result>${pendingResults.map((result) => `<option value="${esc(result.result_id)}" ${result.result_id === selected.result_id ? 'selected' : ''}>${esc(result.result_id)} · ${pct(result.difference?.relative_pct)} 差异</option>`).join('')}</select></label>` : ''}<section class="decision-card" style="margin-top:18px"><div class="rule-header"><div><div class="eyebrow">DECISION REQUIRED / ${esc(selected.result_id)}</div><h2 class="card-title" style="margin-top:7px">${esc(data.rule.target)}</h2></div>${pill(selected.status)}</div><div class="summary-grid" style="margin-top:15px"><div class="summary-item"><div class="summary-label">论文参考值</div><div class="summary-value">${fmt(selected.reported_value, 4)}</div></div><div class="summary-item"><div class="summary-label">后端复算值</div><div class="summary-value red">${fmt(selected.recomputed_value, 6)}</div></div><div class="summary-item"><div class="summary-label">纸面原值</div><div class="summary-value">${fmt(selected.paper_record_value, 6)}</div></div><div class="summary-item"><div class="summary-label">相对差异 / 容差</div><div class="summary-value red">${pct(selected.difference?.relative_pct)} / ${pct(selected.difference?.tolerance_pct)}</div></div></div><div class="decision-recommendation"><div class="detail-label">后端建议</div><p>${esc(selected.suggestion || '请查看来源和计算过程后作出处理。')}</p></div><label class="field-label" for="decisionNote" style="display:block;margin-top:15px">处理备注 / 必填</label><textarea class="textarea" id="decisionNote" placeholder="记录核对依据、后续操作或复核原因。">${data.decision?.result_id === selected.result_id ? esc(data.decision.note) : ''}</textarea><div class="decision-buttons"><button class="button button-outline" type="button" data-action="decision" data-decision="correct" data-result-id="${esc(selected.result_id)}">修正</button><button class="button button-outline" type="button" data-action="decision" data-decision="retain" data-result-id="${esc(selected.result_id)}">保留原值</button><button class="button button-primary" type="button" data-action="decision" data-decision="suspend" data-result-id="${esc(selected.result_id)}">挂起复核</button></div></section>`;
  }

  function reportPreviewHtml(content) {
    return String(content || '').split(/\r?\n/).map((line) => {
      if (!line.trim()) return '<div class="report-line-spacer"></div>';
      if (line.startsWith('### ')) return `<h4>${esc(line.slice(4))}</h4>`;
      if (line.startsWith('## ')) return `<h3>${esc(line.slice(3))}</h3>`;
      if (line.startsWith('# ')) return `<h2>${esc(line.slice(2))}</h2>`;
      if (line.startsWith('- ')) return `<div class="report-bullet">• ${esc(line.slice(2))}</div>`;
      return `<p>${esc(line)}</p>`;
    }).join('');
  }

  function jsonTree(value, path = '$', depth = 0, query = '') {
    if (query && !JSON.stringify(value).toLowerCase().includes(query.toLowerCase())) return '';
    const key = path.replace(/\[(\d+)\]/g, '.$1').split('.').filter(Boolean).at(-1) || 'root';
    if (value === null || typeof value !== 'object') return `<div class="json-leaf"><span class="json-key">${esc(key)}</span><span class="json-value ${typeof value === 'string' ? 'string' : typeof value === 'number' ? 'number' : 'literal'}">${esc(value === null ? 'null' : String(value))}</span></div>`;
    const entries = Array.isArray(value) ? value.map((item, index) => [String(index), item]) : Object.entries(value);
    const resultButton = value.result_id ? `<button class="button button-small button-quiet json-locate-button" type="button" data-action="locate-evidence-result" data-result-id="${esc(value.result_id)}">定位结果</button>` : '';
    const children = entries.map(([childKey, item]) => jsonTree(item, Array.isArray(value) ? `${path}[${childKey}]` : `${path}.${childKey}`, depth + 1, query)).join('');
    return `<details class="json-node" ${depth < 1 || query ? 'open' : ''}><summary><span class="json-key">${esc(key)}</span><span class="json-type">${Array.isArray(value) ? `Array · ${entries.length}` : `Object · ${entries.length}`}</span>${resultButton}</summary><div class="json-children">${children || (query ? '<div class="json-empty">没有匹配字段。</div>' : '')}</div></details>`;
  }

  function renderExportPreview() {
    if (!exportPreview) return '<section class="export-preview-empty"><span class="eyebrow">PREVIEW / REPORT & EVIDENCE</span><p>选择“预览”后，生成的报告或 evidence.json 会显示在这里。</p></section>';
    if (exportPreview.error) return `<section class="error-box">${esc(exportPreview.error)}</section>`;
    if (exportPreview.kind === 'report') return `<section class="report-preview"><div class="report-preview-head"><div><div class="eyebrow">GENERATED REPORT / ${esc(exportPreview.artifact.filename)}</div><h3>核验报告预览</h3></div>${exportPill(data.exports.report?.status || 'ready')}</div><div class="report-document">${reportPreviewHtml(exportPreview.artifact.content)}</div></section>`;
    const evidence = exportPreview.json;
    const metadata = evidence && typeof evidence === 'object' ? { version: evidence.schema_version || evidence.version || '未提供', task: evidence.task?.task_id || data.task.task_id, evidenceId: evidence.task?.evidence_id || data.task.evidence_id, generated: evidence.generated_at || '未提供' } : null;
    const tree = evidence && typeof evidence === 'object' ? jsonTree(evidence, '$', 0, evidenceSearch.trim()) : `<pre class="evidence-raw">${esc(exportPreview.artifact.content)}</pre>`;
    return `<section class="evidence-preview"><div class="report-preview-head"><div><div class="eyebrow">EVIDENCE JSON / ${esc(exportPreview.artifact.filename)}</div><h3>证据文件预览</h3></div>${exportPill(data.exports.evidence?.status || 'ready')}</div><div class="evidence-version-grid"><div><span>结构版本</span><strong>${esc(metadata?.version || '—')}</strong></div><div><span>任务编号</span><strong>${esc(metadata?.task || '—')}</strong></div><div><span>证据编号</span><strong>${esc(metadata?.evidenceId || '—')}</strong></div><div><span>生成时间</span><strong>${esc(metadata?.generated || '未提供')}</strong></div></div><div class="evidence-tools"><label>字段搜索<input type="search" data-evidence-search placeholder="搜索字段名或值" value="${esc(evidenceSearch)}" /></label><button class="button button-small button-quiet" type="button" data-action="locate-evidence-result" data-result-id="${esc(data.result?.result_id || '')}">定位当前结果</button><button class="button button-small button-quiet" type="button" data-action="open-source">查看论文来源</button><button class="button button-small button-primary" type="button" data-action="download" data-kind="evidence">下载原始 JSON</button></div><div class="json-tree">${tree}</div></section>`;
  }

  function exportRow(kind, label, status, note, buttonLabel, blockedReasons = []) {
    const canDownload = kind === 'csv' ? data.exports.csv?.eligible === true : status === 'ready';
    const previewButton = kind !== 'csv' ? `<button class="button button-small button-quiet" type="button" data-action="preview-artifact" data-kind="${kind}" ${status === 'ready' ? '' : 'disabled'}>预览</button>` : '';
    return `<div class="export-row"><div><div class="export-name">${esc(label)}</div><div class="export-note">${esc(note)}</div>${blockedReasons.length ? `<ul class="blocked-reasons">${blockedReasons.map((reason) => `<li>${esc(reason)}</li>`).join('')}</ul>` : ''}</div><div class="export-actions">${exportPill(status)}${previewButton}<button class="button button-small ${canDownload ? 'button-primary' : ''}" type="button" data-action="download" data-kind="${kind}" ${canDownload ? '' : 'disabled'}>${esc(buttonLabel)}</button></div></div>`;
  }

  function renderExport() {
    const exports = data.exports;
    const csvStatus = exports.csv?.status || (exports.csv?.eligible ? 'ready' : 'blocked');
    const csvNote = exports.csv?.error || (exports.csv?.eligible ? '后端允许正式 CSV 导出。' : (exports.csv?.blocked_reasons || []).join('；') || '后端暂未允许正式 CSV 导出。');
    return `<div class="page-kicker">07 / EVIDENCE EXPORT</div><h1 class="page-title">把这次核验留下来。</h1><p class="page-intro">报告预览和 evidence.json 对应当前核验任务。正式 CSV 的可用性完全遵循后端资格状态。</p><div class="export-toolbar"><div><div class="detail-label">CURRENT TASK</div><strong>${esc(data.task.task_id)}</strong><span class="mono">EVIDENCE / ${esc(data.task.evidence_id)}</span></div><button class="button button-quiet" type="button" data-action="refresh-exports">刷新导出状态</button></div><div class="export-list" style="margin-top:14px">${exportRow('report', '核验报告', exports.report?.status || 'not_started', exports.report?.error || '项目、文件、规则、映射、结果、差异、决策、来源和版本信息。', '下载报告')}${exportRow('evidence', 'evidence.json', exports.evidence?.status || 'not_started', exports.evidence?.error || '机器可读的来源、规则、结果和历史证据包。', '下载 JSON')}${exportRow('csv', '正式 CSV', csvStatus, csvNote, '下载 CSV', exports.csv?.blocked_reasons || [])}</div><div class="section-heading"><h3>文件预览</h3><span class="mono">TASK / ${esc(data.task.task_id)}</span></div>${renderExportPreview()}<div class="section-heading"><h3>Agent 解释入口</h3><span class="mono">READ ONLY / EVIDENCE LINK</span></div><section class="card pad"><p class="card-subtitle">可以把当前 evidence_id 带入 Open WebUI，让 Agent 基于已保存证据解释本次核验。</p><div class="row-actions"><button class="button button-primary" type="button" data-action="copy-evidence">复制证据编号</button><button class="button button-quiet" type="button" data-action="open-agent">打开 Agent</button></div></section>`;
  }

  function renderMain() {
    const views = { files: renderFiles, rule: renderRule, mapping: renderMapping, run: renderRun, results: renderResults, decision: renderDecision, export: renderExport };
    $('#mainWorkspace').innerHTML = views[activeStep]();
  }

  function renderDetail() {
    if (!data) return;
    const source = data.rule.paper_source || {};
    const toleranceValue = Number(data.rule.tolerance?.value);
    const currentStep = steps.find((step) => step.key === activeStep);
    const toleranceLabel = Number.isFinite(toleranceValue) ? pct(toleranceValue * 100) : '—';
    $('#detailRail').innerHTML = `<div class="detail-block"><div class="rail-header"><div><div class="detail-label">CURRENT STEP</div><div class="detail-value">${esc(currentStep?.number)} / ${esc(currentStep?.label)}</div></div>${pill(data.task.status)}</div></div><div class="detail-block"><div class="detail-label">PAPER SOURCE</div><div class="detail-value">${esc(data.paper.title)}</div><ul class="detail-list"><li><span>DOI</span><span>${esc(data.paper.doi)}</span></li><li><span>章节</span><span>${esc(source.section || '未提供')}</span></li><li><span>图号</span><span>${esc(source.figure || '未提供')}</span></li><li><span>页码</span><span>${source.page ?? '未提供'}</span></li></ul>${source.quote ? `<p class="detail-quote">${esc(source.quote)}</p>` : ''}</div><div class="detail-block"><div class="detail-label">RULE / VERSION</div><div class="detail-value mono">${esc(data.rule.version)}</div><div class="detail-value" style="margin-top:10px">${esc(data.rule.formula)}</div><ul class="detail-list"><li><span>容差</span><span>${toleranceLabel}</span></li><li><span>数据区间</span><span>${esc(data.range_selection?.start ?? '—')} → ${esc(data.range_selection?.end ?? '—')} ${esc(data.range_selection?.unit || 'ns')}</span></li><li><span>证据编号</span><span>${esc(data.task.evidence_id)}</span></li></ul></div>${data.result ? `<div class="detail-block"><div class="detail-label">RESULT READOUT</div><div class="lcd-panel" style="margin-top:8px;padding:12px"><div class="lcd-label">RECOMPUTED / ${esc(data.result.status)}</div><div class="lcd-value ${data.result.status === 'different' ? 'orange' : ''}" style="font-size:28px;margin:8px 0">${fmt(data.result.recomputed_value, 4)}</div><div class="lcd-meta"><span>REF ${fmt(data.result.reported_value, 2)}</span><span>Δ ${pct(data.result.difference?.relative_pct)}</span></div></div></div>` : ''}${data.errors.length ? `<div class="detail-block"><div class="detail-label">BLOCKING REASON</div><div class="error-box" style="margin-top:8px">${esc(data.errors[0].message)}</div></div>` : ''}`;
  }

  function renderAll() {
    renderHeader();
    renderNav();
    if (!data) {
      $('#mainWorkspace').innerHTML = loadError
        ? `<div class="page-kicker">WORKBENCH / CONNECTION</div><h1 class="page-title">暂时无法读取核验任务。</h1><section class="empty-state" style="margin-top:22px"><div><strong>后端连接失败</strong><p>${esc(loadError.message || '请检查 API 地址和任务编号。')}</p><button class="button button-primary" type="button" data-action="reload" style="margin-top:14px">重新读取任务</button></div></section>`
        : '<div class="loading-state">正在读取核验任务…</div>';
      $('#detailRail').innerHTML = '';
      return;
    }
    renderMain();
    renderDetail();
  }

  function toast(message, type = 'info') {
    const node = document.createElement('div');
    node.className = `toast ${type}`;
    node.textContent = message;
    $('#toastStack').appendChild(node);
    setTimeout(() => node.remove(), 3300);
  }

  function openModal(kind, payload = {}) {
    const backdrop = $('#modalBackdrop');
    const title = $('#modalTitle');
    const body = $('#modalBody');
    const actions = $('#modalActions');
    if (kind === 'rule') {
      title.textContent = '确认这条核验规则';
      const source = data.rule.paper_source || {};
      const conflicts = data.errors.filter((error) => error.code !== 'MOCK_SCENARIO');
      body.innerHTML = `<p>你将确认当前论文原文、结构化执行定义、变量单位、数据区间和容差。确认后，任务才可以进入字段映射和复算。</p><div class="rule-modal-source"><strong>${esc(source.figure || '论文出处未提供')}</strong><span>${esc(source.section || '章节未提供')} · 页码 ${source.page ?? '未提供'}</span><blockquote>${esc(source.quote || '当前没有返回原文片段。')}</blockquote></div><div class="formula-box" style="margin-top:13px">${esc(data.rule.formula)}</div><div class="rule-modal-grid"><div><div class="detail-label">VARIABLES</div><ul class="modal-list">${data.rule.variables.map((variable) => `<li><strong>${esc(variable.symbol)}</strong> · ${esc(variable.unit)} · ${esc(variable.source)}</li>`).join('')}</ul></div><div><div class="detail-label">CONDITIONS</div><ul class="modal-list">${data.rule.conditions.map((condition) => `<li>${esc(condition)}</li>`).join('')}</ul></div></div>${conflicts.length ? `<div class="error-box" style="margin-top:13px">${conflicts.map((error) => esc(error.message)).join('；')}</div>` : '<div class="success-box" style="margin-top:13px">未发现后端冲突提示。</div>'}<label class="rule-confirm-ack"><input type="checkbox" id="ruleConfirmAck"> <span>我已核对来源、变量、单位、条件和公式。</span></label>`;
      actions.innerHTML = '<button class="button button-quiet" type="button" data-action="close-modal">返回</button><button class="button button-primary" type="button" data-action="modal-confirm-rule">确认规则</button>';
    } else if (kind === 'decision') {
      const decisionLabels = { correct: '修正', retain: '保留原值', suspend: '挂起复核' };
      title.textContent = payload.decision === 'suspend' ? '确认挂起复核' : payload.decision === 'correct' ? '确认提交修正' : '确认保留原值';
      const note = $('#decisionNote')?.value?.trim() || '';
      const targetResult = resultRows().find((result) => result.result_id === payload.resultId) || data.result;
      body.innerHTML = `<p>此记录会包含在任务历史、核验报告和 evidence.json 中。该操作不会覆盖论文参考值或纸面原值。</p><div class="decision-confirm-values"><div><span>论文参考值</span><strong>${fmt(targetResult?.reported_value, 4)}</strong></div><div><span>后端复算值</span><strong>${fmt(targetResult?.recomputed_value, 6)}</strong></div><div><span>纸面原值</span><strong>${fmt(targetResult?.paper_record_value, 6)}</strong></div></div>${payload.decision === 'correct' ? `<label class="field-label correction-value-label" for="correctedValue">用户修正值 / 必填</label><input class="correction-value-input" type="number" step="any" id="correctedValue" placeholder="输入经人工核对后的值" value="" /><p class="form-hint">请输入人工确认的修正值，不会自动填入后端复算值。</p>` : ''}<div class="callout" style="margin-top:13px">决策：${esc(decisionLabels[payload.decision] || payload.decision)}<br>备注：${esc(note || '请在提交前填写备注')}</div>`;
      actions.innerHTML = `<button class="button button-quiet" type="button" data-action="close-modal">返回修改</button><button class="button button-primary" type="button" data-action="modal-submit-decision" data-decision="${esc(payload.decision)}" data-result-id="${esc(payload.resultId || targetResult?.result_id || '')}">提交决策</button>`;
    }
    backdrop.classList.remove('hidden');
  }

  function closeModal() { $('#modalBackdrop').classList.add('hidden'); }

  async function refreshTask() {
    data = normalizeStateShape(await api.getTask(taskId));
    loadError = null;
    exportPreview = null;
    evidenceSearch = '';
    renderAll();
  }

  function mergeApiState(response, role = null) {
    const candidate = response?.data && typeof response.data === 'object' ? response.data : response;
    if (!candidate || typeof candidate !== 'object') return data;
    const isAggregate = candidate.task || candidate.paper || candidate.datasets || candidate.rule || candidate.mappings || candidate.range_selection || candidate.run || candidate.results || Object.prototype.hasOwnProperty.call(candidate, 'result') || candidate.exports;
    if (isAggregate) {
      data = {
        ...data,
        ...candidate,
        task: candidate.task ? { ...data.task, ...candidate.task } : data.task,
        paper: candidate.paper ? { ...data.paper, ...candidate.paper } : data.paper,
        rule: candidate.rule ? { ...data.rule, ...candidate.rule } : data.rule,
        run: candidate.run ? { ...data.run, ...candidate.run } : data.run,
        exports: candidate.exports ? { ...data.exports, ...candidate.exports } : data.exports
      };
      if (Object.prototype.hasOwnProperty.call(candidate, 'result')) data.result = candidate.result;
      if (Object.prototype.hasOwnProperty.call(candidate, 'results')) data.results = candidate.results;
      if (Object.prototype.hasOwnProperty.call(candidate, 'results') && !Object.prototype.hasOwnProperty.call(candidate, 'result')) data.result = Array.isArray(candidate.results) ? candidate.results[0] || null : null;
      if (Object.prototype.hasOwnProperty.call(candidate, 'result') && !Object.prototype.hasOwnProperty.call(candidate, 'results')) data.results = candidate.result ? [candidate.result] : [];
      if (Object.prototype.hasOwnProperty.call(candidate, 'mappings')) data.mappings = candidate.mappings;
      if (Object.prototype.hasOwnProperty.call(candidate, 'decision')) data.decision = candidate.decision;
      if (role === 'retry') {
        data.task.status = candidate.task?.status || candidate.task_status || 'queued';
        data.result = null;
        data.results = [];
        data.exports.csv = { status: 'blocked', eligible: false, blocked_reasons: ['复算任务尚未完成'], error: null };
      } else if (role === 'cancel' && !candidate.task?.status && candidate.run?.status === 'cancelled') {
        data.task.status = 'cancelled';
      } else if (role === 'run' && !candidate.task?.status && candidate.run?.status) {
        data.task.status = candidate.task_status || candidate.run.status;
      } else if (role === 'rule' && !candidate.task?.status && (candidate.rule?.status || candidate.status) === 'confirmed') {
        data.task.status = candidate.task_status || 'awaiting_field_mapping';
      } else if (role === 'mapping' && !candidate.task?.status && candidate.status) {
        data.task.status = candidate.task_status || (candidate.status === 'confirmed' ? 'queued' : candidate.status);
        if (['queued', 'awaiting_field_mapping', 'confirmed'].includes(candidate.status)) data.run.status = 'idle';
      }
    } else if (role === 'run' || role === 'cancel' || role === 'retry' || candidate.run_id || candidate.current_step || candidate.current_rule || candidate.progress !== undefined) {
      data.run = { ...data.run, ...candidate };
      if (candidate.task_status) data.task.status = candidate.task_status;
      else if (role === 'cancel' && candidate.status === 'cancelled') data.task.status = 'cancelled';
      else if (role === 'retry') {
        data.task.status = candidate.task_status || 'queued';
        data.result = null;
        data.results = [];
        data.exports.csv = { status: 'blocked', eligible: false, blocked_reasons: ['复算任务尚未完成'], error: null };
      } else if (role === 'run' && candidate.status && ['queued', 'processing', 'completed', 'failed', 'cancelled'].includes(candidate.status)) {
        data.task.status = candidate.task_status || candidate.status;
      }
    } else if (role === 'decision') {
      const decision = candidate.decision && typeof candidate.decision === 'object' ? candidate.decision : candidate;
      data.decision = { ...(data.decision || {}), ...decision };
    } else if (role === 'rule') {
      const rule = candidate.rule && typeof candidate.rule === 'object' ? candidate.rule : candidate;
      data.rule = { ...data.rule, ...rule };
      if (candidate.task_status) data.task.status = candidate.task_status;
      else if (rule.status === 'confirmed') data.task.status = 'awaiting_field_mapping';
    } else if (role === 'mapping') {
      if (Array.isArray(candidate.mappings)) data.mappings = candidate.mappings;
      if (candidate.range_selection) data.range_selection = candidate.range_selection;
      if (candidate.task_status) data.task.status = candidate.task_status;
      else if (['queued', 'awaiting_field_mapping'].includes(candidate.status)) data.task.status = candidate.status;
      else if (candidate.status === 'confirmed') data.task.status = 'queued';
      if (['queued', 'awaiting_field_mapping', 'confirmed'].includes(candidate.status)) data.run.status = 'idle';
    } else if (role === 'paper') {
      const paper = candidate.paper || candidate.paper_file || candidate.file || candidate;
      const paperName = paper.file_name || paper.filename || paper.name;
      if (paper.paper_id || paper.file_id || paper.file_name || paper.filename || paper.name || paper.parse_status) {
        data.paper = { ...data.paper, ...paper, ...(paperName ? { file_name: paperName } : {}) };
      }
    } else if (role === 'dataset') {
      const uploaded = candidate.dataset || candidate.data_source || candidate.file || candidate;
      const datasetName = uploaded.file_name || uploaded.filename || uploaded.name;
      const hasDatasetData = uploaded.dataset_id || uploaded.file_id || datasetName || Array.isArray(uploaded.columns) || uploaded.processing_status;
      if (hasDatasetData) {
        const normalizedUpload = { ...uploaded, ...(datasetName ? { file_name: datasetName } : {}) };
        const index = data.datasets.findIndex((item) =>
          (normalizedUpload.dataset_id && item.dataset_id === normalizedUpload.dataset_id) ||
          (normalizedUpload.file_id && item.file_id === normalizedUpload.file_id) ||
          (normalizedUpload.file_name && item.file_name === normalizedUpload.file_name)
        );
        if (index >= 0) data.datasets[index] = { ...data.datasets[index], ...normalizedUpload };
        else data.datasets.push(normalizedUpload);
      }
    } else if (candidate.result_id) {
      data.result = { ...data.result, ...candidate };
      data.results = (data.results || []).map((result) => result.result_id === candidate.result_id ? { ...result, ...candidate } : result);
      if (!data.results.some((result) => result.result_id === candidate.result_id)) data.results.push(data.result);
    } else if (candidate.rule_id && (candidate.formula || candidate.variables || candidate.conditions)) {
      data.rule = { ...data.rule, ...candidate };
    } else if (candidate.task_id && (candidate.target || candidate.status || candidate.evidence_id)) {
      data.task = { ...data.task, ...candidate };
    }
    data = normalizeStateShape(data);
    return data;
  }

  async function handleExternalUpload(file, role, uploadId) {
    if (!file) return;
    if (api.mode !== 'http') {
      window.dispatchEvent(new CustomEvent('paperprobe-upload-result', { detail: { ok: false, message: '模拟模式不会上传本地文件，请使用“模拟接收文件”完成演示。', uploadId } }));
      return;
    }
    busy = true;
    renderAll();
    try {
      const response = role === 'paper' ? await api.uploadPaper(file) : await api.uploadDataset(file, 'before');
      mergeApiState(response, role === 'paper' ? 'paper' : 'dataset');
      if (role !== 'paper' && taskId) data = normalizeStateShape(await api.getTask(taskId));
      window.dispatchEvent(new CustomEvent('paperprobe-upload-result', { detail: { ok: true, message: '后端已接收文件，处理状态以接口返回为准。', uploadId } }));
      toast('文件已提交到后端', 'success');
    } catch (error) {
      window.dispatchEvent(new CustomEvent('paperprobe-upload-result', { detail: { ok: false, message: error.message, uploadId } }));
      toast(error.message, 'error');
    } finally {
      busy = false;
      renderAll();
    }
  }

  async function handleAction(action, element) {
    if (busy && !['close-modal', 'open-export', 'cancel-run'].includes(action)) return;
    if (action === 'close-modal') return closeModal();
    if (action === 'reload') {
      busy = true;
      try { await refreshTask(); toast('任务状态已刷新', 'success'); }
      catch (error) { loadError = error; renderAll(); toast(error.message, 'error'); }
      finally { busy = false; }
      return;
    }
    if (action === 'open-export' || action === 'go-export') { activeStep = 'export'; return renderAll(); }
    if (action === 'go-rule') { activeStep = 'rule'; return renderAll(); }
    if (action === 'go-mapping') { activeStep = 'mapping'; return renderAll(); }
    if (action === 'go-files') { activeStep = 'files'; return renderAll(); }
    if (action === 'go-run') { activeStep = 'run'; return renderAll(); }
    if (action === 'go-results') { activeStep = 'results'; return renderAll(); }
    if (action === 'go-decision') { activeStep = 'decision'; return renderAll(); }
    if (action === 'open-source') { const sourceBlock = document.querySelector('#detailRail .detail-block:nth-child(2)'); sourceBlock?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); sourceBlock?.classList.add('detail-highlight'); setTimeout(() => sourceBlock?.classList.remove('detail-highlight'), 1600); toast('已定位到论文出处', 'info'); return; }
    if (action === 'simulate-upload') { data.paper.parse_status = 'ready'; data.paper.parse_error = null; data.datasets.forEach((file) => { file.processing_status = 'ready'; }); data.task.status = 'awaiting_rule_confirmation'; data.errors = []; renderAll(); toast('模拟文件已接收，等待规则确认', 'success'); return; }
    if (action === 'confirm-rule') return openModal('rule');
    if (action === 'confirm-mapping') {
      const checks = mappingPreflight();
      if (!checks.every((check) => check.ok)) { toast('提交前检查未通过，请处理阻断项', 'error'); return; }
      busy = true; renderAll();
      try { mergeApiState(await api.confirmMapping(data.task.task_id, { mappings: data.mappings, range_selection: data.range_selection }), 'mapping'); activeStep = 'run'; toast('字段映射已确认', 'success'); } catch (error) { toast(error.message, 'error'); } finally { busy = false; renderAll(); }
      return;
    }
    if (action === 'refresh-run') {
      try { const status = await api.getStatus(data.task.task_id); if (status?.run || status?.task || status?.result || status?.exports) mergeApiState(status); else data.run = { ...data.run, ...status }; renderAll(); toast('已读取最新任务状态', 'success'); } catch (error) { toast(error.message, 'error'); }
      return;
    }
    if (action === 'cancel-run') {
      busy = true;
      try { mergeApiState(await api.cancelRun(data.task.task_id, data.run.run_id), 'cancel'); toast('复算任务已取消', 'info'); } catch (error) { toast(error.message, 'error'); } finally { busy = false; renderAll(); }
      return;
    }
    if (action === 'retry-run') {
      busy = true;
      try { mergeApiState(await api.retryRun(data.task.task_id, data.run.run_id), 'retry'); toast('任务已恢复到可重新运行状态', 'info'); } catch (error) { toast(error.message, 'error'); } finally { busy = false; renderAll(); }
      return;
    }
    if (action === 'refresh-exports') {
      busy = true;
      try { const status = await api.getExportsStatus(data.task.task_id); data.exports = status?.exports || status; exportPreview = null; evidenceSearch = ''; renderAll(); toast('导出状态已刷新', 'success'); } catch (error) { toast(error.message, 'error'); } finally { busy = false; renderAll(); }
      return;
    }
    if (action === 'preview-artifact') {
      busy = true;
      try {
        const kind = element.dataset.kind;
        const artifact = api.mode === 'http' ? await api.downloadArtifact(data.task.task_id, kind) : await api.downloadArtifact(kind);
        const normalized = typeof artifact === 'string' ? { filename: `${data.task.task_id}-${kind}`, content: artifact } : artifact;
        exportPreview = { kind, artifact: normalized, json: null, error: null };
        if (kind === 'evidence') {
          try { exportPreview.json = JSON.parse(normalized.content); } catch { exportPreview.json = null; }
        }
        evidenceSearch = '';
        renderAll();
      } catch (error) {
        exportPreview = { kind: element.dataset.kind, error: error.message };
        renderAll();
        toast(error.message, 'error');
      } finally { busy = false; }
      return;
    }
    if (action === 'locate-evidence-result') {
      const resultId = element.dataset.resultId;
      if (!resultId) { toast('证据文件没有关联的结果编号', 'info'); return; }
      selectedResultId = resultId;
      activeStep = 'results';
      renderAll();
      toast(`已定位结果 ${resultId}`, 'success');
      return;
    }
    if (action === 'run-task') {
      const previousTaskStatus = data.task.status;
      const previousRun = { ...data.run };
      exportPreview = null;
      busy = true; activeStep = 'run'; data.task.status = 'processing'; data.run.status = 'processing'; data.run.progress = 42; renderAll();
      const payload = { task_id: data.task.task_id, rule_id: data.rule.rule_id, mappings: data.mappings, data_source_ids: data.task.data_source_ids, paper_record_id: null, range_selection: data.range_selection };
      try {
        mergeApiState(await api.runTask(data.task.task_id, payload), 'run');
        if (data.task.status === 'cancelled' || data.run.status === 'cancelled') {
          activeStep = 'run';
          toast('复算任务已取消', 'info');
        } else if (data.run.status === 'completed' || ['completed', 'awaiting_user_decision', 'exportable', 'export_blocked'].includes(data.task.status)) {
          activeStep = 'results';
          toast('后端复算已完成', 'success');
        } else {
          activeStep = 'run';
          toast('复算任务已提交，等待后端完成', 'info');
        }
      } catch (error) { data.task.status = previousTaskStatus; data.run = previousRun; data.errors = [{ code: 'RUN_REQUEST_FAILED', message: error.message }]; toast(error.message, 'error'); } finally { busy = false; renderAll(); }
      return;
    }
    if (action === 'decision') return openModal('decision', { decision: element.dataset.decision, resultId: element.dataset.resultId });
    if (action === 'copy-evidence') {
      try { await navigator.clipboard.writeText(data.task.evidence_id); toast('证据编号已复制', 'success'); } catch { toast(data.task.evidence_id, 'info'); }
      return;
    }
    if (action === 'open-agent') {
      try {
        window.open(buildOpenWebUiUrl(), '_blank', 'noopener,noreferrer');
        toast('已准备 Open WebUI 只读查询链接', 'info');
      } catch (error) {
        toast(error.message, 'error');
      }
      return;
    }
    if (action === 'copy-workbench-link') {
      try {
        await navigator.clipboard.writeText(buildWorkbenchUrl());
        toast('工作台链接已复制', 'success');
      } catch {
        toast(buildWorkbenchUrl(), 'info');
      }
      return;
    }
    if (action === 'download') {
      try { const artifact = api.mode === 'http' ? await api.downloadArtifact(data.task.task_id, element.dataset.kind) : await api.downloadArtifact(element.dataset.kind); const blob = new Blob([artifact.content], { type: artifact.mime }); const url = URL.createObjectURL(blob); const link = document.createElement('a'); link.href = url; link.download = artifact.filename; document.body.appendChild(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000); toast(`${artifact.filename} 已生成`, 'success'); } catch (error) { toast(error.message, 'error'); }
      return;
    }
    if (action === 'modal-confirm-rule') {
      if (!$('#ruleConfirmAck')?.checked) { toast('请先核对并勾选规则确认清单', 'error'); return; }
      const previousTaskStatus = data.task.status;
      const previousRuleStatus = data.rule.status;
      busy = true; data.task.status = 'extracting'; data.rule.status = 'running'; renderAll();
      try { mergeApiState(await api.confirmRule(data.task.task_id, data.rule.rule_id), 'rule'); closeModal(); activeStep = 'mapping'; toast('规则已确认，可以完成字段映射', 'success'); } catch (error) { data.task.status = previousTaskStatus; data.rule.status = previousRuleStatus; toast(error.message, 'error'); $('#modalBody').insertAdjacentHTML('beforeend', `<div class="error-box" style="margin-top:13px">确认失败：${esc(error.message)}</div>`); } finally { busy = false; renderAll(); }
      return;
    }
    if (action === 'modal-submit-decision') {
      const note = $('#decisionNote')?.value?.trim() || '';
      const correctedInput = $('#correctedValue')?.value?.trim() || '';
      const correctedValue = element.dataset.decision === 'correct' ? (correctedInput ? Number(correctedInput) : Number.NaN) : null;
      if (!note) { $('#modalBody').insertAdjacentHTML('beforeend', '<div class="error-box" style="margin-top:12px">请填写处理备注。</div>'); toast('处理备注为必填项', 'error'); return; }
      if (element.dataset.decision === 'correct' && !Number.isFinite(correctedValue)) { $('#modalBody').insertAdjacentHTML('beforeend', '<div class="error-box" style="margin-top:12px">请输入有效的用户修正值。</div>'); toast('修正值无效', 'error'); return; }
      busy = true;
      element.disabled = true;
      element.textContent = '正在提交…';
      try {
        let response;
        if (api.mode === 'http') {
          response = await api.submitDecision(data.task.task_id, { result_id: element.dataset.resultId, decision: element.dataset.decision, corrected_value: correctedValue, note });
          mergeApiState(response, 'decision');
          const hasTaskState = Boolean(response?.task);
          const hasResultState = Boolean(response?.result || response?.results);
          const hasExportState = Boolean(response?.exports);
          if (!hasTaskState || !hasResultState || !hasExportState) {
            const [taskState, resultState, exportState] = await Promise.all([
              api.getTask(data.task.task_id),
              api.getResult(data.task.task_id),
              api.getExportsStatus(data.task.task_id)
            ]);
            mergeApiState(taskState);
            const resultPayload = resultState?.data && typeof resultState.data === 'object' ? resultState.data : resultState;
            const resultList = Array.isArray(resultPayload)
              ? resultPayload
              : Array.isArray(resultPayload?.results)
                ? resultPayload.results
                : Array.isArray(resultPayload?.result)
                  ? resultPayload.result
                  : resultPayload?.result
                    ? [resultPayload.result]
                    : resultPayload?.result_id
                      ? [resultPayload]
                      : [];
            if (resultList.length) {
              data.results = resultList;
              data.result = resultList.find((item) => item.result_id === element.dataset.resultId) || resultList[0];
            } else {
              data.results = data.results.map((item) => item.result_id === element.dataset.resultId ? { ...item, user_decision_status: element.dataset.decision } : item);
              data.result = data.results.find((item) => item.result_id === element.dataset.resultId) || data.result;
            }
            data.exports = exportState?.exports || exportState;
          }
          const responseDecision = response?.decision || (response?.decision_id || response?.decision ? response : null);
          const decisionLabels = { correct: '修正', retain: '保留原值', suspend: '挂起复核' };
          data.decision = {
            ...(data.decision || {}),
            result_id: element.dataset.resultId,
            decision: element.dataset.decision,
            decision_label: decisionLabels[element.dataset.decision] || element.dataset.decision,
            corrected_value: correctedValue,
            note,
            status: 'saved',
            ...(responseDecision || {})
          };
          data.results = data.results.map((item) => item.result_id === element.dataset.resultId ? { ...item, user_decision_status: element.dataset.decision } : item);
          data.result = data.results.find((item) => item.result_id === element.dataset.resultId) || data.result;
        } else {
          data = await api.submitDecision(element.dataset.decision, note, correctedValue, element.dataset.resultId);
        }
        data = normalizeStateShape(data);
        closeModal();
        exportPreview = null;
        evidenceSearch = '';
        const pending = resultRows().find((result) => result.status === 'different' && !result.user_decision_status);
        if (pending) { selectedResultId = pending.result_id; activeStep = 'decision'; }
        else activeStep = 'decision';
        toast('用户决策已保存，结果与导出状态已更新', 'success');
      } catch (error) {
        toast(error.message, 'error');
        $('#modalBody').insertAdjacentHTML('beforeend', `<div class="error-box decision-submit-error" style="margin-top:12px">提交失败：${esc(error.message)}</div>`);
        const submitButton = $('#modalActions [data-action="modal-submit-decision"]');
        if (submitButton) { submitButton.disabled = false; submitButton.textContent = '重试提交'; }
      } finally { busy = false; renderAll(); }
    }
  }

  document.addEventListener('click', (event) => {
    const resultRow = event.target.closest('tr[data-result-id]');
    if (resultRow) { selectedResultId = resultRow.dataset.resultId; activeStep = 'results'; renderAll(); return; }
    const step = event.target.closest('[data-step]');
    if (step) { activeStep = step.dataset.step; renderAll(); return; }
    const variable = event.target.closest('[data-variable]');
    if (variable && !variable.dataset.action) {
      const symbol = variable.dataset.variable;
      document.querySelectorAll('.formula-token').forEach((token) => token.classList.toggle('active', token.dataset.variable === symbol));
      document.querySelectorAll('.variable-table tr[data-variable]').forEach((row) => row.classList.toggle('active', row.dataset.variable === symbol));
      return;
    }
    const action = event.target.closest('[data-action]');
    if (action) handleAction(action.dataset.action, action);
  });

  document.addEventListener('change', (event) => {
    const decisionResult = event.target.closest('[data-decision-result]');
    if (decisionResult) {
      selectedResultId = decisionResult.value;
      renderAll();
      return;
    }
    const sourceSelect = event.target.closest('[data-mapping-source]');
    if (sourceSelect && data) {
      const mapping = data.mappings.find((item) => item.id === sourceSelect.dataset.mappingSource);
      const option = sourceSelect.selectedOptions[0];
      if (mapping) {
        mapping.source = sourceSelect.value;
        mapping.unit = option?.dataset.unit || '';
        mapping.status = sourceSelect.value ? 'confirmed' : 'invalid';
        mapping.note = sourceSelect.value ? '' : '请选择数据列';
        data.errors = data.errors.filter((error) => error.code !== 'MOCK_SCENARIO');
        renderAll();
      }
      return;
    }
    const rangeField = event.target.closest('[data-range-field]');
    if (rangeField && data) {
      const range = data.range_selection || { kind: 'time_range', column: 'dt', unit: 'ns' };
      range[rangeField.dataset.rangeField] = rangeField.value;
      range.status = Number.isFinite(Number(range.start)) && Number.isFinite(Number(range.end)) && Number(range.start) < Number(range.end) ? 'confirmed' : 'invalid';
      data.range_selection = range;
      renderAll();
    }
  });

  document.addEventListener('input', (event) => {
    const search = event.target.closest('[data-evidence-search]');
    if (!search || !exportPreview?.json) return;
    evidenceSearch = search.value;
    const tree = document.querySelector('.json-tree');
    if (tree) tree.innerHTML = jsonTree(exportPreview.json, '$', 0, evidenceSearch.trim());
  });

  window.addEventListener('paperprobe-upload-request', (event) => {
    handleExternalUpload(event.detail?.file, event.detail?.role, event.detail?.uploadId);
  });

  $('#scenarioSelect').addEventListener('change', async (event) => {
    if (api.mode === 'http') { toast('真实接口模式不支持切换模拟场景', 'info'); renderAll(); return; }
    busy = true; $('#systemMessage').textContent = '正在切换模拟场景';
    try { data = normalizeStateShape(await api.setScenario(event.target.value)); exportPreview = null; evidenceSearch = ''; activeStep = 'files'; toast(`已切换到：${data.scenario_label}`, 'info'); } finally { busy = false; renderAll(); }
  });

  const boot = api.mode === 'http' && typeof api.initializeTask === 'function'
    ? api.initializeTask().then((createdTaskId) => { taskId = createdTaskId; return api.getTask(taskId); })
    : api.getTask(taskId);
  boot.then((state) => { data = normalizeStateShape(state); loadError = null; renderAll(); }).catch((error) => { loadError = error; $('#systemMessage').textContent = error.message; $('#systemLed').classList.add('error'); renderAll(); });
})();
