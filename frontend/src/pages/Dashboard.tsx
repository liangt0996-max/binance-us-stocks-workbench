/**
 * 美股量化交易总览看板 (OKX 高对比深色设计) — 纯美股数据，零 A 股残留。
 *
 * 模块结构：
 * 1. 顶部美股实时总览条 (美东时钟 / 交易时段 / 四大宽基 SPY·QQQ·DIA·IWM / 11 大 GICS 行业热力图)
 * 2. 美股市场周期 & VIX 恐慌指数摘要卡 (直达 /regime)
 * 3. 三列并排纯美股实时榜单：领涨榜 (Top Gainers) · 领跌榜 (Top Losers) · 成交额活跃榜 (Most Active)
 * 4. 快捷工作流入口 (异动与期权 Max Pain 雷达 · 美股财务三表对比 · 策略回测 · 模拟盘)
 */
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import {
  Activity, ArrowUpRight, BarChart2, Flame, Gauge, Radar,
  RefreshCw, TrendingDown, TrendingUp, Zap,
} from 'lucide-react'
import type { DataStatus } from '@/lib/api'
import { binanceApi, type USMoverRow } from '@/lib/binanceApi'
import { USMarketOverviewStrip } from '@/components/dashboard/USMarketOverviewStrip'
import { CryptoOverviewStrip } from '@/components/dashboard/CryptoOverviewStrip'
import { cn } from '@/lib/cn'

/** 兼容旧后端的预热标志; 同步/自动修复也会使统计暂不可用。 */
export function isDataStatusPending(ds?: DataStatus): boolean {
  return ds?.stats_pending === true || ds?.indicators_ready === false
}

/** 无本地数据判定: enriched/daily 交易日均为 0 才算无数据。 */
export function resolveHasNoData(ds?: DataStatus): boolean {
  if (!ds) return false
  if (isDataStatusPending(ds)) return false
  return (ds.enriched?.trading_days ?? 0) === 0 && (ds.daily?.trading_days ?? 0) === 0
}

function fmtPct(v: number | null | undefined): string {
  if (v == null || Number.isNaN(v)) return '--'
  return `${v >= 0 ? '+' : ''}${v.toFixed(2)}%`
}

function fmtUsd(v: number | null | undefined): string {
  if (v == null || Number.isNaN(v)) return '--'
  const abs = Math.abs(v)
  if (abs >= 1e9) return `$${(v / 1e9).toFixed(2)}B`
  if (abs >= 1e6) return `$${(v / 1e6).toFixed(1)}M`
  if (abs >= 1e3) return `$${(v / 1e3).toFixed(0)}K`
  return `$${v.toFixed(0)}`
}

function MoverRankCard({
  title,
  subtitle,
  icon: Icon,
  iconClass,
  rows,
  loading,
  mode,
}: {
  title: string
  subtitle: string
  icon: typeof TrendingUp
  iconClass: string
  rows: USMoverRow[]
  loading: boolean
  mode: 'pct' | 'vol'
}) {
  return (
    <section className="flex flex-col rounded-xl border border-border bg-surface p-4">
      <div className="mb-3 flex items-center justify-between border-b border-border/70 pb-2.5">
        <div className="flex items-center gap-2">
          <Icon className={cn('h-4 w-4', iconClass)} />
          <h2 className="text-sm font-semibold text-foreground">{title}</h2>
          <span className="text-[11px] text-muted">{subtitle}</span>
        </div>
        <Link
          to="/us-scanner"
          className="inline-flex items-center gap-0.5 text-[11px] text-secondary hover:text-accent"
        >
          全部 <ArrowUpRight className="h-3 w-3" />
        </Link>
      </div>

      {loading ? (
        <div className="flex flex-1 items-center justify-center py-10 text-xs text-muted">
          正在拉取美股实时行情…
        </div>
      ) : rows.length === 0 ? (
        <div className="flex flex-1 items-center justify-center py-10 text-xs text-muted">
          暂无行情数据
        </div>
      ) : (
        <div className="divide-y divide-border/50">
          {rows.map((r, i) => {
            const up = (r.change_pct ?? 0) >= 0
            return (
              <Link
                key={r.symbol}
                to={`/trade?symbol=${encodeURIComponent(r.symbol)}`}
                className="grid grid-cols-12 items-center gap-2 py-2 text-xs transition hover:bg-elevated/50 rounded px-1.5 -mx-1.5"
              >
                <div className="col-span-4 flex items-center gap-2 min-w-0">
                  <span className="w-4 font-mono text-[11px] text-muted">{i + 1}</span>
                  <span className="font-mono font-bold text-foreground">{r.symbol}</span>
                </div>
                <div className="col-span-4 text-right font-mono tabular-nums text-foreground">
                  {r.last_price != null ? `$${r.last_price.toFixed(2)}` : '--'}
                </div>
                <div className="col-span-4 text-right font-mono tabular-nums">
                  {mode === 'vol' ? (
                    <span className="text-secondary">{fmtUsd(r.dollar_volume)}</span>
                  ) : (
                    <span className={cn(
                      'inline-block rounded px-1.5 py-0.5 font-semibold',
                      r.change_pct == null ? 'text-muted' : up ? 'bg-bull/12 text-bull' : 'bg-bear/12 text-bear',
                    )}>
                      {fmtPct(r.change_pct)}
                    </span>
                  )}
                </div>
              </Link>
            )
          })}
        </div>
      )}
    </section>
  )
}

