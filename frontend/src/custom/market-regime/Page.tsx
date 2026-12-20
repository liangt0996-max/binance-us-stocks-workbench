/**
 * 美股市场环境与宽度页 (US Market Regime & Breadth) — OKX 高对比深色设计。
 *
 * 替代原 A 股涨停/连板/ST 市场环境页，聚焦美股核心宏观与宽度维度：
 * - 综合美股市场周期判定 (Risk-On / 结构轮动 / 高位震荡 / Risk-Off / 恐慌出清) + 情绪分 (0-100)
 * - VIX 恐慌指数 (^VIX) 实时区间
 * - 四大宽基指数 ETF (SPY / QQQ / DIA / IWM)
 * - 11 大 GICS 行业 SPDR ETF 强弱排行与上涨宽度
 * - 本地美股池市场宽度 (% Above MA20 / % Above MA50 / 52周新高新低 / 历史宽度时序)
 */
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Activity, RefreshCw, TrendingUp, ShieldAlert,
  BarChart3, Database, Gauge, ArrowUpRight, ArrowDownRight,
} from 'lucide-react'
import { PageHeader } from '@/components/PageHeader'
import { binanceApi } from '@/lib/binanceApi'
import { CryptoRegimePanel } from '@/components/binance/CryptoRegimePanel'
import { toast } from '@/components/Toast'
import { cn } from '@/lib/cn'

