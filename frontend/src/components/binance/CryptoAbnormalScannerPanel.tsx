/**
 * 加密货币 24/7 永续合约异动扫描面板 (内置异动扫描 · 加密货币通道)。
 *
 * 数据源：Binance FAPI -> Gate.io USDT Perp -> OKX SWAP 自动降级，30s 缓存。
 * 支持：Top 60 活跃永续 / 24 主流币池 / 全市场活跃永续，5 种异动排序，异动标签过滤，一键跳转趋势工作台。
 */
import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Flame, RefreshCw, ArrowUpRight, Filter, Activity, TrendingUp, Coins } from 'lucide-react'
import { binanceApi } from '@/lib/binanceApi'
import { cn } from '@/lib/cn'

type CryptoUniverse = 'top60' | 'majors' | 'all'
type CryptoSortBy = 'gainers' | 'losers' | 'volatility' | 'abs_move' | 'active'

const UNIVERSES: Array<{ key: CryptoUniverse; label: string }> = [
  { key: 'top60', label: 'Top 60 活跃永续' },
  { key: 'majors', label: '24 主流币池' },
  { key: 'all', label: '全市场活跃永续' },
]

const SORT_TABS: Array<{ key: CryptoSortBy; label: string }> = [
  { key: 'gainers', label: '涨幅异动' },
  { key: 'losers', label: '跌幅异动' },
  { key: 'volatility', label: '高振幅 (24h)' },
  { key: 'abs_move', label: '绝对波动' },
  { key: 'active', label: '成交额最活跃' },
]

const SOURCE_LABELS: Record<string, string> = {
  binance_fapi: 'Binance FAPI',
  gate_perp: 'Gate.io 永续',
  okx_swap: 'OKX SWAP',
  offline_fallback: '离线降级',
}

