-- ============================================================================================
-- 卡塔尔养护决策大屏 · 阶段 7 补充：三语词典扩展（`public.qa_dict_i18n`）
-- 目标租户：qa-demo（词典本身与租户无关，是全平台公共受控词表）
-- 幂等：INSERT ... ON CONFLICT (domain, code) DO NOTHING —— 可重复执行（可重放）
--
-- 为什么要这张补丁：
--   契约要求「所有展示名经 qa_dict_i18n 解析，不得硬编码」，但阶段 7 用到的若干
--   展示域在原词典里**没有**（等级 / 遥测指标 / 设备状态 / 演化触发原因 / 流转动作与结果 /
--   资源名 / 事件描述 / 层位描述 / 单位…）。实现侧先在 `app/services/qa_store.py` 里用
--   最小三语兜底表保证 EN/AR 无中文残留，本文件把这批词条**正式落库**，
--   使词典成为唯一权威（`qa_store` 的表是「词典优先」：库里有就用库里的）。
--
-- 红线：
--   1. **不改库内既有中文值**（qa_treatment_catalog.plan_name/method 保持中文），
--      本文件只往词典表**新增行**，且 DO NOTHING 保证不覆盖人工维护的条目；
--   2. zh 列一律等于原始码/字面 —— 缺省语言（zh）输出与改动前逐字一致；
--   3. `method_term`（工艺词表）与 `plan_name` 拼装留在代码里（`qa_store.METHOD_TERM_I18N`）,
--      因为它们是**按分隔符拆分逐词拼装**的长文本，不适合单词条词典；
--      如需以库为准，把词表搬进 domain='method_term' 并让 method_i18n 词典优先即可。
--
-- 生成方式：由 `app/services/qa_store.py` 的三语表生成（改词表后重新生成，避免代码/库漂移）
-- 执行：psql -h 127.0.0.1 -p 5433 -U maintain -d maintain -f deploy/qa/007_i18n_extra.sql
-- ============================================================================================

BEGIN;

-- ---------- domain = grade：综合路况等级（qa_road_condition.composite_grade）（5 条） ----------
INSERT INTO public.qa_dict_i18n (domain, code, zh, en, ar, sort_order) VALUES
  ('grade', '中', '中', 'Fair', 'متوسط', 10),
  ('grade', '优', '优', 'Excellent', 'ممتاز', 20),
  ('grade', '差', '差', 'Very poor', 'سيئ جدًا', 30),
  ('grade', '次', '次', 'Poor', 'ضعيف', 40),
  ('grade', '良', '良', 'Good', 'جيد', 50)
ON CONFLICT (domain, code) DO NOTHING;

-- ---------- domain = metric：设备遥测指标展示名（qa_device_telemetry.metric）（5 条） ----------
INSERT INTO public.qa_dict_i18n (domain, code, zh, en, ar, sort_order) VALUES
  ('metric', 'light_on_count', '亮灭次数', 'On/off cycles', 'مرات الإضاءة والإطفاء', 10),
  ('metric', 'plate_count', '识别车流量', 'Recognised vehicles', 'المركبات المتعرف عليها', 20),
  ('metric', 'power_kwh', '耗电量', 'Power consumption', 'استهلاك الطاقة', 30),
  ('metric', 'uptime_pct', '在线率', 'Uptime', 'نسبة التشغيل', 40),
  ('metric', 'volume', '交通流量', 'Traffic volume', 'حجم المرور', 50)
ON CONFLICT (domain, code) DO NOTHING;

-- ---------- domain = group：特殊设施数据链接分组标题（5 条） ----------
INSERT INTO public.qa_dict_i18n (domain, code, zh, en, ar, sort_order) VALUES
  ('group', 'camera', '视频监控设备', 'Video surveillance devices', 'أجهزة المراقبة بالفيديو', 10),
  ('group', 'light_pole', '路灯杆运行监测', 'Streetlight pole operation', 'تشغيل أعمدة الإنارة', 20),
  ('group', 'plate', '车牌识别设备', 'License plate recognition', 'التعرف على لوحات المركبات', 30),
  ('group', 'power', '路灯馈电柱供电监测', 'Feeder pillar power supply', 'إمداد الطاقة لصندوق التغذية', 40),
  ('group', 'traffic', '车流检测设备', 'Traffic detection devices', 'أجهزة كشف المرور', 50)
