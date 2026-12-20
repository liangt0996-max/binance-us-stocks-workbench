/**
 * Client-side Pine Script v5 Subset Interpreter & Script Library
 * Supports:
 *   indicator("Title", overlay=true|false)
 *   Series: open, high, low, close, volume, hl2, hlc3, ohlc4, bar_index
 *   TA functions: ta.sma, ta.ema, ta.rsi, ta.atr, ta.highest, ta.lowest, ta.stdev,
 *                 ta.crossover, ta.crossunder, ta.vwap, ta.macd_dif, ta.macd_dea, ta.macd_hist
 *   Plots: plot(expr, title="...", color=#hex|color.xxx, linewidth=N)
 *          hline(value, title="...", color=#hex|color.xxx)
 *          plotshape(cond, title="...", location=location.belowbar|abovebar, color=..., text="...")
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
  'color.red': '#F6465D',
  'color.blue': '#38BDF8',
  'color.orange': '#F5A623',
  'color.yellow': '#FACC15',
  'color.purple': '#A78BFA',
  'color.white': '#F5F7FA',
  'color.gray': '#9CA3AF',
  'color.aqua': '#2DD4BF',
}

function resolveColor(raw: string | undefined, fallback = '#38BDF8'): string {
  if (!raw) return fallback
  const cleaned = raw.trim().replace(/^['"]|['"]$/g, '')
  if (cleaned.startsWith('#')) return cleaned
  return COLOR_MAP[cleaned.toLowerCase()] ?? fallback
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
    const eqIdx = p.indexOf('=')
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
  for (let i = 0; i < n; i++) out[i] = val[i] ?? 0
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

export function evaluatePineScript(script: PineScriptItem, bars: OhlcvBar[]): PineEvalResult {
  const n = bars.length
  let title = script.name
  let overlay = true
  const plots: PinePlotOutput[] = []
  const hlines: PineHlineOutput[] = []
  const shapes: PineShapeOutput[] = []

  if (n === 0) {
    return { scriptId: script.id, title, overlay, plots, hlines, shapes }
  }

  const env: Record<string, Array<number | null>> = {
    open: bars.map(b => b.open),
    high: bars.map(b => b.high),
    low: bars.map(b => b.low),
    close: bars.map(b => b.close),
    volume: bars.map(b => b.volume),
    hl2: bars.map(b => (b.high + b.low) / 2),
    hlc3: bars.map(b => (b.high + b.low + b.close) / 3),
    ohlc4: bars.map(b => (b.open + b.high + b.low + b.close) / 4),
    bar_index: bars.map((_, i) => i),
  }

  const evalExpr = (raw: string): Array<number | null> => {
    const expr = raw.trim()
    // Direct number literal
    if (/^-?\d+(\.\d+)?$/.test(expr)) {
      const v = Number(expr)
      return new Array(n).fill(v)
    }
    // Direct variable
    if (/^[a-zA-Z_][a-zA-Z0-9_]*$/.test(expr) && env[expr]) {
      return env[expr]
    }
    // ta.* function call
    const taMatch = expr.match(/^ta\.([a-zA-Z0-9_]+)\((.*)\)$/)
    if (taMatch) {
      const fn = taMatch[1].toLowerCase()
      const args = splitArgs(taMatch[2])
      if (fn === 'sma') {
        const s = evalExpr(args[0])
        const len = Math.max(1, Math.round(Number(args[1]) || 14))
        return calcSMA(toNumArray(s, n), len)
      }
      if (fn === 'ema') {
        const s = evalExpr(args[0])
        const len = Math.max(1, Math.round(Number(args[1]) || 14))
        return calcEMA(toNumArray(s, n), len)
      }
      if (fn === 'rsi') {
        const s = evalExpr(args[0])
        const len = Math.max(2, Math.round(Number(args[1]) || 14))
        return calcRSI(toNumArray(s, n), len)
      }
      if (fn === 'atr') {
        const len = Math.max(1, Math.round(Number(args[0]) || 14))
        return calcATR(bars, len)
      }
      if (fn === 'vwap') {
        return calcVWAP(bars)
      }
      if (fn === 'highest') {
        const s = evalExpr(args[0])
        const len = Math.max(1, Math.round(Number(args[1]) || 20))
        return calcHighest(s, len)
      }
      if (fn === 'lowest') {
        const s = evalExpr(args[0])
        const len = Math.max(1, Math.round(Number(args[1]) || 20))
        return calcLowest(s, len)
      }
      if (fn === 'stdev') {
        const s = evalExpr(args[0])
        const len = Math.max(1, Math.round(Number(args[1]) || 20))
        return calcStdev(s, len)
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
          Math.round(Number(args[1]) || 12),
          Math.round(Number(args[2]) || 26),
          Math.round(Number(args[3]) || 9),
        )
        return fn === 'macd_dif' ? m.dif : fn === 'macd_dea' ? m.dea : m.hist
      }
    }

    // Safe arithmetic / comparison expression over series variables
    const varNames = Object.keys(env).sort((a, b) => b.length - a.length)
    let jsExpr = expr
      .replace(/\band\b/g, '&&')
      .replace(/\bor\b/g, '||')
      .replace(/\bnot\b/g, '!')
      .replace(/\bmath\.abs\b/g, 'Math.abs')
      .replace(/\bmath\.max\b/g, 'Math.max')
      .replace(/\bmath\.min\b/g, 'Math.min')

    // Pre-evaluate nested ta.* calls if any
    let guard = 0
    while (/ta\.[a-zA-Z0-9_]+\([^()]*\)/.test(jsExpr) && guard < 8) {
      guard++
      jsExpr = jsExpr.replace(/ta\.[a-zA-Z0-9_]+\([^()]*\)/g, match => {
        const tmpKey = `__tmp_${guard}_${Math.random().toString(36).slice(2, 6)}`
        env[tmpKey] = evalExpr(match)
        varNames.push(tmpKey)
        return tmpKey
      })
    }

    // Restrict characters to safe arithmetic/boolean tokens
    const safeCheck = jsExpr.replace(/[a-zA-Z0-9_.$+\-*/%()<>!=&|?:,\s]/g, '')
    if (safeCheck.length > 0) {
      throw new Error(`不支持的表达式语法: ${expr}`)
    }

    const out: Array<number | null> = new Array(n).fill(null)
    const keys = Object.keys(env)
    const fn = new Function(...keys, `return (${jsExpr});`)
    for (let i = 0; i < n; i++) {
      const vals = keys.map(k => env[k][i])
      if (vals.some((v, idx) => v == null && jsExpr.includes(keys[idx]))) {
        out[i] = null
        continue
      }
      const res = fn(...vals)
      if (typeof res === 'boolean') out[i] = res ? 1 : 0
      else if (typeof res === 'number' && Number.isFinite(res)) out[i] = res
      else out[i] = null
    }
    return out
  }

  try {
    const lines = script.code.split(/\r?\n/)
    for (const rawLine of lines) {
      const line = rawLine.replace(/\/\/.*$/, '').trim()
      if (!line) continue

      const indMatch = line.match(/^indicator\((.*)\)$/)
      if (indMatch) {
        const { pos, named } = parseNamedArgs(indMatch[1])
        if (pos[0]) title = pos[0].replace(/^['"]|['"]$/g, '')
        if (named.title) title = named.title.replace(/^['"]|['"]$/g, '')
        if (named.overlay != null) overlay = named.overlay.trim() !== 'false'
        continue
      }

      const plotMatch = line.match(/^plot\((.*)\)$/)
      if (plotMatch) {
        const { pos, named } = parseNamedArgs(plotMatch[1])
        if (!pos[0]) continue
        const values = evalExpr(pos[0])
        plots.push({
          title: (named.title || pos[1] || `Plot ${plots.length + 1}`).replace(/^['"]|['"]$/g, ''),
          color: resolveColor(named.color, '#38BDF8'),
          lineWidth: Number(named.linewidth) || 1.5,
          values,
        })
        continue
      }

      const hlineMatch = line.match(/^hline\((.*)\)$/)
      if (hlineMatch) {
        const { pos, named } = parseNamedArgs(hlineMatch[1])
        const price = Number(pos[0])
        if (Number.isFinite(price)) {
          hlines.push({
            title: (named.title || `${price}`).replace(/^['"]|['"]$/g, ''),
            price,
            color: resolveColor(named.color, '#6B7280'),
          })
        }
        continue
      }

      const shapeMatch = line.match(/^plotshape\((.*)\)$/)
      if (shapeMatch) {
        const { pos, named } = parseNamedArgs(shapeMatch[1])
        if (!pos[0]) continue
        const cond = evalExpr(pos[0])
        const indices: number[] = []
        for (let i = 0; i < n; i++) {
          if (cond[i] && cond[i]! > 0) indices.push(i)
        }
        const loc = (named.location || '').includes('abovebar') ? 'abovebar' : 'belowbar'
        shapes.push({
          title: (named.title || 'Signal').replace(/^['"]|['"]$/g, ''),
          location: loc,
          color: resolveColor(named.color, loc === 'belowbar' ? '#00C27A' : '#F6465D'),
          text: (named.text || '●').replace(/^['"]|['"]$/g, ''),
          indices,
        })
        continue
      }

      // Variable assignment: foo = expr
      const assignMatch = line.match(/^([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*(.+)$/)
      if (assignMatch) {
        const varName = assignMatch[1]
        const rhs = assignMatch[2]
        env[varName] = evalExpr(rhs)
      }
    }
    return { scriptId: script.id, title, overlay, plots, hlines, shapes }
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
}
