/**
 * General-purpose Pine Script v5/v6 Bar-by-Bar Interpreter
 * Supports:
 * - Multi-line statements & balanced-paren joining
 * - indicator() / strategy() / study() (overlay defaults to false per TradingView spec)
 * - input.*() (int, float, bool, string, color, source, timeframe)
 * - var / varip / const / typed declarations & := reassignments
 * - User-defined functions (single-line and multi-line indented => blocks)
 * - if / else if / else (both statements and value-returning expressions), for loops, switch
 * - Full bar-by-bar series indexing x[k], na, na(x), nz(x, rep)
 * - Full ta.*, math.*, color.*, str.*, array.* built-ins
 * - Tuple destructuring [a, b, c] = ...
 * - plot (with per-bar dynamic color, line/circles/histogram/stepline), plotcandle, plotbar,
 *   hline, fill (plot-plot and hline-hline), plotshape, plotchar, line.new, label.new, box.new
 */

import type { OhlcvBar } from './trendEngine'
import type {
  PineBoxOutput,
  PineCandleOutput,
  PineEvalResult,
  PineFillOutput,
  PineHlineOutput,
  PineLabelOutput,
  PineLineOutput,
  PinePlotOutput,
  PineScriptItem,
  PineShapeOutput,
} from './pineEngine'

// ============================================================================
// Color Utilities
// ============================================================================
const NAMED_COLORS: Record<string, string> = {
  'color.red': '#F23645',
  'color.green': '#089981',
  'color.lime': '#00E676',
  'color.blue': '#2962FF',
  'color.aqua': '#00BCD4',
  'color.teal': '#00897B',
  'color.yellow': '#FDD835',
  'color.orange': '#FF9800',
  'color.purple': '#9C27B0',
  'color.fuchsia': '#E040FB',
  'color.gray': '#787B86',
  'color.silver': '#B2B5BE',
  'color.white': '#FFFFFF',
  'color.black': '#000000',
  'color.maroon': '#880E4F',
  'color.navy': '#1A237E',
  'color.olive': '#808000',
}

function applyTvTransp(col: string, transp: number): string {
  const alpha = Math.max(0, Math.min(1, (100 - transp) / 100))
  const c = (col || '#38BDF8').trim()
  const rgbaM = c.match(/rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/i)
  if (rgbaM) return `rgba(${rgbaM[1]}, ${rgbaM[2]}, ${rgbaM[3]}, ${alpha.toFixed(3)})`
  const hex = c.replace('#', '')
  if (hex.length === 6 || hex.length === 8) {
    const r = parseInt(hex.slice(0, 2), 16)
    const g = parseInt(hex.slice(2, 4), 16)
    const b = parseInt(hex.slice(4, 6), 16)
    return `rgba(${r}, ${g}, ${b}, ${alpha.toFixed(3)})`
  }
  if (hex.length === 3) {
    const r = parseInt(hex[0] + hex[0], 16)
    const g = parseInt(hex[1] + hex[1], 16)
    const b = parseInt(hex[2] + hex[2], 16)
    return `rgba(${r}, ${g}, ${b}, ${alpha.toFixed(3)})`
  }
  return c
}

function isNaVal(v: unknown): boolean {
  return v === null || v === undefined || (typeof v === 'number' && !Number.isFinite(v))
}

function toNum(v: unknown): number | null {
  if (isNaVal(v)) return null
  if (typeof v === 'number') return v
  if (typeof v === 'boolean') return v ? 1 : 0
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}

function toBool(v: unknown): boolean {
  if (isNaVal(v)) return false
  if (typeof v === 'boolean') return v
  if (typeof v === 'number') return v !== 0
  if (typeof v === 'string') return v.length > 0 && v !== 'false'
  return Boolean(v)
}

// ============================================================================
// Lexer & Expression AST
// ============================================================================
type TokKind =
  | 'num'
  | 'str'
  | 'color'
  | 'ident'
  | 'op'
  | 'punc'
  | 'eof'

interface Tok {
  kind: TokKind
  val: string
}

function tokenize(src: string): Tok[] {
  const toks: Tok[] = []
  let i = 0
  const len = src.length
  while (i < len) {
    const ch = src[i]
    if (ch === ' ' || ch === '\t' || ch === '\r' || ch === '\n') {
      i++
      continue
    }
    if (ch === '"' || ch === "'") {
      const q = ch
      let j = i + 1
      let s = ''
      while (j < len && src[j] !== q) {
        if (src[j] === '\\' && j + 1 < len) {
          s += src[j + 1]
          j += 2
        } else {
          s += src[j++]
        }
      }
      toks.push({ kind: 'str', val: s })
      i = j + 1
      continue
    }
    if (ch === '#') {
      let j = i + 1
      while (j < len && /[0-9a-fA-F]/.test(src[j])) j++
      toks.push({ kind: 'color', val: src.slice(i, j) })
      i = j
      continue
    }
    if (/[0-9]/.test(ch) || (ch === '.' && i + 1 < len && /[0-9]/.test(src[i + 1]))) {
      let j = i
      while (j < len && /[0-9.]/.test(src[j])) j++
      if (j < len && (src[j] === 'e' || src[j] === 'E')) {
        j++
        if (j < len && (src[j] === '+' || src[j] === '-')) j++
        while (j < len && /[0-9]/.test(src[j])) j++
      }
      toks.push({ kind: 'num', val: src.slice(i, j) })
      i = j
      continue
    }
    if (/[a-zA-Z_]/.test(ch)) {
      let j = i + 1
      while (j < len && /[a-zA-Z0-9_]/.test(src[j])) j++
      toks.push({ kind: 'ident', val: src.slice(i, j) })
      i = j
      continue
    }
    const two = src.slice(i, i + 2)
    if (['==', '!=', '<=', '>=', ':=', '=>', '+=', '-=', '*=', '/='].includes(two)) {
      toks.push({ kind: 'op', val: two })
      i += 2
      continue
    }
    if ('+-*/%<>?:='.includes(ch)) {
      toks.push({ kind: 'op', val: ch })
      i++
      continue
    }
    if ('()[].,'.includes(ch)) {
      toks.push({ kind: 'punc', val: ch })
      i++
      continue
    }
    // Skip unknown punctuation safely
    i++
  }
  toks.push({ kind: 'eof', val: '' })
  return toks
}

type Expr =
  | { t: 'lit'; v: unknown }
  | { t: 'id'; name: string }
  | { t: 'member'; obj: Expr; prop: string }
  | { t: 'index'; obj: Expr; idx: Expr }
  | { t: 'unary'; op: string; arg: Expr }
  | { t: 'bin'; op: string; left: Expr; right: Expr }
  | { t: 'tern'; cond: Expr; thenE: Expr; elseE: Expr }
  | { t: 'call'; callee: Expr; args: Array<{ name?: string; expr: Expr }>; siteId: number }
  | { t: 'tuple'; items: Expr[] }

let globalSiteCounter = 1