ON CONFLICT (domain, code) DO NOTHING;

-- ---------- domain = status：设备状态（normal/warning/fault/offline，与工单状态同域不同码）（4 条） ----------
INSERT INTO public.qa_dict_i18n (domain, code, zh, en, ar, sort_order) VALUES
  ('status', 'fault', '故障', 'Fault', 'عطل', 10),
  ('status', 'normal', '正常', 'Normal', 'طبيعي', 20),
  ('status', 'offline', '离线', 'Offline', 'غير متصل', 30),
  ('status', 'warning', '预警', 'Warning', 'تحذير', 40)
ON CONFLICT (domain, code) DO NOTHING;

-- ---------- domain = trigger：病害演化触发原因（qa_disease_evolution.trigger）（2 条） ----------
INSERT INTO public.qa_dict_i18n (domain, code, zh, en, ar, sort_order) VALUES
  ('trigger', '修补后转化', '修补后转化', 'Post-repair transformation', 'تحول بعد الإصلاح', 10),
  ('trigger', '自然劣化', '自然劣化', 'Natural deterioration', 'تدهور طبيعي', 20)
ON CONFLICT (domain, code) DO NOTHING;

-- ---------- domain = flow_operate：工单流转动作（按 operate_type 码：2 派发/13 开工/9 反馈/14 完工/15 验收）（5 条） ----------
INSERT INTO public.qa_dict_i18n (domain, code, zh, en, ar, sort_order) VALUES
  ('flow_operate', '13', '现场开工', 'Works start', 'بدء الأعمال', 10),
  ('flow_operate', '14', '工程完工', 'Works completion', 'إنجاز الأعمال', 20),
  ('flow_operate', '15', '竣工验收', 'Final acceptance', 'الاستلام النهائي', 30),
  ('flow_operate', '2', '任务派发', 'Task dispatch', 'إرسال المهمة', 40),
  ('flow_operate', '9', '处置反馈', 'Handling feedback', 'تغذية راجعة بالمعالجة', 50)
ON CONFLICT (domain, code) DO NOTHING;

-- ---------- domain = flow_result：流转处置结果（qa_maintenance_flow.handle_result）（2 条） ----------
INSERT INTO public.qa_dict_i18n (domain, code, zh, en, ar, sort_order) VALUES
  ('flow_result', '处理完毕', '处理完毕', 'Handled', 'تمت المعالجة', 10),
  ('flow_result', '道路通行恢复正常', '道路通行恢复正常', 'Traffic flow restored', 'عادت حركة المرور إلى طبيعتها', 20)
ON CONFLICT (domain, code) DO NOTHING;

-- ---------- domain = flow_remark：流转备注（qa_maintenance_flow.remark）（2 条） ----------
INSERT INTO public.qa_dict_i18n (domain, code, zh, en, ar, sort_order) VALUES
  ('flow_remark', '派发', '派发', 'Dispatched', 'تم الإرسال', 10),
  ('flow_remark', '验收合格', '验收合格', 'Accepted', 'مقبول', 20)
ON CONFLICT (domain, code) DO NOTHING;

-- ---------- domain = provider：设备责任单位（qa_facility_device.provider，仅中文项需入库）（1 条） ----------
INSERT INTO public.qa_dict_i18n (domain, code, zh, en, ar, sort_order) VALUES
  ('provider', '交通局', '交通局', 'Transport Authority', 'هيئة المواصلات', 10)
ON CONFLICT (domain, code) DO NOTHING;

-- ---------- domain = telemetry_unit：遥测单位（qa_device_telemetry.unit，仅中文项需入库）（3 条） ----------
INSERT INTO public.qa_dict_i18n (domain, code, zh, en, ar, sort_order) VALUES
  ('telemetry_unit', '次/日', '次/日', 'cycles/day', 'دورة/يوم', 10),
  ('telemetry_unit', '比例', '比例', 'ratio', 'نسبة', 20),
  ('telemetry_unit', '辆/h', '辆/h', 'veh/h', 'مركبة/ساعة', 30)
ON CONFLICT (domain, code) DO NOTHING;

