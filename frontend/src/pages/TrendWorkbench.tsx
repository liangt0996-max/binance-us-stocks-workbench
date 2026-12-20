import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import {
  Code2,
  GitBranch,
  History,
  Layers,
  Minus,
  MousePointer2,
  MoveUpRight,
  Plus,
  RefreshCw,
  Ruler,
  Search,
  SlidersHorizontal,
  Square,
  Star,
  Trash2,
  TrendingUp,
  Undo2,
  X,
} from 'lucide-react'
import {
  computeTrendStructure,
  type OhlcvBar,
} from '@/lib/trendEngine'
import {
  evaluatePineScript,
  loadPineScripts,
  savePineScripts,
  type PineScriptItem,
} from '@/lib/pineEngine'
import {
  TrendKlineCanvas,
  type ChartDrawing,
  type DrawingTool,
  type IndicatorToggles,
} from '@/components/trend/TrendKlineCanvas'
import { cn } from '@/lib/cn'

type MarketType = 'us' | 'crypto'
type WatchTab = 'mine' | 'us' | 'crypto'

export interface WatchlistQuickItem {
  symbol: string
  name?: string
  price?: number | null
  changePct?: number | null
}

interface TrendWorkbenchProps {
  embedded?: boolean
  watchlistItems?: WatchlistQuickItem[]
}

const TIMEFRAMES = [
  { id: '1m', label: '1m' },
  { id: '5m', label: '5m' },
  { id: '15m', label: '15m' },
  { id: '30m', label: '30m' },
  { id: '1h', label: '1H' },
  { id: '4h', label: '4H' },
  { id: '1d', label: '1D' },
  { id: '1w', label: '1W' },
]

const US_WATCH: WatchlistQuickItem[] = [
  { symbol: 'NVDA', name: '英伟达' },
  { symbol: 'AAPL', name: '苹果' },
  { symbol: 'MSFT', name: '微软' },
  { symbol: 'TSLA', name: '特斯拉' },
  { symbol: 'META', name: 'Meta' },
  { symbol: 'PG', name: '宝洁' },
  { symbol: 'COST', name: '好市多' },
  { symbol: 'SPY', name: '标普500' },
  { symbol: 'QQQ', name: '纳指100' },
  { symbol: 'LLY', name: '礼来' },
]

const CRYPTO_WATCH: WatchlistQuickItem[] = [
  { symbol: 'BTCUSDT', name: '比特币' },
  { symbol: 'ETHUSDT', name: '以太坊' },
  { symbol: 'SOLUSDT', name: 'Solana' },
  { symbol: 'BNBUSDT', name: 'BNB' },
  { symbol: 'XRPUSDT', name: '瑞波币' },
  { symbol: 'DOGEUSDT', name: '狗狗币' },
]

const DRAWING_TOOLS: Array<{ id: DrawingTool; label: string; icon: typeof MousePointer2 }> = [
  { id: 'pointer', label: '指针 / 十字光标', icon: MousePointer2 },
  { id: 'trendline', label: '趋势线 (2点)', icon: TrendingUp },
  { id: 'hline', label: '水平支撑/阻力线', icon: Minus },
  { id: 'ray', label: '射线 (向右延伸)', icon: MoveUpRight },
  { id: 'channel', label: '平行通道 (3点)', icon: GitBranch },
  { id: 'rect', label: '矩形箱体', icon: Square },
  { id: 'fib', label: '斐波那契回撤', icon: Layers },
  { id: 'measure', label: '区间测量尺', icon: Ruler },
]

function drawingsStorageKey(market: MarketType, symbol: string, interval: string) {
  return `aura_trend_drawings_${market}_${symbol}_${interval}`
}

