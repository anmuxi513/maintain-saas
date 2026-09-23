-- ============================================================================================
-- 卡塔尔养护决策大屏 · 阶段 1：真实数据落地 DDL
-- 数据来源：C:\Users\cc\Desktop\卡塔尔Demo设计\图片和附件\*.gpkg（Ashghal / 卡塔尔公共工程局）
-- 目标租户：qa-demo（卡塔尔租户）
-- 幂等：全部 create table/index if not exists，可重复执行
--
-- 口径声明：
--   data_source='ashghal-gpkg'  → 逐字段来自甲方 GeoPackage，未经加工
--   data_source='derived'       → 我方模型派生（禁止在 UI 声称实测）
-- ============================================================================================

-- --------------------------------------------------------------------------------------------
-- 1. 路网：来自 LCMS_road_segments.gpkg / 图层 road_segments（1020 段 LINESTRING, EPSG:4326）
--    segment_code 与病害表的 frag_id 同构：'{src_edge_pos}_{part_no}'，作为跨表连接键
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_road_segment (
    id              bigserial primary key,
    tenant_code     text        not null default 'qa-demo',
    segment_code    text        not null,                 -- src_edge_pos || '_' || part_no
    fid             integer,                              -- gpkg fid
    road_name       text,                                 -- lcms_road_name（系统代号，如 Street_41）
    road_name_ar    text,                                 -- OSM name（阿拉伯语原文）
    road_name_en    text,                                 -- frag_road_name（英文名）
    lcms_road_id    text,
    src_edge_pos    text,
    part_no         integer,
    n_parts         integer,
    t_start_m       numeric(10,2),
    t_end_m         numeric(10,2),
    -- 长度口径（重要）：
    --   源 frag_len_m 与几何长度恒定不自洽（1020 段实测比值稳定在 0.513~0.515，
    --   例 fid=1 几何 68.04 m vs 源声明 132.05 m），原因是源线性量测沿检测车道轨迹累加。
    --   屏幕上绘制的是几何 → 里程一律以几何长度为准；源值原样保留在 src_length_m 供对账。
    length_m        numeric(10,2),                        -- 几何实测长度（里程权威）
    src_length_m    numeric(10,2),                        -- 源 frag_len_m（仅供对账）
    width_m         numeric(8,4),
    area_m2         numeric(12,4),
    highway         text,
    lanes           text,
    oneway          boolean,
    osmid           text,
    maxspeed        text,
    dirs            text,                                 -- lcms_dirs
    survey_date     date,
    -- 里程体系（我方派生）：源数据无 K 桩号，只有片段内线性参考 t_start_m/t_end_m。
    -- 这里按 OSM 节点拓扑把同一条路的片段串成链，再累加里程，得到整条路的绝对里程与桩号，
    -- 从而支撑"按百米桩切分""底部桩号曲线"等需求。data_source='derived'
    seq_in_road     integer,                              -- 该段在所属道路链上的序号（从 1 起）
    road_start_m    numeric(12,2),                        -- 该段起点在道路上的绝对里程（米）
    road_end_m      numeric(12,2),                        -- 该段终点在道路上的绝对里程（米）
    stake_start     text,                                 -- 例 'K1+250'
    stake_end       text,                                 -- 例 'K1+382'
    chain_method    text,                                 -- mainline|branch|single
    is_branch       boolean     not null default false,    -- 是否岔路支线（里程为挂接点里程）
    mainline_len_m  numeric(12,2),                        -- 该路主线总长（用于百分比定位）
    -- 路况指标（实测）
    pci             numeric(6,2),
    iri             numeric(6,3),
    rut             numeric(6,3),
    iri_l           numeric(6,3),
    iri_r           numeric(6,3),
    rut_l           numeric(6,3),
    rut_r           numeric(6,3),
    -- 几何
    geom_geojson    text,                                 -- LineString GeoJSON (WGS84)
    centroid_lon    double precision,
    centroid_lat    double precision,
    start_lon       double precision,
    start_lat       double precision,
    end_lon         double precision,
    end_lat         double precision,
    -- LCMS 12 类病种 ×3 档 计数（宽表冗余，长表见 qa_lcms_disease_count）
    disease_json    jsonb,
    data_source     text        not null default 'ashghal-gpkg',
    crt_time        timestamptz not null default now(),
    upd_time        timestamptz not null default now(),
    unique (tenant_code, segment_code)
);
create index if not exists qa_road_segment_road_idx  on public.qa_road_segment (tenant_code, road_name);
create index if not exists qa_road_segment_pci_idx   on public.qa_road_segment (tenant_code, pci);
create index if not exists qa_road_segment_geom_idx  on public.qa_road_segment (tenant_code, centroid_lon, centroid_lat);
create index if not exists qa_road_segment_chain_idx on public.qa_road_segment (tenant_code, road_name, seq_in_road);

