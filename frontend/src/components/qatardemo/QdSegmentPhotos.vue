<script setup>
/**
 * 路段弹框 ⑦「现场照片」—— 轨迹帧轮播（**从 QdSegmentModal 原样搬出来的那一块**）。
 *
 * ============================================================================
 * 数据来源
 * ============================================================================
 *   · `/qa/segment-detail.track_frames` → `demo.trackFrames`
 *       seq / stake / chainage_m / image_url（COS 实拍 URL，**走现有图片 URL 规则，不加任何处理**）
 *       frame_kind / captured_at
 *   · `/qa/segment-detail.track_scope` —— `segment`（本段自己的帧）/ `nearest_on_road`
 *     （本段没有帧时后端给**同一条路上最近**的帧）；`track_count` 是帧数。
 *     副标题把这个口径写出来，避免"看着像本段的照片其实来自同路其它位置"。
 *   · 当前第几帧走 `st.carousel`（**全局唯一那份**，与弹框的键盘 ←/→ 联动一致）。
 *
 * ============================================================================
 * 交互口径（需求硬性，**一个都没改**）
 * ============================================================================
 *   · **默认不播放**（`st.carousel.playing === false`），点「播放」才自动切帧；
 *   · 帧序锚点：`[data-role="qd-carousel-frame"]` + `data-seq`；
 *   · `[data-role="qd-carousel-image"]` 是主图锚点；点图**用 Element Plus 预览层放大**，
 *     预览层里可以在整段轨迹的**所有帧**之间翻页（`preview-src-list` + `initial-index`）；
 *     `preview-teleported` 让预览层挂到 body，否则会被弹框的裁剪与 z-index 压住；
 *   · 键盘 ←/→ 切帧、Esc 关闭**由 QdSegmentModal 统一处理**（那里还要判"预览层开着时
 *     Esc 先关预览"），本组件不重复绑事件。
 */
import { computed } from 'vue'

import { fmtTime } from './qdChart'
import QdCard from './QdCard.vue'
import { useQatarDemo } from './useQatarDemo'

const demo = useQatarDemo()
const { t, st } = demo

const frames = computed(() => demo.trackFrames.value)
const frame = computed(() => demo.carouselFrame.value)
const detail = computed(() => demo.segmentModalDetail.value)

const frameKind = (kind) => (kind === 'defect_photo' ? t('qd.frame.defect_photo') : t('qd.frame.other'))

/** 全部帧的 URL 交给预览层：点图放大后还能用 EP 自带的左右箭头在整段轨迹里翻页 */
const frameUrls = computed(() => frames.value.map((f) => f.image_url).filter(Boolean))
const frameIndex = computed(() => {
  const idx = frames.value.findIndex((f) => f.image_url && f.image_url === frame.value?.image_url)

  return idx < 0 ? 0 : idx
})

/** 取数口径（`track_scope`）：本段自己的帧 / 同一条路上最近的帧 —— 后端真值，前端只做显示 */
const scopeText = computed(() => (detail.value?.track_scope === 'segment'
  ? t('qd.seg.photos.scope.segment')
  : detail.value?.track_scope
    ? t('qd.seg.photos.scope.road')
    : ''))
</script>

<template>
  <QdCard
    class="qd-seg-photos"
    card-role="qd-panel-seg-photos"
    body="text"
    :title="t('qd.modal.photo')"
  >
    <template #sub>
      {{ t('qd.seg.photos.sub', { n: frames.length }) }}<template v-if="scopeText"> · {{ scopeText }}</template>
    </template>

    <div class="qd-carousel-stage">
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
      <p v-else class="qd-empty">{{ st.segmentModalDraft.pending ? t('qd.common.loading') : t('qd.carousel.empty') }}</p>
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
      <span v-if="frames.length" class="qd-carousel-state">
        {{ st.carousel.playing
          ? t('qd.carousel.playing', { i: st.carousel.seq, n: frames.length })
          : t('qd.carousel.frame', { i: st.carousel.seq, n: frames.length }) }}
      </span>
    </div>

    <div v-if="frames.length" class="qd-frames">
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
  </QdCard>
</template>

<style scoped>
/* ★ 覆盖全局那条 `.qd-modal .qd-carousel-stage { height: 210px }`：
   本卡片的舞台要**吃掉卡片剩余高度**（高度由弹框栅格决定），照片按 cover 裁剪，
   绝不会被压扁（frozen 的高度 + object-fit:cover 才是"不压扁"的保证）。 */
.qd-seg-photos .qd-carousel-stage {
  flex: 1 1 auto;
  height: auto;
  min-height: 60px;
}
</style>
