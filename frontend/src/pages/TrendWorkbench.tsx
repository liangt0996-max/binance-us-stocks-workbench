import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import {
  Activity,
  AlertTriangle,
  ArrowRightFromLine,
  BookmarkPlus,
  Check,
  ClipboardCheck,
  Code2,
  Compass,
  Crosshair,
  Equal,
  Flame,
  GitBranch,
  History,
  Info,
  Layers,
  List,
  RotateCcw,
  Minus,
  MousePointer2,
  MoveDiagonal2,
  MoveUpRight,
  Plus,
  Radar,
  RefreshCw,
  Ruler,
  Search,
  SeparatorVertical,
  ShieldCheck,
  SlidersHorizontal,
  Split,
  Square,
  Star,
  Trash2,
  TrendingUp,
  Undo2,
  X,
} from 'lucide-react'
import { DRAWING_TOOL_META, SHORTCUT_TO_TOOL } from '@/lib/chartDrawingModel'
import {
  type UnifiedAssetItem,
  type UnifiedMarket,
} from '@/lib/assetCatalog'
import {
  computeTrendStructure,
  type OhlcvBar,
} from '@/lib/trendEngine'
import {
  createScorecardRecord,
  evaluateScorecardRecord,
  loadScorecardRecords,
  saveScorecardRecords,
  type DirectionScorecardRecord,
} from '@/lib/forecastScorecard'
import {
  evaluatePineScript,
  loadPineScripts,
  savePineScripts,
  type PineScriptItem,
} from '@/lib/pineEngine'
import {
  DEFAULT_INDICATOR_PARAMS,
  TrendKlineCanvas,
  type ChartDrawing,
  type DrawingTool,
  type IndicatorParams,
  type IndicatorToggles,
} from '@/components/trend/TrendKlineCanvas'
import { UnifiedAssetSearchModal } from '@/components/trend/UnifiedAssetSearchModal'
import { DirectionScorecardModal } from '@/components/trend/DirectionScorecardModal'
import { LinkedTimeframesStrip } from '@/components/trend/LinkedTimeframesStrip'
import { GovernanceModal } from '@/components/trend/GovernanceModal'
import {
  StrategyStudioModal,
  type StrategySignalMarker,
  type StudioStrategyRecord,
} from '@/components/trend/StrategyStudioModal'
import { EventEngineModal } from '@/components/trend/EventEngineModal'
import { WorkbenchStatusBar } from '@/components/trend/WorkbenchStatusBar'
import { cn } from '@/lib/cn'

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

interface LivePriceResponse {
  symbol: string
  market: string
  price: number | null
  source: string
  as_of: number
}

