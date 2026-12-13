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
  type CryptoPortfolioResult,
  type CryptoPreset,
  type LiveReconcileDiffResult,
  type NativeBacktestRun,
  type NativePathCheckResult,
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
  const [slippageBps, setSlippageBps] = useState(2.0)
  const [enableFundingRate, setEnableFundingRate] = useState(true)
  const [equityMaWindow, setEquityMaWindow] = useState(0)
  const [subMode, setSubMode] = useState<'native' | 'single' | 'portfolio'>('native')

  // Native Quantclass position_mgmt v2.3.0 subprocess state (local multi-GB disk direct read)
  const [nativePreDataPath, setNativePreDataPath] = useState('D:\\历史数据\\binance_spot_swap_preprocess_1h')
  const [nativePathCheck, setNativePathCheck] = useState<NativePathCheckResult | null>(null)
  const [nativeCheckingPath, setNativeCheckingPath] = useState(false)
  const [nativePresetId, setNativePresetId] = useState('crypto_82694_qinyueyin')
  const [nativeHoldPeriod, setNativeHoldPeriod] = useState<'1H' | '4H' | '1D'>('1H')
  const [nativeStartDate, setNativeStartDate] = useState('2025-01-01')
  const [nativeEndDate, setNativeEndDate] = useState('2026-06-01')
  const [nativeLeverage, setNativeLeverage] = useState(1.0)
  const [nativeUseOriginalConfig, setNativeUseOriginalConfig] = useState(false)
  const [nativeStarting, setNativeStarting] = useState(false)
  const [nativeStopping, setNativeStopping] = useState(false)
  const [nativeActiveRun, setNativeActiveRun] = useState<NativeBacktestRun | null>(null)
  const [nativeRuns, setNativeRuns] = useState<NativeBacktestRun[]>([])
  const [nativeError, setNativeError] = useState<string | null>(null)

  // Gap 1: Live Reconcile Diff state
  const [reconciling, setReconciling] = useState(false)
  const [reconcileRes, setReconcileRes] = useState<LiveReconcileDiffResult | null>(null)

  // Gap 4a: Multi-Strategy Portfolio (position-mgmt v2.3.0) state
  const [portPresets, setPortPresets] = useState<string[]>([
    'crypto_82694_qinyueyin',
    'crypto_75107_xiangdongliu',
    'crypto_btc_alpha_long',
  ])
  const [portMode, setPortMode] = useState<'fixed_ratio' | 'rotation'>('fixed_ratio')
  const [portInterval, setPortInterval] = useState<'1h' | '4h' | '1d'>('1h')
  const [portTopK, setPortTopK] = useState(1)
  const [portLookback, setPortLookback] = useState(20)
  const [portLoading, setPortLoading] = useState(false)
  const [portResult, setPortResult] = useState<CryptoPortfolioResult | null>(null)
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
            setSubMode('single')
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
    if (interval === '1h' && spanDays > 365) {
      return `1h 周期单次回测区间为 ${spanDays} 天（约 ${spanDays * 24} 根K线/币），超过上限 365 天（1 整年）。请缩短日期至 365 天内，或将 K 线周期切换为 4h / 1d。`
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
      return '截面因子 ClassicTwoRiskResidual 源码要求 1h 小时线周期，请将 K 线周期切换为 1h（并将日期控制在 365 天内）。'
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
        slippage_bps: slippageBps,
        enable_funding_rate: enableFundingRate,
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

  const handleReconcileLive = async (weightsMap: Record<string, number>) => {
    if (!Object.keys(weightsMap).length) return
    setReconciling(true)
    setError(null)
    try {
      const res = await binanceCryptoApi.reconcileLiveDiff(weightsMap)
      setReconcileRes(res)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setReconciling(false)
    }
  }

  const handleRunPortfolio = async () => {
    if (portPresets.length < 2) {
      setError('多子策略组合至少需要勾选 2 个加密货币策略预设。')
      return
    }
    setPortLoading(true)
    setError(null)
    try {
      const res = await binanceCryptoApi.runPortfolioBacktest({
        preset_ids: portPresets,
        allocation_mode: portMode,
        top_k: portTopK,
        rotation_lookback_bars: portLookback,
        equity_ma_window: equityMaWindow,
        interval: portInterval,
        start_date: startDate,
        end_date: endDate,
        initial_capital: 10000,
        slippage_bps: slippageBps,
        enable_funding_rate: enableFundingRate,
      })
      setPortResult(res)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setPortLoading(false)
    }
  }


  // Load existing native runs on mount
  useEffect(() => {
    binanceCryptoApi
      .listNativeBacktests()
      .then(res => {
        setNativeRuns(res.runs || [])
        if (res.runs && res.runs.length > 0 && !nativeActiveRun) {
          setNativeActiveRun(res.runs[0])
        }
      })
      .catch(() => {
        // ignore on initial load
      })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Poll active native run every 2s while running
  useEffect(() => {
    if (!nativeActiveRun || nativeActiveRun.status !== 'running') return
    const timer = window.setInterval(async () => {
      try {
        const updated = await binanceCryptoApi.getNativeBacktest(nativeActiveRun.run_id)
        setNativeActiveRun(updated)
        setNativeRuns(prev => {
          const others = prev.filter(r => r.run_id !== updated.run_id)
          return [updated, ...others]
        })
      } catch {
        // transient poll error
      }
    }, 2000)
    return () => window.clearInterval(timer)
  }, [nativeActiveRun])

  const handleCheckNativePath = async () => {
    setNativeCheckingPath(true)
    setNativeError(null)
    try {
      const res = await binanceCryptoApi.checkNativePath(nativePreDataPath, 'backtest')
      setNativePathCheck(res)
    } catch (err) {
      setNativeError(err instanceof Error ? err.message : String(err))
    } finally {
      setNativeCheckingPath(false)
    }
  }

  const handleStartNativeBacktest = async () => {
    setNativeStarting(true)
    setNativeError(null)
    try {
      const run = await binanceCryptoApi.startNativeBacktest({
        pre_data_path: nativePreDataPath,
        preset_id: nativePresetId,
        start_date: nativeStartDate,
        end_date: nativeEndDate,
        hold_period: nativeHoldPeriod,
        leverage: nativeLeverage,
        use_original_config_only: nativeUseOriginalConfig,
      })
      setNativeActiveRun(run)
      setNativeRuns(prev => [run, ...prev.filter(r => r.run_id !== run.run_id)])
    } catch (err) {
      setNativeError(err instanceof Error ? err.message : String(err))
    } finally {
      setNativeStarting(false)
    }
  }

  const handleStopNativeBacktest = async () => {
    if (!nativeActiveRun) return
    setNativeStopping(true)
    try {
      const stopped = await binanceCryptoApi.stopNativeBacktest(nativeActiveRun.run_id)
      setNativeActiveRun(stopped)
      setNativeRuns(prev => [stopped, ...prev.filter(r => r.run_id !== stopped.run_id)])
    } catch (err) {
      setNativeError(err instanceof Error ? err.message : String(err))
    } finally {
      setNativeStopping(false)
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
                原生适配全部 <strong className="text-emerald-400">{factors.length || 75}</strong> 个 Quantclass
                因子（时序 OHLCV / BTC 基准 / 双大盘截面 / 08_82694 琴月阴 / 06_75107 向东流），支持多因子加权打分、前置与后置过滤、多偏移分仓与纯空/多空回测。
              </p>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex flex-wrap rounded-btn border border-border bg-base p-0.5 text-xs">
              <button
                type="button"
                onClick={() => setSubMode('native')}
                className={`rounded px-2.5 py-1 font-semibold ${
                  subMode === 'native' ? 'bg-amber-600 text-white' : 'text-secondary hover:text-foreground'
                }`}
              >
                原生沧浪亭引擎 (position_mgmt v2.3 · 全市场大包)
              </button>
              <button
                type="button"
                onClick={() => setSubMode('single')}
                className={`rounded px-2.5 py-1 font-medium ${
                  subMode === 'single' ? 'bg-emerald-600 text-white' : 'text-secondary hover:text-foreground'
                }`}
              >
                在线轻量预览 (24币)
              </button>
              <button
                type="button"
                onClick={() => setSubMode('portfolio')}
                className={`rounded px-2.5 py-1 font-medium ${
                  subMode === 'portfolio' ? 'bg-sky-600 text-white' : 'text-secondary hover:text-foreground'
                }`}
              >
                在线多子策略组合
              </button>
            </div>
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

      {subMode === 'native' && (
        <div className="space-y-4 rounded-lg border border-amber-500/40 bg-surface p-4 text-xs">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h3 className="text-sm font-semibold text-foreground">
                原生沧浪亭回测引擎（直调原版 <code className="font-mono text-amber-400">position_mgmt/backtest.py</code> v2.3.0）
              </h3>
              <p className="mt-1 text-[11px] leading-5 text-secondary">
                直接在本机以独立子进程执行你上传的原版沧浪亭回测框架，零修改原框架代码。直接读取本机磁盘上的数 GB 预处理数据包（
                <code className="font-mono">binance_spot_swap_preprocess_1h</code>
                ），<strong>不经浏览器上传、不卡工作台</strong>，支持全市场 400~800+ 币种（含退市币）、自动注入全部 75 个已上传因子、实时流式查看回测日志与资金曲线。
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {nativeActiveRun?.status === 'running' ? (
                <button
                  type="button"
                  disabled={nativeStopping}
                  onClick={handleStopNativeBacktest}
                  className="inline-flex items-center gap-1.5 rounded-btn bg-rose-600 px-4 py-2 text-xs font-semibold text-white hover:bg-rose-500 disabled:opacity-50"
                >
                  {nativeStopping ? '正在停止…' : '停止原生回测'}
                </button>
              ) : (
                <button
                  type="button"
                  disabled={nativeStarting || !nativePreDataPath.trim()}
                  onClick={handleStartNativeBacktest}
                  className="inline-flex items-center gap-1.5 rounded-btn bg-amber-600 px-4 py-2 text-xs font-semibold text-white hover:bg-amber-500 disabled:opacity-50"
                >
                  {nativeStarting ? <RefreshCw className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
                  {nativeStarting ? '正在启动原版进程…' : '启动原生 position_mgmt/backtest.py'}
                </button>
              )}
            </div>
          </div>

          {/* Local multi-GB data path input & check */}
          <div className="rounded-lg border border-border bg-base/60 p-3 space-y-2">
            <div className="flex flex-wrap items-end gap-2">
              <label className="min-w-[280px] flex-1 space-y-1">
                <span className="text-secondary">
                  本机预处理数据包路径（<code className="font-mono">pre_data_path</code>，本机磁盘直读，无需上传）
                </span>
                <input
                  type="text"
                  value={nativePreDataPath}
                  onChange={e => setNativePreDataPath(e.target.value)}
                  placeholder="例如 D:\历史数据\binance_spot_swap_preprocess_1h"
                  className="w-full rounded border border-border bg-base px-2.5 py-1.5 font-mono text-foreground"
                />
              </label>
              <button
                type="button"
                disabled={nativeCheckingPath}
                onClick={handleCheckNativePath}
                className="rounded-btn border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-xs font-medium text-amber-300 hover:bg-amber-500/20 disabled:opacity-50"
              >
                {nativeCheckingPath ? '检测中…' : '检测本机数据包'}
              </button>
            </div>
            {nativePathCheck && (
              <div
                className={`rounded border px-2.5 py-2 text-[11px] ${
                  nativePathCheck.exists
                    ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                    : 'border-rose-500/40 bg-rose-500/10 text-rose-300'
                }`}
              >
                <div className="font-medium">{nativePathCheck.summary}</div>
                {nativePathCheck.files.length > 0 && (
                  <div className="mt-1 flex flex-wrap gap-1.5 font-mono text-[10px] text-secondary">
                    {nativePathCheck.files.slice(0, 8).map(f => (
                      <span key={f.name} className="rounded bg-base/80 px-1.5 py-0.5">
                        {f.name}
                        {f.is_dir ? '/' : ` (${f.size_mb} MB)`}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Native run parameters */}
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-6">
            <label className="space-y-1 lg:col-span-2">
              <span className="text-secondary">映射策略预设</span>
              <select
                value={nativePresetId}
                disabled={nativeUseOriginalConfig}
                onChange={e => setNativePresetId(e.target.value)}
                className="w-full rounded border border-border bg-base px-2 py-1.5 text-foreground disabled:opacity-50"
              >
                {presets.map(pr => (
                  <option key={pr.id} value={pr.id}>
                    {pr.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-secondary">持仓周期 (hold_period)</span>
              <select
                value={nativeHoldPeriod}
                disabled={nativeUseOriginalConfig}
                onChange={e => setNativeHoldPeriod(e.target.value as '1H' | '4H' | '1D')}
                className="w-full rounded border border-border bg-base px-2 py-1.5 text-foreground disabled:opacity-50"
              >
                <option value="1H">1H（小时线）</option>
                <option value="4H">4H（4小时）</option>
                <option value="1D">1D（日线）</option>
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-secondary">开始日期</span>
              <input
                type="date"
                value={nativeStartDate}
                onChange={e => setNativeStartDate(e.target.value)}
                className="w-full rounded border border-border bg-base px-2 py-1.5 text-foreground"
              />
            </label>
            <label className="space-y-1">
              <span className="text-secondary">结束日期</span>
              <input
                type="date"
                value={nativeEndDate}
                onChange={e => setNativeEndDate(e.target.value)}
                className="w-full rounded border border-border bg-base px-2 py-1.5 text-foreground"
              />
            </label>
            <label className="space-y-1">
              <span className="text-secondary">账户总杠杆</span>
              <input
                type="number"
                step="0.1"
                min="0.1"
                max="10"
                disabled={nativeUseOriginalConfig}
                value={nativeLeverage}
                onChange={e => setNativeLeverage(Number(e.target.value) || 1)}
                className="w-full rounded border border-border bg-base px-2 py-1.5 text-foreground disabled:opacity-50"
              />
            </label>
          </div>

          <label className="inline-flex items-center gap-2 text-[11px] text-amber-300">
            <input
              type="checkbox"
              checked={nativeUseOriginalConfig}
              onChange={e => setNativeUseOriginalConfig(e.target.checked)}
            />
            100% 沿用原包 <code className="font-mono">position_mgmt/config.py</code> 默认策略池（仅覆盖数据路径与日期区间，用于与你本机原跑结果逐字节对数）
          </label>

          {nativeError && (
            <div className="rounded border border-rose-500/40 bg-rose-500/10 p-2.5 text-rose-300">{nativeError}</div>
          )}

          {/* Active run status, logs, and parsed native output */}
          {nativeActiveRun && (
            <div className="space-y-3 rounded-lg border border-border bg-base/70 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={`rounded px-2 py-0.5 text-[11px] font-semibold ${
                      nativeActiveRun.status === 'completed'
                        ? 'bg-emerald-500/15 text-emerald-400'
                        : nativeActiveRun.status === 'running'
                        ? 'bg-amber-500/15 text-amber-300'
                        : 'bg-rose-500/15 text-rose-400'
                    }`}
                  >
                    {nativeActiveRun.status === 'running'
                      ? '原版进程运行中…'
                      : nativeActiveRun.status === 'completed'
                      ? '回测已完成'
                      : nativeActiveRun.status === 'stopped'
                      ? '已手动停止'
                      : `运行失败 (exit=${nativeActiveRun.exit_code})`}
                  </span>
                  <span className="font-mono text-foreground">{nativeActiveRun.backtest_name}</span>
                  <span className="text-secondary">
                    PID: {nativeActiveRun.pid ?? '-'} · 耗时 {nativeActiveRun.elapsed_sec}s
                  </span>
                </div>
                <button
                  type="button"
                  onClick={async () => {
                    try {
                      const u = await binanceCryptoApi.getNativeBacktest(nativeActiveRun.run_id)
                      setNativeActiveRun(u)
                    } catch {
                      // ignore
                    }
                  }}
                  className="rounded border border-border bg-surface px-2 py-1 text-[11px] text-secondary hover:text-foreground"
                >
                  刷新日志
                </button>
              </div>

              {nativeActiveRun.parsed_output && (
                <div className="space-y-3">
                  {Object.keys(nativeActiveRun.parsed_output.metrics).length > 0 && (
                    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-6">
                      {Object.entries(nativeActiveRun.parsed_output.metrics)
                        .slice(0, 12)
                        .map(([k, v]) => (
                          <div key={k} className="rounded border border-border bg-surface p-2">
                            <div className="truncate text-[10px] text-secondary">{k}</div>
                            <div className="mt-0.5 font-mono text-xs font-semibold text-foreground">{v}</div>
                          </div>
                        ))}
                    </div>
                  )}
                  {nativeActiveRun.parsed_output.equity_curve.length > 0 && (
                    <div className="rounded border border-border bg-surface p-2.5">
                      <div className="mb-1 text-[11px] font-medium text-foreground">
                        原版 position_mgmt 资金曲线（{nativeActiveRun.parsed_output.output_dir}）
                      </div>
                      <CryptoNavSvgChart data={nativeActiveRun.parsed_output.equity_curve} />
                    </div>
                  )}
                </div>
              )}

              <div>
                <div className="mb-1 text-[11px] text-secondary">原版框架实时输出日志（尾部）</div>
                <pre className="max-h-64 overflow-auto rounded border border-border bg-black/50 p-2.5 font-mono text-[11px] leading-4 text-emerald-300/90 whitespace-pre-wrap">
                  {nativeActiveRun.logs_tail || '等待原版进程输出日志…'}
                </pre>
              </div>
            </div>
          )}

          {nativeRuns.length > 1 && (
            <div className="space-y-1.5">
              <div className="text-[11px] font-medium text-secondary">历史原生回测任务</div>
              <div className="flex flex-wrap gap-1.5">
                {nativeRuns.slice(0, 8).map(r => (
                  <button
                    key={r.run_id}
                    type="button"
                    onClick={() => setNativeActiveRun(r)}
                    className={`rounded border px-2 py-1 font-mono text-[11px] ${
                      nativeActiveRun?.run_id === r.run_id
                        ? 'border-amber-500 bg-amber-500/15 text-amber-300'
                        : 'border-border bg-base text-secondary hover:text-foreground'
                    }`}
                  >
                    {r.backtest_name} [{r.status}]
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {subMode === 'portfolio' && (
        <div className="space-y-4 rounded-lg border border-sky-500/30 bg-surface p-4 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-foreground">
                加密货币多子策略组合层（复刻沧浪亭 position-mgmt v2.3.0 固定配比 / 强弱轮动）
              </h3>
              <p className="mt-0.5 text-[11px] text-secondary">
                勾选 2~4 个加密子策略合成组合净值、计算收益相关性矩阵，并输出合并后的实盘/模拟盘目标权重。
              </p>
            </div>
            <button
              type="button"
              disabled={portLoading || portPresets.length < 2}
              onClick={handleRunPortfolio}
              className="inline-flex items-center gap-1.5 rounded-btn bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
            >
              {portLoading ? <RefreshCw className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
              {portLoading ? '正在合成多子策略组合…' : '运行多子策略组合回测'}
            </button>
          </div>

          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
            {presets.map(pr => {
              const checked = portPresets.includes(pr.id)
              return (
                <label
                  key={pr.id}
                  className={`flex cursor-pointer items-start gap-2 rounded-lg border p-2.5 ${
                    checked ? 'border-sky-500 bg-sky-500/10' : 'border-border bg-base/50'
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() =>
                      setPortPresets(prev =>
                        prev.includes(pr.id) ? prev.filter(x => x !== pr.id) : [...prev, pr.id],
                      )
                    }
                    className="mt-0.5"
                  />
                  <div>
                    <div className="font-semibold text-foreground">{pr.name}</div>
                    <div className="text-[10px] text-secondary">
                      {pr.market_type.toUpperCase()} · {pr.direction} · 杠杆 {pr.leverage}x
                    </div>
                  </div>
                </label>
              )
            })}
          </div>

          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-6">
            <label className="space-y-1">
              <span className="text-secondary">组合 K 线周期</span>
              <select
                value={portInterval}
                onChange={e => setPortInterval(e.target.value as '1h' | '4h' | '1d')}
                className="w-full rounded border border-border bg-base px-2 py-1.5 text-foreground"
              >
                <option value="1h">1h（小时线）</option>
                <option value="4h">4h（4小时）</option>
                <option value="1d">1d（日线）</option>
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-secondary">仓位分配模式</span>
              <select
                value={portMode}
                onChange={e => setPortMode(e.target.value as 'fixed_ratio' | 'rotation')}
                className="w-full rounded border border-border bg-base px-2 py-1.5 text-foreground"
              >
                <option value="fixed_ratio">固定配比 (FixedRatio)</option>
                <option value="rotation">资金曲线强弱轮动 (Rotation)</option>
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-secondary">轮动入选子策略数 (Top K)</span>
              <input
                type="number"
                min="1"
                max={Math.max(1, portPresets.length)}
                value={portTopK}
                disabled={portMode !== 'rotation'}
                onChange={e => setPortTopK(Math.max(1, Number(e.target.value) || 1))}
                className="w-full rounded border border-border bg-base px-2 py-1.5 text-foreground disabled:opacity-50"
              />
            </label>
            <label className="space-y-1">
              <span className="text-secondary">轮动回看窗口 (天)</span>
              <input
                type="number"
                min="3"
                value={portLookback}
                disabled={portMode !== 'rotation'}
                onChange={e => setPortLookback(Math.max(3, Number(e.target.value) || 20))}
                className="w-full rounded border border-border bg-base px-2 py-1.5 text-foreground disabled:opacity-50"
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
          </div>

          {portResult && (
            <div className="space-y-3 border-t border-border pt-3">
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-6">
                {[
                  ['组合累计收益', `${portResult.metrics.total_return_pct >= 0 ? '+' : ''}${portResult.metrics.total_return_pct}%`],
                  ['组合年化收益', `${portResult.metrics.annual_return_pct >= 0 ? '+' : ''}${portResult.metrics.annual_return_pct}%`],
                  ['组合最大回撤', `${portResult.metrics.max_drawdown_pct}%`],
                  ['组合夏普', String(portResult.metrics.sharpe)],
                  ['组合卡玛', String(portResult.metrics.calmar)],
                  ['期末权益', `$${portResult.metrics.final_equity.toLocaleString()}`],
                ].map(([lbl, v]) => (
                  <div key={lbl} className="rounded border border-border bg-base/60 p-2">
                    <div className="text-[10px] text-secondary">{lbl}</div>
                    <div className="mt-0.5 font-mono text-sm font-semibold text-foreground">{v}</div>
                  </div>
                ))}
              </div>

              <CryptoNavSvgChart data={portResult.equity_curve} />

              <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
                <div>
                  <div className="mb-1.5 font-semibold text-foreground">子策略绩效与当前激活权重</div>
                  <table className="w-full text-left text-[11px]">
                    <thead>
                      <tr className="border-b border-border text-secondary">
                        <th className="py-1">子策略</th>
                        <th className="py-1">激活权重</th>
                        <th className="py-1">累计收益</th>
                        <th className="py-1">最大回撤</th>
                        <th className="py-1 text-right">夏普</th>
                      </tr>
                    </thead>
                    <tbody>
                      {portResult.sub_strategies.map(s => (
                        <tr key={s.preset_id} className="border-b border-border/40">
                          <td className="py-1 text-foreground">{s.name}</td>
                          <td className="py-1 font-mono text-sky-400">{(s.latest_active_weight * 100).toFixed(0)}%</td>
                          <td className="py-1 font-mono">{s.total_return_pct}%</td>
                          <td className="py-1 font-mono">{s.max_drawdown_pct}%</td>
                          <td className="py-1 text-right font-mono">{s.sharpe}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                <div>
                  <div className="mb-1.5 flex items-center justify-between">
                    <span className="font-semibold text-foreground">合并后目标权重（可直接对账实盘）</span>
                    <button
                      type="button"
                      disabled={reconciling}
                      onClick={() => handleReconcileLive(portResult.combined_target_weights)}
                      className="rounded border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 text-[11px] font-medium text-amber-300 hover:bg-amber-500/20"
                    >
                      {reconciling ? '对账中…' : '实盘持仓差额对账'}
                    </button>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {Object.entries(portResult.combined_target_weights).map(([sym, w]) => (
                      <span
                        key={sym}
                        className={`rounded px-2 py-0.5 font-mono text-[11px] ${
                          w >= 0 ? 'bg-emerald-500/15 text-emerald-300' : 'bg-rose-500/15 text-rose-300'
                        }`}
                      >
                        {sym}: {w >= 0 ? '+' : ''}
                        {(w * 100).toFixed(1)}%
                      </span>
                    ))}
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      )}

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

            <label className="space-y-1">
              <span className="text-secondary">单边滑点 (bps, 2=0.02%)</span>
              <input
                type="number"
                step="0.5"
                min="0"
                max="50"
                value={slippageBps}
                onChange={e => setSlippageBps(Math.max(0, Number(e.target.value) || 0))}
                className="w-full rounded border border-border bg-base px-2 py-1.5 text-foreground"
              />
            </label>

            <div className="flex items-end pb-1">
              <label className="inline-flex items-center gap-1.5 text-[11px] text-secondary">
                <input
                  type="checkbox"
                  checked={enableFundingRate}
                  disabled={marketType !== 'swap'}
                  onChange={e => setEnableFundingRate(e.target.checked)}
                />
                计入永续资金费率 (Funding)
              </label>
            </div>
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
            {result.cost_breakdown && (
              <div className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-secondary">
                <span>
                  摩擦成本拆解：手续费 <strong className="text-rose-400">-{result.cost_breakdown.total_fee_pct}%</strong>
                </span>
                <span>
                  滑点 ({result.cost_breakdown.slippage_bps} bps){' '}
                  <strong className="text-rose-400">-{result.cost_breakdown.total_slippage_pct}%</strong>
                </span>
                <span>
                  永续资金费率损益{' '}
                  <strong className={result.cost_breakdown.total_funding_pnl_pct >= 0 ? 'text-emerald-400' : 'text-rose-400'}>
                    {result.cost_breakdown.total_funding_pnl_pct >= 0 ? '+' : ''}
                    {result.cost_breakdown.total_funding_pnl_pct}%
                  </strong>{' '}
                  ({result.cost_breakdown.funding_source})
                </span>
              </div>
            )}
            {result.data_audit.survivorship_audit && (
              <p className="mt-1 text-[11px] text-sky-300">
                幸存者偏差审计：{result.data_audit.survivorship_audit.note}
              </p>
            )}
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
                  <div className="flex flex-wrap items-center gap-1.5">
                    <button
                      type="button"
                      disabled={reconciling}
                      onClick={() => {
                        const wMap: Record<string, number> = {}
                        for (const pos of result.latest_positions) wMap[pos.symbol] = pos.weight
                        handleReconcileLive(wMap)
                      }}
                      className="rounded border border-amber-500/40 bg-amber-500/10 px-2.5 py-1 text-[11px] font-medium text-amber-300 hover:bg-amber-500/20 disabled:opacity-50"
                    >
                      {reconciling ? '对账中…' : '实盘持仓差额对账'}
                    </button>
                    <button
                      type="button"
                      disabled={syncing}
                      onClick={handleSyncToPaper}
                      className="rounded bg-emerald-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
                    >
                      {syncing ? '同步中…' : '一键同步到加密货币模拟盘'}
                    </button>
                  </div>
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

      {reconcileRes && (
        <div className="space-y-2.5 rounded-lg border border-amber-500/30 bg-surface p-4 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-semibold text-foreground">
              币安实盘持仓 vs 策略目标权重差额对账预览
            </span>
            <span className="font-mono text-[11px] text-amber-300">
              {reconcileRes.configured
                ? `实盘合约保证金权益: ${reconcileRes.equity_usdt.toLocaleString()} USDT`
                : '尚未配置币安 API Key（请先在「设置 → 数据源」或「交易台」配置只读密钥）'}
            </span>
          </div>
          {reconcileRes.errors.length > 0 && (
            <div className="rounded border border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-[11px] text-amber-300">
              {reconcileRes.errors.join('；')}
            </div>
          )}
          {reconcileRes.diffs.length > 0 ? (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-border text-secondary">
                    <th className="py-1.5">币种</th>
                    <th className="py-1.5">当前实盘名义敞口</th>
                    <th className="py-1.5">目标权重</th>
                    <th className="py-1.5">目标名义敞口</th>
                    <th className="py-1.5">需调仓差额 (USDT)</th>
                    <th className="py-1.5 text-right">建议操作</th>
                  </tr>
                </thead>
                <tbody>
                  {reconcileRes.diffs.map(d => (
                    <tr key={d.symbol} className="border-b border-border/40">
                      <td className="py-1.5 font-mono font-medium text-foreground">{d.symbol}</td>
                      <td className="py-1.5 font-mono text-secondary">{d.current_notional_usdt} U</td>
                      <td className="py-1.5 font-mono text-foreground">{d.target_weight_pct}%</td>
                      <td className="py-1.5 font-mono text-foreground">{d.target_notional_usdt} U</td>
                      <td
                        className={`py-1.5 font-mono font-semibold ${
                          d.delta_usdt >= 0 ? 'text-emerald-400' : 'text-rose-400'
                        }`}
                      >
                        {d.delta_usdt >= 0 ? '+' : ''}
                        {d.delta_usdt} U
                      </td>
                      <td className="py-1.5 text-right">
                        <span
                          className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                            d.suggested_action === 'BUY'
                              ? 'bg-emerald-500/15 text-emerald-400'
                              : d.suggested_action === 'SELL' || d.suggested_action === 'CLOSE'
                                ? 'bg-rose-500/15 text-rose-400'
                                : 'bg-elevated text-secondary'
                          }`}
                        >
                          {d.suggested_action}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="text-[11px] text-secondary">
              {reconcileRes.configured ? '当前实盘持仓与目标权重基本一致，无需调仓。' : '配置只读 API Key 后即可一键生成实盘差额调仓明细表。'}
            </p>
          )}
        </div>
      )}
    </div>
  )
}
