import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Activity,
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Coins,
  FolderSearch,
  KeyRound,
  Play,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  Square,
  Terminal,
  Wallet,
} from 'lucide-react'
import {
  binanceCryptoApi,
  type CryptoLiveStatus,
  type CryptoPaperSummary,
  type CryptoPreset,
  type CryptoTickerItem,
  type NativePathCheckResult,
  type NativeTradingStatus,
} from '@/api/binanceCryptoApi'
import { BinanceApiSettingsCard } from '@/components/binance/BinanceApiSettingsCard'

interface Props {
  defaultMode?: 'paper' | 'live'
}

type ExecutionChannel = 'simulate' | 'debug' | 'none'

const CHANNEL_META: Record<
  ExecutionChannel,
  {
    label: string
    shortLabel: string
    badge: string
    desc: string
    accent: string
    activeCard: string
    btnClass: string
    startLabel: string
  }
> = {
  simulate: {
    label: '原版模拟盘',
    shortLabel: '模拟盘 (simulate)',
    badge: '模拟撮合 · 零真实资金',
    desc: '与实盘共用同一套 position_mgmt_trading/startup.py 引擎、选币因子与仓位管理，仅将最终下单切至模拟撮合通道。',
    accent: 'text-emerald-300',
    activeCard: 'border-emerald-500/70 bg-emerald-950/35 text-emerald-100',
    btnClass: 'bg-emerald-600 hover:bg-emerald-500 text-white',
    startLabel: '启动原版模拟盘',
  },
  debug: {
    label: '调试预演',
    shortLabel: '预演 (debug)',
    badge: '单轮信号检验 · 不发单',
    desc: '按实盘完全一致的因子与仓位逻辑跑完一轮信号计算并打印目标仓位，不提交任何订单，适合上线前核对。',
    accent: 'text-sky-300',
    activeCard: 'border-sky-500/70 bg-sky-950/35 text-sky-100',
    btnClass: 'bg-sky-600 hover:bg-sky-500 text-white',
    startLabel: '启动调试预演',
  },
  none: {
    label: '币安真实实盘',
    shortLabel: '真实实盘 (none)',
    badge: '真实资金 · 币安 API 执行',
    desc: '与模拟盘共用同一套策略与仓位引擎，唯一区别是最终订单通过您的币安 API Key 直接发往真实账户。',
    accent: 'text-rose-300',
    activeCard: 'border-rose-500/70 bg-rose-950/35 text-rose-100',
    btnClass: 'bg-rose-600 hover:bg-rose-500 text-white',
    startLabel: '启动真实实盘',
  },
}

