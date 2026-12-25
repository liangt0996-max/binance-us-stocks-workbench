import { useCallback, useEffect, useState } from 'react'
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  Play,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  Trophy,
  X,
  XCircle,
} from 'lucide-react'
import { cn } from '@/lib/cn'

interface GovernanceModalProps {
  open: boolean
  onClose: () => void
  initialTab?: 'risk' | 'promote' | 'modeA' 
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

interface AutoTradeStatusResponse {
  playbook: {
    enabled: boolean
    mode: string
    symbol: string
    market: string
    interval: string
    champion_rule: string
    stop_atr_mult: number
    fee_bps: number
    poll_interval_sec: number
    promotions_this_week: number
    updated_at: string
  }
  state: {
    initial_equity: number
    cash: number
    equity: number
    peak_equity: number
    drawdown_pct: number
    brake_scale: number
    brake_label: string
    day_pnl_pct: number
    total_return_pct: number
    trading_allowed: boolean
    tripped_count: number
    tick_count: number
    last_tick_at: string | null
    last_action: string
    last_action_note: string
    position: null | {
      id?: string
      symbol: string
      interval: string
      rule: string
      side: string
      entry_price: number
      stop_loss: number
      take_profit?: number
      source?: string
      units: number
      notional: number
      opened_at: string
    }
    positions?: Array<{
      id?: string
      symbol: string
      interval: string
      rule: string
      source?: string
      side: string
      entry_price: number
      stop_loss: number
      take_profit?: number
      units: number
      notional: number
      opened_at: string
    }>
    closed_trades: Array<{
      id: string
      symbol: string
      rule: string
      entry_price: number
      exit_price: number
      net_pnl: number
      mae_r: number
      mfe_r: number
      pnl_r: number
      diagnosis: string
      closed_at: string
    }>
  }
  last_research: null | {
    run_at: string
    ai_used: boolean
    model: string
    symbol: string
    interval: string
    champion_before: string
    challenger_proposed: string
    coach_summary: string
    hypothesis: string
    skeptic_risk: string
    exam_cutoff: string
    final_action: string
    promoted_to_playbook: boolean
    gate: {
      promoted: boolean
      verdict: string
      luck_bar: number
      t_challenger: number
      t_gain_vs_champion: number
      checks: Array<{ id: string; label: string; passed: boolean }>
    }
  }
  lessons: string[]
  ai_provider: {
    configured: boolean
    provider: string
    model: string
  }
}

const RULE_OPTIONS = [
  { id: 'trend50', label: 'Trend50 趋势突破 (纯多)' },
  { id: 'trend50_vol_filter', label: 'Trend50 + 波动过滤 (纯多)' },
  { id: 'ema_cross', label: 'EMA 12/26 趋势交叉 (纯多)' },
  { id: 'snapback', label: 'SMA20 超卖回归 (纯多)' },
  { id: 'donchian_20_10_bi', label: 'Donchian 20/10 双向通道突破' },
  { id: 'vcp_breakout_bi', label: 'VCP 波动收缩双向突破' },
  { id: 'trend50_bi', label: 'Trend50 双向波动过滤' },
  { id: 'lsr_contrarian_bi', label: 'LSR 拥挤度双向过滤' },
]

interface WalkForwardRuleRow {
  rule: string
  verdict: string
  positive_folds: number
  total_folds: number
  oos_return_pct: number
  oos_stats: {
    trade_count: number
    win_rate_pct: number
    expectancy_r: number
    profit_factor: number
    trade_tstat: number
    net_pnl: number
  }
}

interface WalkForwardRes {
  symbol: string
  interval: string
  bars_count: number
  folds: number
  passed_rules: string[]
  best_rule: string | null
  results: WalkForwardRuleRow[]
}

export function GovernanceModal({
  open,
  onClose,
  initialTab,
  symbol,
  market,
  interval,
  defaultEntry,
  defaultStop,
  defaultSpreadBps,
}: GovernanceModalProps) {
  const [tab, setTab] = useState<'risk' | 'promote' | 'modeA'>(initialTab || 'risk')
  useEffect(() => {
    if (open && initialTab) setTab(initialTab)
  }, [open, initialTab])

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
  const [wfLoading, setWfLoading] = useState(false)
  const [wfRes, setWfRes] = useState<WalkForwardRes | null>(null)
  const [wfErr, setWfErr] = useState<string | null>(null)
  const [ablationLoading, setAblationLoading] = useState(false)
  const [ablationRes, setAblationRes] = useState<{
    rule: string
    bars_count: number
    folds: number
    recommendation: string
    arms: Array<{
      arm: string
      label: string
      verdict: string
      oos_return_pct: number
      oos_max_dd_pct: number
      expectancy_r: number
      win_rate_pct: number
      trade_count: number
      positive_folds: number
      total_folds: number
    }>
  } | null>(null)
  const [promoteErr, setPromoteErr] = useState<string | null>(null)
  const [promoteRes, setPromoteRes] = useState<PromotionGateResponse | null>(null)

  // Mode A: Auto Paper Loop + Muse AI Night Research states
  const [autoStatus, setAutoStatus] = useState<AutoTradeStatusResponse | null>(null)
  const [autoLoading, setAutoLoading] = useState(false)
  const [pbSymbol, setPbSymbol] = useState('BTCUSDT')
  const [pbMarket, setPbMarket] = useState('crypto')
  const [pbInterval, setPbInterval] = useState('1h')
  const [pbRule, setPbRule] = useState('trend50')
  const [pbAtrMult, setPbAtrMult] = useState('2.0')
  const [pbEnabled, setPbEnabled] = useState(false)
  const [tickLoading, setTickLoading] = useState(false)
  const [researchLoading, setResearchLoading] = useState(false)
  const [modeAMsg, setModeAMsg] = useState<string | null>(null)
  const [modeAErr, setModeAErr] = useState<string | null>(null)
  const [execStatus, setExecStatus] = useState<{
    mode: string
    reconcile_locked: boolean
    last_reconcile?: { note?: string; checked_at?: string; mismatches?: Array<Record<string, unknown>> } | null
    bg_heartbeat?: { running: boolean; last_tick_at?: string | null; last_error?: string | null; tick_count: number; interval_sec: number }
    playbook_auto_enabled?: boolean
    allow_us_short?: boolean
    crypto_leverage?: number
    alpha_decay?: { status?: string; decay_detected?: boolean; demoted?: boolean; note?: string; sample_size?: number } | null
  } | null>(null)
  const [ledgerData, setLedgerData] = useState<{
    portfolio?: { open_risk_pct?: number; gross_leverage?: number; unrealized_pnl?: number }
    trade_stats?: { trade_count?: number; count?: number; win_rate_pct?: number; total_fee_usd?: number; total_funding_usd?: number; avg_slippage_bps?: number; total_net_pnl?: number }
  } | null>(null)
  const [gatewayBusy, setGatewayBusy] = useState(false)
  const [nativeBridge, setNativeBridge] = useState<null | {
    running?: boolean
    mode?: string
    latest_equity?: number | null
    total_orders?: number
    regime_guard_scale?: number
    regime_guard_reasons?: string[]
  }>(null)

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

  const loadAutoStatus = useCallback(async () => {
    setAutoLoading(true)
    try {
      const resp = await fetch('/api/equity-audit/auto-trade/status')
      if (resp.ok) {
        const data = (await resp.json()) as AutoTradeStatusResponse
        setAutoStatus(data)
        setPbSymbol(data.playbook.symbol)
        setPbMarket(data.playbook.market)
        setPbInterval(data.playbook.interval)
        setPbRule(data.playbook.champion_rule)
        setPbAtrMult(String(data.playbook.stop_atr_mult))
        setPbEnabled(Boolean(data.playbook.enabled))
      }
      const [execResp, ledgerResp, ntResp, nlResp] = await Promise.all([
        fetch('/api/equity-audit/execution/status').catch(() => null),
        fetch('/api/equity-audit/workbench/ledger').catch(() => null),
        fetch('/api/binance/crypto/native/trading/status').catch(() => null),
        fetch('/api/binance/crypto/native/trading/ledger').catch(() => null),
      ])
      if (execResp && execResp.ok) {
        setExecStatus(await execResp.json())
      }
      if (ledgerResp && ledgerResp.ok) {
        setLedgerData(await ledgerResp.json())
      }
      if (ntResp?.ok || nlResp?.ok) {
        const nt = ntResp?.ok ? await ntResp.json().catch(() => null) : null
        const nl = nlResp?.ok ? await nlResp.json().catch(() => null) : null
        setNativeBridge({
          running: Boolean(nt?.running),
          mode: String(nt?.is_simulate || 'simulate'),
          latest_equity: nl?.latest_equity ?? null,
          total_orders: Number(nl?.total_orders ?? 0),
          regime_guard_scale: nl?.regime_guard?.recommended_leverage_scale ?? nt?.regime_guard_scale ?? 1.0,
          regime_guard_reasons: nl?.regime_guard?.reasons ?? [],
        })
      }
    } finally {
      setAutoLoading(false)
    }
  }, [])

  const switchExecutionMode = useCallback(async (nextMode: 'shadow' | 'paper' | 'live') => {
    if (nextMode === 'live') {
      const ok = window.confirm('确认切换为 LIVE 实盘网关？实盘开仓仍需 confirm_live=True、服务端止损及对账通过。')
      if (!ok) return
    }
    setGatewayBusy(true)
    setModeAErr(null)
    setModeAMsg(null)
    try {
      const resp = await fetch('/api/equity-audit/execution/mode', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode: nextMode }),
      })
      if (!resp.ok) {
        const errJson = await resp.json().catch(() => null)
        throw new Error(errJson?.detail || `HTTP ${resp.status}`)
      }
      setModeAMsg(`执行网关已切换为 ${nextMode.toUpperCase()} 模式`)
      await loadAutoStatus()
    } catch (err) {
      setModeAErr(err instanceof Error ? err.message : '切换执行模式失败')
    } finally {
      setGatewayBusy(false)
    }
  }, [loadAutoStatus])

  const triggerSyncNativeGuard = useCallback(async () => {
    setGatewayBusy(true)
    try {
      const r = await fetch('/api/binance/crypto/native/trading/regime-guard/sync', { method: 'POST' })
      if (r.ok) {
        const d = await r.json()
        setNativeBridge(prev => ({
          ...(prev || {}),
          regime_guard_scale: d.recommended_leverage_scale,
          regime_guard_reasons: d.reasons || [],
        }))
        setModeAMsg(`已同步 v2.4.1 风控桥杠杆系数：${Number(d.recommended_leverage_scale ?? 1).toFixed(2)}x`)
      }
    } finally {
      setGatewayBusy(false)
    }
  }, [])

  const triggerReconcile = useCallback(async (forceUnlock: boolean) => {
    setGatewayBusy(true)
    setModeAErr(null)
    setModeAMsg(null)
    try {
      const resp = await fetch('/api/equity-audit/execution/reconcile', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ force_unlock: forceUnlock }),
      })
      if (!resp.ok) {
        const errJson = await resp.json().catch(() => null)
        throw new Error(errJson?.detail || `HTTP ${resp.status}`)
      }
      const data = await resp.json()
      setModeAMsg(data.note || (forceUnlock ? '已解除对账锁' : '对账完成'))
      await loadAutoStatus()
    } catch (err) {
      setModeAErr(err instanceof Error ? err.message : '持仓对账失败')
    } finally {
      setGatewayBusy(false)
    }
  }, [loadAutoStatus])

  const savePlaybook = useCallback(async () => {
    setModeAErr(null)
    setModeAMsg(null)
    try {
      const resp = await fetch('/api/equity-audit/auto-trade/playbook', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          enabled: pbEnabled,
          symbol: pbSymbol.trim().toUpperCase(),
          market: pbMarket,
          interval: pbInterval,
          champion_rule: pbRule,
          stop_atr_mult: Number(pbAtrMult) || 2.0,
        }),
      })
      if (!resp.ok) {
        const errJson = await resp.json().catch(() => null)
        throw new Error(errJson?.detail || `HTTP ${resp.status}`)
      }
      setModeAMsg(`剧本已保存：${pbSymbol.trim().toUpperCase()} · ${pbInterval} · ${pbRule}（${pbEnabled ? '全天自动轮询已开启' : '手动触发模式'}）`)
      await loadAutoStatus()
    } catch (err) {
      setModeAErr(err instanceof Error ? err.message : '保存剧本失败')
    }
  }, [pbEnabled, pbSymbol, pbMarket, pbInterval, pbRule, pbAtrMult, loadAutoStatus])

  const triggerAutoTick = useCallback(async () => {
    setTickLoading(true)
    setModeAErr(null)
    setModeAMsg(null)
    try {
      const resp = await fetch('/api/equity-audit/auto-trade/tick', { method: 'POST' })
      if (!resp.ok) {
        const errJson = await resp.json().catch(() => null)
        throw new Error(errJson?.detail || `HTTP ${resp.status}`)
      }
      const data = await resp.json()
      setModeAMsg(`纯代码 Tick 完成 [${data.action}]：${data.note}`)
      await loadAutoStatus()
    } catch (err) {
      setModeAErr(err instanceof Error ? err.message : '自动交易 Tick 失败')
    } finally {
      setTickLoading(false)
    }
  }, [loadAutoStatus])

  const triggerNightResearch = useCallback(async () => {
    setResearchLoading(true)
    setModeAErr(null)
    setModeAMsg(null)
    try {
      const resp = await fetch('/api/equity-audit/research/night-run', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ exam_split_ratio: 0.35 }),
      })
      if (!resp.ok) {
        const errJson = await resp.json().catch(() => null)
        throw new Error(errJson?.detail || `HTTP ${resp.status}`)
      }
      let data = await resp.json()
      if (data.job_id) {
        setModeAMsg('夜间研发任务已提交，正在后台执行...')
        for (let i = 0; i < 60; i++) {
          await new Promise(r => window.setTimeout(r, 1500))
          const jr = await fetch(`/api/equity-audit/jobs/${encodeURIComponent(data.job_id)}`)
          if (!jr.ok) throw new Error(`轮询夜间研发任务失败 HTTP ${jr.status}`)
          const jd = await jr.json()
          if (jd.status === 'done' && jd.result) {
            data = jd.result
            break
          }
          if (jd.status === 'error') {
            throw new Error(jd.error || '夜间研发运行失败')
          }
        }
      }
      const rep = data.report
      setModeAMsg(
        rep
          ? `夜间研发完成（${rep.ai_used ? 'Muse 官方模型' : '启发式降级'}）：挑战者 ${rep.challenger_proposed} -> 裁决 ${rep.final_action}`
          : '夜间研发已完成',
      )
      await Promise.all([loadAutoStatus(), loadTrials()])
    } catch (err) {
      setModeAErr(err instanceof Error ? err.message : '夜间研发运行失败')
    } finally {
      setResearchLoading(false)
    }
  }, [loadAutoStatus, loadTrials])

  const resetAutoPaper = useCallback(async () => {
    setModeAErr(null)
    setModeAMsg(null)
    const resp = await fetch('/api/equity-audit/auto-trade/reset', { method: 'POST' })
    if (resp.ok) {
      setModeAMsg('模拟盘已重置为 $100,000.00（trials.csv 试验账本保持只增不删）')
      await loadAutoStatus()
    }
  }, [loadAutoStatus])

  const runWalkForward = useCallback(async () => {
    setWfLoading(true)
    setWfErr(null)
    try {
      const r = await fetch('/api/equity-audit/walk-forward/run', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          symbol,
          market,
          interval,
          limit: 300,
          folds: 3,
          fee_bps: Math.max(0, Number(feeBps) || 10),
          stop_atr_mult: 2.0,
        }),
      })
      const data = await r.json()
      if (!r.ok) throw new Error(data.detail || `HTTP ${r.status}`)
      setWfRes(data as WalkForwardRes)
    } catch (e) {
      setWfErr(e instanceof Error ? e.message : 'Walk-Forward 检验失败')
    } finally {
      setWfLoading(false)
    }
  }, [symbol, market, interval, feeBps])

  const runAblation = useCallback(async () => {
    setAblationLoading(true)
    setWfErr(null)
    try {
      const r = await fetch('/api/equity-audit/walk-forward/ablation', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          symbol,
          market,
          interval,
          rule: championRule,
          limit: 240,
          folds: 3,
          fee_bps: Math.max(0, Number(feeBps) || 10),
          stop_atr_mult: 2.0,
        }),
      })
      const data = await r.json()
      if (!r.ok) throw new Error(data.detail || `HTTP ${r.status}`)
      setAblationRes(data)
    } catch (e) {
      setWfErr(e instanceof Error ? e.message : '三组消融证伪失败')
    } finally {
      setAblationLoading(false)
    }
  }, [symbol, market, interval, championRule, feeBps])

  const triggerAlphaDecayCheck = useCallback(async () => {
    setGatewayBusy(true)
    setModeAErr(null)
    setModeAMsg(null)
    try {
      const resp = await fetch('/api/equity-audit/execution/alpha-decay/check', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ min_trades: 20, oos_baseline_r: 0.2, oos_baseline_slip_bps: 6.0, auto_demote: true }),
      })
      const data = await resp.json()
      if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`)
      setModeAMsg(data.note || '衰减检测完成')
      await loadAutoStatus()
    } catch (err) {
      setModeAErr(err instanceof Error ? err.message : '实盘衰减检测失败')
    } finally {
      setGatewayBusy(false)
    }
  }, [loadAutoStatus])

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
    void loadAutoStatus()
  }, [open, loadTrials, loadAutoStatus])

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
      <div className="flex max-h-[88vh] w-full max-w-5xl flex-col overflow-hidden rounded-xl border border-border bg-surface shadow-2xl">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-accent" />
            <span className="text-sm font-semibold text-foreground">
              风控闸门与 AI 交易台治理（{symbol} · {interval}）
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
                P0 硬风控闸门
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
              <button
                type="button"
                onClick={() => setTab('modeA')}
                className={cn(
                  'rounded-md px-2.5 py-1 font-medium transition',
                  tab === 'modeA' ? 'bg-emerald-500/20 text-emerald-300' : 'text-secondary hover:text-foreground',
                )}
              >
                模式A · 自动交易与夜间研发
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
          {tab === 'risk' && (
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
          )}

          {tab === 'promote' && (
            <div className="space-y-4">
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
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => void runWalkForward()}
                    disabled={wfLoading}
                    className="inline-flex items-center gap-1.5 rounded-md border border-sky-500/50 bg-sky-500/15 px-3 py-1.5 text-xs font-semibold text-sky-300 hover:bg-sky-500/25 disabled:opacity-50"
                  >
                    <span>{wfLoading ? '3段滚动回放中...' : '3段滚动 Walk-Forward 全池证伪'}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => void runPromotion()}
                    disabled={promoteLoading}
                    className="inline-flex items-center gap-1.5 rounded-md border border-amber-500/50 bg-amber-500/15 px-3 py-1.5 text-xs font-semibold text-amber-300 hover:bg-amber-500/25 disabled:opacity-50"
                  >
                    <Trophy className="h-3.5 w-3.5" />
                    <span>{promoteLoading ? '样本外检验中...' : '运行三关晋升测试'}</span>
                  </button>
                  <button
                    type="button"
                    disabled={ablationLoading}
                    onClick={runAblation}
                    className="inline-flex items-center gap-1.5 rounded border border-amber-500/40 bg-amber-500/15 px-3 py-1.5 text-xs font-medium text-amber-300 hover:bg-amber-500/25 disabled:opacity-50"
                  >
                    <span>{ablationLoading ? '消融对照中...' : 'OOS 三组消融对照'}</span>
                  </button>
                </div>
              </div>

              {ablationRes && (
                <div className="space-y-2 rounded-lg border border-amber-500/30 bg-base/50 p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                    <span className="font-semibold text-amber-300">
                      Phase 7 · OOS 三组消融对照（{ablationRes.rule} · {ablationRes.bars_count}K · {ablationRes.folds}折）
                    </span>
                  </div>
                  <div className="text-[11px] text-secondary">{ablationRes.recommendation}</div>
                  <div className="overflow-x-auto">
                    <table className="w-full text-left font-mono text-[11px]">
                      <thead>
                        <tr className="border-b border-border text-[10px] text-muted">
                          <th className="py-1 pr-2">对照实验组</th>
                          <th className="py-1 pr-2 text-right">OOS收益</th>
                          <th className="py-1 pr-2 text-right">最大回撤</th>
                          <th className="py-1 pr-2 text-right">期望R</th>
                          <th className="py-1 pr-2 text-right">胜率</th>
                          <th className="py-1 text-right">正收益折</th>
                        </tr>
                      </thead>
                      <tbody>
                        {ablationRes.arms.map(a => (
                          <tr key={a.arm} className="border-b border-border/40">
                            <td className="py-1 pr-2 text-foreground">{a.label}</td>
                            <td className={cn('py-1 pr-2 text-right', a.oos_return_pct >= 0 ? 'text-bull' : 'text-danger')}>
                              {a.oos_return_pct >= 0 ? '+' : ''}{a.oos_return_pct.toFixed(2)}%
                            </td>
                            <td className="py-1 pr-2 text-right text-secondary">{a.oos_max_dd_pct.toFixed(2)}%</td>
                            <td className={cn('py-1 pr-2 text-right', a.expectancy_r >= 0 ? 'text-bull' : 'text-danger')}>
                              {a.expectancy_r >= 0 ? '+' : ''}{a.expectancy_r.toFixed(3)}R
                            </td>
                            <td className="py-1 pr-2 text-right text-secondary">{a.win_rate_pct.toFixed(1)}% ({a.trade_count}笔)</td>
                            <td className="py-1 text-right text-secondary">{a.positive_folds}/{a.total_folds}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {wfErr && (
                <div className="rounded-lg border border-danger/40 bg-danger/10 px-3 py-2 text-xs text-danger">
                  {wfErr}
                </div>
              )}

              {wfRes && (
                <div className="space-y-2 rounded-lg border border-sky-500/30 bg-base/50 p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                    <span className="font-semibold text-sky-300">
                      3段滚动 Walk-Forward 样本外排行（{wfRes.symbol} · {wfRes.interval} · {wfRes.bars_count}K · 扣双边费/滑点/资金费率）
                    </span>
                    <span className="font-mono text-[11px] text-secondary">
                      通过规则：{wfRes.passed_rules.length}/{wfRes.results.length}
                    </span>
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full text-left font-mono text-[11px]">
                      <thead>
                        <tr className="border-b border-border/60 text-muted">
                          <th className="py-1 pr-2">规则</th>
                          <th className="py-1 pr-2">裁决</th>
                          <th className="py-1 pr-2 text-right">净期望(R)</th>
                          <th className="py-1 pr-2 text-right">盈亏比</th>
                          <th className="py-1 pr-2 text-right">胜率</th>
                          <th className="py-1 pr-2 text-right">OOS笔数</th>
                          <th className="py-1 pr-2 text-right">正折数</th>
                          <th className="py-1 text-right">OOS收益</th>
                        </tr>
                      </thead>
                      <tbody>
                        {wfRes.results.map(row => (
                          <tr key={row.rule} className="border-b border-border/30">
                            <td className="py-1 pr-2 text-foreground">{row.rule}</td>
                            <td className="py-1 pr-2">
                              <span
                                className={cn(
                                  'rounded px-1.5 py-0.5 text-[10px]',
                                  row.verdict === 'PASS_OOS'
                                    ? 'bg-bull/15 text-bull'
                                    : row.verdict === 'INSUFFICIENT_SAMPLES'
                                      ? 'bg-amber-500/15 text-amber-300'
                                      : 'bg-danger/15 text-danger',
                                )}
                              >
                                {row.verdict}
                              </span>
                            </td>
                            <td className={cn('py-1 pr-2 text-right', row.oos_stats.expectancy_r > 0 ? 'text-bull' : 'text-danger')}>
                              {row.oos_stats.expectancy_r >= 0 ? '+' : ''}{row.oos_stats.expectancy_r.toFixed(3)}R
                            </td>
                            <td className="py-1 pr-2 text-right text-secondary">{row.oos_stats.profit_factor.toFixed(2)}</td>
                            <td className="py-1 pr-2 text-right text-secondary">{row.oos_stats.win_rate_pct.toFixed(1)}%</td>
                            <td className="py-1 pr-2 text-right text-secondary">{row.oos_stats.trade_count}</td>
                            <td className="py-1 pr-2 text-right text-secondary">{row.positive_folds}/{row.total_folds}</td>
                            <td className={cn('py-1 text-right', row.oos_return_pct >= 0 ? 'text-bull' : 'text-danger')}>
                              {row.oos_return_pct >= 0 ? '+' : ''}{row.oos_return_pct.toFixed(2)}%
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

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

          {tab === 'modeA' && (
            <div className="space-y-4">
              {/* Top Mode A KPIs */}
              <div className="grid grid-cols-1 gap-3 rounded-lg border border-border bg-base/50 p-3 text-xs sm:grid-cols-3">
                <div>
                  <div className="text-[10.5px] text-muted">夜间研发大模型（复用 Muse 官方配置）</div>
                  <div className="mt-0.5 flex items-center gap-1.5 font-mono text-[12px] font-semibold text-sky-300">
                    <Bot className="h-3.5 w-3.5 shrink-0" />
                    <span className="truncate">
                      {autoStatus ? autoStatus.ai_provider.model : autoLoading ? '加载中...' : '--'}
                    </span>
                  </div>
                </div>
                <div>
                  <div className="text-[10.5px] text-muted">独立模拟盘净值 / 回撤刹车</div>
                  <div className="mt-0.5 font-mono text-[14px] font-semibold text-foreground">
                    {autoStatus ? `$${autoStatus.state.equity.toLocaleString('en-US', { minimumFractionDigits: 2 })}` : '--'}{' '}
                    {autoStatus && (
                      <span
                        className={cn(
                          'text-[11px]',
                          autoStatus.state.total_return_pct >= 0 ? 'text-bull' : 'text-danger',
                        )}
                      >
                        ({autoStatus.state.total_return_pct >= 0 ? '+' : ''}
                        {autoStatus.state.total_return_pct.toFixed(2)}%)
                      </span>
                    )}
                  </div>
                  {autoStatus && (
                    <div className="text-[10px] text-muted">
                      回撤 {autoStatus.state.drawdown_pct.toFixed(2)}% · {autoStatus.state.brake_label}
                    </div>
                  )}
                </div>
                <div>
                  <div className="text-[10.5px] text-muted">当前冠军剧本（盘中零 AI 调用）</div>
                  <div className="mt-0.5 font-mono text-[13px] font-semibold text-emerald-300">
                    {autoStatus
                      ? `${autoStatus.playbook.symbol} · ${autoStatus.playbook.interval} · ${autoStatus.playbook.champion_rule}`
                      : '--'}
                  </div>
                  {autoStatus && (
                    <div className="text-[10px] text-muted">
                      已执行 {autoStatus.state.tick_count} 次 Tick · 本周晋升 {autoStatus.playbook.promotions_this_week}/1 次
                    </div>
                  )}
                </div>
              </div>

              {/* Phase 6: Compact Execution Gateway & Unified SQLite Ledger Strip */}
              <div className="rounded-lg border border-border bg-base/40 p-3 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-foreground">统一执行网关</span>
                    <div className="inline-flex rounded border border-border bg-surface p-0.5">
                      {(['shadow', 'paper', 'live'] as const).map(m => {
                        const active = (execStatus?.mode || 'paper') === m
                        return (
                          <button
                            key={m}
                            type="button"
                            disabled={gatewayBusy}
                            onClick={() => switchExecutionMode(m)}
                            className={cn(
                              'rounded px-2 py-0.5 font-mono text-[10.5px] uppercase transition-colors',
                              active
                                ? m === 'live'
                                  ? 'bg-rose-500/25 font-semibold text-rose-300'
                                  : m === 'shadow'
                                    ? 'bg-sky-500/25 font-semibold text-sky-300'
                                    : 'bg-emerald-500/25 font-semibold text-emerald-300'
                                : 'text-muted hover:text-foreground',
                            )}
                          >
                            {m}
                          </button>
                        )
                      })}
                    </div>
                    <span
                      className={cn(
                        'rounded px-1.5 py-0.5 text-[10.5px] font-medium',
                        execStatus?.reconcile_locked
                          ? 'bg-rose-500/20 text-rose-300'
                          : 'bg-emerald-500/15 text-emerald-300',
                      )}
                    >
                      {execStatus?.reconcile_locked ? '对账漂移·已锁单' : '对账正常'}
                    </span>
                    <span
                      className={cn(
                        'rounded px-1.5 py-0.5 text-[10.5px]',
                        execStatus?.bg_heartbeat?.running
                          ? 'bg-emerald-500/15 text-emerald-300'
                          : 'bg-surface text-muted',
                      )}
                    >
                      {execStatus?.bg_heartbeat?.running
                        ? `服务端心跳运行中 (${execStatus.bg_heartbeat.tick_count}次)`
                        : '服务端心跳待机'}
                    </span>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      disabled={gatewayBusy}
                      onClick={triggerAlphaDecayCheck}
                      className={cn(
                        'rounded border px-2 py-1 text-[10.5px]',
                        execStatus?.alpha_decay?.decay_detected
                          ? 'border-rose-500/40 bg-rose-500/15 text-rose-300'
                          : 'border-border bg-surface text-secondary hover:text-foreground',
                      )}
                      title={execStatus?.alpha_decay?.note || '检测近20笔实盘是否出现Alpha衰减'}
                    >
                      {execStatus?.alpha_decay?.demoted
                        ? '已衰减降级'
                        : execStatus?.alpha_decay?.decay_detected
                          ? 'Alpha衰减告警'
                          : '衰减检测'}
                    </button>
                    <button
                      type="button"
                      disabled={gatewayBusy}
                      onClick={() => triggerReconcile(false)}
                      className="rounded border border-border bg-surface px-2 py-1 text-[10.5px] text-secondary hover:text-foreground"
                    >
                      立即对账
                    </button>
                    {execStatus?.reconcile_locked && (
                      <button
                        type="button"
                        disabled={gatewayBusy}
                        onClick={() => triggerReconcile(true)}
                        className="rounded border border-rose-500/40 bg-rose-500/15 px-2 py-1 text-[10.5px] text-rose-300 hover:bg-rose-500/25"
                      >
                        人工解锁
                      </button>
                    )}
                  </div>
                </div>
                {ledgerData && (
                  <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-border/60 pt-2 font-mono text-[10.5px] text-muted">
                    <span>
                      敞口风险{' '}
                      <strong className="text-foreground">
                        {Number(ledgerData.portfolio?.open_risk_pct ?? 0).toFixed(2)}%
                      </strong>
                    </span>
                    <span>
                      名义杠杆{' '}
                      <strong className="text-foreground">
                        {Number(ledgerData.portfolio?.gross_leverage ?? 0).toFixed(2)}x
                      </strong>
                    </span>
                    <span>
                      已平仓{' '}
                      <strong className="text-foreground">
                        {ledgerData.trade_stats?.trade_count ?? ledgerData.trade_stats?.count ?? 0} 笔
                      </strong>
                    </span>
                    <span>
                      累计手续费{' '}
                      <strong className="text-foreground">
                        ${Number(ledgerData.trade_stats?.total_fee_usd ?? 0).toFixed(2)}
                      </strong>
                    </span>
                    <span>
                      累计资金费{' '}
                      <strong className="text-foreground">
                        ${Number(ledgerData.trade_stats?.total_funding_usd ?? 0).toFixed(2)}
                      </strong>
                    </span>
                    <span>
                      均滑点{' '}
                      <strong className="text-foreground">
                        {Number(ledgerData.trade_stats?.avg_slippage_bps ?? 0).toFixed(1)} bps
                      </strong>
                    </span>
                  </div>
                )}
                {nativeBridge && (
                  <div className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-border/60 pt-2 text-[10.5px]">
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-muted">
                      <span className="font-sans font-medium text-foreground">v2.4.1 实盘桥</span>
                      <span className={nativeBridge.running ? 'text-emerald-400' : 'text-muted'}>
                        {nativeBridge.running ? `运行中 (${nativeBridge.mode})` : `待机 (${nativeBridge.mode || 'simulate'})`}
                      </span>
                      <span>
                        风控桥杠杆{' '}
                        <strong className={(nativeBridge.regime_guard_scale ?? 1) < 1 ? 'text-amber-400' : 'text-emerald-400'}>
                          {Number(nativeBridge.regime_guard_scale ?? 1).toFixed(2)}x
                        </strong>
                      </span>
                      {nativeBridge.latest_equity != null && (
                        <span>
                          模拟净值 <strong className="text-foreground">{Number(nativeBridge.latest_equity).toFixed(2)}</strong>
                        </span>
                      )}
                      <span>
                        实盘单 <strong className="text-foreground">{nativeBridge.total_orders ?? 0}</strong>
                      </span>
                    </div>
                    <button
                      type="button"
                      disabled={gatewayBusy}
                      onClick={triggerSyncNativeGuard}
                      className="rounded border border-border bg-surface px-2 py-0.5 text-[10.5px] text-secondary hover:text-foreground"
                    >
                      同步风控桥
                    </button>
                  </div>
                )}
              </div>

              {/* Playbook Editor */}
              <div className="rounded-lg border border-border bg-base/40 p-3 text-xs">
                <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                  <span className="font-semibold text-foreground">冠军剧本配置（playbook.json · 风控红线不可修改）</span>
                  <label className="inline-flex cursor-pointer items-center gap-1.5 text-[11px] text-secondary">
                    <input
                      type="checkbox"
                      checked={pbEnabled}
                      onChange={e => setPbEnabled(e.target.checked)}
                      className="h-3.5 w-3.5 accent-[#00C27A]"
                    />
                    <span>开启后台全天定时模拟盘轮询</span>
                  </label>
                </div>
                <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-6">
                  <label className="space-y-1">
                    <span className="text-[10px] text-muted">标的</span>
                    <input
                      value={pbSymbol}
                      onChange={e => setPbSymbol(e.target.value)}
                      className="w-full rounded border border-border bg-surface px-2 py-1 font-mono text-foreground"
                    />
                  </label>
                  <label className="space-y-1">
                    <span className="text-[10px] text-muted">市场</span>
                    <select
                      value={pbMarket}
                      onChange={e => setPbMarket(e.target.value)}
                      className="w-full rounded border border-border bg-surface px-2 py-1 text-foreground"
                    >
                      <option value="crypto">加密 (crypto)</option>
                      <option value="us">美股 (us)</option>
                    </select>
                  </label>
                  <label className="space-y-1">
                    <span className="text-[10px] text-muted">周期</span>
                    <select
                      value={pbInterval}
                      onChange={e => setPbInterval(e.target.value)}
                      className="w-full rounded border border-border bg-surface px-2 py-1 font-mono text-foreground"
                    >
                      <option value="15m">15m</option>
                      <option value="1h">1h</option>
                      <option value="4h">4h</option>
                      <option value="1d">1d</option>
                    </select>
                  </label>
                  <label className="space-y-1 sm:col-span-2">
                    <span className="text-[10px] text-muted">当前冠军规则</span>
                    <select
                      value={pbRule}
                      onChange={e => setPbRule(e.target.value)}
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
                    <span className="text-[10px] text-muted">止损 ATR 倍数</span>
                    <input
                      value={pbAtrMult}
                      onChange={e => setPbAtrMult(e.target.value)}
                      className="w-full rounded border border-border bg-surface px-2 py-1 font-mono text-foreground"
                    />
                  </label>
                </div>

                {/* Action Bar */}
                <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => void savePlaybook()}
                      className="inline-flex items-center gap-1 rounded-md border border-border bg-elevated px-2.5 py-1.5 text-[11.5px] font-medium text-foreground hover:bg-surface"
                    >
                      <span>保存剧本</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => void triggerAutoTick()}
                      disabled={tickLoading}
                      className="inline-flex items-center gap-1.5 rounded-md border border-emerald-500/50 bg-emerald-500/15 px-3 py-1.5 text-[11.5px] font-semibold text-emerald-300 hover:bg-emerald-500/25 disabled:opacity-50"
                    >
                      <Play className="h-3.5 w-3.5" />
                      <span>{tickLoading ? '执行中...' : '执行 1 次纯代码模拟盘 Tick'}</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => void triggerNightResearch()}
                      disabled={researchLoading}
                      className="inline-flex items-center gap-1.5 rounded-md border border-sky-500/50 bg-sky-500/15 px-3 py-1.5 text-[11.5px] font-semibold text-sky-300 hover:bg-sky-500/25 disabled:opacity-50"
                    >
                      <Sparkles className="h-3.5 w-3.5" />
                      <span>{researchLoading ? 'Muse AI 研发中...' : '触发 Muse AI 夜间研发'}</span>
                    </button>
                  </div>
                  <button
                    type="button"
                    onClick={() => void resetAutoPaper()}
                    className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-1 text-[11px] text-muted hover:text-foreground"
                    title="重置模拟盘净值，但不删除 trials.csv 试验账本"
                  >
                    <RotateCcw className="h-3 w-3" />
                    <span>重置模拟盘</span>
                  </button>
                </div>
              </div>

              {modeAMsg && (
                <div className="rounded-lg border border-bull/40 bg-bull/10 px-3 py-2 text-xs text-bull">
                  {modeAMsg}
                </div>
              )}
              {modeAErr && (
                <div className="rounded-lg border border-danger/40 bg-danger/10 px-3 py-2 text-xs text-danger">
                  {modeAErr}
                </div>
              )}

              {/* Live Position & Last Tick */}
              {autoStatus && (
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div className="rounded-lg border border-border bg-base/40 p-3 text-xs">
                    <div className="mb-1.5 font-semibold text-secondary">当前纯代码模拟盘持仓 / 最新 Tick</div>
                    <div className="text-[11px] text-foreground">{autoStatus.state.last_action_note}</div>
                    {(() => {
                      const list = autoStatus.state.positions?.length
                        ? autoStatus.state.positions
                        : (autoStatus.state.position ? [autoStatus.state.position] : [])
                      if (list.length === 0) {
                        return (
                          <div className="mt-2 text-[11px] text-muted">
                            当前无持仓（等待下一根 K 线收盘信号或事件波段计划通过 P0 硬风控后开仓）
                          </div>
                        )
                      }
                      return (
                        <div className="mt-2 space-y-1.5">
                          {list.map((p, idx) => (
                            <div key={p.id || idx} className="grid grid-cols-2 gap-1 rounded border border-bull/30 bg-bull/5 p-2 font-mono text-[11px]">
                              <div>
                                {p.symbol} · {p.side === 'short' ? '空' : '多'}
                                {p.source === 'event_state_machine' && (
                                  <span className="ml-1 rounded bg-amber-500/20 px-1 text-[9.5px] text-amber-300">事件</span>
                                )}
                              </div>
                              <div>数量：{Number(p.units).toFixed(4)}</div>
                              <div>入场：{p.entry_price}</div>
                              <div className="text-danger">
                                止损：{p.stop_loss}{p.take_profit ? ` / 止盈：${p.take_profit}` : ''}
                              </div>
                            </div>
                          ))}
                        </div>
                      )
                    })()}
                  </div>

                  <div className="rounded-lg border border-border bg-base/40 p-3 text-xs">
                    <div className="mb-1.5 font-semibold text-secondary">最新夜间研发裁决（Coach → Scout → 三关晋升）</div>
                    {autoStatus.last_research ? (
                      <div className="space-y-1 text-[11px]">
                        <div className="flex items-center justify-between">
                          <span className="font-mono text-sky-300">
                            {autoStatus.last_research.challenger_proposed} vs {autoStatus.last_research.champion_before}
                          </span>
                          <span
                            className={cn(
                              'rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold',
                              autoStatus.last_research.promoted_to_playbook
                                ? 'bg-bull/15 text-bull'
                                : 'bg-danger/15 text-danger',
                            )}
                          >
                            {autoStatus.last_research.final_action}
                          </span>
                        </div>
                        <div className="text-secondary">
                          <strong className="text-foreground">Coach：</strong>
                          {autoStatus.last_research.coach_summary}
                        </div>
                        <div className="text-secondary">
                          <strong className="text-foreground">Scout：</strong>
                          {autoStatus.last_research.hypothesis}
                        </div>
                        <div className="text-muted">
                          <strong className="text-amber-300">Skeptic：</strong>
                          {autoStatus.last_research.skeptic_risk}
                        </div>
                      </div>
                    ) : (
                      <div className="text-[11px] text-muted">
                        尚未运行夜间研发。点击上方「触发 Muse AI 夜间研发」即可完成一次全流程闭环。
                      </div>
                    )}
                  </div>
                </div>
              )}

              {/* Lessons.md tail */}
              {autoStatus && autoStatus.lessons.length > 0 && (
                <div className="rounded-lg border border-border bg-base/40 p-3 text-xs">
                  <div className="mb-1.5 font-semibold text-secondary">历史证伪教训（data/governance/lessons.md）</div>
                  <div className="max-h-32 space-y-1 overflow-y-auto font-mono text-[10.5px] text-secondary">
                    {autoStatus.lessons.slice(-8).reverse().map((ln, idx) => (
                      <div key={idx} className="truncate">
                        {ln}
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
