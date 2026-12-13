import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import {
  Activity,
  ArrowUpRight,
  Layers,
  Play,
  Plus,
  RefreshCw,
  Shield,
  SlidersHorizontal,
  Trash2,
  TrendingUp,
} from 'lucide-react'
import {
  binanceApi,
  type PositionMgmtCapitalFlowSpec,
  type PositionMgmtCatalogResponse,
  type PositionMgmtPreset,
  type PositionMgmtRunReport,
  type PositionMgmtSubStrategySpec,
} from '@/lib/binanceApi'

const FACTOR_LABELS: Record<string, string> = {
  momentum: '动量涨幅 (Momentum)',
  ma_trend: '均线偏离趋势 (MA Trend)',
  low_vol: '低波动防御 (Low Vol)',
  mean_reversion: '超跌反转 (Mean Rev)',
  only_symbol: '恒定等权持有 (OnlySymbol)',
}

const SUB_COLORS = ['#00b897', '#3b82f6', '#f59e0b', '#a855f7', '#ec4899']

function pctCls(v: number | null | undefined) {
  if (v == null || Number.isNaN(v)) return 'text-secondary'
  if (v > 0) return 'text-emerald-400'
  if (v < 0) return 'text-rose-400'
  return 'text-secondary'
}

function fmtPct(v: number | null | undefined) {
  if (v == null || Number.isNaN(v)) return '—'
  return `${v >= 0 ? '+' : ''}${v.toFixed(2)}%`
}

