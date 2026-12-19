(function () {
  const MAX_TEXT_PREVIEW = 120000;
  const DEFAULT_MAX_FILE_BYTES = 50 * 1024 * 1024;
  const state = { paperInput: null, datasetInput: null, layer: null, bound: false, preview: null, nextUploadId: 0, nextReadId: 0 };

  const escapeHtml = (value) => String(value ?? '').replace(/[&<>"']/g, (char) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[char]));

  const formatBytes = (bytes) => {
    if (!Number.isFinite(bytes)) return '—';
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  };

  const formatDate = (value) => value ? new Date(value).toLocaleString('zh-CN') : '—';

  function maxFileBytes() {
    const configured = Number(new URLSearchParams(window.location.search).get('max_file_mb'));
    return Number.isFinite(configured) && configured > 0 ? configured * 1024 * 1024 : DEFAULT_MAX_FILE_BYTES;
  }

  function validateFile(file, role) {
    if (!file || !file.size) return '文件为空，请选择包含内容的文件。';
    if (file.size > maxFileBytes()) return `文件超过浏览器预检查上限 ${formatBytes(maxFileBytes())}。请压缩文件或调整 max_file_mb 参数。`;
    const name = file.name.toLowerCase();
    if (role === 'paper' && !/\.pdf$/i.test(name) && file.type !== 'application/pdf') return '论文文件只接受 PDF。';
    if (role === 'dataset' && !/\.(csv|tsv|txt|json|xls|xlsx)$/i.test(name) && !['text/csv', 'application/json', 'text/plain'].includes(file.type)) return '数据文件只接受 CSV、TSV、TXT、JSON 或常见表格文件。';
    return null;
  }

  function parseDelimitedLine(line, delimiter) {
    const cells = [];
    let cell = '';
    let quoted = false;
    for (let index = 0; index < line.length; index += 1) {
      const char = line[index];
      if (char === '"' && line[index + 1] === '"' && quoted) {
        cell += '"';
        index += 1;
      } else if (char === '"') {
        quoted = !quoted;
      } else if (char === delimiter && !quoted) {
        cells.push(cell.trim());
        cell = '';
      } else {
        cell += char;
      }
    }
    cells.push(cell.trim());
    return cells;
  }

  function parseTextPreview(text) {
    const lines = text.split(/\r?\n/).filter((line, index) => line.trim() || index === 0).slice(0, 31);
    const first = lines[0] || '';
    const delimiters = [',', '\t', ';'];
    const delimiter = delimiters.sort((a, b) => parseDelimitedLine(first, b).length - parseDelimitedLine(first, a).length)[0];
    return {
      delimiter: delimiter === '\t' ? 'TAB' : delimiter,
      rows: lines.map((line) => parseDelimitedLine(line, delimiter))
    };
  }

  async function sha256(file) {
    if (!window.crypto?.subtle) return '浏览器未提供 SHA-256';
    const buffer = await file.arrayBuffer();
    const digest = await window.crypto.subtle.digest('SHA-256', buffer);
    return Array.from(new Uint8Array(digest)).map((byte) => byte.toString(16).padStart(2, '0')).join('');
  }

  function createInput(id, accept) {
    const input = document.createElement('input');
    input.type = 'file';
    input.id = id;
    input.accept = accept;
    input.className = 'stage7-file-input';
    input.setAttribute('aria-hidden', 'true');
    input.tabIndex = -1;
    document.body.appendChild(input);
    return input;
  }

  function ensureLayer() {
    if (state.layer) return state.layer;
    const layer = document.createElement('section');
    layer.id = 'uploadPreviewLayer';
    layer.className = 'upload-preview-layer';
    layer.setAttribute('aria-live', 'polite');
    layer.setAttribute('aria-label', '文件预览');
    document.body.appendChild(layer);
    state.layer = layer;
    return layer;
  }

  function renderTable(rows) {
    if (!rows.length) return '<div class="upload-empty">文件没有可预览的文本行。</div>';
    const width = Math.max(...rows.map((row) => row.length));
    const head = rows[0];
    const body = rows.slice(1);
    return `<div class="upload-table-wrap"><table class="upload-preview-table"><thead><tr>${Array.from({ length: width }, (_, index) => `<th>${escapeHtml(head[index] || `列 ${index + 1}`)}</th>`).join('')}</tr></thead><tbody>${body.map((row) => `<tr>${Array.from({ length: width }, (_, index) => `<td>${escapeHtml(row[index] || '')}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
  }

  function renderPreview(file, role, details, uploadResult = null) {
    const layer = ensureLayer();
    const isImage = !details.validationError && file.type.startsWith('image/');
    const isText = details.text !== null;
    const roleLabel = role === 'paper' ? '论文文件' : '数据文件';
    const httpMode = new URLSearchParams(window.location.search).get('mode') === 'http';
    const backendMessage = uploadResult?.message || details.backendMessage;
    const uploadAction = httpMode && !details.validationError && !uploadResult?.ok
      ? '<button class="button button-primary" type="button" data-stage7-upload-backend>上传到后端</button>'
      : '';
    const statusLabel = details.validationError ? '本地检查失败' : uploadResult?.ok ? '后端已接收' : '已读取本地文件';
    const statusClass = details.validationError ? 'error' : uploadResult?.ok ? 'ok' : 'ok';
    const previewBody = isImage
      ? `<div class="upload-image-preview"><img src="${details.objectUrl}" alt="${escapeHtml(file.name)} 预览" /></div>`
      : isText
        ? `${renderTable(details.rows)}<div class="upload-preview-note">客户端预览前 ${details.rows.length} 行，分隔符 ${escapeHtml(details.delimiter)}。正式解析和字段判断由后端完成。</div>`
        : '<div class="upload-empty">该文件类型保留为原始附件，当前阶段不在浏览器中解析内容。</div>';
    layer.innerHTML = `<div class="upload-preview-dialog" role="dialog" aria-modal="true" aria-labelledby="uploadPreviewTitle">
      <div class="upload-preview-head"><div><div class="eyebrow">STAGE 07 / FILE PREVIEW</div><h2 id="uploadPreviewTitle">${escapeHtml(file.name)}</h2></div><button class="icon-button" type="button" data-stage7-close aria-label="关闭预览">×</button></div>
      <div class="upload-preview-status"><span class="status-pill ${statusClass}">${escapeHtml(statusLabel)}</span><span class="mono">${escapeHtml(roleLabel)}</span><span class="mono">${escapeHtml(file.type || 'unknown')}</span></div>
      <div class="upload-file-facts"><div><span>大小</span><strong>${formatBytes(file.size)}</strong></div><div><span>修改时间</span><strong>${formatDate(file.lastModified)}</strong></div><div><span>SHA-256</span><strong class="mono upload-checksum">${escapeHtml(details.checksum)}</strong></div></div>
      <div class="upload-preview-content">${details.validationError ? `<div class="error-box">${escapeHtml(details.validationError)}</div>` : ''}${previewBody}</div>
      <div class="upload-preview-actions"><span class="upload-backend-state">${escapeHtml(backendMessage)}</span><span class="upload-action-group">${uploadAction}<button class="button button-quiet" type="button" data-stage7-close>完成预览</button></span></div>
    </div>`;
    layer.classList.add('open');
  }

  async function handleFile(file, role) {
    if (!file) return;
    const readId = ++state.nextReadId;
    if (state.preview?.details?.objectUrl) URL.revokeObjectURL(state.preview.details.objectUrl);
    state.preview = null;
    const validationError = validateFile(file, role);
    const layer = ensureLayer();
    layer.innerHTML = `<div class="upload-preview-dialog" role="status"><div class="eyebrow">STAGE 07 / FILE PREVIEW</div><h2>正在读取 ${escapeHtml(file.name)}</h2><div class="upload-progress-line"><span></span></div><p class="page-intro">读取文件摘要和前几行内容。</p></div>`;
    layer.classList.add('open');
    try {
      let text = null;
      const lowerName = file.name.toLowerCase();
      const canReadText = !validationError && (file.type.startsWith('text/') || /\.(csv|tsv|txt|json|log)$/i.test(lowerName));
      if (canReadText) text = await file.slice(0, MAX_TEXT_PREVIEW).text();
      const parsed = text === null ? { delimiter: '—', rows: [] } : parseTextPreview(text);
      const details = {
        text,
        rows: parsed.rows,
        delimiter: parsed.delimiter,
        checksum: validationError ? '未计算（文件未通过本地检查）' : await sha256(file),
        objectUrl: !validationError && file.type.startsWith('image/') ? URL.createObjectURL(file) : '',
        validationError,
        backendMessage: new URLSearchParams(window.location.search).get('mode') === 'http'
          ? '文件已准备提交，正式入库状态以 API 返回为准。'
          : '模拟模式保留本地预览，正式入库将在连接后端后执行。'
      };
      if (readId !== state.nextReadId) {
        if (details.objectUrl) URL.revokeObjectURL(details.objectUrl);
        return;
      }
      state.preview = { file, role, details, uploadResult: null, uploadId: ++state.nextUploadId };
      renderPreview(file, role, details);
    } catch (error) {
      if (readId !== state.nextReadId) return;
      if (state.preview?.details?.objectUrl) URL.revokeObjectURL(state.preview.details.objectUrl);
      state.preview = null;
      layer.innerHTML = `<div class="upload-preview-dialog" role="alert"><div class="eyebrow">STAGE 07 / FILE PREVIEW</div><h2>${escapeHtml(file.name)}</h2><div class="error-box">读取文件失败：${escapeHtml(error.message || '浏览器无法读取此文件。')}</div><div class="upload-preview-actions"><span></span><span class="upload-action-group"><button class="button button-quiet" type="button" data-stage7-close>关闭</button></span></div></div>`;
    }
  }

  function bindInputs() {
    if (state.bound) return;
    state.paperInput = createInput('stage7PaperInput', '.pdf,application/pdf');
    state.datasetInput = createInput('stage7DatasetInput', '.csv,.tsv,.txt,.json,.xls,.xlsx,text/csv,application/json');
    state.paperInput.addEventListener('change', () => handleFile(state.paperInput.files[0], 'paper'));
    state.datasetInput.addEventListener('change', () => handleFile(state.datasetInput.files[0], 'dataset'));
    document.addEventListener('click', (event) => {
      const close = event.target.closest('[data-stage7-close]');
      if (close) {
        if (state.preview?.details?.objectUrl) URL.revokeObjectURL(state.preview.details.objectUrl);
        state.preview = null;
        state.nextReadId += 1;
        ensureLayer().classList.remove('open');
        return;
      }
      const uploadBackend = event.target.closest('[data-stage7-upload-backend]');
      if (uploadBackend) {
        event.preventDefault();
        event.stopPropagation();
        if (!state.preview) return;
        uploadBackend.disabled = true;
        uploadBackend.textContent = '正在上传…';
        window.dispatchEvent(new CustomEvent('paperprobe-upload-request', { detail: { file: state.preview.file, role: state.preview.role, uploadId: state.preview.uploadId } }));
        return;
      }
      const upload = event.target.closest('[data-stage7-upload]');
      if (upload) {
        event.preventDefault();
        event.stopPropagation();
        (upload.dataset.stage7Upload === 'paper' ? state.paperInput : state.datasetInput).click();
        return;
      }
    }, true);
    window.addEventListener('paperprobe-upload-result', (event) => {
      if (!state.preview || (event.detail?.uploadId && event.detail.uploadId !== state.preview.uploadId)) return;
      state.preview.uploadResult = event.detail || { ok: false, message: '上传结果未知' };
      renderPreview(state.preview.file, state.preview.role, state.preview.details, state.preview.uploadResult);
    });
    state.bound = true;
  }

  function enhanceUploadSlots() {
    document.querySelectorAll('.upload-slot').forEach((slot, index) => {
      if (slot.dataset.stage7Enhanced) return;
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'button button-small stage7-upload-button';
      button.dataset.stage7Upload = index === 0 ? 'paper' : 'dataset';
      button.textContent = index === 0 ? '选择论文文件' : '选择 CSV / 表格';
      slot.appendChild(button);
      slot.dataset.stage7Enhanced = 'true';
    });
  }

  function start() {
    bindInputs();
    enhanceUploadSlots();
    const observer = new MutationObserver(enhanceUploadSlots);
    observer.observe(document.body, { childList: true, subtree: true });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
