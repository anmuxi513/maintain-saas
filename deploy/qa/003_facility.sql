-- ============================================================================================
-- 卡塔尔养护决策大屏 · 阶段 3：设施功能（盘点 / 状态监控 / 特殊设施数据链接）
-- 目标租户：qa-demo
-- 幂等：create table / add column if not exists
--
-- 需求文档「设施功能」点名：
--   设施盘点 / 设施状态监控 / 特殊设施数据链接：
--     StreetLight Pole 亮灭次数、Streetlight Feeder Pillar 供电统计、
--     Induction Loop 车流统计、Magnetometer / Microwave / Overhead Vehicle Detection 车流统计、
--     CCTV & PTZ CCTV 画面链接（No Auth）、License Plate Reader 车牌识别（最近 20 个车牌/识别时间）
--
-- 真实数据（Ashghal facilities gpkg）已有的相关子类：
--   StreetLight Pole 288、StreetLight FeederPillar 4、Induction Loop 5、
--   Point Traffic Detection 3、Dynamic Message Sign 2
-- 原始数据**没有**的设备（磁力/微波/顶部车流、CCTV、PTZ、车牌识别）→ 按用户授权由模型补齐，
-- 一律 data_source='derived'，并在 remark 里写明"需求点名但原始数据未提供，演示生成"。
-- ============================================================================================

-- --------------------------------------------------------------------------------------------
-- 1. 特殊设施设备台账（真实资产 + 补齐设备统一入口）
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_facility_device (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    device_code         text        not null,
    asset_code          text,                             -- 关联 qa_asset.asset_code（真实资产才有）
    device_type         text        not null,             -- 对应 qa_dict_i18n.asset_sub_category
    function_group      text        not null,             -- light|power|traffic|camera|plate|sign
    road_name           text,
    segment_code        text,
    stake               text,
    longitude           double precision,
    latitude            double precision,
    municipality        text,
    provider            text,                             -- 数据提供方（交通局/供电局/Ashghal）
    manufacturer        text,
    model               text,
    install_date        date,
    ip_address          text,
    stream_url          text,                             -- No Auth 视频流地址（CCTV / PTZ）
    status              text        not null default 'normal',  -- normal|warning|fault|offline
    last_heartbeat      timestamptz,
    remark              text,
    data_source         text        not null default 'derived',
    crt_time            timestamptz not null default now(),
    unique (tenant_code, device_code)
);
create index if not exists qa_fd_type_idx on public.qa_facility_device (tenant_code, device_type);
create index if not exists qa_fd_road_idx on public.qa_facility_device (tenant_code, road_name);
create index if not exists qa_fd_geo_idx  on public.qa_facility_device (tenant_code, longitude, latitude);

-- --------------------------------------------------------------------------------------------
-- 2. 设备时序遥测（小时/日粒度）
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_device_telemetry (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    device_code         text        not null,
    device_type         text,
    metric              text        not null,
    ts                  timestamptz not null,
    granularity         text        not null default 'hour',   -- hour|day
    value               numeric(16,3),
    unit                text,
    data_source         text        not null default 'derived',
    crt_time            timestamptz not null default now(),
    unique (tenant_code, device_code, metric, ts)
);
create index if not exists qa_dt_dev_idx   on public.qa_device_telemetry (tenant_code, device_code, metric, ts);
create index if not exists qa_dt_metric_idx on public.qa_device_telemetry (tenant_code, metric, ts);

-- --------------------------------------------------------------------------------------------
-- 3. 设备事件
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_device_event (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    device_code         text        not null,
    device_type         text,
    event_type          text        not null,
    severity            text        not null default 'info',   -- info|warn|critical
    event_time          timestamptz not null,
    detail              text,
    related_defect      text,                                   -- 关联的真实缺陷记录 asset_code/source_fid
    data_source         text        not null default 'derived',
    crt_time            timestamptz not null default now()
);
create index if not exists qa_de_dev_idx  on public.qa_device_event (tenant_code, device_code, event_time);
create index if not exists qa_de_type_idx on public.qa_device_event (tenant_code, event_type, severity);

-- --------------------------------------------------------------------------------------------
-- 4. 车牌识别记录（License Plate Reader）
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_plate_record (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    device_code         text        not null,
    plate               text        not null,
    plate_country       text        not null default 'QA',
    vehicle_type        text,                                   -- car|truck|bus|taxi|pickup
    lane                smallint,
    speed_kmh           numeric(6,1),
    confidence          numeric(5,4),
    image_url           text,
    recognize_time      timestamptz not null,
    data_source         text        not null default 'derived',
    crt_time            timestamptz not null default now()
);
create index if not exists qa_pr_dev_idx  on public.qa_plate_record (tenant_code, device_code, recognize_time desc);
create index if not exists qa_pr_time_idx on public.qa_plate_record (tenant_code, recognize_time desc);

