<script setup>
/**
 * 居中弹框 · 病害详情 / 路段详情（真实数据）。
 *
 * 开合由 GlobeHud 集中管理：
 *   modal = null | {type:'disease', id:risk_id} | {type:'segment', id:segment_id} | {type:'band', id:band}
 * （地图点击拾取也会打开弹框，走的是同一份选中状态：
 *   命中 `disease:<risk_id>` → 病害弹框；命中 `heat:<band>` → 公里段弹框）
 *
 * 病害详情 ← GET /cockpit/disease        字段全来自后端；图片 URL 是后端给的 image_url
 * 路段详情 ← GET /cockpit/segment        桩号范围 / 管理单位 / 长度 / 病害数 / by_level 分类 /
 *            images[] 轨迹轮播 / 最新 PQI·PCI·RQI
 * ★ 公里段详情 ← GET /cockpit/km-band     点地图上的 2D 路网色带打开：该段**实测** PCI/PQI/RQI
 *            （含同公里上下行逐条记录）+ 段内病害构成（按病种分组计数）+ 段内病害点（标签墙）
 *
 * 版面（★ 2026-09 按需求重排）：弹框加宽到 min(1560px, 100vw-64px)、高度上限 100vh-48px，
 *   body 改成**多列栅格**（病害 3 列 / 路段 2 列 / 公里段 2 行），并且 **body 不再内部滚动**
 *   （overflow:hidden）——目标是 1440×900 下内容一次放下、不出现纵向/横向滚动条。
 *   放不下的长列表按需求改成「分栏并排 + 压缩字号行高」：段内病害点因此由表格改成标签墙
 *   （见 bandPointDensity 的三档密度），而不是留一个 overflow:auto 的滚动区。
 *
 * ★ 界面口径：**只展示结果数据**（字段名 + 字段值 + 图片）。
 *   已按要求移除全部说明类文字：数据来源（/cockpit/xxx、data_source、model_version）、
 *   推算值标注、照片序列口径说明（非车载连续轨迹影像）、帧序说明、各 callout 段落。
 *
 * 硬性约束：轮播**默认不播放**，必须点「播放」才走帧；关闭 / 卸载必须清掉定时器。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import HudState from './HudState.vue'
import { t } from './i18n'
import { assetUrl, diseaseNameOf, levelLabel, setTourFrame, statusLabel, useCockpit } from './useCockpit'

const props = defineProps({
  modal: { type: Object, default: null },
})

const emit = defineEmits(['close', 'drill'])

const { state } = useCockpit()

const METRICS = ['pqi', 'pci', 'rqi']

const imageFailed = ref(false)
const playing = ref(false)
let timer = null

const isDisease = computed(() => props.modal?.type === 'disease')
const isSegment = computed(() => props.modal?.type === 'segment')
// ★ 2D 路网层的「公里段弹框」：点地图上的贴地色带打开（modal.type === 'band'）
const isBand = computed(() => props.modal?.type === 'band')

const disease = computed(() => state.diseaseDetail?.disease || null)
const context = computed(() => state.diseaseDetail?.segment_context || null)

const segment = computed(() => state.segmentDetail || null)

/** 公里段详情（实测 PCI/PQI/RQI + 段内病害构成 + 段内病害点列表），全部来自后端 */
const band = computed(() => state.kmBandDetail || null)
const bandQuality = computed(() => band.value?.quality || null)
const bandRecords = computed(() => bandQuality.value?.records || [])
/** 段内病害构成：按病种分组计数（后端 `by_disease`，病名走三语查表） */
const bandDiseases = computed(() => (band.value?.by_disease || []).map((item) => ({
  ...item,
  label: diseaseNameOf(item) || item.disease_name,
})))

/** 段内病害点（后端已按 200 条上限截断；界面上不做二次截断，靠密度换档全量展示） */
const bandPoints = computed(() => band.value?.points || [])

/**
 * 段内病害点的密度档（三档）：
 *   实测一个公里段最多 200 个点（见 cockpit_store.km_band_index 的 `band_pts[:200]`），
 *   而弹框在 1440×900 下留给这块的高度只有 ~440px。表格行形态（24px/行）最多放 ~70 行，
 *   必然出滚动条；所以改成标签墙，并按点数换档压缩字号/行高：
 *     ≤ 90   常规（11.5px / 20px 标签）
 *     ≤ 140  紧凑（11px / 16px）
 *     > 140  密排（10.5px / 15px）
 *   三档在 1440×900 下的容量分别约 190 / 264 / 275 个点，都大于后端 200 条的上限。
 */
