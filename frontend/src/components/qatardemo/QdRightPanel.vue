<script setup>
/**
 * 右栏：病害级 5 个模块 + 路段级 3 个模块，共 8 张卡（数据/计数来自 useQatarDemo，
 * 验收脚本读 `window.__qatarDemo.panels`，与这里的 DOM 结构无关）。
 *
 * ★ 第六轮：**删掉两条"纯分区标题条"**（「病害级分析」/「路段级分析」）。
 *   用户原话："大屏的右侧有这种标题但是没内容的，这些都不需要全部删除。"
 *   现状复盘：这两条 `<header class="qd-panel-title">` 只提供分区标题 + 一行副标题，
 *   本身没有任何内容；其中「病害级分析」还被**渲染了两遍**
 *   （`QatarDemoHud.vue` 里一份 + 本组件里一份）⇒ 右栏顶部出现两条光秃秃的标题。
 *   现在标题条全部去掉，右栏只剩"真正有内容的卡片"：
 *     QdAnalysis（成因雷达 / 置信度 / 1 年演化 …）
 *     QdSegmentPanels（历史病害×气候交通 / PCI·PQI 衰减 / …）
 *   信息层级改由**卡片自己的卡头**承担（QdCard 的标题 + ＋／－ 折叠），
 *   与左栏、底部面板完全同一套语言 —— 这也是用户"整个页面尽量都一致"的要求。
 */
import QdAnalysis from './QdAnalysis.vue'
import QdSegmentPanels from './QdSegmentPanels.vue'
</script>

<template>
  <div class="qd-right-inner">
    <QdAnalysis />
    <QdSegmentPanels />
  </div>
</template>
