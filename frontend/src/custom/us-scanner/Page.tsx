/**
 * 美股异动跳空扫描、期权异动/Max Pain 雷达与盘后复盘页 (OKX 高对比深色设计)。
 *
 * 替代原 A 股集合竞价 (auction-scan)、异动 (abnormal) 与龙虎榜复盘 (review) 扩展：
 * - Tab 1: 盘前/盘中跳空与异动扫描 (领涨 / 领跌 / 高开跳空 / 低开跳空 / 成交额活跃)
 * - Tab 2: 期权异动与 Max Pain 雷达 (Put/Call Ratio / Max Pain / ATM IV / Expected Move / Unusual Contracts)
 * - Tab 3: 美股结构化盘后复盘简报 (大盘 / VIX / 板块轮动 / 异动领涨领跌 + 一键复制给 AI)
 * - 顶部支持分层同步美股池 (精选核心 / 纳斯达克 100 / 标普 500 头部全行业)
 */
import { useState, type FormEvent } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import {
  Radar, Flame, Zap, FileText, RefreshCw, Database, Search,
  ArrowUpRight, Copy, Check,
} from 'lucide-react'
import { PageHeader } from '@/components/PageHeader'
import { binanceApi } from '@/lib/binanceApi'
import { toast } from '@/components/Toast'
import { cn } from '@/lib/cn'

type ScannerTab = 'movers' | 'options' | 'recap'
type SortBy = 'gainers' | 'losers' | 'gap_up' | 'gap_down' | 'active'

const SORT_TABS: Array<{ key: SortBy; label: string }> = [
  { key: 'gainers', label: '涨幅领涨' },
  { key: 'losers', label: '跌幅领跌' },
  { key: 'gap_up', label: '高开跳空 (Gap Up)' },
  { key: 'gap_down', label: '低开跳空 (Gap Down)' },
  { key: 'active', label: '成交额最活跃' },
]

const OPTION_QUICK_TICKERS = ['NVDA', 'TSLA', 'AAPL', 'SPY', 'QQQ', 'AMD', 'PLTR', 'META', 'MSFT', 'COIN']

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

