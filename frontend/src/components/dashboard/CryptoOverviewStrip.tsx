/**
 * 看板页「加密多策略模拟盘总览条」
 * 汇总全部独立加密子账户总权益、盈亏、持仓数、BTC 1H 状态机、5 源健康灯与信号胜率计分卡。
 */
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import {
  Activity, AlertTriangle, ArrowUpRight, Coins, Gauge, Radio, Trophy,
} from 'lucide-react'
import { binanceCryptoApi } from '@/api/binanceCryptoApi'
import { cn } from '@/lib/cn'

function fmtUsdt(v: number | null | undefined): string {
  if (v == null || Number.isNaN(v)) return '--'
  return `$${v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

function fmtPct(v: number | null | undefined): string {
  if (v == null || Number.isNaN(v)) return '--'
  return `${v >= 0 ? '+' : ''}${v.toFixed(2)}%`
}

export function CryptoOverviewStrip() {
  const acctsQ = useQuery({
    queryKey: ['binance-crypto', 'paper-accounts', 'dashboard'],
    queryFn: () => binanceCryptoApi.listPaperAccounts(),
    staleTime: 30_000,
    refetchInterval: 60_000,
  })
  const regimeQ = useQuery({
    queryKey: ['binance-crypto', 'market-regime', 'BTC-USDT', '1h'],
    queryFn: () => binanceCryptoApi.getMarketRegime('BTC-USDT', '1h'),
    staleTime: 60_000,
  })
  const feedQ = useQuery({
    queryKey: ['binance-crypto', 'feeds-health', 'dashboard'],
    queryFn: () => binanceCryptoApi.getFeedsHealth(false),
    staleTime: 60_000,
  })
  const scoreQ = useQuery({
    queryKey: ['binance-crypto', 'scorecard', 'dashboard'],
    queryFn: () => binanceCryptoApi.getSignalScorecard(),
    staleTime: 60_000,
  })

  const accounts = acctsQ.data?.accounts ?? []
  const totals = acctsQ.data?.totals
  const mismatchCount = accounts.filter(a => a.preset_mismatch || a.ledger_strategy_mismatch).length
  const regime = regimeQ.data
  const feeds = feedQ.data
  const h24 = scoreQ.data?.horizons?.['24h']
  const h4 = scoreQ.data?.horizons?.['4h']
  const h1 = scoreQ.data?.horizons?.['1h']

  const totalPnl = (totals?.unrealized_pnl_usdt ?? 0) + (totals?.realized_pnl_usdt ?? 0)
  const totalRet = totals?.total_return_pct ?? 0

  return (
    <section className="rounded-xl border border-amber-500/25 bg-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border/70 pb-3">
        <div className="flex items-center gap-2">
          <Coins className="h-4 w-4 text-amber-400" />
          <h2 className="text-sm font-semibold text-foreground">加密多策略模拟盘总览</h2>
          <span className="rounded bg-amber-500/10 px-1.5 py-0.5 font-mono text-[10px] text-amber-400">
            {accounts.length} 个独立策略账户
          </span>
          {mismatchCount > 0 && (
            <Link
              to="/paper"
              className="inline-flex items-center gap-1 rounded border border-danger/40 bg-danger/10 px-1.5 py-0.5 text-[10px] font-medium text-danger"
            >
              <AlertTriangle className="h-3 w-3" />
              {mismatchCount} 个账户需修复串号
            </Link>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2 text-[11px]">
          <Link
            to="/regime"
            className="inline-flex items-center gap-1 rounded-md border border-border bg-elevated/50 px-2 py-0.5 text-secondary hover:text-foreground"
            title="前往市场环境查看 BTC 多周期状态机"
          >
            <Gauge className="h-3 w-3 text-amber-400" />
            <span>
              BTC 1H: {regime?.state ? regime.state.toUpperCase() : '--'}
              {regime?.adx != null ? ` (ADX ${regime.adx.toFixed(1)})` : ''}
            </span>
          </Link>

          <span className="inline-flex items-center gap-1 rounded-md border border-border bg-elevated/50 px-2 py-0.5 text-secondary">
            <Radio
              className={cn(
                'h-3 w-3',
                feeds && feeds.healthy_count === feeds.total_count
                  ? 'text-bull'
                  : feeds && feeds.healthy_count > 0
                    ? 'text-warning'
                    : 'text-muted',
              )}
            />
            <span>
              数据源 {feeds ? `${feeds.healthy_count}/${feeds.total_count}` : '--'}
              {feeds?.proxy?.detected ? ' · 代理' : ''}
            </span>
          </span>

          <Link
            to="/paper"
            className="inline-flex items-center gap-0.5 font-medium text-amber-400 hover:underline"
          >
            进入模拟盘 <ArrowUpRight className="h-3 w-3" />
          </Link>
        </div>
      </div>

      {/* 核心 KPI 行 */}
      <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="rounded-lg border border-border/60 bg-elevated/35 px-3 py-2">
          <div className="text-[10px] text-muted">加密模拟盘总权益</div>
          <div className="mt-0.5 font-mono text-base font-bold tabular-nums text-foreground">
            {acctsQ.isLoading ? '加载中…' : fmtUsdt(totals?.equity_usdt)}
          </div>
        </div>
        <div className="rounded-lg border border-border/60 bg-elevated/35 px-3 py-2">
          <div className="text-[10px] text-muted">累计总盈亏 / 收益率</div>
          <div
            className={cn(
              'mt-0.5 font-mono text-sm font-bold tabular-nums',
              totalPnl >= 0 ? 'text-bull' : 'text-bear',
            )}
          >
            {acctsQ.isLoading ? '--' : `${totalPnl >= 0 ? '+' : ''}${fmtUsdt(totalPnl)} (${fmtPct(totalRet)})`}
          </div>
        </div>
        <div className="rounded-lg border border-border/60 bg-elevated/35 px-3 py-2">
          <div className="text-[10px] text-muted">当前总持仓 / 累计成交</div>
          <div className="mt-0.5 font-mono text-sm font-semibold tabular-nums text-foreground">
            {totals?.positions_count ?? 0} 笔持仓 · {totals?.trades_count ?? 0} 笔成交
          </div>
        </div>
        <div className="rounded-lg border border-border/60 bg-elevated/35 px-3 py-2">
          <div className="flex items-center gap-1 text-[10px] text-muted">
            <Trophy className="h-3 w-3 text-amber-400" />
            信号计分卡胜率 (1h/4h/24h)
          </div>
          <div className="mt-0.5 font-mono text-xs font-semibold tabular-nums text-foreground">
            {h1?.settled_count ? `${h1.win_rate_pct}%` : '--'} / {h4?.settled_count ? `${h4.win_rate_pct}%` : '--'} /{' '}
            {h24?.settled_count ? `${h24.win_rate_pct}%` : '--'}
          </div>
        </div>
      </div>

      {/* 各子账户快览 */}
      {accounts.length > 0 && (
        <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
          {accounts.slice(0, 8).map(acct => {
            const ret = acct.total_return_pct ?? 0
            const hasIssue = Boolean(acct.preset_mismatch || acct.ledger_strategy_mismatch)
            return (
              <Link
                key={acct.account_id}
                to="/paper"
                className={cn(
                  'flex items-center justify-between rounded-lg border px-3 py-2 text-xs transition hover:bg-elevated/60',
                  hasIssue ? 'border-danger/40 bg-danger/5' : 'border-border/60 bg-base/50',
                )}
              >
                <div className="min-w-0 pr-2">
                  <div className="flex items-center gap-1.5 truncate font-medium text-foreground">
                    <Activity className={cn('h-3 w-3 shrink-0', acct.running ? 'text-bull' : 'text-muted')} />
                    <span className="truncate">{acct.name || acct.account_id}</span>
                  </div>
                  <div className="mt-0.5 truncate font-mono text-[10px] text-muted">
                    {acct.positions_count} 仓 · {acct.leverage}x · {acct.interval}
                  </div>
                </div>
                <div className="shrink-0 text-right font-mono tabular-nums">
                  <div className="text-xs font-semibold text-foreground">{fmtUsdt(acct.equity_usdt)}</div>
                  <div className={cn('text-[10px] font-semibold', ret >= 0 ? 'text-bull' : 'text-bear')}>
                    {fmtPct(ret)}
                  </div>
                </div>
              </Link>
            )
          })}
        </div>
      )}
    </section>
  )
}