function fmtCryptoPrice(v: number | null | undefined): string {
  if (v == null || Number.isNaN(v)) return '--'
  const abs = Math.abs(v)
  if (abs >= 1000) return `$${v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
  if (abs >= 1) return `$${v.toFixed(4)}`
  if (abs >= 0.01) return `$${v.toFixed(5)}`
  return `$${v.toFixed(6)}`
}

function fmtPct(v: number | null | undefined, signed = true): string {
  if (v == null || Number.isNaN(v)) return '--'
  const prefix = signed && v > 0 ? '+' : ''
  return `${prefix}${v.toFixed(2)}%`
}

function fmtUsd(v: number | null | undefined): string {
  if (v == null || Number.isNaN(v)) return '--'
  const abs = Math.abs(v)
  if (abs >= 1e9) return `$${(v / 1e9).toFixed(2)}B`
  if (abs >= 1e6) return `$${(v / 1e6).toFixed(2)}M`
  if (abs >= 1e3) return `$${(v / 1e3).toFixed(1)}K`
  return `$${v.toFixed(2)}`
}

function tagStyle(tag: string): string {
  if (tag.includes('暴涨') || tag.includes('拉升')) {
    return 'bg-emerald-500/15 text-emerald-400 border border-emerald-500/30'
  }
  if (tag.includes('暴跌') || tag.includes('回调')) {
    return 'bg-rose-500/15 text-rose-400 border border-rose-500/30'
  }
  if (tag.includes('振幅')) {
    return 'bg-amber-500/15 text-amber-400 border border-amber-500/30'
  }
  if (tag.includes('巨量')) {
    return 'bg-cyan-500/15 text-cyan-400 border border-cyan-500/30'
  }
  return 'bg-accent/15 text-accent border border-accent/30'
}

export function CryptoAbnormalScannerPanel() {
  const [universe, setUniverse] = useState<CryptoUniverse>('top60')
  const [sortBy, setSortBy] = useState<CryptoSortBy>('gainers')
  const [onlyAbnormal, setOnlyAbnormal] = useState(false)
  const [keyword, setKeyword] = useState('')

  const query = useQuery({
    queryKey: ['binance', 'crypto-movers', universe, sortBy],
    queryFn: () => binanceApi.getCryptoMovers({ universe, sort_by: sortBy, limit: 50 }),
    staleTime: 25_000,
    refetchInterval: 60_000,
  })

  const filteredRows = useMemo(() => {
    const rows = query.data?.rows ?? []
    const kw = keyword.trim().toUpperCase()
    return rows.filter(r => {
      if (onlyAbnormal && r.tags.length === 0) return false
      if (kw && !r.symbol.toUpperCase().includes(kw) && !(r.base_asset ?? '').toUpperCase().includes(kw)) {
        return false
      }
      return true
    })
  }, [query.data?.rows, onlyAbnormal, keyword])

  const stats = useMemo(() => {
    const rows = query.data?.rows ?? []
    const topGainer = [...rows]
      .filter(r => r.change_pct != null)
      .sort((a, b) => (b.change_pct ?? -999) - (a.change_pct ?? -999))[0]
    const topActive = [...rows].sort((a, b) => b.dollar_volume - a.dollar_volume)[0]
    const abnormalCount = query.data?.abnormal_count ?? rows.filter(r => r.tags.length > 0).length
    return {
      scanned: query.data?.total_scanned ?? rows.length,
      abnormalCount,
      topGainer,
      topActive,
    }
  }, [query.data])

  const sourceLabel = SOURCE_LABELS[query.data?.source ?? ''] ?? query.data?.source ?? '实时源'

  return (
    <div className="space-y-4">
      {/* 顶部控制栏 */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-surface p-3.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 rounded-md bg-amber-500/15 px-2.5 py-1 text-xs font-semibold text-amber-400">
            <Coins className="h-3.5 w-3.5" />
            加密货币 24/7 永续异动雷达
          </span>
          <div className="inline-flex items-center gap-1 rounded-lg border border-border bg-base p-0.5">
            {UNIVERSES.map(u => (
              <button
                key={u.key}
                type="button"
                onClick={() => setUniverse(u.key)}
                className={cn(
                  'rounded-md px-2.5 py-1 text-xs font-medium transition-colors',
                  universe === u.key
                    ? 'bg-emerald-500 text-black font-semibold'
                    : 'text-secondary hover:text-foreground',
                )}
              >
                {u.label}
              </button>
            ))}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <input
            type="text"
            value={keyword}
            onChange={e => setKeyword(e.target.value)}
            placeholder="过滤币种，如 BTC / SOL"
            className="w-40 rounded-lg border border-border bg-base px-2.5 py-1.5 text-xs text-foreground placeholder:text-muted focus:border-accent focus:outline-none"
          />
          <button
            type="button"
            onClick={() => setOnlyAbnormal(v => !v)}
            className={cn(
              'inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition-colors',
              onlyAbnormal
                ? 'border-amber-500/50 bg-amber-500/15 text-amber-300'
                : 'border-border bg-base text-secondary hover:text-foreground',
            )}
          >
            <Filter className="h-3.5 w-3.5" />
            仅看异动币
          </button>
          <button
            type="button"
            onClick={() => void query.refetch()}
            disabled={query.isFetching}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-base px-3 py-1.5 text-xs font-medium text-foreground hover:bg-elevated disabled:opacity-50"
          >
            <RefreshCw className={cn('h-3.5 w-3.5', query.isFetching && 'animate-spin')} />
            刷新扫描
          </button>
        </div>
      </div>

      {/* 概览 KPI 条 */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="rounded-xl border border-border bg-surface px-4 py-3">
          <div className="flex items-center justify-between text-[11px] text-muted">
            <span>扫描标的 / 数据源</span>
            <Activity className="h-3.5 w-3.5 text-accent" />
          </div>
          <div className="mt-1 flex items-baseline gap-2">
            <span className="font-mono text-lg font-bold text-foreground">{stats.scanned}</span>
            <span className="rounded bg-elevated px-1.5 py-0.5 text-[10px] text-secondary">{sourceLabel}</span>
          </div>
          {query.data?.as_of_et && (
            <div className="mt-0.5 text-[10px] text-muted">{query.data.as_of_et}</div>
          )}
        </div>

        <div className="rounded-xl border border-border bg-surface px-4 py-3">
          <div className="flex items-center justify-between text-[11px] text-muted">
            <span>触发异动标签</span>
            <Flame className="h-3.5 w-3.5 text-amber-400" />
          </div>
          <div className="mt-1 font-mono text-lg font-bold text-amber-400">{stats.abnormalCount}</div>
          <div className="mt-0.5 text-[10px] text-muted">≥±6% 涨跌 / ≥10% 振幅 / ≥200M 巨量</div>
        </div>

        <div className="rounded-xl border border-border bg-surface px-4 py-3">
          <div className="flex items-center justify-between text-[11px] text-muted">
            <span>24h 领涨异动</span>
            <TrendingUp className="h-3.5 w-3.5 text-emerald-400" />
          </div>
          <div className="mt-1 flex items-baseline gap-2 font-mono">
            <span className="text-base font-bold text-foreground">{stats.topGainer?.symbol ?? '--'}</span>
            <span className="text-xs font-semibold text-emerald-400">
              {fmtPct(stats.topGainer?.change_pct)}
            </span>
          </div>
          <div className="mt-0.5 font-mono text-[10px] text-muted">
            {fmtCryptoPrice(stats.topGainer?.last_price)}
          </div>
        </div>

        <div className="rounded-xl border border-border bg-surface px-4 py-3">
          <div className="flex items-center justify-between text-[11px] text-muted">
            <span>24h 成交额居首</span>
            <Coins className="h-3.5 w-3.5 text-cyan-400" />
          </div>
          <div className="mt-1 flex items-baseline gap-2 font-mono">
            <span className="text-base font-bold text-foreground">{stats.topActive?.symbol ?? '--'}</span>
            <span className="text-xs font-semibold text-cyan-400">
              {fmtUsd(stats.topActive?.dollar_volume)}
            </span>
          </div>
          <div className="mt-0.5 font-mono text-[10px] text-muted">
            振幅 {fmtPct(stats.topActive?.range_pct, false)}
          </div>
        </div>
      </div>

      {/* 排序模式切换 */}
      <div className="flex flex-wrap items-center gap-1.5">
        {SORT_TABS.map(st => (
          <button
            key={st.key}
            type="button"
            onClick={() => setSortBy(st.key)}
            className={cn(
              'rounded-lg px-3 py-1.5 text-xs font-medium transition-colors',
              sortBy === st.key
                ? 'bg-elevated text-foreground ring-1 ring-emerald-500/50'
                : 'text-secondary hover:bg-surface hover:text-foreground',
            )}
          >
            {st.label}
          </button>
        ))}
      </div>

      {/* 告警提示（离线降级时） */}
      {query.data?.warning && (
        <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-3.5 py-2 text-xs text-amber-300">
          {query.data.warning}
        </div>
      )}

      {/* 异动结果表格 */}
      <div className="overflow-hidden rounded-xl border border-border bg-surface">
        {query.isLoading ? (
          <div className="p-10 text-center text-sm text-muted">正在实时扫描加密货币 USDT 永续合约异动…</div>
        ) : query.isError ? (
          <div className="p-8 text-center text-sm text-danger">
            加密货币异动扫描失败，请点击右上角「刷新扫描」重试。
          </div>
        ) : filteredRows.length === 0 ? (
          <div className="p-8 text-center text-sm text-muted">
            当前筛选条件下暂无符合要求的加密货币异动标的。
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-border bg-elevated/70 text-[11px] text-muted">
                <tr>
                  <th className="px-4 py-2.5 font-medium">合约标的</th>
                  <th className="px-3 py-2.5 text-right font-medium">最新价 (USDT)</th>
                  <th className="px-3 py-2.5 text-right font-medium">24h 涨跌幅</th>
                  <th className="px-3 py-2.5 text-right font-medium">24h 振幅</th>
                  <th className="px-3 py-2.5 text-right font-medium">24h 最高 / 最低</th>
                  <th className="px-3 py-2.5 text-right font-medium">24h 成交额</th>
                  <th className="px-3 py-2.5 font-medium">异动标签</th>
                  <th className="px-4 py-2.5 text-right font-medium">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/50 font-mono">
                {filteredRows.map(row => {
                  const up = (row.change_pct ?? 0) >= 0
                  return (
                    <tr key={row.symbol} className="hover:bg-elevated/40">
                      <td className="px-4 py-2.5">
                        <div className="flex items-center gap-2">
                          <span className="font-bold text-foreground">{row.symbol}</span>
                          <span className="rounded bg-elevated px-1.5 py-0.5 font-sans text-[10px] text-muted">
                            永续
                          </span>
                        </div>
                      </td>
                      <td className="px-3 py-2.5 text-right text-foreground">
                        {fmtCryptoPrice(row.last_price)}
                      </td>
                      <td className={cn('px-3 py-2.5 text-right font-semibold', up ? 'text-bull' : 'text-bear')}>
                        {fmtPct(row.change_pct)}
                      </td>
                      <td className="px-3 py-2.5 text-right text-secondary">
                        {fmtPct(row.range_pct, false)}
                      </td>
                      <td className="px-3 py-2.5 text-right text-[11px] text-muted">
                        {row.high_24h != null && row.low_24h != null
                          ? `${fmtCryptoPrice(row.high_24h)} / ${fmtCryptoPrice(row.low_24h)}`
                          : '--'}
                      </td>
                      <td className="px-3 py-2.5 text-right text-secondary">
                        {fmtUsd(row.dollar_volume)}
                      </td>
                      <td className="px-3 py-2.5 font-sans">
                        <div className="flex flex-wrap gap-1">
                          {row.tags.length === 0 ? (
                            <span className="text-[11px] text-muted">—</span>
                          ) : (
                            row.tags.map(tg => (
                              <span
                                key={tg}
                                className={cn('rounded px-1.5 py-0.5 text-[10px] font-medium', tagStyle(tg))}
                              >
                                {tg}
                              </span>
                            ))
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-2.5 text-right font-sans">
                        <Link
                          to={`/trend?symbol=${encodeURIComponent(row.symbol)}&market=crypto`}
                          className="inline-flex items-center gap-0.5 text-[11px] text-emerald-400 hover:underline"
                        >
                          趋势分析 <ArrowUpRight className="h-3 w-3" />
                        </Link>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
