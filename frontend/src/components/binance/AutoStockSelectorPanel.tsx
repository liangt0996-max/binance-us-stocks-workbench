import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import {
  CheckCircle2,
  Play,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  TrendingUp,
} from 'lucide-react'
import {
  runAutoStockSelect,
  syncAutoSelectToPaper,
  type AutoSelectResponse,
} from '@/api/equityAuditApi'
import { cn } from '@/lib/cn'

interface AutoStockSelectorPanelProps {
  onSynced?: () => void
}

export function AutoStockSelectorPanel({ onSynced }: AutoStockSelectorPanelProps) {
  const [topN, setTopN] = useState(8)
  const [kindFilter, setKindFilter] = useState<'ALL' | '股票' | '基金'>('ALL')
  const [cashReservePct, setCashReservePct] = useState(15)
  const [maxSingleWeightPct, setMaxSingleWeightPct] = useState(20)
  const [runSecScan, setRunSecScan] = useState(false)
  const [checkOndo, setCheckOndo] = useState(false)
  const [result, setResult] = useState<AutoSelectResponse | null>(null)
  const [syncNotice, setSyncNotice] = useState<string | null>(null)

  const selectMut = useMutation({
    mutationFn: () =>
      runAutoStockSelect({
        top_n: topN,
        kind_filter: kindFilter,
        cash_reserve_pct: cashReservePct,
        max_single_weight_pct: maxSingleWeightPct,
        run_sec_scan: runSecScan,
        check_ondo_liquidity: checkOndo,
      }),
    onSuccess: data => {
      setResult(data)
      setSyncNotice(null)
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
      const fills = data.rebalance?.fills_count ?? 0
      setSyncNotice(
        `已将 ${data.selection.selected_count} 只自动选股目标权重（总权益 ${data.selection.total_equity_weight_pct}% / 现金 ${data.selection.cash_reserve_pct}%）同步到 24×7 美股模拟盘（成交 ${fills} 笔）`,
      )
      onSynced?.()
    },
  })

  const busy = selectMut.isPending || syncMut.isPending
  const errMsg =
    (selectMut.error as Error | null)?.message ||
    (syncMut.error as Error | null)?.message ||
    null

  return (
    <div className="rounded-lg border border-emerald-500/35 bg-surface p-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Sparkles className="h-4 w-4 text-emerald-400" />
          <span className="text-xs font-semibold text-foreground">
            Aura 美股全池自动选股引擎（479 池动量初筛 + SEC 排雷 + 反波动率配权）
          </span>
          {result && (
            <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 font-mono text-[10px] text-emerald-400">
              基线 {result.as_of_day} · 扫描 {result.scanned_count}/{result.universe_total}
            </span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={() => selectMut.mutate()}
            className="inline-flex h-8 items-center gap-1.5 rounded-md bg-emerald-600 px-3 text-xs font-semibold text-white transition hover:bg-emerald-500 disabled:opacity-50"
          >
            {selectMut.isPending ? (
              <RefreshCw className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Play className="h-3.5 w-3.5" />
            )}
            <span>一键执行自动选股</span>
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => syncMut.mutate()}
            className="inline-flex h-8 items-center gap-1.5 rounded-md border border-accent/50 bg-accent/15 px-3 text-xs font-semibold text-accent transition hover:bg-accent/25 disabled:opacity-50"
          >
            {syncMut.isPending ? (
              <RefreshCw className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <TrendingUp className="h-3.5 w-3.5" />
            )}
            <span>选股并同步模拟盘调仓</span>
          </button>
        </div>
      </div>

      {/* Controls */}
      <div className="flex flex-wrap items-center gap-3 rounded-md border border-border/70 bg-base/50 px-3 py-2 text-xs">
        <label className="flex items-center gap-1.5 text-muted">
          <span>选股数</span>
          <input
            type="number"
            min={1}
            max={20}
            value={topN}
            onChange={e => setTopN(Math.max(1, Math.min(20, Number(e.target.value) || 8)))}
            className="w-14 rounded border border-border bg-surface px-1.5 py-0.5 font-mono text-foreground"
          />
        </label>
        <label className="flex items-center gap-1.5 text-muted">
          <span>池类别</span>
          <select
            value={kindFilter}
            onChange={e => setKindFilter(e.target.value as 'ALL' | '股票' | '基金')}
            className="rounded border border-border bg-surface px-2 py-0.5 text-foreground"
          >
            <option value="ALL">全部 (股票+ETF)</option>
            <option value="股票">仅美股正股</option>
            <option value="基金">仅 ETF 基金</option>
          </select>
        </label>
        <label className="flex items-center gap-1.5 text-muted">
          <span>现金保留%</span>
          <input
            type="number"
            min={0}
            max={80}
            value={cashReservePct}
            onChange={e => setCashReservePct(Math.max(0, Math.min(80, Number(e.target.value) || 0)))}
            className="w-14 rounded border border-border bg-surface px-1.5 py-0.5 font-mono text-foreground"
          />
        </label>
        <label className="flex items-center gap-1.5 text-muted">
          <span>单仓上限%</span>
          <input
            type="number"
            min={5}
            max={50}
            value={maxSingleWeightPct}
            onChange={e => setMaxSingleWeightPct(Math.max(5, Math.min(50, Number(e.target.value) || 20)))}
            className="w-14 rounded border border-border bg-surface px-1.5 py-0.5 font-mono text-foreground"
          />
        </label>
        <label className="flex cursor-pointer items-center gap-1.5 text-muted">
          <input
            type="checkbox"
            checked={runSecScan}
            onChange={e => setRunSecScan(e.target.checked)}
            className="h-3.5 w-3.5 accent-emerald-500"
          />
          <span>联网扫 SEC 排雷</span>
        </label>
        <label className="flex cursor-pointer items-center gap-1.5 text-muted">
          <input
            type="checkbox"
            checked={checkOndo}
            onChange={e => setCheckOndo(e.target.checked)}
            className="h-3.5 w-3.5 accent-emerald-500"
          />
          <span>+ Ondo 滑点</span>
        </label>
      </div>

      {errMsg && (
        <div className="rounded-md border border-danger/40 bg-danger/10 px-3 py-2 text-xs text-danger">
          自动选股异常: {errMsg}
        </div>
      )}

      {syncNotice && (
        <div className="flex items-center gap-2 rounded-md border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-300">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{syncNotice}</span>
          <Link to="/paper" className="ml-auto shrink-0 font-semibold text-accent hover:underline">查看 24×7 模拟盘 →</Link>
        </div>
      )}

      {result && (
        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted">
            <span>
              入选 <strong className="text-foreground">{result.selected_count}</strong> 只 ·
              权益仓位 <strong className="font-mono text-emerald-400">{result.total_equity_weight_pct}%</strong> ·
              现金保留 <strong className="font-mono text-foreground">{result.cash_reserve_pct}%</strong>
              {result.vetoed_count > 0 && (
                <> · 排雷否决 <strong className="text-danger">{result.vetoed_count}</strong> 只</>
              )}
            </span>
          </div>

          <div className="overflow-x-auto rounded-md border border-border/70">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-border bg-elevated/60 text-[11px] text-muted">
                <tr>
                  <th className="px-2.5 py-2">#</th>
                  <th className="px-2.5 py-2">标的</th>
                  <th className="px-2.5 py-2">基准</th>
                  <th className="px-2.5 py-2 text-right">收盘价</th>
                  <th className="px-2.5 py-2 text-right">20日超额</th>
                  <th className="px-2.5 py-2 text-right">60日超额</th>
                  <th className="px-2.5 py-2 text-right">年化波动</th>
                  <th className="px-2.5 py-2 text-right">综合分</th>
                  <th className="px-2.5 py-2">SEC闸门</th>
                  <th className="px-2.5 py-2 text-right">目标权重</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/50">
                {result.selected.map(item => (
                  <tr key={item.ticker} className="hover:bg-elevated/40">
                    <td className="px-2.5 py-1.5 font-mono text-muted">{item.rank}</td>
                    <td className="px-2.5 py-1.5">
                      <Link
                        to={`/trade?symbol=${encodeURIComponent(item.ticker)}`}
                        className="font-mono font-semibold text-accent hover:underline"
                      >
                        {item.ticker}
                      </Link>
                      <span className="ml-1.5 text-[10px] text-muted">{item.kind}</span>
                    </td>
                    <td className="px-2.5 py-1.5 font-mono text-[11px] text-muted">{item.benchmark}</td>
                    <td className="px-2.5 py-1.5 text-right font-mono">${item.close.toFixed(2)}</td>
                    <td
                      className={cn(
                        'px-2.5 py-1.5 text-right font-mono',
                        item.excess_20d_pct >= 0 ? 'text-bull' : 'text-danger',
                      )}
                    >
                      {item.excess_20d_pct >= 0 ? '+' : ''}
                      {item.excess_20d_pct.toFixed(2)}%
                    </td>
                    <td
                      className={cn(
                        'px-2.5 py-1.5 text-right font-mono',
                        item.excess_60d_pct >= 0 ? 'text-bull' : 'text-danger',
                      )}
                    >
                      {item.excess_60d_pct >= 0 ? '+' : ''}
                      {item.excess_60d_pct.toFixed(2)}%
                    </td>
                    <td className="px-2.5 py-1.5 text-right font-mono text-muted">
                      {item.ann_vol_pct.toFixed(1)}%
                    </td>
                    <td className="px-2.5 py-1.5 text-right font-mono font-semibold text-foreground">
                      {item.score.toFixed(1)}
                    </td>
                    <td className="px-2.5 py-1.5">
                      <span
                        className={cn(
                          'rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold',
                          item.sec_decision === 'PASS'
                            ? 'bg-bull/15 text-bull'
                            : 'bg-amber-500/15 text-amber-400',
                        )}
                      >
                        {item.sec_decision} ({item.weight_multiplier}x)
                      </span>
                    </td>
                    <td className="px-2.5 py-1.5 text-right font-mono font-semibold text-emerald-400">
                      {item.target_weight_pct.toFixed(2)}%
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {result.vetoed.length > 0 && (
            <div className="rounded-md border border-danger/35 bg-danger/10 p-2.5 text-[11px] text-danger">
              <div className="mb-1 flex items-center gap-1 font-semibold">
                <ShieldAlert className="h-3.5 w-3.5" />
                <span>已被 SEC / 流动性闸门自动剔除 ({result.vetoed.length})</span>
              </div>
              {result.vetoed.map(v => (
                <div key={v.ticker}>
                  <span className="font-mono font-semibold">{v.ticker}</span>: {v.reasons.join('; ')}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