-- --------------------------------------------------------------------------------------------
-- 5. CCTV / PTZ 通道（No Auth 视频流）
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_cctv_channel (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    device_code         text        not null,
    channel_name        text,
    camera_type         text        not null default 'fixed',   -- fixed|ptz
    stream_url          text,                                   -- 无鉴权播放地址
    snapshot_url        text,
    resolution          text,
    fps                 smallint,
    ptz_capable         boolean     not null default false,
    preset_count        smallint,
    status              text        not null default 'online',
    data_source         text        not null default 'derived',
    crt_time            timestamptz not null default now(),
    unique (tenant_code, device_code)
);

-- --------------------------------------------------------------------------------------------
-- 6. 设施状态快照（设施状态监控看板）
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_facility_status (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    device_code         text        not null,
    device_type         text,
    road_name           text,
    status              text        not null,                   -- normal|warning|fault|offline
    open_defect_count   integer     not null default 0,
    sla_breach_count    integer     not null default 0,
    last_heartbeat      timestamptz,
    uptime_pct_30d      numeric(5,2),
    mtbf_hours          numeric(10,1),
    last_event_time     timestamptz,
    data_source         text        not null default 'derived',
    crt_time            timestamptz not null default now(),
    unique (tenant_code, device_code)
);
create index if not exists qa_fs_status_idx on public.qa_facility_status (tenant_code, status, device_type);

-- --------------------------------------------------------------------------------------------
-- 7. 三语词典补充：需求点名的特殊设施类型（原始数据没有的）
-- --------------------------------------------------------------------------------------------
insert into public.qa_dict_i18n (domain, code, zh, en, ar, sort_order, remark) values
  ('asset_sub_category', 'Magnetometer Detection System',      '磁力车流检测系统', 'Magnetometer Detection System',      'نظام كشف المرور بالمغناطيسية',  300, '需求点名；原始数据未提供，演示生成'),
  ('asset_sub_category', 'Microwave Vehicle Detection System', '微波车辆检测系统', 'Microwave Vehicle Detection System', 'نظام كشف المركبات بالموجات الدقيقة', 310, '需求点名；原始数据未提供，演示生成'),
  ('asset_sub_category', 'Overhead Vehicle Detection System',  '顶部车辆检测系统', 'Overhead Vehicle Detection System',  'نظام كشف المركبات العلوي',      320, '需求点名；原始数据未提供，演示生成'),
  ('asset_sub_category', 'CCTV Camera',                        'CCTV 监控摄像机',  'CCTV Camera',                        'كاميرا مراقبة',                 330, '需求点名；原始数据未提供，演示生成'),
  ('asset_sub_category', 'Pan Tilt Zoom CCTV Camera',          '云台摄像机',       'Pan Tilt Zoom CCTV Camera',          'كاميرا متحركة (PTZ)',           340, '需求点名；原始数据未提供，演示生成'),
  ('asset_sub_category', 'License Plate Reader',               '车牌识别设备',     'License Plate Reader',               'قارئ لوحات المركبات',           350, '需求点名；原始数据未提供，演示生成'),
  ('asset_category',     'Traffic Detection',                  '交通检测设施',     'Traffic Detection',                  'أجهزة كشف المرور',              300, '需求点名；原始数据未提供，演示生成'),
  ('asset_category',     'Surveillance',                       '监控设施',         'Surveillance',                       'أنظمة المراقبة',                310, '需求点名；原始数据未提供，演示生成'),
  -- 阶段 4 资源投入用到的计量单位（阶段 4 验收发现缺失，按要求补词典而不是放宽断言）
  ('unit', '套', '套', 'set',       'طقم',      400, '工具类资源计量单位'),
  ('unit', '把', '把', 'piece',     'قطعة',     410, '手持工具计量单位'),
  ('unit', '片', '片', 'blade',     'شفرة',     420, '切割片等耗材计量单位'),
  ('unit', '台', '台', 'unit',      'وحدة',     430, '整机设备计量单位')
on conflict (domain, code) do update set
  zh = excluded.zh, en = excluded.en, ar = excluded.ar,
  sort_order = excluded.sort_order, remark = excluded.remark;