function fmtNum(v: number | null | undefined, digits = 2): string {
  if (v == null || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

function fmtPct(v: number | null | undefined, signed = true): string {
  if (v == null || Number.isNaN(v)) return '--'
  const prefix = signed && v > 0 ? '+' : ''
  return `${prefix}${v.toFixed(2)}%`
}

function toneClass(tone: string): string {
  if (tone === 'bull') return 'text-bull border-bull/30 bg-bull/10'
  if (tone === 'bear') return 'text-bear border-bear/30 bg-bear/10'
  if (tone === 'warning') return 'text-warning border-warning/30 bg-warning/10'
  if (tone === 'accent') return 'text-accent border-accent/30 bg-accent/10'
  return 'text-muted border-border bg-elevated'
}

export function Regime() {
  const qc = useQueryClient()
  const [historyDays, setHistoryDays] = useState<number>(45)
  const [marketScope, setMarketScope] = useState<'all' | 'crypto' | 'us'>('all')

  const regimeQuery = useQuery({
    queryKey: ['binance', 'market-regime', historyDays],
    queryFn: () => binanceApi.getMarketRegime(historyDays),
    staleTime: 60_000,
    refetchInterval: 120_000,
  })

  const syncMut = useMutation({
    mutationFn: () => binanceApi.syncUSData({ days: 365, include_minute: true, minute_freq: '5m' }),
    onSuccess: (res) => {
      toast(`美股仓库同步完成：${res.symbols_synced} 只标的 · ${res.daily_rows} 条日K · ${res.minute_rows ?? 0} 条分钟线`, 'success')
      qc.invalidateQueries({ queryKey: ['binance', 'market-regime'] })
    },
    onError: (err: Error) => {
      toast(`同步失败: ${err.message}`, 'error')
    },
  })

  const data = regimeQuery.data
  const phase = data?.phase
  const vix = data?.vix
  const breadth = data?.breadth
  const sectors = data?.sectors ?? []
  const maxAbsSec = Math.max(1, ...sectors.map(s => Math.abs(s.change_pct ?? 0)))

  return (
    <div className="min-h-full bg-base pb-12">
      <PageHeader
        title="全市场环境与状态机（美股 + 加密 BTC）"
        subtitle="VIX 恐慌指数 · 四大宽基 · 11 大 GICS 行业轮动 · 均线宽度 (% Above MA20/MA50)"
        right={
          <div className="flex items-center gap-2">
            <div className="flex items-center rounded-lg border border-border bg-surface p-0.5 text-xs">
              {[20, 45, 90].map(d => (
                <button
                  key={d}
                  type="button"
                  onClick={() => setHistoryDays(d)}
                  className={cn(
                    'rounded-md px-2.5 py-1 font-medium transition-colors',
                    historyDays === d ? 'bg-accent text-white' : 'text-secondary hover:text-foreground',
                  )}
                >
                  近 {d} 日
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={() => syncMut.mutate()}
              disabled={syncMut.isPending}
              className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-1.5 text-xs font-medium text-foreground hover:bg-elevated disabled:opacity-50"
            >
              <Database className={cn('h-3.5 w-3.5 text-accent', syncMut.isPending && 'animate-spin')} />
              {syncMut.isPending ? '同步美股池…' : '同步美股池'}
            </button>
            <button
              type="button"
              onClick={() => regimeQuery.refetch()}
              disabled={regimeQuery.isFetching}
              className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-1.5 text-xs font-medium text-foreground hover:bg-elevated disabled:opacity-50"
            >
              <RefreshCw className={cn('h-3.5 w-3.5', regimeQuery.isFetching && 'animate-spin')} />
              刷新
            </button>
          </div>
        }
      />

      <div className="mx-auto max-w-[1440px] space-y-5 px-6 pt-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="inline-flex items-center rounded-lg border border-border bg-surface p-0.5 text-xs">
            {([
              ['all', '双市场总览（BTC + 美股）'],
              ['crypto', '加密 BTC 状态机'],
              ['us', '美股大盘与宽度'],
            ] as const).map(([k, label]) => (
              <button
                key={k}
                type="button"
                onClick={() => setMarketScope(k)}
                className={cn(
                  'rounded-md px-3 py-1 font-medium transition-colors cursor-pointer',
                  marketScope === k ? 'bg-accent text-white' : 'text-secondary hover:text-foreground',
                )}
              >
                {label}
              </button>
            ))}
          </div>
          <span className="text-[11px] text-muted">
            BTC 状态机与美股 VIX 宽度共享同一仓位总闸门视图
          </span>
        </div>

        {(marketScope === 'all' || marketScope === 'crypto') && <CryptoRegimePanel />}

        {(marketScope === 'all' || marketScope === 'us') && (<>
        {regimeQuery.isLoading ? (
          <div className="rounded-xl border border-border bg-surface p-12 text-center text-sm text-muted">
            正在聚合美股 VIX、宽基指数、11 大行业 ETF 与本地池市场宽度…
          </div>
        ) : regimeQuery.isError || !data ? (
          <div className="rounded-xl border border-danger/30 bg-danger/5 p-8 text-center text-sm text-danger">
            获取美股市场环境失败，请点击右上角刷新重试。
          </div>
        ) : (
          <>
            {/* 1. 顶部核心判断卡：市场周期 + VIX + 仓位建议 */}
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
              <div className="rounded-xl border border-border bg-surface p-5 lg:col-span-7">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2.5">
                    <Gauge className="h-5 w-5 text-accent" />
                    <span className="text-xs font-medium uppercase tracking-wider text-muted">
                      US Market Regime · {data.as_of_et} · {data.session}
                    </span>
                  </div>
                  {phase && (
                    <span className={cn('rounded-full border px-3 py-0.5 text-xs font-semibold', toneClass(phase.tone))}>
                      {phase.label} · {phase.score}/100
                    </span>
                  )}
                </div>

                {phase && (
                  <div className="mt-4 space-y-3">
                    <div className="h-2 w-full overflow-hidden rounded-full bg-elevated">
                      <div
                        className={cn(
                          'h-full rounded-full transition-all',
                          phase.score >= 65 ? 'bg-bull' : phase.score >= 45 ? 'bg-accent' : phase.score >= 35 ? 'bg-warning' : 'bg-bear',
                        )}
                        style={{ width: `${phase.score}%` }}
                      />
                    </div>
                    <p className="text-sm text-foreground">{phase.meaning}</p>
                    <div className="flex items-start gap-2 rounded-lg border border-border bg-base px-3.5 py-2.5 text-xs text-secondary">
                      <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-accent" />
                      <span><strong className="text-foreground">交易应对：</strong>{phase.action}</span>
                    </div>
                  </div>
                )}
              </div>

              {/* VIX 恐慌指数卡 */}
              <div className="rounded-xl border border-border bg-surface p-5 lg:col-span-5">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <Activity className="h-4 w-4 text-warning" />
                    <span className="text-xs font-medium text-muted">CBOE 恐慌指数 (^VIX)</span>
                  </div>
                  {vix?.zone && (
                    <span className={cn('rounded-full border px-2.5 py-0.5 text-[11px] font-medium', toneClass(vix.zone.tone))}>
                      {vix.zone.label}
                    </span>
                  )}
                </div>
                <div className="mt-3 flex items-baseline gap-3">
                  <span className="font-mono text-3xl font-bold text-foreground">
                    {fmtNum(vix?.last_price, 2)}
                  </span>
                  <span className={cn(
                    'font-mono text-sm font-semibold',
                    (vix?.change_pct ?? 0) > 0 ? 'text-bear' : (vix?.change_pct ?? 0) < 0 ? 'text-bull' : 'text-muted',
                  )}>
                    {fmtPct(vix?.change_pct)}
                  </span>
                </div>
                <div className="mt-4 grid grid-cols-3 gap-2 text-center text-[11px]">
                  <div className="rounded-lg bg-base p-2">
                    <div className="text-muted">上涨板块</div>
                    <div className="mt-0.5 font-mono text-sm font-semibold text-bull">
                      {data.sector_summary.advancing}/{data.sector_summary.total}
                    </div>
                  </div>
                  <div className="rounded-lg bg-base p-2">
                    <div className="text-muted">板块宽度</div>
                    <div className="mt-0.5 font-mono text-sm font-semibold text-foreground">
                      {data.sector_summary.advance_ratio_pct != null ? `${data.sector_summary.advance_ratio_pct}%` : '--'}
                    </div>
                  </div>
                  <div className="rounded-lg bg-base p-2">
                    <div className="text-muted">&gt; MA50 占比</div>
                    <div className="mt-0.5 font-mono text-sm font-semibold text-accent">
                      {breadth?.above_ma50_pct != null ? `${breadth.above_ma50_pct}%` : '--'}
                    </div>
                  </div>
                </div>
              </div>
            </div>

            {/* 2. 四大美股宽基指数条 */}
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              {data.indices.map(idx => {
                const up = (idx.change_pct ?? 0) >= 0
                return (
                  <div key={idx.symbol} className="rounded-xl border border-border bg-surface p-4">
                    <div className="flex items-center justify-between">
                      <span className="font-mono text-sm font-bold text-foreground">{idx.symbol}</span>
                      {up ? <ArrowUpRight className="h-4 w-4 text-bull" /> : <ArrowDownRight className="h-4 w-4 text-bear" />}
                    </div>
                    <div className="mt-0.5 truncate text-[11px] text-muted">{idx.name}</div>
                    <div className="mt-2 flex items-baseline justify-between">
                      <span className="font-mono text-lg font-semibold text-foreground">${fmtNum(idx.last_price)}</span>
                      <span className={cn('font-mono text-xs font-semibold', up ? 'text-bull' : 'text-bear')}>
                        {fmtPct(idx.change_pct)}
                      </span>
                    </div>
                  </div>
                )
              })}
            </div>

            {/* 3. 中部左右分栏：11 大 GICS 行业强弱 + 本地池市场宽度 */}
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
              <div className="rounded-xl border border-border bg-surface p-5 lg:col-span-6">
                <div className="mb-3 flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <BarChart3 className="h-4 w-4 text-accent" />
                    <h2 className="text-sm font-semibold text-foreground">11 大 GICS 行业 SPDR ETF 轮动</h2>
                  </div>
                  <span className="text-[11px] text-muted">
                    涨 {data.sector_summary.advancing} · 跌 {data.sector_summary.declining}
                  </span>
                </div>
                <div className="space-y-2">
                  {sectors.map(sec => {
                    const chg = sec.change_pct ?? 0
                    const widthPct = Math.min(100, Math.max(4, (Math.abs(chg) / maxAbsSec) * 100))
                    const isUp = chg >= 0
                    return (
                      <div key={sec.symbol} className="grid grid-cols-12 items-center gap-2 text-xs">
                        <div className="col-span-4 flex items-center gap-1.5 truncate">
                          <span className="font-mono font-semibold text-foreground">{sec.symbol}</span>
                          <span className="truncate text-muted">{sec.name}</span>
                        </div>
                        <div className="col-span-5">
                          <div className="h-2 w-full overflow-hidden rounded-full bg-base">
                            <div
                              className={cn('h-full rounded-full', isUp ? 'bg-bull' : 'bg-bear')}
                              style={{ width: `${widthPct}%` }}
                            />
                          </div>
                        </div>
                        <div className={cn('col-span-3 text-right font-mono font-semibold', isUp ? 'text-bull' : 'text-bear')}>
                          {fmtPct(sec.change_pct)}
                        </div>
                      </div>
                    )
                  })}
                </div>
              </div>

              {/* 本地美股池市场宽度面板 */}
              <div className="rounded-xl border border-border bg-surface p-5 lg:col-span-6">
                <div className="mb-3 flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <TrendingUp className="h-4 w-4 text-bull" />
                    <h2 className="text-sm font-semibold text-foreground">美股池市场宽度 (Market Breadth)</h2>
                  </div>
                  {breadth?.latest_date && (
                    <span className="font-mono text-[11px] text-muted">
                      截至 {breadth.latest_date} · 样本 {breadth.universe_size} 只
                    </span>
                  )}
                </div>

                {!breadth?.available ? (
                  <div className="flex flex-col items-center justify-center rounded-lg border border-dashed border-border bg-base px-6 py-10 text-center">
                    <Database className="h-7 w-7 text-muted" />
                    <p className="mt-2.5 text-sm font-medium text-foreground">尚未同步本地美股日 K 仓库</p>
                    <p className="mt-1 text-xs text-muted">
                      一键同步美股精选池与复权因子后，即可计算 % Above MA20/MA50、52 周新高新低与历史宽度趋势。
                    </p>
                    <button
                      type="button"
                      onClick={() => syncMut.mutate()}
                      disabled={syncMut.isPending}
                      className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-accent px-4 py-1.5 text-xs font-medium text-white hover:bg-accent/90 disabled:opacity-50"
                    >
                      <Database className="h-3.5 w-3.5" />
                      {syncMut.isPending ? '正在同步…' : '立即一键同步美股池'}
                    </button>
                  </div>
                ) : (
                  <div className="space-y-4">
                    <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                      <div className="rounded-lg bg-base p-3">
                        <div className="text-[11px] text-muted">上涨 / 下跌</div>
                        <div className="mt-1 font-mono text-sm font-semibold">
                          <span className="text-bull">{breadth.advancers}</span>
                          <span className="mx-1 text-muted">/</span>
                          <span className="text-bear">{breadth.decliners}</span>
                        </div>
                      </div>
                      <div className="rounded-lg bg-base p-3">
                        <div className="text-[11px] text-muted">&gt; MA20 占比</div>
                        <div className="mt-1 font-mono text-sm font-semibold text-foreground">
                          {breadth.above_ma20_pct != null ? `${breadth.above_ma20_pct}%` : '--'}
                        </div>
                      </div>
                      <div className="rounded-lg bg-base p-3">
                        <div className="text-[11px] text-muted">&gt; MA50 占比</div>
                        <div className="mt-1 font-mono text-sm font-semibold text-accent">
                          {breadth.above_ma50_pct != null ? `${breadth.above_ma50_pct}%` : '--'}
                        </div>
                      </div>
                      <div className="rounded-lg bg-base p-3">
                        <div className="text-[11px] text-muted">52W 新高 / 新低</div>
                        <div className="mt-1 font-mono text-sm font-semibold">
                          <span className="text-bull">{breadth.new_high_52w}</span>
                          <span className="mx-1 text-muted">/</span>
                          <span className="text-bear">{breadth.new_low_52w}</span>
                        </div>
                      </div>
                    </div>

                    {/* 历史宽度时序表 */}
                    <div className="max-h-72 overflow-y-auto rounded-lg border border-border">
                      <table className="w-full text-left text-xs">
                        <thead className="sticky top-0 bg-elevated text-[11px] text-muted">
                          <tr>
                            <th className="px-3 py-2 font-medium">日期</th>
                            <th className="px-3 py-2 text-right font-medium">SPY</th>
                            <th className="px-3 py-2 text-right font-medium">涨/跌</th>
                            <th className="px-3 py-2 text-right font-medium">&gt;MA20</th>
                            <th className="px-3 py-2 text-right font-medium">&gt;MA50</th>
                            <th className="px-3 py-2 text-right font-medium">新高/新低</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-border/60 font-mono">
                          {[...breadth.history].reverse().map(row => (
                            <tr key={row.date} className="hover:bg-elevated/40">
                              <td className="px-3 py-1.5 text-secondary">{row.date}</td>
                              <td className={cn(
                                'px-3 py-1.5 text-right',
                                (row.spy_ret_pct ?? 0) >= 0 ? 'text-bull' : 'text-bear',
                              )}>
                                {row.spy_ret_pct != null ? fmtPct(row.spy_ret_pct) : '--'}
                              </td>
                              <td className="px-3 py-1.5 text-right">
                                <span className="text-bull">{row.advancers}</span>
                                <span className="text-muted">/</span>
                                <span className="text-bear">{row.decliners}</span>
                              </td>
                              <td className="px-3 py-1.5 text-right text-foreground">
                                {row.above_ma20_pct != null ? `${row.above_ma20_pct}%` : '--'}
                              </td>
                              <td className="px-3 py-1.5 text-right text-accent">
                                {row.above_ma50_pct != null ? `${row.above_ma50_pct}%` : '--'}
                              </td>
                              <td className="px-3 py-1.5 text-right">
                                <span className="text-bull">{row.new_high_52w}</span>
                                <span className="text-muted">/</span>
                                <span className="text-bear">{row.new_low_52w}</span>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}
              </div>
            </div>
          </>
        )}
        </>)}
      </div>
    </div>
  )
}