-- 表已存在时补列（create table if not exists 不会补列）
alter table public.qa_road_segment add column if not exists src_length_m   numeric(10,2);
alter table public.qa_road_segment add column if not exists is_branch      boolean not null default false;
alter table public.qa_road_segment add column if not exists mainline_len_m numeric(12,2);

-- --------------------------------------------------------------------------------------------
-- 2. LCMS 病种计数（长表）：路段 × 12 类病种 × 3 档
--    支撑"基于 LCMS 数据综合评分"
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_lcms_disease_count (
    id              bigserial primary key,
    tenant_code     text        not null default 'qa-demo',
    segment_code    text        not null,
    road_name       text,
    disease_code    text        not null,                 -- allg/bled/depr/edge/lanedrp/long/patc/poth/ravl/rut/shov/tran
    disease_name    text,
    severity        text        not null,                 -- low|mod|high
    count_value     numeric,                              -- 不限精度：源值可含 3 位小数（如 0.085），
                                                          -- numeric(12,2) 会截断并与 disease_json 对不上
    survey_date     date,
    data_source     text        not null default 'ashghal-gpkg',
    crt_time        timestamptz not null default now(),
    unique (tenant_code, segment_code, disease_code, severity)
);
create index if not exists qa_lcms_disease_seg_idx on public.qa_lcms_disease_count (tenant_code, segment_code);
alter table public.qa_lcms_disease_count alter column count_value type numeric;

-- --------------------------------------------------------------------------------------------
-- 3. AI 巡检病害点：来自 defects_on_lcms_segments.gpkg（933 点）
--    存入既有 public.patrol_risk_point（与 hneg 共用表），新增 4 个可空列承载卡塔尔特有字段
-- --------------------------------------------------------------------------------------------
alter table public.patrol_risk_point add column if not exists source_fid      integer;
alter table public.patrol_risk_point add column if not exists frag_id         text;
alter table public.patrol_risk_point add column if not exists dist_m          numeric(8,3);
alter table public.patrol_risk_point add column if not exists severity_label  text;
alter table public.patrol_risk_point add column if not exists segment_code    text;
alter table public.patrol_risk_point add column if not exists risk_time_src   text;
create index if not exists patrol_risk_point_seg_idx     on public.patrol_risk_point (tenant_code, segment_code);
create index if not exists patrol_risk_point_riskid_idx2 on public.patrol_risk_point (tenant_code, risk_id);

-- --------------------------------------------------------------------------------------------
-- 4. 人工巡检记录：来自 manual_inspection_on_lcms_segments.gpkg（339 点）
--    注意：源文件经 shapefile→gpkg 转换，部分列名被截断（Asset Cate / Defect Typ / PWA Engine …），
--          ETL 层做名称还原，这里用规范列名
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_manual_inspection (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    source_fid          integer,
    object_id           text,
    global_id           text,
    maximo_asset_id     text,
    maximo_asset_status text,
    asset_category      text,
    asset_sub_category  text,
    asset_name          text,
    defect_type         text,
    other_defects       text,
    severity            text,                              -- Urgent (CAT1) / Non Urgent (CAT2)
    severity_code       text,                              -- CAT1 / CAT2
    sla_breach          text,                              -- Yes / No
    asset_located_in    text,
    length_m            numeric(10,3),
    breadth_m           numeric(10,3),
    height_m            numeric(10,3),
    field_notes         text,
    pwa_approval        text,
    pwa_comments        text,
    zone                text,
    street              text,
    municipality        text,
    framework_zone      text,
    created_user        text,
    created_date        date,
    last_edited_user    text,
    last_edited_date    date,
    longitude           double precision,
    latitude            double precision,
    x_qnd95             double precision,
    y_qnd95             double precision,
    google_map          text,
    in_qatar            boolean,
    -- 与路段的关联
    dist_m              numeric(8,3),
    frag_id             text,
    src_edge_pos        text,
    part_no             integer,
    frag_len_m          numeric(10,2),
    frag_osmid          text,
    frag_name           text,
    frag_road_name      text,
    segment_code        text,
    road_name           text,
    survey_date         date,
    pci                 numeric(6,2),
    iri                 numeric(6,3),
    rut                 numeric(6,3),
    chainage_m          numeric(12,2),                     -- 派生：投影到路段链后的绝对里程
    stake               text,                              -- 派生：K 桩号
    data_source         text        not null default 'ashghal-gpkg',
    crt_time            timestamptz not null default now(),
    unique (tenant_code, object_id)
);
create index if not exists qa_manual_inspection_cat_idx on public.qa_manual_inspection (tenant_code, asset_category, asset_sub_category);
create index if not exists qa_manual_inspection_seg_idx on public.qa_manual_inspection (tenant_code, segment_code);
alter table public.qa_manual_inspection add column if not exists chainage_m numeric(12,2);
alter table public.qa_manual_inspection add column if not exists stake      text;

