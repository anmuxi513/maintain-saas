<script setup>
/**
 * 居中弹框（`data-role="qd-manual-modal"`）：**人工巡检详情 = 现场照片墙 + AI 视觉复核**。
 *
 * 第六轮改造（数据来源 `docs/卡塔尔演示大屏-改版需求-第六轮.md`）：
 *   · 现场照片：`/qa/manual-detail.photos`（1..11 张，页序；逐张带自己的 AI 结论）；
 *   · AI 视觉复核：`/qa/manual-detail.ai`（`deepseek-flash` 逐张视觉识别的汇总：
 *     病害类型 / 严重程度 / 置信度 / 描述 / 建议处置 / 照片水印 / 已分析张数）；
 *   · 源文件匹配：`/qa/manual-detail.match`（`_MATCH_INFO.txt` 的 match level / 照片编号 /
 *     台账缺陷类型 / 报告缺陷类型 / 报告描述）——**匹配等级必须展示**：
 *     实测 405 张里 `mapped` 134 / `sub-category` 48 / `type-only` 157，
 *     照片是按病害类型匹配到的同批巡检照片，不是按坐标定位（水印坐标与登记点位中位差约 8.9 km），
 *     所以「照片位置 ≠ 病害位置」，界面不给任何暗示两者同位的措辞；
 *   · 成因分析 / 处置方案：`/qa/manual-detail.analysis`（与 AI 病害详情**同一套复用口径**：
 *     病种取 AI 归一后的 `disease_code`，成因雷达键取 `ref_cause_key`，取不到就回落路段六轴因子）。
 *
 * 三语：接口一次给全 zh/en/ar，`defect_name` / `summary` / `treatment` 已按请求 lang 选好，
 * 本组件不自己拼语言（避免 EN/AR 出现中文残留）。
 *
 * 定位口径与既有弹框一致：**居中**（`.qd-backdrop` flex 居中，弹框根节点就是锚点），
 * 层级沿用 `.qd-backdrop` = 60。`data-role` 与 `qd-modal` 不同名，不会被"至多一个 qd-modal"的断言误判。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import { fmtNum } from './qdChart'
import { useQatarDemo } from './useQatarDemo'

const demo = useQatarDemo()
const { t, st } = demo

const row = computed(() => demo.manualDetailItem.value)
const photos = computed(() => demo.manualPhotos.value)
const photo = computed(() => demo.manualPhoto.value)
const ai = computed(() => demo.manualAi.value)
const analysis = computed(() => demo.manualAnalysis.value)
const match = computed(() => st.manualDetail?.match || null)

/** 详情还没回来时先显示列表行里那份 AI 汇总（不出现空块） */
const listAi = computed(() => st.manualRow?.ai || null)

/**
 * 第六轮：照片改用 Element Plus `el-image` 预览 ——
 * 把**本次巡检的全部现场照片**一次性交给预览层（`preview-src-list`），
 * 于是"点图放大"之后能在整组照片之间左右翻页，`initialIndex` 落在当前这张。
 */
const photoUrls = computed(() => photos.value.map((p) => p.url).filter(Boolean))
const photoIndex = computed(() => {
  const idx = photos.value.findIndex((p) => p.url && p.url === photo.value?.url)

  return idx < 0 ? 0 : idx
})

const severityName = computed(() => ai.value?.severityName || t('qd.common.na'))
const confidencePct = computed(() => {
  const c = ai.value?.confidence

  return Number.isFinite(Number(c)) ? `${Math.round(Number(c) * 100)}%` : t('qd.common.na')
})

/** 照片水印坐标（接口原值；没有就显示「—」，不推算） */
const watermarkGeo = computed(() => {
  const w = photo.value?.watermark || {}

  if (!w.lat || !w.lon) return t('qd.common.na')

  return `${Number(w.lat).toFixed(6)}, ${Number(w.lon).toFixed(6)}`
})

