<script setup>
/**
 * 「上色 / 统计口径」下拉（第三轮：Element Plus `el-select` 版）。
 *
 * ★ 为什么单独抽一个组件：本轮**两处**都用它，且必须是**同一份状态**
 *   （需求 §3「切换后：路网按该口径上色 + §2 底部条形图同步换口径」是本轮硬验收点）：
 *     · 顶栏工具行 —— `data-role="qd-color-by"`（保留第二轮锚点，验收脚本读它）；
 *     · 底部「路段 LCMS 评分」面板右上角 —— `data-role="qd-lcms-basis"`（§2 的「统计口径」）。
 *   两者都直接读写 `useQatarLayers.colorBasis`（模块级单例）⇒ 天然联动，不需要任何事件中转。
 *
 * ★ 样式（`<style>` 在 QatarDemoHud.vue 的全局块里，类名 `.qd-basis*`）：
 *   把 EP 的 `--el-*` 变量覆盖成本项目令牌（--qd-sfc / --qd-line / --qd-ink / --qd-accent），
 *   24px 高、圆角 9px，深浅两套主题都跟着走 —— **不出现 EP 默认蓝**。
 *   `:teleported="false"` 是关键：EP 的下拉面板默认 teleport 到 `<body>`，那样它就落在
 *   `.qd-root` 这个作用域之外，取不到本页的 `--qd-*` 令牌，也会跑到 `.qd-root`（z-index 4）
 *   的层叠上下文之外。留在组件内 ⇒ 令牌可取、层级归本页管（仍高于五区卡片 z-index 10）。
 *
 * 选项顺序与文案逐字对齐参考图 ③：病害数 / PCI / LCMS评分 / 综合评分 / 交通疏导。
 */
import { computed } from 'vue'

import { useQatarDemo } from './useQatarDemo'

const props = defineProps({
  /** 面板标签词条（顶栏「上色口径」/ 底部「统计口径」） */
  labelKey: { type: String, default: 'qd.ctrl.colorBy' },
})

const demo = useQatarDemo()
const { t } = demo

/** 5 个口径的固定顺序（= 参考图下拉顺序；`colorBasisKey` 句柄的取值集合） */
const BASIS_KEYS = ['defect_count', 'pci', 'lcms', 'score_final', 'traffic']

const basis = computed({
  get: () => demo.colorBasis.key,
  set: (value) => demo.setBasis(value),
})

const labelOf = (key) => t(`qd.color.${key}`)
</script>

<template>
  <span class="qd-basis">
    <span class="qd-basis-label">{{ t(props.labelKey) }}</span>
    <!-- `data-role` 由父组件透传（顶栏 qd-color-by / 底部 qd-lcms-basis），
         这里再挂一份当前口径，脚本可以直接读状态而不用展开下拉。 -->
    <el-select
      v-model="basis"
      class="qd-basis-select"
      size="small"
      :teleported="false"
      :fit-input-width="false"
      :data-basis="basis"
      :aria-label="t(props.labelKey)"
    >
      <el-option
        v-for="key in BASIS_KEYS"
        :key="key"
        :value="key"
        :label="labelOf(key)"
        :data-basis="key"
      />
    </el-select>
  </span>
</template>

<style scoped>
/* ==========================================================================
   把 Element Plus 的 `--el-*` 变量覆盖成**本项目的令牌**（需求 §3：样式必须贴合本系统）
   --------------------------------------------------------------------------
   · 覆盖点写在组件根 `.qd-basis` 上，靠 CSS 变量的**继承**传给 EP 内部所有节点；
     下拉面板因为 `:teleported="false"` 也在同一棵子树里，所以它同样吃这套变量
     （面板里的选中项、hover 底、边框全部跟着走）。
   · 一层 `:deep()` 只是为了穿过 scoped 属性选择器打到 EP 自己的类名上
     （.el-select__wrapper / .el-select-dropdown …都是 EP 渲染的，不带本组件的 data-v）。
   · 结果：24px 高、圆角 9px、深浅两套主题都正常，**不会出现 EP 默认蓝**
     （--el-color-primary 已被换成 --qd-accent）。
   ========================================================================== */
