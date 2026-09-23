<script setup>
/**
 * 居中弹框（`data-role="qd-modal"`）：病害详情。
 *
 * 左：病害字段 + **真实 COS 实拍图**（`/qa/defect-detail.defect.image_url`，验收要求
 * `<img>` 的 naturalWidth > 0）；右：该病害的成因分析 5 个模块（与右栏同一份数据，`compact`）。
 *
 * 定位（验收硬要求）：**居中** —— 背板 flex 居中，弹框根节点自己就是 `qd-modal`，
 * 验收脚本读它的 boundingRect 中心与视口中心比较（偏差 < 15%）。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import { fmtTime } from './qdChart'
import QdAnalysis from './QdAnalysis.vue'
import { useQatarDemo } from './useQatarDemo'

const demo = useQatarDemo()
const { t, st } = demo

/** 图片加载失败只在本地标记（不改任何数据；验收断言用的是 naturalWidth，故失败即失败） */
const imageFailed = ref(false)

watch(() => st.defectDetail?.defect?.image_url, () => {
  imageFailed.value = false
})

const defect = computed(() => st.defectDetail?.defect || null)
const roadName = computed(() => {
  const code = defect.value?.segment_code || ''
  const hit = demo.segments.value.find((s) => s.segment_code === code)

  return hit?.road_name || defect.value?.road_name || ''
})

const onEsc = (event) => {
  if (event.key === 'Escape') {
    // 第六轮：`el-image` 预览层开着时，Esc 先关预览（否则弹框会被一起关掉）
    if (document.querySelector('.el-image-viewer__wrapper')) return

    demo.closeModal()
  }
}

onMounted(() => window.addEventListener('keydown', onEsc))
onBeforeUnmount(() => window.removeEventListener('keydown', onEsc))
</script>

<template>
  <div class="qd-backdrop" @click.self="demo.closeModal()">
    <div class="qd-modal qd-modal-disease" data-role="qd-modal">
      <header class="qd-modal-head">
        <div>
          <h2>{{ t('qd.modal.disease.title') }}</h2>
          <p class="qd-modal-sub">
            {{ defect?.disease_name || t('qd.common.na') }}
            <template v-if="defect?.stake"> · {{ defect.stake }}</template>
          </p>
        </div>
        <button type="button" class="qd-icon-btn" :aria-label="t('qd.modal.close')" @click="demo.closeModal()">✕</button>
      </header>

      <div class="qd-modal-body">
        <div class="qd-modal-left">
          <figure class="qd-photo">
            <!-- ★ 第六轮：改用 Element Plus 的 `el-image`（按需自动注册，无需手动 import）——
                 点击图片即打开 EP 的图片预览层（可缩放/旋转/下载、Esc 关闭）。
                 `preview-teleported` 必须开：弹框自己有 transform + 裁剪，不 teleport 的话
                 预览层会被压在弹框里（且 z-index 被 .qd-backdrop=60 限制）。
                 失败态走 `#error` 插槽；`imageFailed` 仍保留给下方 figcaption 的文案用。
                 ⚠️ 若旧脚本用 `[data-role="qd-defect-image"]` 直接读 `naturalWidth`，
                 现在要改读 `[data-role="qd-defect-image"] .el-image__inner`（或 `.qd-photo img`）。 -->
            <el-image
              v-if="defect?.image_url"
              class="qd-photo-img"
              :src="defect.image_url"
              :alt="`${defect?.disease_name || ''} ${t('qd.modal.photo')}`"
              :preview-src-list="[defect.image_url]"
              :initial-index="0"
              :preview-teleported="true"
              :hide-on-click-modal="true"
              fit="cover"
              data-role="qd-defect-image"
              @error="imageFailed = true"
            >
              <template #error>
                <span class="qd-photo-fallback">{{ t('qd.modal.photoFailed') }}</span>
              </template>
            </el-image>
            <figcaption v-if="!defect?.image_url || imageFailed" class="qd-empty">
              {{ imageFailed ? t('qd.modal.photoFailed') : t('qd.common.na') }}
            </figcaption>
          </figure>

          <dl class="qd-fields">
            <div><dt>{{ t('qd.field.risk') }}</dt><dd class="mono">{{ defect?.risk_id || t('qd.common.na') }}</dd></div>
            <div><dt>{{ t('qd.field.road') }}</dt><dd>{{ roadName || t('qd.common.na') }}</dd></div>
            <div><dt>{{ t('qd.field.segment') }}</dt><dd class="mono">{{ defect?.segment_code || t('qd.common.na') }}</dd></div>
            <div><dt>{{ t('qd.field.stake') }}</dt><dd>{{ defect?.stake || t('qd.common.na') }}</dd></div>
            <div><dt>{{ t('qd.field.type') }}</dt><dd>{{ defect?.disease_name || t('qd.common.na') }}</dd></div>
            <div><dt>{{ t('qd.field.severity') }}</dt><dd>{{ defect?.severity_name || t('qd.common.na') }}</dd></div>
            <div><dt>{{ t('qd.field.status') }}</dt><dd>{{ defect?.status_name || t('qd.common.na') }}</dd></div>
            <div><dt>{{ t('qd.field.time') }}</dt><dd class="mono">{{ fmtTime(defect?.risk_time) || t('qd.common.na') }}</dd></div>
            <div><dt>{{ t('qd.field.geo') }}</dt><dd class="mono">{{ defect?.latitude ?? '—' }}, {{ defect?.longitude ?? '—' }}</dd></div>
            <div><dt>{{ t('qd.field.dispose') }}</dt><dd>{{ defect?.dispose_type || t('qd.common.na') }}</dd></div>
          </dl>
        </div>

        <div class="qd-modal-right">
          <QdAnalysis compact />
        </div>
      </div>
    </div>
  </div>
</template>
