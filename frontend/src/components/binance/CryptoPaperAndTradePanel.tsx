import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Cloud,
  Coins,
  FolderSearch,
  HardDrive,
  KeyRound,
  Layers,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  Square,
  Terminal,
  Trash2,
  Wallet,
  Zap,
} from 'lucide-react'
import {
  binanceCryptoApi,
  type CryptoLiveStatus,
  type CryptoPaperAccountOverview,
  type CryptoPaperAccountsResponse,
  type CryptoPaperSummary,
  type CryptoPreset,
  type CryptoSchedulerStatus,
  type CryptoTickerItem,
  type NativeBmacStatus,
  type NativePathCheckResult,
  type NativeTradingStatus,
  type CryptoFeedHealthResponse,
  type CryptoSignalScorecardResponse,
  type CryptoEquityPerpCatalogResponse,
  type CryptoMarketRegimeResponse,
} from '@/api/binanceCryptoApi'
import { BinanceApiSettingsCard } from '@/components/binance/BinanceApiSettingsCard'
import { PositionKlineReviewModal } from '@/components/binance/PositionKlineReviewModal'

interface Props {
  defaultMode?: 'paper' | 'live'
}

type ExecutionChannel = 'simulate' | 'debug' | 'none'
type EngineBackend = 'online' | 'native'
type ViewScope = 'single' | 'all'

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
    onlineStartLabel: string
  }
> = {
  simulate: {
    label: '模拟盘',
    shortLabel: '模拟盘 (simulate)',
    badge: '模拟撮合 · 零真实资金',
    desc: '与实盘共用同一套选币因子与策略逻辑：本机有 BMAC 目录时直调原版 startup.py，云端空间自动用在线行情执行模拟调仓。',
    accent: 'text-emerald-300',
    activeCard: 'border-emerald-500/70 bg-emerald-950/35 text-emerald-100',
    btnClass: 'bg-emerald-600 hover:bg-emerald-500 text-white',
    startLabel: '启动原版模拟盘',
    onlineStartLabel: '启动在线模拟盘',
  },
  debug: {
    label: '调试预演',
    shortLabel: '预演 (debug)',
    badge: '单轮信号检验 · 不发单',
    desc: '按实盘完全一致的因子与策略跑完一轮信号计算并输出目标仓位，不提交真实订单，适合上线前核对。',
    accent: 'text-sky-300',
    activeCard: 'border-sky-500/70 bg-sky-950/35 text-sky-100',
    btnClass: 'bg-sky-600 hover:bg-sky-500 text-white',
    startLabel: '启动原版调试预演',
    onlineStartLabel: '执行在线调试预演',
  },
  none: {
    label: '币安真实实盘',
    shortLabel: '真实实盘 (none)',
    badge: '真实资金 · 币安 API 执行',
    desc: '与模拟盘共用同一套原版沧浪亭引擎与策略，唯一区别是最终订单通过您的币安 API Key 直接发往真实账户（需本机运行）。',
    accent: 'text-rose-300',
    activeCard: 'border-rose-500/70 bg-rose-950/35 text-rose-100',
    btnClass: 'bg-rose-600 hover:bg-rose-500 text-white',
    startLabel: '启动真实实盘',
    onlineStartLabel: '启动真实实盘',
  },
}

function holdToInterval(hold: '1H' | '4H' | '1D'): '1h' | '4h' | '1d' {
  if (hold === '1H') return '1h'
  if (hold === '4H') return '4h'
  return '1d'
}

function intervalToHold(iv?: string): '1H' | '4H' | '1D' {
  const s = (iv || '1h').toLowerCase()
  if (s === '4h') return '4H'
  if (s === '1d') return '1D'
  return '1H'
}

function holdToHours(hold: '1H' | '4H' | '1D'): number {
  if (hold === '1H') return 1
  if (hold === '4H') return 4
  return 24
}

function shortPresetLabel(presets: CryptoPreset[], presetId: string): string {
  const found = presets.find(p => p.id === presetId)
  if (!found) return presetId
  // Strip verbose parenthetical subtitle for crisp tab labels
  return found.name.split('·')[0].trim()
}

