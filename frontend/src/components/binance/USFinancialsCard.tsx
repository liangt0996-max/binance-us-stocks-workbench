import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { BarChart2, ChevronDown, ChevronUp } from 'lucide-react'
import { binanceApi } from '@/lib/binanceApi'

function fmtCap(v: number | null | undefined): string {
  if (v == null || Number.isNaN(v)) return '--'
  if (Math.abs(v) >= 1e12) return `$${(v / 1e12).toFixed(2)}T`
  if (Math.abs(v) >= 1e9) return `$${(v / 1e9).toFixed(2)}B`
  if (Math.abs(v) >= 1e6) return `$${(v / 1e6).toFixed(2)}M`
  return `$${v.toFixed(0)}`
}

function fmtRatio(v: number | null | undefined, digits = 2): string {
  if (v == null || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

function fmtPct(v: number | null | undefined): string {
  if (v == null || Number.isNaN(v)) return '--'
  return `${(v * 100).toFixed(2)}%`
}

export function USFinancialsCard({ symbol }: { symbol: string }) {
  const [open, setOpen] = useState(false)
  const query = useQuery({
    queryKey: ['binance', 'financials', symbol],
    queryFn: () => binanceApi.getFinancials(symbol),
    enabled: open && Boolean(symbol),
    staleTime: 10 * 60_000,
  })

  const data = query.data
  const m = data?.metrics ?? {}

  return (
    <div className="rounded-xl border border-border bg-surface">
      <button
        type="button"
        onClick={() => setOpen(v => !v)}
        className="flex w-full items-center justify-between px-4 py-2.5 text-left text-xs font-medium text-foreground transition hover:bg-elevated/50"
      >
        <span className="flex items-center gap-2">
          <BarChart2 className="h-3.5 w-3.5 text-accent" />
          <span>{symbol} 基本面估值与季报财务摘要</span>
          {data?.sector && <span className="rounded bg-elevated px-1.5 py-0.5 text-[10px] text-muted">{data.sector}</span>}
        </span>
        {open ? <ChevronUp className="h-4 w-4 text-muted" /> : <ChevronDown className="h-4 w-4 text-muted" />}
      </button>

      {open && (
        <div className="border-t border-border p-4 text-xs">
          {query.isLoading ? (
            <div className="py-4 text-center text-muted">正在加载 {symbol} 财务与估值数据…</div>
          ) : query.isError ? (
            <div className="py-4 text-center text-danger">加载财务数据失败</div>
          ) : (
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                <div className="rounded-lg bg-base p-2">
                  <div className="text-[11px] text-muted">总市值</div>
                  <div className="mt-0.5 font-mono font-semibold text-foreground">{fmtCap(m.marketCap)}</div>
                </div>
                <div className="rounded-lg bg-base p-2">
                  <div className="text-[11px] text-muted">PE (TTM / Forward)</div>
                  <div className="mt-0.5 font-mono font-semibold text-foreground">
                    {fmtRatio(m.trailingPE)} / {fmtRatio(m.forwardPE)}
                  </div>
                </div>
                <div className="rounded-lg bg-base p-2">
                  <div className="text-[11px] text-muted">ROE / 毛利率</div>
                  <div className="mt-0.5 font-mono font-semibold text-foreground">
                    {fmtPct(m.returnOnEquity)} / {fmtPct(m.grossMargins)}
                  </div>
                </div>
                <div className="rounded-lg bg-base p-2">
                  <div className="text-[11px] text-muted">营收增速 / 净利率</div>
                  <div className="mt-0.5 font-mono font-semibold text-foreground">
                    {fmtPct(m.revenueGrowth)} / {fmtPct(m.profitMargins)}
                  </div>
                </div>
              </div>

              {(data?.quarterly_income?.length ?? 0) > 0 && (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-[11px]">
                    <thead className="border-b border-border text-muted">
                      <tr>
                        <th className="py-1.5 pr-3">季报期</th>
                        <th className="py-1.5 pr-3">总营收 (Total Revenue)</th>
                        <th className="py-1.5 pr-3">毛利润 (Gross Profit)</th>
                        <th className="py-1.5">净利润 (Net Income)</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border/50 font-mono">
                      {(data?.quarterly_income ?? []).map(row => (
                        <tr key={String(row.period)}>
                          <td className="py-1.5 pr-3 text-muted">{String(row.period)}</td>
                          <td className="py-1.5 pr-3">{fmtCap(row['Total Revenue'] as number | undefined)}</td>
                          <td className="py-1.5 pr-3">{fmtCap(row['Gross Profit'] as number | undefined)}</td>
                          <td className="py-1.5">{fmtCap(row['Net Income'] as number | undefined)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