interface TakerFlowResponse {
  symbol: string
  market: string
  window_sec: number
  buy_usdt: number
  sell_usdt: number
  buy_pct: number
  sell_pct: number
  trade_count: number
  book_bid_wall_usdt: number
  book_ask_wall_usdt: number
  mid_price?: number
  spread_bps?: number
  microprice?: number
  microprice_bias_bps?: number
  spread_guard_ok?: boolean
  tiers: {
    t10k: number
    t50k: number
    t250k: number
    t1m: number
  }
  top_whales: Array<{
    side: 'buy' | 'sell'
    notional: number
    price: number
    time: number
  }>
  source: string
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

const MARKET_BADGE: Record<UnifiedMarket, { label: string; cls: string }> = {
  us: { label: '美股现货', cls: 'border-sky-500/40 bg-sky-500/10 text-sky-300' },
  xstock: { label: '股票代币', cls: 'border-violet-500/40 bg-violet-500/10 text-violet-300' },
  perp: { label: '股票永续', cls: 'border-amber-500/40 bg-amber-500/10 text-amber-300' },
  crypto: { label: '加密现货', cls: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300' },
}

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

const DRAWING_TOOLS: Array<{
  id: DrawingTool
  label: string
  group: 'nav' | 'line' | 'channel' | 'measure'
  icon: typeof MousePointer2
}> = [
  { id: 'pointer', label: '指针 / 十字光标 (Esc)', group: 'nav', icon: MousePointer2 },
  { id: 'trendline', label: '趋势线 · 2点 (Alt+T)', group: 'line', icon: TrendingUp },
  { id: 'ray', label: '射线 · 2点', group: 'line', icon: MoveUpRight },
  { id: 'extended', label: '延长线 · 2点', group: 'line', icon: MoveDiagonal2 },
  { id: 'info', label: '信息线 · 2点（价差/根数/角度）', group: 'line', icon: Info },
  { id: 'trendAngle', label: '趋势角度 · 2点', group: 'line', icon: Compass },
  { id: 'hline', label: '水平线 · 1点 (Alt+H)', group: 'line', icon: Minus },
  { id: 'hray', label: '水平射线 · 1点 (Alt+J)', group: 'line', icon: ArrowRightFromLine },
  { id: 'vline', label: '垂直线 · 1点 (Alt+V)', group: 'line', icon: SeparatorVertical },
  { id: 'cross', label: '十字线 · 1点 (Alt+C)', group: 'line', icon: Crosshair },
  { id: 'channel', label: '平行通道 · 3点', group: 'channel', icon: GitBranch },
  { id: 'regress', label: '回归趋势通道 · 2点 (±2σ)', group: 'channel', icon: Activity },
  { id: 'flat', label: '平顶 / 平底通道 · 3点', group: 'channel', icon: Equal },
  { id: 'disjoint', label: '不相交通道 · 3点', group: 'channel', icon: Split },
  { id: 'rect', label: '矩形区间 · 2点', group: 'measure', icon: Square },
  { id: 'fib', label: '斐波那契回撤 · 2点', group: 'measure', icon: Layers },
  { id: 'measure', label: '区间测量 · 2点', group: 'measure', icon: Ruler },
]

function drawingsStorageKey(market: UnifiedMarket, symbol: string, interval: string) {
  return `aura_trend_drawings_${market}_${symbol}_${interval}`
}

const INDICATOR_PARAMS_STORAGE_KEY = 'aura_trend_indicator_params_v1'

function clampInt(v: unknown, fallback: number, min = 1, max = 500): number {
  const n = typeof v === 'number' ? v : Number(v)
  if (!Number.isFinite(n)) return fallback
  return Math.max(min, Math.min(max, Math.round(n)))
}

function clampFloat(v: unknown, fallback: number, min = 0.1, max = 20): number {
  const n = typeof v === 'number' ? v : Number(v)
  if (!Number.isFinite(n)) return fallback
  return Math.max(min, Math.min(max, Number(n.toFixed(2))))
}

function loadIndicatorParams(): IndicatorParams {
  try {
    const raw = localStorage.getItem(INDICATOR_PARAMS_STORAGE_KEY)
    if (!raw) return DEFAULT_INDICATOR_PARAMS
    const parsed = JSON.parse(raw) as Partial<IndicatorParams>
    const d = DEFAULT_INDICATOR_PARAMS
    return {
      ma: Array.isArray(parsed.ma) && parsed.ma.length === 4
        ? [
            clampInt(parsed.ma[0], d.ma[0]),
            clampInt(parsed.ma[1], d.ma[1]),
            clampInt(parsed.ma[2], d.ma[2]),
            clampInt(parsed.ma[3], d.ma[3]),
          ]
        : [...d.ma] as [number, number, number, number],
      ema: Array.isArray(parsed.ema) && parsed.ema.length === 3
        ? [
            clampInt(parsed.ema[0], d.ema[0]),
            clampInt(parsed.ema[1], d.ema[1]),
            clampInt(parsed.ema[2], d.ema[2]),
          ]
        : [...d.ema] as [number, number, number],
      boll: {
        period: clampInt(parsed.boll?.period, d.boll.period, 2, 200),
        mult: clampFloat(parsed.boll?.mult, d.boll.mult, 0.2, 10),
      },
      supertrend: {
        period: clampInt(parsed.supertrend?.period, d.supertrend.period, 2, 100),
        mult: clampFloat(parsed.supertrend?.mult, d.supertrend.mult, 0.2, 15),
      },
      volMa: clampInt(parsed.volMa, d.volMa, 1, 200),
      macd: {
        fast: clampInt(parsed.macd?.fast, d.macd.fast, 1, 100),
        slow: clampInt(parsed.macd?.slow, d.macd.slow, 2, 200),
        signal: clampInt(parsed.macd?.signal, d.macd.signal, 1, 100),
      },
      rsi: clampInt(parsed.rsi, d.rsi, 2, 100),
      kdj: clampInt(parsed.kdj, d.kdj, 2, 100),
    }
  } catch {
    return DEFAULT_INDICATOR_PARAMS
  }
}

function summarizeDrawing(d: ChartDrawing): string {
  const pts = d.points
  if (pts.length === 0) return ''
  const p0 = pts[0].price
  if (pts.length === 1) return Number.isFinite(p0) ? fmtP(p0) : ''
  const p1 = pts[pts.length - 1].price
  if (!Number.isFinite(p0) || !Number.isFinite(p1)) return ''
  const pct = p0 !== 0 ? ((p1 - p0) / Math.abs(p0)) * 100 : 0
  if (d.tool === 'measure') {
    const sign = pct >= 0 ? '+' : ''
    return `${fmtP(p0)}→${fmtP(p1)} (${sign}${pct.toFixed(1)}%)`
  }
  return `${fmtP(p0)} → ${fmtP(p1)}`
}

async function fetchTrendKlines(
  symbol: string,
  market: UnifiedMarket,
  interval: string,
  before?: number,
): Promise<{ bars: OhlcvBar[]; source: string; has_more: boolean }> {
  const qs = new URLSearchParams({
    symbol,
    market,
    interval,
    limit: '260',
  })
  if (before != null) qs.set('before', String(before))
  const res = await fetch(`/api/equity-audit/klines?${qs.toString()}`)
  if (!res.ok) {
    const txt = await res.text().catch(() => '')
    throw new Error(txt || `HTTP ${res.status}`)
  }
  const data = (await res.json()) as { bars?: OhlcvBar[]; source?: string; has_more?: boolean }
  return {
    bars: data.bars ?? [],
    source: data.source ?? 'live',
    has_more: data.has_more ?? false,
  }
}

async function fetchLivePrice(symbol: string, market: UnifiedMarket): Promise<LivePriceResponse> {
  const res = await fetch(
    `/api/equity-audit/live-price?symbol=${encodeURIComponent(symbol)}&market=${market}`,
  )
  if (!res.ok) throw new Error(`HTTP ${res.status}`)
  return (await res.json()) as LivePriceResponse
}

async function fetchTakerFlow(symbol: string, market: UnifiedMarket): Promise<TakerFlowResponse> {
  const res = await fetch(
    `/api/equity-audit/taker-flow?symbol=${encodeURIComponent(symbol)}&market=${market}`,
  )
  if (!res.ok) throw new Error(`HTTP ${res.status}`)
  return (await res.json()) as TakerFlowResponse
}

function fmtP(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return '--'
  if (Math.abs(v) >= 1000) return v.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  if (Math.abs(v) >= 1) return v.toFixed(2)
  return v.toFixed(4)
}

function fmtUsdt(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return '--'
  if (v >= 1_000_000) return `$${(v / 1_000_000).toFixed(2)}M`
  if (v >= 1_000) return `$${(v / 1_000).toFixed(1)}K`
  return `$${v.toFixed(0)}`
}

export function TrendWorkbench({ embedded = false, watchlistItems }: TrendWorkbenchProps) {
  const [searchParams] = useSearchParams()
  const initSym = (searchParams.get('symbol') || '').trim().toUpperCase()
  const firstMine = watchlistItems && watchlistItems.length > 0 ? watchlistItems[0].symbol.toUpperCase() : ''
  const defaultSym = initSym || firstMine || 'NVDA'
  const initIsCrypto = defaultSym.endsWith('USDT')

  const [market, setMarket] = useState<UnifiedMarket>(initIsCrypto ? 'crypto' : 'us')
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

  const [indicatorParams, setIndicatorParams] = useState<IndicatorParams>(() => loadIndicatorParams())
  const [expandedParamKey, setExpandedParamKey] = useState<string | null>(null)
  const [showIndMenu, setShowIndMenu] = useState(false)
  const [showDrawingList, setShowDrawingList] = useState(false)
  const [selectedDrawingId, setSelectedDrawingId] = useState<string | null>(null)

  const updateIndicatorParams = useCallback((updater: (prev: IndicatorParams) => IndicatorParams) => {
    setIndicatorParams(prev => {
      const next = updater(prev)
      try {
        localStorage.setItem(INDICATOR_PARAMS_STORAGE_KEY, JSON.stringify(next))
      } catch {
        // ignore
      }
      return next
    })
  }, [])
  const [showPineModal, setShowPineModal] = useState(false)
  const [showAssetSearch, setShowAssetSearch] = useState(false)
  const [showScorecardModal, setShowScorecardModal] = useState(false)
  const [showGovernanceModal, setShowGovernanceModal] = useState(false)
  const [showStudioModal, setShowStudioModal] = useState(false)
  const [showEventModal, setShowEventModal] = useState(false)
  const [eventInitialTab, setEventInitialTab] = useState<'overview' | 'events' | 'plans' | 'policy'>('overview')
  const [govInitialTab, setGovInitialTab] = useState<'risk' | 'promote' | 'modeA'>('risk')
  const [statusBarRefreshKey, setStatusBarRefreshKey] = useState(0)
  const [activeStudioStrategy, setActiveStudioStrategy] = useState<StudioStrategyRecord | null>(null)
  const [studioMarkers, setStudioMarkers] = useState<StrategySignalMarker[]>([])
  const [showMultiTf, setShowMultiTf] = useState(false)
  const [justRecordedToast, setJustRecordedToast] = useState(false)

  const [replayOn, setReplayOn] = useState(false)
  const [replayPos, setReplayPos] = useState<number>(260)

  const [pineScripts, setPineScripts] = useState<PineScriptItem[]>(() => loadPineScripts())
  const [editingPineId, setEditingPineId] = useState<string>(() => loadPineScripts()[0]?.id ?? '')

  // Earlier history pagination state per (market, symbol, interval)
  const [earlierBars, setEarlierBars] = useState<OhlcvBar[]>([])
  const [loadingEarlier, setLoadingEarlier] = useState(false)
  const [hasMoreHistory, setHasMoreHistory] = useState(true)

  // Direction Scorecard state
  const [scorecardRecords, setScorecardRecords] = useState<DirectionScorecardRecord[]>(() =>
    loadScorecardRecords(),
  )

  const [drawings, setDrawings] = useState<ChartDrawing[]>([])
  useEffect(() => {
    try {
      const raw = localStorage.getItem(drawingsStorageKey(market, symbol, interval))
      setDrawings(raw ? JSON.parse(raw) : [])
    } catch {
      setDrawings([])
    }
    setSelectedDrawingId(null)
  }, [market, symbol, interval])

  // Reset earlier history when asset or timeframe changes
  useEffect(() => {
    setEarlierBars([])
    setHasMoreHistory(true)
    setLoadingEarlier(false)
  }, [market, symbol, interval])

  const persistDrawings = (next: ChartDrawing[]) => {
    setDrawings(next)
    try {
      localStorage.setItem(drawingsStorageKey(market, symbol, interval), JSON.stringify(next))
    } catch {
      // ignore
    }
  }

  const handleDeleteDrawing = useCallback(
    (id: string) => {
      setDrawings(prev => {
        const next = prev.filter(d => d.id !== id)
        try {
          localStorage.setItem(drawingsStorageKey(market, symbol, interval), JSON.stringify(next))
        } catch {
          // ignore
        }
        return next
      })
      setSelectedDrawingId(prev => (prev === id ? null : prev))
    },
    [market, symbol, interval],
  )

  // Global shortcuts: `/` opens unified asset search; `Alt+T/H/J/V/C` switches drawing tool
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (showPineModal || showAssetSearch || showScorecardModal) return
      const target = e.target as HTMLElement | null
      if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.tagName === 'SELECT' || target.isContentEditable)) {
        return
      }
      if (e.key === '/' && !e.altKey && !e.ctrlKey && !e.metaKey) {
        e.preventDefault()
        setShowAssetSearch(true)
        return
      }
      if (e.altKey && !e.ctrlKey && !e.metaKey) {
        const mapped = SHORTCUT_TO_TOOL[e.key.toLowerCase()]
        if (mapped) {
          e.preventDefault()
          setDrawingTool(mapped)
        }
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [showPineModal, showAssetSearch, showScorecardModal])

