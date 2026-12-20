import { useEffect, useMemo, useRef, useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import {
  ArrowUpDown,
  Check,
  CheckCircle2,
  Copy,
  Download,
  ExternalLink,
  Play,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  TrendingUp,
  Zap,
} from 'lucide-react'
import {
  runAutoStockSelect,
  runEquityVetoCheck,
  syncAutoSelectToPaper,
  type AutoSelectResponse,
  type SelectedStockItem,
  type VetoItem,
} from '@/api/equityAuditApi'
import { cn } from '@/lib/cn'

interface AutoStockSelectorPanelProps {
  onSynced?: () => void
}

type KindFilter = 'ALL' | '股票' | '基金'
type SortKey = 'rank' | 'excess_20d_pct' | 'excess_60d_pct' | 'ann_vol_pct' | 'score' | 'weight'

interface PresetConfig {
  id: string
  label: string
  topN: number
  cashPct: number
  maxSinglePct: number
  kind: KindFilter
}

const PRESETS: PresetConfig[] = [
  { id: 'balanced', label: '稳健均衡 Top 8', topN: 8, cashPct: 15, maxSinglePct: 20, kind: 'ALL' },
  { id: 'defensive', label: '低波防守 Top 5', topN: 5, cashPct: 30, maxSinglePct: 18, kind: '股票' },
  { id: 'etf', label: '纯 ETF 轮动', topN: 6, cashPct: 10, maxSinglePct: 25, kind: '基金' },
  { id: 'alpha', label: '高动量进攻 Top 6', topN: 6, cashPct: 5, maxSinglePct: 25, kind: '股票' },
]

const ALLOC_PALETTE = [
  '#00C27A',
  '#1AD18E',
  '#38BDF8',
  '#60A5FA',
  '#A78BFA',
  '#F5A623',
  '#FB923C',
  '#2DD4BF',
  '#34D399',
  '#818CF8',
]

interface ComputedRow extends SelectedStockItem {
  color: string
  isExcluded: boolean
  liveWeightPct: number
  orderUsd: number
  orderShares: number
}

export function AutoStockSelectorPanel({ onSynced }: AutoStockSelectorPanelProps) {
  const [activePreset, setActivePreset] = useState<string>('balanced')
  const [topN, setTopN] = useState(8)
  const [kindFilter, setKindFilter] = useState<KindFilter>('ALL')
  const [cashReservePct, setCashReservePct] = useState(15)
  const [maxSingleWeightPct, setMaxSingleWeightPct] = useState(20)
  const [runSecScan, setRunSecScan] = useState(false)
  const [checkOndo, setCheckOndo] = useState(false)
  const [capitalUsd, setCapitalUsd] = useState(10000)

  const [result, setResult] = useState<AutoSelectResponse | null>(null)
  const [excludedTickers, setExcludedTickers] = useState<Set<string>>(new Set())
  const [selectedTicker, setSelectedTicker] = useState<string>('')
  const [sortKey, setSortKey] = useState<SortKey>('rank')
  const [sortAsc, setSortAsc] = useState(true)
  const [inspTab, setInspTab] = useState<'inspector' | 'quadrant'>('inspector')

  const [syncNotice, setSyncNotice] = useState<string | null>(null)
  const [actionToast, setActionToast] = useState<string | null>(null)
  const [liveAuditMap, setLiveAuditMap] = useState<Record<string, VetoItem>>({})

  const didAutoRun = useRef(false)
  const toastTimer = useRef<number | null>(null)

  const flashToast = (msg: string) => {
    setActionToast(msg)
    if (toastTimer.current) window.clearTimeout(toastTimer.current)
    toastTimer.current = window.setTimeout(() => setActionToast(null), 2600)
  }

  const selectMut = useMutation({
    mutationFn: (override?: {
      top_n?: number
      kind_filter?: KindFilter
      cash_reserve_pct?: number
      max_single_weight_pct?: number
      run_sec_scan?: boolean
      check_ondo_liquidity?: boolean
    }) =>
      runAutoStockSelect({
        top_n: override?.top_n ?? topN,
        kind_filter: override?.kind_filter ?? kindFilter,
        cash_reserve_pct: override?.cash_reserve_pct ?? cashReservePct,
        max_single_weight_pct: override?.max_single_weight_pct ?? maxSingleWeightPct,
        run_sec_scan: override?.run_sec_scan ?? runSecScan,
        check_ondo_liquidity: override?.check_ondo_liquidity ?? checkOndo,
      }),
    onSuccess: data => {
      setResult(data)
      setExcludedTickers(new Set())
      setSyncNotice(null)
      if (data.selected.length > 0) {
        setSelectedTicker(data.selected[0].ticker)
      }
    },
  })

  const syncMut = useMutation({
    mutationFn: () =>
      syncAutoSelectToPaper({
        top_n: topN,
        kind_filter: kindFilter,
        cash_reserve_pct: cashReservePct,
        max_single_weight_pct: maxSingleWeightPct,
        run_sec_scan: runSecScan,
        check_ondo_liquidity: checkOndo,
        reason: 'aura_auto_select',
      }),
    onSuccess: data => {
      setResult(data.selection)
      setExcludedTickers(new Set())
      if (data.selection.selected.length > 0) {
        setSelectedTicker(data.selection.selected[0].ticker)
      }
      const fills = data.rebalance?.fills_count ?? 0
      setSyncNotice(
        `已将 ${data.selection.selected_count} 只目标权重（权益 ${data.selection.total_equity_weight_pct}% / 现金 ${data.selection.cash_reserve_pct}%）同步到 24×7 美股模拟盘（成交 ${fills} 笔）`,
      )
      onSynced?.()
    },
  })

  const singleAuditMut = useMutation({
    mutationFn: (ticker: string) =>
      runEquityVetoCheck({
        tickers: [ticker],
        offline_only: false,
        lookback_days: 14,
        check_ondo_liquidity: checkOndo,
        notional_usdt: 1000,
      }),
    onSuccess: (data, ticker) => {
      const hit = data.items.find(i => i.ticker.toUpperCase() === ticker.toUpperCase()) ?? data.items[0]
      if (hit) {
        setLiveAuditMap(prev => ({ ...prev, [ticker.toUpperCase()]: hit }))
        flashToast(`已完成 ${ticker} 实时 SEC EDGAR 水位线审雷`)
      }
    },
  })

  // Auto-run fast offline 479-pool scan once when user opens the Aura tab
  useEffect(() => {
    if (!didAutoRun.current) {
      didAutoRun.current = true
      selectMut.mutate(undefined)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Live inverse-volatility rebalance math whenever user checks/unchecks stocks or changes capital
  const computedRows = useMemo<ComputedRow[]>(() => {
    if (!result || result.selected.length === 0) return []
    const items = result.selected
    const hasLocalExclusions = excludedTickers.size > 0
    const active = items.filter(s => !excludedTickers.has(s.ticker))

    const weightMap = new Map<string, number>()

    if (!hasLocalExclusions) {
      items.forEach(s => weightMap.set(s.ticker, s.target_weight_pct))
    } else if (active.length > 0) {
      const equityBudgetPct = Math.max(0, 100 - cashReservePct)
      const rawInv = active.map(s => (1 / Math.max(s.ann_vol_pct, 1)) * (s.weight_multiplier || 1))
      const sumInv = rawInv.reduce((a, b) => a + b, 0) || 1
      let weights = rawInv.map(v => (v / sumInv) * equityBudgetPct)

      for (let iter = 0; iter < 6; iter++) {
        let excess = 0
        const uncapped: number[] = []
        weights = weights.map((w, idx) => {
          if (w > maxSingleWeightPct) {
            excess += w - maxSingleWeightPct
            return maxSingleWeightPct
          }
          uncapped.push(idx)
          return w
        })
        if (excess <= 0.001 || uncapped.length === 0) break
        const uSum = uncapped.reduce((a, idx) => a + weights[idx], 0) || 1
        uncapped.forEach(idx => {
          weights[idx] += excess * (weights[idx] / uSum)
        })
      }
      active.forEach((s, idx) => weightMap.set(s.ticker, weights[idx]))
    }

    return items.map((s, idx) => {
      const isExcluded = excludedTickers.has(s.ticker)
      const liveWeightPct = isExcluded ? 0 : (weightMap.get(s.ticker) ?? 0)
      const orderUsd = capitalUsd * (liveWeightPct / 100)
      const orderShares = s.close > 0 ? orderUsd / s.close : 0
      return {
        ...s,
        color: ALLOC_PALETTE[idx % ALLOC_PALETTE.length],
        isExcluded,
        liveWeightPct,
        orderUsd,
        orderShares,
      }
    })
  }, [result, excludedTickers, capitalUsd, cashReservePct, maxSingleWeightPct])

  const sortedRows = useMemo(() => {
    const dir = sortAsc ? 1 : -1
    return [...computedRows].sort((a, b) => {
      const av = sortKey === 'weight' ? a.liveWeightPct : a[sortKey]
      const bv = sortKey === 'weight' ? b.liveWeightPct : b[sortKey]
      return (av - bv) * dir
    })
  }, [computedRows, sortKey, sortAsc])

  const stats = useMemo(() => {
    const active = computedRows.filter(r => !r.isExcluded)
    const totalEquityPct = active.reduce((a, r) => a + r.liveWeightPct, 0)
    const cashPct = Math.max(0, 100 - totalEquityPct)
    const totalUsd = active.reduce((a, r) => a + r.orderUsd, 0)
    const cashUsd = Math.max(0, capitalUsd - totalUsd)
    const denom = totalEquityPct || 1
    const wMom20 = active.reduce((a, r) => a + r.excess_20d_pct * r.liveWeightPct, 0) / denom
    const wMom60 = active.reduce((a, r) => a + r.excess_60d_pct * r.liveWeightPct, 0) / denom
    const wVol = active.reduce((a, r) => a + r.ann_vol_pct * r.liveWeightPct, 0) / denom
    const eqVol = active.length > 0 ? active.reduce((a, r) => a + r.ann_vol_pct, 0) / active.length : 0
    return {
      activeCount: active.length,
      totalCount: computedRows.length,
      totalEquityPct,
      cashPct,
      totalUsd,
      cashUsd,
      wMom20,
      wMom60,
      wVol,
      volSave: Math.max(0, eqVol - wVol),
    }
  }, [computedRows, capitalUsd])

  const currentItem = useMemo(
    () => computedRows.find(r => r.ticker === selectedTicker) ?? computedRows[0] ?? null,
    [computedRows, selectedTicker],
  )

  const currentLiveAudit = currentItem ? liveAuditMap[currentItem.ticker.toUpperCase()] : undefined

  const handleApplyPreset = (preset: PresetConfig) => {
    setActivePreset(preset.id)
    setTopN(preset.topN)
    setCashReservePct(preset.cashPct)
    setMaxSingleWeightPct(preset.maxSinglePct)
    setKindFilter(preset.kind)
    selectMut.mutate({
      top_n: preset.topN,
      kind_filter: preset.kind,
      cash_reserve_pct: preset.cashPct,
      max_single_weight_pct: preset.maxSinglePct,
    })
  }

  const handleToggleSort = (key: SortKey) => {
    if (sortKey === key) setSortAsc(v => !v)
    else {
      setSortKey(key)
      setSortAsc(key === 'rank' || key === 'ann_vol_pct')
    }
  }

  const handleToggleExclude = (ticker: string) => {
    setExcludedTickers(prev => {
      const next = new Set(prev)
      if (next.has(ticker)) {
        next.delete(ticker)
      } else {
        const remaining = computedRows.length - next.size
        if (remaining <= 1) {
          flashToast('至少保留 1 只入选标的')
          return prev
        }
        next.add(ticker)
      }
      return next
    })
  }

  const handleCopyPlan = () => {
    const active = computedRows.filter(r => !r.isExcluded)
    if (active.length === 0) return
    const header = '标的\t收盘价\t目标权重%\t计划金额(USD)\t计划股数\tSEC闸门'
    const lines = active.map(
      r =>
        `${r.ticker}\t$${r.close.toFixed(2)}\t${r.liveWeightPct.toFixed(2)}%\t$${r.orderUsd.toFixed(2)}\t${r.orderShares.toFixed(2)}\t${r.sec_decision}`,
    )
    navigator.clipboard?.writeText([header, ...lines].join('\n')).catch(() => {})
    flashToast(`已复制 ${active.length} 只标的精确调仓指令到剪贴板`)
  }

  const handleExportCsv = () => {
    const active = computedRows.filter(r => !r.isExcluded)
    if (active.length === 0) return
    const rows = [
      ['Rank', 'Ticker', 'Name', 'Kind', 'Benchmark', 'Close', 'Excess20d%', 'Excess60d%', 'AnnVol%', 'Score', 'SEC', 'Weight%', 'OrderUSD', 'Shares'],
      ...active.map(r => [
        r.rank,
        r.ticker,
        `"${(r.name || '').replace(/"/g, '""')}"`,
        r.kind,
        r.benchmark,
        r.close.toFixed(2),
        r.excess_20d_pct.toFixed(2),
        r.excess_60d_pct.toFixed(2),
        r.ann_vol_pct.toFixed(2),
        r.score.toFixed(2),
        r.sec_decision,
        r.liveWeightPct.toFixed(2),
        r.orderUsd.toFixed(2),
        r.orderShares.toFixed(4),
      ]),
    ]
    const csv = '\uFEFF' + rows.map(r => r.join(',')).join('\n')
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `aura_rebalance_${result?.as_of_day ?? 'latest'}.csv`
    a.click()
    URL.revokeObjectURL(url)
    flashToast(`已导出 aura_rebalance_${result?.as_of_day ?? 'latest'}.csv`)
  }

  // Dynamic scatter bounds
  const scatterModel = useMemo(() => {
    if (computedRows.length === 0) return null
    const vols = computedRows.map(r => r.ann_vol_pct)
    const scores = computedRows.map(r => r.score)
    const xMin = Math.max(0, Math.floor(Math.min(...vols) / 5) * 5 - 5)
    const xMax = Math.ceil(Math.max(...vols, 30) / 5) * 5 + 5
    const yMin = Math.floor(Math.min(...scores) / 10) * 10 - 10
    const yMax = Math.ceil(Math.max(...scores) / 10) * 10 + 12
    const xTicks = [0, 0.25, 0.5, 0.75, 1].map(t => Math.round(xMin + (xMax - xMin) * t))
    const yTicks = [0, 0.33, 0.66, 1].map(t => Math.round(yMin + (yMax - yMin) * t))
    return { xMin, xMax, yMin, yMax, xTicks, yTicks }
  }, [computedRows])

  const busy = selectMut.isPending || syncMut.isPending
  const errMsg =
    (selectMut.error as Error | null)?.message ||
    (syncMut.error as Error | null)?.message ||
    null

  return (
    <div className="space-y-3.5">
      {/* 1. Command Bar */}
      <div className="rounded-xl border border-border bg-surface p-3.5 shadow-[inset_0_1px_0_rgba(255,255,255,0.05)] space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2.5">
          {/* Strategy Presets */}
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="mr-1 inline-flex items-center gap-1 text-[11px] font-medium uppercase tracking-wider text-muted">
              <Zap className="h-3.5 w-3.5 text-accent" />
              实盘预设
            </span>
            {PRESETS.map(p => (
              <button
                key={p.id}
                type="button"
                disabled={busy}
                onClick={() => handleApplyPreset(p)}
                className={cn(
                  'rounded-lg border px-2.5 py-1.5 text-xs font-medium transition',
                  activePreset === p.id
                    ? 'border-accent/40 bg-accent/15 text-accent font-semibold'
                    : 'border-border bg-elevated/60 text-secondary hover:border-border hover:bg-elevated hover:text-foreground',
                )}
              >
                {p.label}
              </button>
            ))}
          </div>

          {/* Capital Box + Primary CTAs */}
          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-border bg-base px-2.5">
              <span className="text-[11px] text-muted">投入资金</span>
              <span className="font-mono text-xs font-semibold text-accent">$</span>
              <input
                type="number"
                min={100}
                step={500}
                value={capitalUsd}
                onChange={e => setCapitalUsd(Math.max(100, Number(e.target.value) || 10000))}
                className="w-20 bg-transparent text-right font-mono text-xs font-semibold text-foreground outline-none"
              />
              {[10000, 50000, 100000].map(cap => (
                <button
                  key={cap}
                  type="button"
                  onClick={() => setCapitalUsd(cap)}
                  className={cn(
                    'rounded px-1.5 py-0.5 font-mono text-[10px] transition',
                    capitalUsd === cap
                      ? 'bg-accent/20 text-accent font-semibold'
                      : 'bg-elevated text-muted hover:text-foreground',
                  )}
                >
                  {cap / 10000}万
                </button>
              ))}
            </div>

            <button
              type="button"
              disabled={busy}
              onClick={() => selectMut.mutate(undefined)}
              className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-accent px-3.5 text-xs font-semibold text-[#03130C] shadow-sm transition hover:brightness-110 disabled:opacity-50"
            >
              {selectMut.isPending ? (
                <RefreshCw className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Play className="h-3.5 w-3.5 fill-current" />
              )}
              <span>一键执行选股</span>
            </button>

            <button
              type="button"
              disabled={busy}
              onClick={() => syncMut.mutate()}
              className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-accent/40 bg-accent/10 px-3 text-xs font-semibold text-accent transition hover:bg-accent/20 disabled:opacity-50"
            >
              {syncMut.isPending ? (
                <RefreshCw className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <TrendingUp className="h-3.5 w-3.5" />
              )}
              <span>同步 24×7 模拟盘</span>
            </button>
          </div>
        </div>

        {/* Precision Parameter Rail */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border/70 pt-2.5 text-xs">
          <div className="flex flex-wrap items-center gap-4">
            {/* Top N Stepper */}
            <div className="flex items-center gap-2 text-secondary">
              <span>选股数</span>
              <div className="inline-flex items-center overflow-hidden rounded-md border border-border bg-base">
                <button
                  type="button"
                  onClick={() => {
                    setActivePreset('custom')
                    setTopN(v => Math.max(1, v - 1))
                  }}
                  className="flex h-6 w-6 items-center justify-center text-secondary hover:bg-elevated hover:text-foreground"
                >
                  −
                </button>
                <span className="min-w-[32px] text-center font-mono font-semibold text-foreground">{topN}</span>
                <button
                  type="button"
                  onClick={() => {
                    setActivePreset('custom')
                    setTopN(v => Math.min(20, v + 1))
                  }}
                  className="flex h-6 w-6 items-center justify-center text-secondary hover:bg-elevated hover:text-foreground"
                >
                  +
                </button>
              </div>
            </div>

            {/* Cash Reserve Stepper */}
            <div className="flex items-center gap-2 text-secondary">
              <span>现金保留</span>
              <div className="inline-flex items-center overflow-hidden rounded-md border border-border bg-base">
                <button
                  type="button"
                  onClick={() => {
                    setActivePreset('custom')
                    setCashReservePct(v => Math.max(0, v - 5))
                  }}
                  className="flex h-6 w-6 items-center justify-center text-secondary hover:bg-elevated hover:text-foreground"
                >
                  −
                </button>
                <span className="min-w-[40px] text-center font-mono font-semibold text-foreground">
                  {cashReservePct}%
                </span>
                <button
                  type="button"
                  onClick={() => {
                    setActivePreset('custom')
                    setCashReservePct(v => Math.min(80, v + 5))
                  }}
                  className="flex h-6 w-6 items-center justify-center text-secondary hover:bg-elevated hover:text-foreground"
                >
                  +
                </button>
              </div>
            </div>

            {/* Max Single Weight Stepper */}
            <div className="flex items-center gap-2 text-secondary">
              <span>单仓上限</span>
              <div className="inline-flex items-center overflow-hidden rounded-md border border-border bg-base">
                <button
                  type="button"
                  onClick={() => {
                    setActivePreset('custom')
                    setMaxSingleWeightPct(v => Math.max(5, v - 5))
                  }}
                  className="flex h-6 w-6 items-center justify-center text-secondary hover:bg-elevated hover:text-foreground"
                >
                  −
                </button>
                <span className="min-w-[40px] text-center font-mono font-semibold text-foreground">
                  {maxSingleWeightPct}%
                </span>
                <button
                  type="button"
                  onClick={() => {
                    setActivePreset('custom')
                    setMaxSingleWeightPct(v => Math.min(50, v + 5))
                  }}
                  className="flex h-6 w-6 items-center justify-center text-secondary hover:bg-elevated hover:text-foreground"
                >
                  +
                </button>
              </div>
            </div>

            {/* Kind Segmented Control */}
            <div className="flex items-center gap-2 text-secondary">
              <span>池范围</span>
              <div className="inline-flex rounded-md border border-border bg-base p-0.5">
                {(
                  [
                    ['ALL', '全部'],
                    ['股票', '正股'],
                    ['基金', 'ETF'],
                  ] as Array<[KindFilter, string]>
                ).map(([val, lbl]) => (
                  <button
                    key={val}
                    type="button"
                    onClick={() => {
                      setActivePreset('custom')
                      setKindFilter(val)
                    }}
                    className={cn(
                      'rounded px-2 py-0.5 text-[11px] transition',
                      kindFilter === val
                        ? 'bg-elevated font-semibold text-foreground'
                        : 'text-muted hover:text-foreground',
                    )}
                  >
                    {lbl}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* Toggle Chips */}
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setRunSecScan(v => !v)}
              className={cn(
                'inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-[11px] transition',
                runSecScan
                  ? 'border-accent/40 bg-accent/15 text-accent font-medium'
                  : 'border-border bg-base text-muted hover:text-foreground',
              )}
            >
              <span className={cn('h-1.5 w-1.5 rounded-full', runSecScan ? 'bg-accent' : 'bg-muted')} />
              <span>联网扫 SEC 排雷</span>
            </button>
            <button
              type="button"
              onClick={() => setCheckOndo(v => !v)}
              className={cn(
                'inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-[11px] transition',
                checkOndo
                  ? 'border-accent/40 bg-accent/15 text-accent font-medium'
                  : 'border-border bg-base text-muted hover:text-foreground',
              )}
            >
              <span className={cn('h-1.5 w-1.5 rounded-full', checkOndo ? 'bg-accent' : 'bg-muted')} />
              <span>Ondo 24×7 滑点</span>
            </button>
            {result && (
              <span className="font-mono text-[11px] text-muted">
                基线 {result.as_of_day}
              </span>
            )}
          </div>
        </div>
      </div>

      {/* Notices */}
      {errMsg && (
        <div className="rounded-lg border border-danger/40 bg-danger/10 px-3.5 py-2.5 text-xs text-danger">
          自动选股异常: {errMsg}
        </div>
      )}

      {syncNotice && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-accent/40 bg-accent/10 px-3.5 py-2.5 text-xs text-accent">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{syncNotice}</span>
          <Link to="/paper" className="ml-auto shrink-0 font-semibold underline hover:opacity-80">
            查看 24×7 模拟盘 →
          </Link>
        </div>
      )}

      {actionToast && (
        <div className="flex items-center gap-2 rounded-lg border border-accent/35 bg-elevated px-3.5 py-2 text-xs text-foreground">
          <Check className="h-3.5 w-3.5 text-accent" />
          <span>{actionToast}</span>
        </div>
      )}

      {/* Loading skeleton when first loading */}
      {!result && selectMut.isPending && (
        <div className="flex items-center justify-center gap-2 rounded-xl border border-border bg-surface py-16 text-xs text-secondary">
          <RefreshCw className="h-4 w-4 animate-spin text-accent" />
          <span>正在扫描 479 美股全池并计算反波动率配权...</span>
        </div>
      )}

      {result && (
        <>
          {/* 2. Telemetry KPI Strip + Interactive Allocation Ribbon */}
          <div className="rounded-xl border border-border bg-surface p-3.5 shadow-[inset_0_1px_0_rgba(255,255,255,0.05)] space-y-3">
            <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
              <div className="rounded-lg border border-border/80 bg-elevated/40 px-3 py-2.5">
                <div className="flex items-center justify-between text-[11px] text-muted">
                  <span>四阶筛选漏斗</span>
                  <span className="font-mono text-accent">
                    {result.scanned_count}/{result.universe_total}
                  </span>
                </div>
                <div className="mt-1 font-mono text-base font-bold text-foreground">
                  {result.universe_total} → {result.qualified_count} → {stats.activeCount}
                </div>
                <div className="mt-0.5 text-[11px] text-secondary">
                  SEC 排雷自动否决 <span className="font-mono font-semibold text-danger">{result.vetoed_count}</span> 只
                </div>
              </div>

              <div className="rounded-lg border border-border/80 bg-elevated/40 px-3 py-2.5">
                <div className="flex items-center justify-between text-[11px] text-muted">
                  <span>组合加权超额动量</span>
                  <span className="font-mono">vs SPY/QQQ</span>
                </div>
                <div className="mt-1 font-mono text-base font-bold text-bull">
                  {stats.wMom20 >= 0 ? '+' : ''}
                  {stats.wMom20.toFixed(2)}% / {stats.wMom60 >= 0 ? '+' : ''}
                  {stats.wMom60.toFixed(1)}%
                </div>
                <div className="mt-0.5 text-[11px] text-secondary">20日 / 60日加权超额收益</div>
              </div>

              <div className="rounded-lg border border-border/80 bg-elevated/40 px-3 py-2.5">
                <div className="flex items-center justify-between text-[11px] text-muted">
                  <span>反波动率加权波动</span>
                  <span className="font-mono text-accent">低波优配</span>
                </div>
                <div className="mt-1 font-mono text-base font-bold text-foreground">
                  {stats.wVol.toFixed(1)}%
                </div>
                <div className="mt-0.5 text-[11px] text-secondary">
                  较等权组合降低 <span className="font-mono text-accent">{stats.volSave.toFixed(1)}%</span> 年化波动
                </div>
              </div>

              <div className="rounded-lg border border-border/80 bg-elevated/40 px-3 py-2.5">
                <div className="flex items-center justify-between text-[11px] text-muted">
                  <span>本次资金部署</span>
                  <span className="font-mono">
                    {stats.totalEquityPct.toFixed(1)}% / {stats.cashPct.toFixed(1)}%
                  </span>
                </div>
                <div className="mt-1 font-mono text-base font-bold text-foreground">
                  ${Math.round(stats.totalUsd).toLocaleString()}
                </div>
                <div className="mt-0.5 text-[11px] text-secondary">
                  现金保留 <span className="font-mono">${Math.round(stats.cashUsd).toLocaleString()}</span> · 上限 {maxSingleWeightPct}%
                </div>
              </div>
            </div>

            {/* Interactive Allocation Ribbon */}
            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-secondary">
                <span>
                  组合配权色带
                  <span className="ml-1.5 text-muted">（点击色块定位标的；取消下方勾选实时重算权重与股数）</span>
                </span>
                <span className="font-mono">
                  已激活 {stats.activeCount}/{stats.totalCount} 只 · 权益 {stats.totalEquityPct.toFixed(1)}% + 现金 {stats.cashPct.toFixed(1)}%
                </span>
              </div>
              <div className="flex h-6 w-full gap-0.5 overflow-hidden rounded-md border border-border bg-base p-0.5">
                {computedRows
                  .filter(r => !r.isExcluded)
                  .map(r => (
                    <button
                      key={r.ticker}
                      type="button"
                      onClick={() => setSelectedTicker(r.ticker)}
                      title={`${r.ticker} · 目标权重 ${r.liveWeightPct.toFixed(2)}% ($${Math.round(r.orderUsd).toLocaleString()})`}
                      style={{ width: `${r.liveWeightPct}%`, backgroundColor: r.color }}
                      className={cn(
                        'flex h-full items-center justify-center overflow-hidden rounded-[3px] font-mono text-[10px] font-bold text-[#03130C] transition hover:brightness-110',
                        currentItem?.ticker === r.ticker && 'ring-1 ring-white',
                      )}
                    >
                      {r.liveWeightPct >= 7 ? r.ticker : ''}
                    </button>
                  ))}
                {stats.cashPct > 0.5 && (
                  <div
                    style={{ width: `${stats.cashPct}%` }}
                    title={`现金保留 ${stats.cashPct.toFixed(1)}%`}
                    className="flex h-full items-center justify-center overflow-hidden rounded-[3px] bg-elevated font-mono text-[10px] text-secondary"
                  >
                    {stats.cashPct >= 8 ? `现金 ${stats.cashPct.toFixed(0)}%` : ''}
                  </div>
                )}
              </div>
            </div>
          </div>

          {/* 3. Main Split Workspace */}
          <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-[minmax(0,1.55fr)_minmax(340px,0.95fr)] items-start">
            {/* Left: Interactive Rebalance Matrix */}
            <div className="overflow-hidden rounded-xl border border-border bg-surface shadow-[inset_0_1px_0_rgba(255,255,255,0.05)]">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-2.5">
                <div className="flex items-center gap-2">
                  <span className="text-xs font-semibold text-foreground">实操调仓指令矩阵</span>
                  {excludedTickers.size > 0 && (
                    <span className="rounded bg-amber-500/15 px-1.5 py-0.5 font-mono text-[10px] text-amber-400">
                      已本地剔除 {excludedTickers.size} 只 · 权重已实时重算
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-1.5">
                  {excludedTickers.size > 0 && (
                    <button
                      type="button"
                      onClick={() => setExcludedTickers(new Set())}
                      className="inline-flex h-7 items-center gap-1 rounded-md border border-border bg-elevated px-2 text-[11px] text-secondary hover:text-foreground"
                    >
                      <RotateCcw className="h-3 w-3" />
                      <span>恢复全选</span>
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={handleCopyPlan}
                    className="inline-flex h-7 items-center gap-1 rounded-md border border-border bg-elevated px-2 text-[11px] text-secondary hover:text-foreground"
                  >
                    <Copy className="h-3 w-3" />
                    <span>复制清单</span>
                  </button>
                  <button
                    type="button"
                    onClick={handleExportCsv}
                    className="inline-flex h-7 items-center gap-1 rounded-md border border-border bg-elevated px-2 text-[11px] text-secondary hover:text-foreground"
                  >
                    <Download className="h-3 w-3" />
                    <span>导出 CSV</span>
                  </button>
                </div>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-border bg-elevated/40 text-[11px] text-muted">
                    <tr>
                      <th className="w-9 px-2.5 py-2 text-center">选</th>
                      <th className="px-2 py-2">#</th>
                      <th className="px-2.5 py-2">标的</th>
                      <th className="px-2.5 py-2 text-right">收盘价</th>
                      <th
                        onClick={() => handleToggleSort('excess_20d_pct')}
                        className="cursor-pointer px-2.5 py-2 text-right hover:text-foreground"
                      >
                        <span className="inline-flex items-center gap-0.5">
                          20日超额 <ArrowUpDown className="h-2.5 w-2.5 opacity-60" />
                        </span>
                      </th>
                      <th
                        onClick={() => handleToggleSort('excess_60d_pct')}
                        className="cursor-pointer px-2.5 py-2 text-right hover:text-foreground"
                      >
                        <span className="inline-flex items-center gap-0.5">
                          60日超额 <ArrowUpDown className="h-2.5 w-2.5 opacity-60" />
                        </span>
                      </th>
                      <th
                        onClick={() => handleToggleSort('ann_vol_pct')}
                        className="cursor-pointer px-2.5 py-2 text-right hover:text-foreground"
                      >
                        <span className="inline-flex items-center gap-0.5">
                          年化波动 <ArrowUpDown className="h-2.5 w-2.5 opacity-60" />
                        </span>
                      </th>
                      <th
                        onClick={() => handleToggleSort('score')}
                        className="cursor-pointer px-2.5 py-2 text-right hover:text-foreground"
                      >
                        <span className="inline-flex items-center gap-0.5">
                          综合分 <ArrowUpDown className="h-2.5 w-2.5 opacity-60" />
                        </span>
                      </th>
                      <th className="px-2.5 py-2">SEC闸门</th>
                      <th
                        onClick={() => handleToggleSort('weight')}
                        className="cursor-pointer px-2.5 py-2 text-right hover:text-foreground"
                      >
                        <span className="inline-flex items-center gap-0.5">
                          目标权重 <ArrowUpDown className="h-2.5 w-2.5 opacity-60" />
                        </span>
                      </th>
                      <th className="px-2.5 py-2 text-right">计划买入 (金额/股)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/50">
                    {sortedRows.map(item => {
                      const isSel = currentItem?.ticker === item.ticker
                      return (
                        <tr
                          key={item.ticker}
                          onClick={() => setSelectedTicker(item.ticker)}
                          className={cn(
                            'cursor-pointer transition hover:bg-elevated/50',
                            isSel && 'bg-accent/[0.07]',
                            item.isExcluded && 'opacity-45',
                          )}
                        >
                          <td
                            className={cn(
                              'px-2.5 py-2 text-center',
                              isSel && 'shadow-[inset_3px_0_0_hsl(var(--accent))]',
                            )}
                            onClick={e => {
                              e.stopPropagation()
                              handleToggleExclude(item.ticker)
                            }}
                          >
                            <span
                              className={cn(
                                'inline-flex h-4 w-4 items-center justify-center rounded border transition',
                                !item.isExcluded
                                  ? 'border-accent bg-accent text-[#03130C]'
                                  : 'border-border bg-base',
                              )}
                            >
                              {!item.isExcluded && <Check className="h-3 w-3 stroke-[3]" />}
                            </span>
                          </td>
                          <td className="px-2 py-2 font-mono text-muted">{item.rank}</td>
                          <td className="px-2.5 py-2">
                            <div className="flex items-center gap-2">
                              <span
                                className="h-2 w-2 shrink-0 rounded-[2px]"
                                style={{ backgroundColor: item.color }}
                              />
                              <div>
                                <div className="font-mono font-bold text-foreground">{item.ticker}</div>
                                <div className="max-w-[96px] truncate text-[10px] text-muted">
                                  {item.name || item.kind}
                                </div>
                              </div>
                            </div>
                          </td>
                          <td className="px-2.5 py-2 text-right font-mono">${item.close.toFixed(2)}</td>
                          <td
                            className={cn(
                              'px-2.5 py-2 text-right font-mono',
                              item.excess_20d_pct >= 0 ? 'text-bull' : 'text-danger',
                            )}
                          >
                            {item.excess_20d_pct >= 0 ? '+' : ''}
                            {item.excess_20d_pct.toFixed(2)}%
                          </td>
                          <td
                            className={cn(
                              'px-2.5 py-2 text-right font-mono',
                              item.excess_60d_pct >= 0 ? 'text-bull' : 'text-danger',
                            )}
                          >
                            {item.excess_60d_pct >= 0 ? '+' : ''}
                            {item.excess_60d_pct.toFixed(2)}%
                          </td>
                          <td
                            className={cn(
                              'px-2.5 py-2 text-right font-mono',
                              item.ann_vol_pct > 26 ? 'text-amber-400' : 'text-secondary',
                            )}
                          >
                            {item.ann_vol_pct.toFixed(1)}%
                          </td>
                          <td className="px-2.5 py-2 text-right font-mono font-semibold text-foreground">
                            {item.score.toFixed(1)}
                          </td>
                          <td className="px-2.5 py-2">
                            <span
                              className={cn(
                                'inline-flex items-center rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold',
                                item.sec_decision === 'PASS'
                                  ? 'border-bull/35 bg-bull/10 text-bull'
                                  : item.sec_decision === 'DOWNGRADE'
                                    ? 'border-amber-500/35 bg-amber-500/10 text-amber-400'
                                    : 'border-danger/35 bg-danger/10 text-danger',
                              )}
                            >
                              {item.sec_decision}
                              {item.weight_multiplier !== 1 ? ` ${item.weight_multiplier}x` : ''}
                            </span>
                          </td>
                          <td className="px-2.5 py-2 text-right">
                            <div className="flex flex-col items-end gap-1">
                              <span
                                className={cn(
                                  'font-mono font-semibold',
                                  item.isExcluded ? 'text-muted' : 'text-accent',
                                )}
                              >
                                {item.liveWeightPct.toFixed(2)}%
                              </span>
                              <div className="h-1 w-14 overflow-hidden rounded-full bg-elevated">
                                <div
                                  className="h-full rounded-full transition-all"
                                  style={{
                                    width: `${Math.min(100, (item.liveWeightPct / Math.max(maxSingleWeightPct, 1)) * 100)}%`,
                                    backgroundColor: item.color,
                                  }}
                                />
                              </div>
                            </div>
                          </td>
                          <td className="px-2.5 py-2 text-right">
                            <div className="font-mono font-semibold text-foreground">
                              ${Math.round(item.orderUsd).toLocaleString()}
                            </div>
                            <div className="font-mono text-[10px] text-muted">
                              {item.orderShares.toFixed(2)} 股
                            </div>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>

              {/* Vetoed Callout */}
              {result.vetoed.length > 0 && (
                <div className="mx-3.5 my-2.5 rounded-lg border border-danger/35 bg-danger/10 p-2.5 text-[11px] text-danger">
                  <div className="mb-1 flex items-center gap-1.5 font-semibold">
                    <ShieldAlert className="h-3.5 w-3.5" />
                    <span>已被 SEC / 流动性闸门自动拦截 ({result.vetoed.length})</span>
                  </div>
                  <div className="space-y-0.5 text-danger/90">
                    {result.vetoed.map(v => (
                      <div key={v.ticker}>
                        <span className="font-mono font-semibold">{v.ticker}</span>（得分 {v.score.toFixed(1)}）: {v.reasons.join('；')}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border bg-elevated/20 px-4 py-2 text-[11px] text-secondary">
                <span className="font-mono">
                  合计买入: ${stats.totalUsd.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ({stats.activeCount} 只) · 现金留存: ${stats.cashUsd.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                </span>
                <span className="text-muted">点击任意行查看右侧个股审雷卡与象限图</span>
              </div>
            </div>

            {/* Right: Dual-Tab Linked Inspector */}
            <div className="overflow-hidden rounded-xl border border-border bg-surface shadow-[inset_0_1px_0_rgba(255,255,255,0.05)]">
              <div className="flex items-center justify-between border-b border-border px-4 py-2.5">
                <span className="text-xs font-semibold text-foreground">联动诊断舱</span>
                <div className="inline-flex rounded-md border border-border bg-base p-0.5">
                  <button
                    type="button"
                    onClick={() => setInspTab('inspector')}
                    className={cn(
                      'rounded px-2.5 py-1 text-[11px] font-medium transition',
                      inspTab === 'inspector'
                        ? 'bg-elevated text-foreground font-semibold'
                        : 'text-muted hover:text-foreground',
                    )}
                  >
                    个股审雷卡
                  </button>
                  <button
                    type="button"
                    onClick={() => setInspTab('quadrant')}
                    className={cn(
                      'rounded px-2.5 py-1 text-[11px] font-medium transition',
                      inspTab === 'quadrant'
                        ? 'bg-elevated text-foreground font-semibold'
                        : 'text-muted hover:text-foreground',
                    )}
                  >
                    风险-收益象限
                  </button>
                </div>
              </div>

              {inspTab === 'inspector' && currentItem && (
                <div className="space-y-3.5 p-4">
                  {/* Hero */}
                  <div className="flex items-start justify-between gap-2 border-b border-border/70 pb-3">
                    <div>
                      <div className="flex items-center gap-2">
                        <span
                          className="h-2.5 w-2.5 rounded-[3px]"
                          style={{ backgroundColor: currentItem.color }}
                        />
                        <span className="font-mono text-lg font-bold text-foreground">
                          {currentItem.ticker}
                        </span>
                        <span
                          className={cn(
                            'rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold',
                            currentItem.sec_decision === 'PASS'
                              ? 'border-bull/35 bg-bull/10 text-bull'
                              : 'border-amber-500/35 bg-amber-500/10 text-amber-400',
                          )}
                        >
                          {currentItem.sec_decision} · {currentItem.weight_multiplier}x
                        </span>
                      </div>
                      <div className="mt-0.5 text-[11px] text-secondary">
                        {currentItem.name || currentItem.kind} · 基准 {currentItem.benchmark} · 排名 #{currentItem.rank}
                      </div>
                    </div>
                    <div className="text-right">
                      <div className="font-mono text-base font-bold text-foreground">
                        ${currentItem.close.toFixed(2)}
                      </div>
                      <div
                        className={cn(
                          'font-mono text-[11px]',
                          currentItem.excess_20d_pct >= 0 ? 'text-bull' : 'text-danger',
                        )}
                      >
                        20日 {currentItem.excess_20d_pct >= 0 ? '+' : ''}
                        {currentItem.excess_20d_pct.toFixed(2)}%
                      </div>
                    </div>
                  </div>

                  {/* Factor Bars */}
                  <div className="space-y-2.5 text-[11px]">
                    <div className="space-y-1">
                      <div className="flex justify-between">
                        <span className="text-secondary">综合动量得分</span>
                        <span className="font-mono font-semibold text-foreground">
                          {currentItem.score.toFixed(1)}
                        </span>
                      </div>
                      <div className="h-1.5 w-full overflow-hidden rounded-full bg-elevated">
                        <div
                          className="h-full rounded-full bg-accent"
                          style={{ width: `${Math.min(100, Math.max(8, (currentItem.score / 120) * 100))}%` }}
                        />
                      </div>
                    </div>

                    <div className="space-y-1">
                      <div className="flex justify-between">
                        <span className="text-secondary">60日超额收益</span>
                        <span
                          className={cn(
                            'font-mono font-semibold',
                            currentItem.excess_60d_pct >= 0 ? 'text-bull' : 'text-danger',
                          )}
                        >
                          {currentItem.excess_60d_pct >= 0 ? '+' : ''}
                          {currentItem.excess_60d_pct.toFixed(2)}%
                        </span>
                      </div>
                      <div className="h-1.5 w-full overflow-hidden rounded-full bg-elevated">
                        <div
                          className="h-full rounded-full bg-sky-400"
                          style={{ width: `${Math.min(100, Math.max(8, (Math.abs(currentItem.excess_60d_pct) / 45) * 100))}%` }}
                        />
                      </div>
                    </div>

                    <div className="space-y-1">
                      <div className="flex justify-between">
                        <span className="text-secondary">年化波动率（越低配权越高）</span>
                        <span
                          className={cn(
                            'font-mono font-semibold',
                            currentItem.ann_vol_pct > 26 ? 'text-amber-400' : 'text-foreground',
                          )}
                        >
                          {currentItem.ann_vol_pct.toFixed(1)}%
                        </span>
                      </div>
                      <div className="h-1.5 w-full overflow-hidden rounded-full bg-elevated">
                        <div
                          className={cn(
                            'h-full rounded-full',
                            currentItem.ann_vol_pct > 26 ? 'bg-amber-400' : 'bg-secondary',
                          )}
                          style={{ width: `${Math.min(100, Math.max(8, (currentItem.ann_vol_pct / 45) * 100))}%` }}
                        />
                      </div>
                    </div>
                  </div>

                  {/* SEC & Order Summary Card */}
                  <div className="rounded-lg border border-border/80 bg-elevated/35 p-3 space-y-2 text-[11px]">
                    <div className="flex items-center justify-between font-semibold text-foreground">
                      <span className="inline-flex items-center gap-1.5">
                        <ShieldCheck className="h-3.5 w-3.5 text-accent" />
                        <span>SEC 排雷与计划仓位</span>
                      </span>
                      <span className="font-mono text-accent">
                        {currentItem.liveWeightPct.toFixed(2)}%
                      </span>
                    </div>
                    <div className="flex justify-between border-t border-border/50 pt-1.5 text-secondary">
                      <span>计划买入</span>
                      <span className="font-mono font-semibold text-foreground">
                        ${Math.round(currentItem.orderUsd).toLocaleString()} / {currentItem.orderShares.toFixed(2)} 股
                      </span>
                    </div>
                    <div className="space-y-1 border-t border-border/50 pt-1.5 text-secondary">
                      {(currentLiveAudit?.reasons ?? currentItem.reasons).map((reason, idx) => (
                        <div key={idx} className="leading-relaxed">
                          · {reason}
                        </div>
                      ))}
                    </div>

                    {currentLiveAudit?.liquidity && (
                      <div className="flex justify-between border-t border-border/50 pt-1.5 text-secondary">
                        <span>Ondo 24×7 往返滑点</span>
                        <span className="font-mono text-foreground">
                          {currentLiveAudit.liquidity.roundtrip_cost_bps != null
                            ? `${currentLiveAudit.liquidity.roundtrip_cost_bps} bps`
                            : '无路由'}{' '}
                          ({currentLiveAudit.liquidity.status})
                        </span>
                      </div>
                    )}

                    {currentLiveAudit && currentLiveAudit.sec_alerts.length > 0 && (
                      <div className="space-y-1 border-t border-border/50 pt-1.5">
                        <div className="text-[10px] font-semibold uppercase tracking-wide text-muted">
                          近 14 日 SEC 披露 ({currentLiveAudit.sec_alerts.length})
                        </div>
                        {currentLiveAudit.sec_alerts.slice(0, 3).map(a => (
                          <div key={a.accession_number} className="flex items-center justify-between gap-2">
                            <span className="truncate text-foreground">
                              <strong className="font-mono text-accent">{a.form}</strong> {a.reason}
                            </span>
                            <a
                              href={a.source_url}
                              target="_blank"
                              rel="noreferrer"
                              className="inline-flex shrink-0 items-center gap-0.5 font-mono text-[10px] text-accent hover:underline"
                            >
                              <span>{a.acceptance_datetime.slice(0, 10)}</span>
                              <ExternalLink className="h-2.5 w-2.5" />
                            </a>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Direct Actions */}
                  <div className="grid grid-cols-2 gap-2">
                    <Link
                      to={`/trade?symbol=${encodeURIComponent(currentItem.ticker)}`}
                      className="inline-flex h-9 items-center justify-center rounded-lg bg-accent px-3 text-xs font-semibold text-[#03130C] transition hover:brightness-110"
                    >
                      前往交易下单
                    </Link>
                    <button
                      type="button"
                      disabled={singleAuditMut.isPending}
                      onClick={() => singleAuditMut.mutate(currentItem.ticker)}
                      className="inline-flex h-9 items-center justify-center gap-1.5 rounded-lg border border-border bg-elevated px-3 text-xs font-medium text-foreground transition hover:border-accent/50 disabled:opacity-50"
                    >
                      <RefreshCw className={cn('h-3.5 w-3.5', singleAuditMut.isPending && 'animate-spin')} />
                      <span>单票重扫 SEC</span>
                    </button>
                  </div>
                </div>
              )}

              {inspTab === 'quadrant' && scatterModel && (
                <div className="p-4 space-y-2.5">
                  <div className="rounded-lg border border-border/80 bg-base/60 p-2.5">
                    <svg viewBox="0 0 420 290" className="block h-auto w-full">
                      {/* Low-vol high-alpha zone */}
                      {(() => {
                        const pad = { l: 40, r: 18, t: 20, b: 30 }
                        const w = 420
                        const h = 290
                        const xS = (v: number) =>
                          pad.l + ((v - scatterModel.xMin) / Math.max(1, scatterModel.xMax - scatterModel.xMin)) * (w - pad.l - pad.r)
                        const yS = (v: number) =>
                          h - pad.b - ((v - scatterModel.yMin) / Math.max(1, scatterModel.yMax - scatterModel.yMin)) * (h - pad.t - pad.b)
                        const midX = (scatterModel.xMin + scatterModel.xMax) / 2
                        const midY = (scatterModel.yMin + scatterModel.yMax) / 2
                        return (
                          <>
                            <rect
                              x={xS(scatterModel.xMin)}
                              y={yS(scatterModel.yMax)}
                              width={Math.max(0, xS(midX) - xS(scatterModel.xMin))}
                              height={Math.max(0, yS(midY) - yS(scatterModel.yMax))}
                              fill="rgba(0,194,122,0.06)"
                              stroke="rgba(0,194,122,0.25)"
                              strokeDasharray="3 3"
                              rx="4"
                            />
                            <text
                              x={xS(scatterModel.xMin) + 6}
                              y={yS(scatterModel.yMax) + 13}
                              fill="#00C27A"
                              fontSize="9.5"
                            >
                              低波高阿尔法区
                            </text>
                            {scatterModel.xTicks.map(x => (
                              <g key={`x-${x}`}>
                                <line
                                  x1={xS(x)}
                                  y1={pad.t}
                                  x2={xS(x)}
                                  y2={h - pad.b}
                                  stroke="rgba(255,255,255,0.06)"
                                />
                                <text
                                  x={xS(x)}
                                  y={h - 10}
                                  textAnchor="middle"
                                  fill="#737373"
                                  fontSize="9.5"
                                  fontFamily="monospace"
                                >
                                  {x}%
                                </text>
                              </g>
                            ))}
                            {scatterModel.yTicks.map(y => (
                              <g key={`y-${y}`}>
                                <line
                                  x1={pad.l}
                                  y1={yS(y)}
                                  x2={w - pad.r}
                                  y2={yS(y)}
                                  stroke="rgba(255,255,255,0.06)"
                                />
                                <text
                                  x={pad.l - 7}
                                  y={yS(y) + 3}
                                  textAnchor="end"
                                  fill="#737373"
                                  fontSize="9.5"
                                  fontFamily="monospace"
                                >
                                  {y}
                                </text>
                              </g>
                            ))}
                            {computedRows.map(r => {
                              const cx = xS(r.ann_vol_pct)
                              const cy = yS(r.score)
                              const rad = r.isExcluded ? 5 : Math.max(7, Math.min(18, r.liveWeightPct * 1.05))
                              const active = currentItem?.ticker === r.ticker
                              return (
                                <g
                                  key={r.ticker}
                                  onClick={() => setSelectedTicker(r.ticker)}
                                  className="cursor-pointer"
                                >
                                  <circle
                                    cx={cx}
                                    cy={cy}
                                    r={rad}
                                    fill={r.isExcluded ? '#4B5563' : r.color}
                                    fillOpacity={active ? 0.92 : 0.68}
                                    stroke={active ? '#FFFFFF' : r.color}
                                    strokeWidth={active ? 2 : 1}
                                  />
                                  <text
                                    x={cx}
                                    y={cy - rad - 4}
                                    textAnchor="middle"
                                    fill={active ? '#FFFFFF' : '#D1D5DB'}
                                    fontSize="9.5"
                                    fontWeight={active ? 700 : 500}
                                    fontFamily="monospace"
                                  >
                                    {r.ticker}
                                  </text>
                                </g>
                              )
                            })}
                          </>
                        )
                      })()}
                    </svg>
                  </div>
                  <div className="flex items-center justify-between text-[11px] text-muted">
                    <span>横轴：年化波动率 · 纵轴：综合动量分</span>
                    <span>气泡面积 = 目标权重</span>
                  </div>
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  )
}