const geoDelta = computed(() => {
  const d = ai.value?.geoDeltaM

  if (!Number.isFinite(Number(d))) return t('qd.common.na')

  return d >= 1000 ? `${fmtNum(d / 1000, 1)} km` : `${fmtNum(d, 0)} m`
})

const extentName = computed(() => {
  const e = photo.value?.extent || ai.value?.extent || ''

  return e ? t(`qd.extent.${e}`) : t('qd.common.na')
})

const matchName = computed(() => {
  const lvl = match.value?.level || ''

  if (lvl === 'mapped') return t('qd.manual.matchMapped')
  if (lvl === 'sub-category') return t('qd.manual.matchSub')
  if (lvl.startsWith('type-only')) return t('qd.manual.matchType')

  return lvl || t('qd.common.na')
})

/** 雷达（6 轴，取值 0..1；与右栏「LCMS 病种雷达」「病害成因雷达」同一读数口径） */
const radarRows = computed(() => {
  const dims = analysis.value?.radar?.dims || []
  const values = analysis.value?.radar?.values || []

  return dims.map((d, i) => ({
    key: d.key || `dim${i}`,
    label: d.name || d.key || '',
    value: Number(values[i]) || 0,
  }))
})

const radarSource = computed(() => {
  const src = analysis.value?.radar?.source || ''

  if (src === 'dmp.vanstk.com') return t('qd.manual.radarRef')
  if (src === 'derived') return t('qd.manual.radarDerived')

  return src || t('qd.common.na')
})

const plans = computed(() => analysis.value?.plans || [])

const sizeText = computed(() => {
  const item = row.value

  if (!item) return t('qd.common.na')

  const parts = [item.length_m, item.breadth_m, item.height_m]
    .map((value) => (Number.isFinite(Number(value)) ? fmtNum(value) : '—'))

  return `${parts.join(' × ')} ${t('qd.unit.m')}`
})

const geoText = computed(() => {
  const item = row.value

  if (!item) return t('qd.common.na')

  const lat = Number(item.latitude)
  const lon = Number(item.longitude)

  if (!Number.isFinite(lat) || !Number.isFinite(lon)) return t('qd.common.na')

  return `${lat.toFixed(6)}, ${lon.toFixed(6)}`
})

const slaLabel = computed(() => (row.value?.sla_breach ? t('qd.manual.slaBreach') : t('qd.manual.slaOk')))

/** 照片加载失败只在本地标记（不改数据；验收断言读 naturalWidth，失败即失败） */
const failed = ref({})

watch(() => photo.value?.url, () => {
  failed.value = {}
})

const onKey = (event) => {
  if (event.key === 'Escape') {
    // 第六轮：`el-image` 的放大预览层也吃 Esc —— 预览开着时先让它关预览，
    // 否则一次 Esc 会**同时**关掉预览与弹窗（用户还没看完就被弹回大屏）。
    if (document.querySelector('.el-image-viewer__wrapper')) return

    demo.closeModal()

    return
  }

  if (photos.value.length < 2) return

  if (event.key === 'ArrowLeft') {
    event.preventDefault()
    demo.stepManualPhoto(-1)
  } else if (event.key === 'ArrowRight') {
    event.preventDefault()
    demo.stepManualPhoto(1)
  }
}

onMounted(() => window.addEventListener('keydown', onKey))
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
</script>

