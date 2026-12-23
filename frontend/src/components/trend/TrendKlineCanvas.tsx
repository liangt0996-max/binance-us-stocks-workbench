import { useEffect, useMemo, useRef, useState } from 'react'
import {
  calcBOLL,
  calcEMA,
  calcKDJ,
  calcMACD,
  calcRSI,
  calcSMA,
  calcSuperTrend,
  calcVWAP,
  type OhlcvBar,
  type TradePlan,
  type TrendStructure,
} from '@/lib/trendEngine'
import type { PineEvalResult } from '@/lib/pineEngine'
import { placePriceTags } from '@/lib/chartLevelLayout'
import {
  DRAWING_TOOL_META,
  channelBoundary,
  clipLine,
  createDrawingPoint,
  regressionBand,
  resolvePointIndex,
  type ChartDrawing,
  type DrawingPoint,
  type DrawingTool,
  type PlotBox,
} from '@/lib/chartDrawingModel'

export type { ChartDrawing, DrawingPoint, DrawingTool }

export interface IndicatorToggles {
  structure: boolean
  tradePlan: boolean
  ma: boolean
  ema: boolean
  boll: boolean
  vwap: boolean
  supertrend: boolean
  vol: boolean
  macd: boolean
  rsi: boolean
  kdj: boolean
}

export interface IndicatorParams {
  ma: [number, number, number, number]
  ema: [number, number, number]
  boll: { period: number; mult: number }
  supertrend: { period: number; mult: number }
  volMa: number
  macd: { fast: number; slow: number; signal: number }
  rsi: number
  kdj: number
}

export const DEFAULT_INDICATOR_PARAMS: IndicatorParams = {
  ma: [5, 10, 20, 60],
  ema: [12, 26, 50],
  boll: { period: 20, mult: 2 },
  supertrend: { period: 10, mult: 3 },
  volMa: 5,
  macd: { fast: 12, slow: 26, signal: 9 },
  rsi: 14,
  kdj: 9,
}

interface TrendKlineCanvasProps {
  bars: OhlcvBar[]
  interval: string
  structure: TrendStructure
  activePlan: TradePlan | null
  indicators: IndicatorToggles
  indicatorParams?: IndicatorParams
  pineResults: PineEvalResult[]
  drawingTool: DrawingTool
  drawings: ChartDrawing[]
  onAddDrawing: (d: ChartDrawing) => void
  onDeleteDrawing?: (id: string) => void
  selectedDrawingId?: string | null
  onSelectDrawing?: (id: string | null) => void
  onFinishDrawingTool?: () => void
  onNeedEarlierHistory?: () => void
  liveTickPrice?: number | null
  strategyMarkers?: Array<{
    index: number
    time?: number
    price: number
    side: 'buy' | 'sell'
    label: string
    pnl_pct?: number
    note?: string
  }>
}

function fmtPrice(v: number): string {
  if (!Number.isFinite(v)) return '--'
  if (Math.abs(v) >= 1000) return v.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  if (Math.abs(v) >= 1) return v.toFixed(2)
  return v.toFixed(4)
}

function fmtTimeLabel(unixSec: number, interval: string): string {
  const d = new Date(unixSec * 1000)
  const mm = String(d.getMonth() + 1).padStart(2, '0')
  const dd = String(d.getDate()).padStart(2, '0')
  const hh = String(d.getHours()).padStart(2, '0')
  const mi = String(d.getMinutes()).padStart(2, '0')
  if (interval === '1d' || interval === '1w') return `${d.getFullYear()}/${mm}/${dd}`
  return `${mm}/${dd} ${hh}:${mi}`
}

const FIB_LEVELS = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1]

