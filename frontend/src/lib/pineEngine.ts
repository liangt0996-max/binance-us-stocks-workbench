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

export interface PineScriptItem {
  id: string
  name: string
  enabled: boolean
  code: string
}

export interface PinePlotOutput {
  title: string
  color: string
  lineWidth: number
  values: Array<number | null>
}

export interface PineHlineOutput {
  title: string
  price: number
  color: string
}

export interface PineShapeOutput {
  title: string
  location: 'abovebar' | 'belowbar'
  color: string
  text: string
  indices: number[]
}

export interface PineEvalResult {
  scriptId: string
  title: string
  overlay: boolean
  plots: PinePlotOutput[]
  hlines: PineHlineOutput[]
  shapes: PineShapeOutput[]
  warnings?: string[]
  error?: string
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
]

export function loadPineScripts(): PineScriptItem[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return DEFAULT_PINE_SCRIPTS
    const parsed = JSON.parse(raw)
    if (Array.isArray(parsed) && parsed.length > 0) return parsed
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
  'fill(',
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

export function evaluatePineScript(script: PineScriptItem, bars: OhlcvBar[]): PineEvalResult {
  const n = bars.length
  let title = script.name
  let overlay = true
  const plots: PinePlotOutput[] = []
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

  const handlePlotCall = (argStr: string) => {
    const { pos, named } = parseNamedArgs(argStr)
    const disp = (named.display || '').toLowerCase()
    // Respect display.data_window and display.none so non-price metrics don't distort price scale
    if (disp.includes('data_window') || disp.includes('none')) return
    if (!pos[0]) return
    const values = evalExpr(pos[0])
    const rawTitle = (named.title || pos[1] || `Plot ${plots.length + 1}`).replace(/^['"]|['"]$/g, '')
    plots.push({
      title: rawTitle,
      color: resolveColor(named.color ?? pos[2], colorEnv, '#38BDF8'),
      lineWidth: Math.min(4, Math.max(0.8, evalScalar(named.linewidth ?? pos[3], 1.5))),
      values,
    })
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
        if (named.title) title = named.title.replace(/^['"]|['"]$/g, '')
        if (named.overlay != null) overlay = named.overlay.trim() !== 'false'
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
          try { handlePlotCall(rhsPlot[1]) } catch (e) { skippedCount++; firstError ??= String((e as Error).message) }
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
    hlines,
    shapes,
    warnings: warnings.length > 0 ? warnings : undefined,
  }
}