<template>
  <div class="qd-backdrop" @click.self="demo.closeModal()">
    <div class="qd-modal qd-modal-manual" data-role="qd-manual-modal">
      <header class="qd-modal-head">
        <div>
          <h2>{{ t('qd.modal.manual.title') }}</h2>
          <p class="qd-modal-sub">
            {{ row?.asset_name || t('qd.common.na') }}
            <template v-if="row?.stake"> · {{ row.stake }}</template>
            <template v-if="row?.road_name"> · {{ row.road_name }}</template>
          </p>
        </div>
        <button type="button" class="qd-icon-btn" :aria-label="t('qd.modal.close')" @click="demo.closeModal()">✕</button>
      </header>

      <div class="qd-modal-body is-manual">
        <!-- ============ 左：现场照片墙 + AI 视觉复核 ============ -->
        <div class="qd-modal-left">
          <section class="qd-block" data-role="qd-manual-photos">
            <h4>
              {{ t('qd.manual.photos') }}
              <span v-if="photos.length" class="qd-mhead-count">{{ t('qd.manual.photoCount', { n: photos.length }) }}</span>
            </h4>

            <figure class="qd-photo">
              <!-- ★ 第六轮：主图 = el-image（点击放大，可在整组照片间翻页）
                   · `fit="contain"` 而不是 cover：现场照片是"整张报告页"的实拍，
                     裁掉边角会看不到水印/结论栏，所以这里完整显示、留白由容器底色兜；
                   · 容器高度由 CSS 固定（见 .qd-modal-manual .qd-photo-img），
                     图片加载先后不会让弹框高度跳动；
                   · `preview-teleported` 让预览层挂 body，否则会被弹框裁剪/压层。 -->
              <el-image
                v-if="photo?.url && !failed[photo.url]"
                class="qd-photo-img"
                :src="photo.url"
                :alt="`${photo.defectName || ''} ${photo.src_name || ''}`"
                :preview-src-list="photoUrls"
                :initial-index="photoIndex"
                :preview-teleported="true"
                :hide-on-click-modal="true"
                fit="contain"
                data-role="qd-manual-photo"
                :data-page="photo.page"
                @error="failed = { ...failed, [photo.url]: true }"
              >
                <template #error>
                  <span class="qd-photo-fallback">{{ t('qd.manual.photoLoading') }}</span>
                </template>
              </el-image>
              <figcaption v-if="!photo" class="qd-empty">{{ t('qd.manual.photoLoading') }}</figcaption>
              <figcaption v-else>
                <span class="mono">{{ match?.picture_name || photo.src_name || t('qd.common.na') }}</span>
                · {{ t('qd.manual.photoOf', { i: photo.page, n: photos.length }) }}
                <template v-if="photo.watermark?.time"> · {{ photo.watermark.time }}</template>
              </figcaption>
            </figure>

            <div v-if="photos.length > 1" class="qd-photo-bar">
              <button
                type="button"
                class="qd-icon-btn"
                data-role="qd-manual-photo-prev"
                :aria-label="t('qd.manual.photoPrev')"
                @click="demo.stepManualPhoto(-1)"
              >‹</button>
              <span class="qd-carousel-state">{{ t('qd.manual.photoOf', { i: photo?.page || 1, n: photos.length }) }}</span>
              <button
                type="button"
                class="qd-icon-btn"
                data-role="qd-manual-photo-next"
                :aria-label="t('qd.manual.photoNext')"
                @click="demo.stepManualPhoto(1)"
              >›</button>
            </div>

            <!-- 缩略图条（第六轮：从"页码按钮"改成**真·缩略图**）——
                 点缩略图 = 切到那张（`data-role` / `data-page` 锚点与语义不变），
                 当前张加强调色描边；超过一屏时横向滚动。 -->
            <div v-if="photos.length > 1" class="qd-frames is-thumbs">
              <button
                v-for="item in photos"
                :key="item.page"
                type="button"
                class="qd-frame-chip qd-photo-thumb"
                :class="{ 'is-active': item.page === (photo?.page || 1) }"
                data-role="qd-manual-photo-chip"
                :data-page="item.page"
                :title="t('qd.manual.photoOf', { i: item.page, n: photos.length })"
                @click="demo.setManualPhoto(item.page)"
              >
                <img v-if="item.url" :src="item.url" :alt="`${item.page}`" loading="lazy" />
                <span class="qd-photo-thumb-no mono">{{ item.page }}</span>
              </button>
            </div>

            <!-- 本张照片自己的 AI 结论（与汇总区分开：一张报告页可能有多张照片、结论不一定相同） -->
            <p v-if="photo" class="qd-photo-concl" data-role="qd-manual-photo-ai">
              <span class="qd-photo-concl-tag">{{ t('qd.manual.perPhoto') }}</span>
              <b>{{ photo.defectName || t('qd.common.na') }}</b>
              <template v-if="photo.severity">
                <i class="qd-sev-dot" :data-severity="photo.severity" />
                <span>{{ photo.severity_name }}</span>
              </template>
              <span class="mono">{{ Math.round((Number(photo.confidence) || 0) * 100) }}%</span>
            </p>
          </section>

          <section class="qd-block" data-role="qd-manual-ai">
            <h4>
              {{ t('qd.manual.aiTitle') }}
              <span v-if="ai?.model" class="qd-mhead-count mono">{{ ai.model }}</span>
            </h4>

            <div class="qd-mai-tiles">
              <div class="qd-mai-tile">
                <em>{{ t('qd.manual.aiDefect') }}</em>
                <b>{{ ai?.defectName || t('qd.common.na') }}</b>
              </div>
              <div class="qd-mai-tile">
                <em>{{ t('qd.manual.aiSeverity') }}</em>
                <b class="qd-mai-sev">
                  <i v-if="ai?.severity" class="qd-sev-dot" :data-severity="ai.severity" />
                  {{ ai?.severity ? severityName : t('qd.common.na') }}
                </b>
              </div>
              <div class="qd-mai-tile">
                <em>{{ t('qd.manual.aiConfidence') }}</em>
                <b class="mono">{{ confidencePct }}</b>
              </div>
              <div class="qd-mai-tile">
                <em>{{ t('qd.manual.aiPhotos') }}</em>
                <b class="mono">
                  {{ ai?.defectPhotoCount || 0 }} / {{ ai?.photoCount || photos.length || 0 }}
                  <template v-if="ai?.noDefectCount">
                    <small>{{ t('qd.manual.aiNoDefect', { n: ai.noDefectCount }) }}</small>
                  </template>
                </b>
              </div>
            </div>

            <p v-if="ai?.summary" class="qd-cause-text" data-role="qd-manual-ai-summary">{{ ai.summary }}</p>
            <p v-else class="qd-empty">{{ t('qd.common.empty') }}</p>

            <div class="qd-mai-row">
              <span class="qd-mai-key">{{ t('qd.manual.aiTreatment') }}</span>
              <span class="qd-mai-val">{{ ai?.treatment || t('qd.common.na') }}</span>
            </div>
            <div class="qd-mai-row">
              <span class="qd-mai-key">{{ t('qd.manual.aiExtent') }}</span>
              <span class="qd-mai-val">{{ extentName }}</span>
            </div>

            <p class="qd-mai-row">
              <span class="qd-mai-key">{{ t('qd.manual.watermark') }}</span>
              <span class="qd-mai-val mono">{{ watermarkGeo }}</span>
            </p>
            <p class="qd-mai-row">
              <span class="qd-mai-key">{{ t('qd.manual.geoDelta') }}</span>
              <span class="qd-mai-val mono">{{ geoDelta }}</span>
            </p>
            <p v-if="photo?.watermark?.street || photo?.watermark?.district" class="qd-mai-row">
              <span class="qd-mai-key">{{ t('qd.manual.street') }}</span>
              <span class="qd-mai-val">
                {{ [photo.watermark.street, photo.watermark.district, photo.watermark.municipality].filter(Boolean).join(' · ') || t('qd.common.na') }}
              </span>
            </p>

            <ul v-if="photo?.evidence?.length" class="qd-mai-evidence">
              <li v-for="(ev, i) in photo.evidence" :key="i">{{ ev }}</li>
            </ul>
          </section>

          <section class="qd-block" data-role="qd-manual-match">
            <h4>{{ t('qd.manual.matchTitle') }}</h4>
            <dl class="qd-fields">
              <div><dt>{{ t('qd.manual.matchLevel') }}</dt><dd>{{ matchName }}</dd></div>
              <div><dt>{{ t('qd.manual.pictureName') }}</dt><dd class="mono">{{ match?.picture_name || t('qd.common.na') }}</dd></div>
              <div><dt>{{ t('qd.manual.gpkgType') }}</dt><dd>{{ match?.gpkg_defect_type || t('qd.common.na') }}</dd></div>
              <div><dt>{{ t('qd.manual.xlsxType') }}</dt><dd>{{ match?.xlsx_defect_type || t('qd.common.na') }}</dd></div>
            </dl>
            <p class="qd-mai-row">
              <span class="qd-mai-key">{{ t('qd.manual.xlsxComments') }}</span>
              <span class="qd-mai-val">{{ match?.xlsx_comments || t('qd.common.na') }}</span>
            </p>
          </section>
        </div>

        <!-- ============ 右：巡检字段 + 成因 + 方案 ============ -->
        <div class="qd-modal-right">
          <dl class="qd-fields">
            <div><dt>{{ t('qd.field.stake') }}</dt><dd class="mono">{{ row?.stake || t('qd.common.na') }}</dd></div>
            <div><dt>{{ t('qd.manual.asset') }}</dt><dd>{{ row?.asset_name || t('qd.common.na') }}</dd></div>
            <div><dt>{{ t('qd.manual.assetCategory') }}</dt><dd>{{ row?.asset_sub_category || row?.asset_category || t('qd.common.na') }}</dd></div>
            <div><dt>{{ t('qd.manual.defectType') }}</dt><dd>{{ row?.defect_type || t('qd.common.na') }}</dd></div>
            <div><dt>{{ t('qd.manual.otherDefects') }}</dt><dd>{{ row?.other_defects || t('qd.common.na') }}</dd></div>
            <div><dt>{{ t('qd.field.severity') }}</dt><dd>{{ row?.severity_name || t('qd.common.na') }}</dd></div>
            <div><dt>{{ t('qd.manual.sla') }}</dt><dd>{{ slaLabel }}</dd></div>
            <div><dt>{{ t('qd.manual.size') }}</dt><dd class="mono">{{ sizeText }}</dd></div>
            <div><dt>{{ t('qd.manual.zone') }}</dt><dd>{{ row?.zone || t('qd.common.na') }}</dd></div>
            <div><dt>{{ t('qd.manual.street') }}</dt><dd>{{ row?.street || t('qd.common.na') }}</dd></div>
            <div><dt>{{ t('qd.manual.municipality') }}</dt><dd>{{ row?.municipality || t('qd.common.na') }}</dd></div>
            <div><dt>{{ t('qd.manual.date') }}</dt><dd class="mono">{{ row?.survey_date || t('qd.common.na') }}</dd></div>
            <div><dt>{{ t('qd.field.geo') }}</dt><dd class="mono">{{ geoText }}</dd></div>
            <div><dt>{{ t('qd.field.road') }}</dt><dd>{{ row?.road_name || t('qd.common.na') }}</dd></div>
          </dl>

          <section class="qd-block">
            <h4>{{ t('qd.manual.notes') }}</h4>
            <p class="qd-cause-text">{{ row?.field_notes || t('qd.common.na') }}</p>
          </section>

          <section class="qd-block" data-role="qd-panel-radar">
            <h4>
              {{ t('qd.manual.causeTitle') }}
              <span class="qd-mhead-count">{{ radarSource }}</span>
            </h4>
            <ul v-if="radarRows.length" class="qd-bars">
              <li v-for="r in radarRows" :key="r.key" class="qd-bar-row">
                <span class="qd-bar-label">{{ r.label }}</span>
                <span class="qd-bar-track"><i :style="{ width: `${Math.max(2, Math.round(r.value * 100))}%` }" /></span>
                <span class="qd-bar-value mono">{{ (r.value * 100).toFixed(1) }}%</span>
              </li>
            </ul>
            <p v-else class="qd-empty">{{ t('qd.common.empty') }}</p>
          </section>

          <section class="qd-block" data-role="qd-panel-plans">
            <h4>
              {{ t('qd.manual.plansTitle') }}
              <span class="qd-mhead-count">{{ t('qd.count.items', { n: plans.length }) }}</span>
            </h4>
            <div v-if="plans.length" class="qd-plan-grid">
              <div v-for="p in plans" :key="p.plan_code" class="qd-plan-card" data-role="qd-manual-plan">
                <span class="qd-plan-name">{{ p.plan_type_name }}</span>
                <span class="qd-plan-amount">{{ fmtNum(p.unit_cost) }} <em>{{ t('qd.unit.qar') }}/{{ p.unit_name || p.unit }}</em></span>
                <span class="qd-plan-meta">{{ t('qd.manual.planLife') }} {{ t('qd.plan.years', { n: fmtNum(p.durability_years, 1) }) }}</span>
                <span class="qd-plan-meta">{{ t('qd.manual.planGain') }} +{{ fmtNum(p.pci_gain, 1) }}</span>
              </div>
            </div>
            <p v-else class="qd-empty">{{ t('qd.common.empty') }}</p>
          </section>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 弹框宽度：全局那条 `.qd-modal-manual` 是 980px（第二轮只有一列字段），
   本轮改成两列（左照片墙+AI / 右字段+成因+方案），980px 会把雷达与方案卡压成一条。
   选择器带 scoped 属性，特异性高于全局同名规则，只影响本组件。 */
