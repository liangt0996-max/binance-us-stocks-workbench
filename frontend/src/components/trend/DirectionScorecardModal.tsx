import { useEffect } from 'react'
import { ClipboardCheck, Trash2, X } from 'lucide-react'
import type { AutopsyTag, EvaluatedScorecardRecord } from '@/lib/forecastScorecard'
import { cn } from '@/lib/cn'

interface DirectionScorecardModalProps {
  open: boolean
  onClose: () => void
  records: EvaluatedScorecardRecord[]
  onDelete: (id: string) => void
  onClearAll: () => void
}

const STATUS_META: Record<
  EvaluatedScorecardRecord['status'],
  { label: string; cls: string }
> = {
  target2: { label: '第二止盈', cls: 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300' },
  target1: { label: '第一止盈', cls: 'border-bull/40 bg-bull/15 text-bull' },
  invalidated: { label: '触发止损', cls: 'border-danger/40 bg-danger/15 text-danger' },
  expired: { label: '12K到期', cls: 'border-slate-500/40 bg-slate-500/15 text-slate-300' },
  ambiguous: { label: '先后不明', cls: 'border-amber-500/40 bg-amber-500/15 text-amber-300' },
  pending: { label: '核验中', cls: 'border-sky-500/40 bg-sky-500/15 text-sky-300' },
}

const AUTOPSY_CLS: Record<AutopsyTag, string> = {
  顺风达标: 'border-bull/35 bg-bull/10 text-bull',
  盈利但回吐偏大: 'border-amber-500/35 bg-amber-500/10 text-amber-300',
  浮盈回吐未锁利: 'border-orange-500/35 bg-orange-500/10 text-orange-300',
  止损过窄被扫: 'border-rose-500/35 bg-rose-500/10 text-rose-300',
  方向失效: 'border-danger/35 bg-danger/10 text-danger',
  跟踪中: 'border-sky-500/30 bg-sky-500/10 text-sky-300',
}

function fmtP(v: number | null): string {
  if (v == null || !Number.isFinite(v)) return '--'
  return Math.abs(v) >= 1000 ? v.toFixed(2) : v.toFixed(Math.abs(v) >= 1 ? 2 : 4)
}

function fmtR(v: number | null): string {
  if (v == null || !Number.isFinite(v)) return '--'
  return `${v > 0 ? '+' : ''}${v.toFixed(2)}R`
}

export function DirectionScorecardModal({
  open,
  onClose,
  records,
  onDelete,
  onClearAll,
}: DirectionScorecardModalProps) {
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault()
        onClose()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])

  if (!open) return null

  const settled = records.filter(r => r.status !== 'pending' && r.status !== 'ambiguous')
  const wins = settled.filter(r => (r.netReturnPct ?? 0) > 0)
  const winRate = settled.length > 0 ? ((wins.length / settled.length) * 100).toFixed(1) : '--'
  const avgNet =
    settled.length > 0
      ? (settled.reduce((s, r) => s + (r.netReturnPct ?? 0), 0) / settled.length).toFixed(2)
      : '--'

  const withExcursion = records.filter(r => r.maeR != null && r.mfeR != null)
  const avgMaeR =
    withExcursion.length > 0
      ? (withExcursion.reduce((s, r) => s + (r.maeR ?? 0), 0) / withExcursion.length).toFixed(2)
      : '--'
  const avgMfeR =
    withExcursion.length > 0
      ? (withExcursion.reduce((s, r) => s + (r.mfeR ?? 0), 0) / withExcursion.length).toFixed(2)
      : '--'

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      onMouseDown={e => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div className="flex max-h-[82vh] w-full max-w-5xl flex-col overflow-hidden rounded-xl border border-border bg-surface shadow-2xl">
        <div className="flex items-center justify-between border-b border-border px-4 py-3">
          <div className="flex items-center gap-2">
            <ClipboardCheck className="h-4 w-4 text-accent" />
            <span className="text-sm font-semibold text-foreground">
              方向成绩单 & MAE·MFE 交易解剖（12 根完整 K 线核验 · 含双边 5bps 手续费 + 3bps 滑点）
            </span>
          </div>
          <div className="flex items-center gap-2">
            {records.length > 0 && (
              <button
                type="button"
                onClick={onClearAll}
                className="rounded-md border border-danger/30 bg-danger/10 px-2.5 py-1 text-[11px] text-danger hover:bg-danger/20"
              >
                清空记录
              </button>
            )}
            <button
              type="button"
              onClick={onClose}
              className="rounded-md p-1 text-secondary hover:bg-elevated hover:text-foreground"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Summary Strip */}
        <div className="grid grid-cols-5 gap-3 border-b border-border bg-base/50 px-4 py-2.5 text-xs">
          <div>
            <div className="text-[10.5px] text-muted">总记录 / 已结算</div>
            <div className="font-mono font-semibold text-foreground">
              {records.length} / {settled.length}
            </div>
          </div>
          <div>
            <div className="text-[10.5px] text-muted">净胜率（扣费后）</div>
            <div className="font-mono font-semibold text-bull">{winRate}%</div>
          </div>
          <div>
            <div className="text-[10.5px] text-muted">单笔平均净收益</div>
            <div
              className={cn(
                'font-mono font-semibold',
                avgNet === '--' ? 'text-secondary' : Number(avgNet) >= 0 ? 'text-bull' : 'text-danger',
              )}
            >
              {avgNet === '--' ? '--' : `${Number(avgNet) >= 0 ? '+' : ''}${avgNet}%`}
            </div>
          </div>
          <div>
            <div className="text-[10.5px] text-muted">均值 MAE / MFE (R)</div>
            <div className="font-mono text-[11px] font-semibold">
              <span className="text-danger">{avgMaeR === '--' ? '--' : `${avgMaeR}R`}</span>
              <span className="mx-1 text-muted">/</span>
              <span className="text-bull">{avgMfeR === '--' ? '--' : `+${avgMfeR}R`}</span>
            </div>
          </div>
          <div>
            <div className="text-[10.5px] text-muted">防篡改审计</div>
            <div className="font-mono text-[11px] text-sky-300">OHLCV 指纹已锁定</div>
          </div>
        </div>

        {/* Records Table */}
        <div className="flex-1 overflow-y-auto">
          {records.length === 0 ? (
            <div className="px-6 py-12 text-center text-xs text-secondary">
              暂无方向判断记录。点击图表底部「记方向」按钮即可冻结当前计划并自动跟踪后续 12 根 K 线的 MAE/MFE 与执行解剖。
            </div>
          ) : (
            <table className="w-full text-left text-xs">
              <thead className="sticky top-0 border-b border-border bg-surface text-[10.5px] text-muted">
                <tr>
                  <th className="px-3 py-2">标的 / 周期</th>
                  <th className="px-3 py-2">方向 / 状态</th>
                  <th className="px-3 py-2">入场 / 止损 / TP1</th>
                  <th className="px-3 py-2">核验结果</th>
                  <th className="px-3 py-2">MAE / MFE (R)</th>
                  <th className="px-3 py-2">解剖诊断</th>
                  <th className="px-3 py-2">净收益</th>
                  <th className="px-3 py-2">OHLCV 指纹</th>
                  <th className="px-3 py-2 text-right">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/50">
                {records.map(r => {
                  const st = STATUS_META[r.status]
                  return (
                    <tr key={r.id} className="hover:bg-elevated/40">
                      <td className="px-3 py-2">
                        <div className="font-mono font-semibold text-foreground">
                          {r.symbol} <span className="text-muted">{r.interval}</span>
                        </div>
                        <div className="text-[10px] text-muted">
                          {new Date(r.createdAt).toLocaleString('zh-CN', { hour12: false })}
                        </div>
                      </td>
                      <td className="px-3 py-2">
                        <span
                          className={cn(
                            'rounded px-1.5 py-0.5 text-[10.5px] font-semibold',
                            r.side === 'long' ? 'bg-bull/15 text-bull' : 'bg-danger/15 text-danger',
                          )}
                        >
                          {r.side === 'long' ? '做多' : '做空'}
                        </span>
                        <span className="ml-1.5 text-[10.5px] text-secondary">{r.regimeState}</span>
                      </td>
                      <td className="px-3 py-2 font-mono text-[11px] text-secondary">
                        <div>进 {fmtP(r.entryPrice)}</div>
                        <div>
                          损 <span className="text-danger">{fmtP(r.stopLoss)}</span> · 盈{' '}
                          <span className="text-bull">{fmtP(r.tp1)}</span>
                        </div>
                      </td>
                      <td className="px-3 py-2">
                        <span className={cn('rounded border px-1.5 py-0.5 text-[10px] font-medium', st.cls)}>
                          {st.label}
                        </span>
                        <div className="mt-0.5 text-[10px] text-muted">{r.resolutionNote}</div>
                      </td>
                      <td className="px-3 py-2 font-mono text-[11px]">
                        <div>
                          <span className="text-danger">{fmtR(r.maeR)}</span>
                          <span className="mx-1 text-muted">/</span>
                          <span className="text-bull">{fmtR(r.mfeR)}</span>
                        </div>
                        {r.pnlR != null && (
                          <div className="text-[10px] text-muted">净 {fmtR(r.pnlR)}</div>
                        )}
                      </td>
                      <td className="px-3 py-2">
                        <span
                          className={cn(
                            'inline-block rounded border px-1.5 py-0.5 text-[10px] font-medium',
                            AUTOPSY_CLS[r.autopsyTag],
                          )}
                        >
                          {r.autopsyTag}
                        </span>
                      </td>
                      <td className="px-3 py-2 font-mono font-semibold">
                        {r.netReturnPct == null ? (
                          <span className="text-muted">--</span>
                        ) : (
                          <span className={r.netReturnPct >= 0 ? 'text-bull' : 'text-danger'}>
                            {r.netReturnPct >= 0 ? '+' : ''}
                            {r.netReturnPct.toFixed(2)}%
                          </span>
                        )}
                      </td>
                      <td className="px-3 py-2 font-mono text-[10px] text-muted">
                        #{r.inputFingerprint.slice(0, 10)}
                      </td>
                      <td className="px-3 py-2 text-right">
                        <button
                          type="button"
                          onClick={() => onDelete(r.id)}
                          className="rounded p-1 text-muted hover:bg-danger/15 hover:text-danger"
                          title="删除"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  )
}
