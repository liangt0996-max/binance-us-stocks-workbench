import { useCallback, useEffect, useRef, useState } from 'react'
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Clock,
  Cpu,
  Flame,
  Layers,
  Loader2,
  Play,
  Radar,
  RefreshCw,
  RotateCcw,
  Save,
  Send,
  Shield,
  Sliders,
  X,
} from 'lucide-react'
import { cn } from '@/lib/cn'
import type { UnifiedMarket } from '@/lib/assetCatalog'

export interface EventWavePlan {
  id?: string
  symbol?: string
  side?: string
  status?: string
  horizon?: string
  entry_zone?: [number, number] | number[]
  structure_price?: number
  stop_price?: number
  take_profit_price?: number
  rr_net?: number
  confidence?: number
  risk_pct?: number
  reason?: string
  source_event_id?: string
  created_at?: number
}

interface EventEngineModalProps {
  open: boolean
  onClose: () => void
  initialTab?: 'overview' | 'events' | 'plans' | 'policy' 
  symbol: string
  market: UnifiedMarket
  interval: string
  onPlotPlan?: (plan: EventWavePlan) => void
}

interface EventSessionInfo {
  label?: string
  market?: string
  is_open?: boolean
  alloc_cap?: number
  risk_mode?: string
  reason?: string
}

interface EventStructureInfo {
  price?: number
  range_pos_4h_pct?: number
  range_pos_48h_pct?: number
  atr1h_pct?: number
  min_stop_swing_pct?: number
  min_stop_intraday_pct?: number
  ema20_1h?: number | null
  ema50_1h?: number | null
  high_48h?: number
  low_48h?: number
  bars_used?: number
}

interface EventRecord {
  id?: string
  title?: string
  theme?: string
  symbol?: string
  symbols?: string[]
  direction?: string
  confidence?: number
  stage?: string
  status?: string
  heat?: number
  horizon?: string
  summary?: string
  evidence_count?: number
  updated_at?: number
  created_at?: number
}

interface WavePlanRecord {
  id?: string
  symbol?: string
  side?: string
  status?: string
  horizon?: string
  entry_zone?: [number, number] | number[]
  structure_price?: number
  stop_price?: number
  take_profit_price?: number
  rr_net?: number
  confidence?: number
  risk_pct?: number
  reason?: string
  source_event_id?: string
  created_at?: number
}

interface ShadowResultRecord {
  ts?: number
  symbol?: string
  plan_id?: string
  ai_side?: string
  baseline_side?: string
  outcome?: string
  pnl_pct?: number
  note?: string
}

interface NewsItemRecord {
  no?: string
  origin?: string
  channel?: string
  title?: string
  matched_symbols?: string[]
  tier?: string
  reason?: string
  published_at?: number
}

interface AuditRecord {
  ts?: number
  type?: string
  action?: string
  symbol?: string
  detail?: string
}

interface EventStateResponse {
  schema: number
  policy: Record<string, number | string>
  session: EventSessionInfo
  structure: EventStructureInfo | null
  config: {
    channels: string
    max_daily_calls: number
    enabled: boolean
    auto_patrol_enabled?: boolean
    patrol_interval_min?: number
    daily_review_enabled?: boolean
    daily_review_hour_bjt?: number
    jin10_configured: boolean
  }
  scheduler?: {
    last_patrol_at?: number
    last_patrol_status?: string
    last_daily_review_day?: string
    last_daily_review_at?: number
    last_daily_review_summary?: string
  }
  rejected_plans?: Array<{ ts?: number; symbol?: string; reason?: string }>
  ai_provider: {
    configured: boolean
    provider?: string
    model?: string
  }
  token_bucket: {
    tier0_hour: number
    tier0_max_hour: number
    tier1_hour: number
    tier1_max_hour: number
    daily_digest: number
    daily_max: number
  }
  last_bias: string
  last_ai_at: number
  funnel: Record<string, number>
  news_sources: Record<string, { available?: boolean; reason?: string; last_at?: number; ok?: boolean; count?: number; error?: string }>
  macro_regimes: EventRecord[]
  reserve: EventRecord[]
  events: EventRecord[]
  cold_events: EventRecord[]
  spike_watches: EventRecord[]
  plans: WavePlanRecord[]
  shadow_results: ShadowResultRecord[]
  news_history: NewsItemRecord[]
  noise_news: NewsItemRecord[]
  macro_calendar: Array<{ title?: string; time?: string; country?: string; importance?: number }>
  audit: AuditRecord[]
  risk: Record<string, number | boolean | string>
}

interface EventJobResponse {
  job_id: string
  status: 'running' | 'done' | 'error'
  stage: string
  result?: Record<string, unknown> | null
  error?: string | null
}

type ModalTab = 'overview' | 'events' | 'plans' | 'policy'

function fmtTime(ts?: number): string {
  if (!ts || !Number.isFinite(ts)) return '--'
  const ms = ts > 1e12 ? ts : ts * 1000
  return new Date(ms).toLocaleTimeString('zh-CN', { hour12: false })
}

function fmtNum(v: number | null | undefined, digits = 2): string {
  if (v == null || !Number.isFinite(v)) return '--'
  return v.toFixed(digits)
}

function fmtPct(v: number | null | undefined, digits = 2): string {
  if (v == null || !Number.isFinite(v)) return '--'
  return `${v.toFixed(digits)}%`
}

