(function () {
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const clone = (value) => JSON.parse(JSON.stringify(value));

  class PaperProbeApiError extends Error {
    constructor(message, details = {}) {
      super(message);
      this.name = 'PaperProbeApiError';
      this.status = details.status ?? null;
      this.code = details.code ?? null;
      this.requestId = details.requestId ?? null;
      this.path = details.path ?? null;
      this.details = details.details ?? null;
    }
  }

  function buildState(scenarioKey) {
    const data = window.PAPERPROBE_MOCK_DATA;
    const scenario = data.scenarios[scenarioKey] || data.scenarios.normal;
    const task = clone(data.baseTask);
    task.status = scenario.taskStatus;
    const rule = clone(data.baseRule);
    rule.status = scenario.ruleStatus;
    const mappings = clone(data.baseMappings);
    if (scenarioKey === 'mapping_error') {
      mappings[2].status = 'invalid';
      mappings[2].note = '未选择 waveform_during.csv / counts';
    }
    const resolvedExports = clone(scenario.exports);
    if (scenario.taskStatus === 'awaiting_rule_confirmation') {
      resolvedExports.report = { status: 'not_started', download_url: null, error: null };
      resolvedExports.evidence = { status: 'ready', download_url: null, error: null };
      resolvedExports.csv = { status: 'blocked', eligible: false, download_url: null, blocked_reasons: ['规则未确认'], error: null };
    }
    const runStatus = scenario.taskStatus === 'failed' ? 'failed' : scenario.taskStatus === 'processing' ? 'processing' : ['awaiting_rule_confirmation', 'awaiting_field_mapping', 'queued'].includes(scenario.taskStatus) ? 'idle' : 'completed';
    const state = {
      schema_version: 'paperprobe.contract.v0.1-proposed',
      contract_status: 'proposed',
      scenario: scenarioKey,
      scenario_label: scenario.label,
      task,
      paper: clone(data.basePaper),
      rule,
      datasets: clone(data.baseDatasets),
      mappings,
      range_selection: { kind: 'time_range', column: 'dt', start: -9, end: 269, unit: 'ns', status: 'confirmed', source: 'Figure 8 shared dt interval' },
      run: { run_id: 'run_demo_001', task_id: task.task_id, status: runStatus, current_step: scenario.taskStatus === 'failed' ? '读取数据区间' : null, current_file: null, current_rule: rule.rule_id, current_range: { start: -9, end: 269, unit: 'ns' }, progress: scenario.taskStatus === 'processing' ? 62 : runStatus === 'completed' ? 100 : 0, failure_reason: scenario.error || null, retryable: scenario.taskStatus === 'failed', cancellable: scenario.taskStatus === 'processing', cancel_requested: false },
      result: scenario.result ? clone(scenario.result) : null,
      results: scenario.result ? [clone(scenario.result)] : [],
      decision: null,
      exports: resolvedExports,
      errors: scenario.error ? [{ code: 'MOCK_SCENARIO', message: scenario.error }] : []
    };
    if (scenarioKey === 'extraction_failed') state.paper.parse_status = 'failed';
    return state;
  }

  function createMockApi(initialScenario = 'normal') {
    let state = buildState(initialScenario);

    function buildReport() {
      const results = state.results || (state.result ? [state.result] : []);
      const files = [state.paper, ...(state.datasets || [])];
      const lines = [
        `# 论文数据核验报告`,
        '',
        `生成时间：${new Date().toISOString()}`,
        `任务编号：${state.task.task_id}`,
        `证据编号：${state.task.evidence_id}`,
        `任务状态：${state.task.status}`,
        `契约版本：${state.schema_version}`,
        '',
        '## 项目信息',
        '',
        `论文：${state.paper.title}`,
        `DOI：${state.paper.doi}`,
        `规则版本：${state.rule.version}`,
        '',
        '## 文件清单',
        '',
        ...files.map((file) => `- ${file.file_name} · ${file.checksum || '摘要未提供'} · ${file.processing_status || file.parse_status}`),
        '',
        '## 规则和字段映射',
        '',
        `规则：${state.rule.target}`,
        `公式：${state.rule.formula}`,
        `来源：${state.rule.paper_source?.figure || '未提供'} · ${state.rule.paper_source?.section || '未提供'} · 页码 ${state.rule.paper_source?.page ?? '未提供'}`,
        `论文原文：${state.rule.paper_source?.quote || '未提供'}`,
        `适用条件：${(state.rule.conditions || []).join('；') || '未提供'}`,
        ...state.mappings.map((mapping) => `- ${mapping.variable} → ${mapping.source} · ${mapping.unit} · ${mapping.status}`),
        '',
        `数据区间：${state.range_selection?.start ?? '—'} → ${state.range_selection?.end ?? '—'} ${state.range_selection?.unit || ''}`,
        '',
        '## 复算结果和差异',
        ''
      ];
      for (const result of results) {
        lines.push(`### ${result.result_id}`);
        lines.push(`- 状态：${result.status}`);
        lines.push(`- 论文参考值：${result.reported_value ?? '未提供'}`);
        lines.push(`- 后端复算值：${result.recomputed_value ?? '未提供'}`);
        lines.push(`- 纸面原值：${result.paper_record_value ?? '未提供'}`);
        lines.push(`- 绝对差异：${result.difference?.absolute ?? '未提供'}`);
        lines.push(`- 相对差异：${result.difference?.relative_pct ?? '未提供'}%`);
        lines.push(`- 后端建议：${result.suggestion || '未提供'}`);
        lines.push(`- 数据来源：${result.source?.files?.join(', ') || '未提供'} · 行/区间 ${result.source?.row_range?.join(' → ') || '未提供'}`);
        lines.push(`- 复算步骤：${(result.calculation?.steps || []).join('；') || '未提供'}`);
        lines.push('');
      }
      lines.push('## 用户决策', '');
      lines.push(state.decision ? `- ${state.decision.decision_label || state.decision.decision} · 修正值 ${state.decision.corrected_value ?? '未提供'} · ${state.decision.note} · ${state.decision.operator_name} · ${state.decision.created_at}` : '当前没有已提交的用户决策。');
      lines.push('', '## 版本和来源', '', `证据结构版本：${state.schema_version}`, `论文来源：${state.paper.source_url}`, `证据编号：${state.task.evidence_id}`);
      return lines.join('\n');
    }

    return {
      mode: 'mock',
      createTask: async () => {
        await wait(80);
        return clone(state);
      },
      async getTask() {
        await wait(120);
        return clone(state);
      },
      async extractRule() {
        await wait(120);
        return clone(state.rule);
      },
      async getRules() {
        await wait(80);
        return [clone(state.rule)];
      },
      async uploadPaper(file) {
        await wait(180);
        state.paper.file_name = file?.name || 'paper.pdf';
        state.paper.parse_status = 'ready';
        state.paper.parse_error = null;
        state.task.status = 'awaiting_rule_confirmation';
        return clone(state);
      },
      async uploadDataset(file, kind = 'before') {
        await wait(180);
        const dataset = state.datasets.find((item) => item.dataset_id.includes(kind)) || state.datasets[0];
        dataset.file_name = file?.name || dataset.file_name;
        dataset.processing_status = 'ready';
        return clone(state);
      },
      async getDatasetSchema(datasetId) {
        await wait(80);
        return clone(state.datasets.find((item) => item.dataset_id === datasetId) || state.datasets[0]);
      },
      async getStatus() {
        await wait(80);
        return clone(state.run);
      },
      async getResult() {
        await wait(80);
        return clone(state.result);
      },
      async getExportsStatus() {
        await wait(80);
        return clone(state.exports);
      },
      async setScenario(scenarioKey) {
        await wait(80);
        state = buildState(scenarioKey);
        return clone(state);
      },
      async confirmRule() {
        await wait(180);
        if (state.scenario === 'extraction_failed') throw new Error('规则仍缺少论文来源和变量定义');
        state.rule.status = 'confirmed';
        state.task.status = 'awaiting_field_mapping';
        state.run.status = 'idle';
        state.errors = [];
        return clone(state);
      },
      async confirmMapping(taskIdOrPayload = {}, maybePayload = null) {
        await wait(160);
        const payload = maybePayload || (taskIdOrPayload && typeof taskIdOrPayload === 'object' ? taskIdOrPayload : {});
        if (payload.mappings) state.mappings = clone(payload.mappings);
        if (payload.range_selection) state.range_selection = clone(payload.range_selection);
        if (state.mappings.some((mapping) => mapping.status !== 'confirmed')) throw new Error('必填变量尚未完成列映射');
        if (!state.range_selection || state.range_selection.status !== 'confirmed') throw new Error('数据区间尚未确认');
        state.mappings = state.mappings.map((mapping) => ({ ...mapping, status: 'confirmed', note: '' }));
        state.task.status = 'queued';
        state.errors = [];
        return clone(state);
      },
      async runTask() {
        if (state.rule.status !== 'confirmed') throw new Error('规则未确认，不能提交复算');
        if (state.mappings.some((mapping) => mapping.status !== 'confirmed')) throw new Error('字段映射未完成，不能提交复算');
        if (state.run.status === 'processing') throw new Error('当前任务已经在运行中');
        if (state.scenario === 'run_failed') throw new Error('后端复算任务在读取数据区间时失败');
        state.task.status = 'processing';
        state.run.status = 'processing';
        state.run.current_step = '读取数据并执行规则';
        state.run.failure_reason = null;
        state.run.retryable = false;
        state.run.cancellable = true;
        state.run.cancel_requested = false;
        state.run.progress = 42;
        await wait(650);
        if (state.run.cancel_requested) return clone(state);
        state.run.progress = 100;
        state.run.status = 'completed';
        state.run.current_step = '结果写入';
        state.run.cancellable = false;
        state.exports = clone(window.PAPERPROBE_MOCK_DATA.scenarios[state.scenario].exports);
        if (state.scenario === 'different') state.task.status = 'awaiting_user_decision';
        else if (state.scenario === 'report_failed') state.task.status = 'exportable';
        else state.task.status = 'exportable';
        return clone(state);
      },
      async cancelRun() {
        await wait(100);
        if (state.run.status !== 'processing') throw new Error('当前没有可取消的运行任务');
        state.run.cancel_requested = true;
        state.run.status = 'cancelled';
        state.run.cancellable = false;
        state.run.retryable = true;
        state.run.current_step = '已取消';
        state.task.status = 'cancelled';
        return clone(state);
      },
      async retryRun() {
        await wait(100);
        if (!state.run.retryable && state.run.status !== 'failed' && state.run.status !== 'cancelled') throw new Error('当前任务不可重试');
        state.run.status = 'idle';
        state.run.progress = 0;
        state.run.failure_reason = null;
        state.run.current_step = null;
        state.run.retryable = false;
        state.task.status = 'queued';
        state.result = null;
        state.results = [];
        return clone(state);
      },
      async submitDecision(decision, note, correctedValue = null, resultId = null) {
        await wait(180);
        const target = state.results.find((result) => result.result_id === resultId) || state.result;
        if (!target) throw new Error('当前没有可处理的结果');
        if (!note.trim()) throw new Error('请填写处理备注');
        if (!['correct', 'retain', 'suspend'].includes(decision)) throw new Error('不支持的用户决策');
        if (decision === 'correct' && !Number.isFinite(correctedValue)) throw new Error('请输入有效的用户修正值');
        const decisionRecord = { decision_id: `decision_${Date.now()}`, task_id: state.task.task_id, result_id: target.result_id, decision, decision_label: { correct: '修正', retain: '保留原值', suspend: '挂起复核' }[decision], corrected_value: decision === 'correct' ? correctedValue : null, note, operator_name: 'researcher_c', created_at: new Date().toISOString(), status: 'saved' };
        state.decision = decisionRecord;
        state.results = state.results.map((result) => result.result_id === target.result_id ? { ...result, user_decision_status: decision } : result);
        state.result = state.results.find((result) => result.result_id === target.result_id) || { ...target, user_decision_status: decision };
        const hasPending = state.results.some((result) => result.status === 'different' && !result.user_decision_status);
        state.task.status = hasPending ? 'awaiting_user_decision' : decision === 'suspend' ? 'export_blocked' : 'exportable';
        state.exports.report = { status: 'ready', download_url: null, error: null };
        state.exports.evidence = { status: 'ready', download_url: null, error: null };
        state.exports.csv = decision === 'suspend' || hasPending
          ? { status: 'blocked', eligible: false, download_url: null, blocked_reasons: [decision === 'suspend' ? '用户选择挂起复核' : '仍有差异结果待处理'], error: null }
          : { status: 'ready', eligible: true, download_url: null, blocked_reasons: [], error: null };
        return clone(state);
      },
      async downloadArtifact(kind) {
        await wait(80);
        const filename = kind === 'evidence' ? `${state.task.evidence_id}.json` : kind === 'report' ? `${state.task.task_id}-report.md` : `${state.task.task_id}.csv`;
        if (kind === 'csv' && !state.exports.csv.eligible) throw new Error(state.exports.csv.blocked_reasons.join('、'));
        const csvCell = (value) => `"${String(value ?? '').replace(/"/g, '""')}"`;
        const resultRows = state.results || (state.result ? [state.result] : []);
        const csvContent = [['result_id', 'rule_id', 'reported_value', 'recomputed_value', 'paper_record_value', 'absolute_difference', 'relative_difference_pct', 'status', 'user_decision_status'], ...resultRows.map((result) => [result.result_id, state.rule.rule_id, result.reported_value, result.recomputed_value, result.paper_record_value, result.difference?.absolute, result.difference?.relative_pct, result.status, result.user_decision_status])].map((row) => row.map(csvCell).join(',')).join('\r\n');
        const content = kind === 'report' ? buildReport() : kind === 'evidence' ? JSON.stringify({ ...state, generated_at: new Date().toISOString() }, null, 2) : csvContent;
        return { filename, mime: kind === 'report' ? 'text/markdown;charset=utf-8' : kind === 'evidence' ? 'application/json;charset=utf-8' : 'text/csv;charset=utf-8', content };
      }
    };
  }

  function createHttpApi(config = {}) {
    const base = (config.baseUrl || localStorage.getItem('paperprobe.apiBase') || 'http://127.0.0.1:8000').replace(/\/$/, '');
    const profile = config.profile || 'paperprobe-v2';
    const timeoutMs = Number(config.timeoutMs || 30000);

    const unwrap = (body) => {
      if (body && typeof body === 'object' && body.data && typeof body.data === 'object') return body.data;
      return body;
    };

    const errorMessage = (body, status) => {
      if (typeof body === 'string' && body.trim()) return body.trim();
      if (!body || typeof body !== 'object') return `请求失败（${status}）`;
      if (typeof body.detail === 'string') return body.detail;
      if (Array.isArray(body.detail) && body.detail.length) return body.detail.map((item) => item?.msg || item?.message || String(item)).join('；');
      if (typeof body.error === 'string') return body.error;
      if (body.error && typeof body.error === 'object' && typeof body.error.message === 'string') return body.error.message;
      if (typeof body.message === 'string') return body.message;
      if (Array.isArray(body.errors) && body.errors.length) return body.errors.map((item) => item?.message || item?.detail || String(item)).join('；');
      return `请求失败（${status}）`;
    };

    async function request(path, options = {}) {
      let response;
      let timeoutId;
      const controller = options.signal ? null : new AbortController();
      const requestOptions = controller ? { ...options, signal: controller.signal } : options;
      try {
        if (controller && Number.isFinite(timeoutMs) && timeoutMs > 0) timeoutId = setTimeout(() => controller.abort(), timeoutMs);
        response = await fetch(`${base}${path}`, requestOptions);
      } catch (error) {
        if (error?.name === 'AbortError') throw new PaperProbeApiError(`请求超时（${Math.round(timeoutMs / 1000)} 秒）：${path}`, { code: 'REQUEST_TIMEOUT', path, details: error });
        throw new PaperProbeApiError(`无法连接后端：${error.message || '网络请求失败'}`, { path, details: error });
      } finally {
        if (timeoutId) clearTimeout(timeoutId);
      }
      const text = await response.text();
      let body;
      try { body = text ? JSON.parse(text) : null; } catch { body = text; }
      if (!response.ok) {
        throw new PaperProbeApiError(errorMessage(body, response.status), {
          status: response.status,
          code: body && typeof body === 'object' ? body.code || body.error_code || null : null,
          requestId: response.headers.get('x-request-id') || (body && typeof body === 'object' ? body.request_id || null : null),
          path,
          details: body
        });
      }
      return unwrap(body);
    }

    const formDataFor = (input, field = 'file') => {
      if (input instanceof FormData) return input;
      if (!(input instanceof File || input instanceof Blob)) throw new PaperProbeApiError('上传需要选择一个文件');
      const formData = new FormData();
      formData.append(field, input, input.name || 'upload.bin');
      if (config.taskId) formData.append('task_id', config.taskId);
      return formData;
    };

    async function download(path) {
      let response;
      let timeoutId;
      const controller = new AbortController();
      try {
        if (Number.isFinite(timeoutMs) && timeoutMs > 0) timeoutId = setTimeout(() => controller.abort(), timeoutMs);
        response = await fetch(`${base}${path}`, { signal: controller.signal });
      } catch (error) {
        if (error?.name === 'AbortError') throw new PaperProbeApiError(`下载超时（${Math.round(timeoutMs / 1000)} 秒）：${path}`, { code: 'DOWNLOAD_TIMEOUT', path, details: error });
        throw new PaperProbeApiError(`无法连接后端：${error.message || '下载请求失败'}`, { path, details: error });
      } finally {
        if (timeoutId) clearTimeout(timeoutId);
      }
      const content = await response.text();
      if (!response.ok) {
        let body;
        try { body = content ? JSON.parse(content) : null; } catch { body = content; }
        throw new PaperProbeApiError(errorMessage(body, response.status), {
          status: response.status,
          code: body && typeof body === 'object' ? body.code || body.error_code || null : null,
          requestId: response.headers.get('x-request-id') || (body && typeof body === 'object' ? body.request_id || null : null),
          path,
          details: body
        });
      }
      const disposition = response.headers.get('content-disposition') || '';
      const filename = disposition.match(/filename\*?=(?:UTF-8''|\")?([^;\"]+)/i)?.[1] || '';
      const mime = response.headers.get('content-type') || 'application/octet-stream';
      let body = null;
      if (mime.includes('application/json')) {
        try { body = JSON.parse(content); } catch { body = null; }
      }
      if (body && typeof body === 'object' && 'content' in body) {
        return {
          filename: body.filename || filename || 'download',
          mime: body.mime || mime,
          content: typeof body.content === 'string' ? body.content : JSON.stringify(body.content, null, 2)
        };
      }
      let safeFilename = filename || 'download';
      try { safeFilename = decodeURIComponent(safeFilename); } catch {}
      return { filename: safeFilename, mime, content };
    }

    const paperRecords = createPaperRecordsApi(base, request);
    if (profile === 'legacy-record') return createLegacyRecordApi({ base, request, download, taskId: config.taskId, evidenceId: config.evidenceId, paperRecords });

    const jsonRequest = (path, method, payload) => request(path, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
    const getResult = (taskId) => request(`/tasks/${encodeURIComponent(taskId)}/result`);
    const getTask = async (taskId) => {
      const task = await request(`/tasks/${encodeURIComponent(taskId)}`);
      const [rulesPayload, resultPayload, evidencePayload] = await Promise.all([
        request(`/tasks/${encodeURIComponent(taskId)}/rules`).catch(() => ({ items: [] })),
        getResult(taskId).catch(() => null),
        request(`/tasks/${encodeURIComponent(taskId)}/export/evidence.json`).catch((error) => error.details || null)
      ]);
      const rules = Array.isArray(rulesPayload) ? rulesPayload : (rulesPayload?.items || []);
      const rule = rules.find((item) => item.rule_id === task.rule_id) || rules[0] || {};
      const refs = task.data_sources || [];
      const datasets = await Promise.all(refs.map(async (ref) => {
        const source = await request(`/datasets/${encodeURIComponent(ref.dataset_id)}/schema`);
        return {
          ...source,
          file_name: source.filename,
          checksum: source.sha256,
          source_type: 'csv', processing_status: 'ready', size_label: `${source.row_count ?? 0} 行`,
          null_count: 0, data_range: [-9, 269],
          columns: (source.columns || []).map((column) => ({
            name: column.name, type: column.data_type, unit: column.name === 'dt' ? 'ns' : 'counts / ns / 100 UV', example: ''
          })), rows: []
        };
      }));
      const result = resultPayload?.result_id ? resultPayload : null;
      const peak = result?.result;
      const normalizedResult = result ? {
        ...result,
        recomputed_value: peak?.peak_y,
        status: result.status === 'computed' ? 'computed' : result.status,
        source: result.source ? {
          files: [result.source.file], columns: [result.source.x_column, result.source.y_column],
          row_range: result.source.row_range, point_count: result.source.point_count, rows: result.source.rows,
          dataset_id: result.source.dataset_id, sha256: result.source.sha256
        } : null,
        calculation: { ...result.calculation, steps: result.calculation?.steps || [] },
        difference: result.difference ? { ...result.difference, tolerance_pct: result.difference.tolerance?.value * 100 } : null
      } : null;
      const status = task.status;
      const ruleStatus = rule.status;
      const runStatus = normalizedResult ? 'completed' : status === 'running' ? 'processing' : 'idle';
      const evidenceReady = Boolean(evidencePayload?.evidence_id);
      const exportAllowed = evidencePayload?.export_allowed === true;
      const taskEvidenceId = evidencePayload?.evidence_id || task.evidence_id;
      return {
        schema_version: task.contract_version || 'paperprobe-contract-0.1', contract_status: 'paperprobe-contract-0.1',
        scenario: 'xenon-live', scenario_label: '氙气波形真实后端',
        task: { ...task, task_id: task.task_id, evidence_id: taskEvidenceId, data_source_ids: refs.map((ref) => ref.dataset_id) },
        paper: { ...task.paper, file_name: '论文元数据（未上传 PDF）', parse_status: 'ready', source_url: 'https://doi.org/' + (task.paper?.doi || '') },
        rule: rule.rule_id ? {
          ...rule, target: rule.target, version: `v${rule.version}`, paper_source: rule.paper_source,
          variables: (rule.variables || []).map((item) => ({ ...item, source: item.source_column, status: rule.status === 'confirmed' ? 'confirmed' : 'mapped' })),
          tolerance: rule.tolerance
        } : {},
        datasets, mappings: rule.variables?.map((item, index) => ({
          id: `mapping_${item.symbol}`, variable: item.symbol, source: item.source_column, unit: item.unit,
          status: datasets.length ? 'confirmed' : 'pending', note: '', index
        })) || [],
        range_selection: { kind: 'time_range', column: 'dt', start: 0, end: 10, unit: 'ns', status: 'confirmed' },
        run: { run_id: null, task_id: task.task_id, status: runStatus, progress: normalizedResult ? 100 : 0, current_step: null, current_file: null, current_rule: task.rule_id, current_range: { start: 0, end: 10, unit: 'ns' }, failure_reason: null, retryable: false, cancellable: false },
        result: normalizedResult, results: normalizedResult ? [normalizedResult] : [], decision: null,
        exports: {
          report: { status: exportAllowed ? 'ready' : evidenceReady ? 'blocked' : 'not_started', error: evidencePayload?.export_block_reason || null },
          evidence: { status: exportAllowed ? 'ready' : evidenceReady ? 'blocked' : 'not_started', error: evidencePayload?.export_block_reason || null },
          csv: { status: 'blocked', eligible: false, blocked_reasons: exportAllowed ? ['后端契约未提供结果 CSV 导出接口'] : [evidencePayload?.export_block_reason || 'evidence 暂不可导出'], error: null }
        }, errors: []
      };
    };
    const initializeTask = async () => {
      const existingTaskId = config.taskId || localStorage.getItem('paperprobe.activeTaskId');
      if (existingTaskId) {
        try { await request(`/tasks/${encodeURIComponent(existingTaskId)}`); return existingTaskId; }
        catch (error) { if (error.status !== 404) throw error; }
      }
      const taskId = `task_xenon_${Date.now()}`;
      const paper = {
        title: 'First time-resolved measurement of infrared scintillation light in gaseous xenon',
        doi: '10.1140/epjc/s10052-023-11618-4',
        file_sha256: config.paperSha256 || '71a5560103e41f682cdc1968822e2b49c3b81e8cbe150ed82f6c7e906ea0a76d'
      };
      const task = await jsonRequest('/tasks', 'POST', {
        task_id: taskId, paper,
        target: { type: 'figure', label: 'waveform_495.csv · 0–10 ns', description: '核对 0–10 ns 区间内归一化 counts 峰值' },
        data_sources: [], status: 'created', evidence_id: `evidence_${taskId}`
      });
      const rule = await jsonRequest(`/tasks/${encodeURIComponent(taskId)}/extract-rule`, 'POST', {
        rule_id: `${taskId}-xenon-waveform-495-peak-v1`, target: 'waveform_495.csv 中 dt=0–10 ns 区间内的 counts 峰值',
        operation: 'peak', formula: 'peak = max(counts)', formula_text: '在闭区间 0 <= dt <= 10 ns 内取 counts 最大值',
        variables: [
          { symbol: 'dt', meaning: '相对 UV 脉冲的时间', unit: 'ns', source_column: 'dt' },
          { symbol: 'counts', meaning: '归一化计数', unit: 'counts per ns per 100 UV events', source_column: 'counts' }
        ],
        conditions: ['0 <= dt <= 10', 'counts 必须为有限数值', '保留原始 CSV 行号'],
        tolerance: { type: 'relative', value: 0.02, unit: 'relative' },
        paper_source: { document: '项目案例冻结文件；关联论文 DOI: 10.1140/epjc/s10052-023-11618-4', page: 1, section: '案例冻结规则（非论文原文摘录）', figure: 'waveform_495.csv', quote: '目标指标、0–10 ns 区间与峰值公式以项目案例冻结文件为准；此处不是论文逐字引文。' }
      });
      localStorage.setItem('paperprobe.activeTaskId', task.task_id);
      return task.task_id;
    };
    return {
      mode: 'http', profile, paperRecords,
      initializeTask,
      createTask: (payload) => jsonRequest('/tasks', 'POST', payload),
      getTask,
      extractRule: (taskId, payload = {}) => jsonRequest(`/tasks/${encodeURIComponent(taskId)}/extract-rule`, 'POST', payload),
      getRules: (taskId) => request(`/tasks/${encodeURIComponent(taskId)}/rules`),
      uploadPaper: async () => { throw new PaperProbeApiError('此后端仅保存论文元数据，不接收 PDF 文件；请在任务创建时提供论文信息。'); },
      uploadDataset: async (file) => {
        const formData = formDataFor(file);
        const dataset = await request('/datasets/upload', { method: 'POST', body: formData });
        if (taskIdForUpload()) {
          const taskId = taskIdForUpload();
          const task = await request(`/tasks/${encodeURIComponent(taskId)}`);
          const refs = [...(task.data_sources || []).filter((ref) => ref.dataset_id !== dataset.dataset_id), { dataset_id: dataset.dataset_id, filename: dataset.filename, sha256: dataset.sha256 }];
          await jsonRequest(`/tasks/${encodeURIComponent(taskId)}`, 'PATCH', { data_sources: refs });
        }
        return {
          ...dataset, file_name: dataset.filename, checksum: dataset.sha256, source_type: 'csv', processing_status: 'ready',
          size_label: `${dataset.row_count ?? 0} 行`, null_count: 0,
          columns: (dataset.columns || []).map((column) => ({
            name: column.name, type: column.data_type,
            unit: column.name === 'dt' ? 'ns' : 'counts / ns / 100 UV', example: ''
          })), rows: []
        };
      },
      getDatasetSchema: (datasetId) => request(`/datasets/${encodeURIComponent(datasetId)}/schema`),
      getStatus: async (taskId) => (await getTask(taskId)).run,
      getResult,
      getExportsStatus: async (taskId) => (await getTask(taskId)).exports,
      confirmRule: (taskId, ruleId) => jsonRequest(`/tasks/${encodeURIComponent(taskId)}/rules/${encodeURIComponent(ruleId)}/confirm`, 'POST', { confirmed_by: 'workbench-user' }),
      confirmMapping: async (taskId, payload) => {
        const task = await request(`/tasks/${encodeURIComponent(taskId)}`);
        const ruleId = task.rule_id;
        const datasets = await Promise.all((task.data_sources || []).map((ref) => request(`/datasets/${encodeURIComponent(ref.dataset_id)}/schema`)));
        const dataset = datasets[0];
        if (!dataset) throw new PaperProbeApiError('请先上传 waveform_495.csv 数据集');
        await jsonRequest(`/tasks/${encodeURIComponent(taskId)}`, 'PATCH', { status: 'ready_to_run' });
        return { status: 'confirmed', task_status: 'ready_to_run', mappings: payload.mappings, range_selection: payload.range_selection, rule_id: ruleId, dataset_id: dataset.dataset_id };
      },
      runTask: async (taskId, payload = {}) => {
        await jsonRequest(`/tasks/${encodeURIComponent(taskId)}/run`, 'POST', {
          x_min: Number(payload.range_selection?.start ?? 0), x_max: Number(payload.range_selection?.end ?? 10), range_unit: payload.range_selection?.unit || 'ns',
          reported_value: config.reportedValue ?? 1.0169659688461157, caller_source: 'frontend-workbench'
        });
        return getTask(taskId);
      },
      cancelRun: async () => { throw new PaperProbeApiError('当前后端未提供取消任务接口'); },
      retryRun: async () => { throw new PaperProbeApiError('当前后端未提供重试任务接口；请刷新任务后重新提交'); },
      submitDecision: async () => { throw new PaperProbeApiError('当前后端未提供人工决策接口'); },
      downloadArtifact: async (taskId, kind) => {
        const paths = { evidence: `/tasks/${encodeURIComponent(taskId)}/export/evidence.json`, report: `/tasks/${encodeURIComponent(taskId)}/export/report.md` };
        const path = paths[kind];
        if (!path) throw new PaperProbeApiError(`当前后端不支持 ${kind} 导出`);
        return download(path);
      }
    };
    function taskIdForUpload() { return config.taskId || localStorage.getItem('paperprobe.activeTaskId'); }
  }

  function createPaperRecordsApi(base, request) {
    const recordPath = (recordId) => `/records/${encodeURIComponent(recordId)}`;
    return {
      upload: (file) => {
        const formData = new FormData();
        formData.append('file', file, file.name || 'paper-record.png');
        return request('/records', { method: 'POST', body: formData });
      },
      get: (recordId) => request(recordPath(recordId)),
      imageUrl: (recordId) => `${base}${recordPath(recordId)}/image`,
      updateFields: (recordId, payload) => request(`${recordPath(recordId)}/fields`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload)
      }),
      review: (recordId, payload) => request(`${recordPath(recordId)}/review`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload)
      })
    };
  }

  function legacyState(summary, taskId) {
    const recordId = summary?.doc_id || taskId || 'legacy-record';
    const check = summary?.check || {};
    const review = summary?.review_case || {};
    const passed = check.status === 'passed';
    const pendingReview = review.status === 'pending_review';
    const notEvaluable = check.status === 'not_evaluable';
    const resultStatus = passed ? 'passed' : notEvaluable ? 'not_evaluable' : 'different';
    const taskStatus = pendingReview || notEvaluable ? 'export_blocked' : passed ? 'exportable' : 'awaiting_user_decision';
    const result = {
      result_id: `${recordId}:check`,
      reported_value: check.expected_value,
      recomputed_value: check.observed_value,
      paper_record_value: check.observed_value,
      difference: { absolute: check.expected_value == null || check.observed_value == null ? null : Math.abs(Number(check.observed_value) - Number(check.expected_value)), relative_pct: check.diff_pct, tolerance_pct: 2 },
      source: { files: [summary?.audit_meta?.original_filename || recordId], columns: [], row_range: [], point_count: null },
      calculation: { formula: 'legacy LabCourt record check', steps: [] },
      suggestion: check.reason || review.reason || null,
      status: resultStatus,
      user_decision_status: pendingReview ? 'suspend' : null
    };
    const csvEligible = Boolean(summary?.export?.csv_eligible ?? summary?.csv_eligible);
    return {
      schema_version: 'labcourt.agent.v1',
      contract_status: 'legacy-record-readonly',
      scenario: 'legacy-record',
      scenario_label: '旧 LabCourt 纸面记录只读兼容',
      task: { task_id: recordId, evidence_id: summary?.evidence_id || `ev_${recordId}`, status: taskStatus, target: { type: 'paper_record', label: '纸面记录校验', description: '由旧 LabCourt 后端返回的只读校验摘要' }, data_source_ids: [], rule_id: 'legacy-record-check' },
      paper: { paper_id: null, title: '旧 LabCourt 纸面记录', doi: null, source_url: null, file_name: summary?.audit_meta?.original_filename || null, parse_status: 'ready', parse_error: null },
      rule: { rule_id: 'legacy-record-check', target: '纸面记录字段校验', formula: 'legacy LabCourt record check', formula_text: '旧后端只读校验摘要', conditions: [], tolerance: { type: 'relative', value: 0.02 }, paper_source: {}, version: summary?.audit_meta?.rule_version || 'legacy', status: passed ? 'passed' : 'different', variables: [] },
      datasets: [], mappings: [], range_selection: null,
      run: { run_id: null, task_id: recordId, status: 'completed', current_step: null, current_file: null, current_rule: 'legacy-record-check', current_range: null, progress: 100, failure_reason: null, retryable: false, cancellable: false },
      result, results: [result], decision: pendingReview ? { decision: 'suspend', decision_label: '挂起复核', note: review.reason || '' } : null,
      exports: { report: { status: 'not_started', download_url: null, error: '旧后端没有论文核验报告接口' }, evidence: { status: 'ready', download_url: null, error: null }, csv: { status: csvEligible ? 'ready' : 'blocked', eligible: csvEligible, download_url: null, blocked_reasons: summary?.export?.reasons || [], error: null } },
      errors: []
    };
  }

  function createLegacyRecordApi(config = {}) {
    const evidenceId = config.evidenceId;
    const recordPath = () => {
      if (!evidenceId) throw new PaperProbeApiError('旧记录兼容模式需要在 URL 中提供 evidence_id，例如 ev_<identifier>');
      return `/review_record/${encodeURIComponent(evidenceId)}`;
    };
    const read = async (taskId) => legacyState(await config.request(recordPath()), taskId || config.taskId);
    const unsupported = (action) => { throw new PaperProbeApiError(`旧 LabCourt 后端不支持${action}，请接入 PaperProbe v2 API`); };
    return {
      mode: 'http',
      profile: 'legacy-record',
      paperRecords: config.paperRecords || createPaperRecordsApi(config.base, config.request),
      createTask: () => unsupported('论文核验任务创建'),
      getTask: read,
      extractRule: () => unsupported('论文规则提取'),
      getRules: () => unsupported('论文规则读取'),
      uploadPaper: () => unsupported('论文上传'),
      uploadDataset: () => unsupported('CSV 或表格上传'),
      getDatasetSchema: () => unsupported('数据字段读取'),
      getStatus: async (taskId) => (await read(taskId)).run,
      getResult: async (taskId) => (await read(taskId)).results,
      getExportsStatus: async (taskId) => (await read(taskId)).exports,
      confirmRule: () => unsupported('论文规则确认'),
      confirmMapping: () => unsupported('字段映射'),
      runTask: () => unsupported('论文复算任务'),
      cancelRun: () => unsupported('复算取消'),
      retryRun: () => unsupported('复算重试'),
      submitDecision: () => unsupported('论文核验用户决策'),
      downloadArtifact: async (taskId, kind) => {
        const summary = await config.request(recordPath());
        const recordId = summary.doc_id || taskId;
        if (kind === 'evidence') return config.download(`/records/${encodeURIComponent(recordId)}/export/json`);
        if (kind === 'csv') return config.download(`/records/${encodeURIComponent(recordId)}/export/csv`);
        throw new PaperProbeApiError('旧 LabCourt 后端没有核验报告下载接口', { status: 404, code: 'REPORT_UNSUPPORTED' });
      }
    };
  }

  window.PaperProbeApi = { createMockApi, createHttpApi };
})();