.qd-modal-manual {
  width: min(1280px, calc(100vw - 88px));
}

/* 两列：左（照片墙 + AI 复核 + 匹配）略宽，右（字段 + 成因 + 方案）一列到底 */
.qd-modal-body.is-manual {
  grid-template-columns: minmax(0, 1.06fr) minmax(0, 1fr);
  align-items: start;
}

/* 照片舞台：**按图片真实宽高比**给容器（1600 × 900，用户给的原始尺寸）。
   宽度撑满左栏、高度 = 宽 × 9/16 ⇒ 图与容器严丝合缝，不裁也不留底色；
   换栏宽 / 换屏都不会错位（这也是"不再出现多出来的父级内容"的关键）。
   `fit="contain"`：现场照片是整张报告页实拍，宁可留一丝极窄的底也不要裁掉结论栏。 */
.qd-modal-manual :deep(.qd-photo img) {
  max-height: none;
  object-fit: contain;
}

/* 选择器带上 `.qd-modal-manual` 前缀：全局那条 `.qd-photo .qd-photo-img { aspect-ratio: 1290/720 }`
   （给病害弹窗的）与本组件 scoped 规则**特异性相同**，谁在后谁赢 —— 源序不可靠，
   所以这里多带一层类名（0,3,0 > 0,2,0），保证巡检弹窗固定用 1600:900。 */