export function PositionMgmtBacktestPanel() {
  const [searchParams] = useSearchParams()
  const [catalog, setCatalog] = useState<PositionMgmtCatalogResponse | null>(null)
  const [loadingCatalog, setLoadingCatalog] = useState(true)
  const [activePresetId, setActivePresetId] = useState<string>('')

  const [positionStrategy, setPositionStrategy] = useState<'FixedRatioStrategy' | 'RotationStrategy' | 'MultiRotationStrategy'>('FixedRatioStrategy')
  const [rotationLookback, setRotationLookback] = useState(20)
  const [rateLimit, setRateLimit] = useState(0.35)
  const [initialCash, setInitialCash] = useState(10000)
  const [feeBps, setFeeBps] = useState(6)
  const [slippageBps, setSlippageBps] = useState(4)
  const [days, setDays] = useState(365)
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')

  const [capitalFlow, setCapitalFlow] = useState<PositionMgmtCapitalFlowSpec>({
    name: 'DrawdownAdd',
    dd_threshold: 0.12,
    original_ratio: 0.3,
    period_days: 20,
    amount_usdc: 500,
  })

  const [strategyPool, setStrategyPool] = useState<PositionMgmtSubStrategySpec[]>([])
  const [running, setRunning] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [report, setReport] = useState<PositionMgmtRunReport | null>(null)
  const [syncingPaper, setSyncingPaper] = useState(false)
  const [paperSyncMsg, setPaperSyncMsg] = useState<string | null>(null)

  const applyPreset = (p: PositionMgmtPreset) => {
    setActivePresetId(p.id)
    setPositionStrategy(p.position_strategy === 'RotationStrategy' ? 'RotationStrategy' : p.position_strategy === 'MultiRotationStrategy' ? 'MultiRotationStrategy' : 'FixedRatioStrategy')
    setRotationLookback(p.rotation_lookback ?? 20)
    setRateLimit(p.rate_limit ?? 0.35)
    setInitialCash(p.initial_cash_usdc ?? 10000)
    setFeeBps(p.fee_bps ?? 6)
    setSlippageBps(p.slippage_bps ?? 4)
    setDays(p.days ?? 365)
    setCapitalFlow({
      name: p.capital_flow?.name ?? 'none',
      dd_threshold: p.capital_flow?.dd_threshold ?? 0.12,
      original_ratio: p.capital_flow?.original_ratio ?? 0.3,
      period_days: p.capital_flow?.period_days ?? 20,
      amount_usdc: p.capital_flow?.amount_usdc ?? 500,
    })
    setStrategyPool(p.strategy_pool.map(s => ({ ...s, symbols: [...(s.symbols ?? [])] })))
  }

  useEffect(() => {
    let alive = true
    setLoadingCatalog(true)
    binanceApi
      .getPositionMgmtPresets()
      .then(data => {
        if (!alive) return
        setCatalog(data)
        if (data.presets?.length) {
          const reqPreset = searchParams.get('preset')
          const reqFactor = searchParams.get('factor')
          const matchedPreset = reqPreset
            ? data.presets.find(p => p.id === reqPreset)
            : undefined
          if (matchedPreset) {
            applyPreset(matchedPreset)
          } else if (reqFactor) {
            const rotPreset =
              data.presets.find(p => p.position_strategy === 'RotationStrategy') ??
              data.presets[0]
            applyPreset({
              ...rotPreset,
              position_strategy: 'RotationStrategy',
              strategy_pool: rotPreset.strategy_pool.map((s, idx) =>
                idx === 0 ? { ...s, factor_type: reqFactor } : s
              ),
            })
          } else {
            applyPreset(data.presets[0])
          }
        }
      })
      .catch(err => {
        if (!alive) return
        setError(err instanceof Error ? err.message : '加载仓位管理预设失败')
      })
      .finally(() => {
        if (alive) setLoadingCatalog(false)
      })
    return () => {
      alive = false
    }
  }, [])

  const updateSub = (idx: number, patch: Partial<PositionMgmtSubStrategySpec>) => {
    setStrategyPool(prev => prev.map((item, i) => (i === idx ? { ...item, ...patch } : item)))
  }

  const addSub = () => {
    setStrategyPool(prev => [
      ...prev,
      {
        name: `子策略 #${prev.length + 1}`,
        factor_type: 'momentum',
        lookback_days: 20,
        hold_days: 5,
        top_n: 3,
        cap_weight: 0.3,
        exit_cooldown: 0,
        max_hold_days: 0,
        re_timing_ma: 0,
        symbols: ['NVDA', 'AAPL', 'MSFT', 'AMZN', 'META', 'TSLA'],
      },
    ])
  }

  const removeSub = (idx: number) => {
    setStrategyPool(prev => (prev.length <= 1 ? prev : prev.filter((_, i) => i !== idx)))
  }

  const handleRun = async () => {
    setError(null)
    setRunning(true)
    try {
      const res = await binanceApi.runPositionMgmtBacktest({
        strategy_pool: strategyPool,
        position_strategy: positionStrategy,
        rotation_lookback: rotationLookback,
        rate_limit: rateLimit,
        initial_cash_usdc: initialCash,
        fee_bps: feeBps,
        slippage_bps: slippageBps,
        days,
        ...(startDate ? { start_date: startDate } : {}),
        ...(endDate ? { end_date: endDate } : {}),
        capital_flow: capitalFlow,
      })
      setReport(res)
    } catch (err) {
      setError(err instanceof Error ? err.message : '组合回测运行失败')
    } finally {
      setRunning(false)
    }
  }

  // SVG Chart Geometry
  const chartData = useMemo(() => {
    if (!report?.curve?.length) return null
    const pts = report.curve
    const W = 880
    const H = 260
    const PAD_L = 48
    const PAD_R = 16
    const PAD_T = 16
    const PAD_B = 28
    const innerW = W - PAD_L - PAD_R
    const innerH = H - PAD_T - PAD_B

    const allVals: number[] = []
    for (const p of pts) {
      allVals.push(p.nav, p.spy_nav)
      for (const v of Object.values(p.sub_navs || {})) allVals.push(v)
    }
    const minV = Math.min(...allVals) * 0.98
    const maxV = Math.max(...allVals) * 1.02
    const spanV = Math.max(maxV - minV, 0.05)

    const xOf = (i: number) => PAD_L + (pts.length <= 1 ? 0 : (i / (pts.length - 1)) * innerW)
    const yOf = (v: number) => PAD_T + innerH - ((v - minV) / spanV) * innerH

    const buildPath = (getter: (p: (typeof pts)[number]) => number) =>
      pts.map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(i).toFixed(1)},${yOf(getter(p)).toFixed(1)}`).join(' ')

    const navPath = buildPath(p => p.nav)
    const spyPath = buildPath(p => p.spy_nav)
    const subNames = report.sub_strategies.map(s => s.name)
    const subPaths = subNames.map((name, idx) => ({
      name,
      color: SUB_COLORS[idx % SUB_COLORS.length],
      d: buildPath(p => p.sub_navs?.[name] ?? 1),
    }))

    const cfMarkers = pts
      .map((p, i) => (p.cash_flow_usdc > 0 ? { x: xOf(i), y: yOf(p.nav), date: p.date, amount: p.cash_flow_usdc } : null))
      .filter((x): x is NonNullable<typeof x> => x !== null)

    const yTicks = [0, 0.25, 0.5, 0.75, 1].map(r => {
      const val = minV + r * spanV
      return { y: yOf(val), label: val.toFixed(2) }
    })

    // Drawdown mini subplot
    const DD_H = 74
    const minDD = Math.min(-5, ...pts.map(p => p.drawdown_pct))
    const ddPath =
      pts
        .map((p, i) => {
          const x = xOf(i)
          const y = 8 + (p.drawdown_pct / minDD) * (DD_H - 18)
          return `${i === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`
        })
        .join(' ') + ` L${xOf(pts.length - 1).toFixed(1)},8 L${xOf(0).toFixed(1)},8 Z`

    return { W, H, DD_H, navPath, spyPath, subPaths, cfMarkers, yTicks, ddPath, minDD, firstDate: pts[0].date, lastDate: pts[pts.length - 1].date }
  }, [report])

  return (
    <div className="space-y-4">
      {/* Header Banner + Preset Bar */}
      <div className="rounded-lg border border-border bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <Layers className="h-4 w-4 text-accent" />
              <h2 className="text-sm font-semibold text-foreground">
                仓位管理组合回测框架 (position-mgmt v2.3.0 · 24×7 美股代币化适配)
              </h2>
              {catalog?.framework_installed && (
                <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[11px] font-medium text-emerald-400">
                  回测 v2.3 · 实盘 v2.4.1 · 巴比Q轮动 · {catalog?.installed_packages?.momentum_factors_69 ?? 69} 动量因子
                </span>
              )}
            </div>
            <p className="mt-1 text-xs text-secondary">
              多子策略池 → 资金曲线均线再择时 → 固定比例/轮动仓位管理 → 单标上限 → 基金净值法加减仓（DrawdownAdd / ScheduledDCA）→ 溃疡指数与 24×7 目标持仓
            </p>
            <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px]">
              <Link to="/screener" className="inline-flex items-center gap-1 rounded border border-border bg-base px-2 py-0.5 text-secondary hover:border-accent/50 hover:text-foreground">
                去「策略」栏挑选策略 →
              </Link>
              <Link to="/factors" className="inline-flex items-center gap-1 rounded border border-border bg-base px-2 py-0.5 text-secondary hover:border-accent/50 hover:text-foreground">
                去「因子」栏浏览 69 动量因子 →
              </Link>
            </div>
          </div>

          <button
            type="button"
            onClick={handleRun}
            disabled={running || strategyPool.length === 0}
            className="inline-flex h-9 items-center gap-1.5 rounded-btn bg-accent px-4 text-xs font-semibold text-white transition hover:bg-accent/90 disabled:opacity-50"
          >
            {running ? <RefreshCw className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
            {running ? '正在拉取美股行情并计算组合…' : '运行 6 步组合仓位回测'}
          </button>
        </div>

        {/* Presets */}
        {loadingCatalog ? (
          <p className="mt-3 text-xs text-muted">正在加载框架模块与预设…</p>
        ) : (
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <span className="text-[11px] text-muted">一键载入预设：</span>
            {catalog?.presets.map(p => (
              <button
                key={p.id}
                type="button"
                onClick={() => applyPreset(p)}
                className={`rounded-btn border px-2.5 py-1 text-xs transition ${
                  activePresetId === p.id
                    ? 'border-accent bg-accent/15 font-medium text-accent'
                    : 'border-border bg-base text-secondary hover:border-accent/40 hover:text-foreground'
                }`}
              >
                {p.name}
              </button>
            ))}
          </div>
        )}
      </div>

      {error && (
        <div role="alert" className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
          {error}
        </div>
      )}

      {/* Global Portfolio Config + Capital Flow */}
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="rounded-lg border border-border bg-surface p-4">
          <div className="mb-3 flex items-center gap-1.5 text-xs font-semibold text-foreground">
            <SlidersHorizontal className="h-3.5 w-3.5 text-accent" />
            组合仓位管理配置 (positions/)
          </div>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            <label className="block text-xs">
              <span className="text-muted">仓位策略</span>
              <select
                value={positionStrategy}
                onChange={e => setPositionStrategy(e.target.value as 'FixedRatioStrategy' | 'RotationStrategy' | 'MultiRotationStrategy')}
                className="mt-1 h-8 w-full rounded border border-border bg-base px-2 text-xs text-foreground"
              >
                <option value="FixedRatioStrategy">FixedRatioStrategy (固定比例)</option>
                <option value="RotationStrategy">RotationStrategy (强弱轮动)</option>
                <option value="MultiRotationStrategy">MultiRotationStrategy (巴比Q 9组Bias轮动)</option>
              </select>
            </label>
            {positionStrategy === 'RotationStrategy' && (
              <label className="block text-xs">
                <span className="text-muted">轮动动量窗口(天)</span>
                <input
                  type="number"
                  min={2}
                  max={120}
                  value={rotationLookback}
                  onChange={e => setRotationLookback(Number(e.target.value))}
                  className="mt-1 h-8 w-full rounded border border-border bg-base px-2 text-xs text-foreground"
                />
              </label>
            )}
            <label className="block text-xs">
              <span className="text-muted">单标仓位上限 (rate_limit)</span>
              <input
                type="number"
                step={0.05}
                min={0.05}
                max={1}
                value={rateLimit}
                onChange={e => setRateLimit(Number(e.target.value))}
                className="mt-1 h-8 w-full rounded border border-border bg-base px-2 text-xs text-foreground"
              />
            </label>
            <label className="block text-xs">
              <span className="text-muted">初始资金 (USDC)</span>
              <input
                type="number"
                min={100}
                step={1000}
                value={initialCash}
                onChange={e => setInitialCash(Number(e.target.value))}
                className="mt-1 h-8 w-full rounded border border-border bg-base px-2 text-xs text-foreground"
              />
            </label>
            <label className="block text-xs">
              <span className="text-muted">快捷回测区间 (天)</span>
              <input
                type="number"
                min={60}
                max={3650}
                value={days}
                onChange={e => { setDays(Number(e.target.value)); setStartDate(''); setEndDate('') }}
                className="mt-1 h-8 w-full rounded border border-border bg-base px-2 text-xs text-foreground"
              />
            </label>
            <label className="block text-xs">
              <span className="text-muted">开始日期 (可选，优先于天数)</span>
              <input
                type="date"
                value={startDate}
                onChange={e => setStartDate(e.target.value)}
                className="mt-1 h-8 w-full rounded border border-border bg-base px-2 text-xs text-foreground"
              />
            </label>
            <label className="block text-xs">
              <span className="text-muted">结束日期 (可选，默认最新)</span>
              <input
                type="date"
                value={endDate}
                onChange={e => setEndDate(e.target.value)}
                className="mt-1 h-8 w-full rounded border border-border bg-base px-2 text-xs text-foreground"
              />
            </label>
            <label className="block text-xs">
              <span className="text-muted">手续费+滑点 (bps)</span>
              <div className="mt-1 flex gap-1">
                <input
                  type="number"
                  min={0}
                  max={100}
                  value={feeBps}
                  onChange={e => setFeeBps(Number(e.target.value))}
                  title="手续费 bps"
                  className="h-8 w-1/2 rounded border border-border bg-base px-2 text-xs text-foreground"
                />
                <input
                  type="number"
                  min={0}
                  max={100}
                  value={slippageBps}
                  onChange={e => setSlippageBps(Number(e.target.value))}
                  title="滑点 bps"
                  className="h-8 w-1/2 rounded border border-border bg-base px-2 text-xs text-foreground"
                />
              </div>
            </label>
          </div>
        </div>

        <div className="rounded-lg border border-border bg-surface p-4">
          <div className="mb-3 flex items-center gap-1.5 text-xs font-semibold text-foreground">
            <Shield className="h-3.5 w-3.5 text-emerald-400" />
            基金净值法加减仓 (capital_flows/ · v2.3.0)
          </div>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            <label className="block text-xs">
              <span className="text-muted">加减仓规则</span>
              <select
                value={capitalFlow.name}
                onChange={e => setCapitalFlow(prev => ({ ...prev, name: e.target.value as PositionMgmtCapitalFlowSpec['name'] }))}
                className="mt-1 h-8 w-full rounded border border-border bg-base px-2 text-xs text-foreground"
              >
                <option value="none">不启用</option>
                <option value="DrawdownAdd">DrawdownAdd (回撤加仓)</option>
                <option value="ScheduledDCA">ScheduledDCA (定时定投)</option>
              </select>
            </label>
            {capitalFlow.name === 'DrawdownAdd' && (
              <>
                <label className="block text-xs">
                  <span className="text-muted">触发回撤阈值 (小数)</span>
                  <input
                    type="number"
                    step={0.01}
                    min={0.02}
                    max={0.8}
                    value={capitalFlow.dd_threshold ?? 0.12}
                    onChange={e => setCapitalFlow(prev => ({ ...prev, dd_threshold: Number(e.target.value) }))}
                    className="mt-1 h-8 w-full rounded border border-border bg-base px-2 text-xs text-foreground"
                  />
                </label>
                <label className="block text-xs">
                  <span className="text-muted">注资占初始本金比</span>
                  <input
                    type="number"
                    step={0.05}
                    min={0.05}
                    max={3}
                    value={capitalFlow.original_ratio ?? 0.3}
                    onChange={e => setCapitalFlow(prev => ({ ...prev, original_ratio: Number(e.target.value) }))}
                    className="mt-1 h-8 w-full rounded border border-border bg-base px-2 text-xs text-foreground"
                  />
                </label>
              </>
            )}
            {capitalFlow.name === 'ScheduledDCA' && (
              <>
                <label className="block text-xs">
                  <span className="text-muted">定投间隔 (交易日)</span>
                  <input
                    type="number"
                    min={1}
                    max={250}
                    value={capitalFlow.period_days ?? 20}
                    onChange={e => setCapitalFlow(prev => ({ ...prev, period_days: Number(e.target.value) }))}
                    className="mt-1 h-8 w-full rounded border border-border bg-base px-2 text-xs text-foreground"
                  />
                </label>
                <label className="block text-xs">
                  <span className="text-muted">单次定投 (USDC)</span>
                  <input
                    type="number"
                    min={10}
                    step={100}
                    value={capitalFlow.amount_usdc ?? 500}
                    onChange={e => setCapitalFlow(prev => ({ ...prev, amount_usdc: Number(e.target.value) }))}
                    className="mt-1 h-8 w-full rounded border border-border bg-base px-2 text-xs text-foreground"
                  />
                </label>
              </>
            )}
          </div>
          <p className="mt-2.5 text-[11px] text-muted">
            采用基金净值法：注资按当日净值折算新增份额，不扭曲策略真实收益率曲线，同时统计总投入本金与净盈利。
          </p>
        </div>
      </div>

      {/* Sub-Strategy Pool Editor */}
      <div className="rounded-lg border border-border bg-surface p-4">
        <div className="mb-3 flex items-center justify-between">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
            <Activity className="h-3.5 w-3.5 text-accent" />
            子策略池 (strategy_pool · 支持均线再择时 & 出场冷却)
          </div>
          <button
            type="button"
            onClick={addSub}
            className="inline-flex h-7 items-center gap-1 rounded border border-border bg-base px-2.5 text-xs text-secondary hover:border-accent/50 hover:text-accent"
          >
            <Plus className="h-3.5 w-3.5" />
            添加子策略
          </button>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full min-w-[780px] text-left text-xs">
            <thead className="border-b border-border text-[11px] text-muted">
              <tr>
                <th className="pb-2 pr-2">名称</th>
                <th className="pb-2 pr-2">选股因子</th>
                <th className="pb-2 pr-2">回看/持仓(天)</th>
                <th className="pb-2 pr-2">选股数</th>
                <th className="pb-2 pr-2">权重</th>
                <th className="pb-2 pr-2">再择时 MA(0=关)</th>
                <th className="pb-2 pr-2">冷却/强平(天)</th>
                <th className="pb-2 pr-2">标的池 (逗号分隔)</th>
                <th className="pb-2" />
              </tr>
            </thead>
            <tbody className="divide-y divide-border/50">
              {strategyPool.map((sub, idx) => (
                <tr key={idx}>
                  <td className="py-2 pr-2">
                    <input
                      value={sub.name}
                      onChange={e => updateSub(idx, { name: e.target.value })}
                      className="h-7 w-28 rounded border border-border bg-base px-2 text-xs text-foreground"
                    />
                  </td>
                  <td className="py-2 pr-2">
                    <select
                      value={sub.factor_type}
                      onChange={e => updateSub(idx, { factor_type: e.target.value })}
                      className="h-7 max-w-[190px] rounded border border-border bg-base px-1.5 text-xs text-foreground"
                    >
                      <optgroup label="内置基础因子">
                        {Object.entries(FACTOR_LABELS).map(([k, v]) => (
                          <option key={k} value={k}>{v}</option>
                        ))}
                      </optgroup>
                      {(catalog?.modules?.momentum_factors?.length ?? 0) > 0 && (
                        <optgroup label={`动量江湖 (${catalog?.modules?.momentum_factors?.length} 个经典因子)`}>
                          {catalog?.modules?.momentum_factors?.map(f => (
                            <option key={f} value={f}>{f}</option>
                          ))}
                        </optgroup>
                      )}
                    </select>
                  </td>
                  <td className="py-2 pr-2">
                    <div className="flex gap-1">
                      <input
                        type="number"
                        min={2}
                        max={250}
                        value={sub.lookback_days}
                        onChange={e => updateSub(idx, { lookback_days: Number(e.target.value) })}
                        className="h-7 w-14 rounded border border-border bg-base px-1.5 text-xs text-foreground"
                      />
                      <input
                        type="number"
                        min={1}
                        max={90}
                        value={sub.hold_days}
                        onChange={e => updateSub(idx, { hold_days: Number(e.target.value) })}
                        className="h-7 w-14 rounded border border-border bg-base px-1.5 text-xs text-foreground"
                      />
                    </div>
                  </td>
                  <td className="py-2 pr-2">
                    <input
                      type="number"
                      min={1}
                      max={20}
                      value={sub.top_n}
                      onChange={e => updateSub(idx, { top_n: Number(e.target.value) })}
                      className="h-7 w-14 rounded border border-border bg-base px-1.5 text-xs text-foreground"
                    />
                  </td>
                  <td className="py-2 pr-2">
                    <input
                      type="number"
                      step={0.05}
                      min={0}
                      max={10}
                      value={sub.cap_weight}
                      onChange={e => updateSub(idx, { cap_weight: Number(e.target.value) })}
                      className="h-7 w-16 rounded border border-border bg-base px-1.5 text-xs text-foreground"
                    />
                  </td>
                  <td className="py-2 pr-2">
                    <input
                      type="number"
                      min={0}
                      max={250}
                      value={sub.re_timing_ma}
                      onChange={e => updateSub(idx, { re_timing_ma: Number(e.target.value) })}
                      className="h-7 w-16 rounded border border-border bg-base px-1.5 text-xs text-foreground"
                    />
                  </td>
                  <td className="py-2 pr-2">
                    <div className="flex gap-1">
                      <input
                        type="number"
                        min={0}
                        max={60}
                        value={sub.exit_cooldown}
                        onChange={e => updateSub(idx, { exit_cooldown: Number(e.target.value) })}
                        title="出场冷却天数"
                        className="h-7 w-12 rounded border border-border bg-base px-1 text-xs text-foreground"
                      />
                      <input
                        type="number"
                        min={0}
                        max={365}
                        value={sub.max_hold_days}
                        onChange={e => updateSub(idx, { max_hold_days: Number(e.target.value) })}
                        title="最大持仓天数(0不限)"
                        className="h-7 w-12 rounded border border-border bg-base px-1 text-xs text-foreground"
                      />
                    </div>
                  </td>
                  <td className="py-2 pr-2">
                    <input
                      value={(sub.symbols || []).join(',')}
                      onChange={e =>
                        updateSub(idx, {
                          symbols: e.target.value
                            .split(/[,\s]+/)
                            .map(s => s.trim().toUpperCase())
                            .filter(Boolean),
                        })
                      }
                      className="h-7 w-48 rounded border border-border bg-base px-2 text-xs text-foreground"
                    />
                  </td>
                  <td className="py-2">
                    <button
                      type="button"
                      onClick={() => removeSub(idx)}
                      disabled={strategyPool.length <= 1}
                      className="rounded p-1 text-muted hover:bg-rose-500/15 hover:text-rose-400 disabled:opacity-30"
                      title="删除子策略"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Results Dashboard */}
      {report && (
        <div className="space-y-4">
          {report.data_audit && (
            <div className="rounded-lg border border-border bg-surface p-3 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[11px] font-medium text-emerald-400">
                    数据体检 · 前复权 · 无未来价回填
                  </span>
                  <span className="text-secondary">{report.data_audit.source}</span>
                  <span className="text-muted">
                    区间 {report.data_audit.start_date} ~ {report.data_audit.end_date}（共 {report.data_audit.total_trading_days} 个交易日）
                  </span>
                </div>
                <span className="text-[11px] text-secondary">
                  标的覆盖 {report.data_audit.loaded_symbols}/{report.data_audit.requested_symbols}
                  {report.data_audit.missing_symbols.length > 0 && (
                    <span className="ml-1.5 text-amber-400">
                      （缺失: {report.data_audit.missing_symbols.join(', ')}）
                    </span>
                  )}
                </span>
              </div>
              {report.data_audit.warnings.length > 0 && (
                <ul className="mt-2 space-y-0.5 text-[11px] text-amber-300">
                  {report.data_audit.warnings.map((w, i) => (
                    <li key={i}>• {w}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
          {/* 8 KPI Cards */}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div className="rounded-lg border border-border bg-surface p-3">
              <div className="text-[11px] text-muted">累积净值 / 最终权益</div>
              <div className="mt-1 text-lg font-bold text-foreground">{report.metrics.cumulative_nav.toFixed(3)}</div>
              <div className="text-[11px] text-secondary">
                {report.metrics.final_equity_usdc.toLocaleString()} USDC (本金 {report.metrics.total_invested_usdc.toLocaleString()})
              </div>
            </div>
            <div className="rounded-lg border border-border bg-surface p-3">
              <div className="text-[11px] text-muted">年化收益 / 总收益</div>
              <div className={`mt-1 text-lg font-bold ${pctCls(report.metrics.annual_return_pct)}`}>
                {fmtPct(report.metrics.annual_return_pct)}
              </div>
              <div className="text-[11px] text-secondary">累计 {fmtPct(report.metrics.total_return_pct)}</div>
            </div>
            <div className="rounded-lg border border-border bg-surface p-3">
              <div className="text-[11px] text-muted">最大回撤 / 收益回撤比</div>
              <div className="mt-1 text-lg font-bold text-rose-400">{fmtPct(report.metrics.max_drawdown_pct)}</div>
              <div className="text-[11px] text-secondary">
                卡玛 {report.metrics.calmar_ratio.toFixed(2)} · {report.metrics.max_dd_start} → {report.metrics.max_dd_end}
              </div>
            </div>
            <div className="rounded-lg border border-border bg-surface p-3">
              <div className="text-[11px] text-muted">溃疡指数 (Ulcer) / 收益溃疡比</div>
              <div className="mt-1 text-lg font-bold text-amber-400">{report.metrics.ulcer_index.toFixed(2)}%</div>
              <div className="text-[11px] text-secondary">收益/溃疡比 {report.metrics.return_to_ulcer.toFixed(2)}</div>
            </div>
            <div className="rounded-lg border border-border bg-surface p-3">
              <div className="text-[11px] text-muted">超额收益 (vs SPY)</div>
              <div className={`mt-1 text-lg font-bold ${pctCls(report.metrics.excess_return_pct)}`}>
                {fmtPct(report.metrics.excess_return_pct)}
              </div>
              <div className="text-[11px] text-secondary">SPY 同期 {fmtPct(report.metrics.spy_return_pct)}</div>
            </div>
            <div className="rounded-lg border border-border bg-surface p-3">
              <div className="text-[11px] text-muted">夏普比率 / 年化波动</div>
              <div className="mt-1 text-lg font-bold text-foreground">{report.metrics.sharpe_ratio.toFixed(2)}</div>
              <div className="text-[11px] text-secondary">年化波动 {report.metrics.volatility_ann_pct.toFixed(2)}%</div>
            </div>
            <div className="rounded-lg border border-border bg-surface p-3">
              <div className="text-[11px] text-muted">日胜率 / 盈亏收益比</div>
              <div className="mt-1 text-lg font-bold text-foreground">{report.metrics.win_rate_pct.toFixed(1)}%</div>
              <div className="text-[11px] text-secondary">盈亏比 {report.metrics.profit_loss_ratio.toFixed(2)}</div>
            </div>
            <div className="rounded-lg border border-border bg-surface p-3">
              <div className="text-[11px] text-muted">净盈利 / 加减仓次数</div>
              <div className={`mt-1 text-lg font-bold ${pctCls(report.metrics.net_profit_usdc)}`}>
                {report.metrics.net_profit_usdc >= 0 ? '+' : ''}
                {report.metrics.net_profit_usdc.toLocaleString()} USDC
              </div>
              <div className="text-[11px] text-secondary">
                触发 {report.capital_flow_events.length} 次 · {report.period.trading_days} 交易日
              </div>
            </div>
          </div>

          {/* Multi-Layer Equity + Drawdown Chart */}
          {chartData && (
            <div className="rounded-lg border border-border bg-surface p-4">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-xs">
                <div className="flex items-center gap-1.5 font-semibold text-foreground">
                  <TrendingUp className="h-3.5 w-3.5 text-accent" />
                  组合净值 vs SPY vs 子策略曲线（含加仓事件标记与动态回撤）
                </div>
                <div className="flex flex-wrap items-center gap-3 text-[11px] text-secondary">
                  <span className="inline-flex items-center gap-1"><span className="h-2 w-3 rounded-sm bg-emerald-400" />组合净值</span>
                  <span className="inline-flex items-center gap-1"><span className="h-2 w-3 rounded-sm bg-slate-400" />SPY 基准</span>
                  {chartData.subPaths.map(sp => (
                    <span key={sp.name} className="inline-flex items-center gap-1">
                      <span className="h-2 w-2 rounded-full" style={{ backgroundColor: sp.color }} />
                      {sp.name}
                    </span>
                  ))}
                  {chartData.cfMarkers.length > 0 && (
                    <span className="inline-flex items-center gap-1 text-amber-300">● 加仓事件</span>
                  )}
                </div>
              </div>

              <svg viewBox={`0 0 ${chartData.W} ${chartData.H}`} className="w-full overflow-visible">
                {chartData.yTicks.map((t, i) => (
                  <g key={i}>
                    <line x1={48} x2={chartData.W - 16} y1={t.y} y2={t.y} stroke="currentColor" strokeOpacity={0.1} />
                    <text x={42} y={t.y + 3} textAnchor="end" fontSize={10} fill="#94a3b8">{t.label}</text>
                  </g>
                ))}
                {chartData.subPaths.map(sp => (
                  <path key={sp.name} d={sp.d} fill="none" stroke={sp.color} strokeWidth={1.1} strokeOpacity={0.45} strokeDasharray="3 2" />
                ))}
                <path d={chartData.spyPath} fill="none" stroke="#94a3b8" strokeWidth={1.4} strokeDasharray="4 3" />
                <path d={chartData.navPath} fill="none" stroke="#10b981" strokeWidth={2.2} />
                {chartData.cfMarkers.map((m, i) => (
                  <circle key={i} cx={m.x} cy={m.y} r={4} fill="#f59e0b" stroke="#0f172a" strokeWidth={1.2}>
                    <title>{`${m.date} 加仓 +${m.amount} USDC`}</title>
                  </circle>
                ))}
                <text x={48} y={chartData.H - 6} fontSize={10} fill="#94a3b8">{chartData.firstDate}</text>
                <text x={chartData.W - 16} y={chartData.H - 6} textAnchor="end" fontSize={10} fill="#94a3b8">{chartData.lastDate}</text>
              </svg>

              <svg viewBox={`0 0 ${chartData.W} ${chartData.DD_H}`} className="mt-1 w-full">
                <line x1={48} x2={chartData.W - 16} y1={8} y2={8} stroke="currentColor" strokeOpacity={0.15} />
                <path d={chartData.ddPath} fill="rgba(244,63,94,0.22)" stroke="#f43f5e" strokeWidth={1.2} />
                <text x={42} y={14} textAnchor="end" fontSize={9} fill="#94a3b8">0%</text>
                <text x={42} y={chartData.DD_H - 8} textAnchor="end" fontSize={9} fill="#fb7185">{chartData.minDD.toFixed(0)}%</text>
              </svg>
            </div>
          )}

          {/* Sub-Strategies Comparison & Latest 24x7 Tokenized Holdings */}
          <div className="grid gap-4 lg:grid-cols-2">
            <div className="rounded-lg border border-border bg-surface p-4">
              <h3 className="mb-2.5 text-xs font-semibold text-foreground">子策略独立表现对比</h3>
              <table className="w-full text-left text-xs">
                <thead className="border-b border-border text-[11px] text-muted">
                  <tr>
                    <th className="pb-1.5">子策略</th>
                    <th className="pb-1.5">配置权重</th>
                    <th className="pb-1.5">累计收益</th>
                    <th className="pb-1.5">最大回撤</th>
                    <th className="pb-1.5">在线持仓率</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/50">
                  {report.sub_strategies.map(s => (
                    <tr key={s.index}>
                      <td className="py-1.5 font-medium text-foreground">{s.name}</td>
                      <td className="py-1.5 text-secondary">{(s.cap_weight * 100).toFixed(0)}%</td>
                      <td className={`py-1.5 font-medium ${pctCls(s.total_return_pct)}`}>{fmtPct(s.total_return_pct)}</td>
                      <td className="py-1.5 text-rose-400">{fmtPct(s.max_drawdown_pct)}</td>
                      <td className="py-1.5 text-secondary">{s.active_ratio_pct.toFixed(1)}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>

              {/* Yearly & Monthly Returns */}
              <div className="mt-4">
                <div className="mb-1.5 text-[11px] font-medium text-muted">月度收益分布</div>
                <div className="flex flex-wrap gap-1.5">
                  {report.monthly_returns.map(m => (
                    <span
                      key={m.period}
                      className={`rounded px-1.5 py-0.5 text-[11px] font-medium ${
                        m.return_pct >= 0 ? 'bg-emerald-500/15 text-emerald-300' : 'bg-rose-500/15 text-rose-300'
                      }`}
                    >
                      {m.period}: {fmtPct(m.return_pct)}
                    </span>
                  ))}
                </div>
              </div>
            </div>

            <div className="rounded-lg border border-border bg-surface p-4">
              <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs font-semibold text-foreground">最新一期 24×7 美股代币目标持仓</h3>
                <div className="flex items-center gap-2">
                  {report.latest_holdings.length > 0 && (
                    <button
                      type="button"
                      disabled={syncingPaper}
                      onClick={async () => {
                        setSyncingPaper(true)
                        setPaperSyncMsg(null)
                        try {
                          const r = await binanceApi.rebalanceTokenizedPaper({
                            targets: report.latest_holdings.map(h => ({ symbol: h.symbol, weight_pct: h.weight_pct })),
                            reason: `position_mgmt_${activePresetId || 'custom'}`,
                          })
                          setPaperSyncMsg(`已按目标权重调仓 24×7 模拟盘（成交 ${r.fills_count} 笔）`)
                        } catch (e) {
                          setPaperSyncMsg(e instanceof Error ? e.message : '同步模拟盘失败')
                        } finally {
                          setSyncingPaper(false)
                        }
                      }}
                      className="inline-flex h-6 items-center gap-1 rounded bg-emerald-500/20 px-2 text-[11px] font-medium text-emerald-300 hover:bg-emerald-500/30 disabled:opacity-50"
                    >
                      {syncingPaper ? '调仓中…' : '一键同步到 24×7 模拟盘'}
                    </button>
                  )}
                  <span className="rounded bg-accent/15 px-1.5 py-0.5 text-[11px] text-accent">USDC 结算 · 24×7</span>
                </div>
              </div>
              {paperSyncMsg && (
                <div className="mb-2 flex items-center justify-between rounded bg-emerald-500/10 px-2.5 py-1.5 text-[11px] text-emerald-300">
                  <span>{paperSyncMsg}</span>
                  <Link to="/paper" className="font-medium underline">查看 24×7 模拟盘 →</Link>
                </div>
              )}
              {report.latest_holdings.length === 0 ? (
                <p className="text-xs text-muted">当前处于空仓防御状态（再择时信号为空仓）。</p>
              ) : (
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-border text-[11px] text-muted">
                    <tr>
                      <th className="pb-1.5">美股 / 代币</th>
                      <th className="pb-1.5">目标权重</th>
                      <th className="pb-1.5">建议金额</th>
                      <th className="pb-1.5">参考价</th>
                      <th className="pb-1.5 text-right">操作</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/50">
                    {report.latest_holdings.map(h => (
                      <tr key={h.symbol}>
                        <td className="py-1.5 font-medium text-foreground">
                          {h.symbol} <span className="text-[11px] text-accent">({h.token_symbol})</span>
                        </td>
                        <td className="py-1.5 text-emerald-400">{h.weight_pct.toFixed(2)}%</td>
                        <td className="py-1.5 text-foreground">${h.target_usdc.toLocaleString()}</td>
                        <td className="py-1.5 text-secondary">${h.last_price.toFixed(2)}</td>
                        <td className="py-1.5 text-right">
                          <Link
                            to={`/trade?symbol=${h.symbol}`}
                            className="inline-flex items-center gap-0.5 text-accent hover:underline"
                          >
                            去交易 <ArrowUpRight className="h-3 w-3" />
                          </Link>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}

              {report.capital_flow_events.length > 0 && (
                <div className="mt-4">
                  <div className="mb-1.5 text-[11px] font-medium text-muted">加减仓触发记录</div>
                  <div className="max-h-32 space-y-1 overflow-y-auto text-[11px]">
                    {report.capital_flow_events.map((ev, i) => (
                      <div key={i} className="flex items-center justify-between rounded bg-base px-2 py-1 text-secondary">
                        <span>{ev.date} · {ev.rule}</span>
                        <span className="font-medium text-amber-300">
                          +{ev.amount_usdc} USDC (净值 {ev.nav.toFixed(3)})
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