export function USScanner() {
  const [tab, setTab] = useState<ScannerTab>('movers')
  const [preset, setPreset] = useState<string>('core')
  const [sortBy, setSortBy] = useState<SortBy>('gainers')

  const [optSymbol, setOptSymbol] = useState<string>('NVDA')
  const [optInput, setOptInput] = useState<string>('NVDA')
  const [optExp, setOptExp] = useState<string | undefined>(undefined)
  const [copied, setCopied] = useState(false)

  const presetsQuery = useQuery({
    queryKey: ['binance', 'data-presets'],
    queryFn: () => binanceApi.getDataPresets(),
    staleTime: 10 * 60_000,
  })

  const moversQuery = useQuery({
    queryKey: ['binance', 'movers', preset, sortBy],
    queryFn: () => binanceApi.getMovers({ preset, sort_by: sortBy, limit: 30 }),
    enabled: tab === 'movers',
    staleTime: 30_000,
  })

  const optionsQuery = useQuery({
    queryKey: ['binance', 'options-radar', optSymbol, optExp ?? ''],
    queryFn: () => binanceApi.getOptionsRadar(optSymbol, optExp),
    enabled: tab === 'options' && Boolean(optSymbol),
    staleTime: 60_000,
  })

  const recapQuery = useQuery({
    queryKey: ['binance', 'market-recap'],
    queryFn: () => binanceApi.getMarketRecap(),
    enabled: tab === 'recap',
    staleTime: 120_000,
  })

  const syncMut = useMutation({
    mutationFn: (targetPreset: string) =>
      binanceApi.syncUSData({ preset: targetPreset, days: 365, include_minute: true, minute_freq: '5m' }),
    onSuccess: (res) => {
      toast(
        `美股分层池同步完成：${res.symbols_synced} 只标的 · ${res.daily_rows} 条日K · ${res.adj_factor_rows ?? 0} 条复权 · ${res.minute_rows ?? 0} 条分钟线`,
        'success',
      )
    },
    onError: (err: Error) => toast(`同步失败: ${err.message}`, 'error'),
  })

  const handleOptionSearch = (e: FormEvent) => {
    e.preventDefault()
    const clean = optInput.trim().toUpperCase().replace(/[^A-Z0-9.-]/g, '')
    if (!clean) return
    setOptSymbol(clean)
    setOptInput(clean)
    setOptExp(undefined)
  }

  const handleCopyRecap = () => {
    const md = recapQuery.data?.markdown
    if (!md) return
    navigator.clipboard?.writeText(md)
    setCopied(true)
    toast('已复制美股复盘简报 (Markdown)', 'success')
    setTimeout(() => setCopied(false), 2000)
  }

  const basePresets = presetsQuery.data?.presets ?? [
    { id: 'core', name: '美股精选核心池', description: '', count: 45 },
    { id: 'nasdaq100', name: '纳斯达克 100 (NDX)', description: '', count: 112 },
    { id: 'sp500_top', name: '标普 500 头部全行业池', description: '', count: 200 },
  ]
  const presets = [
    ...basePresets,
    { id: 'crypto', name: '加密货币 Top 60 永续 (24/7)', description: 'Binance/Gate/OKX 24h 实时异动', count: 60 },
    { id: 'crypto_majors', name: '加密货币主流币池 (24/7)', description: 'BTC/ETH/SOL 等主流永续合约', count: 24 },
  ]
  const isCryptoPreset = preset.startsWith('crypto')
  const activeSortTabs = isCryptoPreset
    ? [
        { key: 'gainers' as SortBy, label: '涨幅领涨 (24h)' },
        { key: 'losers' as SortBy, label: '跌幅领跌 (24h)' },
        { key: 'gap_up' as SortBy, label: '高振幅 (24h)' },
        { key: 'gap_down' as SortBy, label: '绝对异动' },
        { key: 'active' as SortBy, label: '成交额最活跃' },
      ]
    : SORT_TABS

  return (
    <div className="min-h-full bg-base pb-12">
      <PageHeader
        title="美股异动与期权雷达"
        subtitle="美股跳空 + 加密货币 24/7 永续异动扫描 · 期权 Max Pain 与 Unusual Activity · 盘后复盘简报"
        right={
          <div className="flex items-center gap-2">
            <select
              value={preset}
              onChange={e => setPreset(e.target.value)}
              className="rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-foreground focus:border-accent focus:outline-none"
            >
              {presets.map(p => (
                <option key={p.id} value={p.id}>
                  {p.name} ({p.count})
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={() => syncMut.mutate(preset)}
              disabled={syncMut.isPending || isCryptoPreset}
              className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-1.5 text-xs font-medium text-foreground hover:bg-elevated disabled:opacity-50"
            >
              <Database className={cn('h-3.5 w-3.5 text-accent', syncMut.isPending && 'animate-spin')} />
              {isCryptoPreset ? '实时拉取 (免同步)' : syncMut.isPending ? '分层同步中…' : '同步此标的池'}
            </button>
          </div>
        }
      />

      <div className="mx-auto max-w-[1440px] space-y-5 px-6 pt-4">
        {/* 主导航 Tab */}
        <div className="flex flex-wrap items-center gap-1.5 border-b border-border pb-3">
          {[
            { key: 'movers' as const, label: '盘前/盘中异动与跳空', icon: Flame },
            { key: 'options' as const, label: '期权异动 & Max Pain 雷达', icon: Zap },
            { key: 'recap' as const, label: '美股盘后复盘简报', icon: FileText },
          ].map(t => {
            const Icon = t.icon
            return (
              <button
                key={t.key}
                type="button"
                onClick={() => setTab(t.key)}
                className={cn(
                  'inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium transition-colors',
                  tab === t.key
                    ? 'bg-accent text-white'
                    : 'border border-border bg-surface text-secondary hover:text-foreground',
                )}
              >
                <Icon className="h-3.5 w-3.5" />
                {t.label}
              </button>
            )
          })}
        </div>

        {/* TAB 1: 盘前/盘中异动与跳空扫描 */}
        {tab === 'movers' && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-1.5">
                {activeSortTabs.map(st => (
                  <button
                    key={st.key}
                    type="button"
                    onClick={() => setSortBy(st.key)}
                    className={cn(
                      'rounded-lg px-3 py-1.5 text-xs font-medium transition-colors',
                      sortBy === st.key
                        ? 'bg-elevated text-foreground ring-1 ring-accent/50'
                        : 'text-secondary hover:bg-surface hover:text-foreground',
                    )}
                  >
                    {st.label}
                  </button>
                ))}
              </div>
              <button
                type="button"
                onClick={() => moversQuery.refetch()}
                disabled={moversQuery.isFetching}
                className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-1.5 text-xs text-foreground hover:bg-elevated"
              >
                <RefreshCw className={cn('h-3.5 w-3.5', moversQuery.isFetching && 'animate-spin')} />
                重新扫描
              </button>
            </div>

            <div className="overflow-hidden rounded-xl border border-border bg-surface">
              {moversQuery.isLoading ? (
                <div className="p-10 text-center text-sm text-muted">{isCryptoPreset ? '正在扫描加密货币 24/7 永续异动…' : '正在扫描美股跳空与盘中异动…'}</div>
              ) : moversQuery.isError || !moversQuery.data ? (
                <div className="p-8 text-center text-sm text-danger">扫描失败，请点击重新扫描。</div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-border bg-elevated/70 text-[11px] text-muted">
                      <tr>
                        <th className="px-4 py-2.5 font-medium">标的</th>
                        <th className="px-3 py-2.5 text-right font-medium">最新价</th>
                        <th className="px-3 py-2.5 text-right font-medium">涨跌幅</th>
                        <th className="px-3 py-2.5 text-right font-medium">{isCryptoPreset ? '数据源' : '跳空缺口 (Gap%)'}</th>
                        <th className="px-3 py-2.5 text-right font-medium">日内振幅</th>
                        <th className="px-3 py-2.5 text-right font-medium">成交额</th>
                        <th className="px-3 py-2.5 font-medium">异动标签</th>
                        <th className="px-4 py-2.5 text-right font-medium">操作</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border/50 font-mono">
                      {moversQuery.data.rows.map(row => {
                        const up = (row.change_pct ?? 0) >= 0
                        const gapUp = (row.gap_pct ?? 0) >= 0
                        return (
                          <tr key={row.symbol} className="hover:bg-elevated/40">
                            <td className="px-4 py-2.5 font-bold text-foreground">{row.symbol}</td>
                            <td className="px-3 py-2.5 text-right text-foreground">
                              {row.last_price != null ? `$${row.last_price >= 10 ? row.last_price.toFixed(2) : row.last_price.toFixed(4)}` : '--'}
                            </td>
                            <td className={cn('px-3 py-2.5 text-right font-semibold', up ? 'text-bull' : 'text-bear')}>
                              {fmtPct(row.change_pct)}
                            </td>
                            <td className={cn('px-3 py-2.5 text-right', isCryptoPreset ? 'text-muted text-[11px]' : gapUp ? 'text-bull' : 'text-bear')}>
                              {isCryptoPreset ? row.source : fmtPct(row.gap_pct)}
                            </td>
                            <td className="px-3 py-2.5 text-right text-secondary">
                              {fmtPct(row.range_pct, false)}
                            </td>
                            <td className="px-3 py-2.5 text-right text-secondary">{fmtUsd(row.dollar_volume)}</td>
                            <td className="px-3 py-2.5 font-sans">
                              <div className="flex flex-wrap gap-1">
                                {row.tags.length === 0 ? (
                                  <span className="text-[11px] text-muted">—</span>
                                ) : (
                                  row.tags.map(tg => (
                                    <span
                                      key={tg}
                                      className="rounded bg-accent/15 px-1.5 py-0.5 text-[10px] font-medium text-accent"
                                    >
                                      {tg}
                                    </span>
                                  ))
                                )}
                              </div>
                            </td>
                            <td className="px-4 py-2.5 text-right font-sans">
                              <div className="inline-flex items-center gap-2">
                                {!isCryptoPreset && (
                                  <button
                                    type="button"
                                    onClick={() => {
                                      setOptSymbol(row.symbol)
                                      setOptInput(row.symbol)
                                      setOptExp(undefined)
                                      setTab('options')
                                    }}
                                    className="text-[11px] text-accent hover:underline"
                                  >
                                    看期权
                                  </button>
                                )}
                                <Link
                                  to={
                                    isCryptoPreset
                                      ? `/trend?symbol=${encodeURIComponent(row.symbol)}&market=crypto`
                                      : `/trade?symbol=${encodeURIComponent(row.symbol)}`
                                  }
                                  className="inline-flex items-center gap-0.5 text-[11px] text-foreground hover:text-accent"
                                >
                                  {isCryptoPreset ? '趋势分析' : '交易'} <ArrowUpRight className="h-3 w-3" />
                                </Link>
                              </div>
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
        )}

        {/* TAB 2: 期权异动与 Max Pain 雷达 */}
        {tab === 'options' && (
          <div className="space-y-4">
            <div className="rounded-xl border border-border bg-surface p-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <form onSubmit={handleOptionSearch} className="flex items-center gap-2">
                  <div className="relative">
                    <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted" />
                    <input
                      type="text"
                      value={optInput}
                      onChange={e => setOptInput(e.target.value.toUpperCase())}
                      placeholder="输入美股期权标的，如 NVDA"
                      className="w-52 rounded-lg border border-border bg-base py-1.5 pl-8 pr-3 font-mono text-xs text-foreground focus:border-accent focus:outline-none"
                    />
                  </div>
                  <button
                    type="submit"
                    className="rounded-lg bg-accent px-3.5 py-1.5 text-xs font-medium text-white hover:bg-accent/90"
                  >
                    扫描期权链
                  </button>
                </form>

                {optionsQuery.data?.expirations && optionsQuery.data.expirations.length > 0 && (
                  <div className="flex items-center gap-2 text-xs">
                    <span className="text-muted">到期日:</span>
                    <select
                      value={optionsQuery.data.expiration ?? ''}
                      onChange={e => setOptExp(e.target.value)}
                      className="rounded-lg border border-border bg-base px-2.5 py-1 font-mono text-xs text-foreground"
                    >
                      {optionsQuery.data.expirations.map(exp => (
                        <option key={exp} value={exp}>{exp}</option>
                      ))}
                    </select>
                  </div>
                )}
              </div>

              <div className="mt-3 flex flex-wrap items-center gap-1.5">
                <span className="mr-1 text-[11px] text-muted">高频期权标的:</span>
                {OPTION_QUICK_TICKERS.map(t => (
                  <button
                    key={t}
                    type="button"
                    onClick={() => {
                      setOptSymbol(t)
                      setOptInput(t)
                      setOptExp(undefined)
                    }}
                    className={cn(
                      'rounded-md border px-2 py-0.5 font-mono text-[11px]',
                      optSymbol === t
                        ? 'border-accent bg-accent text-white'
                        : 'border-border bg-base text-secondary hover:text-foreground',
                    )}
                  >
                    {t}
                  </button>
                ))}
              </div>
            </div>

            {optionsQuery.isLoading ? (
              <div className="rounded-xl border border-border bg-surface p-10 text-center text-sm text-muted">
                正在解析 {optSymbol} 期权链、计算 Max Pain 与 Unusual Activity…
              </div>
            ) : optionsQuery.data?.error || !optionsQuery.data?.summary ? (
              <div className="rounded-xl border border-border bg-surface p-8 text-center text-sm text-muted">
                {optionsQuery.data?.error ?? '暂无该标的期权链数据'}
              </div>
            ) : (
              <>
                <div className="grid grid-cols-2 gap-3 lg:grid-cols-6">
                  <div className="rounded-xl border border-border bg-surface p-4">
                    <div className="text-[11px] text-muted">{optionsQuery.data.symbol} 现价</div>
                    <div className="mt-1 font-mono text-lg font-bold text-foreground">
                      {optionsQuery.data.underlying_price != null ? `$${optionsQuery.data.underlying_price.toFixed(2)}` : '--'}
                    </div>
                  </div>
                  <div className="rounded-xl border border-border bg-surface p-4">
                    <div className="text-[11px] text-muted">Max Pain (最大痛点)</div>
                    <div className="mt-1 font-mono text-lg font-bold text-accent">
                      {optionsQuery.data.summary.max_pain != null ? `$${optionsQuery.data.summary.max_pain}` : '--'}
                    </div>
                    <div className="text-[10px] text-muted">
                      偏离现价 {fmtPct(optionsQuery.data.summary.max_pain_diff_pct)}
                    </div>
                  </div>
                  <div className="rounded-xl border border-border bg-surface p-4">
                    <div className="text-[11px] text-muted">Put / Call 成交量比</div>
                    <div className="mt-1 font-mono text-lg font-bold text-foreground">
                      {optionsQuery.data.summary.put_call_vol_ratio ?? '--'}
                    </div>
                    <div className="text-[10px] text-secondary">{optionsQuery.data.summary.sentiment}</div>
                  </div>
                  <div className="rounded-xl border border-border bg-surface p-4">
                    <div className="text-[11px] text-muted">Put / Call 未平仓比</div>
                    <div className="mt-1 font-mono text-lg font-bold text-foreground">
                      {optionsQuery.data.summary.put_call_oi_ratio ?? '--'}
                    </div>
                  </div>
                  <div className="rounded-xl border border-border bg-surface p-4">
                    <div className="text-[11px] text-muted">ATM 隐含波动率 (IV)</div>
                    <div className="mt-1 font-mono text-lg font-bold text-warning">
                      {optionsQuery.data.summary.atm_iv_pct != null ? `${optionsQuery.data.summary.atm_iv_pct}%` : '--'}
                    </div>
                  </div>
                  <div className="rounded-xl border border-border bg-surface p-4">
                    <div className="text-[11px] text-muted">到期预期波动 (±Move)</div>
                    <div className="mt-1 font-mono text-lg font-bold text-foreground">
                      {optionsQuery.data.summary.expected_move_pct != null ? `±${optionsQuery.data.summary.expected_move_pct}%` : '--'}
                    </div>
                  </div>
                </div>

                <div className="overflow-hidden rounded-xl border border-border bg-surface">
                  <div className="flex items-center justify-between border-b border-border px-4 py-3">
                    <div className="flex items-center gap-2">
                      <Radar className="h-4 w-4 text-accent" />
                      <span className="text-xs font-semibold text-foreground">
                        期权异动合约榜 (Unusual Options Activity · 到期 {optionsQuery.data.expiration})
                      </span>
                    </div>
                    <span className="font-mono text-[11px] text-muted">
                      Call Vol {optionsQuery.data.summary.call_volume.toLocaleString()} / Put Vol {optionsQuery.data.summary.put_volume.toLocaleString()}
                    </span>
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="border-b border-border bg-elevated/60 text-[11px] text-muted">
                        <tr>
                          <th className="px-4 py-2 font-medium">方向</th>
                          <th className="px-3 py-2 text-right font-medium">行权价</th>
                          <th className="px-3 py-2 text-right font-medium">最新/买卖价</th>
                          <th className="px-3 py-2 text-right font-medium">成交量</th>
                          <th className="px-3 py-2 text-right font-medium">未平仓 (OI)</th>
                          <th className="px-3 py-2 text-right font-medium">Vol/OI</th>
                          <th className="px-3 py-2 text-right font-medium">IV</th>
                          <th className="px-4 py-2 text-right font-medium">估算权利金</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border/50 font-mono">
                        {optionsQuery.data.unusual_contracts.map(c => (
                          <tr key={c.contract} className="hover:bg-elevated/40">
                            <td className="px-4 py-2 font-sans">
                              <span className={cn(
                                'rounded px-1.5 py-0.5 text-[10px] font-bold',
                                c.contract_type === 'CALL' ? 'bg-bull/15 text-bull' : 'bg-bear/15 text-bear',
                              )}>
                                {c.contract_type}
                              </span>
                              {c.is_unusual && (
                                <span className="ml-1.5 rounded bg-warning/15 px-1.5 py-0.5 text-[10px] font-medium text-warning">
                                  异动
                                </span>
                              )}
                            </td>
                            <td className="px-3 py-2 text-right font-semibold text-foreground">${c.strike}</td>
                            <td className="px-3 py-2 text-right text-secondary">
                              ${c.last_price ?? '--'} ({c.bid ?? '-'}/{c.ask ?? '-'})
                            </td>
                            <td className="px-3 py-2 text-right text-foreground">{c.volume.toLocaleString()}</td>
                            <td className="px-3 py-2 text-right text-secondary">{c.open_interest.toLocaleString()}</td>
                            <td className={cn('px-3 py-2 text-right font-semibold', c.vol_oi_ratio >= 1.5 ? 'text-warning' : 'text-secondary')}>
                              {c.vol_oi_ratio}x
                            </td>
                            <td className="px-3 py-2 text-right text-secondary">{c.iv_pct != null ? `${c.iv_pct}%` : '--'}</td>
                            <td className="px-4 py-2 text-right font-semibold text-accent">{fmtUsd(c.premium_usd)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              </>
            )}
          </div>
        )}

        {/* TAB 3: 美股结构化盘后复盘简报 */}
        {tab === 'recap' && (
          <div className="rounded-xl border border-border bg-surface p-5">
            <div className="mb-4 flex items-center justify-between border-b border-border pb-3">
              <div>
                <h2 className="text-sm font-semibold text-foreground">美股实时/盘后复盘简报</h2>
                <p className="mt-0.5 text-[11px] text-muted">
                  自动聚合四大宽基、VIX、11 大行业轮动与核心领涨领跌，可直接复制喂入 AI 助手深度复盘。
                </p>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={handleCopyRecap}
                  disabled={!recapQuery.data?.markdown}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-base px-3 py-1.5 text-xs text-foreground hover:bg-elevated"
                >
                  {copied ? <Check className="h-3.5 w-3.5 text-bull" /> : <Copy className="h-3.5 w-3.5" />}
                  {copied ? '已复制' : '复制 Markdown'}
                </button>
                <button
                  type="button"
                  onClick={() => recapQuery.refetch()}
                  disabled={recapQuery.isFetching}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-base px-3 py-1.5 text-xs text-foreground hover:bg-elevated"
                >
                  <RefreshCw className={cn('h-3.5 w-3.5', recapQuery.isFetching && 'animate-spin')} />
                  刷新简报
                </button>
              </div>
            </div>

            {recapQuery.isLoading ? (
              <div className="py-10 text-center text-sm text-muted">正在生成美股复盘简报…</div>
            ) : recapQuery.isError || !recapQuery.data ? (
              <div className="py-8 text-center text-sm text-danger">复盘简报生成失败，请点击刷新重试。</div>
            ) : (
              <pre className="whitespace-pre-wrap rounded-lg border border-border bg-base p-4 font-sans text-xs leading-6 text-foreground">
                {recapQuery.data.markdown}
              </pre>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