-- ---------- domain = event_detail：设备事件描述（qa_device_event.detail 的中文封闭集）（6 条） ----------
INSERT INTO public.qa_dict_i18n (domain, code, zh, en, ar, sort_order) VALUES
  ('event_detail', 'SLA 超期未处置', 'SLA 超期未处置', 'SLA breached, not handled', 'تجاوز SLA دون معالجة', 10),
  ('event_detail', '夜间不亮（巡检告警）', '夜间不亮（巡检告警）', 'Not lit at night (patrol alert)', 'غير مضاء ليلاً (تنبيه جولة تفتيشية)', 20),
  ('event_detail', '恢复供电', '恢复供电', 'Power restored', 'استعادة التغذية الكهربائية', 30),
  ('event_detail', '检测量显著偏低，疑似线圈故障', '检测量显著偏低，疑似线圈故障', 'Detection volume unusually low, suspected loop fault', 'حجم الكشف منخفض بشكل ملحوظ، يُشتبه في عطل الحلقة', 40),
  ('event_detail', '视频流中断', '视频流中断', 'Video stream interrupted', 'انقطاع بث الفيديو', 50),
  ('event_detail', '馈电柜失电', '馈电柜失电', 'Feeder cabinet power loss', 'انقطاع التغذية عن خزانة التغذية', 60)
ON CONFLICT (domain, code) DO NOTHING;

-- ---------- domain = layer_desc：历史施工层位描述（qa_construction_history.layer_desc）（10 条） ----------
INSERT INTO public.qa_dict_i18n (domain, code, zh, en, ar, sort_order) VALUES
  ('layer_desc', 'AC 罩面', 'AC 罩面', 'AC overlay', 'طبقة تغطية AC', 10),
  ('layer_desc', 'AC 面层 + 基层', 'AC 面层 + 基层', 'AC surface + base course', 'طبقة سطحية AC + طبقة أساس', 20),
  ('layer_desc', 'SMA 罩面', 'SMA 罩面', 'SMA overlay', 'طبقة تغطية SMA', 30),
  ('layer_desc', 'SMA 面层 + 基层', 'SMA 面层 + 基层', 'SMA surface + base course', 'طبقة سطحية SMA + طبقة أساس', 40),
  ('layer_desc', 'micro-surfacing 罩面', 'micro-surfacing 罩面', 'Micro-surfacing overlay', 'طبقة تغطية بالرصف الدقيق', 50),
  ('layer_desc', 'micro-surfacing 面层 + 基层', 'micro-surfacing 面层 + 基层', 'Micro-surfacing surface + base course', 'طبقة سطحية بالرصف الدقيق + طبقة أساس', 60),
  ('layer_desc', 'surface-treatment 罩面', 'surface-treatment 罩面', 'Surface-treatment overlay', 'طبقة تغطية بالمعالجة السطحية', 70),
  ('layer_desc', 'surface-treatment 面层 + 基层', 'surface-treatment 面层 + 基层', 'Surface-treatment surface + base course', 'طبقة سطحية بالمعالجة السطحية + طبقة أساس', 80),
  ('layer_desc', '局部修补', '局部修补', 'Local patching', 'ترقيع موضعي', 90),
  ('layer_desc', '管网开挖回填', '管网开挖回填', 'Utility trench excavation and backfill', 'حفر وردم لخطوط الخدمات', 100)
ON CONFLICT (domain, code) DO NOTHING;

