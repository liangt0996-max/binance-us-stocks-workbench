import { useEffect, useState } from 'react'
import {
  Bot,
  CheckCircle2,
  Code2,
  LineChart,
  Loader2,
  ShieldCheck,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react'
import { cn } from '@/lib/cn'

export interface StrategySignalMarker {
  index: number
  time?: number
  price: number
  side: 'buy' | 'sell'
  label: string
  pnl_pct?: number
  note?: string
}

export interface StudioSliceMetrics {
  bars: number
  trades: number
  closed_trades: number
  win_rate_pct: number
  return_pct: number
  max_dd_pct: number
  t_stat: number
}

export interface StudioStrategyRecord {
  id: string
  created_at: string
  name: string
  idea: string
  symbol: string
  market: string
  interval: string
  used_llm: boolean
  code: string
  roles: {
    scout: { hypothesis: string; invalidation: string }
    quant: { engine: string; sandbox: string; lsr_status?: string }
    skeptic: { verdict: 'PASS' | 'CAUTION' | 'REJECT' | string; notes: string }
    risk_desk: { verdict: string; summary: string }
  }
  metrics: {
    practice: StudioSliceMetrics
    exam: StudioSliceMetrics
    luck_bar: number
    exam_cutoff: string
    fee_bps: number
    total_trades: number
    passed_luck_bar: boolean
  }
  trial_number: number
  marker_count: number
}

export interface StudioDailyReview {
  id: string
  created_at: string
  used_llm: boolean
  closed_trades: number
  win_rate_pct: number
  net_pnl_usd: number
  top_diagnosis: string
  active_strategy_name: string | null
  summary: string
  one_action: string
}

interface LsrPreviewResponse {
  available: boolean
  symbol: string
  period: string
  reason?: string
  valid_count?: number
  latest?: {
    time?: number
    tp?: number | null
    ta?: number | null
    raw_spread?: number | null
    lstpa_24?: number | null
  } | null
}

interface StudioStateResponse {
  studio_api_version?: string
  active_strategy_id: string | null
  strategies: StudioStrategyRecord[]
  reviews: StudioDailyReview[]
  lessons: string[]
  ai_provider: { configured: boolean; provider: string; model: string }
  risk_limits: {
    max_risk_per_trade_pct: number
    daily_loss_limit_pct: number
    max_drawdown_halt_pct: number
    max_spread_bps: number
  }
}

interface StrategyStudioModalProps {
  open: boolean
  onClose: () => void
  symbol: string
  market: string
  interval: string
  activeStrategyId: string | null
  onApplyOverlay: (strategy: StudioStrategyRecord | null, markers: StrategySignalMarker[]) => void
}

const EXAMPLE_IDEAS = [
  '跌破布林下轨且RSI小于35做多，回到中轨卖出',
  '收盘突破20周期高点且RSI不过热做多，跌破10周期低点离场',
  'MACD金叉并且收盘在EMA50上方时做多，死叉平仓',
  'RSI低于30买入，大于65卖出',
  '大户持仓比分歧 LsrTopPosAcct(24) 大于 0 做多，小于 0 卖出',
]

type StudioTab = 'create' | 'library' | 'coach'

export function StrategyStudioModal({
  open,
  onClose,
  symbol,
  market,
  interval,
  activeStrategyId,
  onApplyOverlay,
}: StrategyStudioModalProps) {
  const [tab, setTab] = useState<StudioTab>('create')
  const [state, setState] = useState<StudioStateResponse | null>(null)
  const [idea, setIdea] = useState(EXAMPLE_IDEAS[0])
  const [loading, setLoading] = useState(false)
  const [generating, setGenerating] = useState(false)
  const [stageText, setStageText] = useState<string>('')
  const [reviewing, setReviewing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [lsrPreview, setLsrPreview] = useState<LsrPreviewResponse | null>(null)
  const [latestResult, setLatestResult] = useState<{
    strategy: StudioStrategyRecord
    markers: StrategySignalMarker[]
  } | null>(null)

  const loadState = async () => {
    setLoading(true)
    setError(null)
    try {
      const r = await fetch('/api/equity-audit/studio/state')
      if (!r.ok) throw new Error(`HTTP ${r.status}`)
      const data = (await r.json()) as StudioStateResponse
      setState(data)
    } catch (e) {
      const msg = (e as Error).message || '请求失败'
      if (msg.toLowerCase().includes('could not confirm') || msg.includes('502') || msg.includes('504')) {
        const versionTip = !state?.studio_api_version
          ? '检测到当前运行的仍是旧版同步后端（未返回 v18_async 版本标识），请在 Muse 中确认已同步最新 backend 并重启服务后重试。'
          : '网关未在超时前收到确认；后台任务可能仍在运行或已保存，已自动为你刷新策略库。'
        setError(`${msg} — ${versionTip}`)
        void loadState()
      } else {
        setError(msg)
      }
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (!open) return
    void loadState()
    if (market === 'crypto') {
      fetch(`/api/equity-audit/studio/lsr-preview?symbol=${encodeURIComponent(symbol)}&market=${encodeURIComponent(market)}&interval=${encodeURIComponent(interval)}&limit=120`)
        .then(r => (r.ok ? r.json() : null))
        .then(d => { if (d) setLsrPreview(d as LsrPreviewResponse) })
        .catch(() => setLsrPreview(null))
    } else {
      setLsrPreview(null)
    }
  }, [open, symbol, market, interval])

  if (!open) return null

  const handleGenerate = async () => {
    if (!idea.trim()) return
    setGenerating(true)
    setStageText('正在提交 5 角色策略生成任务...')
    setError(null)
    try {
      const r = await fetch('/api/equity-audit/studio/generate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          idea: idea.trim().slice(0, 4000),
          symbol,
          market,
          interval,
          limit: 320,
          fee_bps: 10,
        }),
      })
      const ct = r.headers.get('content-type') || ''
      const data = ct.includes('application/json') ? await r.json() : { detail: await r.text() }
      if (!r.ok) throw new Error(data.detail || `HTTP ${r.status}`)

      // Legacy synchronous response fallback
      if (data.strategy && data.markers) {
        setLatestResult({ strategy: data.strategy, markers: data.markers })
        setState(data.state)
        onApplyOverlay(data.strategy, data.markers)
        return
      }

      const jobId = data.job_id as string | undefined
      if (!jobId) throw new Error('后端未返回任务 ID，请刷新后重试')

      setStageText(data.stage || '正在生成沙箱代码与回测...')
      const deadline = Date.now() + 90_000
      while (Date.now() < deadline) {
        await new Promise(res => setTimeout(res, 1200))
        const jr = await fetch(`/api/equity-audit/studio/job/${encodeURIComponent(jobId)}`)
        const jct = jr.headers.get('content-type') || ''
        const jd = jct.includes('application/json') ? await jr.json() : { detail: await jr.text() }
        if (!jr.ok) throw new Error(jd.detail || `HTTP ${jr.status}`)
        if (jd.stage) setStageText(jd.stage)
        if (jd.status === 'done' && jd.result) {
          setLatestResult({ strategy: jd.result.strategy, markers: jd.result.markers })
          setState(jd.result.state)
          onApplyOverlay(jd.result.strategy, jd.result.markers)
          return
        }
        if (jd.status === 'error') {
          throw new Error(jd.error || '策略生成失败')
        }
      }
      throw new Error('生成任务超时，请重试或缩短策略描述')
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setGenerating(false)
      setStageText('')
    }
  }

  const handleShowOnChart = async (strat: StudioStrategyRecord) => {
    setError(null)
    try {
      await fetch('/api/equity-audit/studio/activate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ strategy_id: strat.id }),
      })
      const sigRes = await fetch('/api/equity-audit/studio/signals', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          strategy_id: strat.id,
          symbol,
          market,
          interval,
          limit: 320,
        }),
      })
      const sigCt = sigRes.headers.get('content-type') || ''
      const sigData = sigCt.includes('application/json') ? await sigRes.json() : { detail: await sigRes.text() }
      if (!sigRes.ok) throw new Error(sigData.detail || `HTTP ${sigRes.status}`)
      onApplyOverlay(strat, sigData.markers || [])
      await loadState()
      onClose()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const handleClearOverlay = async () => {
    try {
      await fetch('/api/equity-audit/studio/activate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ strategy_id: null }),
      })
      onApplyOverlay(null, [])
      await loadState()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const handleDelete = async (id: string) => {
    try {
      const r = await fetch('/api/equity-audit/studio/delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ strategy_id: id }),
      })
      const next = (await r.json()) as StudioStateResponse
      setState(next)
      if (activeStrategyId === id) {
        onApplyOverlay(null, [])
      }
      if (latestResult?.strategy.id === id) {
        setLatestResult(null)
      }
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const handleRunDailyReview = async () => {
    setReviewing(true)
    setError(null)
    try {
      const r = await fetch('/api/equity-audit/studio/daily-review', {
        method: 'POST',
      })
      const ct = r.headers.get('content-type') || ''
      let data = ct.includes('application/json') ? await r.json() : { detail: await r.text() }
      if (!r.ok) throw new Error(data.detail || `HTTP ${r.status}`)
      if (data.job_id) {
        for (let i = 0; i < 60; i++) {
          await new Promise(res => window.setTimeout(res, 1500))
          const jr = await fetch(`/api/equity-audit/jobs/${encodeURIComponent(data.job_id)}`)
          if (!jr.ok) throw new Error(`轮询每日复盘失败 HTTP ${jr.status}`)
          const jd = await jr.json()
          if (jd.status === 'done' && jd.result) {
            data = jd.result
            break
          }
          if (jd.status === 'error') {
            throw new Error(jd.error || '每日复盘生成失败')
          }
        }
      }
      if (data.state) setState(data.state)
      else await loadState()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setReviewing(false)
    }
  }

  const verdictBadge = (v: string) => {
    if (v === 'PASS') return 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300'
    if (v === 'REJECT') return 'border-rose-500/40 bg-rose-500/15 text-rose-300'
    return 'border-amber-500/40 bg-amber-500/15 text-amber-300'
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
      <div className="flex max-h-[90vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-border bg-surface shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-border px-5 py-3">
          <div className="flex items-center gap-2.5">
            <Sparkles className="h-4 w-4 text-accent" />
            <div>
              <div className="text-sm font-semibold text-foreground">
                AI 策略工坊 · 5 角色闭环（{symbol} · {interval}）
              </div>
              <div className="text-[11px] text-muted">
                Scout 提案 → Quant 安全沙箱写码 → Skeptic 挑刺 → Risk Desk 锁死风控 → 图表呈现 B/S 买卖点 → Coach 每日复盘
              </div>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {state?.ai_provider && (
              <span
                className={cn(
                  'rounded-md border px-2 py-0.5 text-[10.5px]',
                  state.ai_provider.configured
                    ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                    : 'border-amber-500/40 bg-amber-500/10 text-amber-300',
                )}
              >
                {state.ai_provider.configured ? `模型：${state.ai_provider.model}` : '本地规则编译器模式'}
              </span>
            )}
            <button type="button" onClick={onClose} className="rounded p-1 text-muted hover:bg-elevated hover:text-foreground">
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Tabs */}
        <div className="flex items-center justify-between border-b border-border bg-elevated/40 px-5 py-2">
          <div className="flex gap-1.5">
            {(
              [
                ['create', '1. 新建策略 · 5 角色生成'],
                ['library', `2. 策略库 & 买卖点 (${state?.strategies.length ?? 0})`],
                ['coach', `3. 每日复盘 Coach (${state?.reviews.length ?? 0})`],
              ] as Array<[StudioTab, string]>
            ).map(([k, lbl]) => (
              <button
                key={k}
                type="button"
                onClick={() => setTab(k)}
                className={cn(
                  'rounded-lg px-3 py-1.5 text-xs font-medium transition',
                  tab === k
                    ? 'bg-accent/20 text-accent ring-1 ring-accent/40'
                    : 'text-secondary hover:bg-elevated hover:text-foreground',
                )}
              >
                {lbl}
              </button>
            ))}
          </div>
          {activeStrategyId && (
            <button
              type="button"
              onClick={() => void handleClearOverlay()}
              className="text-[11px] text-muted hover:text-foreground"
            >
              清除图表买卖点叠加
            </button>
          )}
        </div>

        {/* Body */}
        <div className="min-h-0 flex-1 overflow-y-auto p-5 space-y-4">
          {state && !state.studio_api_version && (
            <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-200">
              当前运行的仍是旧版同步后端（缺少异步任务接口标识），生成策略可能触发网关超时。请同步最新 backend 并重启服务。
            </div>
          )}

          {error && (
            <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
              {error}
            </div>
          )}

          {loading && !state && (
            <div className="flex items-center justify-center gap-2 py-12 text-xs text-muted">
              <Loader2 className="h-4 w-4 animate-spin" />
              正在加载 AI 策略工坊状态...
            </div>
          )}

          {/* Tab 1: Create */}
          {tab === 'create' && (
            <div className="space-y-4">
              <div className="rounded-xl border border-border bg-elevated/40 p-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <label className="block text-xs font-semibold text-foreground">
                    用一句大白话描述你的交易思路
                  </label>
                  {market === 'crypto' && lsrPreview && (
                    <span
                      className={cn(
                        'rounded-md border px-2 py-0.5 font-mono text-[10.5px]',
                        lsrPreview.available
                          ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-300'
                          : 'border-border bg-surface text-muted',
                      )}
                    >
                      {lsrPreview.available
                        ? `大户持仓比 LSR(24): ${typeof lsrPreview.latest?.lstpa_24 === 'number' ? `${lsrPreview.latest.lstpa_24 >= 0 ? '+' : ''}${lsrPreview.latest.lstpa_24.toFixed(4)}` : '有效'}`
                        : `大户持仓比暂不可用${lsrPreview.reason ? ` (${lsrPreview.reason})` : ''}`}
                    </span>
                  )}
                </div>
                <textarea
                  rows={2}
                  value={idea}
                  onChange={e => setIdea(e.target.value)}
                  placeholder="例如：跌破布林下轨且RSI小于35做多，回到中轨卖出"
                  className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-xs text-foreground placeholder:text-muted focus:border-accent focus:outline-none"
                />
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap gap-1.5">
                    {EXAMPLE_IDEAS.map(ex => (
                      <button
                        key={ex}
                        type="button"
                        onClick={() => setIdea(ex)}
                        className="rounded-md border border-border bg-surface px-2 py-1 text-[10.5px] text-secondary transition hover:border-accent/40 hover:text-foreground"
                      >
                        {ex}
                      </button>
                    ))}
                  </div>
                  <button
                    type="button"
                    disabled={generating || idea.trim().length < 4}
                    onClick={() => void handleGenerate()}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-accent px-4 py-1.5 text-xs font-semibold text-black transition hover:bg-accent/90 disabled:opacity-50"
                  >
                    {generating ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Bot className="h-3.5 w-3.5" />}
                    <span>{generating ? (stageText || '5 角色协作生成与回测中...') : '生成代码并回测（自动叠加 B/S）'}</span>
                  </button>
                </div>
              </div>

              {latestResult && (
                <div className="space-y-3 rounded-xl border border-accent/30 bg-elevated/30 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                      <span className="text-sm font-semibold text-foreground">{latestResult.strategy.name}</span>
                      <span className={cn('rounded border px-1.5 py-0.5 text-[10px] font-semibold', verdictBadge(latestResult.strategy.roles.skeptic.verdict))}>
                        Skeptic: {latestResult.strategy.roles.skeptic.verdict}
                      </span>
                      <span className="text-[11px] text-muted font-mono">
                        Trial #{latestResult.strategy.trial_number} · 共 {latestResult.markers.length} 个买卖点
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        onApplyOverlay(latestResult.strategy, latestResult.markers)
                        onClose()
                      }}
                      className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3 py-1 text-[11.5px] font-semibold text-emerald-300 hover:bg-emerald-500/25"
                    >
                      <LineChart className="h-3.5 w-3.5" />
                      去 K 线查看买卖点
                    </button>
                  </div>

                  {/* Backtest Split Metrics */}
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                    <div className="rounded-lg border border-border bg-surface p-2.5">
                      <div className="text-[10px] text-muted">样本内训练期 (PRACTICE)</div>
                      <div className="mt-1 font-mono text-xs text-foreground">
                        收益 <span className={latestResult.strategy.metrics.practice.return_pct >= 0 ? 'text-bull' : 'text-danger'}>
                          {latestResult.strategy.metrics.practice.return_pct >= 0 ? '+' : ''}
                          {latestResult.strategy.metrics.practice.return_pct}%
                        </span> · t={latestResult.strategy.metrics.practice.t_stat}
                      </div>
                      <div className="mt-0.5 text-[10.5px] text-muted">
                        交易 {latestResult.strategy.metrics.practice.trades} 笔 · 胜率 {latestResult.strategy.metrics.practice.win_rate_pct}% · 回撤 {latestResult.strategy.metrics.practice.max_dd_pct}%
                      </div>
                    </div>
                    <div className="rounded-lg border border-border bg-surface p-2.5">
                      <div className="text-[10px] text-muted">样本外考试期 (EXAM)</div>
                      <div className="mt-1 font-mono text-xs text-foreground">
                        收益 <span className={latestResult.strategy.metrics.exam.return_pct >= 0 ? 'text-bull' : 'text-danger'}>
                          {latestResult.strategy.metrics.exam.return_pct >= 0 ? '+' : ''}
                          {latestResult.strategy.metrics.exam.return_pct}%
                        </span> · t={latestResult.strategy.metrics.exam.t_stat}
                      </div>
                      <div className="mt-0.5 text-[10.5px] text-muted">
                        门槛 luck_bar={latestResult.strategy.metrics.luck_bar} · 交易 {latestResult.strategy.metrics.exam.trades} 笔 · 回撤 {latestResult.strategy.metrics.exam.max_dd_pct}%
                      </div>
                    </div>
                    <div className="rounded-lg border border-border bg-surface p-2.5">
                      <div className="flex items-center gap-1 text-[10px] text-muted">
                        <ShieldCheck className="h-3 w-3 text-emerald-400" />
                        <span>Risk Desk 硬风控墙</span>
                      </div>
                      <div className="mt-1 text-[11px] font-medium text-emerald-300">
                        {latestResult.strategy.roles.risk_desk.verdict}
                      </div>
                      <div className="mt-0.5 text-[10.5px] text-muted">
                        {latestResult.strategy.roles.risk_desk.summary}
                      </div>
                    </div>
                  </div>

                  {/* 5 Role Cards */}
                  <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
                    <div className="rounded-lg border border-border bg-surface p-2.5 text-[11px]">
                      <div className="font-semibold text-foreground">Scout · 假设与失效条件</div>
                      <p className="mt-1 text-secondary">{latestResult.strategy.roles.scout.hypothesis}</p>
                      <p className="mt-1 text-muted">失效：{latestResult.strategy.roles.scout.invalidation}</p>
                    </div>
                    <div className="rounded-lg border border-border bg-surface p-2.5 text-[11px]">
                      <div className="font-semibold text-foreground">Skeptic · 审查意见</div>
                      <p className="mt-1 text-secondary">{latestResult.strategy.roles.skeptic.notes}</p>
                      <p className="mt-1 text-muted">安全：{latestResult.strategy.roles.quant.sandbox}</p>
                      {latestResult.strategy.roles.quant.lsr_status && latestResult.strategy.roles.quant.lsr_status !== '未启用' && (
                        <p className="mt-0.5 text-emerald-300/90">大户数据：{latestResult.strategy.roles.quant.lsr_status}</p>
                      )}
                    </div>
                  </div>

                  {/* Generated Code */}
                  <div className="rounded-lg border border-border bg-black/40 p-3">
                    <div className="mb-1.5 flex items-center gap-1.5 text-[10.5px] font-semibold text-accent">
                      <Code2 className="h-3.5 w-3.5" />
                      <span>Quant 生成的沙箱策略代码（AST 白名单校验通过）</span>
                    </div>
                    <pre className="max-h-48 overflow-auto font-mono text-[11px] leading-relaxed text-emerald-200">
                      {latestResult.strategy.code}
                    </pre>
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Tab 2: Library */}
          {tab === 'library' && (
            <div className="space-y-2.5">
              {(state?.strategies.length ?? 0) === 0 ? (
                <div className="py-10 text-center text-xs text-muted">
                  暂无已生成策略，请先在「新建策略」输入思路。
                </div>
              ) : (
                state?.strategies.map(s => {
                  const isActive = s.id === activeStrategyId
                  return (
                    <div
                      key={s.id}
                      className={cn(
                        'rounded-xl border p-3.5 transition',
                        isActive ? 'border-accent/60 bg-accent/10' : 'border-border bg-elevated/30',
                      )}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-2">
                            <span className="truncate text-xs font-semibold text-foreground">{s.name}</span>
                            <span className={cn('rounded border px-1.5 py-0.5 text-[10px] font-semibold', verdictBadge(s.roles.skeptic.verdict))}>
                              {s.roles.skeptic.verdict}
                            </span>
                            <span className="font-mono text-[10px] text-muted">
                              {s.symbol} · {s.interval} · Trial #{s.trial_number}
                            </span>
                          </div>
                          <div className="mt-1 truncate text-[11px] text-muted">思路：{s.idea}</div>
                          <div className="mt-1.5 flex flex-wrap gap-3 font-mono text-[10.5px] text-secondary">
                            <span>考试期收益 {s.metrics.exam.return_pct}%</span>
                            <span>t={s.metrics.exam.t_stat} / 门槛 {s.metrics.luck_bar}</span>
                            <span>总交易 {s.metrics.total_trades} 笔</span>
                            <span>买卖点 {s.marker_count}</span>
                          </div>
                        </div>
                        <div className="flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => void handleShowOnChart(s)}
                            className="inline-flex items-center gap-1 rounded-lg border border-accent/50 bg-accent/15 px-2.5 py-1 text-[11px] font-semibold text-accent hover:bg-accent/25"
                          >
                            <LineChart className="h-3.5 w-3.5" />
                            <span>{isActive ? '重新计算并显示 B/S' : '在 K 线显示 B/S'}</span>
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleDelete(s.id)}
                            title="删除策略"
                            className="rounded-lg p-1.5 text-danger/80 hover:bg-danger/15 hover:text-danger"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                    </div>
                  )
                })
              )}
            </div>
          )}

          {/* Tab 3: Coach Daily Review */}
          {tab === 'coach' && (
            <div className="space-y-4">
              <div className="flex items-center justify-between rounded-xl border border-border bg-elevated/40 p-3.5">
                <div className="text-xs text-secondary">
                  Coach 会读取独立模拟盘的平仓盈亏、胜率与诊断记录，生成 1 条明天优先验证的改进建议并追加进 <code className="text-accent">lessons.md</code>。
                </div>
                <button
                  type="button"
                  disabled={reviewing}
                  onClick={() => void handleRunDailyReview()}
                  className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-accent px-3.5 py-1.5 text-xs font-semibold text-black hover:bg-accent/90 disabled:opacity-50"
                >
                  {reviewing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
                  <span>生成今日 AI 复盘</span>
                </button>
              </div>

              {(state?.reviews.length ?? 0) === 0 ? (
                <div className="py-6 text-center text-xs text-muted">
                  暂无每日复盘记录，点击右上角按钮即可生成首份复盘。
                </div>
              ) : (
                <div className="space-y-2.5">
                  {state?.reviews.map(rev => (
                    <div key={rev.id} className="rounded-xl border border-border bg-elevated/30 p-3.5 text-xs space-y-1.5">
                      <div className="flex flex-wrap items-center justify-between gap-2 text-[10.5px] text-muted">
                        <span className="font-mono">{rev.created_at}</span>
                        <span className="font-mono">
                          平仓 {rev.closed_trades} 笔 · 胜率 {rev.win_rate_pct}% · 净盈亏 ${rev.net_pnl_usd}
                        </span>
                      </div>
                      <p className="text-foreground">{rev.summary}</p>
                      <p className="text-emerald-300">唯一行动：{rev.one_action}</p>
                    </div>
                  ))}
                </div>
              )}

              {(state?.lessons.length ?? 0) > 0 && (
                <div className="rounded-xl border border-border bg-black/30 p-3">
                  <div className="mb-1.5 text-[10.5px] font-semibold text-muted">lessons.md 历史证伪与教训</div>
                  <ul className="max-h-40 space-y-1 overflow-y-auto text-[11px] text-secondary">
                    {state?.lessons.map((ln, idx) => (
                      <li key={idx} className="leading-snug">{ln}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