const bandPointDensity = computed(() => {
  const count = bandPoints.value.length

  if (count > 140) return 'is-dense'
  if (count > 90) return 'is-compact'

  return ''
})

/**
 * 轮播帧 = **沿桩号巡游序列**（按里程升序，见 useCockpit.startTour / buildTourFrames）。
 * 状态放在 store 里（`state.tour`），因为地图上的巡游游标要跟着同一份 index 走。
 */
const frames = computed(() => state.tour.frames)
const active = computed(() => state.tour.active)
const currentFrame = computed(() => frames.value[active.value] || null)

const stop = () => {
  if (timer) {
    window.clearInterval(timer)
    timer = null
  }

  playing.value = false
}

// 打开 / 切换目标时把轮播复位：默认永远是不播放状态（巡游帧由 store 在选中路段时生成）
watch(
  () => [props.modal, segment.value?.segment_id, frames.value.length],
  () => {
    stop()
    imageFailed.value = false
  }
)

/** 跳到第 index 帧：地图跟着飞（巡游的核心交互），图片加载状态复位 */
const jumpTo = (index) => {
  imageFailed.value = false
  setTourFrame(index)
}

const step = (delta) => {
  if (frames.value.length === 0) return

  jumpTo((active.value + delta + frames.value.length) % frames.value.length)
}

const togglePlay = () => {
  if (playing.value) {
    stop()

    return
  }

  if (frames.value.length < 2) return

  playing.value = true
  timer = window.setInterval(() => {
    step(1)
  }, 1200)
}

/** 键盘 ←/→ 前后翻帧、Esc 关闭（巡游是要"一帧一帧走"的，键盘最顺手） */
const onKeydown = (event) => {
  if (!props.modal) return

  const key = event.key

  if (key === 'ArrowRight') {
    event.preventDefault()
    step(1)
  } else if (key === 'ArrowLeft') {
    event.preventDefault()
    step(-1)
  } else if (key === 'Escape') {
    event.preventDefault()
    emit('close')
  } else if (key === ' ') {
    event.preventDefault()
    togglePlay()
  }
}

onMounted(() => window.addEventListener('keydown', onKeydown))

onBeforeUnmount(() => {
  stop()
  window.removeEventListener('keydown', onKeydown)
})

const levelCounts = computed(() => {
  const byLevel = segment.value?.by_level || {}

  return [
    {key: 1, count: byLevel['1'] ?? 0},
    {key: 2, count: byLevel['2'] ?? 0},
    {key: 3, count: byLevel['3'] ?? 0},
  ]
})

const fmtTime = (value) => (value ? String(value).replace('+00:00', ' UTC') : t('common.notAvailable'))

// ---- 轮播/巡游状态（只保留功能性状态；说明性文案已按要求移除）----
const carouselStatus = computed(() => (playing.value
  ? t('modal.carousel.playing', { index: active.value + 1, total: frames.value.length })
  : ''))

const frameNo = computed(() => t('modal.carousel.frameNo', { index: active.value + 1, total: frames.value.length || 0 }))

/** 巡游进度：当前帧里程 / 该路段总里程（让"走到哪了"有数） */
const tourProgress = computed(() => {
  const frame = currentFrame.value
  const list = frames.value

  if (!frame || !Number.isFinite(frame.stake_m) || list.length === 0) return ''

  const miles = list.map((item) => item.stake_m).filter((value) => Number.isFinite(value))

  if (miles.length === 0) return ''

  const span = Math.max(...miles) - Math.min(...miles)

  if (span <= 0) return ''

  return t('modal.carousel.tourProgress', {
    m: Math.round(frame.stake_m - Math.min(...miles)),
    km: (span / 1000).toFixed(2),
  })
})
</script>

