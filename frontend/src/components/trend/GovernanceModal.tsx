import { useCallback, useEffect, useState } from 'react'
import { AlertTriangle, CheckCircle2, ShieldCheck, Trophy, X, XCircle } from 'lucide-react'
import { cn } from '@/lib/cn'

interface GovernanceModalProps {
  open: boolean
  onClose: () => void
  symbol: string
  market: string
  interval: string
  defaultEntry: number | null
  defaultStop: number | null
  defaultSpreadBps?: number | null
}

interface KillSwitchItem {
  code: string
  label: string
  tripped: boolean
  detail: string
}

interface RiskGateCheckResponse {
  overall_allowed: boolean
  tripped_count: number
  pre_trade: {
    allowed: boolean
    reason: string | null
    drawdown_pct: number
    brake_scale: number
    brake_label: string
    risk_usd: number
    recommended_units: number
    recommended_notional: number
    spread_bps: number
    data_age_ms: number
  }
  kill_switches: KillSwitchItem[]
}

interface TrialRow {
  trial: string
  timestamp_utc: string
  symbol: string
  interval: string
  idea: string
  area: string
  by: string
  verdict: string
  t_stat: string
  luck_bar: string
  trades: string
  exam_cutoff: string
  notes: string
}

interface TrialsListResponse {
  total_trials: number
  current_luck_bar: number
  trials: TrialRow[]
}

interface PromotionGateResponse {
  symbol: string
  market: string
  interval: string
  champion_rule: string
  challenger_rule: string
  practice_bars: number
  exam_bars: number
  exam_cutoff: string
  practice_t_challenger: number
  practice_trades: number
  gate: {
    promoted: boolean
    verdict: string
    total_trials: number
    luck_bar: number
    challenger_trades: number
    t_challenger: number
    t_champion: number
    t_gain_vs_champion: number
    dd_challenger_pct: number
    dd_champion_pct: number
    checks: Array<{
      id: string
      label: string
      passed: boolean
    }>
  }
}

const RULE_OPTIONS = [
  { id: 'trend50', label: 'Trend50 趋势突破 (基准冠军)' },
  { id: 'trend50_vol_filter', label: 'Trend50 + 量能过滤' },
  { id: 'ema_cross', label: 'EMA 12/26 趋势交叉' },
  { id: 'snapback', label: 'RSI20 超卖回归 (Snapback)' },
]

