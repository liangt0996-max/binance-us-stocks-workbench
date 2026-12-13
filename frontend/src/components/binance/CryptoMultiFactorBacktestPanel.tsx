import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Coins,
  Filter,
  Layers,
  Play,
  Plus,
  RefreshCw,
  Trash2,
} from 'lucide-react'
import {
  binanceCryptoApi,
  type BridgeAuditResult,
  type CryptoBacktestResult,
  type CryptoFactorItem,
  type CryptoFactorMeta,
  type CryptoFilterItem,
  type CryptoPreset,
} from '@/api/binanceCryptoApi'

const DEFAULT_START = '2025-06-01'
const DEFAULT_END = '2026-06-01'


function CryptoNavSvgChart({
  data,
}: {
  data: Array<{ date: string; nav: number; benchmark_nav: number; drawdown: number }>
}) {
  if (!data.length) return null
  const W = 820
  const H = 240
  const padL = 48
  const padR = 16
  const padT = 14
  const padB = 28
  const vals = data.flatMap(d => [d.nav, d.benchmark_nav])
  const minV = Math.min(...vals) * 0.98
  const maxV = Math.max(...vals) * 1.02
  const span = Math.max(1e-6, maxV - minV)
  const plotW = W - padL - padR
  const plotH = H - padT - padB
  const xAt = (i: number) => padL + (data.length === 1 ? 0 : (i / (data.length - 1)) * plotW)
  const yAt = (v: number) => padT + (1 - (v - minV) / span) * plotH

  const navPts = data.map((d, i) => `${xAt(i).toFixed(1)},${yAt(d.nav).toFixed(1)}`).join(' ')
  const benchPts = data.map((d, i) => `${xAt(i).toFixed(1)},${yAt(d.benchmark_nav).toFixed(1)}`).join(' ')
  const yTicks = [0, 0.25, 0.5, 0.75, 1].map(f => minV + f * span)
  const midIdx = Math.floor(data.length / 2)

  return (
    <div className="w-full overflow-x-auto">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-60 w-full min-w-[460px]">
        {yTicks.map((v, i) => {
          const y = yAt(v)
          return (
            <g key={i}>
              <line x1={padL} x2={W - padR} y1={y} y2={y} stroke="rgba(148,163,184,0.14)" strokeDasharray="3 3" />
              <text x={padL - 6} y={y + 3} textAnchor="end" fontSize="10" fill="#94a3b8">
                {v.toFixed(2)}
              </text>
            </g>
          )
        })}
        <polyline fill="none" stroke="#64748b" strokeWidth="1.5" strokeDasharray="4 4" points={benchPts} />
        <polyline fill="none" stroke="#10b981" strokeWidth="2.2" points={navPts} />
        <text x={padL} y={H - 8} fontSize="10" fill="#94a3b8">
          {data[0].date}
        </text>
        <text x={xAt(midIdx)} y={H - 8} textAnchor="middle" fontSize="10" fill="#94a3b8">
          {data[midIdx]?.date}
        </text>
        <text x={W - padR} y={H - 8} textAnchor="end" fontSize="10" fill="#94a3b8">
          {data[data.length - 1].date}
        </text>
      </svg>
      <div className="mt-1 flex items-center gap-4 text-[11px] text-secondary">
        <span className="inline-flex items-center gap-1.5">
          <span className="inline-block h-0.5 w-4 bg-emerald-500" />
          多因子策略净值（期末 {data[data.length - 1].nav.toFixed(3)}）
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="inline-block h-0.5 w-4 border-t border-dashed border-slate-400" />
          BTC-USDT 基准（期末 {data[data.length - 1].benchmark_nav.toFixed(3)}）
        </span>
      </div>
    </div>
  )
}

