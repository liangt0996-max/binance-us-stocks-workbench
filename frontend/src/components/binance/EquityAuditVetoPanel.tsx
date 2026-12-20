import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react'
import {
  getEquityAuditHealth,
  runEquityVetoCheck,
  type VetoDecision,
  type VetoItem,
} from '@/api/equityAuditApi'
import { cn } from '@/lib/cn'

interface EquityAuditVetoPanelProps {
  symbol: string
  portfolioSymbols?: string[]
}

const DECISION_STYLE: Record<
  VetoDecision,
  { badge: string; label: string; mult: string }
> = {
  PASS: {
    badge: 'border-bull/35 bg-bull/10 text-bull',
    label: 'PASS · 放行',
    mult: '1.0x',
  },
  DOWNGRADE: {
    badge: 'border-amber-500/35 bg-amber-500/10 text-amber-400',
    label: 'DOWNGRADE · 降权',
    mult: '0.5x',
  },
  PAUSE: {
    badge: 'border-danger/45 bg-danger/15 text-danger',
    label: 'PAUSE · 暂停',
    mult: '0.0x',
  },
}

export function EquityAuditVetoPanel({
  symbol,
  portfolioSymbols = [],
}: EquityAuditVetoPanelProps) {
  const [expanded, setExpanded] = useState(false)
  const [checkOndo, setCheckOndo] = useState(false)
  const [batchResults, setBatchResults] = useState<VetoItem[] | null>(null)

  const healthQuery = useQuery({
    queryKey: ['equity-audit', 'health'],
    queryFn: getEquityAuditHealth,
    staleTime: 60_000,
    retry: false,
  })

  const cachedVetoQuery = useQuery({
    queryKey: ['equity-audit', 'veto-offline', symbol],
    queryFn: () =>
      runEquityVetoCheck({
        tickers: [symbol],
        offline_only: true,
        lookback_days: 14,
      }),
    enabled: Boolean(symbol),
    staleTime: 30_000,
    retry: false,
  })

  const liveScanMut = useMutation({
    mutationFn: (tickers: string[]) =>
      runEquityVetoCheck({
        tickers,
        offline_only: false,
        lookback_days: 14,
        check_ondo_liquidity: checkOndo,
        notional_usdt: 1000,
      }),
    onSuccess: data => {
      setBatchResults(data.items)
      setExpanded(true)
      void healthQuery.refetch()
    },
  })

  const activeItems: VetoItem[] =
    batchResults && batchResults.some(i => i.ticker === symbol.toUpperCase())
      ? batchResults
      : (cachedVetoQuery.data?.items ?? [])

  const currentItem =
    activeItems.find(i => i.ticker === symbol.toUpperCase()) ?? activeItems[0]

  const decision: VetoDecision = currentItem?.decision ?? 'PASS'
  const style = DECISION_STYLE[decision]
  const batchTickers = Array.from(
    new Set([symbol, ...portfolioSymbols].map(t => t.toUpperCase().trim()).filter(Boolean)),
  )

  return (
    <div className="rounded-xl border border-border bg-surface shadow-[inset_0_1px_0_rgba(255,255,255,0.05)]">
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5">
        <button
          type="button"
          onClick={() => setExpanded(v => !v)}
          className="flex items-center gap-2 text-left"
        >
          {decision === 'PAUSE' ? (
            <ShieldAlert className="h-4 w-4 text-danger" />
          ) : decision === 'DOWNGRADE' ? (
            <AlertTriangle className="h-4 w-4 text-amber-400" />
          ) : (
            <ShieldCheck className="h-4 w-4 text-bull" />
          )}
          <span className="text-xs font-semibold text-foreground">
            基本面排雷闸门 (Veto Gate)
          </span>
          <span
            className={cn(
              'rounded-md border px-2 py-0.5 font-mono text-[10px] font-semibold',
              style.badge,
            )}
          >
            {style.label} ({style.mult})
          </span>
          {healthQuery.data && (
            <span className="hidden font-mono text-[11px] text-muted sm:inline">
              · {healthQuery.data.sec.registry_tickers} 标的 / {healthQuery.data.sec.filings} 条披露缓存
            </span>
          )}
          {expanded ? (
            <ChevronUp className="h-3.5 w-3.5 text-muted" />
          ) : (
            <ChevronDown className="h-3.5 w-3.5 text-muted" />
          )}
        </button>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setCheckOndo(v => !v)}
            className={cn(
              'inline-flex items-center gap-1.5 rounded-md border px-2 py-1 text-[11px] transition',
              checkOndo
                ? 'border-accent/40 bg-accent/15 text-accent font-medium'
                : 'border-border bg-base text-muted hover:text-foreground',
            )}
          >
            <span className={cn('h-1.5 w-1.5 rounded-full', checkOndo ? 'bg-accent' : 'bg-muted')} />
            <span>Ondo 滑点</span>
          </button>
          <button
            type="button"
            disabled={liveScanMut.isPending || !symbol}
            onClick={() => liveScanMut.mutate([symbol])}
            className="inline-flex h-7 items-center gap-1.5 rounded-md border border-border bg-elevated px-2.5 text-[11px] font-medium text-foreground transition hover:border-accent/50 disabled:opacity-50"
          >
            <RefreshCw className={cn('h-3 w-3', liveScanMut.isPending && 'animate-spin')} />
            <span>扫 {symbol} SEC</span>
          </button>
          {batchTickers.length > 1 && (
            <button
              type="button"
              disabled={liveScanMut.isPending}
              onClick={() => liveScanMut.mutate(batchTickers)}
              className="inline-flex h-7 items-center rounded-md border border-accent/40 bg-accent/10 px-2.5 text-[11px] font-semibold text-accent transition hover:bg-accent/20 disabled:opacity-50"
            >
              扫全部持仓 ({batchTickers.length})
            </button>
          )}
        </div>
      </div>

      {expanded && (
        <div className="space-y-3 border-t border-border/70 px-4 py-3 text-xs">
          {liveScanMut.isError && (
            <div className="rounded-lg border border-danger/40 bg-danger/10 px-3 py-2 text-danger">
              SEC/流动性扫描异常: {(liveScanMut.error as Error).message}
            </div>
          )}

          {activeItems.length === 0 ? (
            <div className="text-muted">暂无排雷记录，点击上方按钮触发实时 SEC 水位线扫描。</div>
          ) : (
            activeItems.map(item => {
              const st = DECISION_STYLE[item.decision]
              return (
                <div
                  key={item.ticker}
                  className="rounded-lg border border-border/80 bg-elevated/35 p-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="font-mono font-bold text-foreground">
                        {item.ticker}
                      </span>
                      <span
                        className={cn(
                          'rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold',
                          st.badge,
                        )}
                      >
                        {st.label} · 权重乘数 {item.weight_multiplier}x
                      </span>
                      <span className="font-mono text-[11px] text-muted">
                        SEC: {item.sec_severity} · 回执 {item.receipt_count} 条
                      </span>
                    </div>
                    {item.liquidity && (
                      <span className="font-mono text-[11px] text-secondary">
                        Ondo 往返: {item.liquidity.roundtrip_cost_bps != null ? `${item.liquidity.roundtrip_cost_bps} bps` : '无路由'} ({item.liquidity.status})
                      </span>
                    )}
                  </div>

                  <ul className="mt-2 space-y-1 text-[11px] text-secondary">
                    {item.reasons.map((r, idx) => (
                      <li key={idx} className="flex items-start gap-1.5">
                        <CheckCircle2 className="mt-0.5 h-3 w-3 shrink-0 text-accent/70" />
                        <span>{r}</span>
                      </li>
                    ))}
                  </ul>

                  {item.sec_alerts.length > 0 && (
                    <div className="mt-2.5 space-y-1.5 border-t border-border/60 pt-2">
                      <div className="text-[10px] font-semibold uppercase tracking-wide text-muted">
                        近 14 日 SEC 法定披露 ({item.sec_alerts.length})
                      </div>
                      {item.sec_alerts.slice(0, 5).map(a => (
                        <div
                          key={a.accession_number}
                          className="flex flex-wrap items-center justify-between gap-2 text-[11px]"
                        >
                          <div className="flex items-center gap-1.5">
                            <span
                              className={cn(
                                'rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold',
                                a.severity === 'RED'
                                  ? 'bg-danger/15 text-danger'
                                  : a.severity === 'YELLOW'
                                    ? 'bg-amber-500/15 text-amber-400'
                                    : 'bg-elevated text-muted',
                              )}
                            >
                              {a.form}
                            </span>
                            <span className="text-foreground">{a.reason}</span>
                          </div>
                          <a
                            href={a.source_url}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 font-mono text-[10px] text-accent hover:underline"
                          >
                            <span>{a.acceptance_datetime.slice(0, 10)}</span>
                            <ExternalLink className="h-3 w-3" />
                          </a>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )
            })
          )}
        </div>
      )}
    </div>
  )
}