export function Dashboard() {
  const regimeQuery = useQuery({
    queryKey: ['binance', 'market-regime', 30],
    queryFn: () => binanceApi.getMarketRegime(30),
    staleTime: 60_000,
    refetchInterval: 120_000,
  })

  const gainersQuery = useQuery({
    queryKey: ['binance', 'movers', 'core', 'gainers', 8],
    queryFn: () => binanceApi.getMovers({ preset: 'core', sort_by: 'gainers', limit: 8 }),
    staleTime: 30_000,
    refetchInterval: 60_000,
  })

  const losersQuery = useQuery({
    queryKey: ['binance', 'movers', 'core', 'losers', 8],
    queryFn: () => binanceApi.getMovers({ preset: 'core', sort_by: 'losers', limit: 8 }),
    staleTime: 30_000,
    refetchInterval: 60_000,
  })

  const activeQuery = useQuery({
    queryKey: ['binance', 'movers', 'core', 'active', 8],
    queryFn: () => binanceApi.getMovers({ preset: 'core', sort_by: 'active', limit: 8 }),
    staleTime: 30_000,
    refetchInterval: 60_000,
  })

  const regime = regimeQuery.data
  const phase = regime?.phase
  const vix = regime?.vix

  const refreshAll = () => {
    void regimeQuery.refetch()
    void gainersQuery.refetch()
    void losersQuery.refetch()
    void activeQuery.refetch()
  }

  return (
    <div className="mx-auto max-w-[1600px] space-y-4 p-4 md:p-6">
      {/* 1. 顶部 OKX 美股实时总览条（美东时段 + 四大宽基 + 11 大 GICS 行业热力图） */}
      <USMarketOverviewStrip />

      <CryptoOverviewStrip />

      {/* 2. 美股市场周期 & VIX 情绪条 */}
      <section className="rounded-xl border border-border bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex flex-wrap items-center gap-3">
            <div className="flex items-center gap-2">
              <Gauge className="h-4 w-4 text-accent" />
              <span className="text-sm font-semibold text-foreground">美股市场周期</span>
            </div>
            {phase ? (
              <span className={cn(
                'rounded-full border px-2.5 py-0.5 text-xs font-semibold',
                phase.tone === 'bull' ? 'border-bull/30 bg-bull/10 text-bull'
                  : phase.tone === 'bear' ? 'border-bear/30 bg-bear/10 text-bear'
                    : phase.tone === 'warning' ? 'border-warning/30 bg-warning/10 text-warning'
                      : 'border-accent/30 bg-accent/10 text-accent',
              )}>
                {phase.label} · {phase.score}/100
              </span>
            ) : (
              <span className="text-xs text-muted">加载中…</span>
            )}
            <div className="flex items-center gap-2 rounded-lg border border-border bg-base px-3 py-1 text-xs">
              <Activity className="h-3.5 w-3.5 text-warning" />
              <span className="text-muted">VIX</span>
              <span className="font-mono font-bold text-foreground">
                {vix?.last_price != null ? vix.last_price.toFixed(2) : '--'}
              </span>
              {vix?.zone?.label && <span className="text-[11px] text-secondary">({vix.zone.label})</span>}
            </div>
            {regime?.sector_summary && (
              <div className="hidden items-center gap-2 text-xs text-secondary sm:flex">
                <span>板块宽度:</span>
                <span className="font-mono font-semibold text-bull">{regime.sector_summary.advancing} 涨</span>
                <span className="text-muted">/</span>
                <span className="font-mono font-semibold text-bear">{regime.sector_summary.declining} 跌</span>
              </div>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={refreshAll}
              className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-elevated px-3 py-1.5 text-xs text-secondary hover:text-foreground"
            >
              <RefreshCw className={cn('h-3.5 w-3.5', (regimeQuery.isFetching || gainersQuery.isFetching) && 'animate-spin')} />
              刷新看板
            </button>
            <Link
              to="/regime"
              className="inline-flex items-center gap-1 rounded-lg border border-accent/40 bg-accent/10 px-3 py-1.5 text-xs font-medium text-accent hover:bg-accent/20"
            >
              深度市场宽度 <ArrowUpRight className="h-3.5 w-3.5" />
            </Link>
          </div>
        </div>
        {phase && (
          <p className="mt-2.5 text-xs text-secondary">
            <span className="font-medium text-foreground">策略应对：</span>{phase.action}
          </p>
        )}
      </section>

      {/* 3. 三列纯美股实时榜单 */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <MoverRankCard
          title="美股领涨榜"
          subtitle="TOP 8"
          icon={TrendingUp}
          iconClass="text-bull"
          rows={gainersQuery.data?.rows ?? []}
          loading={gainersQuery.isLoading}
          mode="pct"
        />
        <MoverRankCard
          title="美股领跌榜"
          subtitle="TOP 8"
          icon={TrendingDown}
          iconClass="text-bear"
          rows={losersQuery.data?.rows ?? []}
          loading={losersQuery.isLoading}
          mode="pct"
        />
        <MoverRankCard
          title="美股成交活跃榜"
          subtitle="USD 成交额"
          icon={Flame}
          iconClass="text-warning"
          rows={activeQuery.data?.rows ?? []}
          loading={activeQuery.isLoading}
          mode="vol"
        />
      </div>

      {/* 4. 快捷量化工作流入口 */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {[
          { to: '/trade', icon: Zap, title: '币安美股 / 期权实盘', desc: 'USDC 结算 · T+0 · 24×5 · 策略自动跟单风控' },
          { to: '/us-scanner', icon: Radar, title: '异动跳空 & 期权 Max Pain', desc: '盘前跳空扫描 · Unusual Options Activity · 盘后简报' },
          { to: '/financials', icon: BarChart2, title: '美股免费财务三表', desc: 'yfinance 季报三表 · 估值指标 · 最多 4 股横向对比' },
          { to: '/backtest', icon: TrendingUp, title: '策略回测 (SPY 基准)', desc: '美股 T+0 零印花税回测 · 因子挖掘 · 模拟盘验证' },
        ].map(card => {
          const Icon = card.icon
          return (
            <Link
              key={card.to}
              to={card.to}
              className="group rounded-xl border border-border bg-surface p-4 transition hover:border-accent/50 hover:bg-elevated/40"
            >
              <div className="flex items-center justify-between">
                <Icon className="h-4 w-4 text-accent" />
                <ArrowUpRight className="h-3.5 w-3.5 text-muted transition group-hover:text-accent" />
              </div>
              <div className="mt-2.5 text-sm font-semibold text-foreground">{card.title}</div>
              <div className="mt-1 text-xs text-muted">{card.desc}</div>
            </Link>
          )
        })}
      </div>
    </div>
  )
}
