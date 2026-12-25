import { useCallback, useEffect, useState } from 'react'
import { Activity, Briefcase, RefreshCw, ShieldCheck, Sparkles } from 'lucide-react'
const cn = (...xs: Array<string | false | null | undefined>) => xs.filter(Boolean).join(' ')

interface WorkbenchSummary {
  equity: number
  total_return_pct: number
  drawdown_pct: number
  brake_label: string
  open_risk_pct?: number
  max_portfolio_risk_pct?: number
  gross_leverage?: number
  ledger_backend?: string
  execution_mode?: string
  reconcile_locked?: boolean
  playbook_symbols?: string[]
  open_positions_count: number
  open_positions: Array<{
    symbol?: string
    side?: string
    source?: string
    entry?: number
    sl?: number
    tp?: number
  }>
  armed_plans_count: number
  shadow_tracking_count: number
  shadow_settled_count: number
  shadow_win_rate_pct: number
  last_brief: null | {
    bjt_time?: string
    summary?: string
    next_action?: string
  }
}

interface WorkbenchStatusBarProps {
  refreshKey: number
  onOpenPositions: () => void
  onOpenEventPlans: () => void
}

export function WorkbenchStatusBar({
  refreshKey,
  onOpenPositions,
  onOpenEventPlans,
}: WorkbenchStatusBarProps) {
  const [summary, setSummary] = useState<WorkbenchSummary | null>(null)
  const [runningBrief, setRunningBrief] = useState(false)
  const [runningMultiTick, setRunningMultiTick] = useState(false)
  const [briefMsg, setBriefMsg] = useState<string | null>(null)

  const loadSummary = useCallback(async () => {
    try {
      const res = await fetch('/api/equity-audit/workbench/summary')
      if (!res.ok) return
      const data = (await res.json()) as WorkbenchSummary
      setSummary(data)
    } catch {
      // silent non-blocking status bar
    }
  }, [])

  useEffect(() => {
    void loadSummary()
  }, [loadSummary, refreshKey])

  const handleMultiTick = async () => {
    if (runningMultiTick) return
    setRunningMultiTick(true)
    setBriefMsg(null)
    try {
      const r = await fetch('/api/equity-audit/auto-trader/multi-tick', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({}),
      })
      if (!r.ok) throw new Error(`HTTP ${r.status}`)
      const d = (await r.json()) as { symbols_processed?: number }
      setBriefMsg(`多标的联合Tick完成(${d.symbols_processed ?? 0}标的)`)
      await loadSummary()
      window.setTimeout(() => setBriefMsg(null), 3500)
    } catch (e) {
      setBriefMsg(e instanceof Error ? e.message : '多标的Tick失败')
    } finally {
      setRunningMultiTick(false)
    }
  }

  const handleRunBrief = async () => {
    if (runningBrief) return
    setRunningBrief(true)
    setBriefMsg(null)
    try {
      const r = await fetch('/api/equity-audit/daily-brief/run', { method: 'POST' })
      if (!r.ok) throw new Error(`HTTP ${r.status}`)
      const init = (await r.json()) as { job_id?: string }
      if (init.job_id) {
        for (let i = 0; i < 60; i++) {
          await new Promise(res => window.setTimeout(res, 1500))
          const jr = await fetch(`/api/equity-audit/jobs/${encodeURIComponent(init.job_id)}`)
          if (!jr.ok) break
          const jd = (await jr.json()) as { status: string; error?: string | null }
          if (jd.status === 'done') break
          if (jd.status === 'error') throw new Error(jd.error || '复盘失败')
        }
      }
      setBriefMsg('三合一复盘已更新')
      await loadSummary()
      window.setTimeout(() => setBriefMsg(null), 3000)
    } catch (e) {
      setBriefMsg(e instanceof Error ? e.message : '复盘失败')
    } finally {
      setRunningBrief(false)
    }
  }

  if (!summary) return null

  const posPreview = summary.open_positions
    .slice(0, 3)
    .map(p => `${p.symbol}${p.side === 'short' ? '空' : '多'}`)
    .join(' / ')

  return (
    <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border/70 bg-elevated/40 px-2.5 py-1.5 text-[11px]">
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={onOpenPositions}
          className="inline-flex items-center gap-1.5 rounded border border-emerald-500/35 bg-emerald-500/10 px-2 py-0.5 font-mono text-emerald-300 transition hover:bg-emerald-500/20"
          title="点击直达模式A模拟盘持仓"
        >
          <Briefcase className="h-3 w-3" />
          <span>持仓 {summary.open_positions_count}</span>
          {posPreview && <span className="text-[10px] text-emerald-200/80">({posPreview})</span>}
          <span className="text-border">|</span>
          <span>${summary.equity.toLocaleString('en-US', { maximumFractionDigits: 0 })}</span>
          <span className={cn(summary.total_return_pct >= 0 ? 'text-bull' : 'text-danger')}>
            ({summary.total_return_pct >= 0 ? '+' : ''}
            {summary.total_return_pct.toFixed(2)}%)
          </span>
        </button>

        <span
          className={cn(
            'inline-flex items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-[10.5px]',
            summary.drawdown_pct >= 15
              ? 'border-rose-500/40 bg-rose-500/15 text-rose-300'
              : summary.drawdown_pct >= 5
                ? 'border-amber-500/40 bg-amber-500/15 text-amber-300'
                : 'border-border bg-surface text-secondary',
          )}
          title="统一单一风控刹车档位 (risk_gate.py)"
        >
          <ShieldCheck className="h-3 w-3" />
          <span>{summary.brake_label}</span>
          {typeof summary.open_risk_pct === 'number' && (
            <>
              <span className="text-border">·</span>
              <span title="组合总风险敞口 / 上限 (SQLite WAL)">
                风险 {summary.open_risk_pct.toFixed(1)}%/{(summary.max_portfolio_risk_pct ?? 2.5).toFixed(1)}%
              </span>
            </>
          )}
        </span>

        {summary.execution_mode && (
          <span
            className={cn(
              'inline-flex items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-[10px] uppercase',
              summary.reconcile_locked
                ? 'border-rose-500/50 bg-rose-500/20 text-rose-300'
                : summary.execution_mode === 'live'
                  ? 'border-amber-500/50 bg-amber-500/20 text-amber-200'
                  : 'border-sky-500/35 bg-sky-500/10 text-sky-300',
            )}
            title={summary.reconcile_locked ? '对账漂移已锁定新开仓' : `统一执行模式：${summary.execution_mode.toUpperCase()}`}
          >
            <span>{summary.execution_mode}</span>
            <span>·</span>
            <span>{summary.reconcile_locked ? '对账锁定' : '已对账'}</span>
          </span>
        )}

        <button
          type="button"
          onClick={onOpenEventPlans}
          className="inline-flex items-center gap-1.5 rounded border border-amber-500/35 bg-amber-500/10 px-2 py-0.5 font-mono text-amber-300 transition hover:bg-amber-500/20"
          title="点击直达事件波段计划与影子对照"
        >
          <Activity className="h-3 w-3" />
          <span>计划 {summary.armed_plans_count}</span>
          <span className="text-border">·</span>
          <span>
            影子 {summary.shadow_tracking_count}追/{summary.shadow_settled_count}结
          </span>
        </button>
      </div>

      <div className="flex min-w-0 items-center gap-2">
        {summary.last_brief?.summary && (
          <span
            className="hidden max-w-[340px] truncate text-[10.5px] text-secondary xl:inline"
            title={`${summary.last_brief.bjt_time || ''} · ${summary.last_brief.summary}`}
          >
            复盘：{summary.last_brief.summary}
          </span>
        )}
        {briefMsg && <span className="font-mono text-[10.5px] text-sky-300">{briefMsg}</span>}
        <button
          type="button"
          onClick={() => void handleMultiTick()}
          disabled={runningMultiTick}
          className="inline-flex items-center gap-1 rounded border border-emerald-500/35 bg-emerald-500/10 px-2 py-0.5 text-[10.5px] font-medium text-emerald-300 transition hover:bg-emerald-500/20 disabled:opacity-50"
          title="执行多标的联合盯市、事件顺逆风过滤与1.5R保本管理"
        >
          <span>{runningMultiTick ? '扫描中...' : '多标的Tick'}</span>
        </button>
        <button
          type="button"
          onClick={() => void handleRunBrief()}
          disabled={runningBrief}
          className="inline-flex items-center gap-1 rounded border border-sky-500/35 bg-sky-500/10 px-2 py-0.5 text-[10.5px] font-medium text-sky-300 transition hover:bg-sky-500/20 disabled:opacity-50"
          title="运行三合一每日复盘（模拟盘 + 影子对照 + 事件池）"
        >
          <Sparkles className="h-3 w-3" />
          <span>{runningBrief ? '复盘中...' : '三合一复盘'}</span>
        </button>
        <button
          type="button"
          onClick={() => void loadSummary()}
          className="rounded p-0.5 text-muted hover:text-foreground"
          title="刷新状态栏"
        >
          <RefreshCw className="h-3 w-3" />
        </button>
      </div>
    </div>
  )
}
