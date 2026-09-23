/**
 * 图表改造：把项目里**手写 SVG 的图表**逐个换成 ECharts 还原时，统一走这里登记进度。
 *
 * 这张清单同时是「还没改完」的待办表 —— 改完一个勾一个，验收脚本按它核对
 * （`local/backup/oneoff/_chart_inventory.py` 会重新扫描手写 SVG，剩下的会列出来）。
 */
export const CHART_MIGRATION = [
  // ---- 卡塔尔演示大屏（本轮重点）----
  { file: 'components/qatardemo/QdStakeChart.vue', chart: '桩号病害曲线（面积图）', type: 'line+area', done: false },
  { file: 'components/qatardemo/QdAnalysis.vue', chart: '成因雷达（6 轴，支持缺口）', type: 'polar-line', done: false },
  { file: 'components/qatardemo/QdAnalysis.vue', chart: '置信度条形图（6 条）', type: 'bar', done: false },
  { file: 'components/qatardemo/QdSegmentPanels.vue', chart: '历史病害 × 温度/降雨/交通量（同轴多序列）', type: 'line-multi', done: false },
  { file: 'components/qatardemo/QdSegmentPanels.vue', chart: '未来 3 年 PCI/PQI 衰减（4 情景）', type: 'line-multi', done: false },
  // ---- 卡塔尔业务页（阶段 7）----
  { file: 'components/globe/StakeChartCard.vue', chart: '桩号曲线（HUD）', type: 'line+area', done: false },
  { file: 'components/globe/EvolutionCard.vue', chart: '病害演化预测曲线', type: 'line-multi', done: false },
  { file: 'components/globe/SegmentTrendCard.vue', chart: '路段趋势（气候/交通）', type: 'line-multi', done: false },
  { file: 'components/globe/SliceDetailCard.vue', chart: '百米桩切片指标对比', type: 'bar', done: false },
  { file: 'components/CauseRadar.vue', chart: '成因雷达（业务页，必须保留"缺维度留缺口"语义）', type: 'custom+radar', done: true },
  { file: 'components/CauseConfidenceBars.vue', chart: '置信度条形图（虚线空框 / 条尾等级·分值 / 已排除同图）', type: 'bar', done: true },
  // ---- 其它业务页 ----
  { file: 'views/PatrolView.vue', chart: '巡查看板图表', type: 'mixed', done: false },
  { file: 'views/FacilityView.vue', chart: '设施统计图表', type: 'mixed', done: false },
]

export const pendingCharts = () => CHART_MIGRATION.filter((c) => !c.done)

export default CHART_MIGRATION