  // Offline / refresh-failure resilience: preserve last valid K-lines per (market, symbol, interval)
  const cacheKey = `${market}:${symbol}:${interval}`
  const lastGoodCacheRef = useRef<Map<string, { bars: OhlcvBar[]; source: string; fetchedAt: number }>>(new Map())
  const [cacheTick, setCacheTick] = useState(0)

  const klineQuery = useQuery({
    queryKey: ['trend-klines', market, symbol, interval],
    queryFn: () => fetchTrendKlines(symbol, market, interval),
    staleTime: 25_000,
    retry: 1,
  })

  useEffect(() => {
    if (klineQuery.data && klineQuery.data.bars.length > 0) {
      lastGoodCacheRef.current.set(cacheKey, {
        bars: klineQuery.data.bars,
        source: klineQuery.data.source,
        fetchedAt: Date.now(),
      })
      setHasMoreHistory(klineQuery.data.has_more)
      setCacheTick(t => t + 1)
    }
  }, [klineQuery.data, cacheKey])

  const cachedSnap = useMemo(() => {
    void cacheTick
    return lastGoodCacheRef.current.get(cacheKey) ?? null
  }, [cacheKey, cacheTick])

  const hasLiveBars = Boolean(klineQuery.data && klineQuery.data.bars.length > 0)
  const isOfflineFallback = klineQuery.isError && Boolean(cachedSnap && cachedSnap.bars.length > 0)
  const latestBars = hasLiveBars ? (klineQuery.data?.bars ?? []) : (cachedSnap?.bars ?? [])

  // Merge earlier paginated bars + latest bars, deduplicated and sorted by ascending timestamp
  const fullBars = useMemo(() => {
    if (earlierBars.length === 0) return latestBars
    const map = new Map<number, OhlcvBar>()
    for (const b of earlierBars) map.set(b.time, b)
    for (const b of latestBars) map.set(b.time, b)
    return Array.from(map.values()).sort((a, b) => a.time - b.time)
  }, [earlierBars, latestBars])

  const fetchedAtLabel = cachedSnap
    ? new Date(cachedSnap.fetchedAt).toLocaleTimeString('zh-CN', { hour12: false })
    : ''

  // Decoupled lightweight live price polling (10s, paused in replay/offline)
  const livePriceQuery = useQuery({
    queryKey: ['trend-live-price', market, symbol],
    queryFn: () => fetchLivePrice(symbol, market),
    enabled: !replayOn && !isOfflineFallback && fullBars.length > 0,
    refetchInterval: 10_000,
    staleTime: 8_000,
    retry: 0,
  })

  // Crypto / Equity-Perp 60s Active Taker Flow polling (10s)
  const isCryptoFlowMarket = market === 'crypto' || market === 'perp'
  const takerFlowQuery = useQuery({
    queryKey: ['trend-taker-flow', market, symbol],
    queryFn: () => fetchTakerFlow(symbol, market),
    enabled: isCryptoFlowMarket && !replayOn && !isOfflineFallback,
    refetchInterval: 10_000,
    staleTime: 8_000,
    retry: 0,
  })

  // Load earlier historical bars when panning to left edge or clicking button
  const handleLoadEarlierHistory = useCallback(async () => {
    if (loadingEarlier || !hasMoreHistory || fullBars.length === 0) return
    const oldestTime = fullBars[0].time
    setLoadingEarlier(true)
    try {
      const res = await fetchTrendKlines(symbol, market, interval, oldestTime)
      const olderOnly = res.bars.filter(b => b.time < oldestTime)
      if (olderOnly.length === 0) {
        setHasMoreHistory(false)
      } else {
        setEarlierBars(prev => {
          const map = new Map<number, OhlcvBar>()
          for (const b of olderOnly) map.set(b.time, b)
          for (const b of prev) map.set(b.time, b)
          return Array.from(map.values()).sort((a, b) => a.time - b.time)
        })
        setHasMoreHistory(res.has_more)
      }
    } catch {
      // Keep current bars on transient failure
    } finally {
      setLoadingEarlier(false)
    }
  }, [loadingEarlier, hasMoreHistory, fullBars, symbol, market, interval])

  useEffect(() => {
    if (fullBars.length > 0 && !replayOn) {
      setReplayPos(fullBars.length)
    }
  }, [fullBars.length, symbol, interval, replayOn])

  const displayBars = useMemo(() => {
    if (!replayOn || replayPos >= fullBars.length) return fullBars
    return fullBars.slice(0, Math.max(20, replayPos))
  }, [fullBars, replayOn, replayPos])

  const replayCutoffSec = replayOn ? (displayBars[displayBars.length - 1]?.time ?? null) : null

  const structure = useMemo(
    () => computeTrendStructure(displayBars, 3, market, interval),
    [displayBars, market, interval],
  )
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

  // Evaluate scorecard records against current fullBars when symbol/market/interval matches
  const evaluatedScorecards = useMemo(() => {
    return scorecardRecords.map(rec => {
      const sameSeries = rec.symbol === symbol && rec.market === market && rec.interval === interval
      return evaluateScorecardRecord(rec, sameSeries ? fullBars : [])
    })
  }, [scorecardRecords, fullBars, symbol, market, interval])

  const handleRecordDirection = () => {
    if (!activePlan || displayBars.length < 15) return
    const rec = createScorecardRecord({
      symbol,
      market,
      interval,
      plan: activePlan,
      regimeState: structure.regime.stateLabel,
      bars: displayBars,
    })
    if (!rec) return
    const next = [rec, ...scorecardRecords]
    setScorecardRecords(next)
    saveScorecardRecords(next)
    setJustRecordedToast(true)
    setTimeout(() => setJustRecordedToast(false), 1800)
  }

  const handleDeleteScorecard = (id: string) => {
    const next = scorecardRecords.filter(r => r.id !== id)
    setScorecardRecords(next)
    saveScorecardRecords(next)
  }

  const handleClearScorecards = () => {
    setScorecardRecords([])
    saveScorecardRecords([])
  }

  const lastBar = displayBars[displayBars.length - 1]
  const prevBar = displayBars[displayBars.length - 2]
  const liveTickPrice = !replayOn && !isOfflineFallback ? (livePriceQuery.data?.price ?? null) : null
  const displayPrice = liveTickPrice ?? lastBar?.close
  const liveTsLabel = livePriceQuery.data?.as_of
    ? new Date(livePriceQuery.data.as_of * 1000).toLocaleTimeString('zh-CN', { hour12: false })
    : ''
  const pctChange =
    displayPrice != null && prevBar && prevBar.close > 0
      ? ((displayPrice - prevBar.close) / prevBar.close) * 100
      : 0

  const rightList: WatchlistQuickItem[] = useMemo(() => {
    if (watchTab === 'mine' && watchlistItems && watchlistItems.length > 0) return watchlistItems
    if (watchTab === 'crypto') return CRYPTO_WATCH
    return US_WATCH
  }, [watchTab, watchlistItems])

