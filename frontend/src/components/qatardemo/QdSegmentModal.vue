<script setup>
/**
 * 居中弹框（`data-role="qd-modal"`）：路段详情。
 *
 * 字段：桩号范围 / 管理单位 / 长度 / 病害数量 / 严重程度分类 / 最新 PQI·PCI·RQI
 *      + **轨迹图片轮播**（`/qa/segment-detail.track_frames`，带 COS 实拍 URL）。
 *
 * 轮播口径（需求硬性）：
 *   · **默认不播放**（`st.carousel.playing === false`），点「播放」按钮后才自动切帧；
 *   · 帧序指示：序号按钮带 `data-role="qd-carousel-frame"` 与 `data-seq`；
 *   · 键盘：Esc 关闭、← / → 切帧（← 上一帧、→ 下一帧）。
 */
import { computed, onBeforeUnmount, onMounted } from 'vue'

import { fmtNum, fmtTime } from './qdChart'
import { useQatarDemo } from './useQatarDemo'

const demo = useQatarDemo()
const { t, st } = demo

const detail = computed(() => st.segmentModalDraft.detail || null)
const segment = computed(() => detail.value?.segment || null)
const quality = computed(() => detail.value?.quality_latest || null)
const frames = computed(() => demo.trackFrames.value)
const frame = computed(() => demo.carouselFrame.value)
const severity = computed(() => demo.severityClasses.value)

const frameKind = (kind) => (kind === 'defect_photo' ? t('qd.frame.defect_photo') : t('qd.frame.other'))

/**
 * 第六轮：轨迹图片改用 Element Plus 的 `el-image` 预览 ——
 * 把**全部帧**的 URL 一次性交给预览层（`preview-src-list`），
 * 于是"点图放大"之后还能用 EP 自带的左右箭头在整段轨迹里翻页，
 * 不用先退出预览、再点下一帧。`initialIndex` 落在**当前帧**，打开的就是眼前这张。
 */
const frameUrls = computed(() => frames.value.map((f) => f.image_url).filter(Boolean))
const frameIndex = computed(() => {
  const idx = frames.value.findIndex((f) => f.image_url && f.image_url === frame.value?.image_url)

  return idx < 0 ? 0 : idx
})

const onKey = (event) => {
  if (event.key === 'Escape') {
    // 第六轮：`el-image` 预览层开着时，Esc 先关预览（否则会把弹框一起关掉）
    if (document.querySelector('.el-image-viewer__wrapper')) return

    demo.closeModal()

    return
  }

  if (event.key === 'ArrowLeft') {
    event.preventDefault()
    demo.stepCarousel(-1)
  } else if (event.key === 'ArrowRight') {
    event.preventDefault()
    demo.stepCarousel(1)
  }
}

onMounted(() => window.addEventListener('keydown', onKey))
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
</script>

