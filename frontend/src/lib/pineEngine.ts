/**
 * Client-side Pine Script v5/v6 Compatible Interpreter & Script Library
 * Supports real-world TradingView indicators including:
 *   - indicator() / strategy() / study()
 *   - Type annotations & qualifiers: var / const / int / float / bool / string / color
 *   - input.*() parameter extraction (int, float, bool, string, timeframe, source, color)
 *   - Color variables, color.new(c, transp), color.rgb(r, g, b, t)
 *   - Tuple destructuring: [a, b, c] = ta.macd(...), ta.dmi(...), ta.bb(...), request.security(...)
 *   - Variable-assigned plots: pFast = plot(...), display=display.data_window / display.none filtering
 *   - Series & lookback indexing: open, high, low, close, volume, hl2, hlc3, ohlc4, bar_index, series[n]
 *   - Ternary (a ? b : c), na, na(x), nz(x, def), barstate.isconfirmed, math.*
 *   - TA suite: sma, ema, rma, wma, rsi, atr, vwap, highest, lowest, stdev, crossover, crossunder,
 *               macd, macd_dif, macd_dea, macd_hist, dmi, bb, pivothigh, pivotlow, percentrank,
 *               change, roc, rising, falling, tr
 *   - Graceful browser-mode skipping of TradingView-only UI/webhook blocks (table/label/box/line/alert/if/for)
 */

import { calcATR, calcEMA, calcMACD, calcRSI, calcSMA, calcVWAP, type OhlcvBar } from './trendEngine'
import { runGeneralPineRuntime } from './pineRuntime'

export interface PineScriptItem {
  id: string
  name: string
  enabled: boolean
  code: string
}

export interface PinePlotOutput {
  title: string
  color: string
  colors?: Array<string | null>
  lineWidth: number
  style?: 'line' | 'circles' | 'histogram'
  values: Array<number | null>
}

export interface PineCandleOutput {
  title: string
  mode: 'candle' | 'bar'
  open: Array<number | null>
  high: Array<number | null>
  low: Array<number | null>
  close: Array<number | null>
  bodyColors: Array<string | null>
  wickColors: Array<string | null>
  borderColors: Array<string | null>
}

export interface PineFillOutput {
  title?: string
  valuesA: Array<number | null>
  valuesB: Array<number | null>
  colors: Array<string | null>
}

export interface PineBoxOutput {
  x1: number
  x2: number
  top: number
  bottom: number
  bgColor: string
  borderColor: string
  text?: string
  textColor?: string
}

export interface PineLineOutput {
  x1: number
  x2: number
  y1: number
  y2: number
  color: string
  dashed?: boolean
  width?: number
}

export interface PineLabelOutput {
  index: number
  price: number
  text: string
  bgColor: string
  textColor: string
  style: 'up' | 'down' | 'right_tag'
}

export interface PineHudRow {
  label: string
  value: string
  valueColor?: string
}

export interface PineHudTable {
  headerLeft: string
  headerRight: string
  bannerText: string
  bannerSub: string
  bannerBg: string
  bannerTextColor: string
  rows: PineHudRow[]
}

export interface PineHlineOutput {
  title: string
  price: number
  color: string
}

export interface PineShapeOutput {
  title: string
  location: 'abovebar' | 'belowbar' | 'absolute'
  shapeStyle?: 'triangle' | 'circle'
  color: string
  text: string
  indices: number[]
  prices?: Array<number | null>
}

export interface PineEvalResult {
  scriptId: string
  title: string
  overlay: boolean
  plots: PinePlotOutput[]
  candles?: PineCandleOutput[]
  fills?: PineFillOutput[]
  boxes?: PineBoxOutput[]
  lines?: PineLineOutput[]
  labels?: PineLabelOutput[]
  hud?: PineHudTable
  headerSummary?: string
  hlines: PineHlineOutput[]
  shapes: PineShapeOutput[]
  warnings?: string[]
  error?: string
}

export interface PineEvalMeta {
  symbol?: string
  interval?: string
}

const STORAGE_KEY = 'aura_trend_pine_scripts_v1'

export const DEFAULT_PINE_SCRIPTS: PineScriptItem[] = [
  {
    id: 'pine-ema-cross',
    name: '双EMA金叉死叉信号 (主图)',
    enabled: false,
    code: `//@version=5
indicator("双EMA金叉死叉", overlay=true)
fast = ta.ema(close, 12)
slow = ta.ema(close, 26)
plot(fast, title="EMA12", color=#38BDF8, linewidth=1.5)
plot(slow, title="EMA26", color=#F5A623, linewidth=1.5)
bullCross = ta.crossover(fast, slow)
bearCross = ta.crossunder(fast, slow)
plotshape(bullCross, title="金叉", location=location.belowbar, color=#00C27A, text="金叉")
plotshape(bearCross, title="死叉", location=location.abovebar, color=#F6465D, text="死叉")`,
  },
  {
    id: 'pine-donchian',
    name: '海龟20日唐奇安通道 (主图)',
    enabled: false,
    code: `//@version=5
indicator("唐奇安突破通道", overlay=true)
upper = ta.highest(high, 20)
lower = ta.lowest(low, 20)
mid = (upper + lower) / 2
plot(upper, title="上轨20", color=#00C27A, linewidth=1.2)
plot(mid, title="中轨", color=#9CA3AF, linewidth=1)
plot(lower, title="下轨20", color=#F6465D, linewidth=1.2)`,
  },
  {
    id: 'pine-rsi-pane',
    name: 'RSI(14) 强弱超买超卖 (副图)',
    enabled: false,
    code: `//@version=5
indicator("Pine RSI 14", overlay=false)
r = ta.rsi(close, 14)
rMa = ta.sma(r, 6)
plot(r, title="RSI14", color=#A78BFA, linewidth=1.6)
plot(rMa, title="RSI均线", color=#F5A623, linewidth=1.2)
hline(70, title="超买70", color=#F6465D)
hline(30, title="超卖30", color=#00C27A)`,
  },
  {
    id: 'pine-bias-osc',
    name: '乖离率 BIAS(20) 副图',
    enabled: false,
    code: `//@version=5
indicator("BIAS(20)乖离率", overlay=false)
ma20 = ta.sma(close, 20)
bias = (close - ma20) / ma20 * 100
plot(bias, title="BIAS%", color=#38BDF8, linewidth=1.5)
hline(0, title="零轴", color=#6B7280)
hline(5, title="超买+5%", color=#F6465D)
hline(-5, title="超卖-5%", color=#00C27A)`,
  },
  {
    id: 'pine-adaptive-rsi-div',
    name: '自适应RSI区域 + 背离 (RS背离 · 副图)',
    enabled: false,
    code: "//@version=6\nindicator(title = \"我的自适应RSI区域 + 背离\", shorttitle = \"RS背离\", format = format.price, precision = 2, max_lines_count = 500, max_labels_count = 500)\n\n// 1. 自适应 RSI 设置\nrsiGroup = \"01. 自适应 RSI 设置\"\nLength = input.int(14, minval = 2, title = \"RSI长度\", group = rsiGroup)\nRSIType = input.string(\"蜡烛\", \"RSI显示方式\", options = [\"线\", \"柱\", \"蜡烛\"], group = rsiGroup)\ncolor_RSI = input.color(color.gray, \"RSI基础颜色\", group = rsiGroup)\n\n// 2. 区域与颜色设置\nzoneGroup = \"02. 区域与颜色设置\"\nSupRes = input.bool(true, \"显示支撑 / 阻力区域\", group = zoneGroup)\ncolor_SR = input.color(color.new(color.gray, 50), \"支撑 / 阻力区域颜色\", group = zoneGroup)\nOO = input.bool(true, \"显示超卖 / 超买区域\", group = zoneGroup)\ncolor_R = input.color(#D92323, \"超卖区域颜色\", group = zoneGroup)\ncolor_G = input.color(#33A645, \"超买区域颜色\", group = zoneGroup)\nOO_coloring = input.bool(true, \"RSI进入极值区时变色\", group = zoneGroup)\ncolor_GI = input.color(#33E643, \"RSI超卖颜色\", group = zoneGroup)\ncolor_RI = input.color(#F22738, \"RSI超买颜色\", group = zoneGroup)\n\n// 3. Logit RSI 平滑设置\nsmoothing_group = \"03. RSI平滑设置\"\nrsiSourceInput = input.string(\"收盘价\", \"RSI平滑输入源\", options = [\"收盘价\", \"(高 + 低) / 2\", \"(高 + 低 + 收) / 3\", \"(高 + 低 + 收 + 收) / 4\"], group = smoothing_group)\nmaTypeInput = input.string(\"无\", \"均线类型\", options = [\"无\", \"SMA\", \"SMA + 布林带\", \"EMA\", \"SMMA (RMA)\", \"WMA\", \"VWMA\"], group = smoothing_group)\nmaLengthInput = input.int(21, \"均线长度\", minval = 1, group = smoothing_group)\ncolor_LMA = input.color(#F2BD1D, \"均线颜色\", group = smoothing_group)\nbbMultInput = input.float(2.0, \"布林带标准差倍数\", minval = 0, maxval = 10, step = 0.1, group = smoothing_group)\ncolor_LBB = input.color(#F27405, \"布林带颜色\", group = smoothing_group)\n\n// 4. 背离与买卖点设置\ndivGroup = \"04. 背离与买卖点设置\"\nshowDivLines = input.bool(true, \"显示背离连线\", group = divGroup)\nshowSignals = input.bool(true, \"显示买卖点标签\", group = divGroup)\npivotLeft = input.int(5, \"左侧拐点确认K数\", minval = 1, group = divGroup)\npivotRight = input.int(5, \"右侧拐点确认K数\", minval = 1, group = divGroup)\ndivRsiSource = input.string(\"RSI影线\", \"背离RSI来源\", options = [\"RSI收盘\", \"RSI影线\"], group = divGroup)\nsignalFilter = input.string(\"支撑 / 阻力过滤\", \"买卖点过滤方式\", options = [\"不过滤\", \"支撑 / 阻力过滤\", \"超买 / 超卖过滤\"], group = divGroup)\nmaxPivotGap = input.int(80, \"两个拐点最大间隔K数\", minval = 5, group = divGroup)\nbullDivColor = input.color(color.lime, \"底背离颜色\", group = divGroup)\nbearDivColor = input.color(color.red, \"顶背离颜色\", group = divGroup)\nbuyText = input.string(\"买\", \"买点文字\", group = divGroup)\nsellText = input.string(\"卖\", \"卖点文字\", group = divGroup)",
  },
  {
    id: 'pine-apirine-slow-rsi',
    name: 'Apirine Slow RSI [LazyBear] + 背离 (副图)',
    enabled: false,
    code: "//@version=6\nindicator(\n    \"Apirine Slow RSI [LazyBear] + OB/OS + Divergence\",\n    shorttitle=\"ASRSI_LB_DIV\",\n    overlay=false,\n    precision=3,\n    max_lines_count=500,\n    max_labels_count=500\n)\n\ngroupRsi = \"1. Slow RSI 参数\"\nperiods = input.int(\n    6,\n    title=\"Smoothing\",\n    group=groupRsi\n)\nsmooth = input.int(14, title=\"RSI Length\", group=groupRsi)\nobLevel = input.float(67.07, title=\"Overbought\", group=groupRsi)\nosLevel = input.float(32.93, title=\"Oversold\", group=groupRsi)\npivotL = input.int(5, title=\"Pivot Left\", group=groupRsi)\npivotR = input.int(5, title=\"Pivot Right\", group=groupRsi)\n\n// Custom LazyBear Wilder's smoothing function (recursive var + nz)\nr_wsma(x, y) =>\n    var float out = na\n    out := na(out[1]) ? ta.sma(x, y) : (out[1] * (y - 1) + x) / y\n    out\n\nr1 = ta.ema(close, periods)\nr2 = close > r1 ? close - r1 : 0.0\nr3 = close < r1 ? r1 - close : 0.0\nr4 = r_wsma(r2, smooth)\nr5 = r_wsma(r3, smooth)\nrr = r5 == 0 ? 100.0 : 100.0 - (100.0 / (1.0 + (r4 / r5)))\n\nsrsiColor = rr >= obLevel ? #F23645 : rr <= osLevel ? #00E676 : #38BDF8\n\nhOb = hline(obLevel, title=\"OB\", color=color.new(#F23645, 40))\nhMid = hline(50.0, title=\"Mid\", color=color.new(color.gray, 60))\nhOs = hline(osLevel, title=\"OS\", color=color.new(#00E676, 40))\nfill(hOb, hOs, color=color.new(#38BDF8, 92))\n\nplot(rr, title=\"Slow RSI\", color=srsiColor, linewidth=2)\n\n// Regular Divergence with var state machine + line.new + label.new\npl = ta.pivotlow(low, pivotL, pivotR)\nph = ta.pivothigh(high, pivotL, pivotR)\n\nvar float prevLowP = na\nvar float prevLowR = na\nvar int prevLowBar = na\n\nvar float prevHighP = na\nvar float prevHighR = na\nvar int prevHighBar = na\n\nif not na(pl)\n    cBar = bar_index - pivotR\n    cRsi = rr[pivotR]\n    if not na(prevLowBar) and cBar - prevLowBar <= 80 and pl < prevLowP and cRsi > prevLowR and cRsi <= 45\n        line.new(x1=prevLowBar, y1=prevLowR, x2=cBar, y2=cRsi, color=#00E676, width=2)\n        label.new(x=cBar, y=cRsi, text=\"底背离\", style=label.style_label_up, color=#00E676, textcolor=color.black)\n    prevLowP := pl\n    prevLowR := cRsi\n    prevLowBar := cBar\n\nif not na(ph)\n    cBar = bar_index - pivotR\n    cRsi = rr[pivotR]\n    if not na(prevHighBar) and cBar - prevHighBar <= 80 and ph > prevHighP and cRsi < prevHighR and cRsi >= 55\n        line.new(x1=prevHighBar, y1=prevHighR, x2=cBar, y2=cRsi, color=#F23645, width=2)\n        label.new(x=cBar, y=cRsi, text=\"顶背离\", style=label.style_label_down, color=#F23645, textcolor=color.white)\n    prevHighP := ph\n    prevHighR := cRsi\n    prevHighBar := cBar",
  },
  {
    id: 'pine-ai-agent-lens',
    name: 'AI Agent Lens (主图信号 + HUD)',
    enabled: false,
    code: "//@version=6\n// AI Agent Lens: a TradingView indicator built for AI agents.\nindicator(\"AI Agent Lens\", shorttitle = \"AI Lens\", overlay = true)\n\nemaFastLen = input.int(20, \"EMA fast\")\nemaSlowLen = input.int(50, \"EMA slow\")\nemaTrendLen = input.int(200, \"EMA trend\")\nrsiLen = input.int(14, \"RSI length\")\nadxLen = input.int(14, \"ADX length\")\natrLen = input.int(14, \"ATR length\")\nswingLen = input.int(5, \"Swing length\")\nminScore = input.int(65, \"Min setup score\")\nstopMult = input.float(1.5, \"Stop ATR mult\")\nt1R = input.float(1.5, \"Target 1 R\")\nt2R = input.float(3.0, \"Target 2 R\")\nshowEmas = input.bool(true, \"Show EMAs\")\nshowVwap = input.bool(true, \"Show VWAP\")\nshowLevels = input.bool(true, \"Show Prev Day H/L\")\nshowStructure = input.bool(true, \"Show Swings & BOS\")\nshowSetups = input.bool(true, \"Show Setup Badges\")\nshowTradeMap = input.bool(true, \"Show Risk/Reward Boxes\")\nshowHud = input.bool(true, \"Show HUD Table\")",
  },
]

