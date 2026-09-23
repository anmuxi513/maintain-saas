-- ============================================================================================
-- 卡塔尔养护决策大屏 · 阶段 6：养护预测
-- 目标租户：qa-demo
-- 幂等：create table / add column if not exists
--
-- 需求依据：
--   第 9 行   「预测未来1年：不修复演化，不同方案修复演化的演化曲线」
--   第 11 行  「详情包含具体养护方案，养护后未来三年路段 PQI, PCI 指标衰减趋势」
--   第 131 行 「未维修病害 / 道路状况演变预测」
--
-- 口径来源：
--   · 情景衰减速率取自 qa_treatment_catalog.decay_per_year（经济 9.50 / 性能 5.00 / 长远 2.60 年）
--   · 不修复情景的月衰减沿用阶段 2 的 hist-v1.0 段级模型（IRI / RUT / 病害密度驱动）
--   · 病害演化图的**结构依据**来自远程 BVR 的 bvr_t_risk_disease_evolution（只读）：
--     19 个节点上 is_repair 恒为 0，修复语义在**边**的 edge_type 上
--     （repair 10 条 / default 24 条），且 repair 边只从"坑槽"类节点发出
--     → 即「坑槽经修补后转化为裂缝类」；default 边表示自然劣化演化。
--   远程 BVR 的 bvr_t_risk_composite_analysis_predict.score 在 hneg 下**恒为 5.76、
--   risk_level 恒为 1，是占位数据**，故预测分值口径不能借用，本阶段自建。
-- ============================================================================================

-- --------------------------------------------------------------------------------------------
-- 1. 路况预测（段 × 情景 × 月）
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_predict_index (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    segment_code        text        not null,
    road_name           text,
    scenario            text        not null,              -- no_repair|economic|performance|longterm
    month_offset        smallint    not null,              -- 0 = 2026-04 实测锚点，1..36 = 未来 36 个月
    predict_month       date        not null,
    pci                 numeric(6,2) not null,
    rqi                 numeric(6,2) not null,
    pqi                 numeric(6,2) not null,
    decay_per_month     numeric(6,4),                      -- 该情景该段的月衰减速率
    treatment_gain      numeric(6,2),                      -- 情景首月施加的修复增益（不修复=0）
    pci_vs_no_repair    numeric(6,2),                      -- 相对不修复情景的 PCI 差值
    is_anchor           boolean     not null default false, -- 是否锚点月（等于实测值）
    -- 是否需要养护：锚点月 PCI ≥ 90（优）的路段不施加方案 —— 对优良路段做养护，
    -- 工艺自身的衰减速率可能高于该段当前的自然衰减，净效果为负，因此 4 条曲线重合。
    -- 这是工程上正确的结论（预防性养护只在合适时机才划算），不是数据缺失。
    treatment_indicated boolean     not null default true,
    model_version       text        not null default 'pred-qa-v1.0',
    data_source         text        not null default 'derived',
    crt_time            timestamptz not null default now(),
    unique (tenant_code, segment_code, scenario, month_offset)
);
create index if not exists qa_pi_seg_idx  on public.qa_predict_index (tenant_code, segment_code, scenario, month_offset);
create index if not exists qa_pi_road_idx on public.qa_predict_index (tenant_code, road_name, scenario, predict_month);
alter table public.qa_predict_index add column if not exists treatment_indicated boolean not null default true;

-- --------------------------------------------------------------------------------------------
-- 2. 未修复病害演化预测（边表）
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_disease_evolution (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    defect_risk_id      text        not null,
    segment_code        text,
    road_name           text,
    stake               text,
    severity            text,
    seq                 smallint    not null,              -- 演化链上的序号（从 1 起）
    from_disease        text        not null,
    to_disease          text        not null,
    edge_type           text        not null default 'default',  -- default=自然劣化 / repair=修补后转化
    probability         numeric(6,4) not null,             -- 该次演化的发生概率
    expected_month      smallint    not null,              -- 距锚点月的月数
    expected_date       date        not null,
    trigger             text,                              -- 诱因（交通/老化/排水/施工）
    model_version       text        not null default 'evol-qa-v1.0',
    data_source         text        not null default 'derived',
    crt_time            timestamptz not null default now(),
    unique (tenant_code, defect_risk_id, seq)
);
create index if not exists qa_de2_def_idx  on public.qa_disease_evolution (tenant_code, defect_risk_id, seq);
create index if not exists qa_de2_road_idx on public.qa_disease_evolution (tenant_code, road_name, expected_date);