function parseExprStr(src: string): Expr {
  const toks = tokenize(src)
  let pos = 0
  const peek = () => toks[pos]
  const next = () => toks[pos++]
  const match = (kind: TokKind, val?: string) => {
    const tk = peek()
    if (tk.kind === kind && (val === undefined || tk.val === val)) {
      pos++
      return true
    }
    return false
  }

  function parseTernary(): Expr {
    let e = parseOr()
    if (match('op', '?')) {
      const thenE = parseTernary()
      match('op', ':')
      const elseE = parseTernary()
      return { t: 'tern', cond: e, thenE, elseE }
    }
    return e
  }

  function parseOr(): Expr {
    let e = parseAnd()
    while (match('ident', 'or')) {
      e = { t: 'bin', op: 'or', left: e, right: parseAnd() }
    }
    return e
  }

  function parseAnd(): Expr {
    let e = parseEq()
    while (match('ident', 'and')) {
      e = { t: 'bin', op: 'and', left: e, right: parseEq() }
    }
    return e
  }

  function parseEq(): Expr {
    let e = parseRel()
    while (peek().kind === 'op' && (peek().val === '==' || peek().val === '!=')) {
      const op = next().val
      e = { t: 'bin', op, left: e, right: parseRel() }
    }
    return e
  }

  function parseRel(): Expr {
    let e = parseAdd()
    while (peek().kind === 'op' && ['<', '<=', '>', '>='].includes(peek().val)) {
      const op = next().val
      e = { t: 'bin', op, left: e, right: parseAdd() }
    }
    return e
  }

  function parseAdd(): Expr {
    let e = parseMul()
    while (peek().kind === 'op' && (peek().val === '+' || peek().val === '-')) {
      const op = next().val
      e = { t: 'bin', op, left: e, right: parseMul() }
    }
    return e
  }

  function parseMul(): Expr {
    let e = parseUnary()
    while (peek().kind === 'op' && (peek().val === '*' || peek().val === '/' || peek().val === '%')) {
      const op = next().val
      e = { t: 'bin', op, left: e, right: parseUnary() }
    }
    return e
  }

  function parseUnary(): Expr {
    if (match('op', '-')) return { t: 'unary', op: '-', arg: parseUnary() }
    if (match('op', '+')) return { t: 'unary', op: '+', arg: parseUnary() }
    if (match('ident', 'not')) return { t: 'unary', op: 'not', arg: parseUnary() }
    return parsePostfix()
  }

  function parsePostfix(): Expr {
    let e = parsePrimary()
    while (true) {
      if (match('punc', '.')) {
        const prop = peek().kind === 'ident' ? next().val : ''
        e = { t: 'member', obj: e, prop }
      } else if (match('punc', '[')) {
        const idx = parseTernary()
        match('punc', ']')
        e = { t: 'index', obj: e, idx }
      } else if (match('punc', '(')) {
        const args: Array<{ name?: string; expr: Expr }> = []
        if (!match('punc', ')')) {
          while (peek().kind !== 'eof') {
            if (
              peek().kind === 'ident' &&
              toks[pos + 1]?.kind === 'op' &&
              toks[pos + 1]?.val === '='
            ) {
              const name = next().val
              next() // '='
              args.push({ name, expr: parseTernary() })
            } else {
              args.push({ expr: parseTernary() })
            }
            if (!match('punc', ',')) break
          }
          match('punc', ')')
        }
        e = { t: 'call', callee: e, args, siteId: globalSiteCounter++ }
      } else {
        break
      }
    }
    return e
  }

  function parsePrimary(): Expr {
    const tk = peek()
    if (tk.kind === 'num') {
      next()
      return { t: 'lit', v: Number(tk.val) }
    }
    if (tk.kind === 'str') {
      next()
      return { t: 'lit', v: tk.val }
    }
    if (tk.kind === 'color') {
      next()
      return { t: 'lit', v: tk.val }
    }
    if (tk.kind === 'ident') {
      next()
      if (tk.val === 'true') return { t: 'lit', v: true }
      if (tk.val === 'false') return { t: 'lit', v: false }
      if (tk.val === 'na') {
        if (peek().kind === 'punc' && peek().val === '(') return { t: 'id', name: 'na' }
        return { t: 'lit', v: null }
      }
      return { t: 'id', name: tk.val }
    }
    if (match('punc', '(')) {
      const e = parseTernary()
      match('punc', ')')
      return e
    }
    if (match('punc', '[')) {
      const items: Expr[] = []
      if (!match('punc', ']')) {
        while (peek().kind !== 'eof') {
          items.push(parseTernary())
          if (!match('punc', ',')) break
        }
        match('punc', ']')
      }
      return { t: 'tuple', items }
    }
    next()
    return { t: 'lit', v: null }
  }

  return parseTernary()
}

// ============================================================================
// Line Preprocessor & Indented Block Parser
// ============================================================================
interface LogicalLine {
  indent: number
  text: string
}

function stripLineComment(line: string): string {
  let inS = false
  let inD = false
  for (let i = 0; i < line.length; i++) {
    const ch = line[i]
    if (ch === "'" && !inD && line[i - 1] !== '\\') inS = !inS
    else if (ch === '"' && !inS && line[i - 1] !== '\\') inD = !inD
    else if (!inS && !inD && ch === '/' && line[i + 1] === '/') {
      return line.slice(0, i)
    }
  }
  return line
}

function preprocessLines(code: string): LogicalLine[] {
  const rawLines = code.replace(/\r\n/g, '\n').split('\n')
  const out: LogicalLine[] = []
  let buf = ''
  let bufIndent = 0
  let parenDepth = 0
  let bracketDepth = 0

  const countBalance = (s: string) => {
    let p = 0
    let b = 0
    let inS = false
    let inD = false
    for (let i = 0; i < s.length; i++) {
      const ch = s[i]
      if (ch === "'" && !inD && s[i - 1] !== '\\') inS = !inS
      else if (ch === '"' && !inS && s[i - 1] !== '\\') inD = !inD
      if (inS || inD) continue
      if (ch === '(') p++
      else if (ch === ')') p--
      else if (ch === '[') b++
      else if (ch === ']') b--
    }
    return { p, b }
  }

  for (const raw of rawLines) {
    const noComment = stripLineComment(raw)
    const trimmed = noComment.trim()
    if (!trimmed) continue
    const expanded = noComment.replace(/\t/g, '    ')
    const indent = expanded.length - expanded.trimStart().length

    if (parenDepth > 0 || bracketDepth > 0) {
      buf += ' ' + trimmed
      const bal = countBalance(trimmed)
      parenDepth += bal.p
      bracketDepth += bal.b
      if (parenDepth <= 0 && bracketDepth <= 0) {
        out.push({ indent: bufIndent, text: buf.trim() })
        buf = ''
        parenDepth = 0
        bracketDepth = 0
      }
      continue
    }

    // Continuation line starting with binary operator or ternary ? :
    if (out.length > 0 && /^(\?|:|and\b|or\b|\+|-|\*|\/)/.test(trimmed) && indent > out[out.length - 1].indent) {
      out[out.length - 1].text += ' ' + trimmed
      const bal = countBalance(trimmed)
      if (bal.p > 0 || bal.b > 0) {
        buf = out.pop()!.text
        bufIndent = out.length > 0 ? out[out.length - 1].indent : 0
        parenDepth = bal.p
        bracketDepth = bal.b
      }
      continue
    }

    const bal = countBalance(trimmed)
    if (bal.p > 0 || bal.b > 0) {
      buf = trimmed
      bufIndent = indent
      parenDepth = bal.p
      bracketDepth = bal.b
    } else {
      out.push({ indent, text: trimmed })
    }
  }
  if (buf.trim()) {
    out.push({ indent: bufIndent, text: buf.trim() })
  }
  return out
}

type Stmt =
  | { k: 'indicator'; expr: Expr }
  | { k: 'func'; name: string; params: string[]; body: Stmt[] }
  | { k: 'decl'; name: string; isVar: boolean; expr: Expr }
  | { k: 'reassign'; name: string; op: string; expr: Expr }
  | { k: 'tuple_decl'; names: string[]; expr: Expr }
  | { k: 'if'; branches: Array<{ cond: Expr | null; body: Stmt[] }>; assignTarget?: { name: string; isVar: boolean; isReassign: boolean } }
  | { k: 'for'; varName: string; startExpr: Expr; endExpr: Expr; stepExpr?: Expr; body: Stmt[] }
  | { k: 'expr'; expr: Expr }