async function fetchTrendKlines(
  symbol: string,
  market: MarketType,
  interval: string,
): Promise<{ bars: OhlcvBar[]; source: string }> {
  const res = await fetch(
    `/api/equity-audit/klines?symbol=${encodeURIComponent(symbol)}&market=${market}&interval=${interval}&limit=260`,
  )
  if (!res.ok) {
    const txt = await res.text().catch(() => '')
    throw new Error(txt || `HTTP ${res.status}`)
  }
  const data = (await res.json()) as { bars: OhlcvBar[]; source?: string }
  return { bars: data.bars ?? [], source: data.source ?? 'live' }
}

function fmtP(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return '--'
  if (Math.abs(v) >= 1000) return v.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  if (Math.abs(v) >= 1) return v.toFixed(2)
  return v.toFixed(4)
}

export function TrendWorkbench({ embedded = false, watchlistItems }: TrendWorkbenchProps) {
  const [searchParams] = useSearchParams()
  const initSym = (searchParams.get('symbol') || '').trim().toUpperCase()
  const firstMine = watchlistItems && watchlistItems.length > 0 ? watchlistItems[0].symbol.toUpperCase() : ''
  const defaultSym = initSym || firstMine || 'NVDA'
  const initIsCrypto = defaultSym.endsWith('USDT')

  const [market, setMarket] = useState<MarketType>(initIsCrypto ? 'crypto' : 'us')
  const [watchTab, setWatchTab] = useState<WatchTab>(
    watchlistItems && watchlistItems.length > 0 ? 'mine' : initIsCrypto ? 'crypto' : 'us',
  )
  const [symbol, setSymbol] = useState<string>(defaultSym)
  const [interval, setInterval] = useState<string>(initIsCrypto ? '1h' : '1d')
  const [searchInput, setSearchInput] = useState('')
  const [planSide, setPlanSide] = useState<'long' | 'short'>('long')
  const [drawingTool, setDrawingTool] = useState<DrawingTool>('pointer')

  const [indicators, setIndicators] = useState<IndicatorToggles>({
    structure: true,
    tradePlan: true,
    ma: false,
    ema: true,
    boll: false,
    vwap: false,
    supertrend: false,
    vol: true,
    macd: true,
    rsi: false,
    kdj: false,
  })

  const [showIndMenu, setShowIndMenu] = useState(false)
  const [showPineModal, setShowPineModal] = useState(false)
  const [replayOn, setReplayOn] = useState(false)
  const [replayPos, setReplayPos] = useState<number>(260)

  const [pineScripts, setPineScripts] = useState<PineScriptItem[]>(() => loadPineScripts())
  const [editingPineId, setEditingPineId] = useState<string>(() => loadPineScripts()[0]?.id ?? '')

  const [drawings, setDrawings] = useState<ChartDrawing[]>([])
  useEffect(() => {
    try {
      const raw = localStorage.getItem(drawingsStorageKey(market, symbol, interval))
      setDrawings(raw ? JSON.parse(raw) : [])
    } catch {
      setDrawings([])
    }
  }, [market, symbol, interval])

  const persistDrawings = (next: ChartDrawing[]) => {
    setDrawings(next)
    try {
      localStorage.setItem(drawingsStorageKey(market, symbol, interval), JSON.stringify(next))
    } catch {
      // ignore
    }
  }

  const klineQuery = useQuery({
    queryKey: ['trend-klines', market, symbol, interval],
    queryFn: () => fetchTrendKlines(symbol, market, interval),
    staleTime: 25_000,
    retry: 1,
  })

  const fullBars = klineQuery.data?.bars ?? []

  useEffect(() => {
    if (fullBars.length > 0) {
      setReplayPos(fullBars.length)
    }
  }, [fullBars.length, symbol, interval])

  const displayBars = useMemo(() => {
    if (!replayOn || replayPos >= fullBars.length) return fullBars
    return fullBars.slice(0, Math.max(20, replayPos))
  }, [fullBars, replayOn, replayPos])

  const structure = useMemo(() => computeTrendStructure(displayBars, 3), [displayBars])
  const activePlan = planSide === 'long' ? structure.longPlan : structure.shortPlan

  const pineResults = useMemo(() => {
    return pineScripts
      .filter(s => s.enabled)
      .map(s => evaluatePineScript(s, displayBars, { symbol, interval }))
  }, [pineScripts, displayBars, symbol, interval])

  const editingPine = pineScripts.find(s => s.id === editingPineId) ?? pineScripts[0] ?? null
  const editingPinePreview = useMemo(() => {
    if (!editingPine) return null
    return evaluatePineScript(editingPine, displayBars, { symbol, interval })
  }, [editingPine, displayBars, symbol, interval])

  const lastBar = displayBars[displayBars.length - 1]
  const prevBar = displayBars[displayBars.length - 2]
  const pctChange =
    lastBar && prevBar && prevBar.close > 0
      ? ((lastBar.close - prevBar.close) / prevBar.close) * 100
      : 0

  const rightList: WatchlistQuickItem[] = useMemo(() => {
    if (watchTab === 'mine' && watchlistItems && watchlistItems.length > 0) return watchlistItems
    if (watchTab === 'crypto') return CRYPTO_WATCH
    return US_WATCH
  }, [watchTab, watchlistItems])

  const handleSelectSymbol = (rawSym: string, forceMarket?: MarketType) => {
    const clean = rawSym.trim().toUpperCase()
    const isCrypto = forceMarket ? forceMarket === 'crypto' : clean.endsWith('USDT')
    setMarket(isCrypto ? 'crypto' : 'us')
    setSymbol(clean)
    if (isCrypto && (interval === '1d' || interval === '1w')) setInterval('1h')
  }

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    const clean = searchInput.trim().toUpperCase()
    if (!clean) return
    if (clean.endsWith('USDT')) {
      handleSelectSymbol(clean, 'crypto')
    } else if (watchTab === 'crypto') {
      handleSelectSymbol(`${clean}USDT`, 'crypto')
    } else {
      handleSelectSymbol(clean, 'us')
    }
    setSearchInput('')
  }

  const updatePineList = (next: PineScriptItem[]) => {
    setPineScripts(next)
    savePineScripts(next)
  }

  const handleAddPine = () => {
    const id = `pine-custom-${Date.now()}`
    const item: PineScriptItem = {
      id,
      name: `自定义指标 ${pineScripts.length + 1}`,
      enabled: true,
      code: `//@version=5\nindicator("自定义均线", overlay=true)\nma10 = ta.sma(close, 10)\nma30 = ta.sma(close, 30)\nplot(ma10, title="MA10", color=#00C27A, linewidth=1.5)\nplot(ma30, title="MA30", color=#F5A623, linewidth=1.5)`,
    }
    updatePineList([...pineScripts, item])
    setEditingPineId(id)
  }

  return (
    <div
      className={cn(
        'flex flex-col overflow-hidden bg-base text-foreground',
        embedded ? 'h-[calc(100vh-118px)] min-h-[620px] rounded-xl border border-border' : 'h-full min-h-[calc(100vh-16px)]',
      )}
    >
      {/* Top TradingView-style Header Strip */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-surface px-3 py-2">
        {/* Left: Symbol + Price + Bias + Timeframes */}
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="flex items-center gap-2">
            <span className="font-mono text-sm font-bold text-foreground">{symbol}</span>
            <span
              className={cn(
                'rounded border px-1.5 py-0.5 text-[10px] font-semibold',
                structure.bias === '偏多'
                  ? 'border-bull/35 bg-bull/10 text-bull'
                  : structure.bias === '偏空'
                    ? 'border-danger/35 bg-danger/10 text-danger'
                    : 'border-border bg-elevated text-secondary',
              )}
            >
              {structure.bias}
            </span>
          </div>

          <div className="flex items-baseline gap-1.5 border-l border-border pl-2.5">
            <span className="font-mono text-sm font-bold text-foreground">{fmtP(lastBar?.close)}</span>
            <span className={cn('font-mono text-[11px] font-semibold', pctChange >= 0 ? 'text-bull' : 'text-danger')}>
              {pctChange >= 0 ? '+' : ''}
              {pctChange.toFixed(2)}%
            </span>
          </div>

          <div className="h-4 w-px bg-border" />

          {/* Timeframe Pills */}
          <div className="flex items-center gap-0.5">
            {TIMEFRAMES.map(tf => (
              <button
                key={tf.id}
                type="button"
                onClick={() => setInterval(tf.id)}
                className={cn(
                  'rounded px-2 py-1 font-mono text-[11px] font-medium transition',
                  interval === tf.id
                    ? 'bg-accent/20 text-accent font-semibold'
                    : 'text-secondary hover:bg-elevated hover:text-foreground',
                )}
              >
                {tf.label}
              </button>
            ))}
          </div>
        </div>

        {/* Right: Long/Short Plan + Indicators + Pine Editor + Replay + Refresh */}
        <div className="flex flex-wrap items-center gap-1.5">
          <div className="inline-flex rounded-md border border-border bg-base p-0.5 text-[11px]">
            <button
              type="button"
              onClick={() => setPlanSide('long')}
              className={cn(
                'rounded px-2 py-0.5 font-semibold transition',
                planSide === 'long' ? 'bg-bull text-[#03130C]' : 'text-secondary hover:text-foreground',
              )}
            >
              做多
            </button>
            <button
              type="button"
              onClick={() => setPlanSide('short')}
              className={cn(
                'rounded px-2 py-0.5 font-semibold transition',
                planSide === 'short' ? 'bg-danger text-white' : 'text-secondary hover:text-foreground',
              )}
            >
              做空
            </button>
          </div>

          {/* Indicators Popover */}
          <div className="relative">
            <button
              type="button"
              onClick={() => setShowIndMenu(v => !v)}
              className={cn(
                'inline-flex h-7 items-center gap-1.5 rounded-md border px-2.5 text-[11.5px] font-medium transition',
                showIndMenu
                  ? 'border-accent/50 bg-accent/15 text-accent'
                  : 'border-border bg-elevated text-foreground hover:border-accent/40',
              )}
            >
              <SlidersHorizontal className="h-3.5 w-3.5" />
              <span>指标</span>
            </button>

            {showIndMenu && (
              <div className="absolute right-0 top-8 z-40 w-64 rounded-xl border border-border bg-surface p-3 shadow-2xl space-y-2.5">
                <div className="flex items-center justify-between border-b border-border pb-1.5">
                  <span className="text-xs font-semibold text-foreground">主副图指标与结构</span>
                  <button type="button" onClick={() => setShowIndMenu(false)} className="text-muted hover:text-foreground">
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>
                <div className="space-y-1.5">
                  <div className="text-[10px] font-semibold uppercase tracking-wider text-muted">主图叠加</div>
                  {(
                    [
                      ['structure', '缠论笔 + 中枢 + 买卖点'],
                      ['tradePlan', '入场/止损/止盈计划框'],
                      ['ma', 'MA 均线 (5/10/20/60)'],
                      ['ema', 'EMA 均线 (12/26/50)'],
                      ['boll', 'BOLL 布林带 (20,2)'],
                      ['vwap', 'VWAP 成交量加权均价'],
                      ['supertrend', 'SuperTrend 趋势线'],
                    ] as Array<[keyof IndicatorToggles, string]>
                  ).map(([k, lbl]) => (
                    <label key={k} className="flex cursor-pointer items-center justify-between text-xs text-secondary hover:text-foreground">
                      <span>{lbl}</span>
                      <input
                        type="checkbox"
                        checked={indicators[k]}
                        onChange={e => setIndicators(prev => ({ ...prev, [k]: e.target.checked }))}
                        className="h-3.5 w-3.5 accent-[#00C27A]"
                      />
                    </label>
                  ))}
                </div>
                <div className="space-y-1.5 border-t border-border pt-2">
                  <div className="text-[10px] font-semibold uppercase tracking-wider text-muted">副图面板</div>
                  {(
                    [
                      ['vol', '成交量 (VOL)'],
                      ['macd', 'MACD (12, 26, 9)'],
                      ['rsi', 'RSI (14)'],
                      ['kdj', 'KDJ (9, 3, 3)'],
                    ] as Array<[keyof IndicatorToggles, string]>
                  ).map(([k, lbl]) => (
                    <label key={k} className="flex cursor-pointer items-center justify-between text-xs text-secondary hover:text-foreground">
                      <span>{lbl}</span>
                      <input
                        type="checkbox"
                        checked={indicators[k]}
                        onChange={e => setIndicators(prev => ({ ...prev, [k]: e.target.checked }))}
                        className="h-3.5 w-3.5 accent-[#00C27A]"
                      />
                    </label>
                  ))}
                </div>
              </div>
            )}
          </div>

          <button
            type="button"
            onClick={() => setShowPineModal(true)}
            className="inline-flex h-7 items-center gap-1.5 rounded-md border border-accent/40 bg-accent/10 px-2.5 text-[11.5px] font-semibold text-accent transition hover:bg-accent/20"
          >
            <Code2 className="h-3.5 w-3.5" />
            <span>Pine 编辑器 ({pineScripts.filter(s => s.enabled).length})</span>
          </button>

          <button
            type="button"
            onClick={() => setReplayOn(v => !v)}
            className={cn(
              'inline-flex h-7 items-center gap-1 rounded-md border px-2 text-[11.5px] font-medium transition',
              replayOn
                ? 'border-amber-500/50 bg-amber-500/15 text-amber-400'
                : 'border-border bg-elevated text-secondary hover:text-foreground',
            )}
          >
            <History className="h-3.5 w-3.5" />
            <span>回放</span>
          </button>

          {replayOn && fullBars.length > 25 && (
            <div className="flex items-center gap-1.5 text-[11px] text-amber-400">
              <span className="font-mono">{replayPos}/{fullBars.length}</span>
              <input
                type="range"
                min={25}
                max={fullBars.length}
                value={replayPos}
                onChange={e => setReplayPos(Number(e.target.value))}
                className="w-24 accent-amber-400"
              />
            </div>
          )}

          <button
            type="button"
            onClick={() => void klineQuery.refetch()}
            className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-border bg-elevated text-secondary hover:text-foreground"
            title="刷新行情"
          >
            <RefreshCw className={cn('h-3.5 w-3.5', klineQuery.isFetching && 'animate-spin')} />
          </button>
        </div>
      </div>

      {/* Main 3-Zone TradingView Body: Left Vertical Drawing Rail + Center Chart + Right Watchlist */}
      <div className="flex min-h-0 flex-1">
        {/* Zone 1: Left Vertical Drawing Toolbar (44px TradingView style) */}
        <div className="flex w-11 shrink-0 flex-col items-center justify-between border-r border-border bg-surface py-2">
          <div className="flex flex-col items-center gap-1">
            {DRAWING_TOOLS.map(tool => {
              const Icon = tool.icon
              return (
                <button
                  key={tool.id}
                  type="button"
                  title={tool.label}
                  onClick={() => setDrawingTool(tool.id)}
                  className={cn(
                    'flex h-8 w-8 items-center justify-center rounded-lg transition',
                    drawingTool === tool.id
                      ? 'bg-sky-500/20 text-sky-400 ring-1 ring-sky-400/50'
                      : 'text-secondary hover:bg-elevated hover:text-foreground',
                  )}
                >
                  <Icon className="h-4 w-4" />
                </button>
              )
            })}
          </div>

          <div className="flex flex-col items-center gap-1 border-t border-border pt-2">
            <button
              type="button"
              disabled={drawings.length === 0}
              onClick={() => persistDrawings(drawings.slice(0, -1))}
              title="撤销上一条画线"
              className="flex h-8 w-8 items-center justify-center rounded-lg text-secondary hover:bg-elevated hover:text-foreground disabled:opacity-30"
            >
              <Undo2 className="h-4 w-4" />
            </button>
            <button
              type="button"
              disabled={drawings.length === 0}
              onClick={() => persistDrawings([])}
              title={`清空全部画线 (${drawings.length})`}
              className="flex h-8 w-8 items-center justify-center rounded-lg text-danger/80 hover:bg-danger/15 hover:text-danger disabled:opacity-30"
            >
              <Trash2 className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Zone 2: Center Chart + Bottom Plan Strip */}
        <div className="flex min-w-0 flex-1 flex-col">
          <div className="relative min-h-0 flex-1">
            {klineQuery.isLoading && (
              <div className="flex h-full min-h-[480px] items-center justify-center gap-2 text-xs text-secondary">
                <RefreshCw className="h-4 w-4 animate-spin text-accent" />
                <span>正在加载 {symbol} ({interval}) K 线与趋势结构...</span>
              </div>
            )}
            {klineQuery.isError && (
              <div className="flex h-full min-h-[480px] flex-col items-center justify-center gap-2 text-xs text-danger">
                <span>行情拉取失败: {(klineQuery.error as Error).message}</span>
                <button
                  type="button"
                  onClick={() => void klineQuery.refetch()}
                  className="rounded-md border border-border bg-elevated px-3 py-1 text-foreground"
                >
                  重试
                </button>
              </div>
            )}
            {!klineQuery.isLoading && !klineQuery.isError && (
              <TrendKlineCanvas
                bars={displayBars}
                interval={interval}
                structure={structure}
                activePlan={activePlan}
                indicators={indicators}
                pineResults={pineResults}
                drawingTool={drawingTool}
                drawings={drawings}
                onAddDrawing={d => persistDrawings([...drawings, d])}
                onFinishDrawingTool={() => setDrawingTool('pointer')}
              />
            )}
          </div>

          {/* Bottom Trade Plan Status Bar */}
          {activePlan && (
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border bg-surface px-3.5 py-2 text-[11.5px]">
              <div className="flex flex-wrap items-center gap-4">
                <span className="font-medium text-foreground">{activePlan.statusLabel}</span>
                <span className="text-secondary">
                  入场 <strong className="font-mono text-foreground">{fmtP(activePlan.entryLow)}–{fmtP(activePlan.entryHigh)}</strong>
                </span>
                <span className="text-secondary">
                  止损 <strong className="font-mono text-danger">{fmtP(activePlan.stopLoss)}</strong>
                </span>
                <span className="text-secondary">
                  止盈 <strong className="font-mono text-bull">{fmtP(activePlan.tp1)} / {fmtP(activePlan.tp2)}</strong>
                </span>
                <span className="text-secondary">
                  盈亏比 <strong className="font-mono text-accent">1:{activePlan.rrRatio}</strong>
                </span>
              </div>
              <Link
                to={`/trade?symbol=${encodeURIComponent(symbol)}`}
                className="inline-flex h-6 items-center rounded bg-accent px-2.5 text-[11px] font-semibold text-[#03130C] hover:brightness-110"
              >
                去下单 →
              </Link>
            </div>
          )}
        </div>

        {/* Zone 3: Right Docked TradingView Watchlist Panel (224px) */}
        <aside className="hidden w-56 shrink-0 flex-col border-l border-border bg-surface xl:flex">
          <div className="border-b border-border p-2.5 space-y-2">
            <div className="grid grid-cols-3 rounded-md border border-border bg-base p-0.5 text-[11px]">
              <button
                type="button"
                onClick={() => setWatchTab('mine')}
                className={cn(
                  'rounded py-1 font-medium transition',
                  watchTab === 'mine' ? 'bg-elevated text-foreground font-semibold' : 'text-muted hover:text-foreground',
                )}
              >
                自选
              </button>
              <button
                type="button"
                onClick={() => setWatchTab('us')}
                className={cn(
                  'rounded py-1 font-medium transition',
                  watchTab === 'us' ? 'bg-elevated text-foreground font-semibold' : 'text-muted hover:text-foreground',
                )}
              >
                美股
              </button>
              <button
                type="button"
                onClick={() => setWatchTab('crypto')}
                className={cn(
                  'rounded py-1 font-medium transition',
                  watchTab === 'crypto' ? 'bg-elevated text-foreground font-semibold' : 'text-muted hover:text-foreground',
                )}
              >
                加密
              </button>
            </div>

            <form onSubmit={handleSearchSubmit} className="relative">
              <Search className="pointer-events-none absolute left-2 top-1.5 h-3.5 w-3.5 text-muted" />
              <input
                type="text"
                value={searchInput}
                onChange={e => setSearchInput(e.target.value)}
                placeholder="搜代码如 NVDA / BTC 回车"
                className="h-7 w-full rounded-md border border-border bg-base pl-7 pr-2 text-[11.5px] text-foreground placeholder:text-muted outline-none focus:border-accent"
              />
            </form>
          </div>

          <div className="flex-1 overflow-y-auto divide-y divide-border/40">
            {rightList.map(item => {
              const active = symbol === item.symbol.toUpperCase()
              return (
                <button
                  key={item.symbol}
                  type="button"
                  onClick={() => handleSelectSymbol(item.symbol, watchTab === 'crypto' ? 'crypto' : undefined)}
                  className={cn(
                    'flex w-full items-center justify-between px-3 py-2 text-left text-xs transition',
                    active ? 'bg-accent/15 text-accent' : 'hover:bg-elevated/60 text-foreground',
                  )}
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span className="font-mono font-bold">{item.symbol}</span>
                      {active && <Star className="h-3 w-3 fill-accent text-accent" />}
                    </div>
                    {item.name && <div className="truncate text-[10px] text-muted">{item.name}</div>}
                  </div>
                  <div className="text-right font-mono">
                    {item.price != null ? (
                      <>
                        <div className="text-[11px] font-semibold">{fmtP(item.price)}</div>
                        {item.changePct != null && (
                          <div className={cn('text-[10px]', item.changePct >= 0 ? 'text-bull' : 'text-danger')}>
                            {item.changePct >= 0 ? '+' : ''}
                            {item.changePct.toFixed(2)}%
                          </div>
                        )}
                      </>
                    ) : (
                      <span className="text-[10px] text-muted">看图</span>
                    )}
                  </div>
                </button>
              )
            })}
          </div>
        </aside>
      </div>

      {/* Pine Script v5 Modal Editor */}
      {showPineModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
          <div className="flex h-[580px] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-border bg-surface shadow-2xl">
            <div className="flex items-center justify-between border-b border-border px-4 py-3">
              <div className="flex items-center gap-2">
                <Code2 className="h-4 w-4 text-accent" />
                <span className="text-sm font-semibold text-foreground">
                  Pine Script v5 指标编辑器（overlay=true 主图 / overlay=false 自动独立副图）
                </span>
              </div>
              <button
                type="button"
                onClick={() => setShowPineModal(false)}
                className="rounded-md p-1 text-muted hover:bg-elevated hover:text-foreground"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="flex min-h-0 flex-1">
              <div className="flex w-60 shrink-0 flex-col border-r border-border bg-base/60 p-2.5">
                <button
                  type="button"
                  onClick={handleAddPine}
                  className="mb-2 inline-flex h-8 w-full items-center justify-center gap-1.5 rounded-lg border border-accent/40 bg-accent/15 text-xs font-semibold text-accent hover:bg-accent/25"
                >
                  <Plus className="h-3.5 w-3.5" />
                  <span>新建 Pine 脚本</span>
                </button>
                <div className="flex-1 space-y-1 overflow-y-auto">
                  {pineScripts.map(s => (
                    <div
                      key={s.id}
                      onClick={() => setEditingPineId(s.id)}
                      className={cn(
                        'flex cursor-pointer items-center justify-between rounded-lg border px-2.5 py-2 text-xs transition',
                        editingPine?.id === s.id
                          ? 'border-accent/40 bg-accent/10 text-foreground'
                          : 'border-transparent hover:bg-elevated text-secondary',
                      )}
                    >
                      <span className="truncate font-medium">{s.name}</span>
                      <input
                        type="checkbox"
                        checked={s.enabled}
                        onClick={e => e.stopPropagation()}
                        onChange={e =>
                          updatePineList(
                            pineScripts.map(x => (x.id === s.id ? { ...x, enabled: e.target.checked } : x)),
                          )
                        }
                        className="h-3.5 w-3.5 shrink-0 accent-[#00C27A]"
                      />
                    </div>
                  ))}
                </div>
              </div>

              {editingPine && (
                <div className="flex min-w-0 flex-1 flex-col gap-2.5 p-3.5">
                  <div className="flex items-center justify-between gap-2">
                    <input
                      type="text"
                      value={editingPine.name}
                      onChange={e =>
                        updatePineList(
                          pineScripts.map(x => (x.id === editingPine.id ? { ...x, name: e.target.value } : x)),
                        )
                      }
                      className="h-8 flex-1 rounded-md border border-border bg-base px-2.5 text-xs font-semibold text-foreground outline-none focus:border-accent"
                    />
                    <button
                      type="button"
                      onClick={() => {
                        const rest = pineScripts.filter(x => x.id !== editingPine.id)
                        updatePineList(rest)
                        setEditingPineId(rest[0]?.id ?? '')
                      }}
                      className="inline-flex h-8 items-center gap-1 rounded-md border border-danger/35 bg-danger/10 px-2.5 text-xs text-danger hover:bg-danger/20"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                      <span>删除</span>
                    </button>
                  </div>

                  <textarea
                    value={editingPine.code}
                    onChange={e =>
                      updatePineList(
                        pineScripts.map(x => (x.id === editingPine.id ? { ...x, code: e.target.value } : x)),
                      )
                    }
                    spellCheck={false}
                    className="flex-1 resize-none rounded-lg border border-border bg-base p-3 font-mono text-xs leading-relaxed text-foreground outline-none focus:border-accent"
                  />

                  <div className="flex items-center justify-between text-[11px]">
                    {editingPinePreview?.error ? (
                      <span className="text-danger">语法错误: {editingPinePreview.error}</span>
                    ) : (
                      <div className="flex flex-col gap-0.5 min-w-0 pr-2">
                        <span className="text-accent">
                          编译通过 · {editingPinePreview?.overlay ? '主图叠加 (overlay=true)' : '独立副图 (overlay=false)'} · 曲线 {editingPinePreview?.plots.length ?? 0} 条
                          {(editingPinePreview?.candles?.length ?? 0) > 0 ? ` / 蜡烛 ${editingPinePreview?.candles?.length} 组` : ''}
                          {(editingPinePreview?.fills?.length ?? 0) > 0 ? ` / 区域 ${editingPinePreview?.fills?.length} 层` : ''}
                          {(editingPinePreview?.lines?.length ?? 0) > 0 ? ` / 连线 ${editingPinePreview?.lines?.length} 条` : ''}
                          {((editingPinePreview?.shapes.length ?? 0) + (editingPinePreview?.labels?.length ?? 0)) > 0
                            ? ` / 信号 ${(editingPinePreview?.shapes.length ?? 0) + (editingPinePreview?.labels?.length ?? 0)} 个`
                            : ''}
                        </span>
                        {editingPinePreview?.warnings?.[0] && (
                          <span className="text-[10px] text-amber-400/90 truncate">{editingPinePreview.warnings[0]}</span>
                        )}
                      </div>
                    )}
                    <button
                      type="button"
                      onClick={() => {
                        if (!editingPine.enabled) {
                          updatePineList(
                            pineScripts.map(x => (x.id === editingPine.id ? { ...x, enabled: true } : x)),
                          )
                        }
                        setShowPineModal(false)
                      }}
                      className="rounded-lg bg-accent px-4 py-1.5 text-xs font-semibold text-[#03130C] hover:brightness-110"
                    >
                      启用并应用到图表
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
