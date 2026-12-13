import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  CheckCircle2,
  Coins,
  RefreshCw,
  RotateCcw,
  KeyRound,
  ShieldCheck,
  Wallet,
} from 'lucide-react'
import {
  binanceCryptoApi,
  type CryptoLiveStatus,
  type CryptoPaperSummary,
  type CryptoPreset,
  type CryptoSchedulerStatus,
  type CryptoTickerItem,
  type NativePathCheckResult,
  type NativeTradingStatus,
} from '@/api/binanceCryptoApi'
import { BinanceApiSettingsCard } from '@/components/binance/BinanceApiSettingsCard'

interface Props {
  defaultMode?: 'paper' | 'live'
}

export function CryptoPaperAndTradePanel({ defaultMode = 'paper' }: Props) {
  const [mode, setMode] = useState<'paper' | 'live'>(defaultMode)
  const [showApiCard, setShowApiCard] = useState(defaultMode === 'live')
  const [marketType, setMarketType] = useState<'swap' | 'spot'>('swap')
  const [tickers, setTickers] = useState<CryptoTickerItem[]>([])
  const [tickerSource, setTickerSource] = useState('')
  const [tickerWarnings, setTickerWarnings] = useState<string[]>([])
  const [search, setSearch] = useState('')
  const [selectedSymbol, setSelectedSymbol] = useState('BTC-USDT')

  // Paper state
  const [summary, setSummary] = useState<CryptoPaperSummary | null>(null)
  const [liveStatus, setLiveStatus] = useState<CryptoLiveStatus | null>(null)

  // Order ticket state
  const [side, setSide] = useState<'BUY' | 'SELL'>('BUY')
  const [notionalUsdt, setNotionalUsdt] = useState('1000')
  const [leverage, setLeverage] = useState('1')
  const [reduceOnly, setReduceOnly] = useState(false)
  const [dryRun, setDryRun] = useState(true)
  const [orderType, setOrderType] = useState<'MARKET' | 'LIMIT'>('MARKET')
  const [limitPrice, setLimitPrice] = useState('')

  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null)
  const [livePreview, setLivePreview] = useState<Record<string, unknown> | null>(null)
  const [presets, setPresets] = useState<CryptoPreset[]>([])
  const [sched, setSched] = useState<CryptoSchedulerStatus | null>(null)
  const [schedBusy, setSchedBusy] = useState(false)

  // Native Quantclass position_mgmt_trading v2.4.1 (startup.py) subprocess state
  const [nativeTrading, setNativeTrading] = useState<NativeTradingStatus | null>(null)
  const [nativeRtPath, setNativeRtPath] = useState('D:\\coin-realtime-data\\data')
  const [nativeRtCheck, setNativeRtCheck] = useState<NativePathCheckResult | null>(null)
  const [nativeRtChecking, setNativeRtChecking] = useState(false)
  const [nativeSimMode, setNativeSimMode] = useState<'debug' | 'simulate' | 'none'>('debug')
  const [nativeTradingPreset, setNativeTradingPreset] = useState('crypto_82694_qinyueyin')
  const [nativeTradingHold, setNativeTradingHold] = useState<'1H' | '4H' | '1D'>('1H')
  const [nativeTradingLev, setNativeTradingLev] = useState(1.0)
  const [confirmRealTrading, setConfirmRealTrading] = useState(false)
  const [nativeTradingBusy, setNativeTradingBusy] = useState(false)

  const refreshAll = useCallback(async () => {
    try {
      const [tRes, pRes, lRes, prRes, scRes, ntRes] = await Promise.all([
        binanceCryptoApi.getTickers(marketType),
        binanceCryptoApi.getPaperSummary(),
        binanceCryptoApi.getLiveStatus(),
        binanceCryptoApi.getPresets(),
        binanceCryptoApi.getSchedulerStatus(),
        binanceCryptoApi.getNativeTradingStatus(),
      ])
      setTickers(tRes.tickers)
      setTickerSource(tRes.source)
      setTickerWarnings(tRes.warnings || [])
      setSummary(pRes)
      setLiveStatus(lRes)
      setPresets(prRes.presets)
      setSched(scRes)
      setNativeTrading(ntRes)
      if (ntRes.realtime_data_path) setNativeRtPath(ntRes.realtime_data_path)
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    }
  }, [marketType])

  useEffect(() => {
    refreshAll()
  }, [refreshAll])

  const filteredTickers = useMemo(() => {
    const q = search.trim().toUpperCase()
    if (!q) return tickers
    return tickers.filter(t => t.symbol.includes(q) || t.raw_symbol.includes(q))
  }, [tickers, search])

  const activeTicker = useMemo(
    () => tickers.find(t => t.symbol === selectedSymbol) || tickers[0] || null,
    [tickers, selectedSymbol],
  )

  const handlePlacePaperOrder = async () => {
    setBusy(true)
    setFeedback(null)
    try {
      const amt = Number(notionalUsdt)
      if (!Number.isFinite(amt) || amt <= 0) {
        throw new Error('请输入大于 0 的下单金额 (USDT)')
      }
      const res = await binanceCryptoApi.placePaperOrder({
        symbol: selectedSymbol,
        market_type: marketType,
        side,
        notional_usdt: amt,
        leverage: marketType === 'swap' ? Math.max(1, Number(leverage) || 1) : 1,
        reduce_only: marketType === 'swap' ? reduceOnly : false,
        note: `Web ${marketType === 'swap' ? 'U本位合约' : '现货'} 模拟下单`,
      })
      setSummary(res.summary)
      setFeedback({
        kind: 'ok',
        text: `已成交：${res.trade.side} ${res.trade.symbol} ${res.trade.qty} @ ${res.trade.price}（金额 ${res.trade.notional_usdt} USDT，手续费 ${res.trade.fee_usdt} USDT）`,
      })
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setBusy(false)
    }
  }

  const handleClosePosition = async (symbol: string, posSide: 'LONG' | 'SHORT', qty: number, mkt: 'swap' | 'spot') => {
    setBusy(true)
    setFeedback(null)
    try {
      const closeSide = posSide === 'LONG' ? 'SELL' : 'BUY'
      const res = await binanceCryptoApi.placePaperOrder({
        symbol,
        market_type: mkt,
        side: closeSide,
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
      setBusy(false)
    }
  }

  const handleResetPaper = async () => {
    setBusy(true)
    setFeedback(null)
    try {
      const res = await binanceCryptoApi.resetPaper(10000)
      setSummary(res)
      setFeedback({ kind: 'ok', text: '加密货币 24×7 模拟盘已重置为 10,000 USDT。' })
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setBusy(false)
    }
  }

  const handlePlaceLiveOrder = async () => {
    setBusy(true)
    setFeedback(null)
    setLivePreview(null)
    try {
      const amt = Number(notionalUsdt)
      if (!Number.isFinite(amt) || amt <= 0) {
        throw new Error('请输入大于 0 的下单金额 (USDT)')
      }
      const res = await binanceCryptoApi.placeLiveOrder({
        symbol: selectedSymbol,
        market_type: marketType,
        side,
        order_type: orderType,
        quote_order_qty: amt,
        price: orderType === 'LIMIT' ? Number(limitPrice) || undefined : undefined,
        leverage: marketType === 'swap' ? Math.max(1, Math.round(Number(leverage) || 1)) : 1,
        reduce_only: marketType === 'swap' ? reduceOnly : false,
        dry_run: dryRun,
      })
      setLivePreview(res)
      setFeedback({
        kind: 'ok',
        text: dryRun
          ? `实盘预演通过（未真实发送）：${selectedSymbol} ${side} 约 ${amt} USDT`
          : `实盘订单已提交至币安交易所（${selectedSymbol} ${side}）`,
      })
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setBusy(false)
    }
  }


  const handleUpdateScheduler = async (patch: {
    enabled?: boolean
    mode?: 'paper' | 'dry_run' | 'live'
    preset_id?: string
    interval?: '1h' | '4h' | '1d'
    interval_hours?: number
    leverage?: number
    allow_live_orders?: boolean
  }) => {
    setSchedBusy(true)
    setFeedback(null)
    try {
      const st = await binanceCryptoApi.updateSchedulerConfig(patch)
      setSched(st)
      setFeedback({ kind: 'ok', text: st.last_message || '24×7 自动调仓调度器配置已更新' })
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setSchedBusy(false)
    }
  }

  const handleRunSchedulerNow = async () => {
    setSchedBusy(true)
    setFeedback(null)
    try {
      const res = await binanceCryptoApi.runSchedulerNow()
      setSched(res.status)
      await refreshAll()
      setFeedback({
        kind: res.log.status === 'OK' ? 'ok' : 'err',
        text: `定时调仓立即执行完成：${res.log.detail}`,
      })
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setSchedBusy(false)
    }
  }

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

  const handleCheckNativeRtPath = async () => {
    setNativeRtChecking(true)
    setFeedback(null)
    try {
      const res = await binanceCryptoApi.checkNativePath(nativeRtPath, 'trading')
      setNativeRtCheck(res)
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setNativeRtChecking(false)
    }
  }

  const handleStartNativeTrading = async () => {
    setNativeTradingBusy(true)
    setFeedback(null)
    try {
      const st = await binanceCryptoApi.startNativeTrading({
        realtime_data_path: nativeRtPath,
        is_simulate: nativeSimMode,
        exchange_name: 'binance',
        preset_id: nativeTradingPreset,
        hold_period: nativeTradingHold,
        leverage: nativeTradingLev,
        confirm_real_trading: confirmRealTrading,
      })
      setNativeTrading(st)
      setFeedback({
        kind: 'ok',
        text: `原生沧浪亭实盘引擎 (position_mgmt_trading/startup.py) 已启动（模式: ${st.is_simulate}，PID: ${st.pid ?? '-'}）`,
      })
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setNativeTradingBusy(false)
    }
  }

  const handleStopNativeTrading = async () => {
    setNativeTradingBusy(true)
    setFeedback(null)
    try {
      const st = await binanceCryptoApi.stopNativeTrading()
      setNativeTrading(st)
      setFeedback({ kind: 'ok', text: '原生沧浪亭实盘引擎进程已停止。' })
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setNativeTradingBusy(false)
    }
  }

  const handleRefreshNativeTrading = async () => {
    try {
      const st = await binanceCryptoApi.getNativeTradingStatus()
      setNativeTrading(st)
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    }
  }


  return (
    <div className="space-y-4">
      {/* Top Header & Mode Switch */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-emerald-500/30 bg-emerald-500/5 p-4">
        <div className="flex items-start gap-3">
          <div className="rounded-lg bg-emerald-500/15 p-2 text-emerald-400">
            <Coins className="h-5 w-5" />
          </div>
          <div>
            <h2 className="text-sm font-semibold text-foreground">
              币安加密货币 24×7 交易中心（现货 Spot + U 本位永续合约 Swap · 支持多空与纯空）
            </h2>
            <p className="mt-0.5 text-xs text-secondary">
              直连币安实时行情报价（{tickerSource || '连接中'}），可一键承接「回测 → 币安加密货币 · 多因子」生成的目标多空权重。
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex rounded-btn border border-border bg-base p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setMode('paper')}
              className={`rounded px-2.5 py-1 font-medium ${
                mode === 'paper' ? 'bg-emerald-600 text-white' : 'text-secondary hover:text-foreground'
              }`}
            >
              24×7 模拟盘
            </button>
            <button
              type="button"
              onClick={() => setMode('live')}
              className={`rounded px-2.5 py-1 font-medium ${
                mode === 'live' ? 'bg-amber-600 text-white' : 'text-secondary hover:text-foreground'
              }`}
            >
              实盘下单 (API)
            </button>
          </div>
          <button
            type="button"
            onClick={() => setShowApiCard(v => !v)}
            className={`inline-flex items-center gap-1 rounded-btn border px-2.5 py-1.5 text-xs font-medium ${
              showApiCard
                ? 'border-amber-500/60 bg-amber-500/15 text-amber-300'
                : 'border-border bg-surface text-amber-300 hover:border-amber-500/50'
            }`}
          >
            <KeyRound className="h-3.5 w-3.5" />
            {showApiCard ? '收起币安 API & 账户' : '币安 API 设置 & 账户'}
          </button>
          <Link
            to="/backtest?market=crypto"
            className="rounded-btn border border-border bg-surface px-2.5 py-1.5 text-xs text-secondary hover:text-foreground"
          >
            去多因子回测 →
          </Link>
          <button
            type="button"
            onClick={refreshAll}
            className="inline-flex items-center gap-1 rounded-btn border border-border bg-surface px-2.5 py-1.5 text-xs text-secondary hover:text-foreground"
          >
            <RefreshCw className="h-3.5 w-3.5" /> 刷新
          </button>
        </div>
      </div>

      {showApiCard && <BinanceApiSettingsCard />}

      {/* Native Quantclass Live Trading Engine Card (position_mgmt_trading v2.4.1 / startup.py) */}
      <div className="space-y-3 rounded-lg border border-amber-500/40 bg-surface p-4 text-xs">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-foreground">
              原生沧浪亭实盘引擎（直调原版 <code className="font-mono text-amber-400">position_mgmt_trading/startup.py</code> v2.4.1）
            </h3>
            <p className="mt-0.5 text-[11px] leading-5 text-secondary">
              零修改原框架，以本机独立子进程直接启动你上传的原版沧浪亭实盘框架（自动注入币安 API 密钥与全部 75 个因子），直读本机实时数据中心目录（
              <code className="font-mono">realtime_data_path</code>），默认 <code className="font-mono">debug</code> 安全预演不下单。
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`rounded px-2 py-0.5 text-[11px] font-semibold ${
                nativeTrading?.running
                  ? 'bg-emerald-500/15 text-emerald-400'
                  : 'bg-elevated text-secondary'
              }`}
            >
              {nativeTrading?.running ? `运行中 (PID ${nativeTrading.pid})` : '未启动'}
            </span>
            <button
              type="button"
              onClick={handleRefreshNativeTrading}
              className="rounded-btn border border-border bg-base px-2.5 py-1 text-[11px] text-secondary hover:text-foreground"
            >
              刷新日志
            </button>
            {nativeTrading?.running ? (
              <button
                type="button"
                disabled={nativeTradingBusy}
                onClick={handleStopNativeTrading}
                className="rounded-btn bg-rose-600 px-3 py-1 text-[11px] font-semibold text-white hover:bg-rose-500 disabled:opacity-50"
              >
                {nativeTradingBusy ? '停止中…' : '停止实盘进程'}
              </button>
            ) : (
              <button
                type="button"
                disabled={
                  nativeTradingBusy ||
                  !nativeRtPath.trim() ||
                  (nativeSimMode === 'none' && !confirmRealTrading)
                }
                onClick={handleStartNativeTrading}
                className="rounded-btn bg-amber-600 px-3 py-1 text-[11px] font-semibold text-white hover:bg-amber-500 disabled:opacity-50"
              >
                {nativeTradingBusy ? '启动中…' : '启动原生 startup.py'}
              </button>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-end gap-2 rounded-lg border border-border bg-base/60 p-2.5">
          <label className="min-w-[260px] flex-1 space-y-1">
            <span className="text-secondary">
              本机实时数据目录（<code className="font-mono">realtime_data_path</code>，本机直读）
            </span>
            <input
              type="text"
              value={nativeRtPath}
              onChange={e => setNativeRtPath(e.target.value)}
              placeholder="例如 D:\coin-realtime-data\data"
              className="w-full rounded border border-border bg-base px-2.5 py-1.5 font-mono text-foreground"
            />
          </label>
          <button
            type="button"
            disabled={nativeRtChecking}
            onClick={handleCheckNativeRtPath}
            className="rounded-btn border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-xs font-medium text-amber-300 hover:bg-amber-500/20 disabled:opacity-50"
          >
            {nativeRtChecking ? '检测中…' : '检测路径'}
          </button>
        </div>

        {nativeRtCheck && (
          <div
            className={`rounded border px-2.5 py-1.5 text-[11px] ${
              nativeRtCheck.exists
                ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                : 'border-rose-500/40 bg-rose-500/10 text-rose-300'
            }`}
          >
            {nativeRtCheck.summary}
          </div>
        )}

        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-5">
          <label className="space-y-1">
            <span className="text-secondary">原版实盘模式 (is_simulate)</span>
            <select
              value={nativeSimMode}
              onChange={e => {
                const v = e.target.value as 'debug' | 'simulate' | 'none'
                setNativeSimMode(v)
                if (v !== 'none') setConfirmRealTrading(false)
              }}
              className="w-full rounded border border-border bg-base px-2 py-1.5 text-foreground"
            >
              <option value="debug">debug（安全预演 · 仅打印目标单不下单）</option>
              <option value="simulate">simulate（本地模拟撮合）</option>
              <option value="none">none（币安真实实盘下单 · 高风险）</option>
            </select>
          </label>
          <label className="space-y-1 lg:col-span-2">
            <span className="text-secondary">执行策略预设</span>
            <select
              value={nativeTradingPreset}
              onChange={e => setNativeTradingPreset(e.target.value)}
              className="w-full rounded border border-border bg-base px-2 py-1.5 text-foreground"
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
              value={nativeTradingHold}
              onChange={e => setNativeTradingHold(e.target.value as '1H' | '4H' | '1D')}
              className="w-full rounded border border-border bg-base px-2 py-1.5 text-foreground"
            >
              <option value="1H">1H（小时线）</option>
              <option value="4H">4H（4小时）</option>
              <option value="1D">1D（日线）</option>
            </select>
          </label>
          <label className="space-y-1">
            <span className="text-secondary">实盘总杠杆</span>
            <input
              type="number"
              step="0.1"
              min="0.1"
              max="5"
              value={nativeTradingLev}
              onChange={e => setNativeTradingLev(Number(e.target.value) || 1)}
              className="w-full rounded border border-border bg-base px-2 py-1.5 text-foreground"
            />
          </label>
        </div>

        {nativeSimMode === 'none' && (
          <label className="inline-flex items-center gap-2 rounded border border-rose-500/40 bg-rose-500/10 px-2.5 py-1.5 text-[11px] text-rose-300">
            <input
              type="checkbox"
              checked={confirmRealTrading}
              onChange={e => setConfirmRealTrading(e.target.checked)}
            />
            我已确认将向币安交易所发送真实资金订单（已核对上方 API 密钥、本机实时数据与杠杆参数）
          </label>
        )}

        {nativeTrading?.logs_tail && (
          <div>
            <div className="mb-1 text-[11px] text-secondary">原版 position_mgmt_trading 实时日志（尾部）</div>
            <pre className="max-h-48 overflow-auto rounded border border-border bg-black/50 p-2.5 font-mono text-[11px] leading-4 text-emerald-300/90 whitespace-pre-wrap">
              {nativeTrading.logs_tail}
            </pre>
          </div>
        )}
      </div>

      {tickerWarnings.length > 0 && (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-300">
          提示：{tickerWarnings.join('；')}
        </div>
      )}

      {/* Paper Account KPI Strip */}
      {mode === 'paper' && summary && (
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4 lg:grid-cols-6">
          <div className="rounded-lg border border-border bg-surface p-3">
            <div className="text-[11px] text-secondary">模拟总权益 (USDT)</div>
            <div className="mt-1 font-mono text-base font-semibold text-foreground">
              {summary.equity_usdt.toLocaleString(undefined, { minimumFractionDigits: 2 })}
            </div>
            <div className={`text-[11px] ${summary.total_return_pct >= 0 ? 'text-emerald-400' : 'text-rose-400'}`}>
              {summary.total_return_pct >= 0 ? '+' : ''}
              {summary.total_return_pct}%
            </div>
          </div>
          <div className="rounded-lg border border-border bg-surface p-3">
            <div className="text-[11px] text-secondary">可用保证金 / 现金</div>
            <div className="mt-1 font-mono text-base font-semibold text-foreground">
              {summary.available_margin_usdt.toLocaleString(undefined, { minimumFractionDigits: 2 })}
            </div>
            <div className="text-[11px] text-muted">已用 {summary.used_margin_usdt.toFixed(2)} USDT</div>
          </div>
          <div className="rounded-lg border border-border bg-surface p-3">
            <div className="text-[11px] text-secondary">未实现盈亏</div>
            <div
              className={`mt-1 font-mono text-base font-semibold ${
                summary.unrealized_pnl_usdt >= 0 ? 'text-emerald-400' : 'text-rose-400'
              }`}
            >
              {summary.unrealized_pnl_usdt >= 0 ? '+' : ''}
              {summary.unrealized_pnl_usdt.toFixed(2)}
            </div>
            <div className="text-[11px] text-muted">实时盯市</div>
          </div>
          <div className="rounded-lg border border-border bg-surface p-3">
            <div className="text-[11px] text-secondary">已实现盈亏</div>
            <div
              className={`mt-1 font-mono text-base font-semibold ${
                summary.realized_pnl_usdt >= 0 ? 'text-emerald-400' : 'text-rose-400'
              }`}
            >
              {summary.realized_pnl_usdt >= 0 ? '+' : ''}
              {summary.realized_pnl_usdt.toFixed(2)}
            </div>
            <div className="text-[11px] text-muted">手续费 -{summary.total_fees_usdt.toFixed(2)}</div>
          </div>
          <div className="rounded-lg border border-border bg-surface p-3">
            <div className="text-[11px] text-secondary">多头 / 空头名义敞口</div>
            <div className="mt-1 font-mono text-xs font-semibold text-emerald-400">
              多 {summary.long_notional_usdt.toFixed(0)} U
            </div>
            <div className="font-mono text-xs font-semibold text-rose-400">
              空 {summary.short_notional_usdt.toFixed(0)} U
            </div>
          </div>
          <div className="flex flex-col justify-between rounded-lg border border-border bg-surface p-3">
            <div>
              <div className="text-[11px] text-secondary">实际杠杆 / 净敞口</div>
              <div className="mt-1 font-mono text-sm font-semibold text-foreground">
                {summary.leverage_ratio}x · {summary.net_exposure_usdt >= 0 ? '+' : ''}
                {summary.net_exposure_usdt.toFixed(0)} U
              </div>
            </div>
            <button
              type="button"
              onClick={handleResetPaper}
              disabled={busy}
              className="mt-1 inline-flex items-center gap-1 self-start text-[11px] text-secondary hover:text-amber-400"
            >
              <RotateCcw className="h-3 w-3" /> 重置 10,000 U
            </button>
          </div>
        </div>
      )}

      {/* Main 2-column trading workspace */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* Left: Live Market Ticker Selector */}
        <div className="rounded-lg border border-border bg-surface p-3 lg:col-span-5">
          <div className="mb-2 flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-foreground">币安主流币实时行情 (USDT)</span>
            <input
              type="text"
              value={search}
              onChange={e => setSearch(e.target.value)}
              placeholder="搜索 BTC / ETH / SOL..."
              className="w-36 rounded border border-border bg-base px-2 py-1 text-xs text-foreground"
            />
          </div>
          <div className="max-h-80 space-y-1 overflow-y-auto pr-1">
            {filteredTickers.map(t => {
              const active = t.symbol === selectedSymbol
              const up = t.price_change_pct >= 0
              return (
                <button
                  key={t.symbol}
                  type="button"
                  onClick={() => setSelectedSymbol(t.symbol)}
                  className={`flex w-full items-center justify-between rounded px-2.5 py-1.5 text-xs transition-colors ${
                    active ? 'bg-emerald-500/15 text-foreground ring-1 ring-emerald-500/40' : 'hover:bg-elevated/60'
                  }`}
                >
                  <span className="font-mono font-medium">{t.symbol}</span>
                  <div className="flex items-center gap-3 font-mono">
                    <span className="text-foreground">{t.last_price}</span>
                    <span className={`w-16 text-right ${up ? 'text-emerald-400' : 'text-rose-400'}`}>
                      {up ? '+' : ''}
                      {t.price_change_pct}%
                    </span>
                  </div>
                </button>
              )
            })}
          </div>
        </div>

        {/* Right: Order Ticket */}
        <div className="space-y-3 rounded-lg border border-border bg-surface p-4 lg:col-span-7">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Wallet className="h-4 w-4 text-emerald-400" />
              <span className="text-xs font-semibold text-foreground">
                {mode === 'paper' ? '24×7 加密货币模拟下单' : '币安加密货币实盘下单'} · {selectedSymbol}
              </span>
            </div>
            {activeTicker && (
              <span className="font-mono text-xs text-emerald-400">
                实时价: {activeTicker.last_price} USDT
              </span>
            )}
          </div>

          {mode === 'live' && liveStatus && (
            <div
              className={`flex items-center justify-between rounded border px-3 py-2 text-xs ${
                liveStatus.configured
                  ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                  : 'border-amber-500/30 bg-amber-500/10 text-amber-300'
              }`}
            >
              <span className="inline-flex items-center gap-1.5">
                <ShieldCheck className="h-4 w-4" />
                {liveStatus.configured
                  ? `已读取币安 API 密钥 (${liveStatus.api_key_masked})`
                  : '尚未配置币安 API Key：可先使用「安全预演 (dry_run)」校验下单参数，或在「币安美股」页右上角配置 API 密钥'}
              </span>
            </div>
          )}

          <div className="grid grid-cols-2 gap-2.5 text-xs">
            <label className="space-y-1">
              <span className="text-secondary">交易市场</span>
              <select
                value={marketType}
                onChange={e => setMarketType(e.target.value as 'swap' | 'spot')}
                className="w-full rounded border border-border bg-base px-2 py-1.5 text-foreground"
              >
                <option value="swap">U 本位永续合约 (支持做空)</option>
                <option value="spot">币安现货 (纯多)</option>
              </select>
            </label>

            <div className="space-y-1">
              <span className="text-secondary">方向</span>
              <div className="grid grid-cols-2 gap-1.5">
                <button
                  type="button"
                  onClick={() => setSide('BUY')}
                  className={`inline-flex items-center justify-center gap-1 rounded py-1.5 font-semibold ${
                    side === 'BUY'
                      ? 'bg-emerald-600 text-white'
                      : 'border border-border bg-base text-secondary'
                  }`}
                >
                  <ArrowUpRight className="h-3.5 w-3.5" /> 买入/做多
                </button>
                <button
                  type="button"
                  onClick={() => setSide('SELL')}
                  className={`inline-flex items-center justify-center gap-1 rounded py-1.5 font-semibold ${
                    side === 'SELL'
                      ? 'bg-rose-600 text-white'
                      : 'border border-border bg-base text-secondary'
                  }`}
                >
                  <ArrowDownRight className="h-3.5 w-3.5" /> 卖出/做空
                </button>
              </div>
            </div>

            <label className="space-y-1">
              <span className="text-secondary">下单名义金额 (USDT)</span>
              <input
                type="number"
                step="any"
                min="5"
                value={notionalUsdt}
                onChange={e => setNotionalUsdt(e.target.value)}
                className="w-full rounded border border-border bg-base px-2 py-1.5 font-mono text-foreground"
              />
            </label>

            <label className="space-y-1">
              <span className="text-secondary">合约杠杆倍数</span>
              <input
                type="number"
                step="1"
                min="1"
                max="20"
                disabled={marketType === 'spot'}
                value={marketType === 'spot' ? '1' : leverage}
                onChange={e => setLeverage(e.target.value)}
                className="w-full rounded border border-border bg-base px-2 py-1.5 font-mono text-foreground disabled:opacity-50"
              />
            </label>

            {mode === 'live' && (
              <>
                <label className="space-y-1">
                  <span className="text-secondary">订单类型</span>
                  <select
                    value={orderType}
                    onChange={e => setOrderType(e.target.value as 'MARKET' | 'LIMIT')}
                    className="w-full rounded border border-border bg-base px-2 py-1.5 text-foreground"
                  >
                    <option value="MARKET">市价单 (MARKET)</option>
                    <option value="LIMIT">限价单 (LIMIT)</option>
                  </select>
                </label>
                {orderType === 'LIMIT' && (
                  <label className="space-y-1">
                    <span className="text-secondary">限价价格 (USDT)</span>
                    <input
                      type="number"
                      step="any"
                      value={limitPrice}
                      onChange={e => setLimitPrice(e.target.value)}
                      placeholder={activeTicker ? String(activeTicker.last_price) : ''}
                      className="w-full rounded border border-border bg-base px-2 py-1.5 font-mono text-foreground"
                    />
                  </label>
                )}
              </>
            )}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 pt-1 text-xs">
            <div className="flex items-center gap-4">
              {marketType === 'swap' && (
                <label className="inline-flex items-center gap-1.5 text-secondary">
                  <input
                    type="checkbox"
                    checked={reduceOnly}
                    onChange={e => setReduceOnly(e.target.checked)}
                  />
                  仅平仓 (reduceOnly)
                </label>
              )}
              {mode === 'live' && (
                <label className="inline-flex items-center gap-1.5 text-amber-300">
                  <input type="checkbox" checked={dryRun} onChange={e => setDryRun(e.target.checked)} />
                  安全预演 (dry_run，不真实扣款)
                </label>
              )}
            </div>

            <button
              type="button"
              disabled={busy}
              onClick={mode === 'paper' ? handlePlacePaperOrder : handlePlaceLiveOrder}
              className={`rounded-btn px-4 py-2 text-xs font-semibold text-white disabled:opacity-50 ${
                side === 'BUY' ? 'bg-emerald-600 hover:bg-emerald-500' : 'bg-rose-600 hover:bg-rose-500'
              }`}
            >
              {busy
                ? '提交中…'
                : mode === 'paper'
                  ? `模拟${side === 'BUY' ? '做多/买入' : '做空/卖出'} ${selectedSymbol}`
                  : dryRun
                    ? `预演实盘订单 (${selectedSymbol})`
                    : `确认实盘${side === 'BUY' ? '买入/做多' : '卖出/做空'} ${selectedSymbol}`}
            </button>
          </div>

          {feedback && (
            <div
              className={`flex items-start gap-2 rounded border px-3 py-2 text-xs ${
                feedback.kind === 'ok'
                  ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                  : 'border-danger/40 bg-danger/10 text-danger'
              }`}
            >
              {feedback.kind === 'ok' ? (
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
              ) : (
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              )}
              <span>{feedback.text}</span>
            </div>
          )}

          {livePreview && (
            <pre className="max-h-40 overflow-auto rounded border border-border bg-base p-2.5 font-mono text-[11px] text-secondary">
              {JSON.stringify(livePreview, null, 2)}
            </pre>
          )}
        </div>
      </div>

      {/* Paper Positions & Trade History */}
      {mode === 'paper' && summary && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          <div className="rounded-lg border border-border bg-surface p-4 lg:col-span-7">
            <h3 className="mb-2.5 text-xs font-semibold text-foreground">
              当前加密货币模拟持仓（{summary.positions.length}）
            </h3>
            {summary.positions.length === 0 ? (
              <p className="text-xs text-secondary">
                暂无持仓。可在上方手动开多/开空，或在「回测 → 币安加密货币 · 多因子」一键同步多空目标权重。
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-border text-secondary">
                      <th className="py-1.5">币种</th>
                      <th className="py-1.5">方向/市场</th>
                      <th className="py-1.5">数量</th>
                      <th className="py-1.5">均价 / 现价</th>
                      <th className="py-1.5">名义金额</th>
                      <th className="py-1.5">未实现盈亏</th>
                      <th className="py-1.5 text-right">操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {summary.positions.map(pos => (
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
                            {pos.side} · {pos.market_type === 'swap' ? `${pos.leverage}x` : '现货'}
                          </span>
                        </td>
                        <td className="py-1.5 font-mono text-secondary">{pos.qty}</td>
                        <td className="py-1.5 font-mono text-secondary">
                          {pos.avg_entry} / {pos.mark_price}
                        </td>
                        <td className="py-1.5 font-mono text-foreground">{pos.notional_usdt} U</td>
                        <td
                          className={`py-1.5 font-mono ${
                            pos.unrealized_pnl_usdt >= 0 ? 'text-emerald-400' : 'text-rose-400'
                          }`}
                        >
                          {pos.unrealized_pnl_usdt >= 0 ? '+' : ''}
                          {pos.unrealized_pnl_usdt} ({pos.unrealized_pnl_pct}%)
                        </td>
                        <td className="py-1.5 text-right">
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleClosePosition(pos.symbol, pos.side, pos.qty, pos.market_type)}
                            className="rounded border border-border px-2 py-0.5 text-[11px] text-secondary hover:border-rose-500/50 hover:text-rose-400"
                          >
                            平仓
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="rounded-lg border border-border bg-surface p-4 lg:col-span-5">
            <h3 className="mb-2.5 text-xs font-semibold text-foreground">最近成交记录</h3>
            {summary.trades.length === 0 ? (
              <p className="text-xs text-secondary">暂无成交记录。</p>
            ) : (
              <div className="max-h-72 space-y-1.5 overflow-y-auto pr-1 text-xs">
                {summary.trades.slice(0, 20).map(tr => (
                  <div
                    key={tr.id}
                    className="flex items-center justify-between rounded border border-border/50 bg-base/50 px-2.5 py-1.5"
                  >
                    <div>
                      <span
                        className={`mr-1.5 font-semibold ${
                          tr.side === 'BUY' ? 'text-emerald-400' : 'text-rose-400'
                        }`}
                      >
                        {tr.side}
                      </span>
                      <span className="font-mono text-foreground">{tr.symbol}</span>
                      <div className="text-[10px] text-muted">
                        {tr.time} {tr.note ? `· ${tr.note}` : ''}
                      </div>
                    </div>
                    <div className="text-right font-mono">
                      <div className="text-foreground">{tr.notional_usdt} U</div>
                      <div className="text-[10px] text-secondary">@ {tr.price}</div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* 24x7 Auto-Rebalance Scheduler Card */}
      {sched && (
        <div className="space-y-3 rounded-lg border border-sky-500/30 bg-surface p-4 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-xs font-semibold text-foreground">
                24×7 自动定时调仓调度器（模拟盘 / 演练对账 / 实盘受控模式）
              </h3>
              <p className="mt-0.5 text-[11px] text-secondary">
                {sched.last_message}
                {sched.last_run_at ? ` · 上次执行: ${sched.last_run_at}` : ''}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <span
                className={`rounded px-2 py-0.5 text-[11px] font-medium ${
                  sched.enabled ? 'bg-emerald-500/15 text-emerald-400' : 'bg-elevated text-secondary'
                }`}
              >
                {sched.enabled ? '运行中' : '已停止（默认安全关闭）'}
              </span>
              <button
                type="button"
                disabled={schedBusy}
                onClick={handleRunSchedulerNow}
                className="rounded-btn border border-border bg-base px-2.5 py-1 text-[11px] font-medium text-foreground hover:bg-elevated disabled:opacity-50"
              >
                {schedBusy ? '执行中…' : '立即执行一轮'}
              </button>
              <button
                type="button"
                disabled={schedBusy}
                onClick={() => handleUpdateScheduler({ enabled: !sched.enabled })}
                className={`rounded-btn px-3 py-1 text-[11px] font-semibold text-white disabled:opacity-50 ${
                  sched.enabled ? 'bg-rose-600 hover:bg-rose-500' : 'bg-emerald-600 hover:bg-emerald-500'
                }`}
              >
                {sched.enabled ? '停止定时调度' : '启动 24×7 调度'}
              </button>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-5">
            <label className="space-y-1">
              <span className="text-secondary">调度策略预设</span>
              <select
                value={sched.preset_id}
                onChange={e => handleUpdateScheduler({ preset_id: e.target.value })}
                className="w-full rounded border border-border bg-base px-2 py-1 text-foreground"
              >
                {presets.map(pr => (
                  <option key={pr.id} value={pr.id}>
                    {pr.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-secondary">信号 K 线周期</span>
              <select
                value={sched.interval || '1h'}
                onChange={e =>
                  handleUpdateScheduler({ interval: e.target.value as '1h' | '4h' | '1d' })
                }
                className="w-full rounded border border-border bg-base px-2 py-1 text-foreground"
              >
                <option value="1h">1h 小时线（实盘推荐）</option>
                <option value="4h">4h 4小时线</option>
                <option value="1d">1d 日线</option>
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-secondary">执行模式</span>
              <select
                value={sched.mode}
                onChange={e =>
                  handleUpdateScheduler({ mode: e.target.value as 'paper' | 'dry_run' | 'live' })
                }
                className="w-full rounded border border-border bg-base px-2 py-1 text-foreground"
              >
                <option value="paper">模拟盘自动调仓 (paper)</option>
                <option value="dry_run">仅演练并记录实盘差额 (dry_run)</option>
                <option value="live">币安实盘自动调仓 (live · 需密钥)</option>
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-secondary">执行间隔（小时）</span>
              <select
                value={sched.interval_hours}
                onChange={e => handleUpdateScheduler({ interval_hours: Number(e.target.value) })}
                className="w-full rounded border border-border bg-base px-2 py-1 text-foreground"
              >
                <option value={1}>每 1 小时</option>
                <option value={4}>每 4 小时</option>
                <option value={12}>每 12 小时</option>
                <option value={24}>每 24 小时</option>
              </select>
            </label>
            <div className="flex items-end pb-1">
              <label className="inline-flex items-center gap-1.5 text-[11px] text-amber-300">
                <input
                  type="checkbox"
                  checked={sched.allow_live_orders}
                  onChange={e => handleUpdateScheduler({ allow_live_orders: e.target.checked })}
                />
                允许 live 模式真实下单（高风险）
              </label>
            </div>
          </div>

          {sched.logs.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-[11px]">
                <thead>
                  <tr className="border-b border-border text-secondary">
                    <th className="py-1">执行时间</th>
                    <th className="py-1">模式</th>
                    <th className="py-1">状态</th>
                    <th className="py-1">详情</th>
                  </tr>
                </thead>
                <tbody>
                  {sched.logs.slice(0, 5).map((lg, i) => (
                    <tr key={i} className="border-b border-border/40">
                      <td className="py-1 font-mono text-secondary">{lg.time}</td>
                      <td className="py-1 font-mono text-foreground">{lg.mode} · {lg.interval || '1h'}</td>
                      <td className={`py-1 font-semibold ${lg.status === 'OK' ? 'text-emerald-400' : 'text-rose-400'}`}>
                        {lg.status}
                      </td>
                      <td className="py-1 text-secondary">{lg.detail}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