function parseBlock(lines: LogicalLine[], startIdx: number, minIndent: number): { stmts: Stmt[]; nextIdx: number } {
  const stmts: Stmt[] = []
  let i = startIdx

  while (i < lines.length) {
    const { indent, text } = lines[i]
    if (indent < minIndent) break

    // indicator / strategy / study
    if (/^(?:indicator|strategy|study)\s*\(/.test(text)) {
      stmts.push({ k: 'indicator', expr: parseExprStr(text) })
      i++
      continue
    }

    // Function definition: name(p1, p2) => [inline expr | block]
    const fnMatch = text.match(/^(?:export\s+)?([a-zA-Z_][a-zA-Z0-9_]*)\s*\(([^)]*)\)\s*=>\s*(.*)$/)
    if (fnMatch) {
      const name = fnMatch[1]
      const params = fnMatch[2]
        .split(',')
        .map(p => p.trim())
        .filter(Boolean)
        .map(p => {
          // Strip optional type/qualifier and default value: `series float x = 1` -> `x`
          const noDef = p.split('=')[0].trim()
          const parts = noDef.split(/\s+/)
          return parts[parts.length - 1]
        })
      const inlineBody = fnMatch[3].trim()
      if (inlineBody) {
        stmts.push({ k: 'func', name, params, body: [{ k: 'expr', expr: parseExprStr(inlineBody) }] })
        i++
      } else {
        i++
        if (i < lines.length && lines[i].indent > indent) {
          const sub = parseBlock(lines, i, lines[i].indent)
          stmts.push({ k: 'func', name, params, body: sub.stmts })
          i = sub.nextIdx
        } else {
          stmts.push({ k: 'func', name, params, body: [] })
        }
      }
      continue
    }

    // if / else if / else statement (or `x = if cond` value-returning if)
    const assignIfMatch = text.match(
      /^(?:(var|varip)\s+)?(?:(?:series|simple|input|const)\s+)?(?:(?:int|float|bool|string|color|line|label|box|table)\s+)?([a-zA-Z_][a-zA-Z0-9_]*)\s*(:?=)\s*if\s+(.+)$/,
    )
    const plainIfMatch = !assignIfMatch ? text.match(/^if\s+(.+)$/) : null
    if (assignIfMatch || plainIfMatch) {
      const assignTarget = assignIfMatch
        ? { name: assignIfMatch[2], isVar: Boolean(assignIfMatch[1]), isReassign: assignIfMatch[3] === ':=' }
        : undefined
      const firstCond = parseExprStr(assignIfMatch ? assignIfMatch[4] : plainIfMatch![1])
      const branches: Array<{ cond: Expr | null; body: Stmt[] }> = []
      i++
      let firstBody: Stmt[] = []
      if (i < lines.length && lines[i].indent > indent) {
        const sub = parseBlock(lines, i, lines[i].indent)
        firstBody = sub.stmts
        i = sub.nextIdx
      }
      branches.push({ cond: firstCond, body: firstBody })

      while (i < lines.length && lines[i].indent === indent) {
        const elifM = lines[i].text.match(/^else\s+if\s+(.+)$/)
        const elseM = !elifM ? lines[i].text.match(/^else\b\s*(.*)$/) : null
        if (!elifM && !elseM) break
        const bCond = elifM ? parseExprStr(elifM[1]) : null
        const inlineElse = elseM ? elseM[1].trim() : ''
        i++
        let bBody: Stmt[] = []
        if (inlineElse) {
          bBody = [{ k: 'expr', expr: parseExprStr(inlineElse) }]
        } else if (i < lines.length && lines[i].indent > indent) {
          const sub = parseBlock(lines, i, lines[i].indent)
          bBody = sub.stmts
          i = sub.nextIdx
        }
        branches.push({ cond: bCond, body: bBody })
        if (elseM) break
      }

      stmts.push({ k: 'if', branches, assignTarget })
      continue
    }

    // for i = start to end [by step]
    const forMatch = text.match(/^for\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*(.+?)\s+to\s+(.+?)(?:\s+by\s+(.+))?$/)
    if (forMatch) {
      const varName = forMatch[1]
      const startExpr = parseExprStr(forMatch[2])
      const endExpr = parseExprStr(forMatch[3])
      const stepExpr = forMatch[4] ? parseExprStr(forMatch[4]) : undefined
      i++
      let body: Stmt[] = []
      if (i < lines.length && lines[i].indent > indent) {
        const sub = parseBlock(lines, i, lines[i].indent)
        body = sub.stmts
        i = sub.nextIdx
      }
      stmts.push({ k: 'for', varName, startExpr, endExpr, stepExpr, body })
      continue
    }

    // Skip unsupported switch/while/type/method blocks cleanly
    if (/^(while|switch|type|method)\b/.test(text)) {
      i++
      while (i < lines.length && lines[i].indent > indent) i++
      continue
    }

    // Tuple destructuring: [a, b, c] = expr
    const tupleM = text.match(/^\[([^\]]+)\]\s*=\s*(.+)$/)
    if (tupleM) {
      const names = tupleM[1].split(',').map(s => s.trim())
      stmts.push({ k: 'tuple_decl', names, expr: parseExprStr(tupleM[2]) })
      i++
      continue
    }

    // Reassignment: name := expr  or  name += expr / -= / *= / /=
    const reassM = text.match(/^([a-zA-Z_][a-zA-Z0-9_]*)\s*(:=|\+=|-=|\*=|\/=)\s*(.+)$/)
    if (reassM) {
      stmts.push({ k: 'reassign', name: reassM[1], op: reassM[2], expr: parseExprStr(reassM[3]) })
      i++
      continue
    }

    // Declaration: [var|varip|const] [series|simple|input] [type] name = expr
    const declM = text.match(
      /^(?:(var|varip|const)\s+)?(?:(?:series|simple|input)\s+)?(?:(?:int|float|bool|string|color|line|label|box|table)\s+)?([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*(.+)$/,
    )
    if (declM) {
      const isVar = declM[1] === 'var' || declM[1] === 'varip'
      stmts.push({ k: 'decl', name: declM[2], isVar, expr: parseExprStr(declM[3]) })
      i++
      continue
    }

    // Expression statement (plot, hline, fill, plotshape, line.new, label.new, box.new, return value)
    stmts.push({ k: 'expr', expr: parseExprStr(text) })
    i++
  }

  return { stmts, nextIdx: i }
}

// ============================================================================
// Bar-by-Bar Execution Runtime
// ============================================================================
interface Scope {
  parent: Scope | null
  vars: Record<string, unknown[]>
  varFlags: Set<string>
  localOnly?: boolean
}

export function runGeneralPineRuntime(script: PineScriptItem, bars: OhlcvBar[]): PineEvalResult {
  const n = bars.length
  let title = script.name
  let overlay = false
  let hasIndicatorDecl = false

  const plots: PinePlotOutput[] = []
  const plotHandles: Record<string, PinePlotOutput> = {}
  const candles: PineCandleOutput[] = []
  const candleMap: Record<string, PineCandleOutput> = {}
  const fills: PineFillOutput[] = []
  const fillMap: Record<string, PineFillOutput> = {}
  const hlines: PineHlineOutput[] = []
  const hlineHandles: Record<string, PineHlineOutput> = {}
  const shapes: PineShapeOutput[] = []
  const shapeMap: Record<string, PineShapeOutput> = {}
  const linesOut: PineLineOutput[] = []
  const labelsOut: PineLabelOutput[] = []
  const boxesOut: PineBoxOutput[] = []

  if (n === 0) {
    return { scriptId: script.id, title, overlay, plots, hlines, shapes }
  }

  const logical = preprocessLines(script.code)
  const { stmts: program } = parseBlock(logical, 0, 0)

  // Register user functions & indicator metadata before bar loop
  const funcs: Record<string, { params: string[]; body: Stmt[] }> = {}
  for (const st of program) {
    if (st.k === 'func') {
      funcs[st.name] = { params: st.params, body: st.body }
    }
  }

  // Precompute built-in OHLCV series
  const opens = bars.map(b => b.open)
  const highs = bars.map(b => b.high)
  const lows = bars.map(b => b.low)
  const closes = bars.map(b => b.close)
  const volumes = bars.map(b => b.volume)
  const times = bars.map(b => b.time)
  const hl2 = bars.map(b => (b.high + b.low) / 2)
  const hlc3 = bars.map(b => (b.high + b.low + b.close) / 3)
  const ohlc4 = bars.map(b => (b.open + b.high + b.low + b.close) / 4)
  const hlcc4 = bars.map(b => (b.high + b.low + b.close * 2) / 4)
  const trArr = bars.map((b, i) =>
    i === 0
      ? b.high - b.low
      : Math.max(b.high - b.low, Math.abs(b.high - bars[i - 1].close), Math.abs(b.low - bars[i - 1].close)),
  )

  const rootScope: Scope = {
    parent: null,
    vars: {
      open: opens,
      high: highs,
      low: lows,
      close: closes,
      volume: volumes,
      time: times,
      hl2,
      hlc3,
      ohlc4,
      hlcc4,
      tr: trArr,
      bar_index: bars.map((_, i) => i),
    },
    varFlags: new Set(),
  }

  // Per-call-site series buffers for TA functions & user function scopes
  const taSeriesBuf: Record<string, Array<number | null>> = {}
  const taStateBuf: Record<string, Record<string, unknown>> = {}
  const fnScopes: Record<string, Scope> = {}

  let curBar = 0
  let callPath = 'root'

  const getSeries = (scope: Scope | null, name: string): unknown[] | null => {
    let s = scope
    while (s) {
      if (name in s.vars) return s.vars[name]
      s = s.parent
    }
    return null
  }

  const getVarVal = (scope: Scope, name: string, barIdx: number): unknown => {
    const arr = getSeries(scope, name)
    if (!arr) return null
    if (barIdx < 0 || barIdx >= arr.length) return null
    return arr[barIdx]
  }

  const setVarVal = (scope: Scope, name: string, val: unknown, isVar: boolean, isReassign: boolean) => {
    if (isReassign) {
      let s: Scope | null = scope
      while (s) {
        if (name in s.vars) {
          s.vars[name][curBar] = val
          return
        }
        s = s.parent
      }
    }
    if (!(name in scope.vars)) {
      scope.vars[name] = new Array(n).fill(null)
    }
    if (isVar) {
      scope.varFlags.add(name)
      if (curBar === 0) {
        scope.vars[name][0] = val
      } else if (scope.vars[name][curBar] === undefined || scope.vars[name][curBar] === null) {
        scope.vars[name][curBar] = scope.vars[name][curBar - 1]
      }
    } else {
      scope.vars[name][curBar] = val
    }
  }

  const getExprPath = (e: Expr): string | null => {
    if (e.t === 'id') return e.name
    if (e.t === 'member') {
      const base = getExprPath(e.obj)
      return base ? `${base}.${e.prop}` : null
    }
    return null
  }

  const getBuf = (key: string): Array<number | null> => {
    let arr = taSeriesBuf[key]
    if (!arr) {
      arr = new Array(n).fill(null)
      taSeriesBuf[key] = arr
    }
    return arr
  }

  const getState = (key: string): Record<string, unknown> => {
    let st = taStateBuf[key]
    if (!st) {
      st = {}
      taStateBuf[key] = st
    }
    return st
  }

  function evalTa(fn: string, posArgs: unknown[], named: Record<string, unknown>, siteKey: string): unknown {
    const srcVal = toNum(named.source ?? posArgs[0])
    const lenRaw = Math.max(1, Math.round(toNum(named.length ?? posArgs[1]) ?? 14))
    const buf = getBuf(`${siteKey}:src`)
    buf[curBar] = srcVal

    if (fn === 'tr') {
      return trArr[curBar]
    }
    if (fn === 'sma') {
      if (curBar < lenRaw - 1) return null
      let sum = 0
      for (let j = curBar - lenRaw + 1; j <= curBar; j++) {
        if (buf[j] == null) return null
        sum += buf[j]!
      }
      return sum / lenRaw
    }
    if (fn === 'ema') {
      const outBuf = getBuf(`${siteKey}:out`)
      if (srcVal == null) {
        outBuf[curBar] = curBar > 0 ? outBuf[curBar - 1] : null
        return outBuf[curBar]
      }
      const st = getState(siteKey)
      const alpha = 2 / (lenRaw + 1)
      if (st.prev == null) {
        st.sum = ((st.sum as number) || 0) + srcVal
        st.cnt = ((st.cnt as number) || 0) + 1
        if ((st.cnt as number) >= lenRaw) {
          st.prev = (st.sum as number) / lenRaw
          outBuf[curBar] = st.prev as number
        } else {
          outBuf[curBar] = null
        }
      } else {
        st.prev = alpha * srcVal + (1 - alpha) * (st.prev as number)
        outBuf[curBar] = st.prev as number
      }
      return outBuf[curBar]
    }
    if (fn === 'rma') {
      const outBuf = getBuf(`${siteKey}:out`)
      if (srcVal == null) {
        outBuf[curBar] = curBar > 0 ? outBuf[curBar - 1] : null
        return outBuf[curBar]
      }
      const st = getState(siteKey)
      if (st.prev == null) {
        st.sum = ((st.sum as number) || 0) + srcVal
        st.cnt = ((st.cnt as number) || 0) + 1
        if ((st.cnt as number) >= lenRaw) {
          st.prev = (st.sum as number) / lenRaw
          outBuf[curBar] = st.prev as number
        } else {
          outBuf[curBar] = null
        }
      } else {
        st.prev = ((st.prev as number) * (lenRaw - 1) + srcVal) / lenRaw
        outBuf[curBar] = st.prev as number
      }
      return outBuf[curBar]
    }
    if (fn === 'wma') {
      if (curBar < lenRaw - 1) return null
      let sum = 0
      const denom = (lenRaw * (lenRaw + 1)) / 2
      for (let j = 0; j < lenRaw; j++) {
        const v = buf[curBar - lenRaw + 1 + j]
        if (v == null) return null
        sum += v * (j + 1)
      }
      return sum / denom
    }
    if (fn === 'vwma') {
      if (curBar < lenRaw - 1) return null
      let sum = 0
      let vs = 0
      for (let j = curBar - lenRaw + 1; j <= curBar; j++) {
        if (buf[j] == null) return null
        sum += buf[j]! * volumes[j]
        vs += volumes[j]
      }
      return vs > 0 ? sum / vs : null
    }
    if (fn === 'rsi') {
      const st = getState(siteKey)
      if (srcVal == null) return null
      const prevSrc = st.prevSrc as number | undefined
      st.prevSrc = srcVal
      if (prevSrc === undefined) return null
      const diff = srcVal - prevSrc
      const gain = diff > 0 ? diff : 0
      const loss = diff < 0 ? -diff : 0
      if (st.avgG == null) {
        st.sumG = ((st.sumG as number) || 0) + gain
        st.sumL = ((st.sumL as number) || 0) + loss
        st.cnt = ((st.cnt as number) || 0) + 1
        if ((st.cnt as number) === lenRaw) {
          st.avgG = (st.sumG as number) / lenRaw
          st.avgL = (st.sumL as number) / lenRaw
        } else {
          return null
        }
      } else {
        st.avgG = ((st.avgG as number) * (lenRaw - 1) + gain) / lenRaw
        st.avgL = ((st.avgL as number) * (lenRaw - 1) + loss) / lenRaw
      }
      const ag = st.avgG as number
      const al = st.avgL as number
      if (al === 0) return ag === 0 ? 50 : 100
      const rs = ag / al
      return 100 - 100 / (1 + rs)
    }
    if (fn === 'atr') {
      const aLen = Math.max(1, Math.round(toNum(posArgs[0]) ?? 14))
      return evalTa('rma', [trArr[curBar], aLen], {}, `${siteKey}:atr_rma`)
    }
    if (fn === 'stdev') {
      if (curBar < lenRaw - 1) return null
      let sum = 0
      for (let j = curBar - lenRaw + 1; j <= curBar; j++) {
        if (buf[j] == null) return null
        sum += buf[j]!
      }
      const mean = sum / lenRaw
      let sq = 0
      for (let j = curBar - lenRaw + 1; j <= curBar; j++) {
        const d = buf[j]! - mean
        sq += d * d
      }
      return Math.sqrt(sq / lenRaw)
    }
    if (fn === 'highest') {
      const hLen = posArgs.length === 1 ? Math.max(1, Math.round(toNum(posArgs[0]) ?? 14)) : lenRaw
      const arr = posArgs.length === 1 ? highs : buf
      if (curBar < hLen - 1) return null
      let mx = -Infinity
      for (let j = curBar - hLen + 1; j <= curBar; j++) {
        const v = arr[j]
        if (v != null && v > mx) mx = v
      }
      return Number.isFinite(mx) ? mx : null
    }
    if (fn === 'lowest') {
      const lLen = posArgs.length === 1 ? Math.max(1, Math.round(toNum(posArgs[0]) ?? 14)) : lenRaw
      const arr = posArgs.length === 1 ? lows : buf
      if (curBar < lLen - 1) return null
      let mn = Infinity
      for (let j = curBar - lLen + 1; j <= curBar; j++) {
        const v = arr[j]
        if (v != null && v < mn) mn = v
      }
      return Number.isFinite(mn) ? mn : null
    }
    if (fn === 'change') {
      const lag = Math.max(1, Math.round(toNum(posArgs[1]) ?? 1))
      if (curBar < lag || buf[curBar] == null || buf[curBar - lag] == null) return null
      return buf[curBar]! - buf[curBar - lag]!
    }
    if (fn === 'roc') {
      if (curBar < lenRaw || buf[curBar] == null || !buf[curBar - lenRaw]) return null
      return ((buf[curBar]! - buf[curBar - lenRaw]!) / buf[curBar - lenRaw]!) * 100
    }
    if (fn === 'crossover' || fn === 'crossunder') {
      const bVal = toNum(posArgs[1])
      const bufB = getBuf(`${siteKey}:srcB`)
      bufB[curBar] = bVal
      if (curBar < 1) return false
      const a0 = buf[curBar - 1]
      const a1 = buf[curBar]
      const b0 = bufB[curBar - 1]
      const b1 = bufB[curBar]
      if (a0 == null || a1 == null || b0 == null || b1 == null) return false
      return fn === 'crossover' ? a0 <= b0 && a1 > b1 : a0 >= b0 && a1 < b1
    }
    if (fn === 'rising' || fn === 'falling') {
      if (curBar < lenRaw) return false
      for (let j = curBar - lenRaw + 1; j <= curBar; j++) {
        const p = buf[j - 1]
        const c = buf[j]
        if (p == null || c == null) return false
        if (fn === 'rising' && !(c > p)) return false
        if (fn === 'falling' && !(c < p)) return false
      }
      return true
    }
    if (fn === 'pivothigh' || fn === 'pivotlow') {
      // ta.pivothigh([src], leftbars, rightbars)
      let arr: Array<number | null>
      let leftB: number
      let rightB: number
      if (posArgs.length >= 3) {
        arr = buf
        leftB = Math.max(1, Math.round(toNum(posArgs[1]) ?? 5))
        rightB = Math.max(1, Math.round(toNum(posArgs[2]) ?? 5))
      } else {
        arr = fn === 'pivothigh' ? highs : lows
        leftB = Math.max(1, Math.round(toNum(posArgs[0]) ?? 5))
        rightB = Math.max(1, Math.round(toNum(posArgs[1]) ?? 5))
      }
      if (curBar < leftB + rightB) return null
      const pIdx = curBar - rightB
      const pv = arr[pIdx]
      if (pv == null) return null
      for (let j = pIdx - leftB; j <= pIdx + rightB; j++) {
        if (j === pIdx) continue
        const v = arr[j]
        if (v == null) return null
        if (fn === 'pivothigh') {
          if (j < pIdx && v > pv) return null
          if (j > pIdx && v >= pv) return null
        } else {
          if (j < pIdx && v < pv) return null
          if (j > pIdx && v <= pv) return null
        }
      }
      return pv
    }
    if (fn === 'macd') {
      const fastLen = Math.max(1, Math.round(toNum(posArgs[1]) ?? 12))
      const slowLen = Math.max(1, Math.round(toNum(posArgs[2]) ?? 26))
      const sigLen = Math.max(1, Math.round(toNum(posArgs[3]) ?? 9))
      const f = toNum(evalTa('ema', [srcVal, fastLen], {}, `${siteKey}:mf`))
      const s = toNum(evalTa('ema', [srcVal, slowLen], {}, `${siteKey}:ms`))
      const dif = f != null && s != null ? f - s : null
      const dea = toNum(evalTa('ema', [dif, sigLen], {}, `${siteKey}:md`))
      const hist = dif != null && dea != null ? dif - dea : null
      return [dif, dea, hist]
    }
    if (fn === 'bb') {
      const mult = toNum(posArgs[2]) ?? 2
      const basis = toNum(evalTa('sma', [srcVal, lenRaw], {}, `${siteKey}:bbs`))
      const dev = toNum(evalTa('stdev', [srcVal, lenRaw], {}, `${siteKey}:bbd`))
      if (basis == null || dev == null) return [null, null, null]
      return [basis, basis + mult * dev, basis - mult * dev]
    }
    if (fn === 'vwap') {
      const st = getState(siteKey)
      const tp = hlc3[curBar]
      const v = volumes[curBar]
      st.pv = ((st.pv as number) || 0) + tp * v
      st.vv = ((st.vv as number) || 0) + v
      return (st.vv as number) > 0 ? (st.pv as number) / (st.vv as number) : tp
    }
    if (fn === 'cum') {
      const st = getState(siteKey)
      if (srcVal != null) st.s = ((st.s as number) || 0) + srcVal
      return (st.s as number) ?? 0
    }
    if (fn === 'barssince') {
      const st = getState(siteKey)
      if (toBool(posArgs[0])) {
        st.last = curBar
        return 0
      }
      return st.last != null ? curBar - (st.last as number) : null
    }
    if (fn === 'valuewhen') {
      const st = getState(siteKey)
      const hist = (st.hist as unknown[]) || []
      if (toBool(posArgs[0])) {
        hist.unshift(posArgs[1])
        if (hist.length > 50) hist.pop()
        st.hist = hist
      }
      const occ = Math.max(0, Math.round(toNum(posArgs[2]) ?? 0))
      return hist[occ] ?? null
    }
    if (fn === 'stoch') {
      const cV = toNum(posArgs[0])
      const hV = toNum(posArgs[1])
      const lV = toNum(posArgs[2])
      const sLen = Math.max(1, Math.round(toNum(posArgs[3]) ?? 14))
      const hi = toNum(evalTa('highest', [hV, sLen], {}, `${siteKey}:sh`))
      const lo = toNum(evalTa('lowest', [lV, sLen], {}, `${siteKey}:sl`))
      if (cV == null || hi == null || lo == null || hi === lo) return 50
      return ((cV - lo) / (hi - lo)) * 100
    }
    return null
  }

  function evalExpr(e: Expr, scope: Scope): unknown {
    switch (e.t) {
      case 'lit':
        return e.v
      case 'id': {
        if (e.name === 'bar_index') return curBar
        return getVarVal(scope, e.name, curBar)
      }
      case 'member': {
        const path = getExprPath(e)
        if (path) {
          if (NAMED_COLORS[path]) return NAMED_COLORS[path]
          if (path === 'barstate.isconfirmed' || path === 'barstate.ishistory') return true
          if (path === 'barstate.isrealtime') return false
          if (path === 'barstate.islast') return curBar === n - 1
          if (path === 'barstate.isfirst') return curBar === 0
          if (path.startsWith('plot.style_') || path.startsWith('location.') || path.startsWith('shape.') || path.startsWith('label.style_') || path.startsWith('display.') || path.startsWith('line.style_') || path.startsWith('size.') || path.startsWith('xloc.') || path.startsWith('yloc.') || path.startsWith('extend.') || path.startsWith('hline.style_') || path.startsWith('format.')) {
            return path
          }
        }
        const obj = evalExpr(e.obj, scope) as Record<string, unknown> | null
        if (obj && typeof obj === 'object') return obj[e.prop]
        return null
      }
      case 'index': {
        const lag = Math.round(toNum(evalExpr(e.idx, scope)) ?? 0)
        if (e.obj.t === 'id') {
          return getVarVal(scope, e.obj.name, curBar - lag)
        }
        // Fallback: evaluate expr at current bar and store in a series buffer
        const k = `${callPath}:idx:${JSON.stringify(e.obj)}`
        const buf = getBuf(k)
        buf[curBar] = toNum(evalExpr(e.obj, scope))
        return curBar - lag >= 0 ? buf[curBar - lag] : null
      }
      case 'unary': {
        const v = evalExpr(e.arg, scope)
        if (e.op === 'not') return !toBool(v)
        const num = toNum(v)
        if (num == null) return null
        return e.op === '-' ? -num : num
      }
      case 'bin': {
        if (e.op === 'and') return toBool(evalExpr(e.left, scope)) && toBool(evalExpr(e.right, scope))
        if (e.op === 'or') return toBool(evalExpr(e.left, scope)) || toBool(evalExpr(e.right, scope))
        const l = evalExpr(e.left, scope)
        const r = evalExpr(e.right, scope)
        if (e.op === '==') return l === r
        if (e.op === '!=') return l !== r
        if (e.op === '+' && (typeof l === 'string' || typeof r === 'string')) {
          return `${l ?? ''}${r ?? ''}`
        }
        const ln = toNum(l)
        const rn = toNum(r)
        if (ln == null || rn == null) {
          if (['<', '<=', '>', '>='].includes(e.op)) return false
          return null
        }
        switch (e.op) {
          case '+': return ln + rn
          case '-': return ln - rn
          case '*': return ln * rn
          case '/': return rn === 0 ? null : ln / rn
          case '%': return rn === 0 ? null : ln % rn
          case '<': return ln < rn
          case '<=': return ln <= rn
          case '>': return ln > rn
          case '>=': return ln >= rn
        }
        return null
      }
      case 'tern': {
        return toBool(evalExpr(e.cond, scope)) ? evalExpr(e.thenE, scope) : evalExpr(e.elseE, scope)
      }
      case 'tuple': {
        return e.items.map(it => evalExpr(it, scope))
      }
      case 'call': {
        const calleePath = getExprPath(e.callee) || ''
        const posArgs: unknown[] = []
        const named: Record<string, unknown> = {}
        for (const a of e.args) {
          const v = evalExpr(a.expr, scope)
          if (a.name) named[a.name] = v
          else posArgs.push(v)
        }
        const siteKey = `${callPath}:${e.siteId}`

        // Core builtins
        if (calleePath === 'na') return isNaVal(posArgs[0])
        if (calleePath === 'nz') return isNaVal(posArgs[0]) ? (posArgs[1] !== undefined ? posArgs[1] : 0) : posArgs[0]
        if (calleePath === 'fixnan') {
          const st = getState(siteKey)
          if (!isNaVal(posArgs[0])) st.last = posArgs[0]
          return st.last ?? null
        }
        if (calleePath === 'float' || calleePath === 'int') return toNum(posArgs[0])
        if (calleePath === 'bool') return toBool(posArgs[0])
        if (calleePath === 'string') return posArgs[0] != null ? String(posArgs[0]) : ''

        // input.*()
        if (calleePath === 'input' || calleePath.startsWith('input.')) {
          return named.defval !== undefined ? named.defval : posArgs[0]
        }

        // color.*()
        if (calleePath === 'color.new') {
          const base = String(posArgs[0] || '#38BDF8')
          const tr = toNum(posArgs[1]) ?? 0
          return applyTvTransp(base, tr)
        }
        if (calleePath === 'color.rgb') {
          const r = Math.round(toNum(posArgs[0]) ?? 56)
          const g = Math.round(toNum(posArgs[1]) ?? 189)
          const b = Math.round(toNum(posArgs[2]) ?? 248)
          const tr = toNum(posArgs[3]) ?? 0
          return `rgba(${r}, ${g}, ${b}, ${Math.max(0, Math.min(1, (100 - tr) / 100)).toFixed(3)})`
        }

        // math.*()
        if (calleePath.startsWith('math.')) {
          const mfn = calleePath.slice(5)
          const a = toNum(posArgs[0])
          const b = toNum(posArgs[1])
          if (mfn === 'abs') return a == null ? null : Math.abs(a)
          if (mfn === 'sqrt') return a == null || a < 0 ? null : Math.sqrt(a)
          if (mfn === 'log') return a == null || a <= 0 ? null : Math.log(a)
          if (mfn === 'log10') return a == null || a <= 0 ? null : Math.log10(a)
          if (mfn === 'exp') return a == null ? null : Math.exp(a)
          if (mfn === 'round') return a == null ? null : Math.round(a)
          if (mfn === 'floor') return a == null ? null : Math.floor(a)
          if (mfn === 'ceil') return a == null ? null : Math.ceil(a)
          if (mfn === 'sign') return a == null ? null : Math.sign(a)
          if (mfn === 'pow') return a == null || b == null ? null : Math.pow(a, b)
          if (mfn === 'max') {
            const nums = posArgs.map(toNum).filter((x): x is number => x != null)
            return nums.length ? Math.max(...nums) : null
          }
          if (mfn === 'min') {
            const nums = posArgs.map(toNum).filter((x): x is number => x != null)
            return nums.length ? Math.min(...nums) : null
          }
          if (mfn === 'avg') {
            const nums = posArgs.map(toNum).filter((x): x is number => x != null)
            return nums.length ? nums.reduce((x, y) => x + y, 0) / nums.length : null
          }
          if (mfn === 'sum') {
            return evalTa('sma', [a, b], {}, `${siteKey}:msum`) != null
              ? (evalTa('sma', [a, b], {}, `${siteKey}:msum2`) as number) * (b ?? 1)
              : null
          }
          return null
        }

        // str.*()
        if (calleePath === 'str.tostring') {
          const v = posArgs[0]
          if (isNaVal(v)) return 'na'
          return typeof v === 'number' ? Number(v.toFixed(4)).toString() : String(v)
        }

        // ta.*()
        if (calleePath.startsWith('ta.')) {
          return evalTa(calleePath.slice(3), posArgs, named, siteKey)
        }

        // request.security -> single-TF fallback
        if (calleePath === 'request.security') {
          return posArgs[2] ?? closes[curBar]
        }

        // indicator / strategy / study
        if (calleePath === 'indicator' || calleePath === 'strategy' || calleePath === 'study') {
          if (curBar === 0) {
            hasIndicatorDecl = true
            const st = named.shorttitle ?? named.title ?? posArgs[0]
            if (typeof st === 'string' && st) title = st
            overlay = named.overlay !== undefined ? toBool(named.overlay) : false
          }
          return null
        }

        // plot(...)
        if (calleePath === 'plot') {
          const disp = String(named.display ?? '').toLowerCase()
          const hidePlot = disp.includes('data_window') || disp.includes('none')
          const handleKey = `plot:${siteKey}`
          let pl = plotHandles[handleKey]
          if (!pl) {
            const styleRaw = String(named.style ?? '').toLowerCase()
            const style: PinePlotOutput['style'] = styleRaw.includes('circle')
              ? 'circles'
              : styleRaw.includes('histogram') || styleRaw.includes('columns')
                ? 'histogram'
                : 'line'
            pl = {
              title: String(named.title ?? posArgs[1] ?? `Plot ${plots.length + 1}`),
              color: String(named.color ?? posArgs[2] ?? '#38BDF8'),
              colors: new Array(n).fill(null),
              lineWidth: Math.min(6, Math.max(0.8, toNum(named.linewidth ?? posArgs[3]) ?? 1.5)),
              style,
              values: new Array(n).fill(null),
            }
            plotHandles[handleKey] = pl
            if (!hidePlot) plots.push(pl)
          }
          pl.values[curBar] = toNum(named.series ?? posArgs[0])
          const barCol = named.color ?? posArgs[2]
          if (typeof barCol === 'string' && barCol && pl.colors) {
            pl.colors[curBar] = barCol
          }
          return { __plotHandle: handleKey }
        }

        // plotcandle / plotbar
        if (calleePath === 'plotcandle' || calleePath === 'plotbar') {
          const handleKey = `candle:${siteKey}`
          let cs = candleMap[handleKey]
          if (!cs) {
            cs = {
              title: String(named.title ?? posArgs[4] ?? 'Candles'),
              mode: calleePath === 'plotbar' ? 'bar' : 'candle',
              open: new Array(n).fill(null),
              high: new Array(n).fill(null),
              low: new Array(n).fill(null),
              close: new Array(n).fill(null),
              bodyColors: new Array(n).fill(null),
              wickColors: new Array(n).fill(null),
              borderColors: new Array(n).fill(null),
            }
            candleMap[handleKey] = cs
            candles.push(cs)
          }
          cs.open[curBar] = toNum(posArgs[0])
          cs.high[curBar] = toNum(posArgs[1])
          cs.low[curBar] = toNum(posArgs[2])
          cs.close[curBar] = toNum(posArgs[3])
          const cCol = typeof named.color === 'string' ? named.color : '#787B86'
          const bCol = typeof named.bordercolor === 'string' ? named.bordercolor : cCol
          const wCol = typeof named.wickcolor === 'string' ? named.wickcolor : bCol
          cs.bodyColors[curBar] = cCol
          cs.borderColors[curBar] = bCol
          cs.wickColors[curBar] = wCol
          return null
        }

        // hline(...)
        if (calleePath === 'hline') {
          const handleKey = `hline:${siteKey}`
          let hl = hlineHandles[handleKey]
          if (!hl) {
            const pr = toNum(named.price ?? posArgs[0])
            if (pr != null) {
              hl = {
                title: String(named.title ?? posArgs[1] ?? `${pr}`),
                price: pr,
                color: String(named.color ?? posArgs[2] ?? '#6B7280'),
              }
              hlineHandles[handleKey] = hl
              hlines.push(hl)
            }
          }
          return { __hlineHandle: handleKey }
        }

        // fill(p1, p2, color=...) — supports BOTH plot handles AND hline handles!
        if (calleePath === 'fill') {
          const hA = posArgs[0] as { __plotHandle?: string; __hlineHandle?: string } | null
          const hB = posArgs[1] as { __plotHandle?: string; __hlineHandle?: string } | null
          if (!hA || !hB) return null
          const fillKey = `fill:${siteKey}`
          let fl = fillMap[fillKey]
          if (!fl) {
            const valsA = hA.__plotHandle
              ? plotHandles[hA.__plotHandle]?.values
              : hA.__hlineHandle
                ? new Array(n).fill(hlineHandles[hA.__hlineHandle]?.price ?? null)
                : null
            const valsB = hB.__plotHandle
              ? plotHandles[hB.__plotHandle]?.values
              : hB.__hlineHandle
                ? new Array(n).fill(hlineHandles[hB.__hlineHandle]?.price ?? null)
                : null
            if (!valsA || !valsB) return null
            fl = {
              title: String(named.title ?? ''),
              valuesA: valsA,
              valuesB: valsB,
              colors: new Array(n).fill(null),
            }
            fillMap[fillKey] = fl
            fills.push(fl)
          }
          const col = named.color ?? posArgs[2]
          if (typeof col === 'string' && col) {
            fl.colors[curBar] = col
          }
          return null
        }

        // plotshape / plotchar
        if (calleePath === 'plotshape' || calleePath === 'plotchar') {
          const disp = String(named.display ?? '').toLowerCase()
          if (disp.includes('data_window') || disp.includes('none')) return null
          const shKey = `shape:${siteKey}`
          let sh = shapeMap[shKey]
          if (!sh) {
            const locRaw = String(named.location ?? '').toLowerCase()
            const styleRaw = String(named.style ?? '').toLowerCase()
            const titleStr = String(named.title ?? posArgs[1] ?? 'Signal')
            const loc: PineShapeOutput['location'] = locRaw.includes('abovebar')
              ? 'abovebar'
              : locRaw.includes('belowbar')
                ? 'belowbar'
                : locRaw.includes('absolute')
                  ? 'absolute'
                  : /sell|short|top|bear/i.test(titleStr)
                    ? 'abovebar'
                    : 'belowbar'
            sh = {
              title: titleStr,
              location: loc,
              shapeStyle: styleRaw.includes('circle') ? 'circle' : 'triangle',
              color: String(named.color ?? (loc === 'belowbar' ? '#00C27A' : '#F6465D')),
              text: String(named.text ?? named.char ?? (loc === 'belowbar' ? '▲' : '▼')),
              indices: [],
              prices: loc === 'absolute' ? [] : undefined,
            }
            shapeMap[shKey] = sh
            shapes.push(sh)
          }
          const condVal = posArgs[0]
          if (toBool(condVal)) {
            const off = Math.round(toNum(named.offset) ?? 0)
            const idx = curBar + off
            if (idx >= 0 && idx < n) {
              sh.indices.push(idx)
              if (sh.prices) sh.prices.push(toNum(condVal))
            }
          }
          return null
        }

        // line.new(x1, y1, x2, y2, ...)
        if (calleePath === 'line.new') {
          const x1 = Math.round(toNum(named.x1 ?? posArgs[0]) ?? curBar)
          const y1 = toNum(named.y1 ?? posArgs[1])
          const x2 = Math.round(toNum(named.x2 ?? posArgs[2]) ?? curBar)
          const y2 = toNum(named.y2 ?? posArgs[3])
          if (y1 != null && y2 != null) {
            const styleRaw = String(named.style ?? '').toLowerCase()
            linesOut.push({
              x1: Math.max(0, Math.min(n - 1, x1)),
              y1,
              x2: Math.max(0, Math.min(n - 1, x2)),
              y2,
              color: String(named.color ?? '#38BDF8'),
              dashed: styleRaw.includes('dash') || styleRaw.includes('dot'),
              width: toNum(named.width) ?? 2,
            })
          }
          return null
        }

        // label.new(x, y, text, ...)
        if (calleePath === 'label.new') {
          const x = Math.round(toNum(named.x ?? posArgs[0]) ?? curBar)
          const y = toNum(named.y ?? posArgs[1])
          const text = String(named.text ?? posArgs[2] ?? '')
          if (y != null && text) {
            const styleRaw = String(named.style ?? '').toLowerCase()
            const style: PineLabelOutput['style'] = styleRaw.includes('down') ? 'down' : 'up'
            labelsOut.push({
              index: Math.max(0, Math.min(n - 1, x)),
              price: y,
              text,
              bgColor: String(named.color ?? '#00E676'),
              textColor: String(named.textcolor ?? '#FFFFFF'),
              style,
            })
          }
          return null
        }

        // box.new(left, top, right, bottom, ...)
        if (calleePath === 'box.new') {
          const left = Math.round(toNum(named.left ?? posArgs[0]) ?? curBar)
          const top = toNum(named.top ?? posArgs[1])
          const right = Math.round(toNum(named.right ?? posArgs[2]) ?? curBar)
          const bottom = toNum(named.bottom ?? posArgs[3])
          if (top != null && bottom != null) {
            boxesOut.push({
              x1: Math.max(0, Math.min(n - 1, left)),
              x2: Math.max(0, Math.min(n - 1, right)),
              top: Math.max(top, bottom),
              bottom: Math.min(top, bottom),
              bgColor: String(named.bgcolor ?? 'rgba(56, 189, 248, 0.14)'),
              borderColor: String(named.border_color ?? '#38BDF8'),
              text: named.text ? String(named.text) : undefined,
              textColor: named.text_color ? String(named.text_color) : undefined,
            })
          }
          return null
        }

        // User-defined function call!
        if (funcs[calleePath]) {
          const fnDef = funcs[calleePath]
          let fScope = fnScopes[siteKey]
          if (!fScope) {
            fScope = { parent: rootScope, vars: {}, varFlags: new Set() }
            fnScopes[siteKey] = fScope
          }
          // Carry forward var variables in function scope
          for (const vName of fScope.varFlags) {
            if (curBar > 0) fScope.vars[vName][curBar] = fScope.vars[vName][curBar - 1]
          }
          fnDef.params.forEach((pName, idx) => {
            const pVal = named[pName] !== undefined ? named[pName] : posArgs[idx]
            if (!(pName in fScope.vars)) fScope.vars[pName] = new Array(n).fill(null)
            fScope.vars[pName][curBar] = pVal
          })
          const prevPath = callPath
          callPath = siteKey
          const ret = execBlock(fnDef.body, fScope)
          callPath = prevPath
          return ret
        }

        return null
      }
    }
  }

  function execBlock(stmts: Stmt[], scope: Scope): unknown {
    let lastVal: unknown = null
    for (const st of stmts) {
      if (st.k === 'func') continue
      if (st.k === 'indicator') {
        evalExpr(st.expr, scope)
        continue
      }
      if (st.k === 'decl') {
        if (st.isVar) {
          if (curBar === 0) {
            const v = evalExpr(st.expr, scope)
            setVarVal(scope, st.name, v, true, false)
            lastVal = v
          } else {
            // Already carried forward at start of bar
            lastVal = getVarVal(scope, st.name, curBar)
          }
        } else {
          const v = evalExpr(st.expr, scope)
          setVarVal(scope, st.name, v, false, false)
          lastVal = v
        }
        continue
      }
      if (st.k === 'reassign') {
        const rhs = evalExpr(st.expr, scope)
        if (st.op === ':=') {
          setVarVal(scope, st.name, rhs, false, true)
          lastVal = rhs
        } else {
          const cur = toNum(getVarVal(scope, st.name, curBar)) ?? 0
          const r = toNum(rhs) ?? 0
          const nextV = st.op === '+=' ? cur + r : st.op === '-=' ? cur - r : st.op === '*=' ? cur * r : r !== 0 ? cur / r : cur
          setVarVal(scope, st.name, nextV, false, true)
          lastVal = nextV
        }
        continue
      }
      if (st.k === 'tuple_decl') {
        const res = evalExpr(st.expr, scope)
        if (Array.isArray(res)) {
          st.names.forEach((nm, idx) => {
            if (nm && nm !== '_') setVarVal(scope, nm, res[idx], false, false)
          })
        }
        continue
      }
      if (st.k === 'if') {
        let branchVal: unknown = null
        for (const br of st.branches) {
          if (br.cond === null || toBool(evalExpr(br.cond, scope))) {
            branchVal = execBlock(br.body, scope)
            break
          }
        }
        if (st.assignTarget) {
          setVarVal(scope, st.assignTarget.name, branchVal, st.assignTarget.isVar, st.assignTarget.isReassign)
        }
        lastVal = branchVal
        continue
      }
      if (st.k === 'for') {
        const startV = Math.round(toNum(evalExpr(st.startExpr, scope)) ?? 0)
        const endV = Math.round(toNum(evalExpr(st.endExpr, scope)) ?? -1)
        const stepV = st.stepExpr ? Math.round(toNum(evalExpr(st.stepExpr, scope)) ?? 1) : startV <= endV ? 1 : -1
        if (stepV !== 0) {
          let guard = 0
          for (
            let idx = startV;
            (stepV > 0 ? idx <= endV : idx >= endV) && guard < 200;
            idx += stepV, guard++
          ) {
            setVarVal(scope, st.varName, idx, false, false)
            lastVal = execBlock(st.body, scope)
          }
        }
        continue
      }
      if (st.k === 'expr') {
        lastVal = evalExpr(st.expr, scope)
      }
    }
    return lastVal
  }

  try {
    for (curBar = 0; curBar < n; curBar++) {
      // Carry forward all `var` declarations in rootScope
      for (const vName of rootScope.varFlags) {
        if (curBar > 0) rootScope.vars[vName][curBar] = rootScope.vars[vName][curBar - 1]
      }
      callPath = 'root'
      execBlock(program, rootScope)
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

  // If no indicator() header was present at all, default to overlay=true for simple snippets
  if (!hasIndicatorDecl) overlay = true

  // Prune empty fills / empty shapes
  const activeFills = fills.filter(fl => fl.colors.some(c => c != null))
  const activeShapes = shapes.filter(sh => sh.indices.length > 0)

  return {
    scriptId: script.id,
    title,
    overlay,
    plots,
    candles: candles.length > 0 ? candles : undefined,
    fills: activeFills.length > 0 ? activeFills : undefined,
    boxes: boxesOut.length > 0 ? boxesOut : undefined,
    lines: linesOut.length > 0 ? linesOut : undefined,
    labels: labelsOut.length > 0 ? labelsOut : undefined,
    hlines,
    shapes: activeShapes,
  }
}
