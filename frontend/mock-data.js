(function () {
  const baseTask = {
    task_id: 'task_demo_001',
    paper_id: 'paper_xenon_ir_2023',
    target: {
      type: 'figure',
      label: 'Figure 8',
      description: '比较纯化前与纯化期间 IR 时间分布的积分比'
    },
    rule_id: 'paper-demo-figure8-purification-gain-v1',
    data_source_ids: ['dataset_before', 'dataset_during'],
    evidence_id: 'ev_task_demo_001',
    created_at: '2026-12-19T00:00:00Z',
    updated_at: '2026-12-19T00:00:00Z'
  };

  const basePaper = {
    paper_id: 'paper_xenon_ir_2023',
    title: 'First time-resolved measurement of infrared scintillation light in gaseous xenon',
    doi: '10.1140/epjc/s10052-023-11618-4',
    source_url: 'https://arxiv.org/abs/2303.09344',
    file_name: 'paper.pdf',
    parse_status: 'ready',
    parse_error: null
  };

  const baseRule = {
    rule_id: 'paper-demo-figure8-purification-gain-v1',
    target: 'Figure 8 纯化前与纯化期间 IR 信号强度比',
    formula: 'purification_gain = sum(counts_during) / sum(counts_before)',
    formula_text: '在用户确认的 dt 区间内，计算纯化期间 counts 总和与纯化前 counts 总和的比值',
    conditions: [
      '两份 CSV 使用相同的 dt 区间',
      'counts 必须为有限数值',
      '只使用用户确认的时间区间',
      '原始 CSV 保留不被覆盖'
    ],
    tolerance: { type: 'relative', value: 0.05 },
    paper_source: {
      section: 'Results / 5.1 Effect of impurities on the IR signal',
      figure: 'Figure 8',
      page: null,
      quote: 'Our results show a notable increase in the intensity of the IR signal (factor 12) as the level of impurities in the xenon decreases.'
    },
    version: 'paperprobe-rule-0.1',
    status: 'extracted',
    variables: [
      { id: 'var_dt', symbol: 'dt', meaning: 'IR 与 UV 信号的相对时间', unit: 'ns', source: 'dt', status: 'mapped' },
      { id: 'var_counts_before', symbol: 'counts_before', meaning: '纯化前 IR 计数', unit: 'counts per nanosecond per 100 UV events', source: 'waveform_before.csv / counts', status: 'mapped' },
      { id: 'var_counts_during', symbol: 'counts_during', meaning: '纯化期间 IR 计数', unit: 'counts per nanosecond per 100 UV events', source: 'waveform_during.csv / counts', status: 'mapped' }
    ]
  };

  const baseDatasets = [
    {
      dataset_id: 'dataset_before',
      file_name: 'waveform_before.csv',
      source_type: 'csv',
      processing_status: 'ready',
      size_label: '6.6 KB',
      checksum: 'md5:494971c3ec770b4fe87f2bf861dcf44e',
      null_count: 0,
      data_range: [-9, 269],
      sheet_name: 'waveform_before',
      columns: [
        { name: 'dt', type: 'number', unit: 'ns', example: '-9' },
        { name: 'counts', type: 'number', unit: 'counts / ns / 100 UV', example: '0.0099216' }
      ],
      rows: [
        ['-9', '0.0099216'], ['-8', '0.0148824'], ['-7', '0.0000000'], ['-6', '0.0248040'], ['-5', '0.0148824']
      ]
    },
    {
      dataset_id: 'dataset_during',
      file_name: 'waveform_during.csv',
      source_type: 'csv',
      processing_status: 'ready',
      size_label: '6.2 KB',
      checksum: 'md5:48bfcb2487d581c07590727d1e120471',
      null_count: 0,
      data_range: [-9, 269],
      sheet_name: 'waveform_during',
      columns: [
        { name: 'dt', type: 'number', unit: 'ns', example: '-9' },
        { name: 'counts', type: 'number', unit: 'counts / ns / 100 UV', example: '0.0198432' }
      ],
      rows: [
        ['-9', '0.0198432'], ['-8', '0.0248040'], ['-7', '0.0049608'], ['-6', '0.0347257'], ['-5', '0.0248040']
      ]
    }
  ];

  const baseMappings = [
    { id: 'mapping_dt', variable: 'dt', source: 'dt', unit: 'ns', status: 'confirmed', note: '' },
    { id: 'mapping_before', variable: 'counts_before', source: 'waveform_before.csv / counts', unit: 'counts / ns / 100 UV', status: 'confirmed', note: '' },
    { id: 'mapping_during', variable: 'counts_during', source: 'waveform_during.csv / counts', unit: 'counts / ns / 100 UV', status: 'confirmed', note: '' }
  ];

  const baseResult = {
    result_id: 'result_demo_001',
    reported_value: 12,
    recomputed_value: 11.4583228903643,
    paper_record_value: null,
    difference: { absolute: 0.5416771096357, relative_pct: 4.51397591363105, tolerance_pct: 5 },
    source: { files: ['waveform_before.csv', 'waveform_during.csv'], columns: ['dt', 'counts'], row_range: [-9, 269], point_count: 279 },
    calculation: {
      formula: 'purification_gain = sum(counts_during) / sum(counts_before)',
      steps: ['筛选 dt ∈ [-9, 269] ns', '求 waveform_before.csv 的 counts 总和', '求 waveform_during.csv 的 counts 总和', '计算两项总和的比值']
    },
    suggestion: null,
    status: 'passed',
    user_decision_status: null
  };

  const baseExports = {
    report: { status: 'ready', download_url: null, error: null },
    evidence: { status: 'ready', download_url: null, error: null },
    csv: { status: 'ready', eligible: true, download_url: null, blocked_reasons: [], error: null }
  };

  const scenarios = {
    normal: {
      key: 'normal', label: '正常结果', taskStatus: 'awaiting_rule_confirmation', ruleStatus: 'extracted', result: baseResult, exports: baseExports
    },
    different: {
      key: 'different', label: '存在差异', taskStatus: 'awaiting_rule_confirmation', ruleStatus: 'extracted',
      result: {
        ...baseResult,
        result_id: 'result_diff_001',
        recomputed_value: 10.7047693299033,
        difference: { absolute: 1.2952306700967, relative_pct: 10.7935889174729, tolerance_pct: 5 },
        status: 'different',
        suggestion: '检查纯化阶段筛选条件、归一化方式和论文报告精度'
      },
      exports: {
        report: { status: 'ready', download_url: null, error: null },
        evidence: { status: 'ready', download_url: null, error: null },
        csv: { status: 'blocked', eligible: false, download_url: null, blocked_reasons: ['结果存在差异，等待用户决策'], error: null }
      }
    },
    extraction_failed: {
      key: 'extraction_failed', label: '规则提取失败', taskStatus: 'failed', ruleStatus: 'needs_context',
      error: '论文上下文未返回可确认的变量和适用条件', result: null, exports: { report: { status: 'not_started' }, evidence: { status: 'ready' }, csv: { status: 'blocked', eligible: false, blocked_reasons: ['规则未确认'] } }
    },
    mapping_error: {
      key: 'mapping_error', label: '字段映射错误', taskStatus: 'awaiting_field_mapping', ruleStatus: 'confirmed',
      error: 'counts_during 尚未映射到数据列', result: null, exports: { report: { status: 'not_started' }, evidence: { status: 'ready' }, csv: { status: 'blocked', eligible: false, blocked_reasons: ['字段映射未完成'] } }
    },
    report_failed: {
      key: 'report_failed', label: '报告生成失败', taskStatus: 'awaiting_rule_confirmation', ruleStatus: 'extracted', result: baseResult,
      exports: { report: { status: 'failed', download_url: null, error: '报告渲染服务暂时不可用' }, evidence: { status: 'ready', download_url: null, error: null }, csv: baseExports.csv }
    },
    run_failed: {
      key: 'run_failed', label: '复算任务失败', taskStatus: 'failed', ruleStatus: 'confirmed', result: null,
      error: '后端复算任务在读取数据区间时失败，可重试或返回映射步骤',
      exports: { report: { status: 'not_started' }, evidence: { status: 'ready' }, csv: { status: 'blocked', eligible: false, blocked_reasons: ['复算任务失败'] } }
    }
  };

  window.PAPERPROBE_MOCK_DATA = { baseTask, basePaper, baseRule, baseDatasets, baseMappings, scenarios };
})();