export function EventEngineModal({ open, onClose, initialTab, symbol, market, interval, onPlotPlan }: EventEngineModalProps) {
  const [tab, setTab] = useState<ModalTab>(initialTab || 'overview')
  useEffect(() => {
    if (open && initialTab) setTab(initialTab)
  }, [open, initialTab])
  const [state, setState] = useState<EventStateResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [toast, setToast] = useState<string | null>(null)

  // Async run job polling state
  const [running, setRunning] = useState(false)
  const [jobStage, setJobStage] = useState<string>('')
  const pollRef = useRef<number | null>(null)

  // Manual headline injection
  const [headlineInput, setHeadlineInput] = useState('')
  const [ingesting, setIngesting] = useState(false)

  // Config tab inputs
  const [cfgChannels, setCfgChannels] = useState('')
  const [cfgMaxCalls, setCfgMaxCalls] = useState(24)
  const [cfgEnabled, setCfgEnabled] = useState(true)
  const [cfgJin10Key, setCfgJin10Key] = useState('__KEEP__')
  const [cfgAutoPatrol, setCfgAutoPatrol] = useState(true)
  const [cfgPatrolMin, setCfgPatrolMin] = useState(60)
  const [cfgDailyReview, setCfgDailyReview] = useState(true)
  const [cfgReviewHour, setCfgReviewHour] = useState(8)
  const [savingCfg, setSavingCfg] = useState(false)
  const [submittingPlanId, setSubmittingPlanId] = useState<string | null>(null)
  const [tickingReview, setTickingReview] = useState(false)

  const showToast = (msg: string) => {
    setToast(msg)
    window.setTimeout(() => setToast(null), 2600)
  }

  const clearPoll = () => {
    if (pollRef.current != null) {
      window.clearInterval(pollRef.current)
      pollRef.current = null
    }
  }

  const fetchState = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const qs = new URLSearchParams({ symbol, market, interval })
      const res = await fetch(`/api/equity-audit/events/state?${qs.toString()}`)
      if (!res.ok) {
        const txt = await res.text().catch(() => '')
        throw new Error(txt || `HTTP ${res.status}`)
      }
      const data = (await res.json()) as EventStateResponse
      setState(data)
      setCfgChannels(data.config.channels || '')
      setCfgMaxCalls(data.config.max_daily_calls || 24)
      setCfgEnabled(Boolean(data.config.enabled))
      setCfgAutoPatrol(data.config.auto_patrol_enabled !== false)
      setCfgPatrolMin(data.config.patrol_interval_min || 60)
      setCfgDailyReview(data.config.daily_review_enabled !== false)
      setCfgReviewHour(data.config.daily_review_hour_bjt ?? 8)
      setCfgJin10Key(data.config.jin10_configured ? '__KEEP__' : '')
    } catch (e) {
      setError(e instanceof Error ? e.message : '加载事件状态机失败')
    } finally {
      setLoading(false)
    }
  }, [symbol, market, interval])

  useEffect(() => {
    if (!open) {
      clearPoll()
      return
    }
    void fetchState()
    return () => clearPoll()
  }, [open, fetchState])

  const handleRunCycle = async () => {
    if (running) return
    setRunning(true)
    setError(null)
    setJobStage('正在提交异步情报研判任务...')
    clearPoll()
    try {
      const res = await fetch('/api/equity-audit/events/run', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ symbol, market, interval, limit: 120, force: true }),
      })
      if (!res.ok) {
        const txt = await res.text().catch(() => '')
        throw new Error(txt || `HTTP ${res.status}`)
      }
      const start = (await res.json()) as EventJobResponse
      const jobId = start.job_id
      setJobStage(start.stage || '运行中...')
      let attempts = 0
      pollRef.current = window.setInterval(async () => {
        attempts += 1
        if (attempts > 90) {
          clearPoll()
          setRunning(false)
          setError('轮询超时（>90s），请稍后刷新查看最新状态。')
          return
        }
        try {
          const jr = await fetch(`/api/equity-audit/events/job/${encodeURIComponent(jobId)}`)
          if (!jr.ok) return
          const job = (await jr.json()) as EventJobResponse
          setJobStage(job.stage || '')
          if (job.status === 'done') {
            clearPoll()
            setRunning(false)
            setJobStage('')
            showToast('本轮情报抓取与状态机研判已完成')
            void fetchState()
          } else if (job.status === 'error') {
            clearPoll()
            setRunning(false)
            setJobStage('')
            setError(job.error || '研判任务失败')
          }
        } catch {
          // transient poll failure, keep trying
        }
      }, 1500)
    } catch (e) {
      setRunning(false)
      setJobStage('')
      setError(e instanceof Error ? e.message : '启动研判任务失败')
    }
  }

  const handleIngestHeadline = async (e: React.FormEvent) => {
    e.preventDefault()
    const title = headlineInput.trim()
    if (title.length < 2 || ingesting) return
    setIngesting(true)
    setError(null)
    try {
      const res = await fetch('/api/equity-audit/events/ingest', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title, symbol, channel: 'manual' }),
      })
      if (!res.ok) {
        const txt = await res.text().catch(() => '')
        throw new Error(txt || `HTTP ${res.status}`)
      }
      const data = (await res.json()) as { accepted: number }
      setHeadlineInput('')
      showToast(data.accepted > 0 ? '已注入情报漏斗并通过去重' : '该情报已被指纹去重或过滤')
      void fetchState()
    } catch (err) {
      setError(err instanceof Error ? err.message : '注入快讯失败')
    } finally {
      setIngesting(false)
    }
  }

  const handleSaveConfig = async () => {
    setSavingCfg(true)
    setError(null)
    const ctrl = new AbortController()
    const timer = window.setTimeout(() => ctrl.abort(), 10_000)
    try {
      const res = await fetch('/api/equity-audit/events/config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        signal: ctrl.signal,
        body: JSON.stringify({
          channels: cfgChannels,
          max_daily_calls: Number(cfgMaxCalls) || 24,
          enabled: cfgEnabled,
          auto_patrol_enabled: cfgAutoPatrol,
          patrol_interval_min: Number(cfgPatrolMin) || 60,
          daily_review_enabled: cfgDailyReview,
          daily_review_hour_bjt: Number(cfgReviewHour),
          jin10_api_key: cfgJin10Key,
        }),
      })
      if (!res.ok) {
        const txt = await res.text().catch(() => '')
        throw new Error(txt || `HTTP ${res.status}`)
      }
      const saved = (await res.json()) as {
        channels: string
        max_daily_calls: number
        enabled: boolean
        jin10_configured: boolean
      }
      setCfgJin10Key(saved.jin10_configured ? '__KEEP__' : '')
      showToast(saved.jin10_configured ? '配置已保存（金十 MCP Key 已生效）' : '情报源与预算配置已保存')
      void fetchState()
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') {
        setError('保存请求超时（>10s），请刷新页面检查配置是否已写入服务端。')
      } else {
        setError(err instanceof Error ? err.message : '保存配置失败')
      }
    } finally {
      window.clearTimeout(timer)
      setSavingCfg(false)
    }
  }

  const handleApplyPaper = async (plan: EventWavePlan) => {
    const pid = plan.id || plan.symbol || ''
    if (!pid || submittingPlanId) return
    setSubmittingPlanId(pid)
    setError(null)
    const ctrl = new AbortController()
    const timer = window.setTimeout(() => ctrl.abort(), 25_000)
    try {
      const res = await fetch('/api/equity-audit/events/apply-paper', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        signal: ctrl.signal,
        body: JSON.stringify({ plan_id: plan.id, symbol: plan.symbol }),
      })
      if (!res.ok) {
        const txt = await res.text().catch(() => '')
        throw new Error(txt || `HTTP ${res.status}`)
      }
      const data = (await res.json()) as {
        allowed?: boolean
        duplicate?: boolean
        gate?: { reason?: string | null; reasons?: string[] }
      }
      if (data.allowed) {
        showToast(
          data.duplicate
            ? `${plan.symbol} 波段计划已在模拟盘中，跳过重复提交`
            : `${plan.symbol} 波段计划已通过 P0 风控并写入模拟盘`
        )
      } else {
        const reasonList = data.gate?.reason ? [data.gate.reason] : (data.gate?.reasons || ['未满足硬风控'])
        setError(`P0 风控拦截：${reasonList.join('；')}`)
      }
      void fetchState()
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') {
        setError('提交模拟盘超时（>25s），已自动刷新状态核对是否写入。')
        void fetchState()
      } else {
        setError(err instanceof Error ? err.message : '提交模拟盘失败')
      }
    } finally {
      window.clearTimeout(timer)
      setSubmittingPlanId(null)
    }
  }

  const handleTriggerReview = async () => {
    if (tickingReview) return
    setTickingReview(true)
    setError(null)
    try {
      const res = await fetch('/api/equity-audit/events/tick', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ force_patrol: false, force_review: true }),
      })
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      const init = (await res.json()) as { job_id?: string }
      if (init.job_id) {
        for (let i = 0; i < 60; i++) {
          await new Promise(r => window.setTimeout(r, 1500))
          const jr = await fetch(`/api/equity-audit/jobs/${encodeURIComponent(init.job_id)}`)
          if (!jr.ok) throw new Error(`轮询复盘任务失败 HTTP ${jr.status}`)
          const jd = (await jr.json()) as { status: string; error?: string | null }
          if (jd.status === 'done') break
          if (jd.status === 'error') throw new Error(jd.error || '每日复盘执行失败')
        }
      }
      showToast('每日 Coach 复盘已完成并写入审计流水')
      void fetchState()
    } catch (err) {
      setError(err instanceof Error ? err.message : '触发复盘失败')
    } finally {
      setTickingReview(false)
    }
  }

  const handleResetState = async () => {
    if (!window.confirm('确认清空当前事件状态机（热/冷池、主线、影子对照与计划）？')) return
    try {
      const res = await fetch('/api/equity-audit/events/reset', { method: 'POST' })
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      showToast('状态机已重置')
      void fetchState()
    } catch (err) {
      setError(err instanceof Error ? err.message : '重置失败')
    }
  }

  if (!open) return null

  const tb = state?.token_bucket
  const st = state?.structure
  const sess = state?.session
  const policyEntries = state?.policy ? Object.entries(state.policy) : []

  const allocCap = sess?.alloc_cap ?? 1.0
  const sessionBadgeCls =
    allocCap >= 0.9
      ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300'
      : allocCap >= 0.5
        ? 'border-amber-500/40 bg-amber-500/15 text-amber-300'
        : 'border-rose-500/40 bg-rose-500/15 text-rose-300'

  const tabs: Array<{ id: ModalTab; label: string; icon: typeof Radar }> = [
    { id: 'overview', label: '总览 & 情报漏斗', icon: Radar },
    { id: 'events', label: '主线 & 事件池', icon: Layers },
    { id: 'plans', label: '波段计划 & 影子对照', icon: Activity },
    { id: 'policy', label: '情报源 & 风控 POLICY', icon: Shield },
  ]

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-3 backdrop-blur-sm">
      <div className="flex max-h-[90vh] w-full max-w-5xl flex-col overflow-hidden rounded-2xl border border-border bg-surface shadow-2xl">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-elevated/60 px-4 py-3">
          <div className="flex flex-wrap items-center gap-2">
            <Radar className="h-4.5 w-4.5 text-amber-400" />
            <h2 className="text-sm font-bold text-foreground">
              事件状态机 · {symbol} ({market.toUpperCase()} · {interval})
            </h2>
            <span className={cn('rounded border px-2 py-0.5 font-mono text-[10.5px] font-semibold', sessionBadgeCls)}>
              {sess?.label || '时段检测中'} · 仓位上限 {Math.round(allocCap * 100)}%
            </span>
            {state?.ai_provider?.configured ? (
              <span className="inline-flex items-center gap-1 rounded border border-emerald-500/35 bg-emerald-500/10 px-1.5 py-0.5 text-[10px] text-emerald-300">
                <Cpu className="h-3 w-3" />
                {state.ai_provider.model || '空间模型'}
              </span>
            ) : (
              <span className="rounded border border-border bg-elevated px-1.5 py-0.5 text-[10px] text-muted">
                规则降级模式（未配 AI Key）
              </span>
            )}
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => void fetchState()}
              disabled={loading}
              className="inline-flex h-7 items-center gap-1 rounded-md border border-border bg-surface px-2 text-[11px] text-secondary hover:text-foreground disabled:opacity-50"
            >
              <RefreshCw className={cn('h-3 w-3', loading && 'animate-spin')} />
              <span>刷新</span>
            </button>
            <button
              type="button"
              onClick={onClose}
              className="rounded-md p-1 text-muted hover:bg-elevated hover:text-foreground"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Tabs */}
        <div className="flex flex-wrap items-center gap-1 border-b border-border bg-surface px-4 py-2">
          {tabs.map(t => {
            const Icon = t.icon
            const active = tab === t.id
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => setTab(t.id)}
                className={cn(
                  'inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition',
                  active
                    ? 'border-amber-500/50 bg-amber-500/15 text-amber-300'
                    : 'border-transparent text-secondary hover:bg-elevated hover:text-foreground',
                )}
              >
                <Icon className="h-3.5 w-3.5" />
                <span>{t.label}</span>
              </button>
            )
          })}
        </div>

        {/* Banners */}
        {error && (
          <div className="mx-4 mt-3 flex items-center gap-2 rounded-lg border border-danger/40 bg-danger/10 px-3 py-2 text-xs text-danger">
            <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
            <span className="flex-1 break-all">{error}</span>
          </div>
        )}
        {toast && (
          <div className="mx-4 mt-3 flex items-center gap-2 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-300">
            <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
            <span>{toast}</span>
          </div>
        )}

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-4 space-y-4">
          {/* TAB 1: Overview & News Funnel */}
          {tab === 'overview' && (
            <>
              {/* Structure & Token Bucket KPIs */}
              <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                <div className="rounded-xl border border-border bg-elevated/40 p-3">
                  <div className="text-[10.5px] text-muted">4H / 48H 分位坐标</div>
                  <div className="mt-1 font-mono text-sm font-bold text-foreground">
                    {fmtPct(st?.range_pos_4h_pct, 1)} / {fmtPct(st?.range_pos_48h_pct, 1)}
                  </div>
                  <div className="mt-0.5 text-[10px] text-secondary">
                    样本 {st?.bars_used ?? 0} 根（容忍休市跳空）
                  </div>
                </div>

                <div className="rounded-xl border border-border bg-elevated/40 p-3">
                  <div className="text-[10.5px] text-muted">ATR 波动率 & 止损地板</div>
                  <div className="mt-1 font-mono text-sm font-bold text-amber-300">
                    {fmtPct(st?.atr1h_pct, 2)}
                  </div>
                  <div className="mt-0.5 text-[10px] text-secondary">
                    波段≥{fmtPct(st?.min_stop_swing_pct, 2)} / 日内≥{fmtPct(st?.min_stop_intraday_pct, 2)}
                  </div>
                </div>

                <div className="rounded-xl border border-border bg-elevated/40 p-3">
                  <div className="text-[10.5px] text-muted">双层令牌桶（本小时）</div>
                  <div className="mt-1 font-mono text-sm font-bold text-sky-300">
                    T0B {tb?.tier0_hour ?? 0}/{tb?.tier0_max_hour ?? 8} · T1 {tb?.tier1_hour ?? 0}/{tb?.tier1_max_hour ?? 4}
                  </div>
                  <div className="mt-0.5 text-[10px] text-secondary">
                    今日汇总 {tb?.daily_digest ?? 0}/{tb?.daily_max ?? 24} 次
                  </div>
                </div>

                <div className="rounded-xl border border-border bg-elevated/40 p-3">
                  <div className="text-[10.5px] text-muted">最近研判方向</div>
                  <div className="mt-1 flex items-center gap-1.5 font-mono text-sm font-bold text-foreground">
                    <span>{state?.last_bias || '待研判'}</span>
                  </div>
                  <div className="mt-0.5 flex items-center gap-1 text-[10px] text-secondary">
                    <Clock className="h-2.5 w-2.5" />
                    <span>{fmtTime(state?.last_ai_at)}</span>
                  </div>
                </div>
              </div>

              {/* Action Bar: Async Run + Manual Headline Inject */}
              <div className="grid gap-3 md:grid-cols-2">
                <div className="rounded-xl border border-amber-500/30 bg-amber-500/5 p-3 space-y-2">
                  <div className="flex items-center justify-between">
                    <div className="text-xs font-semibold text-amber-300">异步情报研判引擎</div>
                    <span className="text-[10px] text-muted">方程式 REST + 金十 MCP</span>
                  </div>
                  <p className="text-[11px] leading-relaxed text-secondary">
                    立即拉取最新快讯，执行中英文实体别名过滤、指纹去重与双层令牌桶调度，后台异步完成研判（防代理超时）。
                  </p>
                  <button
                    type="button"
                    onClick={() => void handleRunCycle()}
                    disabled={running}
                    className="inline-flex h-8 w-full items-center justify-center gap-1.5 rounded-lg bg-amber-500 px-3 text-xs font-semibold text-[#171002] transition hover:brightness-110 disabled:opacity-60"
                  >
                    {running ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
                    <span>{running ? (jobStage || '后台研判中...') : '立即运行一轮情报研判'}</span>
                  </button>
                </div>

                <form onSubmit={e => void handleIngestHeadline(e)} className="rounded-xl border border-border bg-elevated/30 p-3 space-y-2">
                  <div className="flex items-center justify-between">
                    <div className="text-xs font-semibold text-foreground">手动注入快讯 / 模拟突发</div>
                    <span className="text-[10px] text-muted">走同一套别名过滤与去重漏斗</span>
                  </div>
                  <div className="flex gap-2">
                    <input
                      type="text"
                      value={headlineInput}
                      onChange={e => setHeadlineInput(e.target.value)}
                      placeholder={`例如：美联储意外宣布暂停缩表，${symbol} 放量异动`}
                      className="h-8 flex-1 rounded-lg border border-border bg-surface px-2.5 text-xs text-foreground outline-none focus:border-amber-400"
                    />
                    <button
                      type="submit"
                      disabled={ingesting || headlineInput.trim().length < 2}
                      className="inline-flex h-8 items-center gap-1 rounded-lg border border-border bg-surface px-3 text-xs font-medium text-foreground hover:border-amber-400/60 disabled:opacity-50"
                    >
                      <Send className="h-3 w-3" />
                      <span>注入</span>
                    </button>
                  </div>
                  {state?.news_sources && Object.keys(state.news_sources).length > 0 && (
                    <div className="flex flex-wrap gap-2 pt-0.5 text-[10px]">
                      {Object.entries(state.news_sources).map(([k, v]) => (
                        <span
                          key={k}
                          className={cn(
                            'rounded border px-1.5 py-0.5 font-mono',
                            (v.available ?? v.ok)
                              ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-300'
                              : 'border-border bg-surface text-muted',
                          )}
                        >
                          {k}: {(v.available ?? v.ok) ? (v.reason || `${v.count ?? 0}条`) : (v.reason || v.error || '未连接')}
                        </span>
                      ))}
                    </div>
                  )}
                </form>
              </div>

              {/* Funnel Counters & Recent News */}
              <div className="grid gap-3 md:grid-cols-2">
                <div className="rounded-xl border border-border bg-elevated/30 p-3">
                  <div className="mb-2 flex items-center justify-between text-xs font-semibold text-foreground">
                    <span>已入池情报（近 {state?.news_history?.length ?? 0} 条）</span>
                    <span className="font-mono text-[10px] text-muted">
                      过滤漏斗 {state?.funnel?.accepted ?? 0}/{state?.funnel?.raw ?? 0}
                    </span>
                  </div>
                  <div className="max-h-56 space-y-1.5 overflow-y-auto pr-1">
                    {(state?.news_history ?? []).length === 0 ? (
                      <div className="py-6 text-center text-xs text-muted">暂无入池情报，点击上方「立即运行一轮情报研判」或手动注入快讯</div>
                    ) : (
                      state?.news_history.map((n, idx) => (
                        <div key={n.no || idx} className="rounded-lg border border-border/70 bg-surface px-2.5 py-1.5 text-[11px]">
                          <div className="flex items-center justify-between gap-2 text-[10px] text-muted">
                            <span className="font-mono text-amber-300/90">
                              [{n.origin || 'news'}{n.channel ? `·${n.channel}` : ''}]
                              {n.matched_symbols && n.matched_symbols.length > 0 ? ` ${n.matched_symbols.join(',')}` : ''}
                            </span>
                            <span>{fmtTime(n.published_at)}</span>
                          </div>
                          <div className="mt-0.5 leading-snug text-foreground">{n.title}</div>
                        </div>
                      ))
                    )}
                  </div>
                </div>

                <div className="rounded-xl border border-border bg-elevated/30 p-3">
                  <div className="mb-2 flex items-center justify-between text-xs font-semibold text-foreground">
                    <span>被拦截噪音 / 宏观日历</span>
                    <span className="font-mono text-[10px] text-muted">
                      拦截 {state?.noise_news?.length ?? 0} · 日历 {state?.macro_calendar?.length ?? 0}
                    </span>
                  </div>
                  <div className="max-h-56 space-y-1.5 overflow-y-auto pr-1">
                    {(state?.macro_calendar ?? []).map((cal, idx) => (
                      <div key={`cal-${idx}`} className="rounded-lg border border-sky-500/25 bg-sky-500/5 px-2.5 py-1.5 text-[11px]">
                        <div className="flex items-center justify-between text-[10px] text-sky-300">
                          <span>宏观日历 {cal.country || ''}</span>
                          <span className="font-mono">{cal.time || ''}</span>
                        </div>
                        <div className="mt-0.5 text-foreground">{cal.title}</div>
                      </div>
                    ))}
                    {(state?.noise_news ?? []).map((n, idx) => (
                      <div key={`noise-${idx}`} className="rounded-lg border border-border/50 bg-surface/60 px-2.5 py-1.5 text-[11px] text-muted">
                        <div className="flex items-center justify-between text-[10px]">
                          <span>{n.reason || 'noise'}</span>
                          <span>{fmtTime(n.published_at)}</span>
                        </div>
                        <div className="mt-0.5 line-clamp-2">{n.title}</div>
                      </div>
                    ))}
                    {(state?.noise_news?.length ?? 0) === 0 && (state?.macro_calendar?.length ?? 0) === 0 && (
                      <div className="py-6 text-center text-xs text-muted">暂无被拦截噪音或宏观日历事件</div>
                    )}
                  </div>
                </div>
              </div>
            </>
          )}

          {/* TAB 2: Macro Regimes & Hot/Cold Event Pools */}
          {tab === 'events' && (
            <div className="space-y-3">
              <div className="grid gap-3 md:grid-cols-2">
                <div className="rounded-xl border border-border bg-elevated/30 p-3">
                  <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-amber-300">
                    <Flame className="h-3.5 w-3.5" />
                    <span>宏观主线（{state?.macro_regimes?.length ?? 0}）</span>
                  </div>
                  <div className="space-y-1.5">
                    {(state?.macro_regimes ?? []).length === 0 ? (
                      <div className="py-4 text-center text-xs text-muted">暂无活跃宏观主线</div>
                    ) : (
                      state?.macro_regimes.map((ev, i) => (
                        <div key={ev.id || i} className="rounded-lg border border-amber-500/30 bg-surface p-2.5 text-[11.5px]">
                          <div className="flex items-center justify-between">
                            <span className="font-semibold text-foreground">{ev.title || ev.theme || ev.id}</span>
                            <span className="font-mono text-[10px] text-amber-300">
                              {ev.direction || 'neutral'} · 置信度 {fmtNum((ev.confidence ?? 0) * 100, 0)}%
                            </span>
                          </div>
                          {ev.summary && <p className="mt-1 text-[11px] text-secondary">{ev.summary}</p>}
                        </div>
                      ))
                    )}
                  </div>
                </div>

                <div className="rounded-xl border border-border bg-elevated/30 p-3">
                  <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-violet-300">
                    <AlertTriangle className="h-3.5 w-3.5" />
                    <span>灰犀牛储备池（{state?.reserve?.length ?? 0}）</span>
                  </div>
                  <div className="space-y-1.5">
                    {(state?.reserve ?? []).length === 0 ? (
                      <div className="py-4 text-center text-xs text-muted">暂无灰犀牛储备事件</div>
                    ) : (
                      state?.reserve.map((ev, i) => (
                        <div key={ev.id || i} className="rounded-lg border border-violet-500/30 bg-surface p-2.5 text-[11.5px]">
                          <div className="flex items-center justify-between">
                            <span className="font-semibold text-foreground">{ev.title || ev.id}</span>
                            <span className="font-mono text-[10px] text-violet-300">{ev.stage || ev.status || 'reserve'}</span>
                          </div>
                          {ev.summary && <p className="mt-1 text-[11px] text-secondary">{ev.summary}</p>}
                        </div>
                      ))
                    )}
                  </div>
                </div>
              </div>

              <div className="rounded-xl border border-border bg-elevated/30 p-3">
                <div className="mb-2 flex items-center justify-between text-xs font-semibold text-emerald-300">
                  <span>热事件池（{state?.events?.length ?? 0}）</span>
                  <span className="text-[10px] font-normal text-muted">可触发波段计划装配</span>
                </div>
                <div className="space-y-1.5">
                  {(state?.events ?? []).length === 0 ? (
                    <div className="py-4 text-center text-xs text-muted">热事件池为空</div>
                  ) : (
                    state?.events.map((ev, i) => (
                      <div key={ev.id || i} className="rounded-lg border border-emerald-500/25 bg-surface p-2.5 text-[11.5px]">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-semibold text-foreground">{ev.title || ev.id}</span>
                          <div className="flex items-center gap-1.5 font-mono text-[10px]">
                            <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-emerald-300">
                              {ev.direction || 'neutral'}
                            </span>
                            <span className="text-secondary">
                              {ev.symbol || (ev.symbols || []).join(',')} · 置信度 {fmtNum((ev.confidence ?? 0) * 100, 0)}%
                            </span>
                          </div>
                        </div>
                        {ev.summary && <p className="mt-1 text-[11px] text-secondary">{ev.summary}</p>}
                      </div>
                    ))
                  )}
                </div>
              </div>

              <div className="grid gap-3 md:grid-cols-2">
                <div className="rounded-xl border border-border bg-elevated/30 p-3">
                  <div className="mb-2 text-xs font-semibold text-secondary">
                    冷事件归档池（{state?.cold_events?.length ?? 0}）
                  </div>
                  <div className="max-h-40 space-y-1 overflow-y-auto">
                    {(state?.cold_events ?? []).length === 0 ? (
                      <div className="py-3 text-center text-xs text-muted">暂无冷事件</div>
                    ) : (
                      state?.cold_events.map((ev, i) => (
                        <div key={ev.id || i} className="flex items-center justify-between rounded border border-border/60 bg-surface px-2.5 py-1.5 text-[11px]">
                          <span className="truncate text-secondary">{ev.title || ev.id}</span>
                          <span className="shrink-0 font-mono text-[10px] text-muted">{ev.stage || 'cold'}</span>
                        </div>
                      ))
                    )}
                  </div>
                </div>

                <div className="rounded-xl border border-border bg-elevated/30 p-3">
                  <div className="mb-2 text-xs font-semibold text-secondary">
                    异动脉冲监控 Spike Watches（{state?.spike_watches?.length ?? 0}）
                  </div>
                  <div className="max-h-40 space-y-1 overflow-y-auto">
                    {(state?.spike_watches ?? []).length === 0 ? (
                      <div className="py-3 text-center text-xs text-muted">暂无异动脉冲</div>
                    ) : (
                      state?.spike_watches.map((ev, i) => (
                        <div key={ev.id || i} className="flex items-center justify-between rounded border border-border/60 bg-surface px-2.5 py-1.5 text-[11px]">
                          <span className="truncate text-foreground">{ev.symbol || ev.title || ev.id}</span>
                          <span className="shrink-0 font-mono text-[10px] text-amber-300">{ev.direction || 'watch'}</span>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* TAB 3: Armed Wave Plans & Shadow Comparison */}
          {tab === 'plans' && (
            <div className="space-y-3">
              <div className="rounded-xl border border-border bg-elevated/30 p-3">
                <div className="mb-2 flex items-center justify-between text-xs font-semibold text-foreground">
                  <span>已装配波段计划（{state?.plans?.length ?? 0}）</span>
                  <span className="text-[10px] font-normal text-muted">需满足净盈亏比 ≥ 1.5 与 ATR 止损地板</span>
                </div>
                {(state?.plans ?? []).length === 0 ? (
                  <div className="py-6 text-center text-xs text-muted">暂无满足风控地板的已装配波段计划</div>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-[11px]">
                      <thead>
                        <tr className="border-b border-border text-[10px] text-muted">
                          <th className="py-1.5 pr-2">标的/方向</th>
                          <th className="py-1.5 pr-2">状态</th>
                          <th className="py-1.5 pr-2">入场区间</th>
                          <th className="py-1.5 pr-2">结构位</th>
                          <th className="py-1.5 pr-2">止损价</th>
                          <th className="py-1.5 pr-2">止盈价</th>
                          <th className="py-1.5 pr-2 text-right">净 R/R</th>
                          <th className="py-1.5 text-right">联动操作</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border/50 font-mono">
                        {state?.plans.map((p, i) => (
                          <tr key={p.id || i}>
                            <td className="py-2 pr-2 font-sans">
                              <span className="font-semibold text-foreground">{p.symbol}</span>{' '}
                              <span className={p.side === 'long' ? 'text-bull' : 'text-danger'}>
                                {p.side === 'long' ? '多' : '空'}
                              </span>
                            </td>
                            <td className="py-2 pr-2 text-amber-300">{p.status || 'armed'}</td>
                            <td className="py-2 pr-2 text-secondary">
                              {Array.isArray(p.entry_zone) && p.entry_zone.length >= 2
                                ? `${fmtNum(p.entry_zone[0])} ~ ${fmtNum(p.entry_zone[1])}`
                                : '--'}
                            </td>
                            <td className="py-2 pr-2 text-secondary">{fmtNum(p.structure_price)}</td>
                            <td className="py-2 pr-2 text-danger">{fmtNum(p.stop_price)}</td>
                            <td className="py-2 pr-2 text-bull">{fmtNum(p.take_profit_price)}</td>
                            <td className="py-2 pr-2 text-right font-bold text-foreground">{fmtNum(p.rr_net, 2)}</td>
                            <td className="py-2 text-right font-sans">
                              <div className="inline-flex items-center gap-1">
                                {onPlotPlan && (
                                  <button
                                    type="button"
                                    onClick={() => { onPlotPlan(p); showToast(`已将 ${p.symbol} 计划线画到 K 线图`) }}
                                    className="rounded border border-sky-500/40 bg-sky-500/10 px-1.5 py-0.5 text-[10px] text-sky-300 hover:bg-sky-500/20"
                                  >
                                    画到K线
                                  </button>
                                )}
                                <button
                                  type="button"
                                  disabled={submittingPlanId === (p.id || p.symbol) || p.status === 'paper_submitted'}
                                  onClick={() => void handleApplyPaper(p)}
                                  className="rounded border border-emerald-500/40 bg-emerald-500/10 px-1.5 py-0.5 text-[10px] text-emerald-300 hover:bg-emerald-500/20 disabled:opacity-50"
                                >
                                  {p.status === 'paper_submitted' ? '已入模拟盘' : (submittingPlanId === (p.id || p.symbol) ? '校验中...' : '提交模拟盘')}
                                </button>
                              </div>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              {(state?.rejected_plans ?? []).length > 0 && (
                <div className="rounded-xl border border-amber-500/25 bg-amber-500/5 p-3">
                  <div className="mb-1.5 text-xs font-semibold text-amber-300">
                    未成单风控拦截原因（近 {state?.rejected_plans?.length ?? 0} 条）
                  </div>
                  <div className="max-h-28 space-y-1 overflow-y-auto text-[11px]">
                    {state?.rejected_plans?.map((r, idx) => (
                      <div key={idx} className="flex items-center justify-between gap-2 rounded bg-surface/80 px-2 py-1">
                        <span className="font-mono font-semibold text-foreground">{r.symbol}</span>
                        <span className="flex-1 text-secondary">{r.reason}</span>
                        <span className="shrink-0 text-[10px] text-muted">{fmtTime(r.ts)}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div className="grid gap-3 md:grid-cols-2">
                <div className="rounded-xl border border-border bg-elevated/30 p-3">
                  <div className="mb-2 text-xs font-semibold text-foreground">
                    影子对照记录（{state?.shadow_results?.length ?? 0}）
                  </div>
                  <div className="max-h-48 space-y-1.5 overflow-y-auto">
                    {(state?.shadow_results ?? []).length === 0 ? (
                      <div className="py-4 text-center text-xs text-muted">暂无影子对照结果</div>
                    ) : (
                      state?.shadow_results.map((r, i) => {
                        const out = String(r.outcome || 'tracking')
                        const outLabel =
                          out === 'hit_tp' ? '止盈命中' : out === 'hit_sl' ? '止损触发' : out === 'expired' ? '已到期' : '追踪中'
                        const outCls =
                          out === 'hit_tp'
                            ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300'
                            : out === 'hit_sl'
                              ? 'border-rose-500/40 bg-rose-500/15 text-rose-300'
                              : out === 'expired'
                                ? 'border-slate-500/40 bg-slate-500/15 text-slate-300'
                                : 'border-amber-500/40 bg-amber-500/15 text-amber-300'
                        return (
                          <div key={i} className="rounded-lg border border-border/60 bg-surface px-2.5 py-1.5 text-[11px]">
                            <div className="flex items-center justify-between gap-2">
                              <div className="flex items-center gap-1.5 font-mono font-semibold text-foreground">
                                <span>{r.symbol}</span>
                                <span className={cn('rounded px-1 text-[10px]', r.ai_side === 'short' ? 'bg-rose-500/15 text-rose-300' : 'bg-emerald-500/15 text-emerald-300')}>
                                  {r.ai_side === 'short' ? '空' : '多'}
                                </span>
                                <span className={cn('rounded border px-1 text-[10px] font-normal', outCls)}>{outLabel}</span>
                              </div>
                              <span className={cn('font-mono text-[10.5px] font-semibold', (r.pnl_pct ?? 0) >= 0 ? 'text-bull' : 'text-danger')}>
                                {(r.pnl_pct ?? 0) > 0 ? '+' : ''}{fmtPct(r.pnl_pct)}
                              </span>
                            </div>
                            {r.note && <div className="mt-0.5 text-[10.5px] text-secondary">{r.note}</div>}
                          </div>
                        )
                      })
                    )}
                  </div>
                </div>

                <div className="rounded-xl border border-border bg-elevated/30 p-3">
                  <div className="mb-2 text-xs font-semibold text-foreground">
                    审计流水（{state?.audit?.length ?? 0}）
                  </div>
                  <div className="max-h-48 space-y-1 overflow-y-auto">
                    {(state?.audit ?? []).length === 0 ? (
                      <div className="py-4 text-center text-xs text-muted">暂无审计流水</div>
                    ) : (
                      state?.audit.map((a, i) => {
                        const raw = a as Record<string, unknown>
                        const isErr = raw.ok === false
                        const title = String(a.action || a.type || raw.mode || 'event')
                        const tsVal = Number(a.ts || raw.at || 0)
                        const detail = String(a.detail || raw.reason || a.symbol || '')
                        return (
                          <div key={i} className={cn('rounded border px-2.5 py-1.5 text-[11px]', isErr ? 'border-danger/40 bg-danger/5' : 'border-border/60 bg-surface')}>
                            <div className="flex items-center justify-between text-[10px] text-muted">
                              <span className={cn('font-mono', isErr ? 'text-danger' : 'text-amber-300/90')}>
                                {title}{a.symbol ? ` · ${a.symbol}` : ''}{isErr ? ' [异常]' : ''}
                              </span>
                              <span>{fmtTime(tsVal)}</span>
                            </div>
                            <div className="mt-0.5 text-secondary">{detail}</div>
                          </div>
                        )
                      })
                    )}
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* TAB 4: Intelligence Sources & POLICY Hard Limits */}
          {tab === 'policy' && (
            <div className="grid gap-4 md:grid-cols-2">
              <div className="rounded-xl border border-border bg-elevated/30 p-3.5 space-y-3">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                  <Sliders className="h-3.5 w-3.5 text-amber-400" />
                  <span>情报源与每日调用预算</span>
                </div>

                <label className="block space-y-1 text-[11px] text-secondary">
                  <span>金十 MCP API Key（留空或保持掩码不覆盖）</span>
                  <input
                    type="password"
                    value={cfgJin10Key}
                    onChange={e => setCfgJin10Key(e.target.value)}
                    placeholder={state?.config.jin10_configured ? '已配置（修改请输入新 Key）' : '可选，未配置时仍使用方程式新闻'}
                    className="h-8 w-full rounded-lg border border-border bg-surface px-2.5 font-mono text-xs text-foreground outline-none focus:border-amber-400"
                  />
                </label>

                <label className="block space-y-1 text-[11px] text-secondary">
                  <span>订阅频道（逗号分隔）</span>
                  <input
                    type="text"
                    value={cfgChannels}
                    onChange={e => setCfgChannels(e.target.value)}
                    placeholder="all,macro,crypto,us,breaking"
                    className="h-8 w-full rounded-lg border border-border bg-surface px-2.5 font-mono text-xs text-foreground outline-none focus:border-amber-400"
                  />
                </label>

                <label className="block space-y-1 text-[11px] text-secondary">
                  <span>每日汇总研判上限（1 ~ 200）</span>
                  <input
                    type="number"
                    min={1}
                    max={200}
                    value={cfgMaxCalls}
                    onChange={e => setCfgMaxCalls(Number(e.target.value))}
                    className="h-8 w-32 rounded-lg border border-border bg-surface px-2.5 font-mono text-xs text-foreground outline-none focus:border-amber-400"
                  />
                </label>

                <label className="flex items-center gap-2 text-xs text-foreground">
                  <input
                    type="checkbox"
                    checked={cfgEnabled}
                    onChange={e => setCfgEnabled(e.target.checked)}
                    className="h-3.5 w-3.5 accent-amber-400"
                  />
                  <span>启用事件状态机情报抓取</span>
                </label>

                <div className="space-y-2 rounded-lg border border-border/70 bg-surface/60 p-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-foreground">
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={cfgAutoPatrol}
                        onChange={e => setCfgAutoPatrol(e.target.checked)}
                        className="h-3.5 w-3.5 accent-amber-400"
                      />
                      <span>每小时自动巡检</span>
                    </label>
                    <label className="flex items-center gap-1 text-[10.5px] text-secondary">
                      <span>间隔</span>
                      <input
                        type="number"
                        min={15}
                        max={720}
                        value={cfgPatrolMin}
                        onChange={e => setCfgPatrolMin(Number(e.target.value))}
                        className="h-6 w-14 rounded border border-border bg-surface px-1.5 font-mono text-[11px] text-foreground"
                      />
                      <span>分钟</span>
                    </label>
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-foreground">
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={cfgDailyReview}
                        onChange={e => setCfgDailyReview(e.target.checked)}
                        className="h-3.5 w-3.5 accent-emerald-400"
                      />
                      <span>每日定时复盘（北京时间）</span>
                    </label>
                    <label className="flex items-center gap-1 text-[10.5px] text-secondary">
                      <span>每天</span>
                      <input
                        type="number"
                        min={0}
                        max={23}
                        value={cfgReviewHour}
                        onChange={e => setCfgReviewHour(Number(e.target.value))}
                        className="h-6 w-12 rounded border border-border bg-surface px-1.5 font-mono text-[11px] text-foreground"
                      />
                      <span>:00</span>
                    </label>
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5 text-[10px] text-muted">
                    <span>
                      上次巡检：{fmtTime(state?.scheduler?.last_patrol_at)} · 上次复盘：{state?.scheduler?.last_daily_review_day || '未运行'}
                    </span>
                    <button
                      type="button"
                      disabled={tickingReview}
                      onClick={() => void handleTriggerReview()}
                      className="rounded border border-emerald-500/35 bg-emerald-500/10 px-2 py-0.5 text-emerald-300 hover:bg-emerald-500/20 disabled:opacity-50"
                    >
                      {tickingReview ? '复盘中...' : '立即复盘一次'}
                    </button>
                  </div>
                </div>

                <div className="flex items-center gap-2 pt-1">
                  <button
                    type="button"
                    onClick={() => void handleSaveConfig()}
                    disabled={savingCfg}
                    className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-amber-500 px-3 text-xs font-semibold text-[#171002] hover:brightness-110 disabled:opacity-60"
                  >
                    <Save className="h-3.5 w-3.5" />
                    <span>{savingCfg ? '保存中...' : '保存配置'}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleResetState()}
                    className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-danger/35 bg-danger/10 px-3 text-xs font-medium text-danger hover:bg-danger/20"
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                    <span>重置状态机</span>
                  </button>
                </div>
              </div>

              <div className="rounded-xl border border-border bg-elevated/30 p-3.5 space-y-2.5">
                <div className="flex items-center justify-between text-xs font-semibold text-foreground">
                  <span className="inline-flex items-center gap-1.5">
                    <Shield className="h-3.5 w-3.5 text-emerald-400" />
                    <span>POLICY 硬风控包络（只读）</span>
                  </span>
                  <span className="font-mono text-[10px] text-muted">AI 不可越权修改</span>
                </div>
                <div className="grid max-h-72 grid-cols-2 gap-1.5 overflow-y-auto pr-1 text-[11px]">
                  {policyEntries.map(([k, v]) => (
                    <div key={k} className="flex items-center justify-between gap-2 rounded-lg border border-border/60 bg-surface px-2.5 py-1.5">
                      <span className="truncate font-mono text-[10px] text-muted">{k}</span>
                      <span className="shrink-0 font-mono font-semibold text-foreground">{String(v)}</span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