.qd-modal-manual .qd-photo-img {
  display: block;
  width: 100%;
  height: auto;
  aspect-ratio: 1600 / 900;
  background: var(--qd-ctl-bg-2);
  cursor: zoom-in;              /* 点开即放大（EP 预览层） */
}

.qd-photo-img :deep(.el-image__inner) {
  width: 100%;
  height: 100%;
  max-height: none;
}

/* 加载失败/加载中：图位不塌，给一句说明 */
.qd-photo-fallback {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;
  font-size: 11px;
  color: var(--qd-sub);
}

/* 缩略图条：真·缩略图（可横向滚动），当前张加强调色描边 + 页码角标 */
.qd-frames.is-thumbs {
  display: flex;
  gap: 6px;
  max-height: none;
  overflow-x: auto;
  overflow-y: hidden;
  padding-bottom: 2px;
}

.qd-photo-thumb {
  position: relative;
  flex: 0 0 auto;
  width: 68px;
  height: 50px;
  padding: 0;
  overflow: hidden;
  border-radius: var(--qd-ctl-r-sm);
  border: 1px solid var(--qd-ctl-bd);
  background: var(--qd-ctl-bg-2);
  cursor: pointer;
  transition: border-color var(--qd-ctl-ease), box-shadow var(--qd-ctl-ease);
}