-- --------------------------------------------------------------------------------------------
-- 5. 设施台账：来自 facilities_on_lcms_segments.gpkg（1296 点），按 OBJECTID 去重
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_asset (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    asset_code          text        not null,              -- OBJECTID（Maximo 资产编号域）
    global_id           text,
    maximo_asset_id     text,
    maximo_asset_status text,
    category            text,                              -- Asset Category
    sub_category        text,                              -- Asset Sub Category
    name                text,                              -- Asset Name
    zone                text,
    street              text,
    municipality        text,
    framework_zone      text,
    longitude           double precision,
    latitude            double precision,
    x_qnd95             double precision,
    y_qnd95             double precision,
    created_user        text,
    created_date        date,
    last_edited_user    text,
    last_edited_date    date,
    -- 与路段的关联
    segment_code        text,
    road_name           text,
    frag_osmid          text,
    frag_highway        text,
    dist_m              numeric(8,3),
    survey_date         date,
    chainage_m          numeric(12,2),                     -- 派生：投影到路段链后的绝对里程
    stake               text,                              -- 派生：K 桩号
    defect_count        integer     not null default 0,
    data_source         text        not null default 'ashghal-gpkg',
    crt_time            timestamptz not null default now(),
    unique (tenant_code, asset_code)
);
create index if not exists qa_asset_cat_idx on public.qa_asset (tenant_code, category, sub_category);
create index if not exists qa_asset_geo_idx on public.qa_asset (tenant_code, longitude, latitude);
alter table public.qa_asset add column if not exists chainage_m numeric(12,2);
alter table public.qa_asset add column if not exists stake      text;

-- --------------------------------------------------------------------------------------------
-- 6. 设施缺陷记录：同源，一行一缺陷
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_asset_defect (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    asset_code          text        not null,
    source_fid          integer,
    defect_type         text,
    other_defects       text,
    severity            text,
    severity_code       text,
    sla_breach          text,
    category            text,
    sub_category        text,
    name                text,
    field_notes         text,
    pwa_approval        text,
    pwa_comments        text,
    zone                text,
    street              text,
    municipality        text,
    framework_zone      text,
    longitude           double precision,
    latitude            double precision,
    occurred_date       date,
    segment_code        text,
    road_name           text,
    status              text        not null default 'open',   -- open|dispatched|repairing|repaired|verified
    data_source         text        not null default 'ashghal-gpkg',
    crt_time            timestamptz not null default now()
);
create index if not exists qa_asset_defect_asset_idx on public.qa_asset_defect (tenant_code, asset_code);
create index if not exists qa_asset_defect_type_idx  on public.qa_asset_defect (tenant_code, defect_type, severity);

-- --------------------------------------------------------------------------------------------
-- 7. 三语词典（卡塔尔业务域）
--    源数据：病种名英文（riskName3）、等级名中文（riskLevelN）、道路名阿拉伯语 → 三语需互补
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_dict_i18n (
    id              bigserial primary key,
    domain          text        not null,   -- disease|asset_category|asset_sub_category|defect_type|
                                            -- severity|sla|status|plan_type|resource_type|unit|road_alias
    code            text        not null,
    zh              text,
    en              text,
    ar              text,
    sort_order      integer     not null default 0,
    remark          text,
    crt_time        timestamptz not null default now(),
    unique (domain, code)
);

-- --------------------------------------------------------------------------------------------
-- 8. 租户信息修正：卡塔尔演示已从 mock 升级为真实数据驱动
-- --------------------------------------------------------------------------------------------
update public.tenants set name = '卡塔尔养护决策大屏（Ashghal）'
 where code = 'qa-demo' and name = '卡塔尔演示（mock）';