-- --------------------------------------------------------------------------------------------
-- 3. 病害演化图（模型本体，可查可校）
--    from_disease → to_disease，monthly_prob 为**基准月转移概率**（再按等级与气候放大）
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_evolution_graph (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    from_disease        text        not null,
    to_disease          text        not null,
    edge_type           text        not null default 'default',
    weight              numeric(6,4) not null,             -- 同源多条边的相对权重
    monthly_prob        numeric(6,5) not null,             -- 基准月转移概率
    source              text        not null default 'derived',
    remark              text,
    crt_time            timestamptz not null default now(),
    unique (tenant_code, from_disease, to_disease, edge_type)
);

-- --------------------------------------------------------------------------------------------
-- 4. 路基/路况预警清单（预测出的需干预段，供大屏"养护需求"卡）
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_predict_alert (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    segment_code        text        not null,
    road_name           text,
    stake_start         text,
    alert_type          text        not null,              -- pci_below_80|pci_below_70|pci_below_60|rapid_decay
    alert_level         text        not null,              -- warn|high|critical
    trigger_month       smallint,                          -- 首次触发的月偏移
    trigger_date        date,
    pci_at_trigger      numeric(6,2),
    pci_now             numeric(6,2),
    recommended_plan    text,                              -- 建议方案 plan_code
    recommended_by      smallint,                          -- 建议实施月偏移
    defect_count        integer     not null default 0,
    remark              text,
    model_version       text        not null default 'pred-qa-v1.0',
    data_source         text        not null default 'derived',
    crt_time            timestamptz not null default now(),
    unique (tenant_code, segment_code, alert_type)
);
create index if not exists qa_pa_road_idx on public.qa_predict_alert (tenant_code, road_name, alert_level);