-- ---------- domain = resource_name：方案/工单资源名（qa_plan_resource / qa_order_resource.resource_name）（34 条） ----------
INSERT INTO public.qa_dict_i18n (domain, code, zh, en, ar, sort_order) VALUES
  ('resource_name', 'AC 沥青混合料', 'AC 沥青混合料', 'AC asphalt mix', 'خلطة أسفلتية AC', 10),
  ('resource_name', '交通疏导员', '交通疏导员', 'Traffic marshal', 'منظم مرور', 20),
  ('resource_name', '养护工', '养护工', 'Maintenance worker', 'عامل صيانة', 30),
  ('resource_name', '冷补料', '冷补料', 'Cold patch material', 'خلطة ترقيع باردة', 40),
  ('resource_name', '压实检测仪', '压实检测仪', 'Compaction tester', 'جهاز اختبار الدمك', 50),
  ('resource_name', '双钢轮压路机', '双钢轮压路机', 'Tandem steel-wheel roller', 'مدحلة أسطوانية مزدوجة', 60),
  ('resource_name', '吹尘机', '吹尘机', 'Air blower', 'منفاخ هواء', 70),
  ('resource_name', '安全锥/围挡', '安全锥/围挡', 'Traffic cones / barriers', 'أقماع وحواجز مرورية', 80),
  ('resource_name', '封缝带', '封缝带', 'Joint sealant tape', 'شريط عزل الشقوق', 90),
  ('resource_name', '小型压实机具', '小型压实机具', 'Small compaction equipment', 'معدات دمك صغيرة', 100),
  ('resource_name', '改性乳化沥青', '改性乳化沥青', 'Modified emulsified asphalt', 'أسفلت مستحلب محسّن', 110),
  ('resource_name', '改性沥青密封胶', '改性沥青密封胶', 'Modified-bitumen sealant', 'مانع تسرب أسفلتي محسّن', 120),
  ('resource_name', '机械操作手', '机械操作手', 'Machine operator', 'مشغل آلات', 130),
  ('resource_name', '标线放样工具', '标线放样工具', 'Marking layout tools', 'أدوات تخطيط العلامات', 140),
  ('resource_name', '标线涂料', '标线涂料', 'Road marking paint', 'دهان العلامات الأرضية', 150),
  ('resource_name', '水', '水', 'Water', 'ماء', 160),
  ('resource_name', '水泥', '水泥', 'Cement', 'أسمنت', 170),
  ('resource_name', '沥青摊铺机', '沥青摊铺机', 'Asphalt paver', 'راصفة أسفلت', 180),
  ('resource_name', '沥青洒布车', '沥青洒布车', 'Asphalt distributor', 'شاحنة توزيع الأسفلت', 190),
  ('resource_name', '沥青灌缝机', '沥青灌缝机', 'Asphalt crack-sealing machine', 'آلة تعبئة الشقوق', 200),
  ('resource_name', '灌缝枪', '灌缝枪', 'Sealant gun', 'مسدس تعبئة الشقوق', 210),
  ('resource_name', '热再生加热机', '热再生加热机', 'Hot-recycling heater', 'ماكينة إعادة التسخين', 220),
  ('resource_name', '现场工程师', '现场工程师', 'Site engineer', 'مهندس موقع', 230),
  ('resource_name', '碎石骨料(3-5mm)', '碎石骨料(3-5mm)', 'Crushed aggregate (3-5 mm)', 'ركام مكسر (3-5 مم)', 240),
  ('resource_name', '移动发电机', '移动发电机', 'Mobile generator', 'مولد كهربائي متنقل', 250),
  ('resource_name', '稀浆封层车', '稀浆封层车', 'Slurry seal truck', 'شاحنة الطبقة الملاطية', 260),
  ('resource_name', '胶轮压路机', '胶轮压路机', 'Pneumatic tyre roller', 'مدحلة بإطارات هوائية', 270),
  ('resource_name', '自卸运输车', '自卸运输车', 'Dump truck', 'شاحنة قلابة', 280),
  ('resource_name', '质检员', '质检员', 'Quality inspector', 'مراقب جودة', 290),
  ('resource_name', '路面切割机', '路面切割机', 'Road saw cutter', 'منشار قطع الرصف', 300),
  ('resource_name', '路面切割片', '路面切割片', 'Road saw blade', 'شفرة منشار الرصف', 310),
  ('resource_name', '钢尺/水准尺', '钢尺/水准尺', 'Steel rule / level staff', 'مسطرة فولاذية وقضيب تسوية', 320),
  ('resource_name', '铣刨机(W2000)', '铣刨机(W2000)', 'Milling machine (W2000)', 'ماكينة تفريز (W2000)', 330),
  ('resource_name', '预制路缘石', '预制路缘石', 'Precast kerb', 'أرصفة مسبقة الصب', 340)
ON CONFLICT (domain, code) DO NOTHING;

COMMIT;

-- 合计 84 条词条（幂等；重复执行不会改任何已存在行）