.qd-basis {
  --el-color-primary: var(--qd-accent);
  --el-color-primary-light-3: var(--qd-accent-2);
  --el-color-primary-light-5: var(--qd-accent-2);
  --el-color-primary-light-7: var(--qd-line);
  --el-color-primary-light-8: var(--qd-line);
  --el-color-primary-light-9: var(--qd-sfc-2);
  --el-color-primary-dark-2: var(--qd-accent);
  --el-text-color-primary: var(--qd-ink);
  --el-text-color-regular: var(--qd-ink);
  --el-text-color-secondary: var(--qd-sub);
  --el-text-color-placeholder: var(--qd-sub);
  --el-border-color: var(--qd-line);
  --el-border-color-light: var(--qd-line);
  --el-border-color-lighter: var(--qd-line);
  --el-border-color-hover: var(--qd-accent);
  --el-fill-color-blank: transparent;
  --el-fill-color-light: var(--qd-sfc-2);
  --el-bg-color: var(--qd-sfc);
  --el-bg-color-overlay: var(--qd-sfc-strong);
  /* 尺寸跟全屏统一控件令牌走（第六轮：24 → --qd-ctl-h，圆角 → --qd-ctl-r），
     这样它和旁边的 chips / 分段开关是同一高度、同一圆角，不会"矮一截、圆一档" */
  --el-component-size: var(--qd-ctl-h);
  --el-component-size-small: var(--qd-ctl-h);
  --el-border-radius-base: var(--qd-ctl-r);
  --el-font-size-base: 11.5px;

  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.qd-basis-label {
  font-size: 10px;
  line-height: 1;
  color: var(--qd-sub);
  white-space: nowrap;
}

/* 控件本体 = 与全屏其余控件同高同族（高度/圆角走 --qd-ctl-* 令牌）。
   EP 的边框其实是 inset box-shadow，所以这里覆盖 box-shadow 而不是 border。 */
/* 触发器宽度下限（第六轮修「上色口径看不全」）-----------------------------------------
   ★ 踩过的坑：原来 `:fit-input-width="true"` 会让 EP 把**面板的最小宽度内联**成触发器的实际宽度。
   而触发器在「地图控件」面板那一行里会被旁边的底图按钮挤扁 ⇒ 面板跟着窄到几十像素，
   每个选项被压成一行一个字（"病 / 病 / P / 综 / 交"那种竖排，用户实测截图）。
   两道保险：
     ① 模板改成 `:fit-input-width="false"`（不再内联 min-width，面板按内容自适应宽度）；
     ② 这里给触发器一个**宽度下限**，保证"病害数 / LCMS评分 / 综合评分"这类 4 字标签放得下。 */
.qd-basis :deep(.el-select) { min-width: 104px; }
.qd-basis :deep(.el-select__wrapper) {
  min-height: var(--qd-ctl-h);
  height: var(--qd-ctl-h);
  min-width: 104px;
  padding: 0 9px;
  border: none;
  border-radius: var(--qd-ctl-r);
  background: var(--qd-ctl-bg);
  box-shadow: 0 0 0 1px var(--qd-ctl-bd) inset, var(--qd-ctl-shadow);
  font-family: inherit;
  font-size: 11.5px;
  font-weight: 600;
  transition: box-shadow 0.16s ease;
}

/* hover / 聚焦：换成低饱和强调环（与 chips 的 hover 描边同色），不用 EP 默认蓝 */
.qd-basis :deep(.el-select__wrapper:hover),
.qd-basis :deep(.el-select__wrapper.is-focused) {
  box-shadow: 0 0 0 1px var(--qd-ctl-on-bd) inset, var(--qd-ctl-shadow);
}

.qd-basis :deep(.el-select__selected-item),
.qd-basis :deep(.el-select__placeholder) {
  color: var(--qd-ink);
  font-weight: 600;
}

.qd-basis :deep(.el-select__placeholder.is-transparent) {
  color: var(--qd-sub);
}

/* 下拉箭头：走语义色，且与文字同基线 */
.qd-basis :deep(.el-select__caret) {
  color: var(--qd-sub);
  font-size: 12px;
}

/* 下拉面板：与卡片同一套底/边/圆角；**宽度按内容自适应且有下限**，选项一律单行不换行。
   （EP 默认会把长标签折行 —— 宽度一窄就变成"一个字一行"，这就是用户截图里那种竖排。） */
.qd-basis :deep(.el-select-dropdown) {
  min-width: 148px;
  border: 1px solid var(--qd-ctl-bd);
  border-radius: var(--qd-ctl-r);
  background: var(--qd-sfc-strong);
  box-shadow: var(--shadow-md);
}

.qd-basis :deep(.el-select-dropdown__list) {
  padding: 4px;
}

.qd-basis :deep(.el-select-dropdown__item) {
  height: 26px;
  padding: 0 10px;
  border-radius: var(--qd-ctl-r-sm);
  font-family: inherit;
  font-size: 11.5px;
  line-height: 26px;
  color: var(--qd-ink);
  white-space: nowrap;        /* ★ 不换行：宁可面板宽一点，也不要把标签压成竖排字 */
  overflow: hidden;
  text-overflow: ellipsis;
}

.qd-basis :deep(.el-select__selected-item) {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.qd-basis :deep(.el-select-dropdown__item.is-hovering) {
  background: var(--qd-sfc-2);
}

.qd-basis :deep(.el-select-dropdown__item.is-selected) {
  background: var(--qd-ctl-on-bg);
  color: var(--qd-accent);
  font-weight: 600;
}
</style>