export function GovernanceModal({
  open,
  onClose,
  symbol,
  market,
  interval,
  defaultEntry,
  defaultStop,
  defaultSpreadBps,
}: GovernanceModalProps) {
  const [tab, setTab] = useState<'risk' | 'promote'>('risk')

  // P0 Risk Gate form states
  const [equity, setEquity] = useState('100000')
  const [peak, setPeak] = useState('100000')
  const [entry, setEntry] = useState('')
  const [stop, setStop] = useState('')
  const [spreadBps, setSpreadBps] = useState('3.0')
  const [dataAgeMs, setDataAgeMs] = useState('350')
  const [dayPnlPct, setDayPnlPct] = useState('0.0')
  const [silentMinutes, setSilentMinutes] = useState('0')
  const [promotionsThisWeek, setPromotionsThisWeek] = useState('0')
  const [riskLoading, setRiskLoading] = useState(false)
  const [riskErr, setRiskErr] = useState<string | null>(null)
  const [riskRes, setRiskRes] = useState<RiskGateCheckResponse | null>(null)

  // P1 Trial Ledger & Promotion states
  const [trialsData, setTrialsData] = useState<TrialsListResponse | null>(null)
  const [trialsLoading, setTrialsLoading] = useState(false)
  const [championRule, setChampionRule] = useState('trend50')
  const [challengerRule, setChallengerRule] = useState('trend50_vol_filter')
  const [examSplit, setExamSplit] = useState('0.35')
  const [feeBps, setFeeBps] = useState('10')
  const [promoteLoading, setPromoteLoading] = useState(false)
  const [promoteErr, setPromoteErr] = useState<string | null>(null)
  const [promoteRes, setPromoteRes] = useState<PromotionGateResponse | null>(null)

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

  useEffect(() => {
    if (!open) return
    if (defaultEntry != null && defaultEntry > 0) {
      setEntry(defaultEntry.toFixed(defaultEntry >= 100 ? 2 : 4))
    }
    if (defaultStop != null && defaultStop > 0) {
      setStop(defaultStop.toFixed(defaultStop >= 100 ? 2 : 4))
    }
    if (defaultSpreadBps != null && Number.isFinite(defaultSpreadBps)) {
      setSpreadBps(defaultSpreadBps.toFixed(2))
    }
  }, [open, defaultEntry, defaultStop, defaultSpreadBps])

  const runRiskCheck = useCallback(async () => {
    const eqVal = Number(equity)
    const pkVal = Number(peak)
    const enVal = Number(entry)
    const stVal = Number(stop)
    if (!Number.isFinite(eqVal) || eqVal <= 0 || !Number.isFinite(enVal) || enVal <= 0 || !Number.isFinite(stVal) || stVal <= 0) {
      setRiskErr('请填写有效的净值、入场价与止损价')
      return
    }
    setRiskLoading(true)
    setRiskErr(null)
    try {
      const resp = await fetch('/api/equity-audit/risk-gate/check', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          equity: eqVal,
          peak: Math.max(pkVal || eqVal, eqVal),
          entry: enVal,
          stop: stVal,
          spread_bps: Math.max(0, Number(spreadBps) || 0),
          data_age_ms: Math.max(0, Number(dataAgeMs) || 0),
          day_pnl_pct: (Number(dayPnlPct) || 0) / 100,
          silent_minutes: Math.max(0, Number(silentMinutes) || 0),
          promotions_this_week: Math.max(0, Math.floor(Number(promotionsThisWeek) || 0)),
        }),
      })
      if (!resp.ok) {
        const txt = await resp.text()
        throw new Error(txt || `HTTP ${resp.status}`)
      }
      const data = (await resp.json()) as RiskGateCheckResponse
      setRiskRes(data)
    } catch (err) {
      setRiskErr(err instanceof Error ? err.message : '风控核验请求失败')
    } finally {
      setRiskLoading(false)
    }
  }, [equity, peak, entry, stop, spreadBps, dataAgeMs, dayPnlPct, silentMinutes, promotionsThisWeek])

  const loadTrials = useCallback(async () => {
    setTrialsLoading(true)
    try {
      const resp = await fetch('/api/equity-audit/governance/trials')
      if (resp.ok) {
        const data = (await resp.json()) as TrialsListResponse
        setTrialsData(data)
      }
    } finally {
      setTrialsLoading(false)
    }
  }, [])

  const runPromotion = useCallback(async () => {
    setPromoteLoading(true)
    setPromoteErr(null)
    try {
      const resp = await fetch('/api/equity-audit/governance/promote', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          symbol,
          market,
          interval,
          champion_rule: championRule,
          challenger_rule: challengerRule,
          exam_split_ratio: Math.min(0.6, Math.max(0.15, Number(examSplit) || 0.35)),
          fee_bps: Math.max(0, Number(feeBps) || 10),
          area: 'entries',
        }),
      })
      if (!resp.ok) {
        const errJson = await resp.json().catch(() => null)
        throw new Error(errJson?.detail || `HTTP ${resp.status}`)
      }
      const data = (await resp.json()) as PromotionGateResponse
      setPromoteRes(data)
      void loadTrials()
    } catch (err) {
      setPromoteErr(err instanceof Error ? err.message : '晋升检验失败')
    } finally {
      setPromoteLoading(false)
    }
  }, [symbol, market, interval, championRule, challengerRule, examSplit, feeBps, loadTrials])

  useEffect(() => {
    if (!open) return
    void loadTrials()
  }, [open, loadTrials])

  useEffect(() => {
    if (open && tab === 'risk' && Number(entry) > 0 && Number(stop) > 0 && !riskRes && !riskLoading) {
      void runRiskCheck()
    }
  }, [open, tab, entry, stop, riskRes, riskLoading, runRiskCheck])

  if (!open) return null

  const stopDist = Math.abs((Number(entry) || 0) - (Number(stop) || 0))

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      onMouseDown={e => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div className="flex max-h-[86vh] w-full max-w-4xl flex-col overflow-hidden rounded-xl border border-border bg-surface shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-border px-4 py-3">
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-accent" />
            <span className="text-sm font-semibold text-foreground">
              风控闸门与策略晋升治理（{symbol} · {interval}）
            </span>
          </div>
          <div className="flex items-center gap-2">
            <div className="inline-flex rounded-lg border border-border bg-base p-0.5 text-[11px]">
              <button
                type="button"
                onClick={() => setTab('risk')}
                className={cn(
                  'rounded-md px-2.5 py-1 font-medium transition',
                  tab === 'risk' ? 'bg-accent/20 text-accent' : 'text-secondary hover:text-foreground',
                )}
              >
                P0 硬风控闸门 & 熔断
              </button>
              <button
                type="button"
                onClick={() => setTab('promote')}
                className={cn(
                  'rounded-md px-2.5 py-1 font-medium transition',
                  tab === 'promote' ? 'bg-accent/20 text-accent' : 'text-secondary hover:text-foreground',
                )}
              >
                P1 试验账本 & 三关晋升
              </button>
            </div>
            <button
              type="button"
              onClick={onClose}
              className="rounded-md p-1 text-secondary hover:bg-elevated hover:text-foreground"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-4">
          {tab === 'risk' ? (
            <div className="space-y-4">
              {/* Inputs */}
              <div className="grid grid-cols-2 gap-3 rounded-lg border border-border bg-base/50 p-3 text-xs sm:grid-cols-3">
                <label className="space-y-1">
                  <span className="text-[10.5px] text-muted">账户当前净值 ($)</span>
                  <input
                    value={equity}
                    onChange={e => setEquity(e.target.value)}
                    className="w-full rounded border border-border bg-surface px-2 py-1 font-mono text-foreground"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[10.5px] text-muted">历史峰值净值 ($)</span>
                  <input
                    value={peak}
                    onChange={e => setPeak(e.target.value)}
                    className="w-full rounded border border-border bg-surface px-2 py-1 font-mono text-foreground"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[10.5px] text-muted">计划入场价</span>
                  <input
                    value={entry}
                    onChange={e => setEntry(e.target.value)}
                    className="w-full rounded border border-border bg-surface px-2 py-1 font-mono text-foreground"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[10.5px] text-muted">结构止损价</span>
                  <input
                    value={stop}
                    onChange={e => setStop(e.target.value)}
                    className="w-full rounded border border-border bg-surface px-2 py-1 font-mono text-foreground"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[10.5px] text-muted">盘口点差 (bps，上限 25)</span>
                  <input
                    value={spreadBps}
                    onChange={e => setSpreadBps(e.target.value)}
                    className="w-full rounded border border-border bg-surface px-2 py-1 font-mono text-foreground"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[10.5px] text-muted">行情延迟 (ms，上限 5000)</span>
                  <input
                    value={dataAgeMs}
                    onChange={e => setDataAgeMs(e.target.value)}
                    className="w-full rounded border border-border bg-surface px-2 py-1 font-mono text-foreground"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[10.5px] text-muted">当日盈亏 (%)（≤-2% 熔断）</span>
                  <input
                    value={dayPnlPct}
                    onChange={e => setDayPnlPct(e.target.value)}
                    className="w-full rounded border border-border bg-surface px-2 py-1 font-mono text-foreground"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[10.5px] text-muted">系统静默时长 (分钟，≥120 熔断)</span>
                  <input
                    value={silentMinutes}
                    onChange={e => setSilentMinutes(e.target.value)}
                    className="w-full rounded border border-border bg-surface px-2 py-1 font-mono text-foreground"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[10.5px] text-muted">本周规则晋升次数（&gt;1 锁定）</span>
                  <input
                    value={promotionsThisWeek}
                    onChange={e => setPromotionsThisWeek(e.target.value)}
                    className="w-full rounded border border-border bg-surface px-2 py-1 font-mono text-foreground"
                  />
                </label>
              </div>

              <div className="flex items-center justify-between">
                <div className="text-[11px] text-muted">
                  回撤阶梯刹车：&lt;5% → 1.0x · 5~10% → 0.5x · 10~15% → 0.25x · ≥15% → 0.0x 强制空仓
                </div>
                <button
                  type="button"
                  onClick={() => void runRiskCheck()}
                  disabled={riskLoading}
                  className="inline-flex items-center gap-1.5 rounded-md border border-accent/50 bg-accent/15 px-3 py-1.5 text-xs font-semibold text-accent hover:bg-accent/25 disabled:opacity-50"
                >
                  <ShieldCheck className="h-3.5 w-3.5" />
                  <span>{riskLoading ? '核验中...' : '执行硬风控核验'}</span>
                </button>
              </div>

              {riskErr && (
                <div className="rounded-lg border border-danger/40 bg-danger/10 px-3 py-2 text-xs text-danger">
                  {riskErr}
                </div>
              )}

              {riskRes && (
                <div className="space-y-3">
                  {/* Overall Verdict Banner */}
                  <div
                    className={cn(
                      'flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3.5 py-2.5',
                      riskRes.overall_allowed
                        ? 'border-bull/40 bg-bull/10 text-bull'
                        : 'border-danger/40 bg-danger/10 text-danger',
                    )}
                  >
                    <div className="flex items-center gap-2 text-xs font-semibold">
                      {riskRes.overall_allowed ? (
                        <CheckCircle2 className="h-4 w-4" />
                      ) : (
                        <AlertTriangle className="h-4 w-4" />
                      )}
                      <span>
                        {riskRes.overall_allowed
                          ? '硬风控放行 · 允许按建议仓位下单'
                          : `硬风控拦截 · ${riskRes.pre_trade.reason || '触发硬熔断开关'}${
                              riskRes.tripped_count > 0 ? `（共触发 ${riskRes.tripped_count} 把硬熔断）` : ''
                            }`}
                      </span>
                    </div>
                    <span className="font-mono text-[11px]">
                      当前回撤 {riskRes.pre_trade.drawdown_pct.toFixed(2)}% · {riskRes.pre_trade.brake_label}
                    </span>
                  </div>

                  {/* Sizing KPIs */}
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                    <div className="rounded-lg border border-border bg-base/40 p-2.5">
                      <div className="text-[10.5px] text-muted">单笔风险预算 (0.5%)</div>
                      <div className="mt-0.5 font-mono text-sm font-semibold text-foreground">
                        ${riskRes.pre_trade.risk_usd.toFixed(2)}
                      </div>
                    </div>
                    <div className="rounded-lg border border-border bg-base/40 p-2.5">
                      <div className="text-[10.5px] text-muted">止损距离 (1R)</div>
                      <div className="mt-0.5 font-mono text-sm font-semibold text-foreground">
                        {stopDist.toFixed(4)}
                      </div>
                    </div>
                    <div className="rounded-lg border border-border bg-base/40 p-2.5">
                      <div className="text-[10.5px] text-muted">建议下单数量 (Units)</div>
                      <div className="mt-0.5 font-mono text-sm font-semibold text-accent">
                        {riskRes.pre_trade.recommended_units.toFixed(4)}
                      </div>
                    </div>
                    <div className="rounded-lg border border-border bg-base/40 p-2.5">
                      <div className="text-[10.5px] text-muted">建议名义仓位 ($)</div>
                      <div className="mt-0.5 font-mono text-sm font-semibold text-bull">
                        ${riskRes.pre_trade.recommended_notional.toFixed(2)}
                      </div>
                    </div>
                  </div>

                  {/* 4 Kill Switches */}
                  <div>
                    <div className="mb-2 text-[11px] font-semibold text-secondary">四把硬熔断开关状态</div>
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                      {riskRes.kill_switches.map(sw => (
                        <div
                          key={sw.code}
                          className={cn(
                            'flex items-start justify-between rounded-lg border p-2.5 text-xs',
                            sw.tripped
                              ? 'border-danger/45 bg-danger/10 text-danger'
                              : 'border-border bg-base/40 text-secondary',
                          )}
                        >
                          <div>
                            <div className="font-semibold text-foreground">{sw.label}</div>
                            <div className="mt-0.5 text-[10.5px]">{sw.detail}</div>
                          </div>
                          <span
                            className={cn(
                              'shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold',
                              sw.tripped ? 'bg-danger/20 text-danger' : 'bg-bull/15 text-bull',
                            )}
                          >
                            {sw.tripped ? '已熔断' : '正常'}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div className="space-y-4">
              {/* Top Ledger KPIs */}
              <div className="grid grid-cols-3 gap-3 rounded-lg border border-border bg-base/50 p-3 text-xs">
                <div>
                  <div className="text-[10.5px] text-muted">累计已试想法总数 N (只增不删)</div>
                  <div className="mt-0.5 font-mono text-[15px] font-semibold text-foreground">
                    {trialsData ? trialsData.total_trials : '--'}
                  </div>
                </div>
                <div>
                  <div className="text-[10.5px] text-muted">当前动态运气门槛 luck_bar(N)</div>
                  <div className="mt-0.5 font-mono text-[15px] font-semibold text-amber-300">
                    {trialsData ? `t > ${trialsData.current_luck_bar.toFixed(2)}` : '--'}
                  </div>
                </div>
                <div>
                  <div className="text-[10.5px] text-muted">诚实回测防线</div>
                  <div className="mt-0.5 text-[11px] font-medium text-sky-300">
                    严格 shift(1) 下一根执行 · 样本外三关否决
                  </div>
                </div>
              </div>

              {/* Promotion Runner Form */}
              <div className="grid grid-cols-2 gap-3 rounded-lg border border-border bg-base/40 p-3 text-xs sm:grid-cols-4">
                <label className="space-y-1">
                  <span className="text-[10.5px] text-muted">冠军规则 (Champion)</span>
                  <select
                    value={championRule}
                    onChange={e => setChampionRule(e.target.value)}
                    className="w-full rounded border border-border bg-surface px-2 py-1 text-foreground"
                  >
                    {RULE_OPTIONS.map(o => (
                      <option key={o.id} value={o.id}>
                        {o.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="space-y-1">
                  <span className="text-[10.5px] text-muted">挑战者规则 (Challenger)</span>
                  <select
                    value={challengerRule}
                    onChange={e => setChallengerRule(e.target.value)}
                    className="w-full rounded border border-border bg-surface px-2 py-1 text-foreground"
                  >
                    {RULE_OPTIONS.map(o => (
                      <option key={o.id} value={o.id}>
                        {o.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="space-y-1">
                  <span className="text-[10.5px] text-muted">样本外考试期占比</span>
                  <input
                    value={examSplit}
                    onChange={e => setExamSplit(e.target.value)}
                    className="w-full rounded border border-border bg-surface px-2 py-1 font-mono text-foreground"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[10.5px] text-muted">单边手续费+滑点 (bps)</span>
                  <input
                    value={feeBps}
                    onChange={e => setFeeBps(e.target.value)}
                    className="w-full rounded border border-border bg-surface px-2 py-1 font-mono text-foreground"
                  />
                </label>
              </div>

              <div className="flex items-center justify-between">
                <span className="text-[11px] text-muted">
                  每次检验都会永久写入 trials.csv 并拉高未来门槛，防止无限试参过拟合。
                </span>
                <button
                  type="button"
                  onClick={() => void runPromotion()}
                  disabled={promoteLoading}
                  className="inline-flex items-center gap-1.5 rounded-md border border-amber-500/50 bg-amber-500/15 px-3 py-1.5 text-xs font-semibold text-amber-300 hover:bg-amber-500/25 disabled:opacity-50"
                >
                  <Trophy className="h-3.5 w-3.5" />
                  <span>{promoteLoading ? '样本外检验中...' : '运行三关晋升测试'}</span>
                </button>
              </div>

              {promoteErr && (
                <div className="rounded-lg border border-danger/40 bg-danger/10 px-3 py-2 text-xs text-danger">
                  {promoteErr}
                </div>
              )}

              {promoteRes && (
                <div className="space-y-2.5 rounded-lg border border-border bg-base/50 p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                    <div className="flex items-center gap-2 font-semibold">
                      {promoteRes.gate.promoted ? (
                        <CheckCircle2 className="h-4 w-4 text-bull" />
                      ) : (
                        <XCircle className="h-4 w-4 text-danger" />
                      )}
                      <span className={promoteRes.gate.promoted ? 'text-bull' : 'text-danger'}>
                        裁决：{promoteRes.gate.promoted ? '三关全过 · 允许晋升' : '未通过 · 驳回挑战者'} ({promoteRes.gate.verdict})
                      </span>
                    </div>
                    <div className="font-mono text-[11px] text-secondary">
                      训练 {promoteRes.practice_bars}K / 考试 {promoteRes.exam_bars}K (切分日 {promoteRes.exam_cutoff}) ·
                      考试期交易 {promoteRes.gate.challenger_trades} 笔
                    </div>
                  </div>
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                    {promoteRes.gate.checks.map(chk => (
                      <div
                        key={chk.id}
                        className={cn(
                          'rounded border p-2 text-[11px]',
                          chk.passed
                            ? 'border-bull/35 bg-bull/10 text-bull'
                            : 'border-danger/35 bg-danger/10 text-danger',
                        )}
                      >
                        <div className="font-semibold">
                          {chk.passed ? '✓ ' : '✗ '}
                          {chk.label}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Append-only Trials Ledger */}
              <div>
                <div className="mb-1.5 flex items-center justify-between text-[11px] text-secondary">
                  <span className="font-semibold">试验账本 (data/governance/trials.csv · 最近 50 条)</span>
                  {trialsLoading && <span className="text-muted">刷新中...</span>}
                </div>
                <div className="max-h-52 overflow-y-auto rounded-lg border border-border">
                  {!trialsData || trialsData.trials.length === 0 ? (
                    <div className="px-4 py-6 text-center text-xs text-muted">
                      尚无试验记录。点击上方「运行三关晋升测试」即可记录首条不可删除试验。
                    </div>
                  ) : (
                    <table className="w-full text-left text-[11px]">
                      <thead className="sticky top-0 border-b border-border bg-surface text-[10px] text-muted">
                        <tr>
                          <th className="px-2.5 py-1.5">#</th>
                          <th className="px-2.5 py-1.5">UTC 时间</th>
                          <th className="px-2.5 py-1.5">标的 / 周期</th>
                          <th className="px-2.5 py-1.5">挑战方案</th>
                          <th className="px-2.5 py-1.5">t值 / 门槛</th>
                          <th className="px-2.5 py-1.5">笔数</th>
                          <th className="px-2.5 py-1.5">裁决</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border/40 font-mono">
                        {trialsData.trials.map(row => (
                          <tr key={`${row.trial}-${row.timestamp_utc}`} className="hover:bg-elevated/40">
                            <td className="px-2.5 py-1.5 text-muted">{row.trial}</td>
                            <td className="px-2.5 py-1.5 text-secondary">{row.timestamp_utc?.slice(0, 10) || '--'}</td>
                            <td className="px-2.5 py-1.5 text-foreground">
                              {row.symbol} {row.interval}
                            </td>
                            <td className="px-2.5 py-1.5 font-sans text-secondary">{row.idea}</td>
                            <td className="px-2.5 py-1.5">
                              {row.t_stat} / <span className="text-amber-300">{row.luck_bar}</span>
                            </td>
                            <td className="px-2.5 py-1.5 text-secondary">{row.trades}</td>
                            <td className="px-2.5 py-1.5">
                              <span
                                className={cn(
                                  'rounded px-1.5 py-0.5 text-[10px] font-semibold',
                                  row.verdict === 'PROMOTED'
                                    ? 'bg-bull/15 text-bull'
                                    : 'bg-danger/15 text-danger',
                                )}
                              >
                                {row.verdict}
                              </span>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
