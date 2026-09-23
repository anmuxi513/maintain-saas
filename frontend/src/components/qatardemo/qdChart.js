/**
 * 卡塔尔演示大屏的手写 SVG 图表几何工具（零依赖，纯函数）。
 *
 * 为什么手写而不是引图表库：项目要求「不引入任何新依赖」，且这些图都只是**折线/面积/多边形**，
 * 用 SVG path 字符串直接算比配一个图表库更可控（样式跟 HUD 卡片同一套 CSS 变量）。
 *
 * 口径：所有函数只做几何换算，**不改动任何数值**（不做平滑、不插值补点、不裁剪异常值）。
 */

/** 把一组值线性映射到 [lo, hi] 像素区间（max === min 时全部落在中线） */
export const makeScale = (values, lo, hi) => {
  const nums = (values || []).map(Number).filter((v) => Number.isFinite(v))
  const min = nums.length ? Math.min(...nums) : 0
  const max = nums.length ? Math.max(...nums) : 1

  return (value) => {
    const v = Number(value)

    if (!Number.isFinite(v)) return hi

    if (max - min < 1e-9) return (lo + hi) / 2

    return hi - ((v - min) / (max - min)) * (hi - lo)
  }
}

/** 每条序列**各自**归一化到 [lo,hi]（多量纲序列共用一张图时的常规做法，只影响画线高度） */
export const makeOwnScale = (values, lo, hi) => {
  const nums = (values || []).map(Number).filter((v) => Number.isFinite(v))
  const max = nums.length ? Math.max(...nums) : 1
  const min = nums.length ? Math.min(...nums) : 0

  return (value) => {
    const v = Number(value)

    if (!Number.isFinite(v)) return hi

    if (max - min < 1e-9) return (lo + hi) / 2

    return hi - ((v - min) / (max - min)) * (hi - lo)
  }
}

/** x 坐标：i 从 0..n-1 均分 [left, right] */
export const xAt = (index, count, left, right) => {
  if (count <= 1) return (left + right) / 2

  return left + ((right - left) * index) / (count - 1)
}

/** 折线 path（不做平滑，缺值处断开） */
export const linePath = (values, { left, right, top, bottom }) => {
  const list = values || []
  const scale = makeScale(list, top, bottom)
  let path = ''
  let open = false

  list.forEach((value, index) => {
    if (!Number.isFinite(Number(value))) {
      open = false

      return
    }

    const x = xAt(index, list.length, left, right)
    const y = scale(value)

    path += `${open ? 'L' : 'M'}${x.toFixed(2)} ${y.toFixed(2)} `
    open = true
  })

  return path.trim()
}

/** 面积 path（首尾落到基线，缺值处断开成多段） */
export const areaPath = (values, { left, right, top, bottom }) => {
  const list = values || []
  const scale = makeScale(list, top, bottom)
  const segments = []
  let current = []

  list.forEach((value, index) => {
    if (!Number.isFinite(Number(value))) {
      if (current.length) segments.push(current)

      current = []

      return
    }

    current.push([xAt(index, list.length, left, right), scale(value)])
  })

  if (current.length) segments.push(current)

  return segments
    .map((points) => {
      const head = points.map(([x, y], i) => `${i === 0 ? 'M' : 'L'}${x.toFixed(2)} ${y.toFixed(2)}`).join(' ')
      const last = points[points.length - 1]
      const first = points[0]

      return `${head} L${last[0].toFixed(2)} ${bottom} L${first[0].toFixed(2)} ${bottom} Z`
    })
    .join(' ')
}

/** 雷达图：6 轴（或任意 n 轴）多边形顶点。值域按 [0, max] 映射（默认 1） */
export const radarPoints = (values, { cx, cy, radius, max = 1 }) => {
  const list = (values || []).map(Number)
  const n = list.length || 1

  return list.map((value, index) => {
    const angle = -Math.PI / 2 + (index * 2 * Math.PI) / n
    const ratio = Math.max(0, Math.min(1, Number(value) / (max || 1)))

    return {
      axisAngle: angle,
      value: ratio,
      x: cx + Math.cos(angle) * radius * ratio,
      y: cy + Math.sin(angle) * radius * ratio,
      ax: cx + Math.cos(angle) * radius,
      ay: cy + Math.sin(angle) * radius,
      labelX: cx + Math.cos(angle) * (radius + 16),
      labelY: cy + Math.sin(angle) * (radius + 12),
    }
  })
}

export const toPolygon = (points) => (points || []).map((p) => `${p.x.toFixed(2)},${p.y.toFixed(2)}`).join(' ')

/** 数值显示：整数不带小数点，小数最多 2 位（不做单位/千分位处理，避免与后端口径混淆） */
export const fmtNum = (value, digits = 2) => {
  const num = Number(value)

  if (!Number.isFinite(num)) return '—'

  return Number.isInteger(num) ? String(num) : num.toFixed(digits)
}

/** 「2025-11-13 20:39:04+00:00」→「2025-11-13 20:39」（纯字符串截取，不走 toLocale，避免语言相关输出） */
export const fmtTime = (value) => {
  const text = String(value || '')

  if (text.length < 16) return text

  return `${text.slice(0, 10)} ${text.slice(11, 16)}`
}