  const handleSelectSymbol = (rawSym: string, forceMarket?: UnifiedMarket) => {
    const clean = rawSym.trim().toUpperCase()
    const nextMarket: UnifiedMarket = forceMarket ?? (clean.endsWith('USDT') ? 'crypto' : 'us')
    setMarket(nextMarket)
    setSymbol(clean)
    if ((nextMarket === 'crypto' || nextMarket === 'perp') && (interval === '1d' || interval === '1w')) {
      setInterval('1h')
    }
  }

  const handleSelectUnifiedAsset = (item: UnifiedAssetItem) => {
    setMarket(item.market)
    setSymbol(item.symbol)
    if ((item.market === 'crypto' || item.market === 'perp') && (interval === '1d' || interval === '1w')) {
      setInterval('1h')
    }
  }

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    const clean = searchInput.trim().toUpperCase()
    if (!clean) {
      setShowAssetSearch(true)
      return
    }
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

  const marketMeta = MARKET_BADGE[market]
  const takerFlow = takerFlowQuery.data

  return (
    <div
      className={cn(
        'flex flex-col overflow-hidden bg-base text-foreground',
        embedded ? 'h-[calc(100vh-118px)] min-h-[620px] rounded-xl border border-border' : 'h-full min-h-[calc(100vh-16px)]',
      )}
    >
      {/* Top TradingView-style Header Strip */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-surface px-3 py-2">
        {/* Left: Unified Asset Search Trigger + Symbol + Market Badge + Live Price + Bias + Timeframes */}
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setShowAssetSearch(true)}
            title="统一资产搜索（按 / 键快速打开）"
            className="inline-flex h-7 items-center gap-1.5 rounded-md border border-border bg-base px-2 text-xs hover:border-accent/50"
          >
            <Search className="h-3.5 w-3.5 text-accent" />
            <span className="font-mono font-bold text-foreground">{symbol}</span>
            <span className={cn('rounded border px-1 py-0.5 text-[9.5px] font-medium', marketMeta.cls)}>
              {marketMeta.label}
            </span>
            <kbd className="hidden rounded border border-border bg-elevated px-1 font-mono text-[9.5px] text-muted sm:inline">
              /
            </kbd>
          </button>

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

          <div className="flex items-baseline gap-1.5 border-l border-border pl-2">
            <span className="font-mono text-sm font-bold text-foreground">{fmtP(displayPrice)}</span>
            <span className={cn('font-mono text-[11px] font-semibold', pctChange >= 0 ? 'text-bull' : 'text-danger')}>
              {pctChange >= 0 ? '+' : ''}
              {pctChange.toFixed(2)}%
            </span>
            {liveTickPrice != null && liveTsLabel && (
              <span className="hidden font-mono text-[10px] text-amber-400/90 lg:inline" title="轻量实时价（与 K 线解耦每 10 秒刷新）">
                实时 {liveTsLabel}
              </span>
            )}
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
                  'rounded px-1.5 py-1 font-mono text-[11px] font-medium transition',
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

        {/* Right: Long/Short Plan + Multi-TF + Scorecard + Indicators + Pine + Replay + History + Refresh */}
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

          <button
            type="button"
            onClick={() => setShowMultiTf(v => !v)}
            className={cn(
              'inline-flex h-7 items-center gap-1 rounded-md border px-2 text-[11.5px] font-medium transition',
              showMultiTf
                ? 'border-accent/50 bg-accent/15 text-accent'
                : 'border-border bg-elevated text-secondary hover:text-foreground',
            )}
            title="展开 1H / 4H / 1D 防未来函数多周期联动面板"
          >
            <Layers className="h-3.5 w-3.5" />
            <span>多周期</span>
          </button>

          <button
            type="button"
            onClick={() => setShowScorecardModal(true)}
            className="inline-flex h-7 items-center gap-1 rounded-md border border-border bg-elevated px-2 text-[11.5px] font-medium text-secondary transition hover:border-accent/40 hover:text-foreground"
            title="打开 12 根 K 线方向成绩单与防篡改审计"
          >
            <ClipboardCheck className="h-3.5 w-3.5 text-accent" />
            <span>成绩单 ({scorecardRecords.length})</span>
          </button>

          {/* Indicators Popover */}
          <div className="relative">
            <button
              type="button"
              onClick={() => setShowIndMenu(v => !v)}
              className={cn(
                'inline-flex h-7 items-center gap-1.5 rounded-md border px-2 text-[11.5px] font-medium transition',
                showIndMenu
                  ? 'border-accent/50 bg-accent/15 text-accent'
                  : 'border-border bg-elevated text-foreground hover:border-accent/40',
              )}
            >
              <SlidersHorizontal className="h-3.5 w-3.5" />
              <span>指标</span>
            </button>

            {showIndMenu && (
              <div className="absolute right-0 top-8 z-40 max-h-[75vh] w-72 overflow-y-auto rounded-xl border border-border bg-surface p-3 shadow-2xl space-y-2.5">
                <div className="flex items-center justify-between border-b border-border pb-1.5">
                  <span className="text-xs font-semibold text-foreground">主副图指标与参数</span>
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => updateIndicatorParams(() => DEFAULT_INDICATOR_PARAMS)}
                      title="恢复所有指标默认参数"
                      className="inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[10px] text-secondary hover:bg-elevated hover:text-foreground"
                    >
                      <RotateCcw className="h-2.5 w-2.5" />
                      恢复默认
                    </button>
                    <button type="button" onClick={() => setShowIndMenu(false)} className="text-muted hover:text-foreground">
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
                <div className="space-y-1.5">
                  <div className="text-[10px] font-semibold uppercase tracking-wider text-muted">主图叠加</div>
                  {(
                    [
                      ['structure', '缠论双层中枢 + 突破VWAP + 买卖点', false],
                      ['tradePlan', '入场/止损/止盈计划框', false],
                      ['ma', `MA 均线 (${indicatorParams.ma.join('/')})`, true],
                      ['ema', `EMA 均线 (${indicatorParams.ema.join('/')})`, true],
                      ['boll', `BOLL 布林带 (${indicatorParams.boll.period},${indicatorParams.boll.mult})`, true],
                      ['vwap', 'VWAP 成交量加权均价', false],
                      ['supertrend', `SuperTrend (${indicatorParams.supertrend.period},${indicatorParams.supertrend.mult})`, true],
                    ] as Array<[keyof IndicatorToggles, string, boolean]>
                  ).map(([k, lbl, hasParams]) => (
                    <div key={k} className="space-y-1">
                      <div className="flex items-center justify-between gap-2 text-xs text-secondary hover:text-foreground">
                        <label className="flex flex-1 cursor-pointer items-center justify-between gap-2">
                          <span className="truncate">{lbl}</span>
                          <input
                            type="checkbox"
                            checked={indicators[k]}
                            onChange={e => setIndicators(prev => ({ ...prev, [k]: e.target.checked }))}
                            className="h-3.5 w-3.5 shrink-0 accent-[#00C27A]"
                          />
                        </label>
                        {hasParams && (
                          <button
                            type="button"
                            onClick={() => setExpandedParamKey(prev => (prev === k ? null : k))}
                            className={cn(
                              'shrink-0 rounded border px-1.5 py-0.5 text-[10px] transition',
                              expandedParamKey === k
                                ? 'border-accent/50 bg-accent/15 text-accent'
                                : 'border-border bg-elevated/60 text-muted hover:text-foreground',
                            )}
                          >
                            参数
                          </button>
                        )}
                      </div>

                      {expandedParamKey === k && k === 'ma' && (
                        <div className="grid grid-cols-4 gap-1 rounded-md border border-border/80 bg-elevated/50 p-1.5">
                          {indicatorParams.ma.map((val, idx) => (
                            <label key={idx} className="flex flex-col gap-0.5 text-[10px] text-muted">
                              <span>MA{idx + 1}</span>
                              <input
                                type="number"
                                min={1}
                                max={500}
                                value={val}
                                onChange={e => {
                                  const nextVal = clampInt(e.target.value, val, 1, 500)
                                  updateIndicatorParams(prev => {
                                    const arr = [...prev.ma] as [number, number, number, number]
                                    arr[idx] = nextVal
                                    return { ...prev, ma: arr }
                                  })
                                }}
                                className="w-full rounded border border-border bg-surface px-1 py-0.5 font-mono text-[11px] text-foreground focus:border-accent focus:outline-none"
                              />
                            </label>
                          ))}
                        </div>
                      )}

                      {expandedParamKey === k && k === 'ema' && (
                        <div className="grid grid-cols-3 gap-1.5 rounded-md border border-border/80 bg-elevated/50 p-1.5">
                          {indicatorParams.ema.map((val, idx) => (
                            <label key={idx} className="flex flex-col gap-0.5 text-[10px] text-muted">
                              <span>EMA{idx + 1}</span>
                              <input
                                type="number"
                                min={1}
                                max={500}
                                value={val}
                                onChange={e => {
                                  const nextVal = clampInt(e.target.value, val, 1, 500)
                                  updateIndicatorParams(prev => {
                                    const arr = [...prev.ema] as [number, number, number]
                                    arr[idx] = nextVal
                                    return { ...prev, ema: arr }
                                  })
                                }}
                                className="w-full rounded border border-border bg-surface px-1 py-0.5 font-mono text-[11px] text-foreground focus:border-accent focus:outline-none"
                              />
                            </label>
                          ))}
                        </div>
                      )}

                      {expandedParamKey === k && k === 'boll' && (
                        <div className="grid grid-cols-2 gap-1.5 rounded-md border border-border/80 bg-elevated/50 p-1.5">
                          <label className="flex flex-col gap-0.5 text-[10px] text-muted">
                            <span>周期</span>
                            <input
                              type="number"
                              min={2}
                              max={200}
                              value={indicatorParams.boll.period}
                              onChange={e => updateIndicatorParams(prev => ({
                                ...prev,
                                boll: { ...prev.boll, period: clampInt(e.target.value, prev.boll.period, 2, 200) },
                              }))}
                              className="w-full rounded border border-border bg-surface px-1.5 py-0.5 font-mono text-[11px] text-foreground focus:border-accent focus:outline-none"
                            />
                          </label>
                          <label className="flex flex-col gap-0.5 text-[10px] text-muted">
                            <span>倍数</span>
                            <input
                              type="number"
                              min={0.2}
                              max={10}
                              step={0.1}
                              value={indicatorParams.boll.mult}
                              onChange={e => updateIndicatorParams(prev => ({
                                ...prev,
                                boll: { ...prev.boll, mult: clampFloat(e.target.value, prev.boll.mult, 0.2, 10) },
                              }))}
                              className="w-full rounded border border-border bg-surface px-1.5 py-0.5 font-mono text-[11px] text-foreground focus:border-accent focus:outline-none"
                            />
                          </label>
                        </div>
                      )}

                      {expandedParamKey === k && k === 'supertrend' && (
                        <div className="grid grid-cols-2 gap-1.5 rounded-md border border-border/80 bg-elevated/50 p-1.5">
                          <label className="flex flex-col gap-0.5 text-[10px] text-muted">
                            <span>ATR周期</span>
                            <input
                              type="number"
                              min={2}
                              max={100}
                              value={indicatorParams.supertrend.period}
                              onChange={e => updateIndicatorParams(prev => ({
                                ...prev,
                                supertrend: { ...prev.supertrend, period: clampInt(e.target.value, prev.supertrend.period, 2, 100) },
                              }))}
                              className="w-full rounded border border-border bg-surface px-1.5 py-0.5 font-mono text-[11px] text-foreground focus:border-accent focus:outline-none"
                            />
                          </label>
                          <label className="flex flex-col gap-0.5 text-[10px] text-muted">
                            <span>乘数</span>
                            <input
                              type="number"
                              min={0.2}
                              max={15}
                              step={0.1}
                              value={indicatorParams.supertrend.mult}
                              onChange={e => updateIndicatorParams(prev => ({
                                ...prev,
                                supertrend: { ...prev.supertrend, mult: clampFloat(e.target.value, prev.supertrend.mult, 0.2, 15) },
                              }))}
                              className="w-full rounded border border-border bg-surface px-1.5 py-0.5 font-mono text-[11px] text-foreground focus:border-accent focus:outline-none"
                            />
                          </label>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
                <div className="space-y-1.5 border-t border-border pt-2">
                  <div className="text-[10px] font-semibold uppercase tracking-wider text-muted">副图面板</div>
                  {(
                    [
                      ['vol', `成交量 (MA${indicatorParams.volMa})`],
                      ['macd', `MACD (${indicatorParams.macd.fast}, ${indicatorParams.macd.slow}, ${indicatorParams.macd.signal})`],
                      ['rsi', `RSI (${indicatorParams.rsi})`],
                      ['kdj', `KDJ (${indicatorParams.kdj}, 3, 3)`],
                    ] as Array<[keyof IndicatorToggles, string]>
                  ).map(([k, lbl]) => (
                    <div key={k} className="space-y-1">
                      <div className="flex items-center justify-between gap-2 text-xs text-secondary hover:text-foreground">
                        <label className="flex flex-1 cursor-pointer items-center justify-between gap-2">
                          <span className="truncate">{lbl}</span>
                          <input
                            type="checkbox"
                            checked={indicators[k]}
                            onChange={e => setIndicators(prev => ({ ...prev, [k]: e.target.checked }))}
                            className="h-3.5 w-3.5 shrink-0 accent-[#00C27A]"
                          />
                        </label>
                        <button
                          type="button"
                          onClick={() => setExpandedParamKey(prev => (prev === k ? null : k))}
                          className={cn(
                            'shrink-0 rounded border px-1.5 py-0.5 text-[10px] transition',
                            expandedParamKey === k
                              ? 'border-accent/50 bg-accent/15 text-accent'
                              : 'border-border bg-elevated/60 text-muted hover:text-foreground',
                          )}
                        >
                          参数
                        </button>
                      </div>

                      {expandedParamKey === k && k === 'vol' && (
                        <div className="rounded-md border border-border/80 bg-elevated/50 p-1.5">
                          <label className="flex items-center justify-between gap-2 text-[10px] text-muted">
                            <span>成交量均线周期</span>
                            <input
                              type="number"
                              min={1}
                              max={200}
                              value={indicatorParams.volMa}
                              onChange={e => updateIndicatorParams(prev => ({
                                ...prev,
                                volMa: clampInt(e.target.value, prev.volMa, 1, 200),
                              }))}
                              className="w-16 rounded border border-border bg-surface px-1.5 py-0.5 font-mono text-[11px] text-foreground focus:border-accent focus:outline-none"
                            />
                          </label>
                        </div>
                      )}

                      {expandedParamKey === k && k === 'macd' && (
                        <div className="grid grid-cols-3 gap-1.5 rounded-md border border-border/80 bg-elevated/50 p-1.5">
                          <label className="flex flex-col gap-0.5 text-[10px] text-muted">
                            <span>快线</span>
                            <input
                              type="number"
                              min={1}
                              max={100}
                              value={indicatorParams.macd.fast}
                              onChange={e => updateIndicatorParams(prev => ({
                                ...prev,
                                macd: { ...prev.macd, fast: clampInt(e.target.value, prev.macd.fast, 1, 100) },
                              }))}
                              className="w-full rounded border border-border bg-surface px-1 py-0.5 font-mono text-[11px] text-foreground focus:border-accent focus:outline-none"
                            />
                          </label>
                          <label className="flex flex-col gap-0.5 text-[10px] text-muted">
                            <span>慢线</span>
                            <input
                              type="number"
                              min={2}
                              max={200}
                              value={indicatorParams.macd.slow}
                              onChange={e => updateIndicatorParams(prev => ({
                                ...prev,
                                macd: { ...prev.macd, slow: clampInt(e.target.value, prev.macd.slow, 2, 200) },
                              }))}
                              className="w-full rounded border border-border bg-surface px-1 py-0.5 font-mono text-[11px] text-foreground focus:border-accent focus:outline-none"
                            />
                          </label>
                          <label className="flex flex-col gap-0.5 text-[10px] text-muted">
                            <span>信号</span>
                            <input
                              type="number"
                              min={1}
                              max={100}
                              value={indicatorParams.macd.signal}
                              onChange={e => updateIndicatorParams(prev => ({
                                ...prev,
                                macd: { ...prev.macd, signal: clampInt(e.target.value, prev.macd.signal, 1, 100) },
                              }))}
                              className="w-full rounded border border-border bg-surface px-1 py-0.5 font-mono text-[11px] text-foreground focus:border-accent focus:outline-none"
                            />
                          </label>
                        </div>
                      )}

                      {expandedParamKey === k && k === 'rsi' && (
                        <div className="rounded-md border border-border/80 bg-elevated/50 p-1.5">
                          <label className="flex items-center justify-between gap-2 text-[10px] text-muted">
                            <span>RSI 周期</span>
                            <input
                              type="number"
                              min={2}
                              max={100}
                              value={indicatorParams.rsi}
                              onChange={e => updateIndicatorParams(prev => ({
                                ...prev,
                                rsi: clampInt(e.target.value, prev.rsi, 2, 100),
                              }))}
                              className="w-16 rounded border border-border bg-surface px-1.5 py-0.5 font-mono text-[11px] text-foreground focus:border-accent focus:outline-none"
                            />
                          </label>
                        </div>
                      )}

                      {expandedParamKey === k && k === 'kdj' && (
                        <div className="rounded-md border border-border/80 bg-elevated/50 p-1.5">
                          <label className="flex items-center justify-between gap-2 text-[10px] text-muted">
                            <span>KDJ 周期</span>
                            <input
                              type="number"
                              min={2}
                              max={100}
                              value={indicatorParams.kdj}
                              onChange={e => updateIndicatorParams(prev => ({
                                ...prev,
                                kdj: clampInt(e.target.value, prev.kdj, 2, 100),
                              }))}
                              className="w-16 rounded border border-border bg-surface px-1.5 py-0.5 font-mono text-[11px] text-foreground focus:border-accent focus:outline-none"
                            />
                          </label>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>

          <button
            type="button"
            onClick={() => setShowStudioModal(true)}
            title="一句话思路 → 5 角色生成沙箱代码 → 回测 → K 线显示 B/S 买卖点 → 每日 Coach 复盘"
            className={cn(
              'inline-flex h-7 items-center gap-1 rounded-md border px-2 text-[11.5px] font-semibold transition',
              activeStudioStrategy
                ? 'border-accent/60 bg-accent/20 text-accent'
                : 'border-sky-500/40 bg-sky-500/10 text-sky-300 hover:bg-sky-500/20',
            )}
          >
            <Flame className="h-3.5 w-3.5" />
            <span>AI 策略工坊{activeStudioStrategy ? ' (B/S)' : ''}</span>
          </button>

          <button
            type="button"
            onClick={() => setShowEventModal(true)}
            title="事件状态机（Phase 1 POLICY 风控包络 + Phase 2 方程式新闻 / 金十 MCP 情报漏斗）"
            className="inline-flex h-7 items-center gap-1 rounded-md border border-amber-500/40 bg-amber-500/10 px-2 text-[11.5px] font-semibold text-amber-300 transition hover:bg-amber-500/20"
          >
            <Radar className="h-3.5 w-3.5" />
            <span>事件状态机</span>
          </button>

          <button
            type="button"
            onClick={() => setShowGovernanceModal(true)}
            title="P0 硬风控闸门与 4 把熔断 · P1 试验账本与三关晋升"
            className="inline-flex h-7 items-center gap-1 rounded-md border border-emerald-500/40 bg-emerald-500/10 px-2 text-[11.5px] font-semibold text-emerald-300 transition hover:bg-emerald-500/20"
          >
            <ShieldCheck className="h-3.5 w-3.5" />
            <span>风控与晋升</span>
          </button>

          <button
            type="button"
            onClick={() => setShowPineModal(true)}
            className="inline-flex h-7 items-center gap-1.5 rounded-md border border-accent/40 bg-accent/10 px-2 text-[11.5px] font-semibold text-accent transition hover:bg-accent/20"
          >
            <Code2 className="h-3.5 w-3.5" />
            <span>Pine ({pineScripts.filter(s => s.enabled).length})</span>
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
            onClick={() => void handleLoadEarlierHistory()}
            disabled={loadingEarlier || !hasMoreHistory || fullBars.length === 0}
            title="向更早历史翻页加载 K 线（向左拖动图表边缘也会自动触发）"
            className="inline-flex h-7 items-center gap-1 rounded-md border border-border bg-elevated px-2 text-[11px] text-secondary hover:text-foreground disabled:opacity-40"
          >
            <span>{loadingEarlier ? '加载中...' : hasMoreHistory ? `更早历史 (${fullBars.length}K)` : `已到最早 (${fullBars.length}K)`}</span>
          </button>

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

      {/* Confluence & Regime Sub-Strip + Optional Crypto 60s Active Taker Flow */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-base/80 px-3 py-1.5 text-[11px]">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1 rounded border border-sky-500/35 bg-sky-500/10 px-2 py-0.5 text-sky-300">
            <span>市场环境</span>
            <strong className="font-semibold">{structure.regime.stateLabel}</strong>
            {structure.regime.adx != null && (
              <span className="font-mono text-[10px] text-sky-200/80">ADX {structure.regime.adx.toFixed(1)}</span>
            )}
            {structure.regime.volatilityPercentile != null && (
              <span className="font-mono text-[10px] text-sky-200/80">
                波动分位 {structure.regime.volatilityPercentile}%
              </span>
            )}
          </span>

          <span className="inline-flex items-center gap-1 rounded border border-border bg-surface px-2 py-0.5 text-secondary">
            <span className="font-mono text-foreground">{structure.rvol.label}</span>
          </span>

          <span className="hidden items-center gap-1 rounded border border-border bg-surface px-2 py-0.5 text-secondary md:inline-flex">
            <span>笔中枢 {structure.strokeHubs.length}</span>
            <span className="text-border">/</span>
            <span className="text-amber-300">线段中枢 {structure.segmentHubs.length}</span>
          </span>

          {structure.breakout && (
            <span className="inline-flex items-center gap-1 rounded border border-amber-500/35 bg-amber-500/10 px-2 py-0.5 text-amber-300">
              <span>锚定突破 VWAP（{structure.breakout.direction === 'up' ? '向上突破' : '向下跌破'}）</span>
            </span>
          )}
        </div>

        {/* Crypto / Equity-Perp 60s Active Taker Flow + Separate Orderbook Wall */}
        {isCryptoFlowMarket && takerFlow && (
          <div className="flex flex-wrap items-center gap-2.5 text-[10.5px]">
            <div className="flex items-center gap-1.5">
              <Flame className="h-3.5 w-3.5 text-amber-400" />
              <span className="text-muted">60s 主动成交</span>
              <span className="font-mono font-semibold text-bull">买 {takerFlow.buy_pct.toFixed(0)}%</span>
              <div className="h-1.5 w-16 overflow-hidden rounded-full bg-danger/70">
                <div
                  className="h-full bg-bull transition-all"
                  style={{ width: `${Math.max(0, Math.min(100, takerFlow.buy_pct))}%` }}
                />
              </div>
              <span className="font-mono font-semibold text-danger">卖 {takerFlow.sell_pct.toFixed(0)}%</span>
              <span className="hidden font-mono text-secondary xl:inline">
                ({fmtUsdt(takerFlow.buy_usdt)} / {fmtUsdt(takerFlow.sell_usdt)})
              </span>
            </div>

            <span className="hidden h-3 w-px bg-border sm:inline" />

            <span className="hidden font-mono text-secondary sm:inline" title="仅统计当前价 ±0.5% 内的盘口静态挂单，不与主动吃单混淆">
              近价挂单(±0.5%): <strong className="text-bull">{fmtUsdt(takerFlow.book_bid_wall_usdt)}</strong> /{' '}
              <strong className="text-danger">{fmtUsdt(takerFlow.book_ask_wall_usdt)}</strong>
            </span>

            {typeof takerFlow.microprice_bias_bps === 'number' && typeof takerFlow.spread_bps === 'number' && (
              <span
                className="inline-flex items-center gap-1 rounded border border-border bg-surface px-1.5 py-0.5 font-mono text-[10px]"
                title="P2 盘口微观价偏移 = (Microprice - Mid) / Mid，正值偏买压、负值偏卖压；点差超过 25bps 时风控闸门将拒绝市价下单"
              >
                <span className="text-muted">微观价</span>
                <strong
                  className={
                    takerFlow.microprice_bias_bps > 0.05
                      ? 'text-bull'
                      : takerFlow.microprice_bias_bps < -0.05
                        ? 'text-danger'
                        : 'text-secondary'
                  }
                >
                  {takerFlow.microprice_bias_bps >= 0 ? '+' : ''}
                  {takerFlow.microprice_bias_bps.toFixed(2)}bps
                  {takerFlow.microprice_bias_bps > 0.05
                    ? ' 偏买'
                    : takerFlow.microprice_bias_bps < -0.05
                      ? ' 偏卖'
                      : ' 中性'}
                </strong>
                <span className="text-border">·</span>
                <span className={takerFlow.spread_guard_ok === false ? 'font-semibold text-danger' : 'text-secondary'}>
                  点差 {takerFlow.spread_bps.toFixed(2)}bps
                </span>
              </span>
            )}

            <span className="hidden font-mono text-amber-300 2xl:inline">
              大单 ≥1万:{takerFlow.tiers.t10k} · 5万:{takerFlow.tiers.t50k} · 25万:{takerFlow.tiers.t250k} · 100万:{takerFlow.tiers.t1m}
            </span>
          </div>
        )}
      </div>

      {/* Optional Multi-Timeframe Linked Strip (Lookahead-Safe in Replay Mode) */}
      {showMultiTf && (
        <LinkedTimeframesStrip
          symbol={symbol}
          market={market}
          activeInterval={interval}
          replayCutoffSec={replayCutoffSec}
          onSelectInterval={tf => setInterval(tf)}
        />
      )}

      {/* Main 3-Zone TradingView Body: Left Vertical Drawing Rail + Center Chart + Right Watchlist */}
      <div className="flex min-h-0 flex-1">
        {/* Zone 1: Left Vertical Drawing Toolbar (44px TradingView style, 16 tools grouped) */}
        <div className="flex w-11 shrink-0 flex-col items-center justify-between border-r border-border bg-surface py-1.5">
          <div className="flex min-h-0 flex-1 flex-col items-center gap-0.5 overflow-y-auto px-1">
            {DRAWING_TOOLS.map((tool, idx) => {
              const Icon = tool.icon
              const prevGroup = idx > 0 ? DRAWING_TOOLS[idx - 1].group : tool.group
              const showDivider = idx > 0 && tool.group !== prevGroup
              return (
                <div key={tool.id} className="flex flex-col items-center">
                  {showDivider && <div className="my-1 h-px w-6 bg-border/80" />}
                  <button
                    type="button"
                    title={tool.label}
                    aria-label={tool.label}
                    onClick={() => setDrawingTool(tool.id)}
                    className={cn(
                      'flex h-7 w-7 items-center justify-center rounded-md transition',
                      drawingTool === tool.id
                        ? 'bg-sky-500/20 text-sky-400 ring-1 ring-sky-400/50'
                        : 'text-secondary hover:bg-elevated hover:text-foreground',
                    )}
                  >
                    <Icon className="h-3.5 w-3.5" />
                  </button>
                </div>
              )
            })}
          </div>

          <div className="relative flex flex-col items-center gap-1 border-t border-border pt-2">
            <button
              type="button"
              onClick={() => setShowDrawingList(v => !v)}
              title={`管理画线 (${drawings.length})`}
              aria-label={`管理画线 (${drawings.length})`}
              className={cn(
                'relative flex h-8 w-8 items-center justify-center rounded-lg transition',
                showDrawingList
                  ? 'bg-accent/20 text-accent ring-1 ring-accent/50'
                  : 'text-secondary hover:bg-elevated hover:text-foreground',
              )}
            >
              <List className="h-4 w-4" />
              {drawings.length > 0 && (
                <span className="absolute -right-0.5 -top-0.5 flex h-3.5 min-w-[14px] items-center justify-center rounded-full bg-accent px-1 font-mono text-[9px] font-bold text-black">
                  {drawings.length}
                </span>
              )}
            </button>

            {showDrawingList && (
              <div className="absolute bottom-0 left-11 z-40 w-64 rounded-xl border border-border bg-surface p-2.5 shadow-2xl">
                <div className="mb-2 flex items-center justify-between border-b border-border pb-1.5">
                  <span className="text-xs font-semibold text-foreground">
                    已画对象 ({drawings.length})
                  </span>
                  <div className="flex items-center gap-1">
                    {drawings.length > 0 && (
                      <button
                        type="button"
                        onClick={() => {
                          persistDrawings([])
                          setSelectedDrawingId(null)
                        }}
                        className="rounded px-1.5 py-0.5 text-[10px] text-danger hover:bg-danger/15"
                      >
                        清空
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => setShowDrawingList(false)}
                      className="text-muted hover:text-foreground"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
                {drawings.length === 0 ? (
                  <div className="py-4 text-center text-[11px] text-muted">
                    当前周期暂无画线
                  </div>
                ) : (
                  <div className="max-h-60 space-y-1 overflow-y-auto pr-0.5">
                    {drawings.map((d, idx) => {
                      const active = d.id === selectedDrawingId
                      return (
                        <div
                          key={d.id}
                          onClick={() => setSelectedDrawingId(active ? null : d.id)}
                          className={cn(
                            'flex cursor-pointer items-center justify-between gap-2 rounded-lg border px-2 py-1.5 text-[11px] transition',
                            active
                              ? 'border-accent/60 bg-accent/15 text-foreground'
                              : 'border-border/60 bg-elevated/40 text-secondary hover:border-border hover:text-foreground',
                          )}
                        >
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center gap-1.5">
                              <span
                                className="h-2 w-2 shrink-0 rounded-full"
                                style={{ backgroundColor: d.color }}
                              />
                              <span className="truncate font-medium text-foreground">
                                #{idx + 1} {DRAWING_TOOL_META[d.tool]?.label ?? d.tool}
                              </span>
                            </div>
                            <div className="truncate pl-3.5 font-mono text-[10px] text-muted">
                              {summarizeDrawing(d)}
                            </div>
                          </div>
                          <button
                            type="button"
                            title="删除此划线"
                            aria-label={`删除 ${DRAWING_TOOL_META[d.tool]?.label ?? d.tool}`}
                            onClick={e => {
                              e.stopPropagation()
                              handleDeleteDrawing(d.id)
                            }}
                            className="flex h-6 w-6 shrink-0 items-center justify-center rounded text-danger/80 hover:bg-danger/20 hover:text-danger"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      )
                    })}
                  </div>
                )}
              </div>
            )}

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
              onClick={() => {
                persistDrawings([])
                setSelectedDrawingId(null)
              }}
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
            {klineQuery.isLoading && fullBars.length === 0 && (
              <div className="flex h-full min-h-[480px] items-center justify-center gap-2 text-xs text-secondary">
                <RefreshCw className="h-4 w-4 animate-spin text-accent" />
                <span>正在加载 {symbol} ({interval}) K 线与趋势结构...</span>
              </div>
            )}
            {klineQuery.isError && fullBars.length === 0 && (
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
            {isOfflineFallback && (
              <div className="absolute left-3 right-3 top-2 z-20 flex items-center justify-between gap-2 rounded-md border border-amber-400/40 bg-amber-950/90 px-3 py-1.5 text-[11px] text-amber-200 shadow-lg backdrop-blur-sm">
                <div className="flex items-center gap-2">
                  <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-400" />
                  <span>
                    行情刷新失败 · 已保留上次 K 线（获取于 <strong className="font-mono">{fetchedAtLabel}</strong>）· 已暂停新信号
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => void klineQuery.refetch()}
                  className="shrink-0 rounded border border-amber-400/50 bg-amber-500/20 px-2 py-0.5 font-medium text-amber-100 hover:bg-amber-500/30"
                >
                  刷新行情
                </button>
              </div>
            )}
            {fullBars.length > 0 && (
              <>
              <WorkbenchStatusBar
                refreshKey={statusBarRefreshKey}
                onOpenPositions={() => {
                  setGovInitialTab('modeA')
                  setShowGovernanceModal(true)
                }}
                onOpenEventPlans={() => {
                  setEventInitialTab('plans')
                  setShowEventModal(true)
                }}
              />
              <TrendKlineCanvas
                bars={displayBars}
                interval={interval}
                structure={structure}
                activePlan={activePlan}
                indicators={indicators}
                indicatorParams={indicatorParams}
                pineResults={pineResults}
                drawingTool={drawingTool}
                drawings={drawings}
                onAddDrawing={d => persistDrawings([...drawings, d])}
                onDeleteDrawing={handleDeleteDrawing}
                selectedDrawingId={selectedDrawingId}
                onSelectDrawing={setSelectedDrawingId}
                onFinishDrawingTool={() => setDrawingTool('pointer')}
                onNeedEarlierHistory={() => void handleLoadEarlierHistory()}
                liveTickPrice={liveTickPrice}
                strategyMarkers={studioMarkers}
              />
            {activeStudioStrategy && studioMarkers.length > 0 && (
              <div className="absolute left-3 top-2 z-20 flex items-center gap-2 rounded-lg border border-accent/40 bg-surface/95 px-2.5 py-1 text-[11px] shadow-lg backdrop-blur-sm">
                <span className="h-2 w-2 rounded-full bg-accent" />
                <span className="font-medium text-foreground">{activeStudioStrategy.name}</span>
                <span className="font-mono text-muted">{studioMarkers.length} 个 B/S 买卖点</span>
                <button
                  type="button"
                  onClick={() => {
                    setActiveStudioStrategy(null)
                    setStudioMarkers([])
                  }}
                  className="rounded px-1 text-muted hover:bg-elevated hover:text-foreground"
                >
                  清除
                </button>
              </div>
            )}
              </>
            )}
          </div>

          {/* Bottom Trade Plan Status Bar */}
          {activePlan && (
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border bg-surface px-3.5 py-2 text-[11.5px]">
              <div className="flex flex-wrap items-center gap-4">
                <span className="font-medium text-foreground">
                  {isOfflineFallback ? '已暂停新信号（断线缓存 K 线）' : activePlan.statusLabel}
                </span>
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
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={handleRecordDirection}
                  disabled={isOfflineFallback}
                  title="冻结当前入场/止损/止盈与 OHLCV 指纹，进入 12 根 K 线成绩单跟踪"
                  className={cn(
                    'inline-flex h-6 items-center gap-1 rounded border px-2.5 text-[11px] font-semibold transition disabled:opacity-40',
                    justRecordedToast
                      ? 'border-bull/50 bg-bull/20 text-bull'
                      : 'border-sky-500/40 bg-sky-500/15 text-sky-300 hover:bg-sky-500/25',
                  )}
                >
                  {justRecordedToast ? <Check className="h-3 w-3" /> : <BookmarkPlus className="h-3 w-3" />}
                  <span>{justRecordedToast ? '已记录' : '记方向'}</span>
                </button>
                <Link
                  to={`/trade?symbol=${encodeURIComponent(symbol)}`}
                  className="inline-flex h-6 items-center rounded bg-accent px-2.5 text-[11px] font-semibold text-[#03130C] hover:brightness-110"
                >
                  去下单 →
                </Link>
              </div>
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
                placeholder="搜代码或按 / 查全市场"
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

      {/* Unified Asset Search Command Palette (/) */}
      <UnifiedAssetSearchModal
        open={showAssetSearch}
        onClose={() => setShowAssetSearch(false)}
        onSelect={handleSelectUnifiedAsset}
      />

      {/* Direction Scorecard & Audit Modal */}
      <DirectionScorecardModal
        open={showScorecardModal}
        onClose={() => setShowScorecardModal(false)}
        records={evaluatedScorecards}
        onDelete={handleDeleteScorecard}
        onClearAll={handleClearScorecards}
      />

      {/* P0 Hard Risk Gate + P1 Trial Ledger & Promotion Governance Modal */}
      <StrategyStudioModal
        open={showStudioModal}
        onClose={() => setShowStudioModal(false)}
        symbol={symbol}
        market={market}
        interval={interval}
        activeStrategyId={activeStudioStrategy?.id ?? null}
        onApplyOverlay={(strat, markers) => {
          setActiveStudioStrategy(strat)
          setStudioMarkers(markers)
        }}
      />

      <EventEngineModal
        open={showEventModal}
        initialTab={eventInitialTab}
        onClose={() => {
          setShowEventModal(false)
          setStatusBarRefreshKey(k => k + 1)
        }}
        symbol={symbol}
        market={market}
        interval={interval}
        onPlotPlan={(plan) => {
          const ts = fullBars[fullBars.length - 1]?.time ?? Math.floor(Date.now() / 1000)
          const added: ChartDrawing[] = []
          const zone = plan.entry_zone
          if (Array.isArray(zone) && zone.length >= 2 && Number.isFinite(zone[0])) {
            const mid = (zone[0] + zone[1]) / 2
            added.push({
              id: `ev-entry-${Date.now()}`,
              tool: 'hline',
              points: [{ time: ts, price: mid }],
              color: '#38bdf8',
            })
          }
          if (plan.stop_price && Number.isFinite(plan.stop_price)) {
            added.push({
              id: `ev-sl-${Date.now() + 1}`,
              tool: 'hline',
              points: [{ time: ts, price: plan.stop_price }],
              color: '#f43f5e',
            })
          }
          if (plan.take_profit_price && Number.isFinite(plan.take_profit_price)) {
            added.push({
              id: `ev-tp-${Date.now() + 2}`,
              tool: 'hline',
              points: [{ time: ts, price: plan.take_profit_price }],
              color: '#10b981',
            })
          }
          if (added.length > 0) {
            persistDrawings([...drawings, ...added])
            setShowEventModal(false)
          }
        }}
      />

      <GovernanceModal
        open={showGovernanceModal}
        initialTab={govInitialTab}
        onClose={() => {
          setShowGovernanceModal(false)
          setStatusBarRefreshKey(k => k + 1)
        }}
        symbol={symbol}
        market={market}
        interval={interval}
        defaultEntry={activePlan ? (activePlan.entryLow + activePlan.entryHigh) / 2 : (liveTickPrice ?? fullBars[fullBars.length - 1]?.close ?? null)}
        defaultStop={activePlan ? activePlan.stopLoss : null}
        defaultSpreadBps={takerFlow?.spread_bps ?? null}
      />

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