<template>
  <div class="qd-backdrop" @click.self="demo.closeModal()">
    <div class="qd-modal qd-modal-segment" data-role="qd-modal">
      <header class="qd-modal-head">
        <div>
          <h2>{{ t('qd.modal.segment.title') }}</h2>
          <p class="qd-modal-sub">
            {{ segment?.road_name || t('qd.common.na') }}
            <template v-if="segment"> · {{ segment.stake_start }}~{{ segment.stake_end }}</template>
          </p>
        </div>
        <button type="button" class="qd-icon-btn" :aria-label="t('qd.modal.close')" @click="demo.closeModal()">✕</button>
      </header>

      <div class="qd-modal-body">
        <div class="qd-modal-left">
          <dl class="qd-fields">
            <div><dt>{{ t('qd.seg.stakeRange') }}</dt><dd class="mono">{{ segment ? `${segment.stake_start} ~ ${segment.stake_end}` : t('qd.common.na') }}</dd></div>
            <div><dt>{{ t('qd.seg.org') }}</dt><dd>{{ segment?.org_name || t('qd.common.na') }}</dd></div>
            <div><dt>{{ t('qd.seg.length') }}</dt><dd>{{ segment ? `${fmtNum(segment.length_m)} ${t('qd.unit.m')}` : t('qd.common.na') }}</dd></div>
            <div>
              <dt>{{ t('qd.seg.defects') }}</dt>
              <dd>{{ t('qd.seg.defectDetail', { total: detail?.defect_total ?? 0, pending: detail?.unrepaired_count ?? 0 }) }}</dd>
            </div>
            <div><dt>{{ t('qd.seg.mainDisease') }}</dt><dd>{{ segment?.main_disease_name || t('qd.common.na') }}</dd></div>
          </dl>

          <section class="qd-block">
            <h4>{{ t('qd.seg.severity') }}</h4>
            <ul class="qd-sev-list">
              <li v-for="row in severity" :key="row.code">
                <i class="qd-sev-dot" :style="{ background: row.color }" />
                <span>{{ row.label }}</span>
                <em>{{ row.count }}</em>
              </li>
            </ul>
          </section>

          <section class="qd-block">
            <h4>{{ t('qd.seg.metrics') }}</h4>
            <div class="qd-metrics">
              <span><em>PCI</em><b>{{ fmtNum(quality?.pci) }}</b></span>
              <span><em>PQI</em><b>{{ fmtNum(quality?.pqi) }}</b></span>
              <span><em>RQI</em><b>{{ fmtNum(quality?.rqi) }}</b></span>
            </div>
            <!-- ★ 评定日期是**结果数据**，保留；只是把它从"小字说明"改成与指标同级的数据行 -->
            <p class="qd-assess">
              <em>{{ t('qd.seg.assessDate') }}</em>
              <b class="mono">{{ quality?.assess_date || t('qd.common.na') }}</b>
            </p>
          </section>
        </div>

        <div class="qd-modal-right">
          <section class="qd-block qd-carousel">
            <h4>{{ t('qd.seg.track') }}</h4>

            <div class="qd-carousel-stage">
              <!-- ★ 第六轮：`el-image` + 预览（点击放大；预览层里可在**整段轨迹的所有帧**之间翻页）。
                   `preview-teleported` 让预览层挂到 body —— 否则会被弹框的裁剪与 z-index 压住。 -->
              <el-image
                v-if="frame?.image_url"
                class="qd-carousel-img"
                :src="frame.image_url"
                :alt="t('qd.carousel.frame', { i: st.carousel.seq, n: frames.length })"
                :preview-src-list="frameUrls"
                :initial-index="frameIndex"
                :preview-teleported="true"
                :hide-on-click-modal="true"
                fit="cover"
                data-role="qd-carousel-image"
              />
              <p v-else class="qd-empty">{{ t('qd.carousel.empty') }}</p>
            </div>

            <p class="qd-carousel-caption">
              <template v-if="frame">
                {{ t('qd.carousel.caption', { stake: frame.stake, kind: frameKind(frame.frame_kind), time: fmtTime(frame.captured_at) }) }}
              </template>
              <template v-else>{{ t('qd.common.na') }}</template>
            </p>

            <div class="qd-carousel-bar">
              <button
                type="button"
                class="qd-icon-btn"
                data-role="qd-carousel-prev"
                :aria-label="t('qd.carousel.prev')"
                :disabled="!frames.length"
                @click="demo.stepCarousel(-1)"
              >‹</button>
              <button
                type="button"
                class="qd-play-btn"
                data-role="qd-carousel-play"
                :aria-pressed="st.carousel.playing ? 'true' : 'false'"
                :disabled="!frames.length"
                @click="demo.toggleCarousel()"
              >{{ st.carousel.playing ? t('qd.carousel.pause') : t('qd.carousel.play') }}</button>
              <button
                type="button"
                class="qd-icon-btn"
                data-role="qd-carousel-next"
                :aria-label="t('qd.carousel.next')"
                :disabled="!frames.length"
                @click="demo.stepCarousel(1)"
              >›</button>
              <!-- ★ 只留结果数据：原来这里是"默认不播放，点播放开始…"的说明性文案，
                   现在只显示当前帧序（第 i / n 帧）；无帧时不显示。 -->
              <span v-if="frames.length" class="qd-carousel-state">
                {{ st.carousel.playing
                  ? t('qd.carousel.playing', { i: st.carousel.seq, n: frames.length })
                  : t('qd.carousel.frame', { i: st.carousel.seq, n: frames.length }) }}
              </span>
            </div>

            <div class="qd-frames">
              <button
                v-for="item in frames"
                :key="item.seq"
                type="button"
                class="qd-frame-chip"
                :class="{ 'is-active': item.seq === st.carousel.seq }"
                data-role="qd-carousel-frame"
                :data-seq="item.seq"
                @click="st.carousel.seq = item.seq"
              >{{ item.seq }}</button>
            </div>
          </section>
        </div>
      </div>
    </div>
  </div>
</template>