-- --------------------------------------------------------------------------------------------
-- 5. 三语词典补充：预测情景 / 告警类型 / 病害演化边类型
-- --------------------------------------------------------------------------------------------
insert into public.qa_dict_i18n (domain, code, zh, en, ar, sort_order, remark) values
  ('scenario', 'no_repair',   '不修复（自然劣化）', 'No Treatment (Natural Deterioration)', 'بدون معالجة (تدهور طبيعي)', 10, '预测情景'),
  ('scenario', 'economic',    '经济型方案修复',     'Economic Plan Repair',                 'إصلاح بالخطة الاقتصادية',   20, '预测情景'),
  ('scenario', 'performance', '性能型方案修复',     'Performance Plan Repair',              'إصلاح بالخطة الأدائية',     30, '预测情景'),
  ('scenario', 'longterm',    '长远型方案修复',     'Long-term Plan Repair',                'إصلاح بالخطة طويلة الأمد',  40, '预测情景'),
  ('alert_type', 'pci_below_80', 'PCI 跌破 80（良→中）', 'PCI drops below 80',  'انخفاض PCI دون 80', 10, '路况预警'),
  ('alert_type', 'pci_below_70', 'PCI 跌破 70（中→次）', 'PCI drops below 70',  'انخفاض PCI دون 70', 20, '路况预警'),
  ('alert_type', 'pci_below_60', 'PCI 跌破 60（次→差）', 'PCI drops below 60',  'انخفاض PCI دون 60', 30, '路况预警'),
  ('alert_type', 'rapid_decay',  '快速劣化（年衰减 > 8）', 'Rapid Deterioration', 'تدهور سريع',       40, '路况预警'),
  ('edge_type', 'default', '自然劣化演化', 'Natural Deterioration', 'تدهور طبيعي',     10, '病害演化边类型（BVR 口径）'),
  ('edge_type', 'repair',  '修补后转化',   'Post-repair Transformation', 'تحول بعد الإصلاح', 20, '病害演化边类型（BVR 口径）'),
  ('surface_type', 'AC',                '沥青混凝土 AC',   'Asphalt Concrete (AC)',  'خرسانة إسفلتية', 10, '面层类型'),
  ('surface_type', 'SMA',               '沥青玛蹄脂 SMA',  'Stone Mastic Asphalt',   'أسفلت حجري',     20, '面层类型'),
  ('surface_type', 'micro-surfacing',   '微表处',          'Micro-surfacing',        'الرصف الدقيق',   30, '面层类型'),
  ('surface_type', 'surface-treatment', '表面处治',        'Surface Treatment',      'معالجة سطحية',   40, '面层类型'),
  ('subgrade_type', 'sabkha',         '盐渍土（Sabkha）', 'Sabkha (Saline Soil)',   'سبخة (تربة ملحية)', 10, '路基类型'),
  ('subgrade_type', 'silty_sand',     '粉砂土',           'Silty Sand',             'رمل غريني',       20, '路基类型'),
  ('subgrade_type', 'sandy',          '砂土',             'Sandy Soil',             'تربة رملية',      30, '路基类型'),
  ('subgrade_type', 'cemented_base',  '水泥稳定基层',     'Cemented Base',          'قاعدة أسمنتية',   40, '路基类型'),
  ('drainage_type', 'kerb_gutter',    '路缘石排水沟',     'Kerb and Gutter',        'رصيف ومزراب',     10, '排水型式'),
  ('drainage_type', 'median_drain',   '中央分隔带排水',   'Median Drainage',        'صرف الجزيرة الوسطى', 20, '排水型式'),
  ('drainage_type', 'soakaway',       '渗井 / 渗排',      'Soakaway',               'بئر امتصاص',      30, '排水型式'),
  ('drainage_type', 'surface',        '地表漫流',         'Surface Runoff',         'جريان سطحي',      40, '排水型式'),
  ('construction_kind', 'new_build',           '新建通车',   'New Construction',   'إنشاء جديد',      10, '施工类型'),
  ('construction_kind', 'major_overlay',       '罩面大修',   'Major Overlay',      'إعادة رصف رئيسية', 20, '施工类型'),
  ('construction_kind', 'minor_repair',        '中修',       'Minor Repair',       'إصلاح بسيط',      30, '施工类型'),
  ('construction_kind', 'utility_excavation',  '管线开挖',   'Utility Excavation', 'حفر المرافق',     40, '施工类型'),
  ('construction_kind', 'patch',               '局部修补',   'Patching',           'ترقيع موضعي',     50, '施工类型'),
  ('construction_kind', 'kerb_works',          '路缘石作业', 'Kerb Works',         'أعمال الأرصفة',   60, '施工类型'),
  ('cause_axis', 'traffic',      '交通流量',   'Traffic Load',        'حمل المرور',      10, '成因轴'),
  ('cause_axis', 'climate',      '气候环境',   'Climate',             'المناخ',          20, '成因轴'),
  ('cause_axis', 'aging',        '材料老化',   'Material Aging',      'تقادم المواد',    30, '成因轴'),
  ('cause_axis', 'construction', '历史施工',   'Past Construction',   'أعمال سابقة',     40, '成因轴'),
  ('cause_axis', 'drainage',     '排水条件',   'Drainage Condition',  'حالة الصرف',      50, '成因轴'),
  ('cause_axis', 'subgrade',     '路基结构',   'Subgrade Structure',  'بنية الأساس',     60, '成因轴')
on conflict (domain, code) do update set
  zh = excluded.zh, en = excluded.en, ar = excluded.ar,
  sort_order = excluded.sort_order, remark = excluded.remark;