.qd-photo-thumb img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.qd-photo-thumb:hover { border-color: var(--qd-ctl-on-bd); }

.qd-photo-thumb.is-active {
  border-color: var(--qd-accent);
  box-shadow: 0 0 0 1px var(--qd-accent) inset;
}

.qd-photo-thumb-no {
  position: absolute;
  inset-block-end: 2px;
  inset-inline-end: 3px;
  min-width: 14px;
  padding: 0 3px;
  border-radius: 4px;
  background: rgba(0, 0, 0, 0.55);
  color: #fff;
  font-size: 9px;
  line-height: 13px;
  text-align: center;
}

/* 小标题右侧的"结果数据"（张数 / 模型名 / 雷达口径），与左栏卡片同一写法 */
.qd-mhead-count {
  margin-inline-start: 6px;
  font-size: 10px;
  font-weight: 500;
  color: var(--qd-sub);
}

/* 照片区：翻页条 + 页码胶囊 */
.qd-photo-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: -2px 0 6px;
}

.qd-photo-concl {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 6px 0 0;
  font-size: 11px;
}

.qd-photo-concl-tag {
  padding: 1px 6px;
  border-radius: 999px;
  /* 第六轮「面一律实心」：标签底原来取 --qd-track，深色主题下它是半透明块；
     换成统一控件面令牌 --qd-ctl-bg-2（实色次级面，深浅两套主题都不透地图）。 */
  background: var(--qd-ctl-bg-2);
  color: var(--qd-sub);
  font-size: 9.5px;
}