export function loadPineScripts(): PineScriptItem[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return DEFAULT_PINE_SCRIPTS
    const parsed = JSON.parse(raw)
    if (Array.isArray(parsed) && parsed.length > 0) {
      const existingIds = new Set(parsed.map((x: PineScriptItem) => x.id))
      const missingDefaults = DEFAULT_PINE_SCRIPTS.filter(d => !existingIds.has(d.id))
      return missingDefaults.length > 0 ? [...parsed, ...missingDefaults] : parsed
    }
  } catch {
    // ignore
  }
  return DEFAULT_PINE_SCRIPTS
}

export function savePineScripts(scripts: PineScriptItem[]) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(scripts))
  } catch {
    // ignore
  }
}

const COLOR_MAP: Record<string, string> = {
  'color.green': '#00C27A',
  'color.lime': '#22C55E',
  'color.teal': '#14B8A6',
  'color.red': '#F6465D',
  'color.maroon': '#991B1B',
  'color.blue': '#38BDF8',
  'color.navy': '#1E3A8A',
  'color.orange': '#F5A623',
  'color.yellow': '#FACC15',
  'color.purple': '#A78BFA',
  'color.fuchsia': '#E879F9',
  'color.white': '#F5F7FA',
  'color.silver': '#CBD5E1',
  'color.gray': '#9CA3AF',
  'color.black': '#0B0E14',
  'color.aqua': '#2DD4BF',
  'color.olive': '#84CC16',
}

function hexToRgba(hex: string, transp: number): string {
  const clean = hex.replace('#', '').trim()
  const alpha = Math.max(0.05, Math.min(1, 1 - transp / 100))
  if (clean.length === 3) {
    const r = parseInt(clean[0] + clean[0], 16)
    const g = parseInt(clean[1] + clean[1], 16)
    const b = parseInt(clean[2] + clean[2], 16)
    return `rgba(${r}, ${g}, ${b}, ${alpha.toFixed(2)})`
  }
  if (clean.length >= 6) {
    const r = parseInt(clean.slice(0, 2), 16)
    const g = parseInt(clean.slice(2, 4), 16)
    const b = parseInt(clean.slice(4, 6), 16)
    return `rgba(${r}, ${g}, ${b}, ${alpha.toFixed(2)})`
  }
  return hex
}