export function CryptoPaperAndTradePanel({ defaultMode = 'paper' }: Props) {
  // Unified execution channel: /paper defaults to 'simulate', /binance-trade defaults to 'none'
  const [channel, setChannel] = useState<ExecutionChannel>(defaultMode === 'live' ? 'none' : 'simulate')

  // Core data
  const [presets, setPresets] = useState<CryptoPreset[]>([])
  const [nativeTrading, setNativeTrading] = useState<NativeTradingStatus | null>(null)
  const [summary, setSummary] = useState<CryptoPaperSummary | null>(null)
  const [liveStatus, setLiveStatus] = useState<CryptoLiveStatus | null>(null)

  // Unified native engine parameters (shared across simulate / debug / none)
  const [rtPath, setRtPath] = useState('D:\\coin-realtime-data\\data')
  const [rtCheck, setRtCheck] = useState<NativePathCheckResult | null>(null)
  const [rtChecking, setRtChecking] = useState(false)
  const [presetId, setPresetId] = useState('crypto_82694_qinyueyin')
  const [holdPeriod, setHoldPeriod] = useState<'1H' | '4H' | '1D'>('1H')
  const [engineLev, setEngineLev] = useState(1.0)
  const [positionStrategy, setPositionStrategy] = useState<'FixedRatioStrategy' | 'RotationStrategy'>(
    'FixedRatioStrategy',
  )
  const [rotationFactor, setRotationFactor] = useState('PctChange')
  const [rotationParam, setRotationParam] = useState(24)
  const [confirmRealTrading, setConfirmRealTrading] = useState(false)
  const [engineBusy, setEngineBusy] = useState(false)

  // Context-matched Section 3 state
  const [paperTab, setPaperTab] = useState<'positions' | 'trades' | 'manual'>('positions')
  const [showLiveManual, setShowLiveManual] = useState(false)
  const [marketType, setMarketType] = useState<'swap' | 'spot'>('swap')
  const [tickers, setTickers] = useState<CryptoTickerItem[]>([])
  const [selectedSymbol, setSelectedSymbol] = useState('BTC-USDT')
  const [side, setSide] = useState<'BUY' | 'SELL'>('BUY')
  const [notionalUsdt, setNotionalUsdt] = useState('1000')
  const [manualLev, setManualLev] = useState('1')
  const [reduceOnly, setReduceOnly] = useState(false)
  const [dryRun, setDryRun] = useState(true)
  const [orderType, setOrderType] = useState<'MARKET' | 'LIMIT'>('MARKET')
  const [limitPrice, setLimitPrice] = useState('')
  const [orderBusy, setOrderBusy] = useState(false)
  const [livePreview, setLivePreview] = useState<Record<string, unknown> | null>(null)

  const [feedback, setFeedback] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null)

  const refreshAll = useCallback(async () => {
    try {
      const [prRes, ntRes, pRes, lRes, tRes] = await Promise.all([
        binanceCryptoApi.getPresets(),
        binanceCryptoApi.getNativeTradingStatus(),
        binanceCryptoApi.getPaperSummary(),
        binanceCryptoApi.getLiveStatus(),
        binanceCryptoApi.getTickers(marketType),
      ])
      setPresets(prRes.presets)
      setNativeTrading(ntRes)
      setSummary(pRes)
      setLiveStatus(lRes)
      setTickers(tRes.tickers)
      if (ntRes.realtime_data_path) setRtPath(ntRes.realtime_data_path)
      if (ntRes.preset_id) setPresetId(ntRes.preset_id)
      if (ntRes.hold_period === '1H' || ntRes.hold_period === '4H' || ntRes.hold_period === '1D') {
        setHoldPeriod(ntRes.hold_period)
      }
      if (typeof ntRes.leverage === 'number' && ntRes.leverage > 0) setEngineLev(ntRes.leverage)
      if (ntRes.position_strategy === 'RotationStrategy' || ntRes.position_strategy === 'FixedRatioStrategy') {
        setPositionStrategy(ntRes.position_strategy)
      }
      if (ntRes.rotation_factor) setRotationFactor(ntRes.rotation_factor)
      if (typeof ntRes.rotation_param === 'number' && ntRes.rotation_param > 0) {
        setRotationParam(ntRes.rotation_param)
      }
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    }
  }, [marketType])

  useEffect(() => {
    refreshAll()
  }, [refreshAll])

  // Auto-poll native engine status & logs every 3s while running
  useEffect(() => {
    if (!nativeTrading?.running) return
    const timer = window.setInterval(async () => {
      try {
        const st = await binanceCryptoApi.getNativeTradingStatus()
        setNativeTrading(st)
      } catch {
        // ignore transient poll error
      }
    }, 3000)
    return () => window.clearInterval(timer)
  }, [nativeTrading?.running])

  const selectedPreset = useMemo(
    () => presets.find(p => p.id === presetId) || null,
    [presets, presetId],
  )

  const activeTicker = useMemo(
    () => tickers.find(t => t.symbol === selectedSymbol) || tickers[0] || null,
    [tickers, selectedSymbol],
  )

  const handleCheckPath = async () => {
    setRtChecking(true)
    setFeedback(null)
    try {
      const res = await binanceCryptoApi.checkNativePath(rtPath, 'trading')
      setRtCheck(res)
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setRtChecking(false)
    }
  }

  const handleStartEngine = async () => {
    setEngineBusy(true)
    setFeedback(null)
    try {
      const st = await binanceCryptoApi.startNativeTrading({
        realtime_data_path: rtPath,
        is_simulate: channel,
        exchange_name: 'binance',
        preset_id: presetId,
        hold_period: holdPeriod,
        leverage: engineLev,
        confirm_real_trading: channel === 'none' ? confirmRealTrading : false,
        position_strategy: positionStrategy,
        rotation_factor: rotationFactor,
        rotation_param: rotationParam,
      })
      setNativeTrading(st)
      setFeedback({
        kind: 'ok',
        text: `已启动原生沧浪亭引擎（${CHANNEL_META[channel].shortLabel}，PID ${st.pid ?? '-'}，仓位管理：${positionStrategy}）。`,
      })
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setEngineBusy(false)
    }
  }

  const handleStopEngine = async () => {
    setEngineBusy(true)
    setFeedback(null)
    try {
      const st = await binanceCryptoApi.stopNativeTrading()
      setNativeTrading(st)
      setFeedback({ kind: 'ok', text: '已停止原生沧浪亭引擎进程。' })
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setEngineBusy(false)
    }
  }

  const handleRefreshLogs = async () => {
    try {
      const st = await binanceCryptoApi.getNativeTradingStatus()
      setNativeTrading(st)
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    }
  }

  const handlePlacePaperOrder = async () => {
    setOrderBusy(true)
    setFeedback(null)
    try {
      const amt = Number(notionalUsdt)
      if (!Number.isFinite(amt) || amt <= 0) throw new Error('请输入大于 0 的下单金额 (USDT)')
      const res = await binanceCryptoApi.placePaperOrder({
        symbol: selectedSymbol,
        market_type: marketType,
        side,
        notional_usdt: amt,
        leverage: marketType === 'swap' ? Math.max(1, Number(manualLev) || 1) : 1,
        reduce_only: marketType === 'swap' ? reduceOnly : false,
        note: `Web ${marketType === 'swap' ? 'U本位合约' : '现货'} 模拟练习下单`,
      })
      setSummary(res.summary)
      setFeedback({
        kind: 'ok',
        text: `模拟单已成交：${res.trade.side} ${res.trade.symbol} ${res.trade.qty} @ ${res.trade.price}（金额 ${res.trade.notional_usdt} USDT）`,
      })
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setOrderBusy(false)
    }
  }

  const handleClosePosition = async (symbol: string, posSide: 'LONG' | 'SHORT', qty: number, mkt: 'swap' | 'spot') => {
    setOrderBusy(true)
    setFeedback(null)
    try {
      const res = await binanceCryptoApi.placePaperOrder({
        symbol,
        market_type: mkt,
        side: posSide === 'LONG' ? 'SELL' : 'BUY',
        qty,
        reduce_only: mkt === 'swap',
        note: '一键平仓',
      })
      setSummary(res.summary)
      setFeedback({
        kind: 'ok',
        text: `已平仓 ${symbol}（实现盈亏 ${res.trade.realized_pnl_usdt >= 0 ? '+' : ''}${res.trade.realized_pnl_usdt} USDT）`,
      })
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setOrderBusy(false)
    }
  }

  const handleResetPaper = async () => {
    setOrderBusy(true)
    setFeedback(null)
    try {
      const res = await binanceCryptoApi.resetPaper(10000)
      setSummary(res)
      setFeedback({ kind: 'ok', text: '模拟账户已重置为 10,000 USDT。' })
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setOrderBusy(false)
    }
  }

  const handlePlaceLiveOrder = async () => {
    setOrderBusy(true)
    setFeedback(null)
    setLivePreview(null)
    try {
      const amt = Number(notionalUsdt)
      if (!Number.isFinite(amt) || amt <= 0) throw new Error('请输入大于 0 的下单金额 (USDT)')
      const res = await binanceCryptoApi.placeLiveOrder({
        symbol: selectedSymbol,
        market_type: marketType,
        side,
        order_type: orderType,
        quote_order_qty: amt,
        price: orderType === 'LIMIT' ? Number(limitPrice) || undefined : undefined,
        leverage: marketType === 'swap' ? Math.max(1, Math.round(Number(manualLev) || 1)) : 1,
        reduce_only: marketType === 'swap' ? reduceOnly : false,
        dry_run: dryRun,
      })
      setLivePreview(res)
      setFeedback({
        kind: 'ok',
        text: dryRun
          ? `演练下单已校验：${selectedSymbol} ${side} ${amt} USDT（未发送真实委托）`
          : `真实实盘委托已提交：${selectedSymbol} ${side} ${amt} USDT`,
      })
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setOrderBusy(false)
    }
  }

  const meta = CHANNEL_META[channel]
  const audit = nativeTrading?.factor_audit

  return (
    <div className="space-y-5">
      {/* ===================================================================== */}
      {/* SECTION 1: Unified Execution Channel Switcher (Paper == Live Engine)  */}
      {/* ===================================================================== */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-5">
        <div className="flex flex-wrap items-start justify-between gap-3 mb-4">
          <div>
            <div className="flex items-center gap-2">
              <Coins className="w-5 h-5 text-amber-400" />
              <h2 className="text-base font-semibold text-white">币安加密货币 · 统一模拟 / 实盘执行中心</h2>
              <span className="text-[11px] px-2 py-0.5 rounded-full border border-slate-700 bg-slate-800 text-slate-300">
                position_mgmt_trading v2.4.1
              </span>
            </div>
            <p className="text-xs text-slate-400 mt-1">
              模拟盘与实盘共用同一套原版沧浪亭引擎、77 项选币/仓位因子与仓位管理逻辑，唯一区别仅在于最终下单通道。
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span
              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border ${
                nativeTrading?.running
                  ? 'border-emerald-700/70 bg-emerald-950/60 text-emerald-300'
                  : 'border-slate-700 bg-slate-800/80 text-slate-400'
              }`}
            >
              <Activity className="w-3.5 h-3.5" />
              {nativeTrading?.running ? `引擎运行中 · PID ${nativeTrading.pid}` : '引擎未启动'}
            </span>
            <span
              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border ${
                liveStatus?.configured
                  ? 'border-emerald-700/70 bg-emerald-950/60 text-emerald-300'
                  : 'border-amber-700/60 bg-amber-950/40 text-amber-300'
              }`}
            >
              <KeyRound className="w-3.5 h-3.5" />
              {liveStatus?.configured ? '币安 API 已就绪' : '币安 API 未配置'}
            </span>
            <Link
              to="/backtest?market=crypto"
              className="px-2.5 py-1 rounded-lg border border-slate-700 text-slate-300 hover:bg-slate-800"
            >
              在线策略预览
            </Link>
            <button
              onClick={refreshAll}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-700 text-slate-300 hover:bg-slate-800"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              刷新
            </button>
          </div>
        </div>

        {/* 3-Channel Selector Cards */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          {(['simulate', 'debug', 'none'] as ExecutionChannel[]).map(ch => {
            const m = CHANNEL_META[ch]
            const active = channel === ch
            return (
              <button
                key={ch}
                type="button"
                onClick={() => {
                  setChannel(ch)
                  setFeedback(null)
                }}
                className={`text-left rounded-xl border p-3.5 transition-all ${
                  active
                    ? m.activeCard
                    : 'border-slate-800 bg-slate-950/60 text-slate-300 hover:border-slate-700 hover:bg-slate-900'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className={`text-sm font-semibold ${active ? 'text-white' : 'text-slate-200'}`}>
                    {m.label}
                  </span>
                  <span
                    className={`text-[11px] px-2 py-0.5 rounded-full border ${
                      active ? 'border-white/25 bg-black/25 text-white' : 'border-slate-700 bg-slate-900 text-slate-400'
                    }`}
                  >
                    {m.badge}
                  </span>
                </div>
                <p className="text-[11px] opacity-80 mt-1.5 leading-relaxed">{m.desc}</p>
              </button>
            )
          })}
        </div>

        {feedback && (
          <div
            className={`mt-4 flex items-center gap-2 rounded-lg border px-3.5 py-2.5 text-xs ${
              feedback.kind === 'ok'
                ? 'border-emerald-700/60 bg-emerald-950/40 text-emerald-200'
                : 'border-rose-700/60 bg-rose-950/40 text-rose-200'
            }`}
          >
            {feedback.kind === 'ok' ? (
              <CheckCircle2 className="w-4 h-4 shrink-0" />
            ) : (
              <AlertTriangle className="w-4 h-4 shrink-0" />
            )}
            <span>{feedback.text}</span>
          </div>
        )}
      </div>

      {/* ===================================================================== */}
      {/* SECTION 2: Unified Strategy, Position Mgmt & Native Engine Console    */}
      {/* ===================================================================== */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-white flex items-center gap-2">
              <ShieldCheck className={`w-4 h-4 ${meta.accent}`} />
              策略配置、仓位管理与原生引擎控制
            </h3>
            <p className="text-xs text-slate-400 mt-0.5">
              零修改直调原版 <code className="text-slate-200">position_mgmt_trading/startup.py</code>，选币因子与仓位管理因子启动前全量校验。
            </p>
          </div>
          {selectedPreset && (
            <div className="text-[11px] text-slate-400 bg-slate-950/70 border border-slate-800 rounded-lg px-3 py-1.5">
              选币因子 <span className="text-slate-200 font-medium">{selectedPreset.factor_list.length}</span> 个 ·
              过滤 <span className="text-slate-200 font-medium">{selectedPreset.filter_list.length + selectedPreset.filter_list_post.length}</span> 个 ·
              偏移 <span className="text-slate-200 font-medium">{selectedPreset.offset_count}</span>
            </div>
          )}
        </div>

        {/* Row 1: Strategy & Position Management Controls */}
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
          <div>
            <label className="block text-slate-400 mb-1">选币策略预设</label>
            <select
              value={presetId}
              onChange={e => setPresetId(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
            >
              {presets.map(p => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-slate-400 mb-1">K 线与调仓周期 (hold_period)</label>
            <select
              value={holdPeriod}
              onChange={e => setHoldPeriod(e.target.value as '1H' | '4H' | '1D')}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
            >
              <option value="1H">1H（1 小时线）</option>
              <option value="4H">4H（4 小时线）</option>
              <option value="1D">1D（日线）</option>
            </select>
          </div>

          <div>
            <label className="block text-slate-400 mb-1">账户总杠杆 (leverage)</label>
            <input
              type="number"
              min={0.1}
              max={5}
              step={0.1}
              value={engineLev}
              onChange={e => setEngineLev(Number(e.target.value) || 1)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
            />
          </div>

          <div>
            <label className="block text-slate-400 mb-1">仓位管理模式 (position_strategy)</label>
            <select
              value={positionStrategy}
              onChange={e => setPositionStrategy(e.target.value as 'FixedRatioStrategy' | 'RotationStrategy')}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
            >
              <option value="FixedRatioStrategy">FixedRatioStrategy（固定比例仓位）</option>
              <option value="RotationStrategy">RotationStrategy（因子轮动仓位）</option>
            </select>
          </div>
        </div>

        {/* Optional Rotation Factor row */}
        {positionStrategy === 'RotationStrategy' && (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3 rounded-lg border border-indigo-800/50 bg-indigo-950/25 p-3 text-xs">
            <div>
              <label className="block text-indigo-200 mb-1">仓位轮动因子 (rotation_factor)</label>
              <select
                value={rotationFactor}
                onChange={e => setRotationFactor(e.target.value)}
                className="w-full rounded-lg border border-indigo-700/60 bg-slate-950 px-3 py-2 text-slate-100"
              >
                <option value="PctChange">PctChange（涨跌幅动量）</option>
                <option value="Bias">Bias（均线乖离率）</option>
                <option value="Momentum">Momentum（区间动量）</option>
                <option value="Volatility">Volatility（波动率）</option>
              </select>
            </div>
            <div>
              <label className="block text-indigo-200 mb-1">轮动因子窗口参数 (rotation_param)</label>
              <input
                type="number"
                min={2}
                max={720}
                step={1}
                value={rotationParam}
                onChange={e => setRotationParam(Math.max(2, Number(e.target.value) || 24))}
                className="w-full rounded-lg border border-indigo-700/60 bg-slate-950 px-3 py-2 text-slate-100"
              />
            </div>
          </div>
        )}

        {/* Row 2: BMAC Local Realtime Data Center Path */}
        <div className="space-y-2 text-xs">
          <label className="block text-slate-400">
            本机 BMAC 实时数据中心目录 (<code className="text-slate-300">realtime_data_path</code>，需含{' '}
            <code className="text-slate-300">preprocess_1h_resample/</code> 与{' '}
            <code className="text-slate-300">exginfo/</code>)
          </label>
          <div className="flex flex-col sm:flex-row gap-2">
            <input
              type="text"
              value={rtPath}
              onChange={e => setRtPath(e.target.value)}
              placeholder="例如 D:\coin-realtime-data\data 或 /data/coin-realtime-data/data"
              className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100 font-mono text-xs"
            />
            <button
              type="button"
              onClick={handleCheckPath}
              disabled={rtChecking}
              className="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 text-slate-100 disabled:opacity-50"
            >
              <FolderSearch className="w-3.5 h-3.5" />
              {rtChecking ? '检测中...' : '检测数据中心目录'}
            </button>
          </div>
          {rtCheck && (
            <div
              className={`rounded-lg border px-3 py-2 text-[11px] ${
                rtCheck.ready
                  ? 'border-emerald-700/60 bg-emerald-950/35 text-emerald-200'
                  : 'border-amber-700/60 bg-amber-950/35 text-amber-200'
              }`}
            >
              {rtCheck.summary}
            </div>
          )}
        </div>

        {/* Real-trading confirmation guard (only when channel === 'none') */}
        {channel === 'none' && (
          <label className="flex items-start gap-2.5 rounded-lg border border-rose-800/70 bg-rose-950/30 p-3 text-xs text-rose-200 cursor-pointer">
            <input
              type="checkbox"
              checked={confirmRealTrading}
              onChange={e => setConfirmRealTrading(e.target.checked)}
              className="mt-0.5 rounded border-rose-600 bg-slate-950"
            />
            <span>
              <strong>真实资金风险确认：</strong>我已核对下方币安 API Key、策略预设与杠杆参数，确认以真实资金启动{' '}
              <code>is_simulate=&apos;none&apos;</code> 实盘执行。
            </span>
          </label>
        )}

        {/* Action Bar */}
        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={handleStartEngine}
              disabled={engineBusy || nativeTrading?.running}
              className={`inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-medium transition-colors disabled:opacity-50 ${meta.btnClass}`}
            >
              <Play className="w-3.5 h-3.5" />
              {engineBusy ? '启动中...' : meta.startLabel}
            </button>
            <button
              type="button"
              onClick={handleStopEngine}
              disabled={engineBusy || !nativeTrading?.running}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-medium border border-slate-700 bg-slate-800 hover:bg-slate-700 text-slate-200 disabled:opacity-40"
            >
              <Square className="w-3.5 h-3.5" />
              停止进程
            </button>
            <button
              type="button"
              onClick={handleRefreshLogs}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg text-xs border border-slate-700 text-slate-300 hover:bg-slate-800"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              刷新日志
            </button>
          </div>

          {audit && (
            <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
              <span
                className={`px-2 py-0.5 rounded-full border ${
                  audit.all_present
                    ? 'border-emerald-700/60 bg-emerald-950/40 text-emerald-300'
                    : 'border-rose-700/60 bg-rose-950/40 text-rose-300'
                }`}
              >
                {audit.all_present ? '因子零遗漏校验通过' : `缺失 ${(audit.missing_items?.length ?? 0)} 项`}
              </span>
              <span className="px-2 py-0.5 rounded-full border border-slate-700 bg-slate-950 text-slate-300">
                选币因子 {(audit.coin_factors?.length ?? 0)}
              </span>
              <span className="px-2 py-0.5 rounded-full border border-slate-700 bg-slate-950 text-slate-300">
                仓位因子 {(audit.position_factors?.length ?? 0)}
              </span>
            </div>
          )}
        </div>

        {/* Live Subprocess Log Viewer */}
        <div className="rounded-lg border border-slate-800 bg-slate-950 overflow-hidden">
          <div className="flex items-center justify-between px-3 py-1.5 border-b border-slate-800 text-[11px] text-slate-400">
            <span className="inline-flex items-center gap-1.5">
              <Terminal className="w-3.5 h-3.5 text-slate-500" />
              原生引擎实时日志（运行中每 3 秒自动刷新）
            </span>
            <span>
              {nativeTrading?.started_at ? `最近启动：${nativeTrading.started_at.slice(0, 19).replace('T', ' ')} UTC` : '尚未启动'}
              {nativeTrading?.exit_code !== null && nativeTrading?.exit_code !== undefined
                ? ` · 退出码 ${nativeTrading.exit_code}`
                : ''}
            </span>
          </div>
          <pre className="p-3 text-[11px] leading-relaxed text-slate-300 font-mono max-h-60 overflow-y-auto whitespace-pre-wrap">
            {nativeTrading?.logs_tail?.trim() || '暂无日志。请先配置并检测本机 BMAC 数据中心目录，然后点击上方启动按钮。'}
          </pre>
        </div>
      </div>

      {/* ===================================================================== */}
      {/* SECTION 3: Context-Matched Account Monitor & Collapsible Manual Order */}
      {/* ===================================================================== */}
      {channel === 'none' ? (
        <div className="space-y-4">
          <BinanceApiSettingsCard />

          {/* Collapsible Emergency Manual Order for Live Mode */}
          <div className="rounded-xl border border-slate-800 bg-slate-900/90 overflow-hidden">
            <button
              type="button"
              onClick={() => setShowLiveManual(v => !v)}
              className="w-full flex items-center justify-between px-5 py-3.5 text-left hover:bg-slate-800/50 transition-colors"
            >
              <div>
                <div className="text-sm font-medium text-white">手动应急下单面板（支持 Dry-Run 演练）</div>
                <div className="text-xs text-slate-400 mt-0.5">
                  仅用于人工应急调仓或校验币安 API 签名；日常策略执行请使用上方统一原生引擎。
                </div>
              </div>
              {showLiveManual ? (
                <ChevronUp className="w-4 h-4 text-slate-400" />
              ) : (
                <ChevronDown className="w-4 h-4 text-slate-400" />
              )}
            </button>

            {showLiveManual && (
              <div className="border-t border-slate-800 p-5 space-y-4 text-xs">
                <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
                  <div>
                    <label className="block text-slate-400 mb-1">市场</label>
                    <select
                      value={marketType}
                      onChange={e => setMarketType(e.target.value as 'swap' | 'spot')}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
                    >
                      <option value="swap">U 本位永续</option>
                      <option value="spot">现货</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-slate-400 mb-1">交易对</label>
                    <select
                      value={selectedSymbol}
                      onChange={e => setSelectedSymbol(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
                    >
                      {(tickers.length ? tickers : [{ symbol: 'BTC-USDT', last_price: 0 }]).map(t => (
                        <option key={t.symbol} value={t.symbol}>
                          {t.symbol} {t.last_price ? `($${t.last_price})` : ''}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="block text-slate-400 mb-1">方向</label>
                    <div className="grid grid-cols-2 gap-1.5">
                      <button
                        type="button"
                        onClick={() => setSide('BUY')}
                        className={`py-2 rounded-lg font-medium ${
                          side === 'BUY' ? 'bg-emerald-600 text-white' : 'bg-slate-950 border border-slate-700 text-slate-300'
                        }`}
                      >
                        买入 / 做多
                      </button>
                      <button
                        type="button"
                        onClick={() => setSide('SELL')}
                        className={`py-2 rounded-lg font-medium ${
                          side === 'SELL' ? 'bg-rose-600 text-white' : 'bg-slate-950 border border-slate-700 text-slate-300'
                        }`}
                      >
                        卖出 / 做空
                      </button>
                    </div>
                  </div>
                  <div>
                    <label className="block text-slate-400 mb-1">金额 (USDT)</label>
                    <input
                      type="number"
                      min={10}
                      step={50}
                      value={notionalUsdt}
                      onChange={e => setNotionalUsdt(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
                    />
                  </div>
                  <div>
                    <label className="block text-slate-400 mb-1">委托类型</label>
                    <select
                      value={orderType}
                      onChange={e => setOrderType(e.target.value as 'MARKET' | 'LIMIT')}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
                    >
                      <option value="MARKET">市价单 (MARKET)</option>
                      <option value="LIMIT">限价单 (LIMIT)</option>
                    </select>
                  </div>
                </div>

                {orderType === 'LIMIT' && (
                  <div className="max-w-xs">
                    <label className="block text-slate-400 mb-1">限价价格 (USDT)</label>
                    <input
                      type="number"
                      step="any"
                      value={limitPrice}
                      onChange={e => setLimitPrice(e.target.value)}
                      placeholder={activeTicker ? String(activeTicker.last_price) : '输入价格'}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
                    />
                  </div>
                )}

                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex flex-wrap items-center gap-4">
                    <label className="inline-flex items-center gap-2 text-slate-300 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={dryRun}
                        onChange={e => setDryRun(e.target.checked)}
                      />
                      <span>Dry-Run 演练（仅预检，不发真实委托）</span>
                    </label>
                    {marketType === 'swap' && (
                      <label className="inline-flex items-center gap-2 text-slate-300 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={reduceOnly}
                          onChange={e => setReduceOnly(e.target.checked)}
                        />
                        <span>只减仓 (Reduce-Only)</span>
                      </label>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={handlePlaceLiveOrder}
                    disabled={orderBusy}
                    className={`px-4 py-2 rounded-lg font-medium text-white disabled:opacity-50 ${
                      dryRun ? 'bg-sky-600 hover:bg-sky-500' : 'bg-rose-600 hover:bg-rose-500'
                    }`}
                  >
                    {orderBusy ? '提交中...' : dryRun ? '执行演练校验' : '提交真实委托'}
                  </button>
                </div>

                {livePreview && (
                  <pre className="rounded-lg border border-slate-800 bg-slate-950 p-3 text-[11px] text-slate-300 overflow-x-auto">
                    {JSON.stringify(livePreview, null, 2)}
                  </pre>
                )}
              </div>
            )}
          </div>
        </div>
      ) : (
        /* Paper / Debug Account Monitor */
        <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <Wallet className="w-4 h-4 text-emerald-400" />
              <h3 className="text-sm font-semibold text-white">模拟账户持仓与成交明细</h3>
            </div>
            <div className="flex items-center gap-2 text-xs">
              <div className="inline-flex rounded-lg border border-slate-800 bg-slate-950 p-0.5">
                {([
                  ['positions', `持仓 (${summary?.positions.length ?? 0})`],
                  ['trades', `成交 (${summary?.trades.length ?? 0})`],
                  ['manual', '手动练习下单'],
                ] as const).map(([tab, label]) => (
                  <button
                    key={tab}
                    type="button"
                    onClick={() => setPaperTab(tab)}
                    className={`px-3 py-1 rounded-md transition-colors ${
                      paperTab === tab ? 'bg-slate-800 text-white font-medium' : 'text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <button
                type="button"
                onClick={handleResetPaper}
                disabled={orderBusy}
                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-700 text-slate-300 hover:bg-slate-800 disabled:opacity-50"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                重置 10,000 USDT
              </button>
            </div>
          </div>

          {/* 4-Card Paper KPI Strip */}
          {summary && (
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
              <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                <div className="text-[11px] text-slate-400">账户总权益</div>
                <div className="text-base font-semibold text-white mt-0.5">
                  ${summary.equity_usdt.toLocaleString(undefined, { maximumFractionDigits: 2 })}
                </div>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                <div className="text-[11px] text-slate-400">可用保证金 (USDT)</div>
                <div className="text-base font-semibold text-slate-100 mt-0.5">
                  ${summary.cash_usdt.toLocaleString(undefined, { maximumFractionDigits: 2 })}
                </div>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                <div className="text-[11px] text-slate-400">浮动盈亏</div>
                <div
                  className={`text-base font-semibold mt-0.5 ${
                    summary.unrealized_pnl_usdt >= 0 ? 'text-emerald-400' : 'text-rose-400'
                  }`}
                >
                  {summary.unrealized_pnl_usdt >= 0 ? '+' : ''}
                  {summary.unrealized_pnl_usdt.toFixed(2)} USDT
                </div>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                <div className="text-[11px] text-slate-400">累计收益率</div>
                <div
                  className={`text-base font-semibold mt-0.5 ${
                    summary.total_return_pct >= 0 ? 'text-emerald-400' : 'text-rose-400'
                  }`}
                >
                  {summary.total_return_pct >= 0 ? '+' : ''}
                  {summary.total_return_pct.toFixed(2)}%
                </div>
              </div>
            </div>
          )}

          {/* Tab Body */}
          {paperTab === 'positions' && (
            <div className="overflow-x-auto">
              {!summary?.positions.length ? (
                <div className="text-center py-8 text-xs text-slate-500">
                  当前无模拟持仓。启动上方「原版模拟盘」后，系统将按所选策略与仓位管理自动调仓。
                </div>
              ) : (
                <table className="w-full text-xs text-left">
                  <thead className="text-slate-400 border-b border-slate-800">
                    <tr>
                      <th className="py-2 pr-3">交易对</th>
                      <th className="py-2 px-3">方向</th>
                      <th className="py-2 px-3 text-right">数量</th>
                      <th className="py-2 px-3 text-right">开仓均价</th>
                      <th className="py-2 px-3 text-right">最新价</th>
                      <th className="py-2 px-3 text-right">浮盈 (USDT)</th>
                      <th className="py-2 pl-3 text-right">操作</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {summary.positions.map(pos => (
                      <tr key={`${pos.symbol}-${pos.market_type}-${pos.side}`}>
                        <td className="py-2.5 pr-3 font-medium text-slate-100">
                          {pos.symbol}{' '}
                          <span className="text-[10px] text-slate-500 uppercase">{pos.market_type}</span>
                        </td>
                        <td className="py-2.5 px-3">
                          <span
                            className={`inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded text-[11px] ${
                              pos.side === 'LONG'
                                ? 'bg-emerald-950 text-emerald-300'
                                : 'bg-rose-950 text-rose-300'
                            }`}
                          >
                            {pos.side === 'LONG' ? (
                              <ArrowUpRight className="w-3 h-3" />
                            ) : (
                              <ArrowDownRight className="w-3 h-3" />
                            )}
                            {pos.side} {pos.leverage}x
                          </span>
                        </td>
                        <td className="py-2.5 px-3 text-right font-mono text-slate-200">{pos.qty}</td>
                        <td className="py-2.5 px-3 text-right font-mono text-slate-300">${pos.avg_entry}</td>
                        <td className="py-2.5 px-3 text-right font-mono text-slate-200">${pos.mark_price}</td>
                        <td
                          className={`py-2.5 px-3 text-right font-mono ${
                            pos.unrealized_pnl_usdt >= 0 ? 'text-emerald-400' : 'text-rose-400'
                          }`}
                        >
                          {pos.unrealized_pnl_usdt >= 0 ? '+' : ''}
                          {pos.unrealized_pnl_usdt.toFixed(2)} ({pos.unrealized_pnl_pct.toFixed(2)}%)
                        </td>
                        <td className="py-2.5 pl-3 text-right">
                          <button
                            type="button"
                            onClick={() => handleClosePosition(pos.symbol, pos.side, pos.qty, pos.market_type)}
                            disabled={orderBusy}
                            className="px-2 py-1 rounded border border-slate-700 text-slate-300 hover:bg-slate-800"
                          >
                            平仓
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}

          {paperTab === 'trades' && (
            <div className="overflow-x-auto">
              {!summary?.trades.length ? (
                <div className="text-center py-8 text-xs text-slate-500">暂无模拟成交记录。</div>
              ) : (
                <table className="w-full text-xs text-left">
                  <thead className="text-slate-400 border-b border-slate-800">
                    <tr>
                      <th className="py-2 pr-3">时间</th>
                      <th className="py-2 px-3">交易对</th>
                      <th className="py-2 px-3">方向</th>
                      <th className="py-2 px-3 text-right">成交价</th>
                      <th className="py-2 px-3 text-right">金额 (USDT)</th>
                      <th className="py-2 pl-3">备注</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {summary.trades.slice(0, 30).map(tr => (
                      <tr key={tr.id}>
                        <td className="py-2 pr-3 text-slate-400 font-mono">{tr.time.slice(0, 19).replace('T', ' ')}</td>
                        <td className="py-2 px-3 text-slate-100 font-medium">{tr.symbol}</td>
                        <td className={`py-2 px-3 font-medium ${tr.side === 'BUY' ? 'text-emerald-400' : 'text-rose-400'}`}>
                          {tr.side}
                        </td>
                        <td className="py-2 px-3 text-right font-mono text-slate-200">${tr.price}</td>
                        <td className="py-2 px-3 text-right font-mono text-slate-200">${tr.notional_usdt.toFixed(2)}</td>
                        <td className="py-2 pl-3 text-slate-400">{tr.note || '-'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}

          {paperTab === 'manual' && (
            <div className="grid grid-cols-1 md:grid-cols-5 gap-3 text-xs pt-1">
              <div>
                <label className="block text-slate-400 mb-1">市场</label>
                <select
                  value={marketType}
                  onChange={e => setMarketType(e.target.value as 'swap' | 'spot')}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
                >
                  <option value="swap">U 本位永续</option>
                  <option value="spot">现货</option>
                </select>
              </div>
              <div>
                <label className="block text-slate-400 mb-1">交易对</label>
                <select
                  value={selectedSymbol}
                  onChange={e => setSelectedSymbol(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
                >
                  {(tickers.length ? tickers : [{ symbol: 'BTC-USDT', last_price: 0 }]).map(t => (
                    <option key={t.symbol} value={t.symbol}>
                      {t.symbol} {t.last_price ? `($${t.last_price})` : ''}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-slate-400 mb-1">方向</label>
                <div className="grid grid-cols-2 gap-1.5">
                  <button
                    type="button"
                    onClick={() => setSide('BUY')}
                    className={`py-2 rounded-lg font-medium ${
                      side === 'BUY' ? 'bg-emerald-600 text-white' : 'bg-slate-950 border border-slate-700 text-slate-300'
                    }`}
                  >
                    买入
                  </button>
                  <button
                    type="button"
                    onClick={() => setSide('SELL')}
                    className={`py-2 rounded-lg font-medium ${
                      side === 'SELL' ? 'bg-rose-600 text-white' : 'bg-slate-950 border border-slate-700 text-slate-300'
                    }`}
                  >
                    卖出
                  </button>
                </div>
              </div>
              <div>
                <label className="block text-slate-400 mb-1">金额 (USDT) / 杠杆</label>
                <div className="flex gap-1.5">
                  <input
                    type="number"
                    min={10}
                    step={50}
                    value={notionalUsdt}
                    onChange={e => setNotionalUsdt(e.target.value)}
                    className="w-2/3 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-slate-100"
                  />
                  <input
                    type="number"
                    min={1}
                    max={20}
                    value={manualLev}
                    onChange={e => setManualLev(e.target.value)}
                    disabled={marketType === 'spot'}
                    className="w-1/3 rounded-lg border border-slate-700 bg-slate-950 px-2 py-2 text-slate-100 disabled:opacity-40"
                    title="杠杆倍数"
                  />
                </div>
              </div>
              <div className="flex items-end">
                <button
                  type="button"
                  onClick={handlePlacePaperOrder}
                  disabled={orderBusy}
                  className="w-full py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-medium disabled:opacity-50"
                >
                  {orderBusy ? '提交中...' : '模拟市价下单'}
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