/* AI 复核四磁贴 */
.qd-mai-tiles {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
  margin-bottom: 8px;
}

.qd-mai-tile {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 6px 8px;
  border: 1px solid var(--qd-line);
  border-radius: 10px;
  /* ★ 用户投诉点之一：这里原来取 --qd-sfc-2（深色主题 = rgba(255,255,255,.10)），
     于是四块 AI 磁贴在暗色下能透出地图，与同屏"实心卡片"对不上。
     改用统一控件面令牌 --qd-ctl-bg-2（= color-mix(ink 8%, card)，实色、低饱和、两主题同口径）。 */
  background: var(--qd-ctl-bg-2);
}

.qd-mai-tile em {
  font-style: normal;
  font-size: 9.5px;
  color: var(--qd-sub);
}

.qd-mai-tile b {
  font-family: var(--font-heading);
  font-size: 13px;
  color: var(--qd-ink);
  line-height: 1.25;
}

.qd-mai-tile b small {
  margin-inline-start: 5px;
  font-family: inherit;
  font-size: 9.5px;
  font-weight: 500;
  color: var(--qd-sub);
}

.qd-mai-sev {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

/* 键值行（建议处置 / 分布范围 / 水印 / 距离 / 报告描述） */
.qd-mai-row {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  margin: 4px 0;
  padding-bottom: 3px;
  border-bottom: 1px dashed var(--qd-line);
  font-size: 11px;
}

.qd-mai-key {
  color: var(--qd-sub);
  white-space: nowrap;
}

.qd-mai-val {
  text-align: end;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* 视觉证据点 */
.qd-mai-evidence {
  list-style: none;
  margin: 6px 0 0;
  padding: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.qd-mai-evidence li {
  padding: 2px 7px;
  border-radius: 999px;
  border: 1px solid var(--qd-line);
  font-size: 9.5px;
  color: var(--qd-sub);
}
</style>