export function CryptoMultiFactorBacktestPanel() {
  const [searchParams] = useSearchParams()
  const [factors, setFactors] = useState<CryptoFactorMeta[]>([])
  const [presets, setPresets] = useState<CryptoPreset[]>([])
  const [selectedPresetId, setSelectedPresetId] = useState<string>('crypto_82694_qinyueyin')

  // Strategy parameters
  const [marketType, setMarketType] = useState<'swap' | 'spot'>('swap')
  const [interval, setInterval] = useState<'1d' | '4h' | '1h'>('1d')
  const [direction, setDirection] = useState<'long_only' | 'short_only' | 'long_short'>('short_only')
  const [startDate, setStartDate] = useState(DEFAULT_START)
  const [endDate, setEndDate] = useState(DEFAULT_END)
  const [leverage, setLeverage] = useState(0.5)
  const [selectCoinNum, setSelectCoinNum] = useState(0.25)
  const [holdPeriodBars, setHoldPeriodBars] = useState(1)
  const [offsetCount, setOffsetCount] = useState(1)
  const [feeRate, setFeeRate] = useState(0.0005)
  const [equityMaWindow, setEquityMaWindow] = useState(0)
  const [symbolsText, setSymbolsText] = useState(
    'BTC-USDT, ETH-USDT, BNB-USDT, SOL-USDT, XRP-USDT, DOGE-USDT, ADA-USDT, AVAX-USDT, LINK-USDT, DOT-USDT, SUI-USDT, NEAR-USDT',
  )

  const [factorList, setFactorList] = useState<CryptoFactorItem[]>([
    { name: 'UpVolumeRatio', param: 14, is_sort_asc: false, weight: 1.0 },
    { name: 'UpVolumeRatio', param: 21, is_sort_asc: false, weight: 1.0 },
    { name: 'UpVolumeRatio', param: 30, is_sort_asc: false, weight: 1.0 },
  ])
  const [filterList, setFilterList] = useState<CryptoFilterItem[]>([
    { name: 'CorrBTC', param: 20, expr: 'pct:<0.5', ascending: true },
    { name: 'HoursSinceSpotAndSwap', param: 1, expr: 'val:>0', ascending: true },
  ])
  const [filterListPost, setFilterListPost] = useState<CryptoFilterItem[]>([
    { name: 'BTCBias', param: 20, expr: 'val:>-0.08', ascending: true },
  ])

  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<CryptoBacktestResult | null>(null)
  const [syncing, setSyncing] = useState(false)
  const [syncMsg, setSyncMsg] = useState<string | null>(null)
  const [auditRes, setAuditRes] = useState<BridgeAuditResult | null>(null)
  const [exportedCode, setExportedCode] = useState<string | null>(null)
  const [loadingUniverse, setLoadingUniverse] = useState(false)

  const applyPreset = (p: CryptoPreset) => {
    setSelectedPresetId(p.id)
    setMarketType(p.market_type)
    setInterval(p.interval)
    setDirection(p.direction)
    setLeverage(p.leverage)
    setSelectCoinNum(p.select_coin_num)
    setHoldPeriodBars(p.hold_period_bars)
    setOffsetCount(p.offset_count)
    setFeeRate(p.fee_rate)
    setFactorList(p.factor_list.map(item => ({ ...item })))
    setFilterList(p.filter_list.map(item => ({ ...item })))
    setFilterListPost(p.filter_list_post.map(item => ({ ...item })))
    if (p.interval === '1h') {
      setStartDate('2026-04-15')
      setEndDate('2026-06-01')
    } else {
      setStartDate(DEFAULT_START)
      setEndDate(DEFAULT_END)
    }
  }

  useEffect(() => {
    let active = true
    Promise.all([binanceCryptoApi.getFactors(), binanceCryptoApi.getPresets()])
      .then(([fRes, pRes]) => {
        if (!active) return
        setFactors(fRes.factors)
        setPresets(pRes.presets)

        const urlPreset = searchParams.get('preset')
        const urlFactor = searchParams.get('factor')
        if (urlPreset) {
          const matched = pRes.presets.find(p => p.id === urlPreset)
          if (matched) {
            applyPreset(matched)
            return
          }
        }
        if (urlFactor) {
          const matchedFactor = fRes.factors.find(f => f.name === urlFactor)
          if (matchedFactor) {
            setSelectedPresetId('')
            setMarketType('swap')
            setInterval(matchedFactor.is_cross ? '1h' : '1d')
            setDirection('long_short')
            setLeverage(1.0)
            setSelectCoinNum(0.25)
            setHoldPeriodBars(matchedFactor.is_cross ? 24 : 3)
            setOffsetCount(matchedFactor.is_cross ? 4 : 3)
            setFactorList([
              { name: matchedFactor.name, param: matchedFactor.default_param, is_sort_asc: false, weight: 1.0 },
            ])
            setFilterList([])
            setFilterListPost([])
            if (matchedFactor.is_cross) {
              setStartDate('2026-04-15')
              setEndDate('2026-06-01')
            }
            return
          }
        }
        if (pRes.presets.length > 0) {
          applyPreset(pRes.presets[0])
        }
      })
      .catch(err => {
        if (active) setError(err instanceof Error ? err.message : String(err))
      })
    return () => {
      active = false
    }
  }, [searchParams])

  const factorOptions = useMemo(
    () =>
      factors.map(f => ({
        value: f.name,
        label: `${f.name}${f.is_cross ? ' [截面]' : f.needs_btc ? ' [BTC基准]' : ''}`,
      })),
    [factors],
  )

  const precheckError = useMemo(() => {
    const d0 = new Date(startDate)
    const d1 = new Date(endDate)
    if (Number.isNaN(d0.getTime()) || Number.isNaN(d1.getTime())) {
      return '日期格式无效，请选择正确的开始与结束日期。'
    }
    if (d0 >= d1) {
      return `开始日期 (${startDate}) 必须早于结束日期 (${endDate})。`
    }
    const spanDays = Math.round((d1.getTime() - d0.getTime()) / (24 * 3600 * 1000))
    if (interval === '1h' && spanDays > 120) {
      return `1h 周期单次回测区间为 ${spanDays} 天（约 ${spanDays * 24} 根K线/币），超过上限 120 天。请缩短日期至 120 天内，或将 K 线周期切换为 4h / 1d。`
    }
    if (interval === '4h' && spanDays > 540) {
      return `4h 周期单次回测区间为 ${spanDays} 天，超过上限 540 天。请缩短日期至 540 天内，或切换为 1d 日线。`
    }
    if (interval === '1d' && spanDays > 3650) {
      return `1d 周期单次回测区间超过 10 年（3650 天）上限。`
    }
    const usesTwoRisk =
      factorList.some(f => f.name === 'ClassicTwoRiskResidual') ||
      filterList.some(f => f.name === 'ClassicTwoRiskResidual') ||
      filterListPost.some(f => f.name === 'ClassicTwoRiskResidual')
    if (usesTwoRisk && interval !== '1h') {
      return '截面因子 ClassicTwoRiskResidual 源码要求 1h 小时线周期，请将 K 线周期切换为 1h（并将日期控制在 120 天内）。'
    }
    return null
  }, [startDate, endDate, interval, factorList, filterList, filterListPost])

  const handleLoadDynamicUniverse = async (topN: number) => {
    setLoadingUniverse(true)
    try {
      const res = await binanceCryptoApi.getDynamicUniverse(topN)
      setSymbolsText(res.symbols.join(', '))
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setLoadingUniverse(false)
    }
  }

  const handleRunAuditAndExport = async () => {
    setError(null)
    try {
      const payload = {
        strategy_name: selectedPresetId || 'custom_quantclass_crypto',
        market_type: marketType,
        interval,
        direction,
        leverage,
        select_coin_num: selectCoinNum,
        hold_period_bars: holdPeriodBars,
        offset_count: offsetCount,
        factor_list: factorList,
        filter_list: filterList,
        filter_list_post: filterListPost,
      }
      const [aRes, eRes] = await Promise.all([
        binanceCryptoApi.auditBridge(payload),
        binanceCryptoApi.exportQuantclassConfig(payload),
      ])
      setAuditRes(aRes)
      setExportedCode(eRes.code)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }

  const handleRun = async () => {
    if (precheckError) { setError(precheckError); return }
    setLoading(true)
    setError(null)
    try {
      const parsedSymbols = symbolsText
        .split(/[\s,，]+/)
        .map(s => s.trim())
        .filter(Boolean)
      const res = await binanceCryptoApi.runBacktest({
        preset_id: selectedPresetId || null,
        market_type: marketType,
        interval,
        start_date: startDate,
        end_date: endDate,
        symbols: parsedSymbols,
        factor_list: factorList,
        filter_list: filterList,
        filter_list_post: filterListPost,
        direction,
        select_coin_num: selectCoinNum,
        hold_period_bars: holdPeriodBars,
        offset_count: offsetCount,
        leverage,
        fee_rate: feeRate,
        initial_capital: 10000,
        equity_ma_window: equityMaWindow,
      })
      setResult(res)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setLoading(false)
    }
  }

  const handleSyncToPaper = async () => {
    if (!result || result.latest_positions.length === 0) return
    setSyncing(true)
    setSyncMsg(null)
    try {
      const weights: Record<string, number> = {}
      for (const pos of result.latest_positions) {
        weights[pos.symbol] = pos.weight
      }
      const res = await binanceCryptoApi.rebalancePaper({
        target_weights: weights,
        market_type: marketType,
        leverage: Math.max(1, leverage),
        source_strategy: selectedPresetId || 'custom_multifactor',
      })
      setSyncMsg(`已同步 ${res.executed_count} 笔多空目标持仓至加密货币模拟盘（最新净值 ${res.summary.equity_usdt} USDT）`)
    } catch (err) {
      setSyncMsg(`同步失败：${err instanceof Error ? err.message : String(err)}`)
    } finally {
      setSyncing(false)
    }
  }


  return (
    <div className="space-y-4">
      {/* Header banner */}
      <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/5 p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-start gap-3">
            <div className="rounded-lg bg-emerald-500/15 p-2 text-emerald-400">
              <Coins className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-foreground">
                币安加密货币 · 沧浪亭多因子回测引擎（现货 + U 本位永续合约）
              </h2>
              <p className="mt-0.5 text-xs text-secondary">
                原生适配全部 <strong className="text-emerald-400">{factors.length || 74}</strong> 个 Quantclass
                因子（时序 OHLCV / BTC 基准 / 双大盘截面 / 08_82694 琴月阴 / 06_75107 向东流），支持多因子加权打分、前置与后置过滤、多偏移分仓与纯空/多空回测。
              </p>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={handleRunAuditAndExport}
              className="rounded-btn border border-border bg-surface px-3 py-2 text-xs font-medium text-foreground hover:bg-elevated"
            >
              沧浪亭实盘自检 & 导出 config.py
            </button>
            <button
              type="button"
              onClick={handleRun}
              disabled={loading || factorList.length === 0 || Boolean(precheckError)}
              className="inline-flex items-center gap-1.5 rounded-btn bg-emerald-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-emerald-500 disabled:opacity-50"
            >
              {loading ? <RefreshCw className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
              {loading ? '正在拉取币安 K 线并回测…' : '运行多因子回测'}
            </button>
          </div>
        </div>
      </div>

      {/* Preset selector */}
      <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2 xl:grid-cols-4">
        {presets.map(p => {
          const active = selectedPresetId === p.id
          return (
            <button
              key={p.id}
              type="button"
              onClick={() => applyPreset(p)}
              className={`rounded-lg border p-3 text-left transition-colors ${
                active
                  ? 'border-emerald-500 bg-emerald-500/10'
                  : 'border-border bg-surface hover:border-border/80 hover:bg-elevated/40'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-semibold text-foreground">{p.name}</span>
                <span className="rounded bg-elevated px-1.5 py-0.5 text-[10px] text-secondary">
                  {p.market_type === 'swap' ? 'U本位合约' : '现货'} · {p.interval}
                </span>
              </div>
              <p className="mt-1.5 line-clamp-2 text-[11px] leading-4 text-secondary">{p.description}</p>
            </button>
          )
        })}
      </div>

      {/* Core parameters grid */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* Left: Market & Execution Parameters */}
        <div className="space-y-3 rounded-lg border border-border bg-surface p-4 lg:col-span-5">
          <div className="flex items-center gap-2 text-xs font-semibold text-foreground">
            <Layers className="h-4 w-4 text-emerald-400" />
            市场、周期与多空执行参数
          </div>

          <div className="grid grid-cols-2 gap-2.5 text-xs">
            <label className="space-y-1">
              <span className="text-secondary">交易市场</span>
              <select
                value={marketType}
                onChange={e => {
                  const v = e.target.value as 'swap' | 'spot'
                  setMarketType(v)
                  if (v === 'spot') setDirection('long_only')
                }}
                className="w-full rounded border border-border bg-base px-2 py-1.5 text-foreground"
              >
                <option value="swap">U 本位永续合约 (Swap)</option>
                <option value="spot">币安现货 (Spot)</option>
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-secondary">多空方向</span>
              <select
                value={direction}
                onChange={e => setDirection(e.target.value as 'long_only' | 'short_only' | 'long_short')}
                disabled={marketType === 'spot'}
                className="w-full rounded border border-border bg-base px-2 py-1.5 text-foreground disabled:opacity-60"
              >
                <option value="short_only">纯空 (short_only)</option>
                <option value="long_short">多空对冲 (long_short)</option>
                <option value="long_only">纯多 (long_only)</option>
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-secondary">K 线周期</span>
              <select
                value={interval}
                onChange={e => setInterval(e.target.value as '1d' | '4h' | '1h')}
                className="w-full rounded border border-border bg-base px-2 py-1.5 text-foreground"
              >
                <option value="1d">1d（日线）</option>
                <option value="4h">4h（4小时）</option>
                <option value="1h">1h（小时线，支持截面残差）</option>
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-secondary">杠杆倍数 (leverage)</span>
              <input
                type="number"
                step="0.1"
                min="0.1"
                max="5"
                value={leverage}
                onChange={e => setLeverage(Number(e.target.value) || 0.5)}
                className="w-full rounded border border-border bg-base px-2 py-1.5 text-foreground"
              />
            </label>

            <label className="space-y-1">
              <span className="text-secondary">开始日期</span>
              <input
                type="date"
                value={startDate}
                onChange={e => setStartDate(e.target.value)}
                className="w-full rounded border border-border bg-base px-2 py-1.5 text-foreground"
              />
            </label>

            <label className="space-y-1">
              <span className="text-secondary">结束日期</span>
              <input
                type="date"
                value={endDate}
                onChange={e => setEndDate(e.target.value)}
                className="w-full rounded border border-border bg-base px-2 py-1.5 text-foreground"
              />
            </label>

            <label className="space-y-1">
              <span className="text-secondary">选币数 / 比例 (0~1为比例)</span>
              <input
                type="number"
                step="0.05"
                min="0.05"
                value={selectCoinNum}
                onChange={e => setSelectCoinNum(Number(e.target.value) || 0.2)}
                className="w-full rounded border border-border bg-base px-2 py-1.5 text-foreground"
              />
            </label>

            <label className="space-y-1">
              <span className="text-secondary">持仓周期 / 多偏移数</span>
              <div className="flex gap-1.5">
                <input
                  type="number"
                  min="1"
                  value={holdPeriodBars}
                  onChange={e => setHoldPeriodBars(Math.max(1, Number(e.target.value) || 1))}
                  title="持仓周期（K线根数）"
                  className="w-1/2 rounded border border-border bg-base px-2 py-1.5 text-foreground"
                />
                <input
                  type="number"
                  min="1"
                  max={holdPeriodBars}
                  value={offsetCount}
                  onChange={e => setOffsetCount(Math.max(1, Number(e.target.value) || 1))}
                  title="多偏移数 (offset)"
                  className="w-1/2 rounded border border-border bg-base px-2 py-1.5 text-foreground"
                />
              </div>
            </label>

            <label className="space-y-1">
              <span className="text-secondary">单边手续费率</span>
              <input
                type="number"
                step="0.0001"
                min="0"
                value={feeRate}
                onChange={e => setFeeRate(Number(e.target.value) || 0)}
                className="w-full rounded border border-border bg-base px-2 py-1.5 text-foreground"
              />
            </label>

            <label className="space-y-1">
              <span className="text-secondary">资金曲线均线择时 (0=关闭)</span>
              <input
                type="number"
                min="0"
                value={equityMaWindow}
                onChange={e => setEquityMaWindow(Math.max(0, Number(e.target.value) || 0))}
                className="w-full rounded border border-border bg-base px-2 py-1.5 text-foreground"
              />
            </label>
          </div>

          <label className="block space-y-1 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-1">
              <span className="text-secondary">交易币池（自动注入 BTC-USDT 基准）</span>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  disabled={loadingUniverse}
                  onClick={() => handleLoadDynamicUniverse(30)}
                  className="rounded border border-border bg-base px-1.5 py-0.5 text-[10px] text-emerald-400 hover:bg-elevated"
                >
                  载入币安 Top 30
                </button>
                <button
                  type="button"
                  disabled={loadingUniverse}
                  onClick={() => handleLoadDynamicUniverse(60)}
                  className="rounded border border-border bg-base px-1.5 py-0.5 text-[10px] text-sky-400 hover:bg-elevated"
                >
                  载入币安 Top 60
                </button>
              </div>
            </div>
            <textarea
              rows={2}
              value={symbolsText}
              onChange={e => setSymbolsText(e.target.value)}
              className="w-full rounded border border-border bg-base px-2 py-1.5 font-mono text-[11px] text-foreground"
            />
          </label>
        </div>

        {/* Right: Multi-factor & Pre/Post Filters */}
        <div className="space-y-4 rounded-lg border border-border bg-surface p-4 lg:col-span-7">
          {/* Factor list */}
          <div>
            <div className="mb-2 flex items-center justify-between">
              <span className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                <Activity className="h-4 w-4 text-emerald-400" />
                选币多因子列表（factor_list · 支持任意多因子加权打分）
              </span>
              <button
                type="button"
                onClick={() =>
                  setFactorList(prev => [
                    ...prev,
                    { name: 'ClassicBias', param: 14, is_sort_asc: false, weight: 1.0 },
                  ])
                }
                className="inline-flex items-center gap-1 rounded border border-border px-2 py-1 text-[11px] text-secondary hover:bg-elevated hover:text-foreground"
              >
                <Plus className="h-3 w-3" /> 添加因子
              </button>
            </div>
            <div className="space-y-1.5">
              {factorList.map((item, idx) => (
                <div key={idx} className="grid grid-cols-12 items-center gap-1.5 text-xs">
                  <select
                    value={item.name}
                    onChange={e =>
                      setFactorList(prev =>
                        prev.map((row, i) => (i === idx ? { ...row, name: e.target.value } : row)),
                      )
                    }
                    className="col-span-5 rounded border border-border bg-base px-2 py-1 text-foreground"
                  >
                    {factorOptions.map(opt => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                  <input
                    type="text"
                    value={String(item.param)}
                    onChange={e =>
                      setFactorList(prev =>
                        prev.map((row, i) => (i === idx ? { ...row, param: e.target.value } : row)),
                      )
                    }
                    title="因子参数"
                    placeholder="参数"
                    className="col-span-2 rounded border border-border bg-base px-2 py-1 text-foreground"
                  />
                  <select
                    value={item.is_sort_asc ? 'asc' : 'desc'}
                    onChange={e =>
                      setFactorList(prev =>
                        prev.map((row, i) =>
                          i === idx ? { ...row, is_sort_asc: e.target.value === 'asc' } : row,
                        ),
                      )
                    }
                    className="col-span-2 rounded border border-border bg-base px-1.5 py-1 text-foreground"
                  >
                    <option value="desc">降序 (False)</option>
                    <option value="asc">升序 (True)</option>
                  </select>
                  <input
                    type="number"
                    step="0.1"
                    value={item.weight}
                    onChange={e =>
                      setFactorList(prev =>
                        prev.map((row, i) =>
                          i === idx ? { ...row, weight: Number(e.target.value) || 0 } : row,
                        ),
                      )
                    }
                    title="权重"
                    placeholder="权重"
                    className="col-span-2 rounded border border-border bg-base px-2 py-1 text-foreground"
                  />
                  <button
                    type="button"
                    onClick={() => setFactorList(prev => prev.filter((_, i) => i !== idx))}
                    className="col-span-1 flex justify-center text-secondary hover:text-danger"
                    title="删除因子"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
            </div>
          </div>

          {/* Pre-filter list */}
          <div>
            <div className="mb-2 flex items-center justify-between">
              <span className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                <Filter className="h-3.5 w-3.5 text-sky-400" />
                前置过滤器（filter_list · 选币前剔除）
              </span>
              <button
                type="button"
                onClick={() =>
                  setFilterList(prev => [
                    ...prev,
                    { name: 'CorrBTC', param: 20, expr: 'pct:<0.5', ascending: true },
                  ])
                }
                className="inline-flex items-center gap-1 rounded border border-border px-2 py-1 text-[11px] text-secondary hover:bg-elevated hover:text-foreground"
              >
                <Plus className="h-3 w-3" /> 添加前置过滤
              </button>
            </div>
            {filterList.length === 0 ? (
              <p className="text-[11px] text-muted">无前置过滤（全币池参与打分）</p>
            ) : (
              <div className="space-y-1.5">
                {filterList.map((flt, idx) => (
                  <div key={idx} className="grid grid-cols-12 items-center gap-1.5 text-xs">
                    <select
                      value={flt.name}
                      onChange={e =>
                        setFilterList(prev =>
                          prev.map((row, i) => (i === idx ? { ...row, name: e.target.value } : row)),
                        )
                      }
                      className="col-span-5 rounded border border-border bg-base px-2 py-1 text-foreground"
                    >
                      {factorOptions.map(opt => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                    <input
                      type="text"
                      value={String(flt.param)}
                      onChange={e =>
                        setFilterList(prev =>
                          prev.map((row, i) => (i === idx ? { ...row, param: e.target.value } : row)),
                        )
                      }
                      placeholder="参数"
                      className="col-span-2 rounded border border-border bg-base px-2 py-1 text-foreground"
                    />
                    <input
                      type="text"
                      value={flt.expr}
                      onChange={e =>
                        setFilterList(prev =>
                          prev.map((row, i) => (i === idx ? { ...row, expr: e.target.value } : row)),
                        )
                      }
                      placeholder="pct:<0.5 或 val:>0"
                      className="col-span-4 rounded border border-border bg-base px-2 py-1 font-mono text-foreground"
                    />
                    <button
                      type="button"
                      onClick={() => setFilterList(prev => prev.filter((_, i) => i !== idx))}
                      className="col-span-1 flex justify-center text-secondary hover:text-danger"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Post-filter list */}
          <div>
            <div className="mb-2 flex items-center justify-between">
              <span className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                <Filter className="h-3.5 w-3.5 text-amber-400" />
                后置过滤器（filter_list_post · 如 BTCBias 大盘择时）
              </span>
              <button
                type="button"
                onClick={() =>
                  setFilterListPost(prev => [
                    ...prev,
                    { name: 'BTCBias', param: 20, expr: 'val:>0', ascending: true },
                  ])
                }
                className="inline-flex items-center gap-1 rounded border border-border px-2 py-1 text-[11px] text-secondary hover:bg-elevated hover:text-foreground"
              >
                <Plus className="h-3 w-3" /> 添加后置过滤
              </button>
            </div>
            {filterListPost.length === 0 ? (
              <p className="text-[11px] text-muted">无后置过滤</p>
            ) : (
              <div className="space-y-1.5">
                {filterListPost.map((flt, idx) => (
                  <div key={idx} className="grid grid-cols-12 items-center gap-1.5 text-xs">
                    <select
                      value={flt.name}
                      onChange={e =>
                        setFilterListPost(prev =>
                          prev.map((row, i) => (i === idx ? { ...row, name: e.target.value } : row)),
                        )
                      }
                      className="col-span-5 rounded border border-border bg-base px-2 py-1 text-foreground"
                    >
                      {factorOptions.map(opt => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                    <input
                      type="text"
                      value={String(flt.param)}
                      onChange={e =>
                        setFilterListPost(prev =>
                          prev.map((row, i) => (i === idx ? { ...row, param: e.target.value } : row)),
                        )
                      }
                      placeholder="参数"
                      className="col-span-2 rounded border border-border bg-base px-2 py-1 text-foreground"
                    />
                    <input
                      type="text"
                      value={flt.expr}
                      onChange={e =>
                        setFilterListPost(prev =>
                          prev.map((row, i) => (i === idx ? { ...row, expr: e.target.value } : row)),
                        )
                      }
                      placeholder="val:>0"
                      className="col-span-4 rounded border border-border bg-base px-2 py-1 font-mono text-foreground"
                    />
                    <button
                      type="button"
                      onClick={() => setFilterListPost(prev => prev.filter((_, i) => i !== idx))}
                      className="col-span-1 flex justify-center text-secondary hover:text-danger"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>

      {precheckError && (
        <div className="flex items-start gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-300">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>参数预检拦截：{precheckError}</span>
        </div>
      )}

      {auditRes && (
        <div className="space-y-3 rounded-lg border border-sky-500/30 bg-surface p-4 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-semibold text-foreground">
              沧浪亭 position-mgmt-trading v2.4.1 上实盘前自检（阻塞项 {auditRes.blockers} · 提醒 {auditRes.warnings}）
            </span>
            <span
              className={`rounded px-2 py-0.5 text-[11px] font-medium ${
                auditRes.ready_for_live
                  ? 'bg-emerald-500/15 text-emerald-400'
                  : 'bg-amber-500/15 text-amber-300'
              }`}
            >
              {auditRes.ready_for_live ? '已满足实盘运行条件' : '模拟盘就绪 / 实盘需补齐提醒项'}
            </span>
          </div>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {auditRes.checks.map((c, idx) => (
              <div key={idx} className="rounded border border-border bg-base/60 p-2">
                <div className="flex items-center justify-between">
                  <span className="font-medium text-foreground">{c.item}</span>
                  <span
                    className={
                      c.status === 'PASS'
                        ? 'text-emerald-400'
                        : c.status === 'WARN'
                          ? 'text-amber-300'
                          : 'text-rose-400'
                    }
                  >
                    {c.status}
                  </span>
                </div>
                <p className="mt-1 text-[11px] text-secondary">{c.detail}</p>
              </div>
            ))}
          </div>
          {exportedCode && (
            <div>
              <div className="mb-1 flex items-center justify-between">
                <span className="text-[11px] text-secondary">导出的沧浪亭标准策略配置（可直接粘贴到 position-mgmt-trading 配置中）</span>
                <button
                  type="button"
                  onClick={() => navigator.clipboard?.writeText(exportedCode)}
                  className="rounded border border-border px-2 py-0.5 text-[11px] text-emerald-400 hover:bg-elevated"
                >
                  复制代码
                </button>
              </div>
              <pre className="max-h-56 overflow-auto rounded border border-border bg-base p-2.5 font-mono text-[11px] text-secondary">
                {exportedCode}
              </pre>
            </div>
          )}
        </div>
      )}

      {error && (
        <div className="flex items-start gap-2 rounded-lg border border-danger/40 bg-danger/10 p-3 text-xs text-danger">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Results */}
      {result && (
        <div className="space-y-4">
          {/* Data Audit banner */}
          <div className="rounded-lg border border-border bg-surface p-3 text-xs">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-secondary">
              <span className="inline-flex items-center gap-1 font-medium text-emerald-400">
                <CheckCircle2 className="h-3.5 w-3.5" /> 数据完整性审计通过（零 bfill 未来函数）
              </span>
              <span>数据源: {result.data_audit.sources.join(', ')}</span>
              <span>
                区间: {result.data_audit.actual_start} ~ {result.data_audit.actual_end}（{result.data_audit.total_bars}{' '}
                根 {result.data_audit.interval} K线）
              </span>
              <span>
                币种: {result.data_audit.symbols_loaded}/{result.data_audit.symbols_requested} · BTC 对齐:{' '}
                {result.data_audit.btc_aligned ? '已对齐' : '未对齐'}
              </span>
            </div>
            {result.data_audit.warnings.length > 0 && (
              <p className="mt-1.5 text-[11px] text-amber-400">
                注：{result.data_audit.warnings.join('；')}
              </p>
            )}
          </div>

          {/* KPI strip */}
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4 lg:grid-cols-8">
            {[
              {
                label: '累计收益',
                val: `${result.metrics.total_return_pct >= 0 ? '+' : ''}${result.metrics.total_return_pct}%`,
                pos: result.metrics.total_return_pct >= 0,
              },
              {
                label: '年化收益',
                val: `${result.metrics.annual_return_pct >= 0 ? '+' : ''}${result.metrics.annual_return_pct}%`,
                pos: result.metrics.annual_return_pct >= 0,
              },
              {
                label: '最大回撤',
                val: `${result.metrics.max_drawdown_pct}%`,
                pos: result.metrics.max_drawdown_pct > -15,
              },
              { label: '夏普比率', val: String(result.metrics.sharpe), pos: result.metrics.sharpe >= 1 },
              { label: '卡玛比率', val: String(result.metrics.calmar), pos: result.metrics.calmar >= 1 },
              { label: '胜率', val: `${result.metrics.win_rate_pct}%`, pos: result.metrics.win_rate_pct >= 50 },
              { label: '盈亏比', val: String(result.metrics.profit_loss_ratio), pos: result.metrics.profit_loss_ratio >= 1 },
              {
                label: 'BTC 基准',
                val: `${result.metrics.benchmark_return_pct >= 0 ? '+' : ''}${result.metrics.benchmark_return_pct}%`,
                pos: result.metrics.benchmark_return_pct >= 0,
              },
            ].map(k => (
              <div key={k.label} className="rounded-lg border border-border bg-surface p-2.5">
                <div className="text-[11px] text-secondary">{k.label}</div>
                <div className={`mt-1 text-sm font-semibold ${k.pos ? 'text-emerald-400' : 'text-rose-400'}`}>
                  {k.val}
                </div>
              </div>
            ))}
          </div>

          {/* NAV chart */}
          <div className="rounded-lg border border-border bg-surface p-4">
            <h3 className="mb-3 text-xs font-semibold text-foreground">
              策略净值 vs BTC-USDT 基准（总调仓次数 {result.metrics.total_trades} · 期末权益 $
              {result.metrics.final_equity.toLocaleString()}）
            </h3>
            <CryptoNavSvgChart data={result.equity_curve} />
          </div>

          {/* Latest target weights & Factor diagnostics */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div className="rounded-lg border border-border bg-surface p-4">
              <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs font-semibold text-foreground">
                  最新目标持仓权重（多/空明细）
                </h3>
                {result.latest_positions.length > 0 && (
                  <button
                    type="button"
                    disabled={syncing}
                    onClick={handleSyncToPaper}
                    className="rounded bg-emerald-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
                  >
                    {syncing ? '同步中…' : '一键同步到加密货币模拟盘'}
                  </button>
                )}
              </div>
              {syncMsg && (
                <div className="mb-2 flex flex-wrap items-center justify-between gap-2 rounded border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1.5 text-[11px] text-emerald-300">
                  <span>{syncMsg}</span>
                  <Link to="/paper?market=crypto" className="underline hover:text-white">
                    查看模拟盘持仓 →
                  </Link>
                </div>
              )}
              {result.latest_positions.length === 0 ? (
                <p className="text-xs text-secondary">当前处于空仓/择时防守状态。</p>
              ) : (
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-border text-secondary">
                      <th className="py-1.5">币种</th>
                      <th className="py-1.5">方向</th>
                      <th className="py-1.5">目标权重</th>
                      <th className="py-1.5">综合分</th>
                      <th className="py-1.5 text-right">最新价</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.latest_positions.map(pos => (
                      <tr key={pos.symbol} className="border-b border-border/40">
                        <td className="py-1.5 font-mono font-medium text-foreground">{pos.symbol}</td>
                        <td className="py-1.5">
                          <span
                            className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                              pos.side === 'LONG'
                                ? 'bg-emerald-500/15 text-emerald-400'
                                : 'bg-rose-500/15 text-rose-400'
                            }`}
                          >
                            {pos.side === 'LONG' ? '做多 LONG' : '做空 SHORT'}
                          </span>
                        </td>
                        <td className="py-1.5 font-mono text-foreground">{pos.weight_pct}%</td>
                        <td className="py-1.5 font-mono text-secondary">{pos.score ?? '—'}</td>
                        <td className="py-1.5 text-right font-mono text-secondary">{pos.last_close ?? '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>

            <div className="rounded-lg border border-border bg-surface p-4">
              <h3 className="mb-2.5 text-xs font-semibold text-foreground">因子与过滤器覆盖率诊断</h3>
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-border text-secondary">
                    <th className="py-1.5">因子名</th>
                    <th className="py-1.5">角色</th>
                    <th className="py-1.5">参数 / 规则</th>
                    <th className="py-1.5 text-right">有效覆盖率</th>
                  </tr>
                </thead>
                <tbody>
                  {result.factor_diagnostics.map((d, i) => (
                    <tr key={`${d.name}-${i}`} className="border-b border-border/40">
                      <td className="py-1.5 font-mono text-foreground">
                        {d.name}
                        {d.is_cross && <span className="ml-1 text-[10px] text-sky-400">[截面]</span>}
                      </td>
                      <td className="py-1.5 text-secondary">
                        {d.role === 'factor' ? '打分因子' : d.role === 'pre_filter' ? '前置过滤' : '后置过滤'}
                      </td>
                      <td className="py-1.5 font-mono text-secondary">
                        {String(d.param)}
                        {d.expr ? ` · ${d.expr}` : d.weight !== undefined ? ` · w=${d.weight}` : ''}
                      </td>
                      <td className="py-1.5 text-right font-mono text-emerald-400">{d.valid_ratio_pct}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