export function TrendKlineCanvas({
  bars,
  interval,
  structure,
  activePlan,
  indicators,
  indicatorParams,
  pineResults,
  drawingTool,
  drawings,
  onAddDrawing,
  onDeleteDrawing,
  selectedDrawingId: externalSelectedId,
  onSelectDrawing,
  onFinishDrawingTool,
  onNeedEarlierHistory,
  liveTickPrice,
  strategyMarkers,
}: TrendKlineCanvasProps) {
  const params = indicatorParams ?? DEFAULT_INDICATOR_PARAMS
  const [internalSelectedId, setInternalSelectedId] = useState<string | null>(null)
  const selectedDrawingId = externalSelectedId !== undefined ? externalSelectedId : internalSelectedId
  const setSelectedId = (id: string | null) => {
    if (onSelectDrawing) onSelectDrawing(id)
    else setInternalSelectedId(id)
  }
  const containerRef = useRef<HTMLDivElement | null>(null)
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const [size, setSize] = useState({ width: 960, height: 620 })

  // Viewport: [viewStart, viewEnd] bar indices (float/int)
  const [view, setView] = useState<{ start: number; count: number }>({ start: 0, count: 110 })
  const [hover, setHover] = useState<{ x: number; y: number; index: number } | null>(null)
  const [draftPoints, setDraftPoints] = useState<DrawingPoint[]>([])
  const dragRef = useRef<{ dragging: boolean; startX: number; origStart: number }>({
    dragging: false,
    startX: 0,
    origStart: 0,
  })

  // Preserve viewport when earlier bars are prepended; reset on symbol/timeframe switch
  const prevLenRef = useRef(0)
  const prevFirstTimeRef = useRef<number | null>(null)
  const earlierTriggerRef = useRef(0)
  useEffect(() => {
    if (bars.length === 0) return
    const firstTime = bars[0].time
    const prevFirst = prevFirstTimeRef.current
    const prevLen = prevLenRef.current
    const added = bars.length - prevLen
    if (prevFirst !== null && firstTime < prevFirst && added > 0) {
      setView(v => ({ start: Math.max(0, v.start + added), count: v.count }))
    } else if (Math.abs(added) > 5 || prevLen === 0) {
      const count = Math.min(bars.length, 115)
      setView({ start: Math.max(0, bars.length - count), count })
    } else if (view.start + view.count > bars.length) {
      setView(v => ({ ...v, start: Math.max(0, bars.length - v.count) }))
    }
    prevLenRef.current = bars.length
    prevFirstTimeRef.current = firstTime
  }, [bars.length, bars[0]?.time])

  // Clear draft when tool changes or Esc pressed
  // Clear draft on tool switch
  useEffect(() => {
    setDraftPoints([])
  }, [drawingTool])

  // Keyboard Delete / Backspace removes currently selected drawing
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null
      if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.tagName === 'SELECT')) return
      if ((e.key === 'Delete' || e.key === 'Backspace') && selectedDrawingId && onDeleteDrawing) {
        e.preventDefault()
        onDeleteDrawing(selectedDrawingId)
        setSelectedId(null)
      }
      if (e.key === 'Escape' && selectedDrawingId && drawingTool === 'pointer') {
        setSelectedId(null)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [selectedDrawingId, onDeleteDrawing, drawingTool])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setDraftPoints([])
        onFinishDrawingTool?.()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onFinishDrawingTool])

  // ResizeObserver
  useEffect(() => {
    const el = containerRef.current
    if (!el) return
    const ro = new ResizeObserver(entries => {
      const rect = entries[0]?.contentRect
      if (rect && rect.width > 100 && rect.height > 100) {
        setSize({ width: Math.floor(rect.width), height: Math.floor(rect.height) })
      }
    })
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  // Precompute indicators
  const computed = useMemo(() => {
    const closes = bars.map(b => b.close)
    const vols = bars.map(b => b.volume)
    const safeInt = (n: number, fb: number, lo = 2, hi = 300) =>
      Number.isFinite(n) ? Math.min(hi, Math.max(lo, Math.round(n))) : fb
    const safeMult = (n: number, fb: number, lo = 0.2, hi = 10) =>
      Number.isFinite(n) ? Math.min(hi, Math.max(lo, n)) : fb
    return {
      ma5: indicators.ma ? calcSMA(closes, safeInt(params.ma[0], 5)) : null,
      ma10: indicators.ma ? calcSMA(closes, safeInt(params.ma[1], 10)) : null,
      ma20: indicators.ma ? calcSMA(closes, safeInt(params.ma[2], 20)) : null,
      ma60: indicators.ma ? calcSMA(closes, safeInt(params.ma[3], 60)) : null,
      ema12: indicators.ema ? calcEMA(closes, safeInt(params.ema[0], 12)) : null,
      ema26: indicators.ema ? calcEMA(closes, safeInt(params.ema[1], 26)) : null,
      ema50: indicators.ema ? calcEMA(closes, safeInt(params.ema[2], 50)) : null,
      boll: indicators.boll ? calcBOLL(closes, safeInt(params.boll.period, 20), safeMult(params.boll.mult, 2)) : null,
      vwap: indicators.vwap ? calcVWAP(bars) : null,
      supertrend: indicators.supertrend ? calcSuperTrend(bars, safeInt(params.supertrend.period, 10), safeMult(params.supertrend.mult, 3)) : null,
      volMa5: indicators.vol ? calcSMA(vols, safeInt(params.volMa, 5)) : null,
      macd: indicators.macd
        ? calcMACD(closes, safeInt(params.macd.fast, 12), safeInt(params.macd.slow, 26), safeInt(params.macd.signal, 9))
        : null,
      rsi: indicators.rsi ? calcRSI(closes, safeInt(params.rsi, 14)) : null,
      kdj: indicators.kdj ? calcKDJ(bars, safeInt(params.kdj, 9)) : null,
    }
  }, [bars, indicators, params, liveTickPrice])

  const pineOverlays = useMemo(() => pineResults.filter(p => p.overlay && !p.error), [pineResults])
  const pineSubPanes = useMemo(() => pineResults.filter(p => !p.overlay && !p.error), [pineResults])

  // Pane geometry calculation
  const layout = useMemo(() => {
    const padLeft = 10
    const padRight = activePlan && indicators.tradePlan ? 118 : 74
    const padTop = 26
    const padBottom = 26
    const plotW = Math.max(120, size.width - padLeft - padRight)
    const usableH = Math.max(220, size.height - padTop - padBottom)

    const subDefs: Array<{ key: string; label: string; weight: number; pine?: PineEvalResult }> = []
    if (indicators.vol) subDefs.push({ key: 'vol', label: `成交量 (MA${Math.round(params.volMa)})`, weight: 0.16 })
    if (indicators.macd) subDefs.push({ key: 'macd', label: `MACD(${params.macd.fast},${params.macd.slow},${params.macd.signal})`, weight: 0.2 })
    if (indicators.rsi) subDefs.push({ key: 'rsi', label: `RSI(${params.rsi})`, weight: 0.18 })
    if (indicators.kdj) subDefs.push({ key: 'kdj', label: `KDJ(${params.kdj},3,3)`, weight: 0.18 })
    const hasRichPineSub = pineSubPanes.some(
      p =>
        (p.candles?.length ?? 0) > 0 ||
        (p.fills?.length ?? 0) > 0 ||
        (p.labels?.length ?? 0) > 0 ||
        (p.lines?.length ?? 0) > 0,
    )
    pineSubPanes.forEach(p => {
      const isRich =
        (p.candles?.length ?? 0) > 0 ||
        (p.fills?.length ?? 0) > 0 ||
        (p.labels?.length ?? 0) > 0 ||
        (p.lines?.length ?? 0) > 0
      subDefs.push({ key: `pine-${p.scriptId}`, label: p.title, weight: isRich ? 0.34 : 0.22, pine: p })
    })

    const totalSubWeight = Math.min(hasRichPineSub ? 0.56 : 0.48, subDefs.reduce((a, s) => a + s.weight, 0))
    const gap = 8
    const totalGaps = subDefs.length * gap
    const mainH = Math.max(180, (usableH - totalGaps) * (1 - totalSubWeight))
    const mainRect = { x: padLeft, y: padTop, w: plotW, h: mainH }

    let curY = padTop + mainH + gap
    const subRects = subDefs.map(s => {
      const share = totalSubWeight > 0 ? s.weight / subDefs.reduce((a, x) => a + x.weight, 0) : 0
      const h = Math.max(58, (usableH - totalGaps - mainH) * share)
      const rect = { ...s, x: padLeft, y: curY, w: plotW, h }
      curY += h + gap
      return rect
    })

    return { padLeft, padRight, padTop, padBottom, plotW, mainRect, subRects }
  }, [size, indicators, params, pineSubPanes, activePlan])

  // Visible slice & main Y-scale
  const scaleInfo = useMemo(() => {
    const start = Math.max(0, Math.min(Math.floor(view.start), Math.max(0, bars.length - 10)))
    const count = Math.max(20, Math.min(Math.floor(view.count), Math.max(20, bars.length)))
    const end = Math.min(bars.length - 1, start + count - 1)
    const slice = bars.slice(start, end + 1)

    let minP = Infinity
    let maxP = -Infinity
    for (const b of slice) {
      if (b.low < minP) minP = b.low
      if (b.high > maxP) maxP = b.high
    }
    if (indicators.tradePlan && activePlan) {
      minP = Math.min(minP, activePlan.stopLoss, activePlan.tp2, activePlan.entryLow)
      maxP = Math.max(maxP, activePlan.stopLoss, activePlan.tp2, activePlan.entryHigh)
    }
    for (const pine of pineOverlays) {
      if (pine.boxes) {
        for (const bx of pine.boxes) {
          if (bx.x2 >= start && bx.x1 <= end) {
            if (Number.isFinite(bx.top)) maxP = Math.max(maxP, bx.top)
            if (Number.isFinite(bx.bottom)) minP = Math.min(minP, bx.bottom)
          }
        }
      }
    }
    if (!Number.isFinite(minP) || !Number.isFinite(maxP) || minP === maxP) {
      minP = 0
      maxP = 100
    }
    const pad = (maxP - minP) * 0.08
    minP -= pad
    maxP += pad

    const stepX = layout.mainRect.w / Math.max(count + 4, 1) // 4 bars right breathing room
    const indexToX = (idx: number) => layout.mainRect.x + (idx - start + 0.5) * stepX
    const xToIndex = (x: number) => Math.round((x - layout.mainRect.x) / stepX + start - 0.5)
    const priceToY = (p: number) =>
      layout.mainRect.y + ((maxP - p) / Math.max(maxP - minP, 1e-9)) * layout.mainRect.h
    const yToPrice = (y: number) =>
      maxP - ((y - layout.mainRect.y) / Math.max(layout.mainRect.h, 1)) * (maxP - minP)

    return { start, end, count, minP, maxP, stepX, indexToX, xToIndex, priceToY, yToPrice }
  }, [bars, view, layout, indicators.tradePlan, activePlan, pineOverlays])

  // Render Canvas
  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return

    const dpr = window.devicePixelRatio || 1
    canvas.width = Math.floor(size.width * dpr)
    canvas.height = Math.floor(size.height * dpr)
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)

    const isDark = document.documentElement.classList.contains('dark')
    const bg = isDark ? '#060709' : '#FFFFFF'
    const gridCol = isDark ? 'rgba(255,255,255,0.055)' : 'rgba(0,0,0,0.06)'
    const borderCol = isDark ? 'rgba(255,255,255,0.09)' : 'rgba(0,0,0,0.1)'
    const textMuted = isDark ? '#7A828E' : '#6B7280'
    const textMain = isDark ? '#E5E7EB' : '#111827'
    const bullCol = '#00C27A'
    const bearCol = '#F6465D'

    ctx.fillStyle = bg
    ctx.fillRect(0, 0, size.width, size.height)

    if (bars.length === 0) {
      ctx.fillStyle = textMuted
      ctx.font = '13px Inter, sans-serif'
      ctx.textAlign = 'center'
      ctx.fillText('暂无 K 线数据', size.width / 2, size.height / 2)
      return
    }

    const { mainRect, subRects } = layout
    const { start, end, minP, maxP, stepX, indexToX, priceToY } = scaleInfo

    // Helper: draw line series in main pane
    const drawMainLine = (arr: Array<number | null> | null, color: string, lw = 1.2) => {
      if (!arr) return
      ctx.save()
      ctx.beginPath()
      ctx.rect(mainRect.x, mainRect.y, mainRect.w, mainRect.h)
      ctx.clip()
      ctx.strokeStyle = color
      ctx.lineWidth = lw
      let started = false
      for (let i = start; i <= end; i++) {
        const v = arr[i]
        if (v == null) {
          started = false
          continue
        }
        const x = indexToX(i)
        const y = priceToY(v)
        if (!started) {
          ctx.beginPath()
          ctx.moveTo(x, y)
          started = true
        } else {
          ctx.lineTo(x, y)
        }
      }
      if (started) ctx.stroke()
      ctx.restore()
    }

    // 1. Main Grid & Price Axis
    ctx.strokeStyle = gridCol
    ctx.lineWidth = 1
    const ySteps = 5
    ctx.font = '10.5px "JetBrains Mono", monospace'
    ctx.fillStyle = textMuted
    ctx.textAlign = 'left'
    for (let s = 0; s <= ySteps; s++) {
      const p = minP + ((maxP - minP) * s) / ySteps
      const y = Math.round(priceToY(p)) + 0.5
      ctx.beginPath()
      ctx.moveTo(mainRect.x, y)
      ctx.lineTo(mainRect.x + mainRect.w, y)
      ctx.stroke()
      ctx.fillText(fmtPrice(p), mainRect.x + mainRect.w + 6, y + 3)
    }

    // Vertical time grid
    const timeTickStep = Math.max(1, Math.floor((end - start) / 6))
    for (let i = start; i <= end; i += timeTickStep) {
      const x = Math.round(indexToX(i)) + 0.5
      ctx.strokeStyle = gridCol
      ctx.beginPath()
      ctx.moveTo(x, mainRect.y)
      ctx.lineTo(x, size.height - layout.padBottom)
      ctx.stroke()
      ctx.fillStyle = textMuted
      ctx.textAlign = 'center'
      ctx.fillText(fmtTimeLabel(bars[i].time, interval), x, size.height - 9)
    }

    // 2. Central Hubs (中枢矩形框)
    if (indicators.structure && structure.hubs.length > 0) {
      ctx.save()
      ctx.beginPath()
      ctx.rect(mainRect.x, mainRect.y, mainRect.w, mainRect.h)
      ctx.clip()
      // Dual-layer: Segment Hubs (线段中枢, amber dashed) underneath Stroke Hubs (笔中枢, cyan)
      if (structure.segmentHubs && structure.segmentHubs.length > 0) {
        ctx.save()
        ctx.setLineDash([5, 3])
        for (const sh of structure.segmentHubs) {
          if (sh.endIndex < start || sh.startIndex > end) continue
          const x1 = indexToX(Math.max(sh.startIndex, start))
          const x2 = indexToX(Math.min(sh.endIndex, end))
          const y1 = priceToY(sh.zg)
          const y2 = priceToY(sh.zd)
          ctx.fillStyle = isDark ? 'rgba(245, 166, 35, 0.06)' : 'rgba(217, 119, 6, 0.08)'
          ctx.strokeStyle = isDark ? 'rgba(245, 166, 35, 0.48)' : 'rgba(217, 119, 6, 0.55)'
          ctx.lineWidth = 1.1
          ctx.fillRect(x1, y1, Math.max(4, x2 - x1), Math.max(2, y2 - y1))
          ctx.strokeRect(x1, y1, Math.max(4, x2 - x1), Math.max(2, y2 - y1))
        }
        ctx.restore()
      }

      for (const hub of structure.hubs) {
        if (hub.endIndex < start || hub.startIndex > end) continue
        const x1 = indexToX(Math.max(hub.startIndex, start))
        const x2 = indexToX(Math.min(hub.endIndex, end))
        const y1 = priceToY(hub.zg)
        const y2 = priceToY(hub.zd)
        ctx.fillStyle = isDark ? 'rgba(56, 189, 248, 0.085)' : 'rgba(59, 130, 246, 0.09)'
        ctx.strokeStyle = isDark ? 'rgba(56, 189, 248, 0.52)' : 'rgba(37, 99, 235, 0.55)'
        ctx.lineWidth = 1
        ctx.fillRect(x1, y1, Math.max(4, x2 - x1), Math.max(2, y2 - y1))
        ctx.strokeRect(x1, y1, Math.max(4, x2 - x1), Math.max(2, y2 - y1))

        ctx.fillStyle = isDark ? '#7DD3FC' : '#1D4ED8'
        ctx.font = '10px "JetBrains Mono", monospace'
        ctx.textAlign = 'left'
        ctx.fillText(`中枢上沿 ${fmtPrice(hub.zg)}`, x1 + 4, y1 + 11)
        ctx.fillText(`中枢下沿 ${fmtPrice(hub.zd)}`, x1 + 4, y2 - 4)
      }

      // Breakout Anchored VWAP line (anchored strictly from prior-hub breakout bar)
      if (structure.breakout && structure.breakout.vwapSeries.length > 0) {
        const av = structure.breakout.vwapSeries
        ctx.save()
        ctx.strokeStyle = '#FBBF24'
        ctx.lineWidth = 1.6
        ctx.setLineDash([4, 2])
        ctx.beginPath()
        let started = false
        let lastVx = 0
        let lastVy = 0
        for (let i = Math.max(start, structure.breakout.breakoutIndex); i <= end; i++) {
          const val = av[i]
          if (val == null) continue
          const vx = indexToX(i)
          const vy = priceToY(val)
          if (!started) {
            ctx.moveTo(vx, vy)
            started = true
          } else {
            ctx.lineTo(vx, vy)
          }
          lastVx = vx
          lastVy = vy
        }
        ctx.stroke()
        ctx.setLineDash([])
        if (started) {
          ctx.fillStyle = '#FBBF24'
          ctx.font = 'bold 9.5px "JetBrains Mono", monospace'
          ctx.textAlign = 'right'
          ctx.fillText('锚定VWAP', Math.min(mainRect.x + mainRect.w - 4, lastVx), lastVy - 5)
        }
        ctx.restore()
      }
      ctx.restore()
    }

    // Decoupled live tick price guide line (updates independently of closed K-lines)
    if (typeof liveTickPrice === 'number' && Number.isFinite(liveTickPrice) && liveTickPrice > 0) {
      const ly = priceToY(liveTickPrice)
      if (ly >= mainRect.y && ly <= mainRect.y + mainRect.h) {
        ctx.save()
        ctx.setLineDash([2, 3])
        ctx.strokeStyle = 'rgba(251, 191, 36, 0.7)'
        ctx.lineWidth = 1
        ctx.beginPath()
        ctx.moveTo(mainRect.x, ly)
        ctx.lineTo(mainRect.x + mainRect.w, ly)
        ctx.stroke()
        ctx.setLineDash([])
        if (!(indicators.tradePlan && activePlan)) {
          const ph = 16
          const py = Math.max(mainRect.y, Math.min(mainRect.y + mainRect.h - ph, ly - ph / 2))
          ctx.fillStyle = '#D97706'
          ctx.beginPath()
          ctx.roundRect(mainRect.x + mainRect.w + 3, py, Math.min(layout.padRight - 6, 74), ph, 3)
          ctx.fill()
          ctx.fillStyle = '#FFFFFF'
          ctx.font = 'bold 9.5px "JetBrains Mono", monospace'
          ctx.textAlign = 'left'
          ctx.textBaseline = 'middle'
          ctx.fillText(fmtPrice(liveTickPrice), mainRect.x + mainRect.w + 7, py + ph / 2)
          ctx.textBaseline = 'alphabetic'
        }
        ctx.restore()
      }
    }

    // 3. BOLL fill & lines
    if (computed.boll) {
      drawMainLine(computed.boll.upper, 'rgba(167, 139, 250, 0.7)', 1)
      drawMainLine(computed.boll.mid, 'rgba(245, 166, 35, 0.85)', 1.1)
      drawMainLine(computed.boll.lower, 'rgba(167, 139, 250, 0.7)', 1)
    }

    // 4. Candlesticks
    const candleW = Math.max(2, Math.min(12, stepX * 0.66))
    ctx.save()
    ctx.beginPath()
    ctx.rect(mainRect.x, mainRect.y, mainRect.w, mainRect.h)
    ctx.clip()
    for (let i = start; i <= end; i++) {
      const b = bars[i]
      const x = indexToX(i)
      const isUp = b.close >= b.open
      const col = isUp ? bullCol : bearCol
      const yH = priceToY(b.high)
      const yL = priceToY(b.low)
      const yO = priceToY(b.open)
      const yC = priceToY(b.close)

      ctx.strokeStyle = col
      ctx.lineWidth = 1
      ctx.beginPath()
      ctx.moveTo(x, yH)
      ctx.lineTo(x, yL)
      ctx.stroke()

      const top = Math.min(yO, yC)
      const bodyH = Math.max(1.2, Math.abs(yC - yO))
      ctx.fillStyle = col
      ctx.fillRect(x - candleW / 2, top, candleW, bodyH)
    }
    ctx.restore()

    // 5. Built-in Overlays
    if (indicators.ma) {
      drawMainLine(computed.ma5, '#FACC15', 1.1)
      drawMainLine(computed.ma10, '#38BDF8', 1.1)
      drawMainLine(computed.ma20, '#A78BFA', 1.2)
      drawMainLine(computed.ma60, '#FB923C', 1.2)
    }
    if (indicators.ema) {
      drawMainLine(computed.ema12, '#2DD4BF', 1.1)
      drawMainLine(computed.ema26, '#F472B6', 1.1)
      drawMainLine(computed.ema50, '#EAB308', 1.2)
    }
    if (indicators.vwap) {
      drawMainLine(computed.vwap, '#F5A623', 1.4)
    }
    if (indicators.supertrend && computed.supertrend) {
      const { line, dir } = computed.supertrend
      ctx.save()
      ctx.beginPath()
      ctx.rect(mainRect.x, mainRect.y, mainRect.w, mainRect.h)
      ctx.clip()
      ctx.lineWidth = 1.6
      for (let i = Math.max(start + 1, 1); i <= end; i++) {
        if (line[i - 1] == null || line[i] == null) continue
        ctx.strokeStyle = dir[i] === 1 ? bullCol : bearCol
        ctx.beginPath()
        ctx.moveTo(indexToX(i - 1), priceToY(line[i - 1]!))
        ctx.lineTo(indexToX(i), priceToY(line[i]!))
        ctx.stroke()
      }
      ctx.restore()
    }

    // 6. Chan Strokes (笔) & 1B/2B/1S/2S Markers
    if (indicators.structure && structure.strokes.length >= 2) {
      ctx.save()
      ctx.beginPath()
      ctx.rect(mainRect.x, mainRect.y, mainRect.w, mainRect.h)
      ctx.clip()
      ctx.strokeStyle = isDark ? '#60A5FA' : '#2563EB'
      ctx.lineWidth = 1.5
      ctx.beginPath()
      let first = true
      for (const pt of structure.strokes) {
        const x = indexToX(pt.index)
        const y = priceToY(pt.price)
        if (first) {
          ctx.moveTo(x, y)
          first = false
        } else {
          ctx.lineTo(x, y)
        }
      }
      ctx.stroke()

      // Turning point candidate tags
      ctx.font = 'bold 10px Inter, sans-serif'
      ctx.textAlign = 'center'
      for (const pt of structure.strokes) {
        if (!pt.label || pt.index < start || pt.index > end) continue
        const x = indexToX(pt.index)
        const y = priceToY(pt.price)
        const isBuy = pt.type === 'low'
        ctx.fillStyle = isBuy ? bullCol : bearCol
        ctx.fillText(pt.label, x, isBuy ? y + 13 : y - 6)
      }
      ctx.restore()
    }

    // 7. Pine Script Main Overlays (Fills, Boxes, Lines, Plots, Shapes, Setup Labels & Right Tags)
    const hasPineTradeBoxes = pineOverlays.some(p => (p.boxes?.length ?? 0) > 0)
    for (const pine of pineOverlays) {
      // 7a. Fills (e.g., EMA ribbon dynamic bull/bear cloud)
      if (pine.fills && pine.fills.length > 0) {
        ctx.save()
        ctx.beginPath()
        ctx.rect(mainRect.x, mainRect.y, mainRect.w, mainRect.h)
        ctx.clip()
        for (const fl of pine.fills) {
          for (let i = Math.max(start + 1, 1); i <= end; i++) {
            const a0 = fl.valuesA[i - 1]
            const a1 = fl.valuesA[i]
            const b0 = fl.valuesB[i - 1]
            const b1 = fl.valuesB[i]
            const col = fl.colors[i]
            if (a0 == null || a1 == null || b0 == null || b1 == null || !col) continue
            ctx.fillStyle = col
            ctx.beginPath()
            ctx.moveTo(indexToX(i - 1), priceToY(a0))
            ctx.lineTo(indexToX(i), priceToY(a1))
            ctx.lineTo(indexToX(i), priceToY(b1))
            ctx.lineTo(indexToX(i - 1), priceToY(b0))
            ctx.closePath()
            ctx.fill()
          }
        }
        ctx.restore()
      }

      // 7b. Position Boxes (RISK 1R / REWARD 3R) & Dashed Target Lines
      if (pine.boxes && pine.boxes.length > 0) {
        ctx.save()
        ctx.beginPath()
        ctx.rect(mainRect.x, mainRect.y, mainRect.w, mainRect.h)
        ctx.clip()
        for (const bx of pine.boxes) {
          if (bx.x2 < start || bx.x1 > end) continue
          const x1 = Math.max(mainRect.x, indexToX(bx.x1))
          const x2 = Math.min(mainRect.x + mainRect.w, indexToX(Math.min(end, bx.x2)) + Math.max(4, stepX * 0.45))
          const yTop = priceToY(bx.top)
          const yBot = priceToY(bx.bottom)
          const rw = Math.max(4, x2 - x1)
          const rh = Math.max(2, yBot - yTop)
          ctx.fillStyle = bx.bgColor
          ctx.fillRect(x1, yTop, rw, rh)
          ctx.strokeStyle = bx.borderColor
          ctx.lineWidth = 1
          ctx.strokeRect(x1, yTop, rw, rh)
          if (bx.text && rw > 26 && rh > 12) {
            ctx.fillStyle = bx.textColor || '#E0E3EB'
            ctx.font = 'bold 9.5px "JetBrains Mono", monospace'
            ctx.textAlign = 'left'
            ctx.textBaseline = 'middle'
            ctx.fillText(bx.text, x1 + 4, yTop + rh / 2)
            ctx.textBaseline = 'alphabetic'
          }
        }
        ctx.restore()
      }

      if (pine.lines && pine.lines.length > 0) {
        ctx.save()
        ctx.beginPath()
        ctx.rect(mainRect.x, mainRect.y, mainRect.w, mainRect.h)
        ctx.clip()
        for (const ln of pine.lines) {
          if (ln.x2 < start || ln.x1 > end) continue
          const x1 = Math.max(mainRect.x, indexToX(ln.x1))
          const x2 = Math.min(mainRect.x + mainRect.w, indexToX(Math.min(end, ln.x2)) + Math.max(4, stepX * 0.45))
          ctx.strokeStyle = ln.color
          ctx.lineWidth = ln.width ?? 1
          if (ln.dashed) ctx.setLineDash([4, 4])
          else ctx.setLineDash([])
          ctx.beginPath()
          ctx.moveTo(x1, priceToY(ln.y1))
          ctx.lineTo(x2, priceToY(ln.y2))
          ctx.stroke()
        }
        ctx.setLineDash([])
        ctx.restore()
      }

      // 7c. Plots (lines or circles)
      for (const pl of pine.plots) {
        if (pl.style === 'circles') {
          ctx.save()
          ctx.beginPath()
          ctx.rect(mainRect.x, mainRect.y, mainRect.w, mainRect.h)
          ctx.clip()
          ctx.fillStyle = pl.color
          const rad = Math.max(1.2, Math.min(2.2, pl.lineWidth))
          for (let i = start; i <= end; i++) {
            const v = pl.values[i]
            if (v == null || !Number.isFinite(v)) continue
            ctx.beginPath()
            ctx.arc(indexToX(i), priceToY(v), rad, 0, Math.PI * 2)
            ctx.fill()
          }
          ctx.restore()
        } else {
          drawMainLine(pl.values, pl.color, pl.lineWidth)
        }
      }

      // 7d. Hlines
      for (const hl of pine.hlines) {
        const y = priceToY(hl.price)
        if (y >= mainRect.y && y <= mainRect.y + mainRect.h) {
          ctx.save()
          ctx.setLineDash([4, 4])
          ctx.strokeStyle = hl.color
          ctx.beginPath()
          ctx.moveTo(mainRect.x, y)
          ctx.lineTo(mainRect.x + mainRect.w, y)
          ctx.stroke()
          ctx.restore()
        }
      }

      // 7e. Shapes (subtle circle dots for pivots, mini triangles + BOS for breaks)
      for (const sh of pine.shapes) {
        ctx.save()
        ctx.beginPath()
        ctx.rect(mainRect.x, mainRect.y, mainRect.w, mainRect.h)
        ctx.clip()
        ctx.fillStyle = sh.color
        if (sh.shapeStyle === 'circle') {
          for (const idx of sh.indices) {
            if (idx < start || idx > end) continue
            const x = indexToX(idx)
            const pVal = sh.prices?.[idx] ?? (sh.location === 'belowbar' ? bars[idx].low : bars[idx].high)
            const y = priceToY(pVal)
            ctx.beginPath()
            ctx.arc(x, y, 3, 0, Math.PI * 2)
            ctx.fill()
          }
        } else {
          ctx.font = 'bold 9.5px Inter, sans-serif'
          ctx.textAlign = 'center'
          for (const idx of sh.indices) {
            if (idx < start || idx > end) continue
            const x = indexToX(idx)
            const isBelow = sh.location === 'belowbar'
            const baseY = isBelow ? priceToY(bars[idx].low) + 8 : priceToY(bars[idx].high) - 8
            ctx.beginPath()
            if (isBelow) {
              ctx.moveTo(x, baseY - 3)
              ctx.lineTo(x - 3.5, baseY + 3)
              ctx.lineTo(x + 3.5, baseY + 3)
            } else {
              ctx.moveTo(x, baseY + 3)
              ctx.lineTo(x - 3.5, baseY - 3)
              ctx.lineTo(x + 3.5, baseY - 3)
            }
            ctx.closePath()
            ctx.fill()
            if (sh.text && sh.text !== '▲' && sh.text !== '▼') {
              ctx.fillText(sh.text, x, isBelow ? baseY + 13 : baseY - 6)
            }
          }
        }
        ctx.restore()
      }

      // 7f. Setup Pill Labels (▲ LONG 77 / ▼ SHORT 75) & Right-Edge Price Tags (STOP / ENTRY / T1 / T2)
      if (pine.labels && pine.labels.length > 0) {
        ctx.save()
        const rightTagInputs: Array<{
          anchorY: number
          height: number
          text: string
          bgColor: string
          textColor: string
        }> = []
        for (const lb of pine.labels) {
          if (lb.style === 'right_tag') {
            const y = priceToY(lb.price)
            if (y < mainRect.y - 4 || y > mainRect.y + mainRect.h + 4) continue
            rightTagInputs.push({
              anchorY: y,
              height: 18,
              text: lb.text,
              bgColor: lb.bgColor,
              textColor: lb.textColor,
            })
            continue
          }
          if (lb.index < start || lb.index > end) continue
          const x = indexToX(lb.index)
          const isUp = lb.style === 'up'
          const anchorY = isUp ? priceToY(lb.price) + 12 : priceToY(lb.price) - 12
          ctx.font = 'bold 10px Inter, "JetBrains Mono", sans-serif'
          const tw = ctx.measureText(lb.text).width
          const pw = tw + 12
          const ph = 20
          const px = Math.max(mainRect.x + 2, Math.min(mainRect.x + mainRect.w - pw - 2, x - pw / 2))
          const py = isUp ? anchorY : anchorY - ph
          if (py < mainRect.y - 4 || py + ph > mainRect.y + mainRect.h + 4) continue
          ctx.fillStyle = lb.bgColor
          ctx.beginPath()
          ctx.roundRect(px, py, pw, ph, 4)
          ctx.fill()
          // Small pointer triangle
          ctx.beginPath()
          if (isUp) {
            ctx.moveTo(x, py - 4)
            ctx.lineTo(x - 4, py)
            ctx.lineTo(x + 4, py)
          } else {
            ctx.moveTo(x, py + ph + 4)
            ctx.lineTo(x - 4, py + ph)
            ctx.lineTo(x + 4, py + ph)
          }
          ctx.closePath()
          ctx.fill()
          ctx.fillStyle = lb.textColor
          ctx.textAlign = 'center'
          ctx.textBaseline = 'middle'
          ctx.fillText(lb.text, px + pw / 2, py + ph / 2)
          ctx.textBaseline = 'alphabetic'
        }
        if (rightTagInputs.length > 0) {
          const placedTags = placePriceTags(rightTagInputs, mainRect.y + 2, mainRect.y + mainRect.h - 2, 3)
          ctx.font = 'bold 9.5px "JetBrains Mono", monospace'
          for (const tag of placedTags) {
            const tw = ctx.measureText(tag.text).width
            const pw = Math.min(layout.padRight - 5, tw + 10)
            const ph = tag.height
            const px = mainRect.x + mainRect.w + 4
            const py = tag.boxY
            const midY = py + ph / 2
            if (Math.abs(midY - tag.anchorY) > 1.5) {
              ctx.strokeStyle = tag.bgColor
              ctx.lineWidth = 1
              ctx.beginPath()
              ctx.moveTo(mainRect.x + mainRect.w, tag.anchorY)
              ctx.lineTo(px, midY)
              ctx.stroke()
            }
            ctx.fillStyle = tag.bgColor
            ctx.beginPath()
            ctx.roundRect(px, py, pw, ph, 3)
            ctx.fill()
            ctx.fillStyle = tag.textColor
            ctx.textAlign = 'left'
            ctx.textBaseline = 'middle'
            ctx.fillText(tag.text, px + 5, midY)
            ctx.textBaseline = 'alphabetic'
          }
        }
        ctx.restore()
      }
    }

    // 8. Actionable Trade Plan Right-Margin Boxes (Entry Zone / Stop Loss / TP1 / TP2, anti-overlap layout)
    if (indicators.tradePlan && activePlan && !hasPineTradeBoxes) {
      const boxX = mainRect.x + mainRect.w + 5
      const boxW = layout.padRight - 9
      const lineStartX = Math.max(mainRect.x, indexToX(Math.max(start, end - 26)))

      // Entry zone band
      const yEH = priceToY(activePlan.entryHigh)
      const yEL = priceToY(activePlan.entryLow)
      ctx.save()
      ctx.fillStyle = 'rgba(148, 163, 184, 0.11)'
      ctx.fillRect(lineStartX, Math.min(yEH, yEL), mainRect.x + mainRect.w - lineStartX, Math.max(3, Math.abs(yEL - yEH)))
      ctx.restore()

      const rawPlanLevels = [
        { price: activePlan.stopLoss, title: '止损价', stroke: bearCol, fillBg: isDark ? 'rgba(246,70,93,0.14)' : 'rgba(246,70,93,0.1)' },
        {
          price: (activePlan.entryLow + activePlan.entryHigh) / 2,
          title: '入场区间',
          stroke: isDark ? '#94A3B8' : '#475569',
          fillBg: isDark ? 'rgba(148,163,184,0.14)' : 'rgba(148,163,184,0.15)',
        },
        { price: activePlan.tp1, title: '第一止盈', stroke: bullCol, fillBg: isDark ? 'rgba(0,194,122,0.14)' : 'rgba(0,194,122,0.1)' },
        { price: activePlan.tp2, title: '第二止盈', stroke: '#10B981', fillBg: isDark ? 'rgba(16,185,129,0.12)' : 'rgba(16,185,129,0.08)' },
        ...(liveTickPrice != null && Number.isFinite(liveTickPrice)
          ? [{ price: liveTickPrice, title: '实时价', stroke: '#F59E0B', fillBg: isDark ? 'rgba(217,119,6,0.28)' : 'rgba(217,119,6,0.18)' }]
          : []),
      ]
        .map(lvl => ({ ...lvl, anchorY: priceToY(lvl.price), height: 28 }))
        .filter(lvl => lvl.anchorY >= mainRect.y - 6 && lvl.anchorY <= mainRect.y + mainRect.h + 6)

      const placedPlanLevels = placePriceTags(rawPlanLevels, mainRect.y + 2, mainRect.y + mainRect.h - 2, 3)

      for (const lvl of placedPlanLevels) {
        const y = lvl.anchorY
        const by = lvl.boxY
        const bh = lvl.height
        const midY = by + bh / 2
        ctx.save()
        ctx.setLineDash([3, 3])
        ctx.strokeStyle = lvl.stroke
        ctx.lineWidth = 1.1
        ctx.beginPath()
        ctx.moveTo(lineStartX, y)
        ctx.lineTo(mainRect.x + mainRect.w, y)
        ctx.stroke()
        ctx.setLineDash([])

        // Leader connector if box was shifted vertically to prevent overlap
        if (Math.abs(midY - y) > 1.5) {
          ctx.strokeStyle = lvl.stroke
          ctx.lineWidth = 0.9
          ctx.beginPath()
          ctx.moveTo(mainRect.x + mainRect.w, y)
          ctx.lineTo(boxX, midY)
          ctx.stroke()
        }

        // Right callout box
        ctx.fillStyle = lvl.fillBg
        ctx.strokeStyle = lvl.stroke
        ctx.lineWidth = 1
        ctx.beginPath()
        ctx.roundRect(boxX, by, boxW, bh, 4)
        ctx.fill()
        ctx.stroke()

        ctx.fillStyle = lvl.stroke
        ctx.font = 'bold 9.5px Inter, sans-serif'
        ctx.textAlign = 'left'
        ctx.fillText(lvl.title, boxX + 5, by + 11)
        ctx.fillStyle = textMain
        ctx.font = '10px "JetBrains Mono", monospace'
        ctx.fillText(fmtPrice(lvl.price), boxX + 5, by + 23)
        ctx.restore()
      }
    }

    // 9. User Drawings + Live Rubber-Band Preview (Timestamp-Anchored, 16 Tools)
    const allDrawings: ChartDrawing[] = [...drawings]
    if (drawingTool !== 'pointer' && draftPoints.length > 0 && hover) {
      const hoverPrice = scaleInfo.yToPrice(hover.y)
      allDrawings.push({
        id: '__draft__',
        tool: drawingTool,
        points: [...draftPoints, createDrawingPoint(bars, hover.index, hoverPrice)],
        color: DRAWING_TOOL_META[drawingTool].defaultColor ?? '#38BDF8',
      })
    }

    const plotBox: PlotBox = {
      left: mainRect.x,
      right: mainRect.x + mainRect.w,
      top: mainRect.y,
      bottom: mainRect.y + mainRect.h,
    }

    ctx.save()
    ctx.beginPath()
    ctx.rect(mainRect.x, mainRect.y, mainRect.w, mainRect.h)
    ctx.clip()

    for (const d of allDrawings) {
      const pts = d.points
      if (pts.length === 0) continue
      const isDraft = d.id === '__draft__'
      const isSelected = !isDraft && d.id === selectedDrawingId
      ctx.strokeStyle = isSelected ? '#FFFFFF' : d.color
      ctx.lineWidth = isSelected ? 2.6 : isDraft ? 1.2 : 1.5
      if (isDraft) ctx.setLineDash([4, 3])
      else if (isSelected) ctx.setLineDash([6, 3])
      else ctx.setLineDash([])

      const idx0 = resolvePointIndex(pts[0], bars)
      const x1 = indexToX(idx0)
      const y1 = priceToY(pts[0].price)

      if (d.tool === 'hline') {
        ctx.beginPath()
        ctx.moveTo(mainRect.x, y1)
        ctx.lineTo(mainRect.x + mainRect.w, y1)
        ctx.stroke()
        ctx.fillStyle = d.color
        ctx.font = '10px "JetBrains Mono", monospace'
        ctx.textAlign = 'right'
        ctx.fillText(`水平 ${fmtPrice(pts[0].price)}`, mainRect.x + mainRect.w - 6, y1 - 4)
      } else if (d.tool === 'hray') {
        ctx.beginPath()
        ctx.moveTo(x1, y1)
        ctx.lineTo(mainRect.x + mainRect.w, y1)
        ctx.stroke()
        ctx.fillStyle = d.color
        ctx.beginPath()
        ctx.arc(x1, y1, 3, 0, Math.PI * 2)
        ctx.fill()
        ctx.font = '10px "JetBrains Mono", monospace'
        ctx.textAlign = 'right'
        ctx.fillText(`射线 ${fmtPrice(pts[0].price)}`, mainRect.x + mainRect.w - 6, y1 - 4)
      } else if (d.tool === 'vline') {
        ctx.beginPath()
        ctx.moveTo(x1, mainRect.y)
        ctx.lineTo(x1, mainRect.y + mainRect.h)
        ctx.stroke()
        const barTime = pts[0].time ?? bars[Math.max(0, Math.min(bars.length - 1, idx0))]?.time
        if (barTime) {
          ctx.fillStyle = d.color
          ctx.font = '10px "JetBrains Mono", monospace'
          ctx.textAlign = 'left'
          ctx.fillText(fmtTimeLabel(barTime, interval), x1 + 4, mainRect.y + 14)
        }
      } else if (d.tool === 'cross') {
        ctx.beginPath()
        ctx.moveTo(mainRect.x, y1)
        ctx.lineTo(mainRect.x + mainRect.w, y1)
        ctx.moveTo(x1, mainRect.y)
        ctx.lineTo(x1, mainRect.y + mainRect.h)
        ctx.stroke()
        ctx.fillStyle = d.color
        ctx.font = '10px "JetBrains Mono", monospace'
        ctx.textAlign = 'right'
        ctx.fillText(fmtPrice(pts[0].price), mainRect.x + mainRect.w - 6, y1 - 4)
        const barTime = pts[0].time ?? bars[Math.max(0, Math.min(bars.length - 1, idx0))]?.time
        if (barTime) {
          ctx.textAlign = 'left'
          ctx.fillText(fmtTimeLabel(barTime, interval), x1 + 4, mainRect.y + 14)
        }
      } else if (pts.length >= 2) {
        const idx1 = resolvePointIndex(pts[1], bars)
        const x2 = indexToX(idx1)
        const y2 = priceToY(pts[1].price)

        if (d.tool === 'trendline') {
          ctx.beginPath()
          ctx.moveTo(x1, y1)
          ctx.lineTo(x2, y2)
          ctx.stroke()
          ctx.fillStyle = d.color
          ctx.beginPath()
          ctx.arc(x1, y1, 2.5, 0, Math.PI * 2)
          ctx.arc(x2, y2, 2.5, 0, Math.PI * 2)
          ctx.fill()
        } else if (d.tool === 'ray' || d.tool === 'extended') {
          const seg = clipLine({ x: x1, y: y1 }, { x: x2, y: y2 }, plotBox, d.tool === 'ray' ? 'ray' : 'extended')
          if (seg) {
            ctx.beginPath()
            ctx.moveTo(seg[0].x, seg[0].y)
            ctx.lineTo(seg[1].x, seg[1].y)
            ctx.stroke()
          }
          ctx.fillStyle = d.color
          ctx.beginPath()
          ctx.arc(x1, y1, 2.5, 0, Math.PI * 2)
          ctx.arc(x2, y2, 2.5, 0, Math.PI * 2)
          ctx.fill()
        } else if (d.tool === 'info' || d.tool === 'trendAngle') {
          ctx.beginPath()
          ctx.moveTo(x1, y1)
          ctx.lineTo(x2, y2)
          ctx.stroke()
          const angleRad = Math.atan2(-(y2 - y1), x2 - x1)
          const angleDeg = (angleRad * 180) / Math.PI
          if (d.tool === 'trendAngle') {
            // Horizontal reference ray & degree arc
            const refLen = Math.min(80, Math.max(26, Math.hypot(x2 - x1, y2 - y1) * 0.45))
            ctx.save()
            ctx.setLineDash([3, 3])
            ctx.strokeStyle = 'rgba(148,163,184,0.65)'
            ctx.beginPath()
            ctx.moveTo(x1, y1)
            ctx.lineTo(x1 + (x2 >= x1 ? refLen : -refLen), y1)
            ctx.stroke()
            ctx.setLineDash([])
            ctx.strokeStyle = d.color
            ctx.beginPath()
            const arcR = 22
            const endA = Math.atan2(y2 - y1, x2 - x1)
            const startA = x2 >= x1 ? 0 : Math.PI
            ctx.arc(x1, y1, arcR, Math.min(startA, endA), Math.max(startA, endA))
            ctx.stroke()
            ctx.fillStyle = d.color
            ctx.font = 'bold 10px "JetBrains Mono", monospace'
            ctx.textAlign = 'left'
            ctx.fillText(`${angleDeg.toFixed(1)}°`, x1 + 26, y1 + (y2 < y1 ? -6 : 14))
            ctx.restore()
          } else {
            const diff = pts[1].price - pts[0].price
            const pct = pts[0].price !== 0 ? (diff / pts[0].price) * 100 : 0
            const barDiff = Math.abs(idx1 - idx0)
            const isUp = diff >= 0
            const label = `${isUp ? '+' : ''}${fmtPrice(diff)} (${isUp ? '+' : ''}${pct.toFixed(2)}%) · ${barDiff}根K · ${angleDeg.toFixed(0)}°`
            const mx = (x1 + x2) / 2
            const my = (y1 + y2) / 2 - 10
            ctx.save()
            ctx.setLineDash([])
            ctx.font = 'bold 10px "JetBrains Mono", monospace'
            const tw = ctx.measureText(label).width + 10
            ctx.fillStyle = isDark ? 'rgba(17,19,23,0.92)' : 'rgba(255,255,255,0.94)'
            ctx.strokeStyle = d.color
            ctx.lineWidth = 1
            ctx.fillRect(mx - tw / 2, my - 12, tw, 17)
            ctx.strokeRect(mx - tw / 2, my - 12, tw, 17)
            ctx.fillStyle = d.color
            ctx.textAlign = 'center'
            ctx.fillText(label, mx, my)
            ctx.restore()
          }
        } else if (d.tool === 'rect') {
          ctx.fillStyle = 'rgba(56, 189, 248, 0.12)'
          ctx.fillRect(Math.min(x1, x2), Math.min(y1, y2), Math.abs(x2 - x1), Math.abs(y2 - y1))
          ctx.strokeRect(Math.min(x1, x2), Math.min(y1, y2), Math.abs(x2 - x1), Math.abs(y2 - y1))
        } else if (d.tool === 'channel' || d.tool === 'flat' || d.tool === 'disjoint') {
          ctx.beginPath()
          ctx.moveTo(x1, y1)
          ctx.lineTo(x2, y2)
          ctx.stroke()
          if (pts.length >= 3) {
            const idx2 = resolvePointIndex(pts[2], bars)
            const x3 = indexToX(idx2)
            const y3 = priceToY(pts[2].price)
            const [q1, q2] = channelBoundary(d.tool, { x: x1, y: y1 }, { x: x2, y: y2 }, { x: x3, y: y3 })
            ctx.beginPath()
            ctx.moveTo(q1.x, q1.y)
            ctx.lineTo(q2.x, q2.y)
            ctx.stroke()
            ctx.fillStyle = 'rgba(56, 189, 248, 0.1)'
            ctx.beginPath()
            ctx.moveTo(x1, y1)
            ctx.lineTo(x2, y2)
            ctx.lineTo(q2.x, q2.y)
            ctx.lineTo(q1.x, q1.y)
            ctx.closePath()
            ctx.fill()
            // Midline dashed guide
            ctx.save()
            ctx.setLineDash([3, 3])
            ctx.strokeStyle = 'rgba(56, 189, 248, 0.45)'
            ctx.beginPath()
            ctx.moveTo((x1 + q1.x) / 2, (y1 + q1.y) / 2)
            ctx.lineTo((x2 + q2.x) / 2, (y2 + q2.y) / 2)
            ctx.stroke()
            ctx.restore()
          }
        } else if (d.tool === 'regress') {
          const reg = regressionBand(bars, idx0, idx1)
          if (reg) {
            const rx1 = indexToX(reg.firstIndex)
            const rx2 = indexToX(reg.lastIndex)
            const ym1 = priceToY(reg.startPrice)
            const ym2 = priceToY(reg.endPrice)
            const yu2a = priceToY(reg.startPrice + 2 * reg.stdDev)
            const yu2b = priceToY(reg.endPrice + 2 * reg.stdDev)
            const yl2a = priceToY(reg.startPrice - 2 * reg.stdDev)
            const yl2b = priceToY(reg.endPrice - 2 * reg.stdDev)
            const yu1a = priceToY(reg.startPrice + reg.stdDev)
            const yu1b = priceToY(reg.endPrice + reg.stdDev)
            const yl1a = priceToY(reg.startPrice - reg.stdDev)
            const yl1b = priceToY(reg.endPrice - reg.stdDev)

            // Outer ±2σ fill
            ctx.fillStyle = 'rgba(167, 139, 250, 0.10)'
            ctx.beginPath()
            ctx.moveTo(rx1, yu2a)
            ctx.lineTo(rx2, yu2b)
            ctx.lineTo(rx2, yl2b)
            ctx.lineTo(rx1, yl2a)
            ctx.closePath()
            ctx.fill()

            // Outer ±2σ lines
            ctx.strokeStyle = d.color
            ctx.beginPath()
            ctx.moveTo(rx1, yu2a)
            ctx.lineTo(rx2, yu2b)
            ctx.moveTo(rx1, yl2a)
            ctx.lineTo(rx2, yl2b)
            ctx.stroke()

            // Inner ±1σ dashed lines
            ctx.save()
            ctx.setLineDash([3, 3])
            ctx.strokeStyle = 'rgba(167, 139, 250, 0.55)'
            ctx.beginPath()
            ctx.moveTo(rx1, yu1a)
            ctx.lineTo(rx2, yu1b)
            ctx.moveTo(rx1, yl1a)
            ctx.lineTo(rx2, yl1b)
            ctx.stroke()
            ctx.restore()

            // Center OLS regression line
            ctx.strokeStyle = '#E9D5FF'
            ctx.lineWidth = 1.6
            ctx.beginPath()
            ctx.moveTo(rx1, ym1)
            ctx.lineTo(rx2, ym2)
            ctx.stroke()

            ctx.fillStyle = '#C4B5FD'
            ctx.font = 'bold 10px "JetBrains Mono", monospace'
            ctx.textAlign = 'left'
            ctx.fillText(`OLS R²=${reg.rSquared.toFixed(2)} (±2σ)`, rx1 + 4, Math.min(yu2a, yu2b) - 4)
          }
        } else if (d.tool === 'fib') {
          const fx1 = Math.min(x1, x2)
          const fx2 = Math.max(x1, x2)
          const p1 = pts[0].price
          const p2 = pts[1].price
          ctx.font = '10px "JetBrains Mono", monospace'
          ctx.textAlign = 'left'
          for (const lvl of FIB_LEVELS) {
            const price = p2 + (p1 - p2) * lvl
            const y = priceToY(price)
            ctx.strokeStyle = lvl === 0.618 || lvl === 0.5 ? '#F5A623' : 'rgba(56,189,248,0.65)'
            ctx.beginPath()
            ctx.moveTo(fx1, y)
            ctx.lineTo(Math.max(fx2, fx1 + 90), y)
            ctx.stroke()
            ctx.fillStyle = lvl === 0.618 || lvl === 0.5 ? '#F5A623' : '#93C5FD'
            ctx.fillText(`${lvl} (${fmtPrice(price)})`, fx1 + 4, y - 3)
          }
        } else if (d.tool === 'measure') {
          const diff = pts[1].price - pts[0].price
          const pct = pts[0].price !== 0 ? (diff / pts[0].price) * 100 : 0
          const barDiff = Math.abs(idx1 - idx0)
          const isUp = diff >= 0
          const col = isUp ? bullCol : bearCol
          ctx.fillStyle = isUp ? 'rgba(0,194,122,0.12)' : 'rgba(246,70,93,0.12)'
          ctx.strokeStyle = col
          ctx.fillRect(Math.min(x1, x2), Math.min(y1, y2), Math.abs(x2 - x1), Math.abs(y2 - y1))
          ctx.strokeRect(Math.min(x1, x2), Math.min(y1, y2), Math.abs(x2 - x1), Math.abs(y2 - y1))

          const label = `${isUp ? '+' : ''}${fmtPrice(diff)} (${isUp ? '+' : ''}${pct.toFixed(2)}%) · ${barDiff}根K`
          const mx = (x1 + x2) / 2
          const my = Math.min(y1, y2) - 8
          ctx.font = 'bold 10.5px "JetBrains Mono", monospace'
          const tw = ctx.measureText(label).width + 12
          ctx.fillStyle = isDark ? '#111317' : '#FFFFFF'
          ctx.fillRect(mx - tw / 2, my - 13, tw, 18)
          ctx.strokeRect(mx - tw / 2, my - 13, tw, 18)
          ctx.fillStyle = col
          ctx.textAlign = 'center'
          ctx.fillText(label, mx, my)
        }
      }
    }

    // 9.5 AI Strategy Studio B/S Signal Markers
    if (strategyMarkers && strategyMarkers.length > 0) {
      const timeToIdx = new Map<number, number>()
      for (let i = 0; i < bars.length; i++) {
        timeToIdx.set(bars[i].time, i)
      }
      ctx.save()
      ctx.textAlign = 'center'
      ctx.textBaseline = 'middle'
      for (const mk of strategyMarkers) {
        const bi = mk.time != null && timeToIdx.has(mk.time)
          ? (timeToIdx.get(mk.time) as number)
          : mk.index
        if (bi < start || bi > end) continue
        const bar = bars[bi]
        if (!bar) continue
        const x = indexToX(bi)
        const isBuy = mk.side === 'buy'
        const yBase = isBuy ? priceToY(bar.low) + 14 : priceToY(bar.high) - 14
        const yClamped = Math.max(mainRect.y + 14, Math.min(mainRect.y + mainRect.h - 14, yBase))
        const col = isBuy ? '#00C27A' : '#EF4444'

        // Marker badge triangle pointer
        ctx.fillStyle = col
        ctx.beginPath()
        if (isBuy) {
          ctx.moveTo(x, yClamped - 11)
          ctx.lineTo(x - 5, yClamped - 4)
          ctx.lineTo(x + 5, yClamped - 4)
        } else {
          ctx.moveTo(x, yClamped + 11)
          ctx.lineTo(x - 5, yClamped + 4)
          ctx.lineTo(x + 5, yClamped + 4)
        }
        ctx.closePath()
        ctx.fill()

        // Pill badge (B or S + optional pnl%)
        const badgeText = !isBuy && typeof mk.pnl_pct === 'number'
          ? `S ${mk.pnl_pct >= 0 ? '+' : ''}${mk.pnl_pct.toFixed(1)}%`
          : (isBuy ? 'B' : 'S')
        ctx.font = 'bold 10px "JetBrains Mono", monospace'
        const bw = Math.max(16, ctx.measureText(badgeText).width + 8)
        const bh = 15
        ctx.fillStyle = col
        ctx.beginPath()
        ctx.roundRect(x - bw / 2, yClamped - bh / 2, bw, bh, 4)
        ctx.fill()
        ctx.fillStyle = isBuy ? '#04120A' : '#FFFFFF'
        ctx.fillText(badgeText, x, yClamped + 0.5)
      }
      ctx.restore()
    }
    ctx.restore()

    // Main Pane Border
    ctx.strokeStyle = borderCol
    ctx.lineWidth = 1
    ctx.strokeRect(mainRect.x, mainRect.y, mainRect.w, mainRect.h)

    // 10. Sub-Panes (VOL / MACD / RSI / KDJ / Pine sub-panes)
    for (const sr of subRects) {
      ctx.strokeStyle = borderCol
      ctx.strokeRect(sr.x, sr.y, sr.w, sr.h)
      if (!sr.pine) {
        ctx.fillStyle = textMuted
        ctx.font = '10.5px "JetBrains Mono", monospace'
        ctx.textAlign = 'left'
        ctx.fillText(sr.label, sr.x + 6, sr.y + 13)
      }

      const innerTop = sr.y + 18
      const innerH = Math.max(20, sr.h - 22)

      if (sr.key === 'vol') {
        let maxV = 1
        for (let i = start; i <= end; i++) {
          if (bars[i].volume > maxV) maxV = bars[i].volume
        }
        for (let i = start; i <= end; i++) {
          const b = bars[i]
          const x = indexToX(i)
          const h = (b.volume / maxV) * innerH
          ctx.fillStyle = b.close >= b.open ? 'rgba(0,194,122,0.55)' : 'rgba(246,70,93,0.55)'
          ctx.fillRect(x - candleW / 2, innerTop + innerH - h, candleW, h)
        }
      } else if (sr.key === 'macd' && computed.macd) {
        const { dif, dea, hist } = computed.macd
        let maxAbs = 0.0001
        for (let i = start; i <= end; i++) {
          for (const v of [dif[i], dea[i], hist[i]]) {
            if (v != null && Math.abs(v) > maxAbs) maxAbs = Math.abs(v)
          }
        }
        const midY = innerTop + innerH / 2
        const yMap = (v: number) => midY - (v / maxAbs) * (innerH * 0.45)

        ctx.strokeStyle = gridCol
        ctx.beginPath()
        ctx.moveTo(sr.x, midY)
        ctx.lineTo(sr.x + sr.w, midY)
        ctx.stroke()

        for (let i = start; i <= end; i++) {
          const hVal = hist[i]
          if (hVal == null) continue
          const x = indexToX(i)
          const y = yMap(hVal)
          ctx.fillStyle = hVal >= 0 ? 'rgba(0,194,122,0.6)' : 'rgba(246,70,93,0.6)'
          ctx.fillRect(x - Math.max(1.5, candleW * 0.45), Math.min(midY, y), Math.max(2, candleW * 0.9), Math.abs(y - midY))
        }
        const drawSubLine = (arr: Array<number | null>, col: string) => {
          ctx.strokeStyle = col
          ctx.lineWidth = 1.2
          ctx.beginPath()
          let st = false
          for (let i = start; i <= end; i++) {
            const v = arr[i]
            if (v == null) { st = false; continue }
            const x = indexToX(i)
            const y = yMap(v)
            if (!st) { ctx.moveTo(x, y); st = true } else ctx.lineTo(x, y)
          }
          ctx.stroke()
        }
        drawSubLine(dif, '#38BDF8')
        drawSubLine(dea, '#F5A623')
      } else if (sr.key === 'rsi' && computed.rsi) {
        const yMap = (v: number) => innerTop + ((100 - v) / 100) * innerH
        for (const ref of [70, 30]) {
          const y = yMap(ref)
          ctx.save()
          ctx.setLineDash([3, 3])
          ctx.strokeStyle = ref === 70 ? 'rgba(246,70,93,0.45)' : 'rgba(0,194,122,0.45)'
          ctx.beginPath()
          ctx.moveTo(sr.x, y)
          ctx.lineTo(sr.x + sr.w, y)
          ctx.stroke()
          ctx.restore()
        }
        ctx.strokeStyle = '#A78BFA'
        ctx.lineWidth = 1.4
        ctx.beginPath()
        let st = false
        for (let i = start; i <= end; i++) {
          const v = computed.rsi[i]
          if (v == null) { st = false; continue }
          const x = indexToX(i)
          const y = yMap(v)
          if (!st) { ctx.moveTo(x, y); st = true } else ctx.lineTo(x, y)
        }
        ctx.stroke()
      } else if (sr.key === 'kdj' && computed.kdj) {
        const yMap = (v: number) => innerTop + ((110 - Math.max(-10, Math.min(110, v))) / 120) * innerH
        const drawKdjLine = (arr: Array<number | null>, col: string) => {
          ctx.strokeStyle = col
          ctx.lineWidth = 1.2
          ctx.beginPath()
          let st = false
          for (let i = start; i <= end; i++) {
            const v = arr[i]
            if (v == null) { st = false; continue }
            const x = indexToX(i)
            const y = yMap(v)
            if (!st) { ctx.moveTo(x, y); st = true } else ctx.lineTo(x, y)
          }
          ctx.stroke()
        }
        drawKdjLine(computed.kdj.k, '#38BDF8')
        drawKdjLine(computed.kdj.d, '#F5A623')
        drawKdjLine(computed.kdj.j, '#A78BFA')
      } else if (sr.pine) {
        const pine = sr.pine
        let lo = Infinity
        let hi = -Infinity
        for (const pl of pine.plots) {
          for (let i = start; i <= end; i++) {
            const v = pl.values[i]
            if (v != null && Number.isFinite(v)) {
              if (v < lo) lo = v
              if (v > hi) hi = v
            }
          }
        }
        if (pine.candles) {
          for (const cs of pine.candles) {
            for (let i = start; i <= end; i++) {
              const hv = cs.high[i]
              const lv = cs.low[i]
              if (lv != null && Number.isFinite(lv) && lv < lo) lo = lv
              if (hv != null && Number.isFinite(hv) && hv > hi) hi = hv
            }
          }
        }
        if (pine.fills) {
          for (const fl of pine.fills) {
            for (let i = start; i <= end; i++) {
              const a = fl.valuesA[i]
              const b = fl.valuesB[i]
              if (a != null && Number.isFinite(a)) { if (a < lo) lo = a; if (a > hi) hi = a }
              if (b != null && Number.isFinite(b)) { if (b < lo) lo = b; if (b > hi) hi = b }
            }
          }
        }
        for (const hl of pine.hlines) {
          if (hl.price < lo) lo = hl.price
          if (hl.price > hi) hi = hl.price
        }
        if (pine.lines) {
          for (const ln of pine.lines) {
            if (ln.x2 >= start && ln.x1 <= end) {
              lo = Math.min(lo, ln.y1, ln.y2)
              hi = Math.max(hi, ln.y1, ln.y2)
            }
          }
        }
        if (pine.labels) {
          for (const lb of pine.labels) {
            if (lb.index >= start && lb.index <= end) {
              lo = Math.min(lo, lb.price)
              hi = Math.max(hi, lb.price)
            }
          }
        }
        if (!Number.isFinite(lo) || !Number.isFinite(hi) || lo === hi) { lo = 0; hi = 100 }
        const pPad = Math.max((hi - lo) * 0.14, 4)
        lo -= pPad
        hi += pPad
        const yMap = (v: number) => innerTop + ((hi - v) / Math.max(hi - lo, 1e-9)) * innerH

        // Right Y-axis ticks & subtle horizontal grid lines
        const tickCount = sr.h >= 120 ? 4 : 3
        ctx.font = '10px "JetBrains Mono", monospace'
        ctx.textAlign = 'left'
        for (let t = 0; t < tickCount; t++) {
          const frac = (t + 0.5) / tickCount
          const val = hi - frac * (hi - lo)
          const y = yMap(val)
          ctx.strokeStyle = gridCol
          ctx.lineWidth = 1
          ctx.beginPath()
          ctx.moveTo(sr.x, y)
          ctx.lineTo(sr.x + sr.w, y)
          ctx.stroke()
          ctx.fillStyle = textMuted
          ctx.fillText(val.toFixed(2), sr.x + sr.w + 6, y + 3)
        }

        ctx.save()
        ctx.beginPath()
        ctx.rect(sr.x, sr.y, sr.w, sr.h)
        ctx.clip()

        // 1. Sub-pane Fills (e.g., adaptive OB/OS/Sup/Res zones)
        if (pine.fills && pine.fills.length > 0) {
          for (const fl of pine.fills) {
            for (let i = Math.max(start + 1, 1); i <= end; i++) {
              const a0 = fl.valuesA[i - 1]
              const a1 = fl.valuesA[i]
              const b0 = fl.valuesB[i - 1]
              const b1 = fl.valuesB[i]
              const col = fl.colors[i]
              if (a0 == null || a1 == null || b0 == null || b1 == null || !col) continue
              ctx.fillStyle = col
              ctx.beginPath()
              ctx.moveTo(indexToX(i - 1), yMap(a0))
              ctx.lineTo(indexToX(i), yMap(a1))
              ctx.lineTo(indexToX(i), yMap(b1))
              ctx.lineTo(indexToX(i - 1), yMap(b0))
              ctx.closePath()
              ctx.fill()
            }
          }
        }

        // 2. Sub-pane Hlines
        for (const hl of pine.hlines) {
          const y = yMap(hl.price)
          ctx.save()
          ctx.setLineDash([3, 3])
          ctx.strokeStyle = hl.color
          ctx.beginPath()
          ctx.moveTo(sr.x, y)
          ctx.lineTo(sr.x + sr.w, y)
          ctx.stroke()
          ctx.restore()
        }

        // 3. Sub-pane Plots (line with per-bar color, circles, histogram)
        for (const pl of pine.plots) {
          const hasPerBarCol = pl.colors && pl.colors.some(c => c != null && c !== pl.color)
          if (pl.style === 'circles') {
            const r = Math.max(1.8, pl.lineWidth)
            for (let i = start; i <= end; i++) {
              const v = pl.values[i]
              if (v == null) continue
              ctx.fillStyle = pl.colors?.[i] || pl.color
              ctx.beginPath()
              ctx.arc(indexToX(i), yMap(v), r, 0, Math.PI * 2)
              ctx.fill()
            }
          } else if (pl.style === 'histogram') {
            const zeroY = yMap(0)
            const barW = Math.max(1.5, Math.min(8, stepX * 0.6))
            for (let i = start; i <= end; i++) {
              const v = pl.values[i]
              if (v == null) continue
              const y = yMap(v)
              ctx.fillStyle = pl.colors?.[i] || pl.color
              ctx.fillRect(indexToX(i) - barW / 2, Math.min(zeroY, y), barW, Math.max(1, Math.abs(y - zeroY)))
            }
          } else if (hasPerBarCol) {
            ctx.lineWidth = pl.lineWidth
            for (let i = Math.max(start + 1, 1); i <= end; i++) {
              const v0 = pl.values[i - 1]
              const v1 = pl.values[i]
              if (v0 == null || v1 == null) continue
              ctx.strokeStyle = pl.colors?.[i] || pl.color
              ctx.beginPath()
              ctx.moveTo(indexToX(i - 1), yMap(v0))
              ctx.lineTo(indexToX(i), yMap(v1))
              ctx.stroke()
            }
          } else {
            ctx.strokeStyle = pl.color
            ctx.lineWidth = pl.lineWidth
            ctx.beginPath()
            let st = false
            for (let i = start; i <= end; i++) {
              const v = pl.values[i]
              if (v == null) { st = false; continue }
              const x = indexToX(i)
              const y = yMap(v)
              if (!st) { ctx.moveTo(x, y); st = true } else ctx.lineTo(x, y)
            }
            ctx.stroke()
          }
        }

        // 4. Sub-pane Candles / Bars (plotcandle / plotbar)
        if (pine.candles && pine.candles.length > 0) {
          const subCandleW = Math.max(2, Math.min(10, stepX * 0.62))
          for (const cs of pine.candles) {
            for (let i = start; i <= end; i++) {
              const o = cs.open[i]
              const h = cs.high[i]
              const l = cs.low[i]
              const c = cs.close[i]
              if (o == null || h == null || l == null || c == null) continue
              const x = indexToX(i)
              const yO = yMap(o)
              const yH = yMap(h)
              const yL = yMap(l)
              const yC = yMap(c)
              const borderColC = cs.borderColors[i] || '#787B86'
              const wickColC = cs.wickColors[i] || borderColC
              const bodyColC = cs.bodyColors[i] || borderColC

              ctx.strokeStyle = wickColC
              ctx.lineWidth = 1
              ctx.beginPath()
              ctx.moveTo(x, yH)
              ctx.lineTo(x, yL)
              ctx.stroke()

              if (cs.mode === 'bar') {
                const tickW = Math.max(2, subCandleW * 0.5)
                ctx.beginPath()
                ctx.moveTo(x - tickW, yO)
                ctx.lineTo(x, yO)
                ctx.moveTo(x, yC)
                ctx.lineTo(x + tickW, yC)
                ctx.stroke()
              } else {
                const top = Math.min(yO, yC)
                const bodyH = Math.max(1.2, Math.abs(yC - yO))
                ctx.fillStyle = bodyColC
                ctx.fillRect(x - subCandleW / 2, top, subCandleW, bodyH)
                ctx.strokeStyle = borderColC
                ctx.lineWidth = 0.9
                ctx.strokeRect(x - subCandleW / 2, top, subCandleW, bodyH)
              }
            }
          }
        }

        // 5. Sub-pane Divergence Lines (line.new)
        if (pine.lines && pine.lines.length > 0) {
          for (const ln of pine.lines) {
            if (ln.x2 < start && ln.x1 < start) continue
            if (ln.x1 > end && ln.x2 > end) continue
            ctx.save()
            ctx.strokeStyle = ln.color
            ctx.lineWidth = ln.width ?? 2
            if (ln.dashed) ctx.setLineDash([4, 3])
            ctx.beginPath()
            ctx.moveTo(indexToX(ln.x1), yMap(ln.y1))
            ctx.lineTo(indexToX(ln.x2), yMap(ln.y2))
            ctx.stroke()
            ctx.restore()
          }
        }

        // 6. Sub-pane Speech-Bubble Labels (label.new: 买 / 卖)
        if (pine.labels && pine.labels.length > 0) {
          ctx.font = 'bold 10.5px Inter, sans-serif'
          for (const lb of pine.labels) {
            if (lb.index < start || lb.index > end) continue
            const x = indexToX(lb.index)
            const y = yMap(lb.price)
            const tw = ctx.measureText(lb.text).width
            const bw = Math.max(20, tw + 10)
            const bh = 18
            const ptr = 4
            const bx = x - bw / 2
            const by = lb.style === 'up' ? y + ptr : y - ptr - bh
            const r = 4

            ctx.fillStyle = lb.bgColor
            ctx.beginPath()
            ctx.roundRect(bx, by, bw, bh, r)
            ctx.fill()

            // Pointer triangle
            ctx.beginPath()
            if (lb.style === 'up') {
              ctx.moveTo(x - 3.5, by + 0.5)
              ctx.lineTo(x + 3.5, by + 0.5)
              ctx.lineTo(x, y)
            } else {
              ctx.moveTo(x - 3.5, by + bh - 0.5)
              ctx.lineTo(x + 3.5, by + bh - 0.5)
              ctx.lineTo(x, y)
            }
            ctx.closePath()
            ctx.fill()

            ctx.fillStyle = lb.textColor
            ctx.textAlign = 'center'
            ctx.fillText(lb.text, x, by + 13)
          }
        }

        // 7. Sub-pane Header Summary (with dynamic hover OHLC or plot values)
        let hdrText = pine.headerSummary || sr.label
        const hIdx = hover ? Math.max(0, Math.min(bars.length - 1, hover.index)) : bars.length - 1
        if (pine.candles && pine.candles.length > 0) {
          const cs0 = pine.candles[0]
          const ho = cs0.open[hIdx]
          const hh = cs0.high[hIdx]
          const hl = cs0.low[hIdx]
          const hc = cs0.close[hIdx]
          if (ho != null && hh != null && hl != null && hc != null) {
            hdrText = `${sr.label}  O ${ho.toFixed(2)}  H ${hh.toFixed(2)}  L ${hl.toFixed(2)}  C ${hc.toFixed(2)}  ·  中轴 50.00`
          }
        } else if (pine.plots.length > 0) {
          const parts = pine.plots
            .slice(0, 4)
            .map(pl => {
              const v = pl.values[hIdx]
              return v != null ? `${pl.title} ${v.toFixed(2)}` : null
            })
            .filter(Boolean)
          if (parts.length > 0) hdrText = `${sr.label}  ·  ${parts.join('   ')}`
        }
        ctx.fillStyle = isDark ? 'rgba(226, 232, 240, 0.82)' : '#334155'
        ctx.font = '10.5px "JetBrains Mono", monospace'
        ctx.textAlign = 'left'
        ctx.fillText(hdrText, sr.x + 6, sr.y + 13)

        ctx.restore()
      }
    }

    // 11. Synchronized Crosshair + Top OHLCV Legend
    const activeIdx = hover ? Math.max(0, Math.min(bars.length - 1, hover.index)) : bars.length - 1
    const hb = bars[activeIdx]
    if (hb) {
      const chg = hb.open > 0 ? ((hb.close - hb.open) / hb.open) * 100 : 0
      const legend = `${fmtTimeLabel(hb.time, interval)}  开 ${fmtPrice(hb.open)}  高 ${fmtPrice(hb.high)}  低 ${fmtPrice(hb.low)}  收 ${fmtPrice(hb.close)} (${chg >= 0 ? '+' : ''}${chg.toFixed(2)}%)`
      ctx.font = '11px "JetBrains Mono", monospace'
      ctx.fillStyle = chg >= 0 ? bullCol : bearCol
      ctx.textAlign = 'left'
      ctx.fillText(legend, mainRect.x + 4, 17)
    }

    if (hover && hover.x >= mainRect.x && hover.x <= mainRect.x + mainRect.w) {
      ctx.save()
      ctx.setLineDash([3, 3])
      ctx.strokeStyle = isDark ? 'rgba(255,255,255,0.28)' : 'rgba(0,0,0,0.32)'
      ctx.lineWidth = 1
      ctx.beginPath()
      ctx.moveTo(hover.x, mainRect.y)
      ctx.lineTo(hover.x, size.height - layout.padBottom)
      ctx.stroke()

      if (hover.y >= mainRect.y && hover.y <= mainRect.y + mainRect.h) {
        ctx.beginPath()
        ctx.moveTo(mainRect.x, hover.y)
        ctx.lineTo(mainRect.x + mainRect.w, hover.y)
        ctx.stroke()

        // Right price pill
        const hp = scaleInfo.yToPrice(hover.y)
        ctx.setLineDash([])
        ctx.fillStyle = isDark ? '#1E242E' : '#111827'
        ctx.fillRect(mainRect.x + mainRect.w + 2, hover.y - 9, 68, 18)
        ctx.fillStyle = '#FFFFFF'
        ctx.font = '10px "JetBrains Mono", monospace'
        ctx.textAlign = 'left'
        ctx.fillText(fmtPrice(hp), mainRect.x + mainRect.w + 6, hover.y + 3)
      }
      ctx.restore()
    }
  }, [size, bars, interval, layout, scaleInfo, computed, indicators, params, structure, activePlan, pineOverlays, drawings, drawingTool, draftPoints, hover, selectedDrawingId, strategyMarkers])

  // Mouse handlers
  const handleWheel = (e: React.WheelEvent<HTMLCanvasElement>) => {
    e.preventDefault()
    if (bars.length < 20) return
    const delta = e.deltaY > 0 ? 1.12 : 0.88
    setView(v => {
      const nextCount = Math.max(24, Math.min(bars.length, Math.round(v.count * delta)))
      const rightEdge = v.start + v.count
      const nextStart = Math.max(0, Math.min(bars.length - nextCount, rightEdge - nextCount))
      return { start: nextStart, count: nextCount }
    })
  }

  const distToSegment = (px: number, py: number, x1: number, y1: number, x2: number, y2: number) => {
    const dx = x2 - x1
    const dy = y2 - y1
    const lenSq = dx * dx + dy * dy
    if (lenSq < 1e-6) return Math.hypot(px - x1, py - y1)
    const t = Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / lenSq))
    return Math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))
  }

  const hitTestDrawing = (px: number, py: number): string | null => {
    const mr = layout.mainRect
    if (py < mr.y || py > mr.y + mr.h) return null
    const tol = 10
    // Search top-most (last drawn) first
    for (let i = drawings.length - 1; i >= 0; i--) {
      const d = drawings[i]
      const pts = d.points
      if (pts.length === 0) continue
      const idx0 = resolvePointIndex(pts[0], bars)
      const x1 = scaleInfo.indexToX(idx0)
      const y1 = scaleInfo.priceToY(pts[0].price)

      if (d.tool === 'hline') {
        if (Math.abs(py - y1) <= tol) return d.id
        continue
      }
      if (d.tool === 'hray') {
        if (px >= x1 - tol && Math.abs(py - y1) <= tol) return d.id
        continue
      }
      if (d.tool === 'vline') {
        if (Math.abs(px - x1) <= tol) return d.id
        continue
      }
      if (d.tool === 'cross') {
        if (Math.abs(px - x1) <= tol || Math.abs(py - y1) <= tol) return d.id
        continue
      }
      if (pts.length >= 2) {
        const idx1 = resolvePointIndex(pts[1], bars)
        const x2 = scaleInfo.indexToX(idx1)
        const y2 = scaleInfo.priceToY(pts[1].price)
        if (d.tool === 'measure' || d.tool === 'rect' || d.tool === 'fib') {
          const left = Math.min(x1, x2) - 4
          const right = Math.max(x1, x2) + 4
          const top = Math.min(y1, y2) - 18 // include top label pill of measure box
          const bottom = Math.max(y1, y2) + 4
          if (px >= left && px <= right && py >= top && py <= bottom) return d.id
          continue
        }
        if (distToSegment(px, py, x1, y1, x2, y2) <= tol) return d.id
        if (d.tool === 'ray' || d.tool === 'extended') {
          const seg = clipLine(
            { x: x1, y: y1 },
            { x: x2, y: y2 },
            { left: mr.x, right: mr.x + mr.w, top: mr.y, bottom: mr.y + mr.h },
            d.tool === 'ray' ? 'ray' : 'extended',
          )
          if (seg && distToSegment(px, py, seg[0].x, seg[0].y, seg[1].x, seg[1].y) <= tol) return d.id
        }
        if (pts.length >= 3) {
          const idx2 = resolvePointIndex(pts[2], bars)
          const y3 = scaleInfo.priceToY(pts[2].price)
          const x3 = scaleInfo.indexToX(idx2)
          if (Math.abs(py - y3) <= tol || distToSegment(px, py, x1, y1, x3, y3) <= tol) return d.id
        }
      }
    }
    return null
  }

  const handleMouseDown = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const rect = e.currentTarget.getBoundingClientRect()
    const x = e.clientX - rect.left
    const y = e.clientY - rect.top
    const idx = Math.max(0, Math.min(bars.length - 1, scaleInfo.xToIndex(x)))
    const price = scaleInfo.yToPrice(y)

    if (drawingTool !== 'pointer') {
      if (y < layout.mainRect.y || y > layout.mainRect.y + layout.mainRect.h) return
      const meta = DRAWING_TOOL_META[drawingTool]
      const nextPts = [...draftPoints, createDrawingPoint(bars, idx, price)]
      if (nextPts.length >= meta.points) {
        onAddDrawing({
          id: `draw-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
          tool: drawingTool,
          points: nextPts,
          color: meta.defaultColor ?? '#38BDF8',
        })
        setDraftPoints([])
      } else {
        setDraftPoints(nextPts)
      }
      return
    }

    const hitId = hitTestDrawing(x, y)
    if (hitId) {
      setSelectedId(hitId)
      return
    }
    if (selectedDrawingId) {
      setSelectedId(null)
    }
    dragRef.current = { dragging: true, startX: e.clientX, origStart: view.start }
  }

  const handleMouseMove = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const rect = e.currentTarget.getBoundingClientRect()
    const x = e.clientX - rect.left
    const y = e.clientY - rect.top
    const idx = Math.max(0, Math.min(bars.length - 1, scaleInfo.xToIndex(x)))
    setHover({ x, y, index: idx })

    if (dragRef.current.dragging && drawingTool === 'pointer') {
      const dx = e.clientX - dragRef.current.startX
      const barsShift = Math.round(-dx / Math.max(scaleInfo.stepX, 2))
      setView(v => {
        const nextStart = Math.max(0, Math.min(bars.length - v.count, dragRef.current.origStart + barsShift))
        if (nextStart <= 5 && onNeedEarlierHistory && Date.now() - earlierTriggerRef.current > 1500) {
          earlierTriggerRef.current = Date.now()
          onNeedEarlierHistory()
        }
        return { ...v, start: nextStart }
      })
    }
  }

  const handleMouseUp = () => {
    dragRef.current.dragging = false
  }

  return (
    <div ref={containerRef} className="relative h-full w-full min-h-[340px] select-none overflow-hidden">
      <canvas
        ref={canvasRef}
        onWheel={handleWheel}
        onMouseDown={handleMouseDown}
        onMouseMove={handleMouseMove}
        onMouseUp={handleMouseUp}
        onMouseLeave={() => {
          dragRef.current.dragging = false
          setHover(null)
        }}
        className="block h-full w-full"
        style={{ cursor: drawingTool === 'pointer' ? 'crosshair' : 'cell' }}
      />
      {pineOverlays.map(p =>
        p.hud ? (
          <div
            key={`${p.scriptId}-hud`}
            className="pointer-events-none absolute right-[104px] top-3 z-10 w-[238px] overflow-hidden rounded-lg border border-white/15 shadow-2xl backdrop-blur-md" style={{ backgroundColor: "rgba(11, 14, 20, 0.94)" }}
          >
            <div className="flex items-center justify-between bg-[#161B26] px-2.5 py-1.5 text-[10px] font-semibold tracking-wide text-[#94A3B8]">
              <span>{p.hud.headerLeft}</span>
              <span className="font-mono text-[#CBD5E1]">{p.hud.headerRight}</span>
            </div>
            <div
              className="px-2.5 py-2 text-center font-mono text-base font-extrabold tracking-wide"
              style={{ backgroundColor: p.hud.bannerBg, color: p.hud.bannerTextColor }}
            >
              {p.hud.bannerText}
            </div>
            <div className="border-b border-white/10 bg-[#121621] py-1 text-center text-[10px] text-[#94A3B8]">
              {p.hud.bannerSub}
            </div>
            <div className="divide-y divide-white/[0.06] px-2.5 py-1 text-[10.5px]">
              {p.hud.rows.map(row => (
                <div key={row.label} className="flex items-center justify-between gap-2 py-1">
                  <span className="text-[#8B949E]">{row.label}</span>
                  <span
                    className="truncate font-mono font-medium"
                    style={{ color: row.valueColor || '#E0E3EB' }}
                  >
                    {row.value}
                  </span>
                </div>
              ))}
            </div>
          </div>
        ) : null,
      )}
      {selectedDrawingId && drawingTool === 'pointer' && (() => {
        const sel = drawings.find(d => d.id === selectedDrawingId)
        if (!sel) return null
        const label = DRAWING_TOOL_META[sel.tool]?.label ?? sel.tool
        return (
          <div className="absolute left-1/2 top-3 z-20 flex -translate-x-1/2 items-center gap-2 rounded-lg border border-sky-400/50 bg-[#0D131F]/95 px-3 py-1.5 text-[11px] shadow-xl backdrop-blur">
            <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: sel.color }} />
            <span className="font-medium text-foreground">已选中：{label}</span>
            {onDeleteDrawing && (
              <button
                type="button"
                onClick={() => {
                  onDeleteDrawing(sel.id)
                  setSelectedId(null)
                }}
                className="rounded border border-danger/50 bg-danger/15 px-2 py-0.5 font-semibold text-danger hover:bg-danger/25"
              >
                删除此划线 (Del)
              </button>
            )}
            <button
              type="button"
              onClick={() => setSelectedId(null)}
              className="rounded border border-border px-1.5 py-0.5 text-secondary hover:text-foreground"
            >
              取消
            </button>
          </div>
        )
      })()}
      {drawingTool !== 'pointer' && (
        <div className="pointer-events-none absolute left-3 top-8 rounded-md border border-sky-400/40 bg-base/90 px-2.5 py-1 text-[11px] text-sky-300">
          画线模式：{DRAWING_TOOL_META[drawingTool].label}（已点 {draftPoints.length}/{DRAWING_TOOL_META[drawingTool].points} 处 · 按 Esc 退出）
        </div>
      )}
    </div>
  )
}
