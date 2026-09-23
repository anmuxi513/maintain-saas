-- ============================================================================================
-- 卡塔尔演示大屏 · P1：参考站点内容落库（三语词典 + 成因雷达 + 文字成因 + 轨迹帧）
-- 目标租户：qa-demo
-- 幂等：create table if not exists / add column if not exists
--
-- 数据来源：参考演示站点 https://dmp.vanstk.com/data/cockpit.json（91,072 B，已留档
--   local/backup/oneoff/_dmp_cockpit.json）。该站点与本项目使用**同一批卡塔尔数据**
--   （其 stats: 8 路 / 1020 段 / 563 病害 / 1296 设施 / avgPci 82.7，与我库一致）。
--
-- 对应需求（卡塔尔Demo设计.md）：
--   第 9 行   病害成因分析雷达图（6 维）+ 置信度条形图 + 简要文字成因分析
--   第 11 行  路段列表字段（名称/管理单位/长度/病害数量/PCI）、严重程度分类、轨迹图片轮播
--   第 15 行  多语言切换（中/英/阿）
--   第 49–53 行 三套道路状况评估
--   第 71–91 行 9 类特殊设施数据链接 + 交通局/供电局提供
--   第 97–107 行 成因分析 6 类数据
--   第 111–127 行 三型养护方案 + 工具/器械/材料/人力投入
--
-- ⚠️ 层级坑：参考站点把上述内容**全部嵌在 meta 键下**，顶层只有 meta 与 stats。
-- ============================================================================================

-- --------------------------------------------------------------------------------------------
-- 1. 参考词典（三语）：病害类型 / 严重度 / 成因维度 / 行政区 / 设施大类 / 特殊设施类型 /
--    数据提供方 / 方案型别。`extra_json` 承载参考站点特有的附加字段
--    （严重度的 color/weight、特殊设施的 provider/metric、行政区的 lat/lon 等）
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_ref_dict (
    id              bigserial primary key,
    tenant_code     text        not null default 'qa-demo',
    domain          text        not null,   -- disease|severity|cause_dim|municipality|
                                            -- facility_category|special_type|provider|plan_category
    code            text        not null,
    zh              text,
    en              text,
    ar              text,
    sort_order      integer     not null default 0,
    extra_json      jsonb,
    source          text        not null default 'dmp.vanstk.com/data/cockpit.json',
    crt_time        timestamptz not null default now(),
    unique (tenant_code, domain, code)
);
create index if not exists qa_ref_dict_idx on public.qa_ref_dict (tenant_code, domain, sort_order);

-- --------------------------------------------------------------------------------------------
-- 2. 病害成因雷达值 + 文字成因（需求第 9 行）
--    radar_json：6 个浮点，顺序与 qa_ref_dict(domain='cause_dim').sort_order 一致
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_ref_cause (
    id              bigserial primary key,
    tenant_code     text        not null default 'qa-demo',
    disease_code    text        not null,          -- 与 qa_ref_dict(domain='disease').code 对应
    radar_json      jsonb       not null,          -- [6 个 0~1 浮点]
    cause_zh        text,
    cause_en        text,
    cause_ar        text,
    confidence_json jsonb,                         -- 置信度条形图数据（参考站点未给则后端补）
    source          text        not null default 'dmp.vanstk.com/data/cockpit.json',
    crt_time        timestamptz not null default now(),
    unique (tenant_code, disease_code)
);

-- --------------------------------------------------------------------------------------------
-- 3. 参考方案的完整资源清单（需求第 127 行：工具/器械/材料/人力）
--    参考站点 plans[].resources = {tools, equipment, materials, labor}，每项 {zh,en,ar,qty,unit}
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_ref_plan (
    id              bigserial primary key,
    tenant_code     text        not null default 'qa-demo',
    plan_key        text        not null,          -- econ1 / econ2 / perf1 …
    plan_category   text        not null,          -- economic|performance|longterm
    name_zh         text,
    name_en         text,
    name_ar         text,
    desc_zh         text,
    desc_en         text,
    desc_ar         text,
    unit            numeric(12,2),
    life_years      numeric(5,2),
    pci_gain        numeric(5,2),
    color           text,
    level           text,                          -- low|medium|high
    resources_json  jsonb       not null,          -- {tools:[…],equipment:[…],materials:[…],labor:[…]}
    resource_count  integer     not null default 0,
    source          text        not null default 'dmp.vanstk.com/data/cockpit.json',
    crt_time        timestamptz not null default now(),
    unique (tenant_code, plan_key)
);

-- --------------------------------------------------------------------------------------------
-- 4. 路段轨迹图片轮播帧（需求第 11 行「嵌入该路段最近的轨迹图片轮播，默认不播放」）
--    卡塔尔源数据没有连续轨迹图 → 由该段病害照片按桩号排序 + 生成帧补足；
--    一律 data_source='derived'，UI 不得声称是连续视频
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_seg_track (
    id              bigserial primary key,
    tenant_code     text        not null default 'qa-demo',
    segment_code    text        not null,
    road_name       text,
    seq             smallint    not null,          -- 帧序（按桩号升序，从 1 起）
    stake           text,
    chainage_m      numeric(12,2),
    image_url       text,
    frame_kind      text        not null default 'defect_photo',  -- defect_photo|generated
    defect_risk_id  text,
    captured_at     timestamptz,
    data_source     text        not null default 'derived',
    crt_time        timestamptz not null default now(),
    unique (tenant_code, segment_code, seq)
);
create index if not exists qa_seg_track_idx on public.qa_seg_track (tenant_code, segment_code, seq);

-- --------------------------------------------------------------------------------------------
-- 5. 严重度配色（参考站点 severity[].color，需求要"严重程度分类"，配色要统一）
-- --------------------------------------------------------------------------------------------
insert into public.qa_dict_i18n (domain, code, zh, en, ar, sort_order, remark) values
  ('severity_color', 'light',  '轻微', 'Slight',  'طفيف',   10, '参考站点 severity[1]'),
  ('severity_color', 'medium', '中等', 'Moderate','متوسط',  20, '参考站点 severity[2]'),
  ('severity_color', 'severe', '严重', 'Severe',  'شديد',   30, '参考站点 severity[3]')
on conflict (domain, code) do update set
  zh = excluded.zh, en = excluded.en, ar = excluded.ar, sort_order = excluded.sort_order;
