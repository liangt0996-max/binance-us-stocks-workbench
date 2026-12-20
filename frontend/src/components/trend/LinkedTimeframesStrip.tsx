import { useMemo } from 'react'
import { useQueries } from '@tanstack/react-query'
import { Layers, ShieldCheck } from 'lucide-react'
import {
  computeTrendStructure,
  filterLookaheadSafeBars,
  type OhlcvBar,
} from '@/lib/trendEngine'
import type { UnifiedMarket } from '@/lib/assetCatalog'
import { cn } from '@/lib/cn'

interface LinkedTimeframesStripProps {
  symbol: string
  market: UnifiedMarket
  activeInterval: string
  replayCutoffSec: number | null
  onSelectInterval: (interval: string) => void
}

const LINKED_TFS = [
  { id: '1h', label: '1H 短线结构' },
  { id: '4h', label: '4H 波段结构' },
  { id: '1d', label: '1D 主趋势' },
] as const

async function fetchTfBars(
  symbol: string,
  market: UnifiedMarket,
  interval: string,
): Promise<OhlcvBar[]> {
  const res = await fetch(
    `/api/equity-audit/klines?symbol=${encodeURIComponent(symbol)}&market=${market}&interval=${interval}&limit=160`,
  )
  if (!res.ok) return []
  const data = (await res.json()) as { bars?: OhlcvBar[] }
  return data.bars ?? []
}

function fmtP(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return '--'
  if (Math.abs(v) >= 1000) return v.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  if (Math.abs(v) >= 1) return v.toFixed(2)
  return v.toFixed(4)
}

export function LinkedTimeframesStrip({
  symbol,
  market,
  activeInterval,
  replayCutoffSec,
  onSelectInterval,
}: LinkedTimeframesStripProps) {
  const queries = useQueries({
    queries: LINKED_TFS.map(tf => ({
      queryKey: ['linked-tf', market, symbol, tf.id],
      queryFn: () => fetchTfBars(symbol, market, tf.id),
      staleTime: 45_000,
      retry: 1,
    })),
  })

  const cards = useMemo(() => {
    return LINKED_TFS.map((tf, idx) => {
      const rawBars = queries[idx]?.data ?? []
      const safeBars = filterLookaheadSafeBars(rawBars, tf.id, replayCutoffSec)
      const structure = computeTrendStructure(safeBars, 3, market, tf.id)
      const last = safeBars[safeBars.length - 1]
      const prev = safeBars[safeBars.length - 2]
      const pct = last && prev && prev.close > 0 ? ((last.close - prev.close) / prev.close) * 100 : null
      return {
        tf,
        loading: queries[idx]?.isLoading ?? false,
        barCount: safeBars.length,
        lastClose: last?.close ?? null,
        pct,
        structure,
      }
    })
  }, [queries, replayCutoffSec, market])

  return (
    <div className="border-b border-border bg-base/75 px-3 py-2">
      <div className="mb-1.5 flex items-center justify-between text-[10.5px] text-secondary">
        <div className="flex items-center gap-1.5">
          <Layers className="h-3.5 w-3.5 text-accent" />
          <span className="font-semibold text-foreground">多周期联动（1H / 4H / 1D）</span>
          <span className="text-muted">点击卡片切换主图周期</span>
        </div>
        {replayCutoffSec != null && (
          <span className="inline-flex items-center gap-1 rounded border border-amber-500/40 bg-amber-500/10 px-1.5 py-0.5 font-mono text-[10px] text-amber-300">
            <ShieldCheck className="h-3 w-3" />
            防未来函数已锁死（仅统计已收盘高周期 K 线）
          </span>
        )}
      </div>

      <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
        {cards.map(({ tf, loading, barCount, lastClose, pct, structure }) => {
          const isCurrent = activeInterval === tf.id
          return (
            <button
              key={tf.id}
              type="button"
              onClick={() => onSelectInterval(tf.id)}
              className={cn(
                'flex flex-col gap-1 rounded-lg border px-2.5 py-2 text-left transition',
                isCurrent
                  ? 'border-accent/55 bg-accent/10 shadow-sm'
                  : 'border-border bg-surface/90 hover:border-accent/35 hover:bg-elevated/60',
              )}
            >
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5">
                  <span className="font-mono text-xs font-bold text-foreground">{tf.label}</span>
                  <span
                    className={cn(
                      'rounded border px-1.5 py-0.5 text-[10px] font-semibold',
                      structure.bias === '偏多'
                        ? 'border-bull/40 bg-bull/10 text-bull'
                        : structure.bias === '偏空'
                          ? 'border-danger/40 bg-danger/10 text-danger'
                          : 'border-border bg-elevated text-secondary',
                    )}
                  >
                    {structure.bias}
                  </span>
                </div>
                <span className="font-mono text-[11px] font-semibold text-foreground">
                  {loading ? '...' : fmtP(lastClose)}
                </span>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-1.5 text-[10.5px]">
                <div className="flex items-center gap-1.5">
                  <span className="rounded border border-sky-500/35 bg-sky-500/10 px-1.5 py-0.5 text-[10px] text-sky-300">
                    {structure.regime.stateLabel}
                    {structure.regime.adx != null ? ` ADX ${structure.regime.adx.toFixed(0)}` : ''}
                  </span>
                  <span className="font-mono text-[10px] text-secondary">
                    {structure.rvol.ratio != null ? `RVOL ${structure.rvol.ratio.toFixed(2)}x` : 'RVOL --'}
                  </span>
                </div>
                <span
                  className={cn(
                    'font-mono text-[10px]',
                    pct == null ? 'text-muted' : pct >= 0 ? 'text-bull' : 'text-danger',
                  )}
                >
                  {pct == null ? `${barCount}K` : `${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%`}
                </span>
              </div>
            </button>
          )
        })}
      </div>
    </div>
  )
}