export function CryptoPaperAndTradePanel({ defaultMode = 'paper' }: Props) {
  // Unified execution channel: /paper defaults to 'simulate', /binance-trade defaults to 'none'
  const [channel, setChannel] = useState<ExecutionChannel>(defaultMode === 'live' ? 'none' : 'simulate')
  // Engine backend: auto-detected ('online' in cloud Space / when BMAC path missing, 'native' when local BMAC ready or in live mode)
  const [engineBackend, setEngineBackend] = useState<EngineBackend>(defaultMode === 'live' ? 'native' : 'online')
  const [autoDetectedHint, setAutoDetectedHint] = useState<string | null>(null)
  const [showOnlineFallbackBtn, setShowOnlineFallbackBtn] = useState(false)

  // Multi-strategy isolated sub-account state
  const [accountsData, setAccountsData] = useState<CryptoPaperAccountsResponse | null>(null)
  const [activeAccountId, setActiveAccountId] = useState<string>('default')
  const [viewScope, setViewScope] = useState<ViewScope>('single')
  const [showCreateAccount, setShowCreateAccount] = useState(false)
  const [createBusy, setCreateBusy] = useState(false)
  const [accountSwitching, setAccountSwitching] = useState(false)
  const [newAcctPresetId, setNewAcctPresetId] = useState('crypto_75107_xiangdongliu')
  const [newAcctHold, setNewAcctHold] = useState<'1H' | '4H' | '1D'>('1H')
  const [newAcctLev, setNewAcctLev] = useState(0.5)
  const [newAcctInitial, setNewAcctInitial] = useState(10000)
  const [newAcctName, setNewAcctName] = useState('')

  // Core data
  const [presets, setPresets] = useState<CryptoPreset[]>([])
  const [nativeTrading, setNativeTrading] = useState<NativeTradingStatus | null>(null)
  const [bmacStatus, setBmacStatus] = useState<NativeBmacStatus | null>(null)
  const [bmacBusy, setBmacBusy] = useState(false)
  const [showBmacDrawer, setShowBmacDrawer] = useState(false)
  const [bmacStoragePath, setBmacStoragePath] = useState('')
  const [bmacKlineCount, setBmacKlineCount] = useState(2000)
  const [bmacProxy, setBmacProxy] = useState('')
  const [bmacAllOffsets, setBmacAllOffsets] = useState(false)
  const [sched, setSched] = useState<CryptoSchedulerStatus | null>(null)
  const [summary, setSummary] = useState<CryptoPaperSummary | null>(null)
  const [liveStatus, setLiveStatus] = useState<CryptoLiveStatus | null>(null)

  // Unified strategy & engine parameters (scoped to activeAccountId in online mode)
  const [rtPath, setRtPath] = useState('D:\\coin-realtime-data\\data')
  const [rtCheck, setRtCheck] = useState<NativePathCheckResult | null>(null)
  const [rtChecking, setRtChecking] = useState(false)
  const [presetId, setPresetId] = useState('crypto_82694_qinyueyin')
  const [holdPeriod, setHoldPeriod] = useState<'1H' | '4H' | '1D'>('1H')
  const [engineLev, setEngineLev] = useState(0.5)
  const [positionStrategy, setPositionStrategy] = useState<'FixedRatioStrategy' | 'RotationStrategy'>(
    'FixedRatioStrategy',
  )
  const [rotationFactor, setRotationFactor] = useState('PctChange')
  const [rotationParam, setRotationParam] = useState(24)
  const [confirmRealTrading, setConfirmRealTrading] = useState(false)
  const [engineBusy, setEngineBusy] = useState(false)

  // Context-matched Section 3 state
  const [paperTabByAccount, setPaperTabByAccount] = useState<Record<string, 'positions' | 'trades' | 'scorecard' | 'manual'>>({})
  const [feedHealth, setFeedHealth] = useState<CryptoFeedHealthResponse | null>(null)
  const [feedProbing, setFeedProbing] = useState(false)
  const [equityCatalog, setEquityCatalog] = useState<CryptoEquityPerpCatalogResponse | null>(null)
  const [btcRegime, setBtcRegime] = useState<CryptoMarketRegimeResponse | null>(null)
  const [scorecardByAccount, setScorecardByAccount] = useState<Record<string, CryptoSignalScorecardResponse>>({})
  const [scorecardLoading, setScorecardLoading] = useState<Record<string, boolean>>({})
  const [reviewModal, setReviewModal] = useState<{ accountId: string; accountName: string; symbol: string } | null>(null)
  const [showAllStrategyBoxes, setShowAllStrategyBoxes] = useState(true)
  const [showEngineLogs, setShowEngineLogs] = useState(false)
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

  const effectiveBackend: EngineBackend = channel === 'none' ? 'native' : engineBackend

  const accounts: CryptoPaperAccountOverview[] = useMemo(
    () => accountsData?.accounts || [],
    [accountsData],
  )

  const activeAccount = useMemo(
    () => accounts.find(a => a.account_id === activeAccountId) || accounts[0] || null,
    [accounts, activeAccountId],
  )

  const loadFeedHealth = useCallback(async (probe: boolean = false) => {
    setFeedProbing(true)
    try {
      const [fh, cat, reg] = await Promise.all([
        binanceCryptoApi.getFeedsHealth(probe),
        equityCatalog ? Promise.resolve(equityCatalog) : binanceCryptoApi.getEquityPerpCatalog().catch(() => null),
        binanceCryptoApi.getMarketRegime('BTC-USDT', '1h', 'swap').catch(() => null),
      ])
      setFeedHealth(fh)
      if (cat) setEquityCatalog(cat)
      if (reg) setBtcRegime(reg)
    } catch {
      // ignore transient network probe failures
    } finally {
      setFeedProbing(false)
    }
  }, [equityCatalog])

  const loadScorecard = useCallback(async (aid: string) => {
    setScorecardLoading(prev => ({ ...prev, [aid]: true }))
    try {
      const sc = await binanceCryptoApi.getSignalScorecard(aid)
      setScorecardByAccount(prev => ({ ...prev, [aid]: sc }))
    } catch {
      // ignore
    } finally {
      setScorecardLoading(prev => ({ ...prev, [aid]: false }))
    }
  }, [])

  useEffect(() => {
    void loadFeedHealth(false)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const loadAccountDetail = useCallback(async (aid: string) => {
    const [scRes, pRes] = await Promise.all([
      binanceCryptoApi.getSchedulerStatus(aid),
      binanceCryptoApi.getPaperSummary(aid),
    ])
    setSched(scRes)
    setSummary(pRes)
    if (scRes.preset_id) setPresetId(scRes.preset_id)
    if (scRes.interval) setHoldPeriod(intervalToHold(scRes.interval))
    if (typeof scRes.leverage === 'number' && scRes.leverage > 0) setEngineLev(scRes.leverage)
  }, [])

  const refreshAll = useCallback(async () => {
    try {
      const [prRes, ntRes, bmacRes, acctsRes, scRes, pRes, lRes, tRes] = await Promise.all([
        binanceCryptoApi.getPresets(),
        binanceCryptoApi.getNativeTradingStatus(),
        binanceCryptoApi.getNativeBmacStatus(),
        binanceCryptoApi.listPaperAccounts(),
        binanceCryptoApi.getSchedulerStatus(activeAccountId),
        binanceCryptoApi.getPaperSummary(activeAccountId),
        binanceCryptoApi.getLiveStatus(),
        binanceCryptoApi.getTickers(marketType),
      ])
      setPresets(prRes.presets)
      setNativeTrading(ntRes)
      setBmacStatus(bmacRes)
      setAccountsData(acctsRes)
      if (bmacRes.storage_path) setBmacStoragePath(prev => prev || bmacRes.storage_path)
      if (bmacRes.proxy) setBmacProxy(prev => prev || bmacRes.proxy)
      setSched(scRes)
      setSummary(pRes)
      setLiveStatus(lRes)
      setTickers(tRes.tickers)

      const effectivePath = ntRes.realtime_data_path || 'D:\\coin-realtime-data\\data'
      if (ntRes.realtime_data_path) setRtPath(ntRes.realtime_data_path)
      // Prefer active account's scheduler settings in online paper mode
      if (scRes.preset_id) setPresetId(scRes.preset_id)
      else if (ntRes.preset_id) setPresetId(ntRes.preset_id)
      if (scRes.interval) setHoldPeriod(intervalToHold(scRes.interval))
      else if (ntRes.hold_period === '1H' || ntRes.hold_period === '4H' || ntRes.hold_period === '1D') {
        setHoldPeriod(ntRes.hold_period)
      }
      if (typeof scRes.leverage === 'number' && scRes.leverage > 0) setEngineLev(scRes.leverage)
      else if (typeof ntRes.leverage === 'number' && ntRes.leverage > 0) setEngineLev(ntRes.leverage)

      if (ntRes.position_strategy === 'RotationStrategy' || ntRes.position_strategy === 'FixedRatioStrategy') {
        setPositionStrategy(ntRes.position_strategy)
      }
      if (ntRes.rotation_factor) setRotationFactor(ntRes.rotation_factor)
      if (typeof ntRes.rotation_param === 'number' && ntRes.rotation_param > 0) {
        setRotationParam(ntRes.rotation_param)
      }

      // Auto-detect whether local BMAC directory is ready; if not, keep online engine ready in Cloud Space
      if (ntRes.running) {
        setEngineBackend('native')
        setAutoDetectedHint('检测到本机原生引擎正在运行，已自动对齐至本机 BMAC 引擎。')
      } else if (defaultMode !== 'live') {
        try {
          const chk = await binanceCryptoApi.checkNativePath(effectivePath, 'trading')
          setRtCheck(chk)
          if (chk.ready) {
            setEngineBackend('native')
            setAutoDetectedHint('已检测到本机 BMAC 数据中心就绪，默认使用原版 startup.py 引擎。')
          } else {
            setEngineBackend('online')
            setAutoDetectedHint('当前环境未检测到本机 BMAC 目录（云端空间或未初始化），已自动切换为在线实时行情模拟引擎，支持多策略独立分账运行。')
          }
        } catch {
          setEngineBackend('online')
          setAutoDetectedHint('当前环境无法访问本机 BMAC 目录，已自动切换为在线实时行情模拟引擎。')
        }
      }
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    }
  }, [marketType, defaultMode, activeAccountId])

  useEffect(() => {
    refreshAll()
  }, [refreshAll])

  // Auto-poll native engine & BMAC status/logs every 3s while running
  useEffect(() => {
    if (!nativeTrading?.running && !bmacStatus?.running) return
    const timer = window.setInterval(async () => {
      try {
        const [st, bm] = await Promise.all([
          binanceCryptoApi.getNativeTradingStatus(),
          binanceCryptoApi.getNativeBmacStatus(),
        ])
        setNativeTrading(st)
        setBmacStatus(bm)
      } catch {
        // ignore transient poll error
      }
    }, 3000)
    return () => window.clearInterval(timer)
  }, [nativeTrading?.running, bmacStatus?.running])

  const selectedPreset = useMemo(
    () => presets.find(p => p.id === presetId) || null,
    [presets, presetId],
  )

  const activeTicker = useMemo(
    () => tickers.find(t => t.symbol === selectedSymbol) || tickers[0] || null,
    [tickers, selectedSymbol],
  )

  const handleSelectAccount = async (aid: string) => {
    setActiveAccountId(aid)
    setViewScope('single')
    setFeedback(null)
    const targetAcct = accounts.find(a => a.account_id === aid)
    if (targetAcct) {
      const targetPid = targetAcct.scheduler_preset_id || targetAcct.preset_id
      if (targetPid) setPresetId(targetPid)
      if (targetAcct.interval) setHoldPeriod(intervalToHold(targetAcct.interval))
      if (typeof targetAcct.leverage === 'number' && targetAcct.leverage > 0) setEngineLev(targetAcct.leverage)
    }
    setAccountSwitching(true)
    try {
      await loadAccountDetail(aid)
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setAccountSwitching(false)
    }
  }

  const handleRepairPresetMismatch = async (acct: CryptoPaperAccountOverview, resetLedgerFirst: boolean) => {
    const expectedPid = acct.expected_preset_id || acct.preset_id
    if (!expectedPid) return
    setEngineBusy(true)
    setFeedback(null)
    try {
      const iv = acct.interval || holdToInterval(holdPeriod)
      const ivHours = iv === '1d' ? 24 : iv === '4h' ? 4 : 1
      const presetObj = presets.find(p => p.id === expectedPid)
      const defaultLev = typeof presetObj?.leverage === 'number' && presetObj.leverage > 0 ? presetObj.leverage : 1.0
      if (resetLedgerFirst) {
        await binanceCryptoApi.resetPaper(acct.initial_usdt || 10000, acct.account_id)
      }
      await binanceCryptoApi.updateSchedulerConfig({
        account_id: acct.account_id,
        enabled: acct.running,
        mode: 'paper',
        preset_id: expectedPid,
        interval: iv,
        interval_hours: ivHours,
        leverage: defaultLev,
        allow_live_orders: false,
      })
      const runRes = await binanceCryptoApi.runSchedulerNow({
        account_id: acct.account_id,
        preset_id: expectedPid,
        mode: 'paper',
        interval: iv,
        leverage: defaultLev,
      })
      const [pRes, acctsRes] = await Promise.all([
        binanceCryptoApi.getPaperSummary(activeAccountId),
        binanceCryptoApi.listPaperAccounts(),
      ])
      if (acct.account_id === activeAccountId) {
        setPresetId(expectedPid)
        setEngineLev(defaultLev)
        setSched(runRes.status)
      }
      setSummary(pRes)
      setAccountsData(acctsRes)
      setFeedback({
        kind: 'ok',
        text: `已将子账户「${acct.name}」修正为「${shortPresetLabel(presets, expectedPid)}」${resetLedgerFirst ? '并清空旧持仓/成交账本' : ''}，首轮执行结果：${runRes.log.detail}`,
      })
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setEngineBusy(false)
    }
  }

  const handleCreateAccount = async () => {
    setCreateBusy(true)
    setFeedback(null)
    try {
      const iv = holdToInterval(newAcctHold)
      const autoName = `${shortPresetLabel(presets, newAcctPresetId)} · ${newAcctHold}`
      const res = await binanceCryptoApi.createPaperAccount({
        preset_id: newAcctPresetId,
        name: newAcctName.trim() || autoName,
        interval: iv,
        leverage: Math.min(5, Math.max(0.1, Number(newAcctLev) || 1)),
        initial_usdt: Math.max(100, Number(newAcctInitial) || 10000),
      })
      const newAid = res.account.account_id
      const acctsRes = await binanceCryptoApi.listPaperAccounts()
      setAccountsData(acctsRes)
      setActiveAccountId(newAid)
      setViewScope('single')
      setShowCreateAccount(false)
      setNewAcctName('')
      await loadAccountDetail(newAid)
      setFeedback({
        kind: 'ok',
        text: `已创建独立策略子账户「${res.account.name}」（初始 ${res.account.initial_usdt.toLocaleString()} USDT），持仓与成交将完全独立记录。`,
      })
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setCreateBusy(false)
    }
  }

  const handleDeleteAccount = async (aid: string, name: string) => {
    if (aid === 'default') return
    setOrderBusy(true)
    setFeedback(null)
    try {
      await binanceCryptoApi.deletePaperAccount(aid)
      const acctsRes = await binanceCryptoApi.listPaperAccounts()
      setAccountsData(acctsRes)
      if (activeAccountId === aid) {
        setActiveAccountId('default')
        await loadAccountDetail('default')
      }
      setFeedback({ kind: 'ok', text: `已删除策略子账户「${name}」及其独立账本与定时任务。` })
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setOrderBusy(false)
    }
  }

  const handleStartBmac = async () => {
    setBmacBusy(true)
    setFeedback(null)
    try {
      const offsets = bmacAllOffsets
        ? ['0m', '5m', '10m', '15m', '20m', '25m', '30m', '35m', '40m', '45m', '50m', '55m']
        : ['0m']
      const bm = await binanceCryptoApi.startNativeBmac({
        storage_path: bmacStoragePath.trim() || undefined,
        kline_count_1h: bmacKlineCount,
        proxy: bmacProxy.trim() || undefined,
        enabled_hour_offsets: offsets,
        funding_rate: true,
      })
      setBmacStatus(bm)
      if (bm.storage_path) setRtPath(bm.storage_path)
      setShowBmacDrawer(true)
      setFeedback({
        kind: 'ok',
        text: `已启动原版 BMAC 实时数据中心 v1.1.12（PID ${bm.pid ?? '-'}），输出目录已自动同步至下方实盘引擎。`,
      })
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setBmacBusy(false)
    }
  }

  const handleStopBmac = async () => {
    setBmacBusy(true)
    setFeedback(null)
    try {
      const bm = await binanceCryptoApi.stopNativeBmac()
      setBmacStatus(bm)
      setFeedback({ kind: 'ok', text: '已停止 BMAC 实时数据中心进程。' })
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setBmacBusy(false)
    }
  }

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

  const runOnlineSimulation = async (enableLoop: boolean) => {
    if (accountSwitching) return
    setEngineBusy(true)
    setFeedback(null)
    setShowOnlineFallbackBtn(false)
    try {
      const schedMode: 'paper' | 'dry_run' = channel === 'debug' ? 'dry_run' : 'paper'
      const iv = holdToInterval(holdPeriod)
      const lev = Math.min(5, Math.max(0.1, engineLev))
      await binanceCryptoApi.updateSchedulerConfig({
        account_id: activeAccountId,
        enabled: enableLoop && schedMode === 'paper',
        mode: schedMode,
        preset_id: presetId,
        interval: iv,
        interval_hours: holdToHours(holdPeriod),
        leverage: lev,
        allow_live_orders: false,
      })
      const runRes = await binanceCryptoApi.runSchedulerNow({
        account_id: activeAccountId,
        preset_id: presetId,
        mode: schedMode,
        interval: iv,
        leverage: lev,
      })
      setSched(runRes.status)
      const [pRes, acctsRes] = await Promise.all([
        binanceCryptoApi.getPaperSummary(activeAccountId),
        binanceCryptoApi.listPaperAccounts(),
      ])
      setSummary(pRes)
      setAccountsData(acctsRes)
      const acctLabel = activeAccount?.name || activeAccountId
      if (runRes.log.status === 'OK') {
        setFeedback({
          kind: 'ok',
          text:
            (enableLoop && schedMode === 'paper'
              ? `【${acctLabel}】在线模拟盘已启动（每 ${holdToHours(holdPeriod)} 小时自动轮询）并完成首轮调仓：`
              : `【${acctLabel}】在线单轮执行完成：`) + runRes.log.detail,
        })
      } else {
        setFeedback({ kind: 'err', text: `【${acctLabel}】在线模拟执行异常：${runRes.log.detail}` })
      }
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setEngineBusy(false)
    }
  }

  const handleStopOnlineSimulation = async () => {
    setEngineBusy(true)
    setFeedback(null)
    try {
      const st = await binanceCryptoApi.updateSchedulerConfig({
        account_id: activeAccountId,
        enabled: false,
      })
      setSched(st)
      const acctsRes = await binanceCryptoApi.listPaperAccounts()
      setAccountsData(acctsRes)
      setFeedback({
        kind: 'ok',
        text: `已停止【${activeAccount?.name || activeAccountId}】定时轮询（现有模拟持仓保留，不影响其他策略子账户）。`,
      })
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setEngineBusy(false)
    }
  }

  const handleStartEngine = async () => {
    if (effectiveBackend === 'online') {
      await runOnlineSimulation(channel === 'simulate')
      return
    }
    setEngineBusy(true)
    setFeedback(null)
    setShowOnlineFallbackBtn(false)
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
      const rawMsg = err instanceof Error ? err.message : String(err)
      const isCloudBlocked =
        rawMsg.includes('Something went wrong') ||
        rawMsg.includes('不存在') ||
        rawMsg.includes('preprocess_1h_resample')
      if (channel !== 'none' && isCloudBlocked) {
        setShowOnlineFallbackBtn(true)
        setFeedback({
          kind: 'err',
          text: `原生引擎启动失败（${rawMsg}）。若当前在云端空间或本机尚未初始化 BMAC 目录，可点击下方按钮立即改用「在线实时行情模拟引擎」运行。`,
        })
      } else {
        setFeedback({ kind: 'err', text: rawMsg })
      }
    } finally {
      setEngineBusy(false)
    }
  }

  const handleStopEngine = async () => {
    if (effectiveBackend === 'online') {
      await handleStopOnlineSimulation()
      return
    }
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
      const [st, sc, pRes, acctsRes] = await Promise.all([
        binanceCryptoApi.getNativeTradingStatus(),
        binanceCryptoApi.getSchedulerStatus(activeAccountId),
        binanceCryptoApi.getPaperSummary(activeAccountId),
        binanceCryptoApi.listPaperAccounts(),
      ])
      setNativeTrading(st)
      setSched(sc)
      setSummary(pRes)
      setAccountsData(acctsRes)
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    }
  }

  const handlePlacePaperOrder = async (targetAccountId?: string, targetAccountName?: string) => {
    const aid = targetAccountId || activeAccountId
    const aname = targetAccountName || activeAccount?.name || aid
    setOrderBusy(true)
    setFeedback(null)
    try {
      const amt = Number(notionalUsdt)
      if (!Number.isFinite(amt) || amt <= 0) throw new Error('请输入大于 0 的下单金额 (USDT)')
      const res = await binanceCryptoApi.placePaperOrder({
        account_id: aid,
        symbol: selectedSymbol,
        market_type: marketType,
        side,
        notional_usdt: amt,
        leverage: marketType === 'swap' ? Math.max(1, Number(manualLev) || 1) : 1,
        reduce_only: marketType === 'swap' ? reduceOnly : false,
        note: `Web ${marketType === 'swap' ? 'U本位合约' : '现货'} 模拟练习下单`,
      })
      if (aid === activeAccountId) setSummary(res.summary)
      const acctsRes = await binanceCryptoApi.listPaperAccounts()
      setAccountsData(acctsRes)
      setFeedback({
        kind: 'ok',
        text: `【${aname}】模拟单已成交：${res.trade.side} ${res.trade.symbol} ${res.trade.qty} @ ${res.trade.price}（金额 ${res.trade.notional_usdt} USDT）`,
      })
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setOrderBusy(false)
    }
  }

  const handleClosePosition = async (
    symbol: string,
    posSide: 'LONG' | 'SHORT',
    qty: number,
    mkt: 'swap' | 'spot',
    targetAccountId?: string,
    targetAccountName?: string,
  ) => {
    const aid = targetAccountId || activeAccountId
    const aname = targetAccountName || activeAccount?.name || aid
    setOrderBusy(true)
    setFeedback(null)
    try {
      const res = await binanceCryptoApi.placePaperOrder({
        account_id: aid,
        symbol,
        market_type: mkt,
        side: posSide === 'LONG' ? 'SELL' : 'BUY',
        qty,
        reduce_only: mkt === 'swap',
        note: '一键平仓',
      })
      if (aid === activeAccountId) setSummary(res.summary)
      const acctsRes = await binanceCryptoApi.listPaperAccounts()
      setAccountsData(acctsRes)
      setFeedback({
        kind: 'ok',
        text: `【${aname}】已平仓 ${symbol}（实现盈亏 ${res.trade.realized_pnl_usdt >= 0 ? '+' : ''}${res.trade.realized_pnl_usdt} USDT）`,
      })
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setOrderBusy(false)
    }
  }

  const handleCloseAllPaper = async (targetAccountId: string, targetAccountName?: string) => {
    const isAll = targetAccountId === '__ALL__'
    const label = isAll ? '全部策略子账户' : targetAccountName || targetAccountId
    if (!window.confirm(`确认一键全平【${label}】的当前全部模拟持仓？（将按市价平回现金，保留成交记录与已实现盈亏）`)) {
      return
    }
    setOrderBusy(true)
    setFeedback(null)
    try {
      const res = await binanceCryptoApi.closeAllPaperPositions(targetAccountId)
      setAccountsData(res.accounts_data)
      if (!isAll && targetAccountId === activeAccountId) {
        const pRes = await binanceCryptoApi.getPaperSummary(activeAccountId)
        setSummary(pRes)
      } else if (isAll) {
        const pRes = await binanceCryptoApi.getPaperSummary(activeAccountId)
        setSummary(pRes)
      }
      setFeedback({
        kind: 'ok',
        text:
          res.total_closed_orders > 0
            ? `【${label}】已完成一键全平，共成交 ${res.total_closed_orders} 笔平仓单（已实现盈亏与成交明细已保留）。`
            : `【${label}】当前无持仓需要平仓。`,
      })
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setOrderBusy(false)
    }
  }

  const handleResetPaper = async (targetAccountId?: string, targetAccountName?: string, targetInitial?: number) => {
    const aid = targetAccountId || activeAccountId
    const aname = targetAccountName || activeAccount?.name || aid
    const initAmt = targetInitial || activeAccount?.initial_usdt || 10000
    setOrderBusy(true)
    setFeedback(null)
    try {
      const res = await binanceCryptoApi.resetPaper(initAmt, aid)
      if (aid === activeAccountId) setSummary(res)
      const acctsRes = await binanceCryptoApi.listPaperAccounts()
      setAccountsData(acctsRes)
      setFeedback({
        kind: 'ok',
        text: `【${aname}】模拟账户已重置为 ${initAmt.toLocaleString()} USDT（其他策略子账户不受影响）。`,
      })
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
  const isOnlineRunning = Boolean(sched?.enabled)
  const isNativeRunning = Boolean(nativeTrading?.running)
  const isCurrentEngineRunning = effectiveBackend === 'online' ? isOnlineRunning : isNativeRunning
  const hasPendingOnlineChanges = Boolean(
    isOnlineRunning &&
      sched &&
      (sched.preset_id !== presetId ||
        String(sched.interval || '1h').toLowerCase() !== holdToInterval(holdPeriod) ||
        Math.abs(Number(sched.leverage ?? 0.5) - Number(engineLev)) > 1e-6),
  )
  const isOnlineIdleRunning =
    effectiveBackend === 'online' && channel === 'simulate' && isOnlineRunning && !hasPendingOnlineChanges
  const totalRunningCount = accountsData?.totals?.running_count ?? (isOnlineRunning ? 1 : 0)

  const formattedOnlineLogs = useMemo(() => {
    const logs = sched?.logs || []
    if (!logs.length) {
      return `暂无【${activeAccount?.name || activeAccountId}】的在线模拟调仓日志。点击上方「启动在线模拟盘」或「执行在线调试预演」，系统将仅向当前策略子账户写入持仓与日志。`
    }
    return logs
      .map(
        l =>
          `[${l.time}] [${l.status}] ${l.interval} · ${l.mode} · ${l.preset_id} | 目标 ${l.target_count} 币 · 成交 ${l.executed_orders} 笔 — ${l.detail}`,
      )
      .join('\n')
  }, [sched?.logs, activeAccount?.name, activeAccountId])

  return (
    <div className="space-y-5">
      {/* ===================================================================== */}
      {/* SECTION 1: Sleek Top Bar & Compact Segmented Mode Switcher            */}
      {/* ===================================================================== */}
      <div className="rounded-xl border border-slate-800/80 bg-slate-900/80 px-5 py-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2.5">
            <Coins className="w-5 h-5 text-amber-400" />
            <h2 className="text-base font-semibold text-white tracking-tight">币安永续交易工作台</h2>
            <span
              className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full border text-[11px] ${
                isNativeRunning || totalRunningCount > 0
                  ? 'border-emerald-700/70 bg-emerald-950/50 text-emerald-300'
                  : 'border-slate-700 bg-slate-950 text-slate-400'
              }`}
            >
              <span className={`w-1.5 h-1.5 rounded-full ${isNativeRunning || totalRunningCount > 0 ? 'bg-emerald-400 animate-pulse' : 'bg-slate-500'}`} />
              {isNativeRunning
                ? `原生引擎 · PID ${nativeTrading?.pid}`
                : totalRunningCount > 0
                  ? `整点运行中 · ${totalRunningCount} 策略`
                  : '待机'}
            </span>
            <span
              className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full border text-[11px] ${
                liveStatus?.configured
                  ? 'border-emerald-700/60 bg-emerald-950/40 text-emerald-300'
                  : 'border-slate-700 bg-slate-950 text-slate-400'
              }`}
            >
              <KeyRound className="w-3 h-3" />
              {liveStatus?.configured ? 'API 已就绪' : 'API 未配置'}
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            {/* Compact Segmented Mode Switcher */}
            <div className="inline-flex rounded-lg border border-slate-700/80 bg-slate-950 p-0.5">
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
                      setShowOnlineFallbackBtn(false)
                    }}
                    className={`px-3 py-1.5 rounded-md text-xs font-medium transition-colors ${
                      active
                        ? ch === 'none'
                          ? 'bg-rose-600/85 text-white'
                          : ch === 'debug'
                            ? 'bg-sky-600/80 text-white'
                            : 'bg-emerald-600/85 text-white'
                        : 'text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    {m.label}
                  </button>
                )
              })}
            </div>

            <Link
              to="/backtest?market=crypto"
              className="px-2.5 py-1.5 rounded-lg border border-slate-700/80 text-slate-300 hover:bg-slate-800"
            >
              回测实验室
            </Link>
            <button
              onClick={refreshAll}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-700/80 text-slate-300 hover:bg-slate-800"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              刷新
            </button>
          </div>
        </div>
        <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
          <span>{meta.desc}</span>
          <span className="font-mono text-slate-500">1H 原版永续 · UTC 整点收盘对齐</span>
        </div>

        {feedback && (
          <div
            className={`mt-4 flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3.5 py-2.5 text-xs ${
              feedback.kind === 'ok'
                ? 'border-emerald-700/60 bg-emerald-950/40 text-emerald-200'
                : 'border-rose-700/60 bg-rose-950/40 text-rose-200'
            }`}
          >
            <div className="flex items-center gap-2">
              {feedback.kind === 'ok' ? (
                <CheckCircle2 className="w-4 h-4 shrink-0" />
              ) : (
                <AlertTriangle className="w-4 h-4 shrink-0" />
              )}
              <span>{feedback.text}</span>
            </div>
            {showOnlineFallbackBtn && channel !== 'none' && (
              <button
                type="button"
                onClick={() => {
                  setEngineBackend('online')
                  runOnlineSimulation(channel === 'simulate')
                }}
                className="inline-flex items-center gap-1 px-3 py-1 rounded-md bg-emerald-600 hover:bg-emerald-500 text-white font-medium shrink-0"
              >
                <Zap className="w-3.5 h-3.5" />
                改用在线实时行情模拟盘立即运行
              </button>
            )}
          </div>
        )}
      </div>

      {/* 5-Source Data Feed Health Light & 150+ Equity Perp Catalog Strip */}
          {feedHealth && (
            <div
              data-testid="crypto-feed-health-strip"
              className="rounded-xl border border-slate-800/90 bg-slate-900/80 px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs"
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-slate-400 font-medium">五路数据源健康灯</span>
                {feedHealth.feeds.map(f => {
                  const dotCls =
                    f.status === 'ok'
                      ? 'bg-emerald-400'
                      : f.status === 'degraded'
                        ? 'bg-amber-400'
                        : f.status === 'offline'
                          ? 'bg-rose-400'
                          : 'bg-slate-500'
                  const ageText =
                    f.cache_age_minutes !== null
                      ? f.cache_age_minutes < 60
                        ? `${Math.round(f.cache_age_minutes)}m前`
                        : `${(f.cache_age_minutes / 60).toFixed(1)}h前`
                      : '待首次拉取'
                  return (
                    <span
                      key={f.id}
                      title={`${f.role} · ${f.detail}${f.latency_ms ? ` · ${f.latency_ms}ms` : ''}`}
                      className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full border border-slate-800 bg-slate-950/80 text-[11px] text-slate-300"
                    >
                      <span className={`w-1.5 h-1.5 rounded-full ${dotCls}`} />
                      <span>{f.name.split(' ')[0]}</span>
                      <span className="text-slate-500 font-mono">
                        {f.latency_ms ? `${f.latency_ms}ms` : ageText}
                      </span>
                    </span>
                  )
                })}
                {equityCatalog && (
                  <span
                    title={`美股 ${equityCatalog.categories.US_EQUITY?.count || 0} / ETF指数 ${equityCatalog.categories.US_ETF_INDEX?.count || 0} / 港股 ${equityCatalog.categories.HK_EQUITY?.count || 0} / 韩股 ${equityCatalog.categories.KR_EQUITY?.count || 0} / 商品 ${equityCatalog.categories.COMMODITY?.count || 0}`}
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full border border-sky-700/50 bg-sky-950/40 text-[11px] text-sky-200"
                  >
                    股票/商品永续净化库 {equityCatalog.total_excluded_from_crypto} 标的
                  </span>
                )}
                {btcRegime && btcRegime.status === 'ready' && (() => {
                  const st = btcRegime.state
                  const label =
                    st === 'volatile'
                      ? 'BTC 极端波动(建议减半杠杆)'
                      : st === 'trend'
                        ? btcRegime.direction === 'long'
                          ? 'BTC 趋势偏多'
                          : 'BTC 趋势偏空'
                        : st === 'range'
                          ? 'BTC 低趋势震荡'
                          : 'BTC 趋势过渡'
                  const cls =
                    st === 'volatile'
                      ? 'border-rose-500/60 bg-rose-950/50 text-rose-200'
                      : st === 'trend'
                        ? 'border-emerald-600/60 bg-emerald-950/40 text-emerald-200'
                        : 'border-amber-600/50 bg-amber-950/40 text-amber-200'
                  return (
                    <span
                      data-testid="btc-market-regime-badge"
                      title={btcRegime.summary}
                      className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full border text-[11px] font-medium ${cls}`}
                    >
                      <span>{label}</span>
                      <span className="font-mono opacity-85">
                        ADX {btcRegime.adx?.toFixed(1) ?? '-'} · ATR {btcRegime.atr_pct?.toFixed(2) ?? '-'}%
                        {btcRegime.volatility_percentile !== null ? ` (P${Math.round(btcRegime.volatility_percentile)})` : ''}
                      </span>
                    </span>
                  )
                })()}
                {feedHealth.proxy?.detected && (
                  <span
                    title={`系统代理已识别 (${feedHealth.proxy.source}): ${feedHealth.proxy.proxy_url || ''}，localhost 已自动绕过`}
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full border border-slate-700 bg-slate-950 text-[11px] text-slate-300"
                  >
                    代理 {feedHealth.proxy.source.replace('env:', '')}
                  </span>
                )}
              </div>
              <button
                type="button"
                disabled={feedProbing}
                onClick={() => loadFeedHealth(true)}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-700 bg-slate-950 text-slate-300 hover:bg-slate-800 disabled:opacity-50 text-[11px]"
              >
                <RefreshCw className={`w-3 h-3 ${feedProbing ? 'animate-spin' : ''}`} />
                {feedProbing ? '探测中...' : '实时探测'}
              </button>
            </div>
          )}


      {/* ===================================================================== */}
      {/* MULTI-STRATEGY ISOLATED SUB-ACCOUNT SWITCHER BAR (Paper / Debug)      */}
      {/* ===================================================================== */}
      {channel !== 'none' && (
        <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <Layers className="w-4 h-4 text-emerald-400" />
              <span className="text-sm font-semibold text-white">多策略独立模拟账户</span>
              <span className="text-[11px] text-slate-400">
                每个策略拥有独立持仓、现金、盈亏、成交与日志，切换即分账查看
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-2 text-xs">
              {accountsData && (
                <span className="px-2.5 py-1 rounded-full border border-slate-800 bg-slate-950 text-slate-300">
                  共 <strong className="text-white">{accountsData.totals.account_count}</strong> 个策略 · 汇总权益{' '}
                  <strong className="text-emerald-300">
                    ${accountsData.totals.equity_usdt.toLocaleString(undefined, { maximumFractionDigits: 2 })}
                  </strong>
                </span>
              )}
              <button
                type="button"
                data-testid="close-all-paper-global-btn"
                onClick={() => handleCloseAllPaper('__ALL__')}
                disabled={orderBusy || !(accountsData?.totals?.positions_count)}
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-rose-700/70 bg-rose-950/40 hover:bg-rose-900/50 text-rose-200 font-medium disabled:opacity-40"
              >
                <Square className="w-3 h-3" />
                全部策略一键全平
              </button>
              <button
                type="button"
                onClick={() => setShowCreateAccount(v => !v)}
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-medium"
              >
                <Plus className="w-3.5 h-3.5" />
                新建策略实例
              </button>
            </div>
          </div>

          {/* Strategy Instance Tabs */}
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setViewScope('all')}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs border transition-colors ${
                viewScope === 'all'
                  ? 'border-amber-500/70 bg-amber-950/40 text-amber-200 font-medium'
                  : 'border-slate-800 bg-slate-950 text-slate-300 hover:border-slate-700 hover:text-white'
              }`}
            >
              <Layers className="w-3.5 h-3.5" />
              全部策略汇总 ({accounts.length})
            </button>

            {accounts.map(acct => {
              const isSelected = viewScope === 'single' && activeAccountId === acct.account_id
              return (
                <button
                  key={acct.account_id}
                  type="button"
                  onClick={() => handleSelectAccount(acct.account_id)}
                  className={`inline-flex items-center gap-2 px-3 py-1.5 rounded-lg text-xs border transition-colors ${
                    isSelected
                      ? 'border-emerald-500/70 bg-emerald-950/45 text-white font-medium'
                      : 'border-slate-800 bg-slate-950 text-slate-300 hover:border-slate-700 hover:text-white'
                  }`}
                >
                  <span
                    className={`w-2 h-2 rounded-full ${
                      acct.running ? 'bg-emerald-400 animate-pulse' : 'bg-slate-600'
                    }`}
                    title={acct.running ? '定时轮询运行中' : '未启动轮询'}
                  />
                  <span>{acct.name}</span>
                  <span
                    className={`font-mono text-[11px] ${
                      acct.total_return_pct >= 0 ? 'text-emerald-400' : 'text-rose-400'
                    }`}
                  >
                    {acct.total_return_pct >= 0 ? '+' : ''}
                    {acct.total_return_pct.toFixed(2)}%
                  </span>
                  {(acct.preset_mismatch || acct.ledger_strategy_mismatch) && (
                    <span
                      className="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300 border border-amber-500/40"
                      title={
                        acct.preset_mismatch
                          ? `账户名称/ID 指向 ${acct.expected_preset_id}，但当前运行 ${acct.preset_id}`
                          : `账本中残留其他策略成交记录：${(acct.ledger_mismatch_presets || []).join(', ')}`
                      }
                    >
                      {acct.preset_mismatch ? '预设错配' : '旧策略残留'}
                    </span>
                  )}
                  <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-800/90 text-slate-400">
                    {acct.positions_count}仓
                  </span>
                </button>
              )
            })}
          </div>

          {/* Preset Mismatch Warning & One-Click Repair Banner */}
          {viewScope === 'single' && activeAccount?.preset_mismatch && activeAccount.expected_preset_id && (
            <div className="rounded-lg border border-amber-500/50 bg-amber-950/35 px-3.5 py-2.5 text-xs text-amber-100 flex flex-wrap items-center justify-between gap-2">
              <div className="space-y-0.5">
                <div className="font-semibold text-amber-300">
                  检测到子账户预设错配：「{activeAccount.name}」当前实际运行的是 {shortPresetLabel(presets, activeAccount.preset_id)}（{activeAccount.preset_id}），而不是 {shortPresetLabel(presets, activeAccount.expected_preset_id)}（{activeAccount.expected_preset_id}）
                </div>
                <div className="text-[11px] text-amber-200/80">
                  这会导致该子账户与同名预设跑出完全相同的选币与持仓。点击右侧按钮可一键修正绑定并按真实策略重算。
                </div>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                <button
                  type="button"
                  disabled={engineBusy}
                  onClick={() => handleRepairPresetMismatch(activeAccount, true)}
                  className="px-2.5 py-1.5 rounded-lg bg-amber-500 hover:bg-amber-400 text-slate-950 font-semibold disabled:opacity-50"
                >
                  修正并重置账本重跑
                </button>
                <button
                  type="button"
                  disabled={engineBusy}
                  onClick={() => handleRepairPresetMismatch(activeAccount, false)}
                  className="px-2.5 py-1.5 rounded-lg border border-amber-400/50 bg-amber-950/60 hover:bg-amber-900/60 text-amber-100 disabled:opacity-50"
                >
                  仅修正预设重算
                </button>
              </div>
            </div>
          )}

          {/* Inline Create Strategy Sub-Account Form */}
          {showCreateAccount && (
            <div className="rounded-lg border border-emerald-800/50 bg-slate-950/90 p-3.5 space-y-3 text-xs">
              <div className="flex items-center justify-between">
                <span className="font-semibold text-emerald-200">新建独立策略模拟子账户</span>
                <span className="text-[11px] text-slate-400">创建后自动分配独立 JSON 账本与独立定时调度任务</span>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-5 gap-2.5">
                <div className="md:col-span-2">
                  <label className="block text-slate-400 mb-1">选币策略预设</label>
                  <select
                    value={newAcctPresetId}
                    onChange={e => setNewAcctPresetId(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-slate-100"
                  >
                    {presets.map(p => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-slate-400 mb-1">K 线周期</label>
                  <select
                    value={newAcctHold}
                    onChange={e => setNewAcctHold(e.target.value as '1H' | '4H' | '1D')}
                    className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-slate-100"
                  >
                    <option value="1H">1H（1 小时线）</option>
                    <option value="4H">4H（4 小时线）</option>
                    <option value="1D">1D（日线）</option>
                  </select>
                </div>
                <div>
                  <label className="block text-slate-400 mb-1">初始资金 (USDT) / 杠杆</label>
                  <div className="flex gap-1.5">
                    <input
                      type="number"
                      min={100}
                      step={1000}
                      value={newAcctInitial}
                      onChange={e => setNewAcctInitial(Number(e.target.value) || 10000)}
                      className="w-2/3 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-slate-100"
                    />
                    <input
                      type="number"
                      min={0.1}
                      max={5}
                      step={0.1}
                      value={newAcctLev}
                      onChange={e => setNewAcctLev(Number(e.target.value) || 1)}
                      className="w-1/3 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-slate-100"
                      title="杠杆倍数"
                    />
                  </div>
                </div>
                <div>
                  <label className="block text-slate-400 mb-1">实例名称（可选）</label>
                  <input
                    type="text"
                    value={newAcctName}
                    onChange={e => setNewAcctName(e.target.value)}
                    placeholder="留空自动命名"
                    className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-slate-100"
                  />
                </div>
              </div>
              <div className="flex items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setShowCreateAccount(false)}
                  className="px-3 py-1.5 rounded-lg border border-slate-700 text-slate-300 hover:bg-slate-800"
                >
                  取消
                </button>
                <button
                  type="button"
                  onClick={handleCreateAccount}
                  disabled={createBusy}
                  className="inline-flex items-center gap-1 px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-medium disabled:opacity-50"
                >
                  <Plus className="w-3.5 h-3.5" />
                  {createBusy ? '创建中...' : '确认创建并切换'}
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {/* ===================================================================== */}
      {/* ALL-STRATEGY COMPARISON OVERVIEW (when viewScope === 'all')           */}
      {/* ===================================================================== */}
      {channel !== 'none' && viewScope === 'all' && accountsData && (
        <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                <Layers className="w-4 h-4 text-amber-400" />
                全部策略模拟账户 · 横向对比与汇总看板
              </h3>
              <p className="text-xs text-slate-400 mt-0.5">
                汇总所有运行中与待机策略子账户的实时权益与盈亏；点击任意行「进入账户」可单独查看其持仓、成交与日志。
              </p>
            </div>
          </div>

          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
              <div className="text-[11px] text-slate-400">汇总总权益 (USDT)</div>
              <div className="text-base font-semibold text-white mt-0.5">
                ${accountsData.totals.equity_usdt.toLocaleString(undefined, { maximumFractionDigits: 2 })}
              </div>
              <div className="text-[11px] text-slate-500 mt-0.5">
                初始 ${accountsData.totals.initial_usdt.toLocaleString(undefined, { maximumFractionDigits: 2 })}
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
              <div className="text-[11px] text-slate-400">汇总浮动盈亏</div>
              <div
                className={`text-base font-semibold mt-0.5 ${
                  accountsData.totals.unrealized_pnl_usdt >= 0 ? 'text-emerald-400' : 'text-rose-400'
                }`}
              >
                {accountsData.totals.unrealized_pnl_usdt >= 0 ? '+' : ''}
                {accountsData.totals.unrealized_pnl_usdt.toFixed(2)} USDT
              </div>
              <div className="text-[11px] text-slate-500 mt-0.5">
                已实现 {accountsData.totals.realized_pnl_usdt >= 0 ? '+' : ''}
                {accountsData.totals.realized_pnl_usdt.toFixed(2)} USDT
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
              <div className="text-[11px] text-slate-400">汇总累计收益率</div>
              <div
                className={`text-base font-semibold mt-0.5 ${
                  accountsData.totals.total_return_pct >= 0 ? 'text-emerald-400' : 'text-rose-400'
                }`}
              >
                {accountsData.totals.total_return_pct >= 0 ? '+' : ''}
                {accountsData.totals.total_return_pct.toFixed(2)}%
              </div>
              <div className="text-[11px] text-slate-500 mt-0.5">
                累计手续费 -{accountsData.totals.total_fees_usdt.toFixed(2)} USDT
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
              <div className="text-[11px] text-slate-400">运行策略 / 总持仓</div>
              <div className="text-base font-semibold text-slate-100 mt-0.5">
                {accountsData.totals.running_count} / {accountsData.totals.account_count} 运行中
              </div>
              <div className="text-[11px] text-slate-500 mt-0.5">
                共 {accountsData.totals.positions_count} 个持仓 · {accountsData.totals.trades_count} 笔成交
              </div>
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="text-slate-400 border-b border-slate-800">
                <tr>
                  <th className="py-2 pr-3">策略子账户</th>
                  <th className="py-2 px-3">预设 / 周期 / 杠杆</th>
                  <th className="py-2 px-3">运行状态</th>
                  <th className="py-2 px-3 text-right">账户权益 (USDT)</th>
                  <th className="py-2 px-3 text-right">浮动盈亏</th>
                  <th className="py-2 px-3 text-right">收益率</th>
                  <th className="py-2 px-3 text-right">持仓 / 成交</th>
                  <th className="py-2 pl-3 text-right">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {accounts.map(acct => (
                  <tr key={acct.account_id} className="hover:bg-slate-800/30">
                    <td className="py-2.5 pr-3">
                      <div className="font-medium text-white">{acct.name}</div>
                      <div className="text-[10px] text-slate-500 font-mono">{acct.account_id}</div>
                    </td>
                    <td className="py-2.5 px-3 text-slate-300">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span>{shortPresetLabel(presets, acct.preset_id)}</span>
                        {(acct.preset_mismatch || acct.ledger_strategy_mismatch) && (
                          <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300 border border-amber-500/40">
                            {acct.preset_mismatch ? `错配→应为 ${shortPresetLabel(presets, acct.expected_preset_id || '')}` : '含旧策略成交'}
                          </span>
                        )}
                      </div>
                      <div className="text-[11px] text-slate-500">
                        {acct.interval.toUpperCase()} · {acct.leverage}x
                      </div>
                    </td>
                    <td className="py-2.5 px-3">
                      <span
                        className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full border text-[11px] ${
                          acct.running
                            ? 'border-emerald-700/70 bg-emerald-950/50 text-emerald-300'
                            : 'border-slate-700 bg-slate-900 text-slate-400'
                        }`}
                      >
                        <span
                          className={`w-1.5 h-1.5 rounded-full ${acct.running ? 'bg-emerald-400' : 'bg-slate-500'}`}
                        />
                        {acct.running ? '轮询运行中' : '待机'}
                      </span>
                      {acct.last_run_at && (
                        <div className="text-[10px] text-slate-500 mt-0.5">{acct.last_run_at}</div>
                      )}
                    </td>
                    <td className="py-2.5 px-3 text-right font-mono text-white">
                      ${acct.equity_usdt.toLocaleString(undefined, { maximumFractionDigits: 2 })}
                    </td>
                    <td
                      className={`py-2.5 px-3 text-right font-mono ${
                        acct.unrealized_pnl_usdt >= 0 ? 'text-emerald-400' : 'text-rose-400'
                      }`}
                    >
                      {acct.unrealized_pnl_usdt >= 0 ? '+' : ''}
                      {acct.unrealized_pnl_usdt.toFixed(2)}
                    </td>
                    <td
                      className={`py-2.5 px-3 text-right font-mono font-medium ${
                        acct.total_return_pct >= 0 ? 'text-emerald-400' : 'text-rose-400'
                      }`}
                    >
                      {acct.total_return_pct >= 0 ? '+' : ''}
                      {acct.total_return_pct.toFixed(2)}%
                    </td>
                    <td className="py-2.5 px-3 text-right font-mono text-slate-300">
                      {acct.positions_count} 仓 / {acct.trades_count} 笔
                    </td>
                    <td className="py-2.5 pl-3 text-right">
                      <div className="inline-flex items-center gap-1.5">
                        {(acct.preset_mismatch || acct.ledger_strategy_mismatch) && (
                          <button
                            type="button"
                            disabled={engineBusy}
                            onClick={() => handleRepairPresetMismatch(acct, true)}
                            className="px-2.5 py-1 rounded bg-amber-500 hover:bg-amber-400 text-slate-950 font-semibold disabled:opacity-50"
                            title="修正绑定预设、重置账本并立即按正确策略重跑"
                          >
                            修正重跑
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => handleSelectAccount(acct.account_id)}
                          className="px-2.5 py-1 rounded border border-emerald-700/60 bg-emerald-950/40 text-emerald-200 hover:bg-emerald-900/50"
                        >
                          进入账户
                        </button>
                        {acct.account_id !== 'default' && (
                          <button
                            type="button"
                            onClick={() => handleDeleteAccount(acct.account_id, acct.name)}
                            disabled={orderBusy}
                            className="p-1 rounded border border-slate-700 text-slate-400 hover:text-rose-300 hover:border-rose-700/60"
                            title="删除该策略子账户"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* ===================================================================== */}
      {/* SECTION 2: Unified Strategy, Position Mgmt & Engine Console           */}
      {/* ===================================================================== */}
      {(channel === 'none' || viewScope === 'single') && (
        <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-semibold text-white flex flex-wrap items-center gap-2">
                <ShieldCheck className={`w-4 h-4 ${meta.accent}`} />
                <span>策略配置、仓位管理与执行引擎控制</span>
                {channel !== 'none' && activeAccount && (
                  <span className="text-[11px] font-normal px-2 py-0.5 rounded-full border border-emerald-700/60 bg-emerald-950/50 text-emerald-200">
                    当前子账户：{activeAccount.name}
                  </span>
                )}
              </h3>
              <p className="text-xs text-slate-400 mt-0.5">
                {effectiveBackend === 'online'
                  ? '在线实时行情模拟引擎：无需本地 BMAC 数据中心，直接拉取币安公开实时行情按所选策略自动调仓，仅写入当前选中子账户。'
                  : '本机原生引擎：零修改直调原版 position_mgmt_trading/startup.py，启动前全量校验选币因子与仓位管理因子。'}
              </p>
            </div>

            {/* Engine Backend Switcher (Paper / Debug supports Online & Native; Live is Native only) */}
            {channel !== 'none' && (
              <div className="inline-flex rounded-lg border border-slate-700 bg-slate-950 p-0.5 text-xs">
                <button
                  type="button"
                  onClick={() => {
                    setEngineBackend('online')
                    setShowOnlineFallbackBtn(false)
                  }}
                  className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md transition-colors ${
                    effectiveBackend === 'online'
                      ? 'bg-emerald-600/25 text-emerald-200 border border-emerald-500/40 font-medium'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  <Cloud className="w-3.5 h-3.5" />
                  在线行情模拟（云端可用）
                </button>
                <button
                  type="button"
                  onClick={() => setEngineBackend('native')}
                  className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md transition-colors ${
                    effectiveBackend === 'native'
                      ? 'bg-amber-600/25 text-amber-200 border border-amber-500/40 font-medium'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  <HardDrive className="w-3.5 h-3.5" />
                  本机原版 BMAC 引擎
                </button>
              </div>
            )}
          </div>

          {selectedPreset && channel !== 'none' && (
            <div className="text-[11px] text-slate-400 flex flex-wrap items-center justify-between gap-2 px-0.5">
              <span>
                因子结构：选币 <strong className="text-slate-200">{selectedPreset.factor_list.length}</strong> · 过滤{' '}
                <strong className="text-slate-200">
                  {selectedPreset.filter_list.length + selectedPreset.filter_list_post.length}
                </strong>{' '}
                · 持仓 <strong className="text-slate-200">{selectedPreset.hold_period_bars}</strong> 根 · 偏移{' '}
                <strong className="text-slate-200">{selectedPreset.offset_count}</strong>
              </span>
              {autoDetectedHint && <span className="text-slate-500">{autoDetectedHint}</span>}
            </div>
          )}

          {/* Row 1: Unified Strategy & Position Management Controls */}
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

          {/* Optional Rotation Factor row (when native RotationStrategy selected) */}
          {effectiveBackend === 'native' && positionStrategy === 'RotationStrategy' && (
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

          {/* Row 2: Managed BMAC Real-Time Data Center v1.1.12 + Path Link (only in native mode) */}
          {effectiveBackend === 'native' && (
            <div className="space-y-3 text-xs">
              {bmacStatus?.framework_present && (
                <div className="rounded-lg border border-slate-800 bg-slate-950/75 p-3 space-y-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-semibold text-slate-100">BMAC 实时数据中心 (v1.1.12 原版)</span>
                      <span
                        className={`px-2 py-0.5 rounded-full border text-[11px] ${
                          bmacStatus.running
                            ? 'border-emerald-700/70 bg-emerald-950/50 text-emerald-300'
                            : 'border-slate-700 bg-slate-900 text-slate-400'
                        }`}
                      >
                        {bmacStatus.running ? `运行中 · PID ${bmacStatus.pid}` : '未启动'}
                      </span>
                      <span
                        className={`px-2 py-0.5 rounded-full border text-[11px] ${
                          bmacStatus.storage_ready
                            ? 'border-emerald-700/60 bg-emerald-950/40 text-emerald-300'
                            : 'border-amber-700/60 bg-amber-950/35 text-amber-300'
                        }`}
                      >
                        {bmacStatus.storage_ready ? '数据目录已就绪' : '待拉数初始化'}
                      </span>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <button
                        type="button"
                        onClick={handleStartBmac}
                        disabled={bmacBusy || bmacStatus.running}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-amber-600 hover:bg-amber-500 text-white font-medium disabled:opacity-40"
                      >
                        <Play className="w-3 h-3" />
                        {bmacBusy ? '启动中...' : '启动 BMAC'}
                      </button>
                      <button
                        type="button"
                        onClick={handleStopBmac}
                        disabled={bmacBusy || !bmacStatus.running}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-slate-700 bg-slate-800 hover:bg-slate-700 text-slate-200 disabled:opacity-40"
                      >
                        <Square className="w-3 h-3" />
                        停止
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          if (bmacStatus.storage_path) {
                            setRtPath(bmacStatus.storage_path)
                            binanceCryptoApi.checkNativePath(bmacStatus.storage_path, 'trading').then(setRtCheck).catch(() => {})
                          }
                        }}
                        className="px-2.5 py-1 rounded-md border border-slate-700 text-slate-300 hover:bg-slate-800"
                      >
                        同步路径到引擎
                      </button>
                      <button
                        type="button"
                        onClick={() => setShowBmacDrawer(v => !v)}
                        className="px-2.5 py-1 rounded-md border border-slate-700 text-slate-400 hover:text-slate-200 hover:bg-slate-800"
                      >
                        {showBmacDrawer ? '收起设置与日志' : '设置与日志'}
                      </button>
                    </div>
                  </div>

                  {showBmacDrawer && (
                    <div className="border-t border-slate-800 pt-2.5 space-y-2.5">
                      <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
                        <div>
                          <label className="block text-slate-400 mb-1">BMAC 数据存储目录 (storage_path)</label>
                          <input
                            type="text"
                            value={bmacStoragePath}
                            onChange={e => setBmacStoragePath(e.target.value)}
                            placeholder="留空则默认存入 backend/data_cache/bmac_data"
                            className="w-full rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-slate-100 font-mono text-[11px]"
                          />
                        </div>
                        <div>
                          <label className="block text-slate-400 mb-1">HTTP 代理（直连受限时填，如 http://127.0.0.1:7890）</label>
                          <input
                            type="text"
                            value={bmacProxy}
                            onChange={e => setBmacProxy(e.target.value)}
                            placeholder="可选，默认读取币安设置中的代理"
                            className="w-full rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-slate-100 font-mono text-[11px]"
                          />
                        </div>
                        <div className="flex items-end gap-3">
                          <div className="w-28">
                            <label className="block text-slate-400 mb-1">1H K 线根数</label>
                            <input
                              type="number"
                              min={200}
                              max={25000}
                              step={200}
                              value={bmacKlineCount}
                              onChange={e => setBmacKlineCount(Number(e.target.value) || 2000)}
                              className="w-full rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-slate-100"
                            />
                          </div>
                          <label className="inline-flex items-center gap-1.5 text-slate-300 pb-1.5 cursor-pointer">
                            <input
                              type="checkbox"
                              checked={bmacAllOffsets}
                              onChange={e => setBmacAllOffsets(e.target.checked)}
                            />
                            <span>全部 12 偏移 (0m~55m)</span>
                          </label>
                        </div>
                      </div>
                      <pre className="rounded-md border border-slate-800 bg-black/50 p-2.5 text-[11px] font-mono text-slate-300 max-h-36 overflow-y-auto whitespace-pre-wrap">
                        {bmacStatus.logs_tail?.trim() || '暂无 BMAC 运行日志。点击「启动 BMAC」将零修改拉起原版 realtime_data.py。'}
                      </pre>
                    </div>
                  )}
                </div>
              )}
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
          )}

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
                disabled={engineBusy || isOnlineIdleRunning || (effectiveBackend === 'native' && isNativeRunning)}
                className={`inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-medium transition-colors ${
                  isOnlineIdleRunning
                    ? 'border border-emerald-700/60 bg-emerald-950/30 text-emerald-300 cursor-default'
                    : `disabled:opacity-50 ${meta.btnClass}`
                }`}
              >
                {isOnlineIdleRunning ? (
                  <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
                ) : (
                  <Play className="w-3.5 h-3.5" />
                )}
                {engineBusy
                  ? '执行中...'
                  : isOnlineIdleRunning
                    ? '运行中（整点自动调仓）'
                    : effectiveBackend === 'online' && channel === 'simulate' && hasPendingOnlineChanges
                      ? '应用新配置并生效'
                      : effectiveBackend === 'online'
                        ? meta.onlineStartLabel
                        : meta.startLabel}
              </button>

              {effectiveBackend === 'online' && channel === 'simulate' && isOnlineRunning && (
                <button
                  type="button"
                  onClick={() => runOnlineSimulation(true)}
                  disabled={engineBusy}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-medium border border-emerald-700/60 bg-emerald-950/40 hover:bg-emerald-900/40 text-emerald-200 disabled:opacity-50"
                >
                  <Zap className="w-3.5 h-3.5" />
                  立即再调仓一次
                </button>
              )}

              <button
                type="button"
                onClick={handleStopEngine}
                disabled={engineBusy || !isCurrentEngineRunning}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-medium border border-slate-700 bg-slate-800 hover:bg-slate-700 text-slate-200 disabled:opacity-40"
              >
                <Square className="w-3.5 h-3.5" />
                {effectiveBackend === 'online' ? '停止定时轮询' : '停止进程'}
              </button>

              <button
                type="button"
                onClick={() => {
                  setShowEngineLogs(v => !v)
                  if (!showEngineLogs) handleRefreshLogs()
                }}
                className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-lg text-xs border transition-colors ${
                  showEngineLogs
                    ? 'border-sky-600/60 bg-sky-950/40 text-sky-200'
                    : 'border-slate-700 text-slate-300 hover:bg-slate-800'
                }`}
              >
                <Terminal className="w-3.5 h-3.5" />
                {showEngineLogs ? '收起执行日志' : '查看执行日志'}
              </button>
            </div>

            {effectiveBackend === 'native' && audit && (
              <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                <span
                  className={`px-2 py-0.5 rounded-full border ${
                    audit.all_present
                      ? 'border-emerald-700/60 bg-emerald-950/40 text-emerald-300'
                      : 'border-rose-700/60 bg-rose-950/40 text-rose-300'
                  }`}
                >
                  {audit.all_present ? '因子零遗漏校验通过' : `缺失 ${audit.missing_items?.length ?? 0} 项`}
                </span>
                <span className="px-2 py-0.5 rounded-full border border-slate-700 bg-slate-950 text-slate-300">
                  选币因子 {audit.coin_factors?.length ?? 0}
                </span>
                <span className="px-2 py-0.5 rounded-full border border-slate-700 bg-slate-950 text-slate-300">
                  仓位因子 {audit.position_factors?.length ?? 0}
                </span>
              </div>
            )}
          </div>

          {/* Collapsible Live Log Viewer (collapsed by default for clean workspace) */}
          {showEngineLogs && (
            <div className="rounded-lg border border-slate-800 bg-slate-950 overflow-hidden">
              <div className="flex items-center justify-between px-3 py-1.5 border-b border-slate-800 text-[11px] text-slate-400">
                <span className="inline-flex items-center gap-1.5">
                  <Terminal className="w-3.5 h-3.5 text-slate-500" />
                  {effectiveBackend === 'online'
                    ? `在线模拟执行日志 · ${activeAccount?.name || activeAccountId}`
                    : '原生引擎实时日志（运行中每 3 秒自动刷新）'}
                </span>
                <div className="flex items-center gap-2">
                  <span>
                    {effectiveBackend === 'online'
                      ? sched?.last_run_at
                        ? `最近执行：${sched.last_run_at}`
                        : '尚未执行'
                      : nativeTrading?.started_at
                        ? `最近启动：${nativeTrading.started_at.slice(0, 19).replace('T', ' ')} UTC`
                        : '尚未启动'}
                  </span>
                  <button
                    type="button"
                    onClick={handleRefreshLogs}
                    className="text-slate-400 hover:text-white"
                    title="刷新日志"
                  >
                    <RefreshCw className="w-3 h-3" />
                  </button>
                </div>
              </div>
              <pre className="p-3 text-[11px] leading-relaxed text-slate-300 font-mono max-h-52 overflow-y-auto whitespace-pre-wrap">
                {effectiveBackend === 'online'
                  ? formattedOnlineLogs
                  : nativeTrading?.logs_tail?.trim() ||
                    '暂无日志。请先配置并检测本机 BMAC 数据中心目录，然后点击上方启动按钮。'}
              </pre>
            </div>
          )}
        </div>
      )}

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
      ) : viewScope === 'single' ? (
        /* Paper / Debug Per-Strategy Independent Boxes (N strategies = N independent boxes) */
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 px-1">
            <div className="flex flex-wrap items-center gap-2">
              <Wallet className="w-4 h-4 text-emerald-400" />
              <h3 className="text-sm font-semibold text-white">各策略模拟账户持仓与成交明细</h3>
              <span className="text-[11px] px-2 py-0.5 rounded-full border border-emerald-700/50 bg-emerald-950/40 text-emerald-200">
                共 {accounts.length} 个策略 · 每个策略独立一框
              </span>
            </div>
            <div className="inline-flex rounded-lg border border-slate-800 bg-slate-950 p-0.5 text-xs">
              <button
                type="button"
                onClick={() => setShowAllStrategyBoxes(true)}
                className={`px-3 py-1 rounded-md transition-colors ${
                  showAllStrategyBoxes ? 'bg-emerald-600/30 text-emerald-200 font-medium' : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                全部策略分框显示 ({accounts.length} 框)
              </button>
              <button
                type="button"
                onClick={() => setShowAllStrategyBoxes(false)}
                className={`px-3 py-1 rounded-md transition-colors ${
                  !showAllStrategyBoxes ? 'bg-slate-800 text-white font-medium' : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                仅看当前控制策略 (1 框)
              </button>
            </div>
          </div>

          {(showAllStrategyBoxes
            ? accounts
            : accounts.filter(a => a.account_id === activeAccountId)
          ).map((acct, idx) => {
            const tab = paperTabByAccount[acct.account_id] || 'positions'
            const setCardTab = (nextTab: 'positions' | 'trades' | 'scorecard' | 'manual') => {
              setPaperTabByAccount(prev => ({ ...prev, [acct.account_id]: nextTab }))
              if (nextTab === 'scorecard') {
                void loadScorecard(acct.account_id)
              }
            }
            const isSelected = acct.account_id === activeAccountId
            const cardPositions = acct.positions || (isSelected ? summary?.positions || [] : [])
            const cardTrades = acct.trades || (isSelected ? summary?.trades || [] : [])
            const availMargin = acct.available_margin_usdt ?? acct.cash_usdt
            const usedMargin = acct.used_margin_usdt ?? 0
            const longNotional = acct.long_notional_usdt ?? 0
            const shortNotional = acct.short_notional_usdt ?? 0
            const levRatio = acct.leverage_ratio ?? 0

            return (
              <div
                key={acct.account_id}
                data-testid={`strategy-paper-box-${acct.account_id}`}
                className={`rounded-xl border p-5 space-y-4 transition-colors ${
                  isSelected
                    ? 'border-emerald-700/70 bg-slate-900/95'
                    : 'border-slate-800 bg-slate-900/90'
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="inline-flex items-center justify-center w-5 h-5 rounded-md bg-slate-800 text-[11px] font-mono text-slate-300">
                      #{idx + 1}
                    </span>
                    <Wallet className="w-4 h-4 text-emerald-400" />
                    <h4 className="text-sm font-semibold text-white">
                      模拟账户持仓与成交明细 · {acct.name}
                    </h4>
                    <span
                      className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full border text-[11px] ${
                        acct.running
                          ? 'border-emerald-700/70 bg-emerald-950/50 text-emerald-300'
                          : 'border-slate-700 bg-slate-950 text-slate-400'
                      }`}
                    >
                      <span className={`w-1.5 h-1.5 rounded-full ${acct.running ? 'bg-emerald-400 animate-pulse' : 'bg-slate-500'}`} />
                      {acct.running ? '轮询运行中' : '待机'}
                    </span>
                    <span
                      className={`text-[11px] px-2 py-0.5 rounded-full border ${
                        acct.preset_mismatch || acct.ledger_strategy_mismatch
                          ? 'border-amber-500/60 bg-amber-950/50 text-amber-200'
                          : 'border-slate-700 bg-slate-950 text-slate-300'
                      }`}
                    >
                      {shortPresetLabel(presets, acct.preset_id)} · {acct.interval.toUpperCase()} · {acct.leverage}x
                    </span>
                    {(acct.preset_mismatch || acct.ledger_strategy_mismatch) && (
                      <span className="text-[11px] px-2 py-0.5 rounded-full border border-amber-500/60 bg-amber-500/20 text-amber-300 font-medium">
                        {acct.preset_mismatch ? '预设错配' : '账本残留旧策略'}
                      </span>
                    )}
                    {isSelected ? (
                      <span className="text-[11px] px-2 py-0.5 rounded-full border border-emerald-600/60 bg-emerald-950/60 text-emerald-200">
                        当前上方控制中
                      </span>
                    ) : (
                      <button
                        type="button"
                        onClick={() => handleSelectAccount(acct.account_id)}
                        className="text-[11px] px-2 py-0.5 rounded-full border border-slate-700 text-slate-300 hover:border-emerald-600/60 hover:text-emerald-200"
                      >
                        切到上方控制
                      </button>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <div className="inline-flex rounded-lg border border-slate-800 bg-slate-950 p-0.5">
                      {([
                        ['positions', `持仓 (${cardPositions.length})`],
                        ['trades', `成交 (${cardTrades.length})`],
                        ['scorecard', '信号成绩单'],
                        ['manual', '手动练习下单'],
                      ] as const).map(([t, label]) => (
                        <button
                          key={t}
                          type="button"
                          onClick={() => setCardTab(t)}
                          className={`px-3 py-1 rounded-md transition-colors ${
                            tab === t ? 'bg-slate-800 text-white font-medium' : 'text-slate-400 hover:text-slate-200'
                          }`}
                        >
                          {label}
                        </button>
                      ))}
                    </div>
                    <button
                      type="button"
                      data-testid={`close-all-paper-btn-${acct.account_id}`}
                      onClick={() => handleCloseAllPaper(acct.account_id, acct.name)}
                      disabled={orderBusy || cardPositions.length === 0}
                      className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-rose-700/70 bg-rose-950/40 text-rose-200 hover:bg-rose-900/50 disabled:opacity-40"
                    >
                      <Square className="w-3 h-3" />
                      一键全平 ({cardPositions.length})
                    </button>
                    <button
                      type="button"
                      onClick={() => handleResetPaper(acct.account_id, acct.name, acct.initial_usdt)}
                      disabled={orderBusy}
                      className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-700 text-slate-300 hover:bg-slate-800 disabled:opacity-50"
                    >
                      <RotateCcw className="w-3.5 h-3.5" />
                      重置 {acct.initial_usdt.toLocaleString()} USDT
                    </button>
                    {acct.account_id !== 'default' && (
                      <button
                        type="button"
                        onClick={() => handleDeleteAccount(acct.account_id, acct.name)}
                        disabled={orderBusy}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-rose-800/60 text-rose-300 hover:bg-rose-950/40 disabled:opacity-50"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                        删除子账户
                      </button>
                    )}
                  </div>
                </div>

                {/* Per-card preset/ledger mismatch banner right inside 持仓与成交明细 */}
                {(acct.preset_mismatch || acct.ledger_strategy_mismatch) && (
                  <div
                    data-testid={`strategy-mismatch-banner-${acct.account_id}`}
                    className="rounded-lg border border-amber-500/50 bg-amber-950/35 px-3.5 py-2.5 text-xs text-amber-100 flex flex-wrap items-center justify-between gap-2"
                  >
                    <div className="space-y-0.5">
                      {acct.preset_mismatch && acct.expected_preset_id ? (
                        <>
                          <div className="font-semibold text-amber-300">
                            持仓与成交明细错配：「{acct.name}」当前实际跑的是 {shortPresetLabel(presets, acct.preset_id)}（{acct.preset_id}），而不是 {shortPresetLabel(presets, acct.expected_preset_id)}（{acct.expected_preset_id}）
                          </div>
                          <div className="text-[11px] text-amber-200/80">
                            下方显示的持仓与成交均来自错误预设。点击「修正并重置账本重跑」将清空当前错配持仓/成交，并立刻按 {shortPresetLabel(presets, acct.expected_preset_id)} 重新运行。
                          </div>
                        </>
                      ) : (
                        <>
                          <div className="font-semibold text-amber-300">
                            检测到旧策略成交残留：当前账本中仍包含来自 {(acct.ledger_mismatch_presets || []).map(p => shortPresetLabel(presets, p)).join('、')} 的历史成交记录
                          </div>
                          <div className="text-[11px] text-amber-200/80">
                            点击右侧按钮可清空旧策略持仓与成交明细，并按 {shortPresetLabel(presets, acct.preset_id)} 干净重跑。
                          </div>
                        </>
                      )}
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                      <button
                        type="button"
                        disabled={engineBusy}
                        onClick={() => handleRepairPresetMismatch(acct, true)}
                        className="px-2.5 py-1.5 rounded-lg bg-amber-500 hover:bg-amber-400 text-slate-950 font-semibold disabled:opacity-50"
                      >
                        {acct.preset_mismatch ? '修正并重置账本重跑' : '清空旧账本并重跑'}
                      </button>
                      {acct.preset_mismatch && (
                        <button
                          type="button"
                          disabled={engineBusy}
                          onClick={() => handleRepairPresetMismatch(acct, false)}
                          className="px-2.5 py-1.5 rounded-lg border border-amber-400/50 bg-amber-950/60 hover:bg-amber-900/60 text-amber-100 disabled:opacity-50"
                        >
                          仅修正预设重算
                        </button>
                      )}
                    </div>
                  </div>
                )}

                {/* Compact per-strategy original 1H factor & UTC candle-close schedule audit strip */}
                <div
                  data-testid={`strategy-audit-strip-${acct.account_id}`}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800/90 bg-slate-950/75 px-3 py-2 text-[11px] text-slate-300"
                >
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                    {acct.last_signal_audit ? (
                      <>
                        <span className="text-slate-400">
                          数据源：
                          <span className="text-sky-300 font-mono">
                            {acct.last_signal_audit.sources?.length
                              ? acct.last_signal_audit.sources.join(' / ')
                              : acct.last_signal_audit.market_type}
                          </span>
                        </span>
                        <span className="text-slate-400">
                          最新 K 线：
                          <span className="text-slate-200 font-mono">
                            {acct.last_signal_audit.latest_bar_time || '-'}
                          </span>
                        </span>
                        <span className="text-slate-400">
                          选币漏斗：
                          <span className="text-emerald-300 font-mono">
                            候选 {acct.last_signal_audit.universe_count} → 过滤后 {acct.last_signal_audit.pre_filter_passed_count} →{' '}
                            {acct.last_signal_audit.is_flat_cash
                              ? acct.last_signal_audit.post_filter_passed
                                ? '空仓观望 (0 币)'
                                : 'BTCBias 择时拦截 (空仓)'
                              : `选中 ${acct.last_signal_audit.selected_count} 币`}
                          </span>
                        </span>
                        {acct.last_signal_audit.kline_continuity && (
                          <span
                            className={`font-mono ${
                              acct.last_signal_audit.kline_continuity.status === 'ok'
                                ? 'text-emerald-300'
                                : 'text-amber-300'
                            }`}
                            title={`检查 ${acct.last_signal_audit.kline_continuity.checked_symbols} 币，缺口 ${acct.last_signal_audit.kline_continuity.gapped_count || 0} 币，滞后 ${acct.last_signal_audit.kline_continuity.stale_count || 0} 币`}
                          >
                            K线完整 {acct.last_signal_audit.kline_continuity.clean_ratio_pct.toFixed(0)}%
                            {(acct.last_signal_audit.kline_continuity.gapped_count || 0) +
                              (acct.last_signal_audit.kline_continuity.stale_count || 0) >
                              0 &&
                              ` (缺口/滞后 ${(acct.last_signal_audit.kline_continuity.gapped_count || 0) + (acct.last_signal_audit.kline_continuity.stale_count || 0)} 币)`}
                          </span>
                        )}
                      </>
                    ) : (
                      <span className="text-slate-400">
                        原版 {acct.interval.toUpperCase()} 永续因子就绪 · 点击「立即再调仓一次」或等待整点触发
                      </span>
                    )}
                  </div>
                  <div className="flex items-center gap-2 text-slate-400 font-mono">
                    {acct.running && acct.next_run_at ? (
                      <span className="text-emerald-300">下次整点计算：{acct.next_run_at}</span>
                    ) : (
                      <span>整点对齐：K 线收盘后 +20s (UTC)</span>
                    )}
                  </div>
                </div>

                {/* 6-Card Per-Strategy KPI Strip */}
                <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-2.5">
                  <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                    <div className="text-[11px] text-slate-400">账户总权益 (USDT)</div>
                    <div className="text-base font-semibold text-white mt-0.5 font-mono">
                      {acct.equity_usdt.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                    </div>
                    <div
                      className={`text-[11px] font-mono mt-0.5 ${
                        acct.total_return_pct >= 0 ? 'text-emerald-400' : 'text-rose-400'
                      }`}
                    >
                      {acct.total_return_pct >= 0 ? '+' : ''}
                      {acct.total_return_pct.toFixed(2)}%
                    </div>
                  </div>
                  <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                    <div className="text-[11px] text-slate-400">可用保证金 (USDT)</div>
                    <div className="text-base font-semibold text-slate-100 mt-0.5 font-mono">
                      {availMargin.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                    </div>
                    <div className="text-[11px] text-slate-500 font-mono mt-0.5">
                      已用 {usedMargin.toFixed(2)} USDT
                    </div>
                  </div>
                  <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                    <div className="text-[11px] text-slate-400">未实现盈亏</div>
                    <div
                      className={`text-base font-semibold mt-0.5 font-mono ${
                        acct.unrealized_pnl_usdt >= 0 ? 'text-emerald-400' : 'text-rose-400'
                      }`}
                    >
                      {acct.unrealized_pnl_usdt >= 0 ? '+' : ''}
                      {acct.unrealized_pnl_usdt.toFixed(2)}
                    </div>
                    <div className="text-[11px] text-slate-500 mt-0.5">实时盯市</div>
                  </div>
                  <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                    <div className="text-[11px] text-slate-400">已实现盈亏</div>
                    <div
                      className={`text-base font-semibold mt-0.5 font-mono ${
                        acct.realized_pnl_usdt >= 0 ? 'text-emerald-400' : 'text-rose-400'
                      }`}
                    >
                      {acct.realized_pnl_usdt >= 0 ? '+' : ''}
                      {acct.realized_pnl_usdt.toFixed(2)}
                    </div>
                    <div className="text-[11px] text-slate-500 font-mono mt-0.5">
                      手续费 -{acct.total_fees_usdt.toFixed(2)}
                    </div>
                  </div>
                  <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                    <div className="text-[11px] text-slate-400">多头 / 空头名义敞口</div>
                    <div className="text-xs font-mono text-emerald-400 mt-1">多 {longNotional.toFixed(0)} U</div>
                    <div className="text-xs font-mono text-rose-400 mt-0.5">空 {shortNotional.toFixed(0)} U</div>
                  </div>
                  <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                    <div className="text-[11px] text-slate-400">实际杠杆 / 净敞口</div>
                    <div className="text-base font-semibold text-white mt-0.5 font-mono">{levRatio.toFixed(2)}x</div>
                    <div className="text-[11px] text-slate-400 font-mono mt-0.5">
                      {acct.net_exposure_usdt >= 0 ? '+' : ''}
                      {acct.net_exposure_usdt.toFixed(0)} U
                    </div>
                  </div>
                </div>

                {/* Per-Strategy Tab Body */}
                {tab === 'positions' && (
                  <div className="overflow-x-auto">
                    {!cardPositions.length ? (
                      <div className="text-center py-6 text-xs text-slate-500">
                        【{acct.name}】当前无模拟持仓。切换至该策略并点击上方「启动在线模拟盘」即可自动建仓。
                      </div>
                    ) : (
                      <table className="w-full text-xs text-left">
                        <thead className="text-slate-400 border-b border-slate-800">
                          <tr>
                            <th className="py-2 pr-3">币种</th>
                            <th className="py-2 px-3">方向/市场</th>
                            <th className="py-2 px-3 text-right">数量</th>
                            <th className="py-2 px-3 text-right">均价 / 现价</th>
                            <th className="py-2 px-3 text-right">名义金额</th>
                            <th className="py-2 px-3 text-right">未实现盈亏</th>
                            <th className="py-2 pl-3 text-right">操作</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-800/70">
                          {cardPositions.map(pos => (
                            <tr key={`${acct.account_id}-${pos.symbol}-${pos.market_type}-${pos.side}`}>
                              <td className="py-2.5 pr-3 font-medium text-slate-100">{pos.symbol}</td>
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
                                  {pos.side} · {pos.leverage}x
                                </span>
                              </td>
                              <td className="py-2.5 px-3 text-right font-mono text-slate-200">{pos.qty}</td>
                              <td className="py-2.5 px-3 text-right font-mono text-slate-300">
                                {pos.avg_entry} / {pos.mark_price}
                              </td>
                              <td className="py-2.5 px-3 text-right font-mono text-slate-200">
                                {pos.notional_usdt.toFixed(2)} U
                              </td>
                              <td
                                className={`py-2.5 px-3 text-right font-mono ${
                                  pos.unrealized_pnl_usdt >= 0 ? 'text-emerald-400' : 'text-rose-400'
                                }`}
                              >
                                {pos.unrealized_pnl_usdt >= 0 ? '+' : ''}
                                {pos.unrealized_pnl_usdt.toFixed(2)} ({pos.unrealized_pnl_pct.toFixed(2)}%)
                              </td>
                              <td className="py-2.5 pl-3 text-right">
                                <div className="inline-flex items-center gap-1.5">
                                  <button
                                    type="button"
                                    onClick={() =>
                                      setReviewModal({
                                        accountId: acct.account_id,
                                        accountName: acct.name,
                                        symbol: pos.symbol,
                                      })
                                    }
                                    className="px-2 py-1 rounded border border-sky-700/60 bg-sky-950/40 text-sky-200 hover:bg-sky-900/50"
                                  >
                                    K线复盘
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() =>
                                      handleClosePosition(
                                        pos.symbol,
                                        pos.side,
                                        pos.qty,
                                        pos.market_type,
                                        acct.account_id,
                                        acct.name,
                                      )
                                    }
                                    disabled={orderBusy}
                                    className="px-2 py-1 rounded border border-slate-700 text-slate-300 hover:bg-slate-800"
                                  >
                                    平仓
                                  </button>
                                </div>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    )}
                  </div>
                )}

                {tab === 'trades' && (
                  <div className="overflow-x-auto">
                    {!cardTrades.length ? (
                      <div className="text-center py-6 text-xs text-slate-500">【{acct.name}】暂无模拟成交记录。</div>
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
                          {cardTrades.slice(0, 30).map(tr => (
                            <tr key={`${acct.account_id}-${tr.id}`}>
                              <td className="py-2 pr-3 text-slate-400 font-mono">{tr.time.slice(0, 19).replace('T', ' ')}</td>
                              <td className="py-2 px-3">
                                <button
                                  type="button"
                                  onClick={() =>
                                    setReviewModal({
                                      accountId: acct.account_id,
                                      accountName: acct.name,
                                      symbol: tr.symbol,
                                    })
                                  }
                                  className="text-sky-300 hover:text-sky-200 font-medium underline decoration-sky-700/60 underline-offset-2"
                                  title="查看该币种 K 线与开平仓点位复盘"
                                >
                                  {tr.symbol}
                                </button>
                              </td>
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

                {tab === 'scorecard' && (() => {
                  const sc = scorecardByAccount[acct.account_id]
                  const scBusy = Boolean(scorecardLoading[acct.account_id])
                  return (
                    <div className="space-y-3">
                      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                        <span className="text-slate-400">
                          逐轮选币信号事后 1h / 4h / 24h 前向核验（等权 1x 口径 vs BTC 同期涨跌，区分因子 Alpha 与执行磨损）
                        </span>
                        <button
                          type="button"
                          disabled={scBusy}
                          onClick={() => loadScorecard(acct.account_id)}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded border border-slate-700 text-slate-300 hover:bg-slate-800 disabled:opacity-50"
                        >
                          <RefreshCw className={`w-3 h-3 ${scBusy ? 'animate-spin' : ''}`} />
                          刷新结算
                        </button>
                      </div>
                      <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
                        {(['1h', '4h', '24h'] as const).map(h => {
                          const hs = sc?.horizons?.[h]
                          return (
                            <div key={h} className="rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-xs">
                              <div className="flex items-center justify-between text-slate-400">
                                <span>发信号后 {h} 结算</span>
                                <span className="font-mono">{hs?.settled_count || 0} 轮已到期</span>
                              </div>
                              {hs && hs.settled_count > 0 ? (
                                <div className="mt-1.5 flex items-baseline justify-between font-mono">
                                  <span className="text-sm font-semibold text-white">
                                    胜率 {hs.win_rate_pct?.toFixed(1)}%
                                  </span>
                                  <span className={(hs.avg_return_pct || 0) >= 0 ? 'text-emerald-400' : 'text-rose-400'}>
                                    均收益 {(hs.avg_return_pct || 0) >= 0 ? '+' : ''}{hs.avg_return_pct?.toFixed(2)}%
                                  </span>
                                  <span className={(hs.avg_alpha_pct || 0) >= 0 ? 'text-sky-300' : 'text-amber-300'}>
                                    Alpha {(hs.avg_alpha_pct || 0) >= 0 ? '+' : ''}{hs.avg_alpha_pct?.toFixed(2)}%
                                  </span>
                                </div>
                              ) : (
                                <div className="mt-1.5 text-[11px] text-slate-500">等待信号满 {h} 自动结算</div>
                              )}
                            </div>
                          )
                        })}
                      </div>
                      {sc && sc.observations.length > 0 ? (
                        <div className="overflow-x-auto">
                          <table className="w-full text-xs text-left">
                            <thead className="text-slate-400 border-b border-slate-800">
                              <tr>
                                <th className="py-2 pr-3">信号时间</th>
                                <th className="py-2 px-3">选中币种</th>
                                <th className="py-2 px-3 text-right">1h 收益 / Alpha</th>
                                <th className="py-2 px-3 text-right">4h 收益 / Alpha</th>
                                <th className="py-2 pl-3 text-right">24h 收益 / Alpha</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-800/70">
                              {sc.observations.slice(0, 15).map(obs => (
                                <tr key={obs.id}>
                                  <td className="py-1.5 pr-3 font-mono text-slate-400">{obs.recorded_at}</td>
                                  <td className="py-1.5 px-3 font-mono text-slate-200">
                                    {Object.entries(obs.weights)
                                      .slice(0, 5)
                                      .map(([s, w]) => `${s.replace('-USDT', '')}(${w > 0 ? '+' : ''}${(w * 100).toFixed(0)}%)`)
                                      .join(' ')}
                                  </td>
                                  {(['1h', '4h', '24h'] as const).map(h => {
                                    const st = obs.settlements?.[h]
                                    return (
                                      <td key={h} className="py-1.5 px-3 text-right font-mono">
                                        {st ? (
                                          <span className={st.portfolio_return_pct >= 0 ? 'text-emerald-400' : 'text-rose-400'}>
                                            {st.portfolio_return_pct >= 0 ? '+' : ''}{st.portfolio_return_pct.toFixed(2)}%
                                            <span className="text-slate-500"> / </span>
                                            <span className={st.alpha_pct >= 0 ? 'text-sky-300' : 'text-amber-300'}>
                                              {st.alpha_pct >= 0 ? '+' : ''}{st.alpha_pct.toFixed(2)}%
                                            </span>
                                          </span>
                                        ) : (
                                          <span className="text-slate-600">待结算</span>
                                        )}
                                      </td>
                                    )
                                  })}
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      ) : (
                        <div className="text-center py-4 text-xs text-slate-500">
                          【{acct.name}】暂无已记录的前向信号样本，下次整点或手动调仓后会自动入库追踪。
                        </div>
                      )}
                    </div>
                  )
                })()}

                {tab === 'manual' && (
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
                        onClick={() => handlePlacePaperOrder(acct.account_id, acct.name)}
                        disabled={orderBusy}
                        className="w-full py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-medium disabled:opacity-50"
                      >
                        {orderBusy ? '提交中...' : `下单至 ${acct.name.slice(0, 10)}`}
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )
          })}
        </div>
      ) : null}
      {reviewModal && (
        <PositionKlineReviewModal
          open={true}
          accountId={reviewModal.accountId}
          accountName={reviewModal.accountName}
          symbol={reviewModal.symbol}
          onClose={() => setReviewModal(null)}
        />
      )}
    </div>
  )
}