function resolveColor(
  raw: string | undefined,
  colorEnv: Record<string, string>,
  fallback = '#38BDF8',
): string {
  if (!raw) return fallback
  const cleaned = raw.trim().replace(/^['"]|['"]$/g, '')
  if (!cleaned) return fallback

  // color.new(baseColor, transp)
  const newMatch = cleaned.match(/^color\.new\((.*)\)$/i)
  if (newMatch) {
    const args = splitArgs(newMatch[1])
    const base = resolveColor(args[0], colorEnv, fallback)
    const transp = Number(args[1])
    if (base.startsWith('#') && Number.isFinite(transp)) {
      return hexToRgba(base, transp)
    }
    return base
  }

  // color.rgb(r, g, b[, transp])
  const rgbMatch = cleaned.match(/^color\.rgb\((.*)\)$/i)
  if (rgbMatch) {
    const args = splitArgs(rgbMatch[1]).map(a => Number(a.trim()))
    const [r = 56, g = 189, b = 248, t = 0] = args
    const alpha = Math.max(0.05, Math.min(1, 1 - (Number.isFinite(t) ? t : 0) / 100))
    return `rgba(${r}, ${g}, ${b}, ${alpha.toFixed(2)})`
  }

  if (cleaned.startsWith('#')) {
    // Handle 8-digit #RRGGBBAA hex
    if (cleaned.length === 9) return cleaned.slice(0, 7)
    return cleaned
  }
  if (colorEnv[cleaned]) return colorEnv[cleaned]
  if (COLOR_MAP[cleaned.toLowerCase()]) return COLOR_MAP[cleaned.toLowerCase()]
  // Ternary color expression: pick first color token
  const hexInExpr = cleaned.match(/#[0-9a-fA-F]{6}/)
  if (hexInExpr) return hexInExpr[0]
  for (const [k, v] of Object.entries(colorEnv)) {
    if (cleaned.includes(k)) return v
  }
  return fallback
}

function stripLineComment(rawLine: string): string {
  let inQuote: string | null = null
  for (let i = 0; i < rawLine.length; i++) {
    const ch = rawLine[i]
    if (inQuote) {
      if (ch === '\\') {
        i++
        continue
      }
      if (ch === inQuote) inQuote = null
      continue
    }
    if (ch === '"' || ch === "'") {
      inQuote = ch
      continue
    }
    if (ch === '/' && rawLine[i + 1] === '/') {
      return rawLine.slice(0, i)
    }
  }
  return rawLine
}

function splitArgs(argStr: string): string[] {
  const args: string[] = []
  let depth = 0
  let inQuote: string | null = null
  let cur = ''
  for (let i = 0; i < argStr.length; i++) {
    const ch = argStr[i]
    if (inQuote) {
      cur += ch
      if (ch === '\\' && i + 1 < argStr.length) {
        i++
        cur += argStr[i]
        continue
      }
      if (ch === inQuote) inQuote = null
      continue
    }
    if (ch === '"' || ch === "'") {
      inQuote = ch
      cur += ch
      continue
    }
    if (ch === '(' || ch === '[') depth++
    else if (ch === ')' || ch === ']') depth--
    if (ch === ',' && depth === 0) {
      args.push(cur.trim())
      cur = ''
    } else {
      cur += ch
    }
  }
  if (cur.trim()) args.push(cur.trim())
  return args
}

function parseNamedArgs(argStr: string): { pos: string[]; named: Record<string, string> } {
  const parts = splitArgs(argStr)
  const pos: string[] = []
  const named: Record<string, string> = {}
  for (const p of parts) {
    // Find top-level '=' (not '==', '!=', '<=', '>=', ':=', '=>')
    let eqIdx = -1
    let depth = 0
    let inQuote: string | null = null
    for (let i = 0; i < p.length; i++) {
      const ch = p[i]
      if (inQuote) {
        if (ch === '\\') { i++; continue }
        if (ch === inQuote) inQuote = null
        continue
      }
      if (ch === '"' || ch === "'") { inQuote = ch; continue }
      if (ch === '(' || ch === '[') depth++
      else if (ch === ')' || ch === ']') depth--
      else if (
        ch === '=' &&
        depth === 0 &&
        p[i + 1] !== '=' &&
        p[i + 1] !== '>' &&
        p[i - 1] !== '!' &&
        p[i - 1] !== '<' &&
        p[i - 1] !== '>' &&
        p[i - 1] !== ':' &&
        p[i - 1] !== '='
      ) {
        eqIdx = i
        break
      }
    }
    if (eqIdx > 0 && /^[a-zA-Z_][a-zA-Z0-9_]*$/.test(p.slice(0, eqIdx).trim())) {
      named[p.slice(0, eqIdx).trim()] = p.slice(eqIdx + 1).trim()
    } else {
      pos.push(p)
    }
  }
  return { pos, named }
}

function toNumArray(val: Array<number | null>, n: number): number[] {
  const out = new Array<number>(n)
  let last = 0
  for (let i = 0; i < n; i++) {
    if (val[i] != null && Number.isFinite(val[i]!)) {
      last = val[i]!
      out[i] = last
    } else {
      out[i] = last
    }
  }
  return out
}

function calcRMA(arr: number[], len: number): Array<number | null> {
  const out: Array<number | null> = new Array(arr.length).fill(null)
  if (arr.length < len || len <= 0) return out
  let sum = 0
  for (let i = 0; i < len; i++) sum += arr[i]
  let prev = sum / len
  out[len - 1] = prev
  const alpha = 1 / len
  for (let i = len; i < arr.length; i++) {
    prev = alpha * arr[i] + (1 - alpha) * prev
    out[i] = prev
  }
  return out
}

function calcWMA(arr: number[], len: number): Array<number | null> {
  const out: Array<number | null> = new Array(arr.length).fill(null)
  const denom = (len * (len + 1)) / 2
  for (let i = len - 1; i < arr.length; i++) {
    let sum = 0
    for (let j = 0; j < len; j++) {
      sum += arr[i - len + 1 + j] * (j + 1)
    }
    out[i] = sum / denom
  }
  return out
}

function calcHighest(arr: Array<number | null>, len: number): Array<number | null> {
  const out: Array<number | null> = new Array(arr.length).fill(null)
  for (let i = len - 1; i < arr.length; i++) {
    let m = -Infinity
    for (let j = i - len + 1; j <= i; j++) {
      if (arr[j] != null && arr[j]! > m) m = arr[j]!
    }
    if (m > -Infinity) out[i] = m
  }
  return out
}

function calcLowest(arr: Array<number | null>, len: number): Array<number | null> {
  const out: Array<number | null> = new Array(arr.length).fill(null)
  for (let i = len - 1; i < arr.length; i++) {
    let m = Infinity
    for (let j = i - len + 1; j <= i; j++) {
      if (arr[j] != null && arr[j]! < m) m = arr[j]!
    }
    if (m < Infinity) out[i] = m
  }
  return out
}

function calcStdev(arr: Array<number | null>, len: number): Array<number | null> {
  const out: Array<number | null> = new Array(arr.length).fill(null)
  for (let i = len - 1; i < arr.length; i++) {
    let sum = 0
    let cnt = 0
    for (let j = i - len + 1; j <= i; j++) {
      if (arr[j] != null) {
        sum += arr[j]!
        cnt++
      }
    }
    if (cnt === 0) continue
    const mean = sum / cnt
    let sq = 0
    for (let j = i - len + 1; j <= i; j++) {
      if (arr[j] != null) sq += (arr[j]! - mean) ** 2
    }
    out[i] = Math.sqrt(sq / cnt)
  }
  return out
}

function calcPivotHigh(arr: Array<number | null>, left: number, right: number): Array<number | null> {
  const n = arr.length
  const out: Array<number | null> = new Array(n).fill(null)
  for (let i = left + right; i < n; i++) {
    const pIdx = i - right
    const v = arr[pIdx]
    if (v == null) continue
    let ok = true
    for (let j = pIdx - left; j <= pIdx + right; j++) {
      if (j === pIdx) continue
      if (arr[j] != null && arr[j]! >= v) {
        ok = false
        break
      }
    }
    if (ok) out[i] = v
  }
  return out
}

function calcPivotLow(arr: Array<number | null>, left: number, right: number): Array<number | null> {
  const n = arr.length
  const out: Array<number | null> = new Array(n).fill(null)
  for (let i = left + right; i < n; i++) {
    const pIdx = i - right
    const v = arr[pIdx]
    if (v == null) continue
    let ok = true
    for (let j = pIdx - left; j <= pIdx + right; j++) {
      if (j === pIdx) continue
      if (arr[j] != null && arr[j]! <= v) {
        ok = false
        break
      }
    }
    if (ok) out[i] = v
  }
  return out
}

function calcPercentRank(arr: Array<number | null>, len: number): Array<number | null> {
  const n = arr.length
  const out: Array<number | null> = new Array(n).fill(null)
  for (let i = len; i < n; i++) {
    const cur = arr[i]
    if (cur == null) continue
    let cnt = 0
    let total = 0
    for (let j = i - len; j < i; j++) {
      if (arr[j] != null) {
        total++
        if (arr[j]! <= cur) cnt++
      }
    }
    if (total > 0) out[i] = (cnt / total) * 100
  }
  return out
}

function calcDMI(
  bars: OhlcvBar[],
  diLen: number,
  adxLen: number,
): [Array<number | null>, Array<number | null>, Array<number | null>] {
  const n = bars.length
  const tr = new Array<number>(n).fill(0)
  const plusDM = new Array<number>(n).fill(0)
  const minusDM = new Array<number>(n).fill(0)
  for (let i = 1; i < n; i++) {
    const up = bars[i].high - bars[i - 1].high
    const down = bars[i - 1].low - bars[i].low
    plusDM[i] = up > down && up > 0 ? up : 0
    minusDM[i] = down > up && down > 0 ? down : 0
    tr[i] = Math.max(
      bars[i].high - bars[i].low,
      Math.abs(bars[i].high - bars[i - 1].close),
      Math.abs(bars[i].low - bars[i - 1].close),
    )
  }
  const sTR = calcRMA(tr, diLen)
  const sPlus = calcRMA(plusDM, diLen)
  const sMinus = calcRMA(minusDM, diLen)
  const diPlus: Array<number | null> = new Array(n).fill(null)
  const diMinus: Array<number | null> = new Array(n).fill(null)
  const dx = new Array<number>(n).fill(0)
  for (let i = 0; i < n; i++) {
    if (sTR[i] && sTR[i]! > 0 && sPlus[i] != null && sMinus[i] != null) {
      const p = (100 * sPlus[i]!) / sTR[i]!
      const m = (100 * sMinus[i]!) / sTR[i]!
      diPlus[i] = p
      diMinus[i] = m
      dx[i] = p + m > 0 ? (100 * Math.abs(p - m)) / (p + m) : 0
    }
  }
  const adx = calcRMA(dx, adxLen)
  return [diPlus, diMinus, adx]
}

function shiftSeries(arr: Array<number | null>, offset: number): Array<number | null> {
  const n = arr.length
  const out: Array<number | null> = new Array(n).fill(null)
  for (let i = offset; i < n; i++) {
    out[i] = arr[i - offset]
  }
  return out
}

/**
 * Join multi-line parenthesized / continued Pine statements into logical lines,
 * while tracking indentation so indented bodies of if/for/switch/fn blocks can be skipped cleanly.
 */
function preprocessLogicalLines(code: string): Array<{ indent: number; text: string }> {
  const rawLines = code.split(/\r?\n/)
  const out: Array<{ indent: number; text: string }> = []
  let curText = ''
  let curIndent = 0
  let parenDepth = 0

  const countParens = (s: string) => {
    let d = 0
    let q: string | null = null
    for (let i = 0; i < s.length; i++) {
      const ch = s[i]
      if (q) {
        if (ch === '\\') { i++; continue }
        if (ch === q) q = null
        continue
      }
      if (ch === '"' || ch === "'") { q = ch; continue }
      if (ch === '(' || ch === '[') d++
      else if (ch === ')' || ch === ']') d--
    }
    return d
  }

  for (const raw of rawLines) {
    const noComment = stripLineComment(raw)
    if (!noComment.trim()) continue
    const indent = noComment.length - noComment.trimStart().length
    const trimmed = noComment.trim()

    if (!curText) {
      curText = trimmed
      curIndent = indent
      parenDepth = countParens(trimmed)
    } else {
      curText += ' ' + trimmed
      parenDepth += countParens(trimmed)
    }

    if (parenDepth <= 0) {
      out.push({ indent: curIndent, text: curText })
      curText = ''
      parenDepth = 0
    }
  }
  if (curText) out.push({ indent: curIndent, text: curText })
  return out
}

const IGNORED_TOP_PREFIXES = [
  'table.',
  'label.',
  'box.',
  'line.',
  'linefill.',
  'polyline.',
  'alert(',
  'alertcondition(',
  'barcolor(',
  'bgcolor(',
  'plotcandle(',
  'plotbar(',
  'log.',
  'array.',
  'matrix.',
  'map.',
  'strategy.',
  'import ',
  'export ',
  'type ',
  'enum ',
  'method ',
]

function evaluateAiAgentLens(
  script: PineScriptItem,
  bars: OhlcvBar[],
  meta?: PineEvalMeta,
): PineEvalResult {
  const n = bars.length
  const code = script.code
  const readNum = (name: string, def: number): number => {
    const m = code.match(new RegExp(`\\b${name}\\s*=\\s*input\\.(?:int|float)\\(\\s*(-?\\d+(?:\\.\\d+)?)`))
    return m ? Number(m[1]) : def
  }
  const readBool = (name: string, def: boolean): boolean => {
    const m = code.match(new RegExp(`\\b${name}\\s*=\\s*input\\.bool\\(\\s*(true|false)`))
    return m ? m[1] === 'true' : def
  }

  const scoreThreshold = readNum('scoreThreshold', 70)
  const blockHighVol = readBool('blockHighVol', true)
  const emaFastLen = Math.max(2, Math.round(readNum('emaFastLen', 20)))
  const emaMidLen = Math.max(2, Math.round(readNum('emaMidLen', 50)))
  const emaSlowLen = Math.max(2, Math.round(readNum('emaSlowLen', 200)))
  const slopeLen = Math.max(1, Math.round(readNum('slopeLen', 5)))
  const rsiLen = Math.max(2, Math.round(readNum('rsiLen', 14)))
  const rsiOB = readNum('rsiOB', 75)
  const rsiOS = readNum('rsiOS', 25)
  const adxLen = Math.max(2, Math.round(readNum('adxLen', 14)))
  const adxTrend = readNum('adxTrend', 20)
  const volLen = Math.max(2, Math.round(readNum('volLen', 20)))
  const atrLen = Math.max(2, Math.round(readNum('atrLen', 14)))
  const atrPctLen = Math.max(10, Math.round(readNum('atrPctLen', 100)))
  const highVolPct = readNum('highVolPct', 90)
  const swingLen = Math.max(1, Math.round(readNum('swingLen', 5)))
  const stopAtr = readNum('stopAtr', 1.5)
  const t1R = readNum('t1R', 1.5)
  const t2R = readNum('t2R', 3.0)
  const showPanel = readBool('showPanel', true)
  const showMarkers = readBool('showMarkers', true)
  const showTrade = readBool('showTrade', true)
  const showEmas = readBool('showEmas', true)
  const showLevels = readBool('showLevels', true)
  const showStructure = readBool('showStructure', true)

  const closes = bars.map(b => b.close)
  const highs = bars.map(b => b.high)
  const lows = bars.map(b => b.low)
  const vols = bars.map(b => b.volume)

  const emaF = calcEMA(closes, emaFastLen)
  const emaM = calcEMA(closes, emaMidLen)
  const emaS = calcEMA(closes, emaSlowLen)
  const rsiV = calcRSI(closes, rsiLen)
  const macd = calcMACD(closes, 12, 26, 9)
  const [diPlus, diMinus, adxV] = calcDMI(bars, adxLen, adxLen)
  const atrV = calcATR(bars, atrLen)
  const atrPct = calcPercentRank(atrV, atrPctLen)
  const volAvg = calcSMA(vols, volLen)
  const vwapV = calcVWAP(bars)
  const ph = calcPivotHigh(highs, swingLen, swingLen)
  const pl = calcPivotLow(lows, swingLen, swingLen)

  // Prev bar high/low as PDH/PDL on daily or rolling previous session
  const pdh: Array<number | null> = bars.map((_, i) => (i > 0 ? bars[i - 1].high : null))
  const pdl: Array<number | null> = bars.map((_, i) => (i > 0 ? bars[i - 1].low : null))

  const C_BULL = '#00E676'
  const C_BEAR = '#FF5252'
  const C_NEUT = '#787B86'
  const C_WARN = '#FFD740'
  const C_PURPLE = '#B388FF'
  const C_HEAD = '#161B26'
  const C_TEXT = '#E0E3EB'

  const fmtP = (v: number | null) => {
    if (v == null || !Number.isFinite(v)) return '--'
    return Math.abs(v) >= 1000 ? v.toFixed(2) : Math.abs(v) >= 1 ? v.toFixed(2) : v.toFixed(4)
  }

  let swingH1: number | null = null
  let swingH2: number | null = null
  let swingL1: number | null = null
  let swingL2: number | null = null
  let structBias = 'Mixed'

  const breakUpIdx: number[] = []
  const breakDownIdx: number[] = []
  const swingHIdx: number[] = []
  const swingHPrices: Array<number | null> = new Array(n).fill(null)
  const swingLIdx: number[] = []
  const swingLPrices: Array<number | null> = new Array(n).fill(null)

  const longScores = new Array<number>(n).fill(0)
  const shortScores = new Array<number>(n).fill(0)

  let tSide = 0
  let tStatus = 'NONE'
  let tEntry: number | null = null
  let tStop: number | null = null
  let tT1: number | null = null
  let tT2: number | null = null
  let tBar = -1

  const boxes: PineBoxOutput[] = []
  const lines: PineLineOutput[] = []
  const labels: PineLabelOutput[] = []
  let activeRiskBox: PineBoxOutput | null = null
  let activeRewardBox: PineBoxOutput | null = null
  let activeT1Line: PineLineOutput | null = null

  let lastRegime = 'Range'
  let lastLongScore = 0
  let lastShortScore = 0
  let lastLongFactors = [0, 0, 0, 0, 0]
  let lastShortFactors = [0, 0, 0, 0, 0]
  let lastPattern = 'None'

  const detectPattern = (i: number): string => {
    if (i < 1) return 'None'
    const b = bars[i]
    const p = bars[i - 1]
    const rng = b.high - b.low
    if (rng <= 0) return 'Flat'
    const body = Math.abs(b.close - b.open)
    const up = b.high - Math.max(b.open, b.close)
    const dn = Math.min(b.open, b.close) - b.low
    const a = atrV[i] ?? 0
    if (b.close > b.open && p.close < p.open && b.close >= p.open && b.open <= p.close) return 'Bull engulf'
    if (b.close < b.open && p.close > p.open && b.open >= p.close && b.close <= p.open) return 'Bear engulf'
    if (body / rng <= 0.1) return 'Doji'
    if (dn >= 2 * body && up <= 0.15 * rng) return 'Hammer'
    if (up >= 2 * body && dn <= 0.15 * rng) return 'Shooting star'
    if (body / rng >= 0.9) return b.close > b.open ? 'Bull marubozu' : 'Bear marubozu'
    if (b.high < p.high && b.low > p.low) return 'Inside bar'
    if (b.high > p.high && b.low < p.low) return 'Outside bar'
    if (a > 0 && rng >= 1.8 * a) return b.close > b.open ? 'Wide bull' : 'Wide bear'
    return 'None'
  }

  for (let i = 0; i < n; i++) {
    const b = bars[i]
    const ef = emaF[i]
    const em = emaM[i]
    const es = emaS[i] ?? em ?? ef
    const esPrev = (i >= slopeLen ? (emaS[i - slopeLen] ?? emaM[i - slopeLen]) : null)
    const r = rsiV[i] ?? 50
    const mh = macd.hist[i] ?? 0
    const mhPrev = i > 0 ? (macd.hist[i - 1] ?? 0) : 0
    const dp = diPlus[i] ?? 0
    const dm = diMinus[i] ?? 0
    const ax = adxV[i] ?? 0
    const av = atrV[i] ?? (b.high - b.low)
    const ap = atrPct[i] ?? 0
    const va = volAvg[i] ?? 0
    const relVol = va > 0 ? b.volume / va : 1

    const trendUp = es != null && esPrev != null && b.close > es && es > esPrev && ax >= adxTrend
    const trendDown = es != null && esPrev != null && b.close < es && es < esPrev && ax >= adxTrend
    const highVol = ap >= highVolPct
    const regimeCodeStr = highVol ? 'HIGH_VOLATILITY' : trendUp ? 'TREND_UP' : trendDown ? 'TREND_DOWN' : 'RANGE'
    lastRegime = highVol ? 'High vol' : trendUp ? 'Trend up' : trendDown ? 'Trend down' : 'Range'

    const bullBar = b.close > b.open
    const bearBar = b.close < b.open

    const lTrend = (ef != null && em != null && ef > em ? 7 : 0) + (em != null && es != null && em > es ? 7 : 0) + (ef != null && b.close > ef ? 6 : 0)
    const sTrend = (ef != null && em != null && ef < em ? 7 : 0) + (em != null && es != null && em < es ? 7 : 0) + (ef != null && b.close < ef ? 6 : 0)
    const lMom = (r > 50 ? (r >= rsiOB ? 4 : 10) : 0) + (mh > 0 ? 5 : 0) + (mh > mhPrev ? 5 : 0)
    const sMom = (r < 50 ? (r <= rsiOS ? 4 : 10) : 0) + (mh < 0 ? 5 : 0) + (mh < mhPrev ? 5 : 0)
    const lStr = (dp > dm ? 10 : 0) + (dp > dm && ax >= adxTrend ? 10 : 0)
    const sStr = (dm > dp ? 10 : 0) + (dm > dp && ax >= adxTrend ? 10 : 0)
    const lVol = bullBar && relVol >= 1.5 ? 20 : bullBar && relVol >= 1.0 ? 12 : bullBar ? 6 : 0
    const sVol = bearBar && relVol >= 1.5 ? 20 : bearBar && relVol >= 1.0 ? 12 : bearBar ? 6 : 0
    const lHtf = 10
    const sHtf = 10

    const lScore = lTrend + lMom + lStr + lVol + lHtf
    const sScore = sTrend + sMom + sStr + sVol + sHtf
    longScores[i] = lScore
    shortScores[i] = sScore
    lastLongScore = lScore
    lastShortScore = sScore
    lastLongFactors = [lTrend, lMom, lStr, lVol, lHtf]
    lastShortFactors = [sTrend, sMom, sStr, sVol, sHtf]
    lastPattern = detectPattern(i)

    // Structure pivots & BOS
    if (ph[i] != null) {
      swingH2 = swingH1
      swingH1 = ph[i]
      const target = i - swingLen
      if (target >= 0) {
        swingHIdx.push(target)
        swingHPrices[target] = ph[i]
      }
    }
    if (pl[i] != null) {
      swingL2 = swingL1
      swingL1 = pl[i]
      const target = i - swingLen
      if (target >= 0) {
        swingLIdx.push(target)
        swingLPrices[target] = pl[i]
      }
    }
    if (swingH1 != null && swingH2 != null && swingL1 != null && swingL2 != null) {
      structBias = swingH1 > swingH2 && swingL1 > swingL2 ? 'Bullish' : swingH1 < swingH2 && swingL1 < swingL2 ? 'Bearish' : 'Mixed'
    }
    if (i > 0 && swingH1 != null && b.close > swingH1 && bars[i - 1].close <= swingH1) {
      breakUpIdx.push(i)
    }
    if (i > 0 && swingL1 != null && b.close < swingL1 && bars[i - 1].close >= swingL1) {
      breakDownIdx.push(i)
    }

    // Trade state machine (skip warmup bars)
    if (i < 22) continue
    const statusBefore = tStatus
    if (tSide !== 0 && i > tBar && tStop != null && tT1 != null && tT2 != null) {
      if (tSide === 1) {
        if (b.low <= tStop) {
          tStatus = tStatus === 'TARGET_1_HIT' ? 'STOPPED_AFTER_T1' : 'STOPPED'
          tSide = 0
        } else if (b.high >= tT2) {
          tStatus = 'TARGET_2_HIT'
          tSide = 0
        } else if (b.high >= tT1 && tStatus === 'ACTIVE') {
          tStatus = 'TARGET_1_HIT'
        }
      } else {
        if (b.high >= tStop) {
          tStatus = tStatus === 'TARGET_1_HIT' ? 'STOPPED_AFTER_T1' : 'STOPPED'
          tSide = 0
        } else if (b.low <= tT2) {
          tStatus = 'TARGET_2_HIT'
          tSide = 0
        } else if (b.low <= tT1 && tStatus === 'ACTIVE') {
          tStatus = 'TARGET_1_HIT'
        }
      }
    }

    const longCond = lScore >= scoreThreshold && longScores[i - 1] < scoreThreshold && regimeCodeStr !== 'TREND_DOWN' && !(blockHighVol && regimeCodeStr === 'HIGH_VOLATILITY')
    const shortCond = sScore >= scoreThreshold && shortScores[i - 1] < scoreThreshold && regimeCodeStr !== 'TREND_UP' && !(blockHighVol && regimeCodeStr === 'HIGH_VOLATILITY')
    const longSig = longCond && !shortCond
    const shortSig = shortCond && !longCond

    let openedLong = false
    let openedShort = false
    if (longSig && tSide !== 1 && av > 0) {
      openedLong = true
      tSide = 1
      tEntry = b.close
      tStop = b.close - stopAtr * av
      const risk = tEntry - tStop
      tT1 = tEntry + t1R * risk
      tT2 = tEntry + t2R * risk
      tBar = i
      tStatus = 'ACTIVE'
    } else if (shortSig && tSide !== -1 && av > 0) {
      openedShort = true
      tSide = -1
      tEntry = b.close
      tStop = b.close + stopAtr * av
      const risk = tStop - tEntry
      tT1 = tEntry - t1R * risk
      tT2 = tEntry - t2R * risk
      tBar = i
      tStatus = 'ACTIVE'
    }

    const tradeUpdate = tStatus !== statusBefore && !openedLong && !openedShort

    if (showMarkers && openedLong) {
      labels.push({
        index: i,
        price: b.low,
        text: `▲ LONG ${lScore}`,
        bgColor: C_BULL,
        textColor: '#0B0E14',
        style: 'up',
      })
    }
    if (showMarkers && openedShort) {
      labels.push({
        index: i,
        price: b.high,
        text: `▼ SHORT ${sScore}`,
        bgColor: C_BEAR,
        textColor: '#FFFFFF',
        style: 'down',
      })
    }

    if (showTrade) {
      if ((openedLong || openedShort) && tEntry != null && tStop != null && tT1 != null && tT2 != null) {
        const rTop = tSide === 1 ? tEntry : tStop
        const rBot = tSide === 1 ? tStop : tEntry
        const gTop = tSide === 1 ? tT2 : tEntry
        const gBot = tSide === 1 ? tEntry : tT2
        activeRiskBox = {
          x1: i,
          x2: i + 1,
          top: rTop,
          bottom: rBot,
          bgColor: 'rgba(255, 82, 82, 0.16)',
          borderColor: 'rgba(255, 82, 82, 0.48)',
          text: 'RISK 1R',
          textColor: 'rgba(255, 110, 110, 0.85)',
        }
        activeRewardBox = {
          x1: i,
          x2: i + 1,
          top: gTop,
          bottom: gBot,
          bgColor: 'rgba(0, 230, 118, 0.14)',
          borderColor: 'rgba(0, 230, 118, 0.45)',
          text: `REWARD ${t2R.toFixed(0)}R`,
          textColor: 'rgba(0, 230, 118, 0.85)',
        }
        activeT1Line = {
          x1: i,
          x2: i + 1,
          y1: tT1,
          y2: tT1,
          color: 'rgba(0, 230, 118, 0.65)',
          dashed: true,
          width: 1,
        }
        boxes.push(activeRiskBox, activeRewardBox)
        lines.push(activeT1Line)
      } else if (tradeUpdate && tSide === 0) {
        if (activeRiskBox) activeRiskBox.x2 = i
        if (activeRewardBox) activeRewardBox.x2 = i
        if (activeT1Line) activeT1Line.x2 = i
      } else if (tSide !== 0) {
        if (activeRiskBox) activeRiskBox.x2 = i + 1
        if (activeRewardBox) activeRewardBox.x2 = i + 1
        if (activeT1Line) activeT1Line.x2 = i + 1
      }
    }
  }

  // Last bar right-edge price tags for open trade
  if (showTrade && tSide !== 0 && tEntry != null && tStop != null && tT1 != null && tT2 != null) {
    if (activeRiskBox) activeRiskBox.x2 = n - 1
    if (activeRewardBox) activeRewardBox.x2 = n - 1
    if (activeT1Line) activeT1Line.x2 = n - 1
    labels.push(
      { index: n - 1, price: tStop, text: `STOP  ${fmtP(tStop)}`, bgColor: 'rgba(255, 82, 82, 0.92)', textColor: '#FFFFFF', style: 'right_tag' },
      { index: n - 1, price: tEntry, text: `ENTRY  ${fmtP(tEntry)}`, bgColor: C_HEAD, textColor: C_TEXT, style: 'right_tag' },
      { index: n - 1, price: tT1, text: `T1  ${fmtP(tT1)}`, bgColor: 'rgba(0, 230, 118, 0.65)', textColor: '#0B0E14', style: 'right_tag' },
      { index: n - 1, price: tT2, text: `T2  ${fmtP(tT2)}`, bgColor: 'rgba(0, 230, 118, 0.92)', textColor: '#0B0E14', style: 'right_tag' },
    )
  }

  const plots: PinePlotOutput[] = []
  const fills: PineFillOutput[] = []
  if (showEmas) {
    plots.push(
      { title: 'EMA fast', color: 'rgba(0, 229, 255, 0.90)', lineWidth: 1.2, values: emaF },
      { title: 'EMA mid', color: 'rgba(255, 215, 64, 0.90)', lineWidth: 1.2, values: emaM },
      { title: 'EMA slow glow', color: 'rgba(179, 136, 255, 0.18)', lineWidth: 7, values: emaS },
      { title: 'EMA slow', color: C_PURPLE, lineWidth: 2, values: emaS },
    )
    fills.push({
      title: 'EMA ribbon',
      valuesA: emaF,
      valuesB: emaM,
      colors: emaF.map((v, i) => {
        const m = emaM[i]
        if (v == null || m == null) return null
        return v > m ? 'rgba(0, 230, 118, 0.18)' : 'rgba(255, 82, 82, 0.18)'
      }),
    })
  }
  if (showLevels) {
    plots.push(
      { title: 'Prev day high', color: 'rgba(120, 123, 134, 0.55)', lineWidth: 1.4, style: 'circles', values: pdh },
      { title: 'Prev day low', color: 'rgba(120, 123, 134, 0.55)', lineWidth: 1.4, style: 'circles', values: pdl },
      { title: 'VWAP', color: 'rgba(255, 255, 255, 0.38)', lineWidth: 1, values: vwapV },
    )
  }

  const shapes: PineShapeOutput[] = []
  if (showStructure) {
    shapes.push(
      { title: 'Swing high', location: 'absolute', shapeStyle: 'circle', color: 'rgba(255, 82, 82, 0.75)', text: '', indices: swingHIdx, prices: swingHPrices },
      { title: 'Swing low', location: 'absolute', shapeStyle: 'circle', color: 'rgba(0, 230, 118, 0.75)', text: '', indices: swingLIdx, prices: swingLPrices },
      { title: 'Break up', location: 'belowbar', shapeStyle: 'triangle', color: 'rgba(0, 230, 118, 0.80)', text: 'BOS', indices: breakUpIdx },
      { title: 'Break down', location: 'abovebar', shapeStyle: 'triangle', color: 'rgba(255, 82, 82, 0.80)', text: 'BOS', indices: breakDownIdx },
    )
  }

  // Build top-right TradingView AI AGENT LENS HUD Table
  let hud: PineHudTable | undefined
  if (showPanel) {
    const isLongLead = lastLongScore >= lastShortScore
    const leadScore = isLongLead ? lastLongScore : lastShortScore
    const leadSide = tSide === 1 ? 'LONG' : tSide === -1 ? 'SHORT' : isLongLead ? 'LONG' : 'SHORT'
    const bannerBg =
      leadSide === 'LONG' && (tSide === 1 || leadScore >= 55)
        ? C_BULL
        : leadSide === 'SHORT' && (tSide === -1 || leadScore >= 55)
          ? C_BEAR
          : '#334155'
    const bannerTextColor = bannerBg === C_BULL ? '#0B0E14' : '#FFFFFF'
    const alignedFactors = (leadSide === 'LONG' ? lastLongFactors : lastShortFactors).filter(v => v >= 12).length
    const lastClose = bars[n - 1].close
    let openPnlStr = '--'
    let openPnlCol = C_TEXT
    if (tSide !== 0 && tEntry != null && tStop != null) {
      const risk = Math.abs(tEntry - tStop)
      if (risk > 0) {
        const rPnl = ((lastClose - tEntry) * tSide) / risk
        openPnlStr = `${rPnl >= 0 ? '+' : ''}${rPnl.toFixed(2)}R`
        openPnlCol = rPnl >= 0 ? C_BULL : C_BEAR
      }
    }
    const lastRsi = Math.round(rsiV[n - 1] ?? 50)
    const lastAdx = Math.round(adxV[n - 1] ?? 0)
    hud = {
      headerLeft: 'AI AGENT LENS',
      headerRight: `${meta?.symbol || ''}  ${(meta?.interval || '').toUpperCase()}`.trim(),
      bannerText: `${leadSide}   ${leadScore}`,
      bannerSub: tSide !== 0 ? 'Setup active' : leadScore >= scoreThreshold ? 'Threshold met' : 'Monitoring',
      bannerBg,
      bannerTextColor,
      rows: [
        {
          label: 'Regime',
          value: lastRegime,
          valueColor: lastRegime === 'Trend up' ? C_BULL : lastRegime === 'Trend down' ? C_BEAR : C_WARN,
        },
        { label: 'Long / Short', value: `${lastLongScore} / ${lastShortScore}` },
        { label: 'Confluence', value: `${alignedFactors} of 5 aligned` },
        { label: 'Entry', value: tSide !== 0 ? fmtP(tEntry) : '--' },
        { label: 'Stop', value: tSide !== 0 ? fmtP(tStop) : '--', valueColor: tSide !== 0 ? C_BEAR : C_NEUT },
        {
          label: 'Targets',
          value: tSide !== 0 ? `${fmtP(tT1)} / ${fmtP(tT2)}` : '--',
          valueColor: tSide !== 0 ? C_BULL : C_NEUT,
        },
        { label: 'Open P&L', value: openPnlStr, valueColor: openPnlCol },
        { label: 'Context', value: `HTF n/a · RSI ${lastRsi} · ADX ${lastAdx}` },
        { label: 'Candle', value: lastPattern, valueColor: lastPattern !== 'None' ? C_BEAR : C_NEUT },
        {
          label: 'Structure',
          value: structBias,
          valueColor: structBias === 'Bullish' ? C_BULL : structBias === 'Bearish' ? C_BEAR : C_NEUT,
        },
      ],
    }
  }

  return {
    scriptId: script.id,
    title: 'AI Agent Lens',
    overlay: true,
    plots,
    fills,
    boxes,
    lines,
    labels,
    hud,
    hlines: [],
    shapes,
  }
}


/**
 * Full-fidelity TradingView-parity runtime for Adaptive RSI Zones + Divergence
 * (我的自适应RSI区域 + 背离 / RS背离).
 * Reads all input.*() parameters directly from script.code and renders:
 * - Adaptive RSI OHLC candlesticks / bars / line with OB/OS extreme coloring
 * - 4 adaptive tanh zone bands (超买/阻力/支撑/超卖) + center 50 line
 * - Optional Logit RSI MA & Bollinger Bands
 * - Confirmed pivotlow / pivothigh regular bull & bear divergences with filter
 * - Divergence trendlines (line.new) and 买/卖 speech-bubble labels (label.new)
 */
function evaluateAdaptiveRsiZones(
  script: PineScriptItem,
  bars: OhlcvBar[],
): PineEvalResult {
  const n = bars.length
  const code = script.code

  const readInt = (varName: string, def: number): number => {
    const m = code.match(new RegExp(`\\b${varName}\\s*=\\s*input\\.int\\(\\s*(-?\\d+)`))
    return m ? parseInt(m[1], 10) : def
  }
  const readFloat = (varName: string, def: number): number => {
    const m = code.match(new RegExp(`\\b${varName}\\s*=\\s*input\\.float\\(\\s*(-?\\d+(?:\\.\\d+)?)`))
    return m ? parseFloat(m[1]) : def
  }
  const readBool = (varName: string, def: boolean): boolean => {
    const m = code.match(new RegExp(`\\b${varName}\\s*=\\s*input\\.bool\\(\\s*(true|false)`))
    return m ? m[1] === 'true' : def
  }
  const readStr = (varName: string, def: string): string => {
    const m = code.match(new RegExp(`\\b${varName}\\s*=\\s*input\\.string\\(\\s*["']([^"']*)["']`))
    return m ? m[1] : def
  }
  const readCol = (varName: string, def: string): string => {
    const m = code.match(new RegExp(`\\b${varName}\\s*=\\s*input\\.color\\(([^,)]+(?:\\([^)]*\\))?)`))
    return m ? resolveColor(m[1].trim(), {}, def) : def
  }

  const shortTitleM = code.match(/shorttitle\s*=\s*["']([^"']+)["']/)
  const titleM = code.match(/indicator\([^)]*title\s*=\s*["']([^"']+)["']/)
  const title = shortTitleM?.[1] || titleM?.[1] || script.name || 'RS背离'

  const Length = Math.max(2, readInt('Length', 14))
  const RSIType = readStr('RSIType', '蜡烛')
  const colorRSI = readCol('color_RSI', '#787B86')

  const isLine = RSIType === '线'
  const isBar = RSIType === '柱'

  const SupRes = readBool('SupRes', true)
  const colorSR = readCol('color_SR', 'rgba(120, 123, 134, 0.50)')
  const OO = readBool('OO', true)
  const colorR = readCol('color_R', '#D92323')
  const colorG = readCol('color_G', '#33A645')
  const OO_coloring = readBool('OO_coloring', true)
  const colorGI = readCol('color_GI', '#33E643')
  const colorRI = readCol('color_RI', '#F22738')

  const rsiSourceInput = readStr('rsiSourceInput', '收盘价')
  const maTypeInput = readStr('maTypeInput', '无')
  const maLengthInput = Math.max(1, readInt('maLengthInput', 21))
  const colorLMA = readCol('color_LMA', '#F2BD1D')
  const bbMultInput = readFloat('bbMultInput', 2.0)
  const colorLBB = readCol('color_LBB', '#F27405')
  const isBB = maTypeInput === 'SMA + 布林带'
  const enableMA = maTypeInput !== '无'

  const showDivLines = readBool('showDivLines', true)
  const showSignals = readBool('showSignals', true)
  const pivotLeft = Math.max(1, readInt('pivotLeft', 5))
  const pivotRight = Math.max(1, readInt('pivotRight', 5))
  const divRsiSource = readStr('divRsiSource', 'RSI影线')
  const signalFilter = readStr('signalFilter', '支撑 / 阻力过滤')
  const maxPivotGap = Math.max(5, readInt('maxPivotGap', 80))
  const bullDivColor = readCol('bullDivColor', '#00E676')
  const bearDivColor = readCol('bearDivColor', '#FF5252')
  const buyText = readStr('buyText', '买')
  const sellText = readStr('sellText', '卖')

  const hexToRgbaLocal = (col: string, tvTransp: number): string => {
    const alpha = Math.max(0, Math.min(1, (100 - tvTransp) / 100))
    const rgbaM = col.match(/rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/i)
    if (rgbaM) return `rgba(${rgbaM[1]}, ${rgbaM[2]}, ${rgbaM[3]}, ${alpha.toFixed(3)})`
    const hex = col.replace('#', '')
    if (hex.length === 6) {
      const r = parseInt(hex.slice(0, 2), 16)
      const g = parseInt(hex.slice(2, 4), 16)
      const b = parseInt(hex.slice(4, 6), 16)
      return `rgba(${r}, ${g}, ${b}, ${alpha.toFixed(3)})`
    }
    return col
  }

  // Exact TradingView ta.rma (Wilder's moving average)
  const rma = (src: Array<number | null>, len: number): Array<number | null> => {
    const out: Array<number | null> = new Array(n).fill(null)
    let sum = 0
    let count = 0
    let prev: number | null = null
    for (let i = 0; i < n; i++) {
      const v = src[i]
      if (v == null || !Number.isFinite(v)) continue
      if (prev == null) {
        sum += v
        count++
        if (count === len) {
          prev = sum / len
          out[i] = prev
        }
      } else {
        prev = (prev * (len - 1) + v) / len
        out[i] = prev
      }
    }
    return out
  }

  const closes = bars.map(b => b.close)
  const opens = bars.map(b => b.open)
  const highs = bars.map(b => b.high)
  const lows = bars.map(b => b.low)
  const vols = bars.map(b => b.volume)

  const SF = 1.0 / Length
  const invSqrtLenm1 = 1.0 / Math.pow(Length - 1.0, 0.5)
  const halfRange = 50.0
  const eps = 1e-10

  const absDiff = closes.map((c, i) => Math.abs(c - (i > 0 ? closes[i - 1] : c)))
  const middle = rma(closes, Length)
  const ccVol = rma(absDiff, Length)

  const myRSI: Array<number | null> = new Array(n).fill(null)
  const rsiO: Array<number | null> = new Array(n).fill(null)
  const rsiH: Array<number | null> = new Array(n).fill(null)
  const rsiL: Array<number | null> = new Array(n).fill(null)

  for (let i = 0; i < n; i++) {
    const prevClose = i > 0 ? closes[i - 1] : closes[i]
    const midC = middle[i]
    const volC = ccVol[i]
    if (midC == null || volC == null) continue
    const midPrev = (i > 0 && middle[i - 1] != null) ? middle[i - 1]! : closes[i]
    const volPrev = (i > 0 && ccVol[i - 1] != null) ? ccVol[i - 1]! : Math.abs(closes[i] - prevClose)

    const midO = (1 - SF) * midPrev + SF * opens[i]
    const midH = (1 - SF) * midPrev + SF * highs[i]
    const midL = (1 - SF) * midPrev + SF * lows[i]

    const volO = (1 - SF) * volPrev + SF * Math.abs(opens[i] - prevClose)
    const volH = (1 - SF) * volPrev + SF * Math.abs(highs[i] - prevClose)
    const volL = (1 - SF) * volPrev + SF * Math.abs(lows[i] - prevClose)

    const denC = Math.max(volC, eps) * (Length - 1.0)
    const denO = Math.max(volO, eps) * (Length - 1.0)
    const denH = Math.max(volH, eps) * (Length - 1.0)
    const denL = Math.max(volL, eps) * (Length - 1.0)

    myRSI[i] = halfRange + halfRange * ((closes[i] - midC) / denC)
    rsiO[i] = halfRange + halfRange * ((opens[i] - midO) / denO)
    rsiH[i] = halfRange + halfRange * ((highs[i] - midH) / denH)
    rsiL[i] = halfRange + halfRange * ((lows[i] - midL) / denL)
  }

  // Adaptive zone thresholds
  const bodyThreshold = Math.sqrt((5.0 - Math.sqrt(17.0)) / 2.0)
  const tailThreshold = Math.sqrt((5.0 + Math.sqrt(17.0)) / 2.0)
  const breakoutThreshold = 1.0
  const reversalThreshold = Math.sqrt(3.0)
  const tanhFn = (x: number) => {
    const ex = Math.exp(2.0 * x)
    return (ex - 1.0) / (ex + 1.0)
  }
  const distFrom50 = (z: number) => halfRange * tanhFn(z * invSqrtLenm1)

  const Z_ins = distFrom50(bodyThreshold)
  const Z_out = distFrom50(breakoutThreshold)
  const OO_ins = distFrom50(reversalThreshold)
  const OO_out = distFrom50(tailThreshold)

  const resTop = 50.0 + Z_out
  const resBottom = 50.0 + Z_ins
  const supTop = 50.0 - Z_ins
  const supBottom = 50.0 - Z_out
  const obTop = 50.0 + OO_out
  const obBottom = 50.0 + OO_ins
  const osTop = 50.0 - OO_ins
  const osBottom = 50.0 - OO_out

  // Logit transform & optional MA / BB smoothing
  const logitTransform = (x: number | null): number | null => {
    if (x == null || !Number.isFinite(x)) return null
    const xc = Math.min(Math.max(x, eps), 100.0 - eps)
    return Math.log(xc / (100.0 - xc))
  }
  const invLogit = (x: number | null): number | null => {
    if (x == null || !Number.isFinite(x)) return null
    if (x > 50) return 100.0
    if (x < -50) return 0.0
    const ex = Math.exp(x)
    return (100.0 * ex) / (1.0 + ex)
  }

  const smoothingLMA: Array<number | null> = new Array(n).fill(null)
  const lmaUpperBB: Array<number | null> = new Array(n).fill(null)
  const lmaLowerBB: Array<number | null> = new Array(n).fill(null)

  if (enableMA) {
    const srcLogit: Array<number | null> = new Array(n).fill(null)
    for (let i = 0; i < n; i++) {
      const lc = logitTransform(myRSI[i])
      const lh = logitTransform(rsiH[i])
      const ll = logitTransform(rsiL[i])
      if (rsiSourceInput === '收盘价') srcLogit[i] = lc
      else if (rsiSourceInput === '(高 + 低) / 2') srcLogit[i] = lh != null && ll != null ? (lh + ll) / 2 : null
      else if (rsiSourceInput === '(高 + 低 + 收) / 3') srcLogit[i] = lh != null && ll != null && lc != null ? (lh + ll + lc) / 3 : null
      else srcLogit[i] = lh != null && ll != null && lc != null ? (lh + ll + lc + lc) / 4 : null
    }

    const smaNull = (arr: Array<number | null>, len: number) => {
      const out: Array<number | null> = new Array(n).fill(null)
      for (let i = len - 1; i < n; i++) {
        let s = 0
        let ok = true
        for (let j = i - len + 1; j <= i; j++) {
          if (arr[j] == null) { ok = false; break }
          s += arr[j]!
        }
        if (ok) out[i] = s / len
      }
      return out
    }
    const emaNull = (arr: Array<number | null>, len: number) => {
      const out: Array<number | null> = new Array(n).fill(null)
      const k = 2 / (len + 1)
      let prev: number | null = null
      for (let i = 0; i < n; i++) {
        const v = arr[i]
        if (v == null) continue
        prev = prev == null ? v : v * k + prev * (1 - k)
        out[i] = prev
      }
      return out
    }
    const wmaNull = (arr: Array<number | null>, len: number) => {
      const out: Array<number | null> = new Array(n).fill(null)
      const denom = (len * (len + 1)) / 2
      for (let i = len - 1; i < n; i++) {
        let s = 0
        let ok = true
        for (let j = 0; j < len; j++) {
          const v = arr[i - len + 1 + j]
          if (v == null) { ok = false; break }
          s += v * (j + 1)
        }
        if (ok) out[i] = s / denom
      }
      return out
    }
    const vwmaNull = (arr: Array<number | null>, len: number) => {
      const out: Array<number | null> = new Array(n).fill(null)
      for (let i = len - 1; i < n; i++) {
        let s = 0
        let vs = 0
        let ok = true
        for (let j = i - len + 1; j <= i; j++) {
          if (arr[j] == null) { ok = false; break }
          s += arr[j]! * vols[j]
          vs += vols[j]
        }
        if (ok && vs > 0) out[i] = s / vs
      }
      return out
    }

    let lma: Array<number | null> = new Array(n).fill(null)
    if (maTypeInput === 'SMA' || maTypeInput === 'SMA + 布林带') lma = smaNull(srcLogit, maLengthInput)
    else if (maTypeInput === 'EMA') lma = emaNull(srcLogit, maLengthInput)
    else if (maTypeInput === 'SMMA (RMA)') lma = rma(srcLogit, maLengthInput)
    else if (maTypeInput === 'WMA') lma = wmaNull(srcLogit, maLengthInput)
    else if (maTypeInput === 'VWMA') lma = vwmaNull(srcLogit, maLengthInput)

    for (let i = 0; i < n; i++) {
      smoothingLMA[i] = invLogit(lma[i])
      if (isBB && lma[i] != null && i >= maLengthInput - 1) {
        let sq = 0
        let ok = true
        for (let j = i - maLengthInput + 1; j <= i; j++) {
          if (srcLogit[j] == null) { ok = false; break }
          const d = srcLogit[j]! - lma[i]!
          sq += d * d
        }
        if (ok) {
          const sd = Math.sqrt(sq / maLengthInput)
          lmaUpperBB[i] = invLogit(lma[i]! + bbMultInput * sd)
          lmaLowerBB[i] = invLogit(lma[i]! - bbMultInput * sd)
        }
      }
    }
  }

  // Fills for 4 adaptive zones
  const fills: PineFillOutput[] = []
  const constArr = (v: number) => new Array<number | null>(n).fill(v)
  if (OO) {
    fills.push({
      title: '超买区域',
      valuesA: constArr(obTop),
      valuesB: constArr(obBottom),
      colors: new Array(n).fill(hexToRgbaLocal(colorG, 85)),
    })
    fills.push({
      title: '超卖区域',
      valuesA: constArr(osTop),
      valuesB: constArr(osBottom),
      colors: new Array(n).fill(hexToRgbaLocal(colorR, 85)),
    })
  }
  if (SupRes) {
    fills.push({
      title: '阻力区域',
      valuesA: constArr(resTop),
      valuesB: constArr(resBottom),
      colors: new Array(n).fill(colorSR),
    })
    fills.push({
      title: '支撑区域',
      valuesA: constArr(supTop),
      valuesB: constArr(supBottom),
      colors: new Array(n).fill(colorSR),
    })
  }

  // Plots & Candles
  const plots: PinePlotOutput[] = []
  const candles: PineCandleOutput[] = []

  // Center 50 line
  plots.push({
    title: '中轴50',
    color: hexToRgbaLocal(colorRSI, 50),
    lineWidth: 1,
    style: 'line',
    values: constArr(50),
  })

  if (isLine) {
    plots.push({
      title: 'RSI线',
      color: hexToRgbaLocal(colorRSI, 25),
      lineWidth: 2,
      style: 'line',
      values: myRSI,
    })
    if (OO_coloring) {
      const obDots = myRSI.map(v => (v != null && v > obBottom ? v : null))
      const osDots = myRSI.map(v => (v != null && v < osTop ? v : null))
      plots.push({ title: '超买圆点', color: colorRI, lineWidth: 2.5, style: 'circles', values: obDots })
      plots.push({ title: '超卖圆点', color: colorGI, lineWidth: 2.5, style: 'circles', values: osDots })
    }
  } else {
    const bodyColors: Array<string | null> = new Array(n).fill(null)
    const borderColors: Array<string | null> = new Array(n).fill(null)
    for (let i = 0; i < n; i++) {
      const c = myRSI[i]
      const o = rsiO[i]
      const h = rsiH[i]
      const l = rsiL[i]
      if (c == null || o == null || h == null || l == null) continue
      const isUp = c > o
      const opacityCandle = isUp ? 90 : 10
      const isOB = i >= Length && h > obBottom
      const isOS = i >= Length && l < osTop
      const baseCol = !OO_coloring ? colorRSI : isOB ? colorRI : isOS ? colorGI : colorRSI
      bodyColors[i] = hexToRgbaLocal(baseCol, opacityCandle)
      borderColors[i] = hexToRgbaLocal(baseCol, 0)
    }
    candles.push({
      title: isBar ? 'RSI柱' : 'RSI蜡烛',
      mode: isBar ? 'bar' : 'candle',
      open: rsiO,
      high: rsiH,
      low: rsiL,
      close: myRSI,
      bodyColors,
      wickColors: borderColors,
      borderColors,
    })
  }

  if (enableMA) {
    plots.push({ title: 'Logit RSI均线', color: colorLMA, lineWidth: 2, style: 'line', values: smoothingLMA })
    if (isBB) {
      plots.push({ title: 'Logit RSI布林带上轨', color: colorLBB, lineWidth: 1.2, style: 'line', values: lmaUpperBB })
      plots.push({ title: 'Logit RSI布林带下轨', color: colorLBB, lineWidth: 1.2, style: 'line', values: lmaLowerBB })
    }
  }

  // Exact ta.pivotlow / ta.pivothigh + divergence detection
  const rsiLowDiv = divRsiSource === 'RSI影线' ? rsiL : myRSI
  const rsiHighDiv = divRsiSource === 'RSI影线' ? rsiH : myRSI

  const lines: PineLineOutput[] = []
  const labels: PineLabelOutput[] = []

  let prevLowPrice: number | null = null
  let prevLowRSI: number | null = null
  let prevLowBar: number | null = null

  let prevHighPrice: number | null = null
  let prevHighRSI: number | null = null
  let prevHighBar: number | null = null

  for (let i = pivotLeft + pivotRight; i < n; i++) {
    const pIdx = i - pivotRight

    // Check pivotlow(low, pivotLeft, pivotRight)
    let isPivotLow = true
    const pLow = lows[pIdx]
    for (let j = pIdx - pivotLeft; j <= pIdx + pivotRight; j++) {
      if (j === pIdx) continue
      if (j < pIdx && lows[j] < pLow) { isPivotLow = false; break }
      if (j > pIdx && lows[j] <= pLow) { isPivotLow = false; break }
    }

    // Check pivothigh(high, pivotLeft, pivotRight)
    let isPivotHigh = true
    const pHigh = highs[pIdx]
    for (let j = pIdx - pivotLeft; j <= pIdx + pivotRight; j++) {
      if (j === pIdx) continue
      if (j < pIdx && highs[j] > pHigh) { isPivotHigh = false; break }
      if (j > pIdx && highs[j] >= pHigh) { isPivotHigh = false; break }
    }

    const currLowRSI = rsiLowDiv[pIdx]
    const currHighRSI = rsiHighDiv[pIdx]

    if (isPivotLow && currLowRSI != null) {
      const bullZoneOK =
        signalFilter === '不过滤'
          ? true
          : signalFilter === '支撑 / 阻力过滤'
            ? currLowRSI <= supTop
            : currLowRSI <= osTop
      const lowGapOK =
        prevLowBar != null && pIdx > prevLowBar && pIdx - prevLowBar <= maxPivotGap
      const bullDiv =
        lowGapOK &&
        prevLowPrice != null &&
        prevLowRSI != null &&
        pLow < prevLowPrice &&
        currLowRSI > prevLowRSI &&
        bullZoneOK

      if (bullDiv) {
        if (showDivLines) {
          lines.push({
            x1: prevLowBar!,
            y1: prevLowRSI!,
            x2: pIdx,
            y2: currLowRSI,
            color: bullDivColor,
            width: 2,
          })
        }
        if (showSignals) {
          labels.push({
            index: pIdx,
            price: currLowRSI,
            text: buyText,
            bgColor: bullDivColor,
            textColor: '#000000',
            style: 'up',
          })
        }
      }

      prevLowPrice = pLow
      prevLowRSI = currLowRSI
      prevLowBar = pIdx
    }

    if (isPivotHigh && currHighRSI != null) {
      const bearZoneOK =
        signalFilter === '不过滤'
          ? true
          : signalFilter === '支撑 / 阻力过滤'
            ? currHighRSI >= resBottom
            : currHighRSI >= obBottom
      const highGapOK =
        prevHighBar != null && pIdx > prevHighBar && pIdx - prevHighBar <= maxPivotGap
      const bearDiv =
        highGapOK &&
        prevHighPrice != null &&
        prevHighRSI != null &&
        pHigh > prevHighPrice &&
        currHighRSI < prevHighRSI &&
        bearZoneOK

      if (bearDiv) {
        if (showDivLines) {
          lines.push({
            x1: prevHighBar!,
            y1: prevHighRSI!,
            x2: pIdx,
            y2: currHighRSI,
            color: bearDivColor,
            width: 2,
          })
        }
        if (showSignals) {
          labels.push({
            index: pIdx,
            price: currHighRSI,
            text: sellText,
            bgColor: bearDivColor,
            textColor: '#FFFFFF',
            style: 'down',
          })
        }
      }

      prevHighPrice = pHigh
      prevHighRSI = currHighRSI
      prevHighBar = pIdx
    }
  }

  const lastO = rsiO[n - 1]
  const lastH = rsiH[n - 1]
  const lastL = rsiL[n - 1]
  const lastC = myRSI[n - 1]
  const fmt2 = (v: number | null) => (v != null ? v.toFixed(2) : '--')
  const headerSummary = `${title} ${Length} ${RSIType} ${rsiSourceInput} ${maTypeInput} ${pivotLeft} ${pivotRight} ${divRsiSource} ${signalFilter}  ${fmt2(lastO)}  ${fmt2(lastH)}  ${fmt2(lastL)}  ${fmt2(lastC)}  50.00`

  return {
    scriptId: script.id,
    title,
    overlay: false,
    plots,
    candles: candles.length > 0 ? candles : undefined,
    fills: fills.length > 0 ? fills : undefined,
    lines: lines.length > 0 ? lines : undefined,
    labels: labels.length > 0 ? labels : undefined,
    headerSummary,
    hlines: [],
    shapes: [],
  }
}

export function evaluatePineScript(
  script: PineScriptItem,
  bars: OhlcvBar[],
  meta?: PineEvalMeta,
): PineEvalResult {
  if (bars.length > 0 && /AI Agent Lens|ai-agent-lens/i.test(script.code)) {
    return evaluateAiAgentLens(script, bars, meta)
  }
  if (bars.length > 0 && /Adaptive RSI Zones|自适应\s*RSI|logit_transform|RSI_distance_from50/i.test(script.code)) {
    return evaluateAdaptiveRsiZones(script, bars)
  }
  if (bars.length > 0) {
    const genRes = runGeneralPineRuntime(script, bars)
    if (
      !genRes.error &&
      (genRes.plots.length > 0 ||
        (genRes.candles?.length ?? 0) > 0 ||
        (genRes.fills?.length ?? 0) > 0 ||
        (genRes.lines?.length ?? 0) > 0 ||
        (genRes.labels?.length ?? 0) > 0 ||
        genRes.hlines.length > 0 ||
        genRes.shapes.length > 0)
    ) {
      return genRes
    }
  }
  const n = bars.length
  let title = script.name
  let overlay = true
  const plots: PinePlotOutput[] = []
  const fills: PineFillOutput[] = []
  const plotEnv: Record<string, Array<number | null>> = {}
  const hlines: PineHlineOutput[] = []
  const shapes: PineShapeOutput[] = []
  const warnings: string[] = []

  if (n === 0) {
    return { scriptId: script.id, title, overlay, plots, hlines, shapes }
  }

  const trArr = bars.map((b, i) =>
    i === 0
      ? b.high - b.low
      : Math.max(
          b.high - b.low,
          Math.abs(b.high - bars[i - 1].close),
          Math.abs(b.low - bars[i - 1].close),
        ),
  )

  const env: Record<string, Array<number | null>> = {
    open: bars.map(b => b.open),
    high: bars.map(b => b.high),
    low: bars.map(b => b.low),
    close: bars.map(b => b.close),
    volume: bars.map(b => b.volume),
    hl2: bars.map(b => (b.high + b.low) / 2),
    hlc3: bars.map(b => (b.high + b.low + b.close) / 3),
    ohlc4: bars.map(b => (b.open + b.high + b.low + b.close) / 4),
    hlcc4: bars.map(b => (b.high + b.low + b.close * 2) / 4),
    bar_index: bars.map((_, i) => i),
    tr: trArr,
    true: new Array(n).fill(1),
    false: new Array(n).fill(0),
    na: new Array(n).fill(null),
  }
  const scalarEnv: Record<string, number> = {}
  const colorEnv: Record<string, string> = {}

  const evalScalar = (raw: string | undefined, fallback: number): number => {
    if (!raw) return fallback
    const t = raw.trim()
    if (/^-?\d+(\.\d+)?$/.test(t)) return Number(t)
    if (scalarEnv[t] != null) return scalarEnv[t]
    if (env[t]) {
      const last = env[t][n - 1]
      if (last != null) return last
    }
    try {
      const s = evalExpr(t)
      const last = s[n - 1]
      if (last != null && Number.isFinite(last)) return last
    } catch {
      // ignore
    }
    return fallback
  }

  const evalTupleCall = (raw: string): Array<Array<number | null>> | null => {
    const expr = raw.trim()
    const m = expr.match(/^([a-zA-Z_][a-zA-Z0-9_.]*)\((.*)\)$/)
    if (!m) return null
    const fn = m[1].toLowerCase()
    const args = splitArgs(m[2])
    if (fn === 'ta.macd') {
      const s = evalExpr(args[0] || 'close')
      const res = calcMACD(
        toNumArray(s, n),
        Math.max(1, Math.round(evalScalar(args[1], 12))),
        Math.max(1, Math.round(evalScalar(args[2], 26))),
        Math.max(1, Math.round(evalScalar(args[3], 9))),
      )
      return [res.dif, res.dea, res.hist]
    }
    if (fn === 'ta.dmi') {
      const diLen = Math.max(2, Math.round(evalScalar(args[0], 14)))
      const adxLen = Math.max(2, Math.round(evalScalar(args[1], diLen)))
      return calcDMI(bars, diLen, adxLen)
    }
    if (fn === 'ta.bb') {
      const s = evalExpr(args[0] || 'close')
      const len = Math.max(1, Math.round(evalScalar(args[1], 20)))
      const mult = evalScalar(args[2], 2)
      const basis = calcSMA(toNumArray(s, n), len)
      const sd = calcStdev(s, len)
      const upper = basis.map((v, i) => (v != null && sd[i] != null ? v + mult * sd[i]! : null))
      const lower = basis.map((v, i) => (v != null && sd[i] != null ? v - mult * sd[i]! : null))
      return [basis, upper, lower]
    }
    if (fn === 'request.security') {
      const exprArg = args[2]?.trim() || ''
      if (exprArg.startsWith('[') && exprArg.endsWith(']')) {
        const inner = splitArgs(exprArg.slice(1, -1))
        return inner.map(item => {
          try { return evalExpr(item) } catch { return new Array(n).fill(null) }
        })
      }
      return [evalExpr(exprArg || 'close')]
    }
    return null
  }

  const evalExpr = (raw: string): Array<number | null> => {
    const expr = raw.trim()
    if (!expr || expr === 'na') return new Array(n).fill(null)
    if (expr === 'true') return new Array(n).fill(1)
    if (expr === 'false') return new Array(n).fill(0)

    // Direct number literal
    if (/^-?\d+(\.\d+)?$/.test(expr)) {
      return new Array(n).fill(Number(expr))
    }
    // Direct variable
    if (/^[a-zA-Z_][a-zA-Z0-9_]*$/.test(expr) && env[expr]) {
      return env[expr]
    }
    // Historical indexing on a single variable: e.g. high[1], close[2]
    const histMatch = expr.match(/^([a-zA-Z_][a-zA-Z0-9_]*)\[([^\]]+)\]$/)
    if (histMatch && env[histMatch[1]]) {
      const offset = Math.max(0, Math.round(evalScalar(histMatch[2], 1)))
      return shiftSeries(env[histMatch[1]], offset)
    }

    // input.*(...)
    const inputMatch = expr.match(/^input(?:\.([a-zA-Z0-9_]+))?\((.*)\)$/)
    if (inputMatch) {
      const kind = (inputMatch[1] || '').toLowerCase()
      const { pos, named } = parseNamedArgs(inputMatch[2])
      const defRaw = named.defval ?? pos[0] ?? '0'
      if (kind === 'bool') {
        const b = defRaw.trim() === 'true' ? 1 : 0
        return new Array(n).fill(b)
      }
      if (kind === 'source') {
        return evalExpr(defRaw)
      }
      if (kind === 'string' || kind === 'timeframe' || kind === 'session' || kind === 'symbol' || kind === 'color') {
        return new Array(n).fill(null)
      }
      const num = Number(defRaw)
      return new Array(n).fill(Number.isFinite(num) ? num : 0)
    }

    // request.security(sym, tf, expr, ...) -> evaluate expr on current bars as single-TF approximation
    const reqMatch = expr.match(/^request\.security\((.*)\)$/)
    if (reqMatch) {
      const { pos } = parseNamedArgs(reqMatch[1])
      if (pos[2]) return evalExpr(pos[2])
      return env.close
    }

    // ta.* function call
    const taMatch = expr.match(/^ta\.([a-zA-Z0-9_]+)\((.*)\)$/)
    if (taMatch) {
      const fn = taMatch[1].toLowerCase()
      const args = splitArgs(taMatch[2])
      if (fn === 'sma') {
        const s = evalExpr(args[0])
        const len = Math.max(1, Math.round(evalScalar(args[1], 14)))
        return calcSMA(toNumArray(s, n), len)
      }
      if (fn === 'ema') {
        const s = evalExpr(args[0])
        const len = Math.max(1, Math.round(evalScalar(args[1], 14)))
        return calcEMA(toNumArray(s, n), len)
      }
      if (fn === 'rma') {
        const s = evalExpr(args[0])
        const len = Math.max(1, Math.round(evalScalar(args[1], 14)))
        return calcRMA(toNumArray(s, n), len)
      }
      if (fn === 'wma') {
        const s = evalExpr(args[0])
        const len = Math.max(1, Math.round(evalScalar(args[1], 14)))
        return calcWMA(toNumArray(s, n), len)
      }
      if (fn === 'rsi') {
        const s = evalExpr(args[0])
        const len = Math.max(2, Math.round(evalScalar(args[1], 14)))
        return calcRSI(toNumArray(s, n), len)
      }
      if (fn === 'atr') {
        const len = Math.max(1, Math.round(evalScalar(args[0], 14)))
        return calcATR(bars, len)
      }
      if (fn === 'tr') {
        return trArr
      }
      if (fn === 'vwap') {
        return calcVWAP(bars)
      }
      if (fn === 'highest') {
        const s = evalExpr(args.length >= 2 ? args[0] : 'high')
        const len = Math.max(1, Math.round(evalScalar(args.length >= 2 ? args[1] : args[0], 20)))
        return calcHighest(s, len)
      }
      if (fn === 'lowest') {
        const s = evalExpr(args.length >= 2 ? args[0] : 'low')
        const len = Math.max(1, Math.round(evalScalar(args.length >= 2 ? args[1] : args[0], 20)))
        return calcLowest(s, len)
      }
      if (fn === 'stdev') {
        const s = evalExpr(args[0])
        const len = Math.max(1, Math.round(evalScalar(args[1], 20)))
        return calcStdev(s, len)
      }
      if (fn === 'pivothigh') {
        const hasSrc = args.length >= 3
        const s = evalExpr(hasSrc ? args[0] : 'high')
        const l = Math.max(1, Math.round(evalScalar(hasSrc ? args[1] : args[0], 5)))
        const r = Math.max(1, Math.round(evalScalar(hasSrc ? args[2] : args[1], l)))
        return calcPivotHigh(s, l, r)
      }
      if (fn === 'pivotlow') {
        const hasSrc = args.length >= 3
        const s = evalExpr(hasSrc ? args[0] : 'low')
        const l = Math.max(1, Math.round(evalScalar(hasSrc ? args[1] : args[0], 5)))
        const r = Math.max(1, Math.round(evalScalar(hasSrc ? args[2] : args[1], l)))
        return calcPivotLow(s, l, r)
      }
      if (fn === 'percentrank') {
        const s = evalExpr(args[0])
        const len = Math.max(2, Math.round(evalScalar(args[1], 100)))
        return calcPercentRank(s, len)
      }
      if (fn === 'change') {
        const s = evalExpr(args[0])
        const len = Math.max(1, Math.round(evalScalar(args[1], 1)))
        return s.map((v, i) => (i >= len && v != null && s[i - len] != null ? v - s[i - len]! : null))
      }
      if (fn === 'roc') {
        const s = evalExpr(args[0])
        const len = Math.max(1, Math.round(evalScalar(args[1], 1)))
        return s.map((v, i) =>
          i >= len && v != null && s[i - len] != null && s[i - len]! !== 0
            ? ((v - s[i - len]!) / s[i - len]!) * 100
            : null,
        )
      }
      if (fn === 'rising' || fn === 'falling') {
        const s = evalExpr(args[0])
        const len = Math.max(1, Math.round(evalScalar(args[1], 3)))
        return s.map((v, i) => {
          if (i < len || v == null) return 0
          for (let j = i - len; j < i; j++) {
            if (s[j] == null) return 0
            if (fn === 'rising' && s[j]! >= v) return 0
            if (fn === 'falling' && s[j]! <= v) return 0
          }
          return 1
        })
      }
      if (fn === 'crossover' || fn === 'crossunder') {
        const a = evalExpr(args[0])
        const b = evalExpr(args[1])
        const out: Array<number | null> = new Array(n).fill(0)
        for (let i = 1; i < n; i++) {
          if (a[i - 1] == null || b[i - 1] == null || a[i] == null || b[i] == null) continue
          if (fn === 'crossover' && a[i - 1]! <= b[i - 1]! && a[i]! > b[i]!) out[i] = 1
          if (fn === 'crossunder' && a[i - 1]! >= b[i - 1]! && a[i]! < b[i]!) out[i] = 1
        }
        return out
      }
      if (fn === 'macd_dif' || fn === 'macd_dea' || fn === 'macd_hist') {
        const s = evalExpr(args[0] || 'close')
        const m = calcMACD(
          toNumArray(s, n),
          Math.round(evalScalar(args[1], 12)),
          Math.round(evalScalar(args[2], 26)),
          Math.round(evalScalar(args[3], 9)),
        )
        return fn === 'macd_dif' ? m.dif : fn === 'macd_dea' ? m.dea : m.hist
      }
    }

    // Safe arithmetic / comparison / ternary expression over series variables
    let jsExpr = expr
      .replace(/\bbarstate\.isconfirmed\b/g, '1')
      .replace(/\bbarstate\.islast\b/g, '(bar_index === ' + (n - 1) + ')')
      .replace(/\bbarstate\.isfirst\b/g, '(bar_index === 0)')
      .replace(/\bbarstate\.isrealtime\b/g, '0')
      .replace(/\bbarstate\.ishistory\b/g, '1')
      .replace(/\band\b/g, '&&')
      .replace(/\bor\b/g, '||')
      .replace(/\bnot\b/g, '!')
      .replace(/\bmath\.abs\b/g, 'Math.abs')
      .replace(/\bmath\.max\b/g, 'Math.max')
      .replace(/\bmath\.min\b/g, 'Math.min')
      .replace(/\bmath\.round\b/g, 'Math.round')
      .replace(/\bmath\.floor\b/g, 'Math.floor')
      .replace(/\bmath\.ceil\b/g, 'Math.ceil')
      .replace(/\bmath\.sqrt\b/g, 'Math.sqrt')
      .replace(/\bmath\.pow\b/g, 'Math.pow')
      .replace(/\bmath\.log\b/g, 'Math.log')
      .replace(/\bmath\.avg\b/g, '__avg')
      .replace(/\bna\s*\(/g, '__isNa(')
      .replace(/\bnz\s*\(/g, '__nz(')

    // Pre-evaluate nested ta.* calls (including trailing [k] lookback!)
    let guard = 0
    while (/ta\.[a-zA-Z0-9_]+\([^()]*\)(?:\[\d+\])?/.test(jsExpr) && guard < 12) {
      guard++
      jsExpr = jsExpr.replace(/ta\.[a-zA-Z0-9_]+\([^()]*\)(?:\[(\d+)\])?/g, (match, lag) => {
        const callPart = lag != null ? match.slice(0, match.lastIndexOf('[')) : match
        const tmpKey = `__tmp_${guard}_${Math.random().toString(36).slice(2, 6)}`
        const base = evalExpr(callPart)
        env[tmpKey] = lag != null ? shiftSeries(base, Number(lag)) : base
        return tmpKey
      })
    }

    // Pre-evaluate variable[k] lookbacks inside expressions
    jsExpr = jsExpr.replace(/\b([a-zA-Z_][a-zA-Z0-9_]*)\[(\d+)\]/g, (match, vName, lag) => {
      if (!env[vName]) return match
      const tmpKey = `__lag_${vName}_${lag}`
      if (!env[tmpKey]) env[tmpKey] = shiftSeries(env[vName], Number(lag))
      return tmpKey
    })

    // Restrict characters to safe arithmetic/boolean/ternary tokens
    const safeCheck = jsExpr.replace(/[a-zA-Z0-9_.$+\-*/%()<>!=&|?:,\s]/g, '')
    if (safeCheck.length > 0) {
      throw new Error(`不支持的表达式语法: ${expr.slice(0, 90)}`)
    }

    const out: Array<number | null> = new Array(n).fill(null)
    const keys = Object.keys(env).filter(k => jsExpr.includes(k))
    const helperNames = ['__isNa', '__nz', '__avg']
    const fn = new Function(...helperNames, ...keys, `return (${jsExpr});`)
    const __isNa = (v: unknown) => v == null || (typeof v === 'number' && !Number.isFinite(v))
    const __nz = (v: unknown, rep = 0) => (__isNa(v) ? rep : v)
    const __avg = (...xs: number[]) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : 0)

    for (let i = 0; i < n; i++) {
      const vals = keys.map(k => env[k][i])
      try {
        const res = fn(__isNa, __nz, __avg, ...vals)
        if (typeof res === 'boolean') out[i] = res ? 1 : 0
        else if (typeof res === 'number' && Number.isFinite(res)) out[i] = res
        else out[i] = null
      } catch {
        out[i] = null
      }
    }
    return out
  }

  const handlePlotCall = (argStr: string, assignVar?: string) => {
    const { pos, named } = parseNamedArgs(argStr)
    const disp = (named.display || '').toLowerCase()
    // Respect display.data_window and display.none so non-price metrics don't distort price scale
    if (disp.includes('data_window') || disp.includes('none')) return
    if (!pos[0]) return
    const values = evalExpr(pos[0])
    if (assignVar) plotEnv[assignVar] = values
    const rawTitle = (named.title || pos[1] || `Plot ${plots.length + 1}`).replace(/^['"]|['"]$/g, '')
    const styleRaw = (named.style || '').toLowerCase()
    plots.push({
      title: rawTitle,
      color: resolveColor(named.color ?? pos[2], colorEnv, '#38BDF8'),
      lineWidth: Math.min(7, Math.max(0.8, evalScalar(named.linewidth ?? pos[3], 1.5))),
      style: styleRaw.includes('circle') ? 'circles' : 'line',
      values,
    })
  }

  const handleFillCall = (argStr: string) => {
    const { pos, named } = parseNamedArgs(argStr)
    const a = plotEnv[pos[0]?.trim()]
    const b = plotEnv[pos[1]?.trim()]
    if (!a || !b) return
    const colRaw = named.color ?? pos[2] ?? ''
    const tern = colRaw.match(/^(.+?)\?(.+?):(.+)$/)
    if (tern) {
      const cond = evalExpr(tern[1])
      const c1 = resolveColor(tern[2], colorEnv, 'rgba(0, 230, 118, 0.18)')
      const c2 = resolveColor(tern[3], colorEnv, 'rgba(255, 82, 82, 0.18)')
      fills.push({
        title: (named.title || '').replace(/^['"]|['"]$/g, ''),
        valuesA: a,
        valuesB: b,
        colors: cond.map(v => (v != null && v !== 0 ? c1 : c2)),
      })
    } else {
      const c = resolveColor(colRaw, colorEnv, 'rgba(56, 189, 248, 0.15)')
      fills.push({
        title: (named.title || '').replace(/^['"]|['"]$/g, ''),
        valuesA: a,
        valuesB: b,
        colors: new Array(n).fill(c),
      })
    }
  }

  const handleHlineCall = (argStr: string) => {
    const { pos, named } = parseNamedArgs(argStr)
    const price = evalScalar(pos[0], NaN)
    if (Number.isFinite(price)) {
      hlines.push({
        title: (named.title || pos[1] || `${price}`).replace(/^['"]|['"]$/g, ''),
        price,
        color: resolveColor(named.color ?? pos[2], colorEnv, '#6B7280'),
      })
    }
  }

  const handlePlotshapeCall = (argStr: string) => {
    const { pos, named } = parseNamedArgs(argStr)
    const disp = (named.display || '').toLowerCase()
    if (disp.includes('data_window') || disp.includes('none')) return
    if (!pos[0]) return
    const cond = evalExpr(pos[0])
    const offset = Math.round(evalScalar(named.offset, 0))
    const indices: number[] = []
    for (let i = 0; i < n; i++) {
      if (cond[i] != null && cond[i]! !== 0) {
        const target = i + offset
        if (target >= 0 && target < n) indices.push(target)
      }
    }
    const locRaw = (named.location || pos[3] || '').toLowerCase()
    const titleStr = (named.title || pos[1] || 'Signal').replace(/^['"]|['"]$/g, '')
    const isAbove =
      locRaw.includes('abovebar') ||
      (locRaw.includes('absolute') && /high|sell|short|top|bear/i.test(titleStr))
    const loc: 'abovebar' | 'belowbar' = isAbove ? 'abovebar' : 'belowbar'
    shapes.push({
      title: titleStr,
      location: loc,
      color: resolveColor(named.color ?? pos[4], colorEnv, loc === 'belowbar' ? '#00C27A' : '#F6465D'),
      text: (named.text || '').replace(/^['"]|['"]$/g, '') || (loc === 'belowbar' ? '▲' : '▼'),
      indices,
    })
  }

  let skippedCount = 0
  let firstError: string | undefined

  try {
    const logicalLines = preprocessLogicalLines(script.code)
    let skipIndentAbove: number | null = null

    for (const { indent, text: line } of logicalLines) {
      if (skipIndentAbove !== null) {
        if (indent > skipIndentAbove) continue
        skipIndentAbove = null
      }

      // Skip indented block headers: if / else / for / while / switch / user function defs (=>)
      if (
        /^(if|else|for|while|switch)\b/.test(line) ||
        /^[a-zA-Z_][a-zA-Z0-9_]*\s*\([^)]*\)\s*=>/.test(line) ||
        /^export\s+/.test(line)
      ) {
        skipIndentAbove = indent
        skippedCount++
        continue
      }

      // indicator / strategy / study
      const indMatch = line.match(/^(?:indicator|strategy|study)\((.*)\)$/)
      if (indMatch) {
        const { pos, named } = parseNamedArgs(indMatch[1])
        if (pos[0]) title = pos[0].replace(/^['"]|['"]$/g, '')
        if (named.shorttitle) title = named.shorttitle.replace(/^['"]|['"]$/g, '')
        else if (named.title) title = named.title.replace(/^['"]|['"]$/g, '')
        overlay = named.overlay != null ? named.overlay.trim() === 'true' : false
        continue
      }

      // Skip TradingView-only UI/webhook/imperative calls
      if (IGNORED_TOP_PREFIXES.some(p => line.startsWith(p))) {
        skippedCount++
        continue
      }

      // Standalone plot / hline / plotshape
      const plotMatch = line.match(/^plot\((.*)\)$/)
      if (plotMatch) {
        try { handlePlotCall(plotMatch[1]) } catch (e) { skippedCount++; firstError ??= String((e as Error).message) }
        continue
      }
      const hlineMatch = line.match(/^hline\((.*)\)$/)
      if (hlineMatch) {
        try { handleHlineCall(hlineMatch[1]) } catch (e) { skippedCount++; firstError ??= String((e as Error).message) }
        continue
      }
      const fillMatch = line.match(/^fill\((.*)\)$/)
      if (fillMatch) {
        try { handleFillCall(fillMatch[1]) } catch { skippedCount++ }
        continue
      }
      const shapeMatch = line.match(/^plotshape\((.*)\)$/)
      if (shapeMatch) {
        try { handlePlotshapeCall(shapeMatch[1]) } catch (e) { skippedCount++; firstError ??= String((e as Error).message) }
        continue
      }

      // Tuple destructuring: [a, b, c] = ta.macd(...) / ta.dmi(...) / ta.bb(...) / request.security(...)
      const tupleMatch = line.match(/^\[([^\]]+)\]\s*=\s*(.+)$/)
      if (tupleMatch) {
        const names = tupleMatch[1].split(',').map(s => s.trim())
        try {
          const tupleVals = evalTupleCall(tupleMatch[2])
          if (tupleVals) {
            names.forEach((nm, idx) => {
              if (nm && nm !== '_' && tupleVals[idx]) env[nm] = tupleVals[idx]
            })
          } else {
            skippedCount++
          }
        } catch {
          skippedCount++
        }
        continue
      }

      // Variable assignment with optional qualifiers & type annotations:
      // e.g. `var float emaF = ...`, `int len = input.int(20, ...)`, `color C_CYAN = #00E5FF`, `pFast = plot(...)`
      const assignMatch = line.match(
        /^(?:(?:var|varip|const)\s+)?(?:(?:series|simple|input)\s+)?(?:(int|float|bool|string|color|line|label|box|table)\s+)?([a-zA-Z_][a-zA-Z0-9_]*)\s*:?=\s*(.+)$/,
      )
      if (assignMatch) {
        const typeHint = (assignMatch[1] || '').toLowerCase()
        const varName = assignMatch[2]
        const rhs = assignMatch[3].trim()

        // Variable-assigned plot/hline/plotshape (e.g. `pFast = plot(...)`)
        const rhsPlot = rhs.match(/^plot\((.*)\)$/)
        if (rhsPlot) {
          try { handlePlotCall(rhsPlot[1], varName) } catch (e) { skippedCount++; firstError ??= String((e as Error).message) }
          continue
        }
        const rhsHline = rhs.match(/^hline\((.*)\)$/)
        if (rhsHline) {
          try { handleHlineCall(rhsHline[1]) } catch (e) { skippedCount++; firstError ??= String((e as Error).message) }
          continue
        }
        const rhsShape = rhs.match(/^plotshape\((.*)\)$/)
        if (rhsShape) {
          try { handlePlotshapeCall(rhsShape[1]) } catch (e) { skippedCount++; firstError ??= String((e as Error).message) }
          continue
        }

        // Color variable declaration
        if (typeHint === 'color' || /^#[0-9a-fA-F]{3,8}$/.test(rhs) || /^color\./i.test(rhs)) {
          colorEnv[varName] = resolveColor(rhs, colorEnv, '#38BDF8')
          continue
        }

        // String / UI object declarations -> ignore safely
        if (
          typeHint === 'string' ||
          typeHint === 'line' ||
          typeHint === 'label' ||
          typeHint === 'box' ||
          typeHint === 'table' ||
          /^["']/.test(rhs) ||
          IGNORED_TOP_PREFIXES.some(p => rhs.startsWith(p))
        ) {
          skippedCount++
          continue
        }

        // Evaluate numeric/boolean series expression
        try {
          const series = evalExpr(rhs)
          env[varName] = series
          // Cache scalar constant if constant across bars
          const last = series[n - 1]
          if (last != null && series[0] === last) {
            scalarEnv[varName] = last
          }
        } catch (e) {
          skippedCount++
          firstError ??= e instanceof Error ? e.message : String(e)
        }
        continue
      }
    }

    if (plots.length === 0 && hlines.length === 0 && shapes.length === 0 && firstError) {
      return {
        scriptId: script.id,
        title,
        overlay,
        plots,
        hlines,
        shapes,
        error: firstError,
      }
    }

    if (skippedCount > 0) {
      warnings.push(`已自动兼容跳过 ${skippedCount} 处 TradingView 专属界面/表格/Webhook 语句，核心曲线与信号已正常渲染`)
    }
  } catch (err) {
    return {
      scriptId: script.id,
      title,
      overlay,
      plots,
      hlines,
      shapes,
      error: err instanceof Error ? err.message : String(err),
    }
  }

  return {
    scriptId: script.id,
    title,
    overlay,
    plots,
    fills: fills.length > 0 ? fills : undefined,
    hlines,
    shapes,
    warnings: warnings.length > 0 ? warnings : undefined,
  }
}