<template>
  <!-- 关闭用 mousedown 而不是 click：
       Playwright / 真实鼠标「按下 → 抬起」之间，卡片点行已经把弹框渲染出来了，
       抬起时命中的会是这层遮罩，用 click 会被判成「点了遮罩」→ 弹框刚开就被自己关掉。
       mousedown 在遮罩出现之前就派发完了，所以不会被同一次手势触发。 -->
  <div v-if="modal" class="hud-modal-mask" @mousedown.self="emit('close')">
    <!-- ---- 病害详情 ---- -->
    <section v-if="isDisease" class="hud-modal is-disease" role="dialog" :aria-label="t('modal.disease.aria')">
      <header class="hud-modal-head">
        <div class="hud-modal-titles">
          <span class="hud-modal-title">{{ t('modal.disease.title') }}</span>
          <span class="hud-modal-sub">{{ t('modal.disease.subtitle', { id: modal.id }) }}</span>
        </div>
        <button type="button" class="hud-modal-close" :title="t('action.close')" :aria-label="t('action.close')" @click="emit('close')">×</button>
      </header>

      <div class="hud-modal-body is-disease">
        <HudState
          :loading="state.diseaseDetailState.loading"
          :error="state.diseaseDetailState.error"
          :empty="!state.diseaseDetailState.loading && !state.diseaseDetailState.error && !disease"
          :loading-text="t('modal.disease.loading')"
          :empty-text="t('modal.disease.empty')"
        />

        <template v-if="disease">
          <div class="hud-block hud-block-photo">
            <div class="hud-block-head">
              <span class="hud-block-title">{{ t('modal.photo.block') }}</span>
            </div>
            <div class="hud-photo-frame">
              <img
                v-if="disease.image_url && !imageFailed"
                class="hud-photo-img"
                :src="assetUrl(disease.image_url)"
                :alt="t('modal.photo.alt', { name: diseaseNameOf(disease) })"
                data-role="disease-photo"
                @error="imageFailed = true"
              />
              <span v-else class="hud-photo-fallback">{{ disease.image_url ? t('modal.photo.failed') : t('modal.photo.noUrl') }}</span>
            </div>
          </div>

          <div class="hud-block hud-block-fields">
            <div class="hud-block-head">
              <span class="hud-block-title">{{ t('modal.fields.block') }}</span>
            </div>
            <div class="hud-fields">
              <div class="hud-field">
                <span class="hud-field-key">{{ t('modal.field.type') }}</span>
                <span class="hud-field-val">{{ diseaseNameOf(disease) }}</span>
              </div>
              <div class="hud-field">
                <span class="hud-field-key">{{ t('modal.field.stake') }}</span>
                <span class="hud-field-val">{{ disease.stake }}</span>
              </div>
              <div class="hud-field">
                <span class="hud-field-key">{{ t('modal.field.severity') }}</span>
                <span class="hud-field-val">{{ t('modal.field.severityValue', { level: levelLabel(disease.risk_level), code: disease.risk_level }) }}</span>
              </div>
              <div class="hud-field">
                <span class="hud-field-key">{{ t('modal.field.status') }}</span>
                <span class="hud-field-val" :class="{ 'is-pending': disease.status === 'pending' }">{{ statusLabel(disease.status) }}</span>
              </div>
              <div class="hud-field">
                <span class="hud-field-key">{{ t('modal.field.time') }}</span>
                <span class="hud-field-val">{{ fmtTime(disease.risk_time) }}</span>
              </div>
              <div class="hud-field">
                <span class="hud-field-key">{{ t('modal.field.road') }}</span>
                <span class="hud-field-val">{{ disease.road_name }}</span>
              </div>
              <div class="hud-field">
                <span class="hud-field-key">{{ t('modal.field.geo') }}</span>
                <span class="hud-field-val hud-mono">{{ disease.latitude }}, {{ disease.longitude }}</span>
              </div>
              <div class="hud-field">
                <span class="hud-field-key">{{ t('modal.field.dispose') }}</span>
                <span class="hud-field-val">{{ disease.dispose_type || t('modal.field.disposeEmpty') }}</span>
              </div>
            </div>
          </div>

          <div v-if="context" class="hud-block hud-block-context">
            <div class="hud-block-head">
              <span class="hud-block-title">{{ t('modal.context.block') }}</span>
            </div>
            <div class="hud-fields">
              <div class="hud-field">
                <span class="hud-field-key">{{ t('modal.context.org') }}</span>
                <span class="hud-field-val">{{ context.org_name }}</span>
              </div>
              <div class="hud-field">
                <span class="hud-field-key">{{ t('modal.context.stakeRange') }}</span>
                <span class="hud-field-val">{{ context.stake_start }} ~ {{ context.stake_end }}</span>
              </div>
              <div class="hud-field">
                <span class="hud-field-key">{{ t('modal.context.pendingTotal') }}</span>
                <span class="hud-field-val">{{ context.pending_count }} / {{ context.disease_count }}</span>
              </div>
              <div class="hud-field">
                <span class="hud-field-key">{{ t('modal.context.pqi') }}</span>
                <span class="hud-field-val">{{ context.pqi }}</span>
              </div>
            </div>
          </div>
        </template>
      </div>
    </section>

    <!-- ---- 路段详情 ---- -->
    <section v-else-if="isSegment" class="hud-modal is-segment" role="dialog" :aria-label="t('modal.segment.aria')">
      <header class="hud-modal-head">
        <div class="hud-modal-titles">
          <span class="hud-modal-title">{{ t('modal.segment.title') }}</span>
          <span class="hud-modal-sub">{{ t('modal.segment.subtitle', { id: modal.id }) }}</span>
        </div>
        <button type="button" class="hud-modal-close" :title="t('action.close')" :aria-label="t('action.close')" @click="emit('close')">×</button>
      </header>

      <div class="hud-modal-body is-segment">
        <HudState
          :loading="state.segmentDetailState.loading"
          :error="state.segmentDetailState.error"
          :empty="!state.segmentDetailState.loading && !state.segmentDetailState.error && !segment"
          :loading-text="t('modal.segment.loading')"
          :empty-text="t('modal.segment.empty')"
        />

        <template v-if="segment">
          <div class="hud-block hud-block-fields">
            <div class="hud-block-head">
              <span class="hud-block-title">{{ t('modal.segment.fields.block') }}</span>
            </div>
            <div class="hud-fields">
              <div class="hud-field">
                <span class="hud-field-key">{{ t('modal.segment.field.stakeRange') }}</span>
                <span class="hud-field-val">{{ segment.stake_start }} ~ {{ segment.stake_end }}</span>
              </div>
              <div class="hud-field">
                <span class="hud-field-key">{{ t('modal.segment.field.org') }}</span>
                <span class="hud-field-val">{{ segment.org_name }}</span>
              </div>
              <div class="hud-field">
                <span class="hud-field-key">{{ t('modal.segment.field.length') }}</span>
                <span class="hud-field-val">{{ t('modal.segment.field.lengthValue', { km: segment.length_km, m: segment.length_m }) }}</span>
              </div>
              <div class="hud-field">
                <span class="hud-field-key">{{ t('modal.segment.field.diseaseCount') }}</span>
                <span class="hud-field-val">{{ t('modal.segment.field.diseaseCountValue', { total: segment.disease_count, pending: segment.pending_count, repaired: segment.repaired_count }) }}</span>
              </div>
              <div class="hud-field">
                <span class="hud-field-key">{{ t('modal.segment.field.region') }}</span>
                <span class="hud-field-val">{{ segment.region }}</span>
              </div>
              <div class="hud-field">
                <span class="hud-field-key">{{ t('modal.segment.field.assessDate') }}</span>
                <span class="hud-field-val">{{ segment.assess_date }}</span>
              </div>
            </div>

            <div class="hud-block-head" style="margin-top: 12px">
              <span class="hud-block-title">{{ t('modal.level.block') }}</span>
              <span class="hud-block-sub">{{ t('modal.level.heavy', { count: segment.heavy_count }) }}</span>
            </div>
            <div class="hud-fields">
              <div v-for="item in levelCounts" :key="item.key" class="hud-field">
                <span class="hud-field-key">{{ levelLabel(item.key) }}</span>
                <span class="hud-field-val">{{ item.count }}</span>
              </div>
            </div>
          </div>

          <div class="hud-block hud-block-carousel">
            <div class="hud-block-head">
              <span class="hud-block-title">{{ t('modal.carousel.block') }}</span>
              <span class="hud-block-sub">{{ carouselStatus || tourProgress }}</span>
            </div>

            <div class="hud-carousel-stage">
              <span class="hud-carousel-frame-no">{{ frameNo }}</span>
              <img
                v-if="currentFrame && !imageFailed"
                class="hud-carousel-img"
                :src="assetUrl(currentFrame.image_url)"
                :alt="`${diseaseNameOf(currentFrame)} ${currentFrame.stake}`"
                data-role="carousel-photo"
                @error="imageFailed = true"
              />
              <span v-else class="hud-carousel-fallback">
                {{ frames.length ? t('modal.carousel.failed') : t('modal.carousel.none') }}
              </span>
              <span v-if="currentFrame" class="hud-carousel-caption" data-role="carousel-caption">
                {{ t('modal.carousel.caption', { stake: currentFrame.stake, name: diseaseNameOf(currentFrame), time: fmtTime(currentFrame.risk_time) }) }}
                · {{ levelLabel(currentFrame.risk_level) }}
              </span>
            </div>

            <div class="hud-carousel-strip">
              <button
                v-for="(frame, index) in frames"
                :key="frame.risk_id"
                type="button"
                class="hud-frame"
                :class="{ 'is-active': index === active }"
                :title="`${frame.risk_id} · ${frame.stake} · ${diseaseNameOf(frame)}`"
                @click="jumpTo(index)"
              >
                {{ index + 1 }}
              </button>
            </div>

            <div class="hud-carousel-actions">
              <button
                type="button"
                class="hud-play"
                data-role="tour-prev"
                :disabled="frames.length < 2"
                :title="t('modal.carousel.prev')"
                @click="step(-1)"
              >
                ‹
              </button>
              <button type="button" class="hud-play" :class="{ 'is-playing': playing }" data-role="tour-play" @click="togglePlay">
                {{ playing ? t('action.pause') : t('action.play') }}
              </button>
              <button
                type="button"
                class="hud-play"
                data-role="tour-next"
                :disabled="frames.length < 2"
                :title="t('modal.carousel.next')"
                @click="step(1)"
              >
                ›
              </button>
            </div>
          </div>

          <div class="hud-block hud-block-metrics">
            <div class="hud-block-head">
              <span class="hud-block-title">{{ t('modal.metrics.block') }}</span>
            </div>
            <div class="hud-metrics">
              <div v-for="metric in METRICS" :key="metric" class="hud-metric">
                <span class="hud-metric-name">{{ metric.toUpperCase() }}</span>
                <span class="hud-metric-value">{{ segment[metric] }}</span>
              </div>
            </div>
          </div>
        </template>
      </div>
    </section>
    <!-- ---- 公里段详情（点 2D 路网色带打开）---- -->
    <section v-else-if="isBand" class="hud-modal is-band" role="dialog" :aria-label="t('modal.band.aria')" data-role="band-modal">
      <header class="hud-modal-head">
        <div class="hud-modal-titles">
          <span class="hud-modal-title">{{ t('modal.band.title') }}</span>
          <span class="hud-modal-sub" data-role="band-modal-id">{{ modal.id }}</span>
        </div>
        <button type="button" class="hud-modal-close" :title="t('action.close')" :aria-label="t('action.close')" @click="emit('close')">×</button>
      </header>

      <div class="hud-modal-body is-band">
        <HudState
          :loading="state.kmBandDetailState.loading"
          :error="state.kmBandDetailState.error"
          :empty="!state.kmBandDetailState.loading && !state.kmBandDetailState.error && !band"
          :loading-text="t('modal.band.loading')"
          :empty-text="t('modal.band.empty')"
        />

        <template v-if="band">
          <!-- ① 该段实测指标（measured）：PCI / PQI / RQI -->
          <div class="hud-block hud-block-metrics">
            <div class="hud-block-head">
              <span class="hud-block-title">{{ t('modal.band.metrics.block') }}</span>
              <span class="hud-block-sub" data-role="band-modal-source">
                {{ t('modal.band.metrics.source', { date: bandQuality?.assess_date || '', tier: t(`modal.band.tier.${band.tier}`) }) }}
              </span>
            </div>
            <div class="hud-metrics">
              <div v-for="metric in METRICS" :key="metric" class="hud-metric">
                <span class="hud-metric-name">{{ metric.toUpperCase() }}</span>
                <span class="hud-metric-value" :data-role="`band-metric-${metric}`">{{ band[metric] }}</span>
              </div>
            </div>
            <div class="hud-fields">
              <div v-for="row in bandRecords" :key="row.stake" class="hud-field">
                <span class="hud-field-key">{{ row.stake }}</span>
                <span class="hud-field-val hud-mono">
                  PCI {{ row.pci }} · PQI {{ row.pqi }} · RQI {{ row.rqi }}
                </span>
              </div>
              <div class="hud-field">
                <span class="hud-field-key">{{ t('modal.band.field.stakeRange') }}</span>
                <span class="hud-field-val hud-mono">K{{ band.k_start }} ~ K{{ band.k_end }}</span>
              </div>
              <div class="hud-field">
                <span class="hud-field-key">{{ t('modal.band.field.length') }}</span>
                <span class="hud-field-val">{{ t('modal.band.field.lengthValue', { m: band.length_m }) }}</span>
              </div>
            </div>
          </div>

          <!-- ② 段内病害构成（按病种分组计数） -->
          <div class="hud-block hud-block-disease">
            <div class="hud-block-head">
              <span class="hud-block-title">{{ t('modal.band.disease.block') }}</span>
              <span class="hud-block-sub">{{ t('modal.band.disease.total', { count: band.n_points }) }}</span>
            </div>
            <div class="hud-fields" data-role="band-modal-disease">
              <div v-for="item in bandDiseases" :key="item.disease_code" class="hud-field">
                <span class="hud-field-key">{{ item.label }}</span>
                <span class="hud-field-val">{{ item.count }}</span>
              </div>
              <div v-if="bandDiseases.length === 0" class="hud-field">
                <span class="hud-field-val">{{ t('modal.band.disease.none') }}</span>
              </div>
            </div>
            <div class="hud-fields" style="margin-top: 8px">
              <div v-for="lv in [1, 2, 3]" :key="lv" class="hud-field">
                <span class="hud-field-key">{{ levelLabel(lv) }}</span>
                <span class="hud-field-val">{{ band.by_level?.[lv] ?? 0 }}</span>
              </div>
            </div>
          </div>

          <!-- ③ 段内病害点：紧凑标签墙（点标签 → 下钻到病害详情弹框）
               为什么是标签墙而不是表格：一个公里段最多 200 个点，3 列表格在
               1440×900 下最多放 ~70 行 → 必然出滚动条；标签墙自动分栏 + 按点数换密度，
               200 个点也能一屏放下（见 globe-hud.css 的 .hud-band-points）。 -->
          <div class="hud-block hud-block-points">
            <div class="hud-block-head">
              <span class="hud-block-title">{{ t('modal.band.points.block') }}</span>
              <span class="hud-block-sub">{{ t('modal.band.points.sub', { count: bandPoints.length }) }}</span>
              <span class="hud-band-points-legend">
                <span class="hud-band-point-level"><i class="hud-level hud-level-1"></i>{{ levelLabel(1) }}</span>
                <span class="hud-band-point-level"><i class="hud-level hud-level-2"></i>{{ levelLabel(2) }}</span>
                <span class="hud-band-point-level"><i class="hud-level hud-level-3"></i>{{ levelLabel(3) }}</span>
              </span>
            </div>
            <div class="hud-band-points" :class="bandPointDensity" data-role="band-modal-points">
              <button
                v-for="point in bandPoints"
                :key="point.risk_id"
                type="button"
                class="hud-band-point"
                data-role="band-point"
                :data-risk-id="point.risk_id"
                :title="t('modal.band.points.rowTitle', { id: point.risk_id, stake: point.stake, name: diseaseNameOf(point) || point.disease_name, level: levelLabel(point.risk_level) })"
                @click="emit('drill', point.risk_id)"
              >
                <span class="hud-band-point-stake hud-mono">{{ point.stake }}</span>
                <span class="hud-band-point-name">{{ diseaseNameOf(point) || point.disease_name }}</span>
                <span class="hud-band-point-level">
                  <i class="hud-level" :class="`hud-level-${point.risk_level}`"></i>{{ levelLabel(point.risk_level) }}
                </span>
              </button>
            </div>
          </div>
        </template>
      </div>
    </section>
  </div>
</template>
