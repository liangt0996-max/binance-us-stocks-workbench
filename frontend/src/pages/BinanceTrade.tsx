import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Activity,
  ArrowUpDown,
  CheckCircle2,
  KeyRound,
  RefreshCw,
  Search,
  ShieldAlert,
  Wallet,
  X,
  XCircle,
} from 'lucide-react'
import {
  binanceApi,
  type OptionContractItem,
  type USSymbolItem,
} from '@/lib/binanceApi'
import { toggleColorScheme, useColorScheme } from '@/lib/colorScheme'
import { AutoTradePanel } from '@/components/binance/AutoTradePanel'
import { CryptoPaperAndTradePanel } from '@/components/binance/CryptoPaperAndTradePanel'
import { USFinancialsCard } from '@/components/binance/USFinancialsCard'
import { EquityAuditVetoPanel } from '@/components/binance/EquityAuditVetoPanel'
import { toast } from '@/components/Toast'
import { cn } from '@/lib/cn'

type MainTab = 'crypto' | 'equity' | 'options' | 'auto'
type EquitySubTab = 'positions' | 'open' | 'history' | 'trades'
type OptionSubTab = 'positions' | 'open' | 'exercisable' | 'history'

function fmtPrice(v: number | string | null | undefined, digits = 2): string {
  if (v == null || v === '') return '--'
  const n = Number(v)
  if (Number.isNaN(n)) return '--'
  return n.toFixed(digits)
}

function fmtTime(ts: number | null | undefined): string {
  if (!ts) return '--'
  return new Date(ts).toLocaleString('zh-CN', { hour12: false })
}

export function BinanceTrade() {
  const qc = useQueryClient()
  const [searchParams] = useSearchParams()
  const initialSym = (searchParams.get('symbol') || 'NVDA').trim().toUpperCase()
  const colorScheme = useColorScheme()
  const initialTab = (searchParams.get('tab') === 'crypto' ? 'crypto' : 'equity') as MainTab
  const [mainTab, setMainTab] = useState<MainTab>(initialTab)
  const [configOpen, setConfigOpen] = useState(false)

  // API 配置表单
  const [apiKeyInput, setApiKeyInput] = useState('')
  const [apiSecretInput, setApiSecretInput] = useState('')
  const [keyTypeInput, setKeyTypeInput] = useState<'HMAC' | 'ED25519'>('HMAC')
  const [baseUrlInput, setBaseUrlInput] = useState('https://api.binance.com')

  // 正股/ETF 状态
  const [searchQuery, setSearchQuery] = useState('')
  const [selectedSymbol, setSelectedSymbol] = useState(initialSym)
  const [eqSide, setEqSide] = useState<'BUY' | 'SELL'>('BUY')
  const [eqOrderType, setEqOrderType] = useState<'LIMIT' | 'MARKET'>('LIMIT')
  const [eqPrice, setEqPrice] = useState('')
  const [eqQty, setEqQty] = useState('1')
  const [eqNotional, setEqNotional] = useState('100')
  const [eqSession, setEqSession] = useState<'RTH' | 'EXTENDED' | '24H'>('RTH')
  const [eqTif, setEqTif] = useState<'DAY' | 'GTC'>('DAY')
  const [eqWallet, setEqWallet] = useState<'CARD' | 'MAIN'>('CARD')
  const [eqTokenize, setEqTokenize] = useState(true)
  const [eqSubTab, setEqSubTab] = useState<EquitySubTab>('open')

  // 期权状态
  const [optUnderlying, setOptUnderlying] = useState('NVDA')
  const [optUnderlyingInput, setOptUnderlyingInput] = useState('NVDA')
  const [optExpiration, setOptExpiration] = useState('')
  const [selectedContract, setSelectedContract] = useState<OptionContractItem | null>(null)
  const [optSide, setOptSide] = useState<'BUY' | 'SELL'>('BUY')
  const [optIntent, setOptIntent] = useState<'BUY_TO_OPEN' | 'SELL_TO_CLOSE' | 'SELL_TO_OPEN' | 'BUY_TO_CLOSE'>('BUY_TO_OPEN')
  const [optPrice, setOptPrice] = useState('')
  const [optQty, setOptQty] = useState('1')
  const [optWallet, setOptWallet] = useState<'CARD' | 'MAIN'>('CARD')
  const [optSubTab, setOptSubTab] = useState<OptionSubTab>('positions')

  // 基础查询
  const statusQuery = useQuery({
    queryKey: ['binance', 'market', 'status'],
    queryFn: binanceApi.getMarketStatus,
    refetchInterval: 15_000,
  })

  const configQuery = useQuery({
    queryKey: ['binance', 'config'],
    queryFn: binanceApi.getConfig,
  })

  const balancesQuery = useQuery({
    queryKey: ['binance', 'balances'],
    queryFn: binanceApi.getBalances,
    refetchInterval: 30_000,
  })

  const symbolsQuery = useQuery({
    queryKey: ['binance', 'symbols', searchQuery],
    queryFn: () => binanceApi.searchSymbols(searchQuery, 60),
    staleTime: 60_000,
  })

  const quoteQuery = useQuery({
    queryKey: ['binance', 'quote', selectedSymbol],
    queryFn: () => binanceApi.getQuote(selectedSymbol),
    enabled: Boolean(selectedSymbol),
    refetchInterval: 8_000,
  })

  // 正股持仓与订单查询
  const [sseConnected, setSseConnected] = useState(false)
  useEffect(() => {
    const es = new EventSource('/api/binance/stream', { withCredentials: true })
    es.onopen = () => setSseConnected(true)
    es.onerror = () => setSseConnected(false)
    es.addEventListener('binance_ws', () => {
      void qc.invalidateQueries({ queryKey: ['binance', 'equity'] })
      void qc.invalidateQueries({ queryKey: ['binance', 'options'] })
      void qc.invalidateQueries({ queryKey: ['binance', 'balances'] })
    })
    return () => {
      es.close()
      setSseConnected(false)
    }
  }, [qc])

  const eqPositionsQuery = useQuery({
    queryKey: ['binance', 'equity', 'positions'],
    queryFn: binanceApi.getEquityPositions,
    refetchInterval: 15_000,
  })

  const openEqOrdersQuery = useQuery({
    queryKey: ['binance', 'equity', 'open'],
    queryFn: binanceApi.getOpenEquityOrders,
    refetchInterval: 10_000,
  })

  const histEqOrdersQuery = useQuery({
    queryKey: ['binance', 'equity', 'history'],
    queryFn: () => binanceApi.getEquityOrderHistory(30),
    enabled: eqSubTab === 'history',
  })

  const eqTradesQuery = useQuery({
    queryKey: ['binance', 'equity', 'trades'],
    queryFn: () => binanceApi.getEquityTrades(30),
    enabled: eqSubTab === 'trades',
  })

  // 期权查询
  const optExpQuery = useQuery({
    queryKey: ['binance', 'options', 'expirations', optUnderlying],
    queryFn: () => binanceApi.getOptionExpirations(optUnderlying),
    enabled: mainTab === 'options' && Boolean(optUnderlying),
  })

  useEffect(() => {
    const first = optExpQuery.data?.expirations?.[0]?.expirationDate
    if (first && (!optExpiration || !optExpQuery.data?.expirations.some(e => e.expirationDate === optExpiration))) {
      setOptExpiration(first)
    }
  }, [optExpQuery.data, optExpiration])

  const optChainQuery = useQuery({
    queryKey: ['binance', 'options', 'chain', optUnderlying, optExpiration],
    queryFn: () => binanceApi.getOptionChain(optUnderlying, optExpiration),
    enabled: mainTab === 'options' && Boolean(optUnderlying) && Boolean(optExpiration),
    refetchInterval: 20_000,
  })

  const optPositionsQuery = useQuery({
    queryKey: ['binance', 'options', 'positions'],
    queryFn: binanceApi.getOptionPositions,
    enabled: mainTab === 'options',
    refetchInterval: 15_000,
  })

  const optOpenOrdersQuery = useQuery({
    queryKey: ['binance', 'options', 'open'],
    queryFn: binanceApi.getOpenOptionOrders,
    enabled: mainTab === 'options',
    refetchInterval: 10_000,
  })

  const optExercisableQuery = useQuery({
    queryKey: ['binance', 'options', 'exercisable'],
    queryFn: binanceApi.getExercisableOptions,
    enabled: mainTab === 'options' && optSubTab === 'exercisable',
  })

  const optHistQuery = useQuery({
    queryKey: ['binance', 'options', 'history'],
    queryFn: () => binanceApi.getOptionOrderHistory(30),
    enabled: mainTab === 'options' && optSubTab === 'history',
  })

  // 当切换标的且未手动填限价时自动填入最新参考价
  useEffect(() => {
    const p = quoteQuery.data?.quote?.ask_price ?? quoteQuery.data?.quote?.last_price
    if (p != null && !eqPrice) {
      setEqPrice(p.toFixed(2))
    }
  }, [quoteQuery.data, eqPrice])

  // Mutations
  const saveConfigMut = useMutation({
    mutationFn: () =>
      binanceApi.saveConfig({
        api_key: apiKeyInput || undefined,
        api_secret: apiSecretInput || undefined,
        key_type: keyTypeInput,
        base_url: baseUrlInput,
      }),
    onSuccess: () => {
      toast('币安 API 凭据已安全保存', 'success')
      setApiKeyInput('')
      setApiSecretInput('')
      void qc.invalidateQueries({ queryKey: ['binance'] })
    },
    onError: (err: Error) => toast(err.message, 'error'),
  })

  const testConfigMut = useMutation({
    mutationFn: binanceApi.testConfig,
    onSuccess: res => {
      if (res.ok) toast(res.message, 'success')
      else toast(res.message, 'error')
    },
    onError: (err: Error) => toast(err.message, 'error'),
  })

  const signDisclaimerMut = useMutation({
    mutationFn: binanceApi.signDisclaimer,
    onSuccess: () => toast('已签署币安美股交易免责声明', 'success'),
    onError: (err: Error) => toast(err.message, 'error'),
  })

  const placeEqMut = useMutation({
    mutationFn: () => {
      if (eqOrderType === 'LIMIT') {
        return binanceApi.placeEquityOrder({
          symbol: selectedSymbol,
          side: eqSide,
          order_type: 'LIMIT',
          price: eqPrice,
          quantity: eqQty,
          time_in_force: eqTif,
          trading_session: eqSession,
          wallet_type: eqWallet,
          tokenize: eqTokenize,
        })
      }
      if (eqSide === 'BUY') {
        return binanceApi.placeEquityOrder({
          symbol: selectedSymbol,
          side: 'BUY',
          order_type: 'MARKET',
          notional: eqNotional,
          wallet_type: eqWallet,
          tokenize: eqTokenize,
        })
      }
      return binanceApi.placeEquityOrder({
        symbol: selectedSymbol,
        side: 'SELL',
        order_type: 'MARKET',
        quantity: eqQty,
        tokenize: eqTokenize,
      })
    },
    onSuccess: res => {
      toast(`委托已提交 (${selectedSymbol} ${eqSide}, ID: ${res.orderId})`, 'success')
      void qc.invalidateQueries({ queryKey: ['binance', 'equity'] })
      void qc.invalidateQueries({ queryKey: ['binance', 'balances'] })
    },
    onError: (err: Error) => toast(err.message, 'error'),
  })

  const cancelEqMut = useMutation({
    mutationFn: (orderId: string) => binanceApi.cancelEquityOrder(orderId),
    onSuccess: () => {
      toast('已提交撤单', 'success')
      void qc.invalidateQueries({ queryKey: ['binance', 'equity'] })
    },
    onError: (err: Error) => toast(err.message, 'error'),
  })

  const cancelAllEqMut = useMutation({
    mutationFn: binanceApi.cancelAllEquityOrders,
    onSuccess: () => {
      toast('已提交一键全部撤单', 'success')
      void qc.invalidateQueries({ queryKey: ['binance', 'equity'] })
      void qc.invalidateQueries({ queryKey: ['binance', 'options'] })
    },
    onError: (err: Error) => toast(err.message, 'error'),
  })

  const placeOptMut = useMutation({
    mutationFn: () => {
      if (!selectedContract) throw new Error('请先在左侧期权链中选择一个合约')
      return binanceApi.placeOptionOrder({
        symbol: selectedContract.symbol,
        side: optSide,
        quantity: Number(optQty),
        price: optPrice,
        position_intent: optIntent,
        wallet_type: optWallet,
        strike_price: selectedContract.strikePrice,
        contract_type: selectedContract.contractType,
      })
    },
    onSuccess: res => {
      toast(`期权委托已提交 (${res.orderId || res.clientOrderId})`, 'success')
      void qc.invalidateQueries({ queryKey: ['binance', 'options'] })
      void qc.invalidateQueries({ queryKey: ['binance', 'balances'] })
    },
    onError: (err: Error) => toast(err.message, 'error'),
  })

  const cancelOptMut = useMutation({
    mutationFn: (orderId: string) => binanceApi.cancelOptionOrder(orderId),
    onSuccess: () => {
      toast('期权撤单已提交', 'success')
      void qc.invalidateQueries({ queryKey: ['binance', 'options'] })
    },
    onError: (err: Error) => toast(err.message, 'error'),
  })

  const exerciseOptMut = useMutation({
    mutationFn: ({ symbol, qty }: { symbol: string; qty: number }) => binanceApi.exerciseOption(symbol, qty),
    onSuccess: () => {
      toast('行权申请已提交 (PROCESSING)', 'success')
      void qc.invalidateQueries({ queryKey: ['binance', 'options'] })
    },
    onError: (err: Error) => toast(err.message, 'error'),
  })

  const quote = quoteQuery.data?.quote
  const rules = quoteQuery.data?.rules
  const fundingUsdc = balancesQuery.data?.funding?.USDC?.free ?? '--'
  const spotUsdc = balancesQuery.data?.spot?.USDC?.free ?? '--'

  const optEstCost = useMemo(() => {
    const p = Number(optPrice)
    const q = Number(optQty)
    const m = Number(selectedContract?.multiplier || 100)
    if (!p || !q || Number.isNaN(p) || Number.isNaN(q)) return '--'
    return (p * q * m).toFixed(2)
  }, [optPrice, optQty, selectedContract])

  const handleSelectSymbol = (item: USSymbolItem) => {
    setSelectedSymbol(item.symbol)
    setEqPrice('')
  }

  const handleSelectContract = (c: OptionContractItem) => {
    setSelectedContract(c)
    const refPrice = c.ask ?? c.lastPrice ?? c.bid
    if (refPrice != null && refPrice > 0) {
      setOptPrice(refPrice.toFixed(2))
    }
  }

  const handleOptSideChange = (nextSide: 'BUY' | 'SELL') => {
    setOptSide(nextSide)
    setOptIntent(nextSide === 'BUY' ? 'BUY_TO_OPEN' : 'SELL_TO_CLOSE')
  }

  return (
    <div className="mx-auto flex max-w-[1600px] flex-col gap-4 p-4 md:p-6">
      {/* 顶部栏：标题 + 美东时钟 + 币安连接状态 + 配色切换 */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-surface p-4">
        <div className="flex flex-wrap items-center gap-3">
          <div>
            <h1 className="text-lg font-semibold text-foreground">币安美股与期权实盘工作台</h1>
            <p className="text-xs text-muted">
              直连 Binance Stocks Trading API (/sapi/v1/equity/*) 与 Stock Options API (/sapi/v1/equity/option/*) · USDC 结算 · T+0 · 24×7
            </p>
          </div>
          {statusQuery.data && (
            <div className="flex items-center gap-2 rounded-lg border border-border bg-elevated px-3 py-1.5 text-xs">
              <Activity className="h-3.5 w-3.5 text-accent" />
              <span className="font-mono text-foreground">{statusQuery.data.eastern_time}</span>
              <span
                className={cn(
                  'rounded px-1.5 py-0.5 text-[11px] font-medium',
                  statusQuery.data.session === 'RTH'
                    ? 'bg-bull/15 text-bull'
                    : statusQuery.data.session === 'CLOSED'
                      ? 'bg-muted/20 text-muted'
                      : 'bg-warning/15 text-warning',
                )}
              >
                {statusQuery.data.session_label}
              </span>
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-2 whitespace-nowrap rounded-lg border border-border bg-elevated px-3 py-1.5 text-xs">
            <Wallet className="h-3.5 w-3.5 text-accent" />
            <span className="text-muted">资金钱包 USDC:</span>
            <span className="font-mono font-medium text-foreground">{fundingUsdc}</span>
            <span className="text-border">|</span>
            <span className="text-muted">现货 USDC:</span>
            <span className="font-mono font-medium text-foreground">{spotUsdc}</span>
          </div>

          <button
            type="button"
            onClick={() => toggleColorScheme()}
            className="flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border border-border bg-elevated px-3.5 py-1.5 text-xs text-secondary transition hover:border-foreground/30 hover:text-foreground"
            title="切换美股绿涨红跌 / A股红涨绿跌配色"
          >
            <ArrowUpDown className="h-3.5 w-3.5" />
            <span>{colorScheme === 'us' ? '绿涨红跌' : '红涨绿跌'}</span>
          </button>

          <button
            type="button"
            onClick={() => setConfigOpen(true)}
            className={cn(
              'flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full px-4 py-1.5 text-xs font-semibold transition',
              configQuery.data?.trade_ready
                ? 'border border-bull/40 bg-bull/10 text-bull hover:bg-bull/20'
                : 'border border-accent/50 bg-accent/15 text-accent hover:bg-accent/25',
            )}
          >
            <KeyRound className="h-3.5 w-3.5" />
            <span>{configQuery.data?.trade_ready ? `API 已连接 (${configQuery.data.api_key_masked})` : '配置币安 API Key'}</span>
          </button>
        </div>
      </div>

      {/* 主模式切换 — OKX 极简底线 Tab */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-1">
        <div className="flex items-center gap-6">
          <button
            type="button"
            onClick={() => setMainTab('crypto')}
            className={cn(
              'relative pb-2.5 text-sm font-semibold transition',
              mainTab === 'crypto'
                ? 'text-emerald-400 after:absolute after:inset-x-0 after:bottom-0 after:h-0.5 after:bg-emerald-400'
                : 'text-muted hover:text-foreground',
            )}
          >
            币安加密货币 (现货/合约)
          </button>
          <button
            type="button"
            onClick={() => setMainTab('equity')}
            className={cn(
              'relative pb-2.5 text-sm font-semibold transition',
              mainTab === 'equity'
                ? 'text-foreground after:absolute after:inset-x-0 after:bottom-0 after:h-0.5 after:bg-foreground'
                : 'text-muted hover:text-foreground',
            )}
          >
            美股正股 / ETF
          </button>
          <button
            type="button"
            onClick={() => setMainTab('options')}
            className={cn(
              'relative pb-2.5 text-sm font-semibold transition',
              mainTab === 'options'
                ? 'text-foreground after:absolute after:inset-x-0 after:bottom-0 after:h-0.5 after:bg-foreground'
                : 'text-muted hover:text-foreground',
            )}
          >
            美股期权 (Options)
          </button>
          <button
            type="button"
            onClick={() => setMainTab('auto')}
            className={cn(
              'relative pb-2.5 text-sm font-semibold transition',
              mainTab === 'auto'
                ? 'text-foreground after:absolute after:inset-x-0 after:bottom-0 after:h-0.5 after:bg-foreground'
                : 'text-muted hover:text-foreground',
            )}
          >
            策略自动跟单 (风控)
          </button>
        </div>

        <div className="mb-2 flex items-center gap-1.5 text-[11px] text-muted">
          <span className={cn('inline-block h-2 w-2 rounded-full', sseConnected ? 'bg-bull' : 'bg-muted')} />
          <span>{sseConnected ? 'SSE/WS 实时推送已连接' : '轮询模式'}</span>
        </div>
      </div>

      {/* ================================================================ */}
      {/* Tab 1: 美股正股 / ETF 交易台                                      */}
      {/* ================================================================ */}
      {mainTab === 'crypto' && <CryptoPaperAndTradePanel defaultMode="live" />}

      {mainTab === 'equity' && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          {/* 左侧：标的搜索清单 */}
          <div className="flex flex-col rounded-xl border border-border bg-surface lg:col-span-4">
            <div className="border-b border-border p-3">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted" />
                <input
                  value={searchQuery}
                  onChange={e => setSearchQuery(e.target.value)}
                  placeholder="搜索美股 / ETF 代码或名称 (如 NVDA, AAPL, SPY)..."
                  className="w-full rounded-lg border border-border bg-base py-2 pl-8 pr-3 text-xs text-foreground outline-none focus:border-accent"
                />
              </div>
              <div className="mt-2 flex items-center justify-between text-[11px] text-muted">
                <span>数据源: {symbolsQuery.data?.source === 'binance' ? 'Binance ExchangeInfo' : '内置美股精选 (配置 Key 解锁 7,000+)'}</span>
                <span>{symbolsQuery.data?.total ?? 0} 只</span>
              </div>
            </div>

            <div className="max-h-[560px] flex-1 divide-y divide-border/60 overflow-y-auto pb-2">
              {(symbolsQuery.data?.symbols ?? []).map(item => (
                <button
                  key={item.symbol}
                  type="button"
                  onClick={() => handleSelectSymbol(item)}
                  className={cn(
                    'flex w-full items-center justify-between px-3 py-2.5 text-left transition hover:bg-elevated',
                    selectedSymbol === item.symbol && 'bg-accent/10',
                  )}
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span className="font-mono text-sm font-semibold text-foreground">{item.symbol}</span>
                      {item.overnightSupported && (
                        <span className="rounded bg-accent/15 px-1 py-0.5 text-[10px] text-accent">24H</span>
                      )}
                      {item.fractionable && (
                        <span className="rounded bg-elevated px-1 py-0.5 text-[10px] text-muted">碎股</span>
                      )}
                    </div>
                    <div className="truncate text-xs text-muted">{item.name}</div>
                  </div>
                  <span className="text-[11px] text-secondary">{item.tradability || 'BUY_SELL'}</span>
                </button>
              ))}
            </div>
          </div>

          {/* 右侧：实时盘口 + 下单表单 */}
          <div className="flex flex-col gap-4 lg:col-span-8">
            {/* 实时行情卡片 */}
            <div className="rounded-xl border border-border bg-surface p-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-baseline gap-3">
                  <span className="font-mono text-2xl font-bold text-foreground">{selectedSymbol}</span>
                  <span className="font-mono text-2xl font-semibold text-foreground">
                    ${fmtPrice(quote?.last_price)}
                  </span>
                  {quote?.change_pct != null && (
                    <span
                      className={cn(
                        'font-mono text-sm font-medium',
                        quote.change_pct >= 0 ? 'text-bull' : 'text-bear',
                      )}
                    >
                      {quote.change_pct >= 0 ? '+' : ''}
                      {quote.change_pct.toFixed(2)}%
                    </span>
                  )}
                </div>

                <div className="flex items-center gap-4 text-xs">
                  <div>
                    <span className="text-muted">买一 Bid: </span>
                    <span className="font-mono font-medium text-bull">
                      ${fmtPrice(quote?.bid_price)}
                    </span>
                    {quote?.bid_size != null && <span className="ml-1 text-muted">×{quote.bid_size}</span>}
                  </div>
                  <div>
                    <span className="text-muted">卖一 Ask: </span>
                    <span className="font-mono font-medium text-bear">
                      ${fmtPrice(quote?.ask_price)}
                    </span>
                    {quote?.ask_size != null && <span className="ml-1 text-muted">×{quote.ask_size}</span>}
                  </div>
                  <button
                    type="button"
                    onClick={() => void quoteQuery.refetch()}
                    className="rounded p-1 text-muted hover:bg-elevated hover:text-foreground"
                    title="刷新报价"
                  >
                    <RefreshCw className={cn('h-3.5 w-3.5', quoteQuery.isFetching && 'animate-spin')} />
                  </button>
                </div>
              </div>

              <div className="mt-3 grid grid-cols-2 gap-2 border-t border-border/60 pt-3 text-xs xl:grid-cols-4">
                <div className="whitespace-nowrap"><span className="text-muted">昨收: </span><span className="font-mono">${fmtPrice(quote?.prev_close)}</span></div>
                <div className="whitespace-nowrap"><span className="text-muted">今开: </span><span className="font-mono">${fmtPrice(quote?.open)}</span></div>
                <div className="whitespace-nowrap"><span className="text-muted">最高/最低: </span><span className="font-mono">${fmtPrice(quote?.high)} / ${fmtPrice(quote?.low)}</span></div>
                <div className="whitespace-nowrap pl-2"><span className="text-muted">最小金额: </span><span className="font-mono">${rules?.minNotional || '1.00'}</span></div>
              </div>
            </div>

            {/* 美股基本面与季报财务折叠卡片 */}
            <USFinancialsCard symbol={selectedSymbol} />

            {/* SEC 公告排雷与 Ondo 链上流动性否决闸门 */}
            <EquityAuditVetoPanel
              symbol={selectedSymbol}
              portfolioSymbols={(eqPositionsQuery.data?.positions ?? []).map(p => p.symbol)}
            />

            {/* 下单表单 */}
            <div className="rounded-xl border border-border bg-surface p-4">
              <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
                <div className="grid grid-cols-2 gap-1 rounded-lg bg-elevated p-1">
                  <button
                    type="button"
                    onClick={() => setEqSide('BUY')}
                    className={cn(
                      'rounded-md px-5 py-1.5 text-xs font-semibold transition',
                      eqSide === 'BUY' ? 'bg-bull text-white' : 'text-secondary hover:text-foreground',
                    )}
                  >
                    买入 BUY
                  </button>
                  <button
                    type="button"
                    onClick={() => setEqSide('SELL')}
                    className={cn(
                      'rounded-md px-5 py-1.5 text-xs font-semibold transition',
                      eqSide === 'SELL' ? 'bg-bear text-white' : 'text-secondary hover:text-foreground',
                    )}
                  >
                    卖出 SELL
                  </button>
                </div>

                <div className="flex items-center gap-2 text-xs">
                  <button
                    type="button"
                    onClick={() => setEqOrderType('LIMIT')}
                    className={cn(
                      'rounded-md px-3 py-1.5 font-medium',
                      eqOrderType === 'LIMIT' ? 'bg-accent text-white' : 'bg-elevated text-secondary',
                    )}
                  >
                    限价 LIMIT
                  </button>
                  <button
                    type="button"
                    onClick={() => setEqOrderType('MARKET')}
                    className={cn(
                      'rounded-md px-3 py-1.5 font-medium',
                      eqOrderType === 'MARKET' ? 'bg-accent text-white' : 'bg-elevated text-secondary',
                    )}
                  >
                    市价 MARKET
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {eqOrderType === 'LIMIT' && (
                  <label className="flex flex-col gap-1 text-xs">
                    <span className="text-muted">限价 (USD, 最多2位小数)</span>
                    <input
                      value={eqPrice}
                      onChange={e => setEqPrice(e.target.value)}
                      placeholder="180.50"
                      className="rounded-lg border border-border bg-base px-3 py-2 font-mono text-sm text-foreground outline-none focus:border-accent"
                    />
                  </label>
                )}

                {eqOrderType === 'MARKET' && eqSide === 'BUY' ? (
                  <label className="flex flex-col gap-1 text-xs">
                    <span className="text-muted">买入金额 Notional (USDC)</span>
                    <input
                      value={eqNotional}
                      onChange={e => setEqNotional(e.target.value)}
                      placeholder="100.00"
                      className="rounded-lg border border-border bg-base px-3 py-2 font-mono text-sm text-foreground outline-none focus:border-accent"
                    />
                  </label>
                ) : (
                  <label className="flex flex-col gap-1 text-xs">
                    <span className="text-muted">数量 Quantity (股，支持碎股)</span>
                    <input
                      value={eqQty}
                      onChange={e => setEqQty(e.target.value)}
                      placeholder="1"
                      className="rounded-lg border border-border bg-base px-3 py-2 font-mono text-sm text-foreground outline-none focus:border-accent"
                    />
                  </label>
                )}

                {eqOrderType === 'LIMIT' && (
                  <>
                    <label className="flex flex-col gap-1 text-xs">
                      <span className="text-muted">交易时段 (tradingSession)</span>
                      <select
                        value={eqSession}
                        onChange={e => setEqSession(e.target.value as 'RTH' | 'EXTENDED' | '24H')}
                        className="rounded-lg border border-border bg-base px-3 py-2 text-xs text-foreground outline-none focus:border-accent"
                      >
                        <option value="RTH">RTH (常规盘 09:30-16:00 ET)</option>
                        <option value="EXTENDED">EXTENDED (含盘前盘后)</option>
                        <option value="24H">24H (含夜盘 24×7)</option>
                      </select>
                    </label>

                    <label className="flex flex-col gap-1 text-xs">
                      <span className="text-muted">有效期 (timeInForce)</span>
                      <select
                        value={eqTif}
                        onChange={e => setEqTif(e.target.value as 'DAY' | 'GTC')}
                        className="rounded-lg border border-border bg-base px-3 py-2 text-xs text-foreground outline-none focus:border-accent"
                      >
                        <option value="DAY">DAY (当日有效)</option>
                        <option value="GTC">GTC (撤销前有效)</option>
                      </select>
                    </label>
                  </>
                )}

                {eqSide === 'BUY' && (
                  <label className="flex flex-col gap-1 text-xs">
                    <span className="text-muted">扣款钱包 (walletType)</span>
                    <select
                      value={eqWallet}
                      onChange={e => setEqWallet(e.target.value as 'CARD' | 'MAIN')}
                      className="rounded-lg border border-border bg-base px-3 py-2 text-xs text-foreground outline-none focus:border-accent"
                    >
                      <option value="CARD">资金钱包 (Funding / CARD)</option>
                      <option value="MAIN">现货钱包 (Spot / MAIN)</option>
                    </select>
                  </label>
                )}

                <label className="flex items-center gap-2 self-end pb-2 text-xs text-secondary">
                  <input
                    type="checkbox"
                    checked={eqTokenize}
                    onChange={e => setEqTokenize(e.target.checked)}
                    className="rounded border-border"
                  />
                  <span>结算后自动代币化 (tokenize)</span>
                </label>
              </div>

              <div className="mt-4 flex items-center justify-between gap-3 border-t border-border/60 pt-3">
                <div className="text-xs text-muted">
                  {eqOrderType === 'LIMIT' && eqPrice && eqQty
                    ? `预估金额: $${(Number(eqPrice) * Number(eqQty)).toFixed(2)} USDC (零佣金)`
                    : eqOrderType === 'MARKET' && eqSide === 'BUY'
                      ? `按市价买入 $${eqNotional || '0'} USDC 等值 ${selectedSymbol}`
                      : `按市价卖出 ${eqQty || '0'} 股 ${selectedSymbol}`}
                </div>
                <button
                  type="button"
                  disabled={placeEqMut.isPending}
                  onClick={() => placeEqMut.mutate()}
                  className={cn(
                    'rounded-full px-7 py-2 text-sm font-semibold text-white transition disabled:opacity-50',
                    eqSide === 'BUY' ? 'bg-bull hover:opacity-90' : 'bg-bear hover:opacity-90',
                  )}
                >
                  {placeEqMut.isPending ? '提交中…' : `确认${eqSide === 'BUY' ? '买入' : '卖出'} ${selectedSymbol}`}
                </button>
              </div>
            </div>
          </div>

          {/* 底部：正股订单与成交管理 */}
          <div className="rounded-xl border border-border bg-surface p-4 lg:col-span-12">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                {(['positions', 'open', 'history', 'trades'] as const).map(tab => (
                  <button
                    key={tab}
                    type="button"
                    onClick={() => setEqSubTab(tab)}
                    className={cn(
                      'rounded-md px-3 py-1.5 text-xs font-medium',
                      eqSubTab === tab ? 'bg-elevated text-foreground' : 'text-muted hover:text-foreground',
                    )}
                  >
                    {tab === 'positions'
                      ? `美股持仓 (${eqPositionsQuery.data?.positions?.length ?? 0})`
                      : tab === 'open'
                        ? `当前挂单 (${openEqOrdersQuery.data?.orders?.length ?? 0})`
                        : tab === 'history'
                          ? '历史订单 (30天)'
                          : '逐笔成交 (30天)'}
                  </button>
                ))}
              </div>

              {eqSubTab === 'open' && (openEqOrdersQuery.data?.orders?.length ?? 0) > 0 && (
                <button
                  type="button"
                  onClick={() => cancelAllEqMut.mutate()}
                  disabled={cancelAllEqMut.isPending}
                  className="rounded-md border border-danger/40 bg-danger/10 px-3 py-1 text-xs font-medium text-danger hover:bg-danger/20"
                >
                  一键全部撤单
                </button>
              )}
            </div>

            {eqSubTab === 'positions' && (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-border text-muted">
                    <tr>
                      <th className="py-2 pr-3">标的</th>
                      <th className="py-2 pr-3">持仓股数</th>
                      <th className="py-2 pr-3">参考成本均价</th>
                      <th className="py-2 pr-3">现价</th>
                      <th className="py-2 pr-3">持仓市值</th>
                      <th className="py-2 pr-3">未实现盈亏</th>
                      <th className="py-2 text-right">快捷操作</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/50">
                    {(eqPositionsQuery.data?.positions ?? []).map(p => {
                      const up = (p.unrealized_pnl ?? 0) >= 0
                      return (
                        <tr key={p.symbol}>
                          <td className="py-2 pr-3 font-mono font-semibold">{p.symbol}</td>
                          <td className="py-2 pr-3 font-mono">{p.quantity}</td>
                          <td className="py-2 pr-3 font-mono">${fmtPrice(p.avg_cost)}</td>
                          <td className="py-2 pr-3 font-mono">${fmtPrice(p.last_price)}</td>
                          <td className="py-2 pr-3 font-mono">${fmtPrice(p.market_value)}</td>
                          <td className={cn('py-2 pr-3 font-mono font-semibold', up ? 'text-bull' : 'text-bear')}>
                            {p.unrealized_pnl != null ? `${up ? '+' : ''}$${p.unrealized_pnl.toFixed(2)}` : '--'}
                            {p.pnl_pct != null ? ` (${up ? '+' : ''}${p.pnl_pct.toFixed(2)}%)` : ''}
                          </td>
                          <td className="py-2 text-right">
                            <button
                              type="button"
                              onClick={() => {
                                setSelectedSymbol(p.symbol)
                                setEqSide('SELL')
                                setEqOrderType('MARKET')
                                setEqQty(String(p.quantity))
                                toast(`已填入 ${p.symbol} 全部持仓 (${p.quantity} 股) 到卖出面板`, 'success')
                              }}
                              className="rounded-full border border-border px-2.5 py-0.5 text-bear hover:bg-bear/10"
                            >
                              填入卖出
                            </button>
                          </td>
                        </tr>
                      )
                    })}
                    {(eqPositionsQuery.data?.positions?.length ?? 0) === 0 && (
                      <tr>
                        <td colSpan={7} className="py-6 text-center text-muted">
                          {eqPositionsQuery.data?.configured === false
                            ? '请先配置币安 API Key 与 Secret 查看美股实盘持仓'
                            : '暂无美股持仓'}
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            )}

            {eqSubTab === 'open' && (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-border text-muted">
                    <tr>
                      <th className="py-2 pr-3">标的</th>
                      <th className="py-2 pr-3">方向 / 类型</th>
                      <th className="py-2 pr-3">限价</th>
                      <th className="py-2 pr-3">数量 / 已成</th>
                      <th className="py-2 pr-3">时段</th>
                      <th className="py-2 pr-3">状态</th>
                      <th className="py-2 pr-3">时间</th>
                      <th className="py-2 text-right">操作</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/50">
                    {(openEqOrdersQuery.data?.orders ?? []).map(o => (
                      <tr key={o.orderId}>
                        <td className="py-2 pr-3 font-mono font-semibold">{o.symbol}</td>
                        <td className={cn('py-2 pr-3 font-medium', o.side === 'BUY' ? 'text-bull' : 'text-bear')}>
                          {o.side} · {o.orderType}
                        </td>
                        <td className="py-2 pr-3 font-mono">${fmtPrice(o.limitPrice)}</td>
                        <td className="py-2 pr-3 font-mono">{o.qty || o.notional} / {o.filledQty}</td>
                        <td className="py-2 pr-3">{o.session || '--'}</td>
                        <td className="py-2 pr-3">{o.status}</td>
                        <td className="py-2 pr-3 text-muted">{fmtTime(o.createdAt)}</td>
                        <td className="py-2 text-right">
                          <button
                            type="button"
                            onClick={() => cancelEqMut.mutate(o.orderId)}
                            className="rounded border border-border px-2 py-0.5 text-danger hover:bg-danger/10"
                          >
                            撤单
                          </button>
                        </td>
                      </tr>
                    ))}
                    {(openEqOrdersQuery.data?.orders?.length ?? 0) === 0 && (
                      <tr>
                        <td colSpan={8} className="py-6 text-center text-muted">
                          {openEqOrdersQuery.data?.configured === false ? '请先配置币安 API Key 与 Secret 查看实盘挂单' : '暂无挂单'}
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            )}

            {eqSubTab === 'history' && (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-border text-muted">
                    <tr>
                      <th className="py-2 pr-3">标的</th>
                      <th className="py-2 pr-3">方向 / 类型</th>
                      <th className="py-2 pr-3">委托价 / 成交均价</th>
                      <th className="py-2 pr-3">数量 / 已成</th>
                      <th className="py-2 pr-3">手续费</th>
                      <th className="py-2 pr-3">状态</th>
                      <th className="py-2">时间</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/50">
                    {(histEqOrdersQuery.data?.rows ?? []).map(o => (
                      <tr key={o.orderId}>
                        <td className="py-2 pr-3 font-mono font-semibold">{o.symbol}</td>
                        <td className={cn('py-2 pr-3 font-medium', o.side === 'BUY' ? 'text-bull' : 'text-bear')}>
                          {o.side} · {o.orderType}
                        </td>
                        <td className="py-2 pr-3 font-mono">${fmtPrice(o.limitPrice)} / ${fmtPrice(o.avgFilledPrice)}</td>
                        <td className="py-2 pr-3 font-mono">{o.qty || o.notional} / {o.filledQty}</td>
                        <td className="py-2 pr-3 font-mono">${fmtPrice(o.fee)}</td>
                        <td className="py-2 pr-3">{o.status}</td>
                        <td className="py-2 text-muted">{fmtTime(o.createdAt)}</td>
                      </tr>
                    ))}
                    {(histEqOrdersQuery.data?.rows?.length ?? 0) === 0 && (
                      <tr><td colSpan={7} className="py-6 text-center text-muted">暂无历史订单</td></tr>
                    )}
                  </tbody>
                </table>
              </div>
            )}

            {eqSubTab === 'trades' && (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-border text-muted">
                    <tr>
                      <th className="py-2 pr-3">标的</th>
                      <th className="py-2 pr-3">方向</th>
                      <th className="py-2 pr-3">成交价</th>
                      <th className="py-2 pr-3">成交量</th>
                      <th className="py-2 pr-3">成交额</th>
                      <th className="py-2">成交时间</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/50">
                    {(eqTradesQuery.data?.rows ?? []).map(t => (
                      <tr key={t.executionId}>
                        <td className="py-2 pr-3 font-mono font-semibold">{t.symbol}</td>
                        <td className={cn('py-2 pr-3 font-medium', t.side === 'BUY' ? 'text-bull' : 'text-bear')}>{t.side}</td>
                        <td className="py-2 pr-3 font-mono">${fmtPrice(t.price)}</td>
                        <td className="py-2 pr-3 font-mono">{t.qty}</td>
                        <td className="py-2 pr-3 font-mono">${fmtPrice(t.total)}</td>
                        <td className="py-2 text-muted">{fmtTime(t.executionAt)}</td>
                      </tr>
                    ))}
                    {(eqTradesQuery.data?.rows?.length ?? 0) === 0 && (
                      <tr><td colSpan={6} className="py-6 text-center text-muted">暂无成交记录</td></tr>
                    )}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* ================================================================ */}
      {/* Tab 2: 美股期权交易台 (T 型期权链 + 下单 + 持仓/行权)              */}
      {/* ================================================================ */}
      {mainTab === 'options' && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          {/* 左侧：T 型期权链 */}
          <div className="flex flex-col rounded-xl border border-border bg-surface lg:col-span-8">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border p-3">
              <div className="flex items-center gap-2">
                <input
                  value={optUnderlyingInput}
                  onChange={e => setOptUnderlyingInput(e.target.value.toUpperCase())}
                  onKeyDown={e => {
                    if (e.key === 'Enter' && optUnderlyingInput.trim()) {
                      setOptUnderlying(optUnderlyingInput.trim())
                      setSelectedContract(null)
                    }
                  }}
                  placeholder="标的如 NVDA"
                  className="w-28 rounded-lg border border-border bg-base px-2.5 py-1.5 font-mono text-xs uppercase text-foreground outline-none focus:border-accent"
                />
                <button
                  type="button"
                  onClick={() => {
                    if (optUnderlyingInput.trim()) {
                      setOptUnderlying(optUnderlyingInput.trim())
                      setSelectedContract(null)
                    }
                  }}
                  className="rounded-lg bg-accent px-3 py-1.5 text-xs font-medium text-white"
                >
                  查询期权链
                </button>

                <select
                  value={optExpiration}
                  onChange={e => {
                    setOptExpiration(e.target.value)
                    setSelectedContract(null)
                  }}
                  className="min-w-[180px] rounded-lg border border-border bg-base px-2.5 py-1.5 font-mono text-xs text-foreground outline-none focus:border-accent"
                >
                  <option value="" disabled>
                    {optExpQuery.isLoading ? '加载到期日…' : (optExpQuery.data?.expirations?.length ? '选择到期日' : '暂无到期日')}
                  </option>
                  {(optExpQuery.data?.expirations ?? []).map(exp => (
                    <option key={`${exp.expirationDate}-${exp.rootSymbol}`} value={exp.expirationDate}>
                      {exp.expirationDate} ({exp.rootSymbol})
                    </option>
                  ))}
                </select>
              </div>
              <div className="text-[11px] text-muted">
                点击 Call 或 Put 行即可填入右侧下单面板 (行情报价由 yfinance 补齐)
              </div>
            </div>

            <div className="max-h-[440px] overflow-auto">
              <table className="w-full text-center font-mono text-[11px]">
                <thead className="sticky top-0 bg-elevated text-muted">
                  <tr>
                    <th className="py-2 text-bull" colSpan={4}>CALL (看涨)</th>
                    <th className="border-x border-border py-2 text-foreground">行权价</th>
                    <th className="py-2 text-bear" colSpan={4}>PUT (看跌)</th>
                  </tr>
                  <tr className="border-b border-border text-[10px]">
                    <th className="py-1">OI</th>
                    <th className="py-1">IV%</th>
                    <th className="py-1">Bid</th>
                    <th className="py-1">Ask</th>
                    <th className="border-x border-border py-1">Strike</th>
                    <th className="py-1">Bid</th>
                    <th className="py-1">Ask</th>
                    <th className="py-1">IV%</th>
                    <th className="py-1">OI</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/50">
                  {(optChainQuery.data?.chain ?? []).map(row => (
                    <tr key={row.strike} className="hover:bg-elevated/40">
                      {/* CALL 侧 */}
                      <td
                        onClick={() => row.call && handleSelectContract(row.call)}
                        className={cn(
                          'cursor-pointer py-1.5 text-muted',
                          selectedContract?.symbol === row.call?.symbol && 'bg-bull/15 font-semibold text-foreground',
                        )}
                      >
                        {row.call?.openInterest ?? '--'}
                      </td>
                      <td
                        onClick={() => row.call && handleSelectContract(row.call)}
                        className={cn(
                          'cursor-pointer py-1.5 text-muted',
                          selectedContract?.symbol === row.call?.symbol && 'bg-bull/15',
                        )}
                      >
                        {row.call?.impliedVolatility != null ? `${row.call.impliedVolatility}%` : '--'}
                      </td>
                      <td
                        onClick={() => row.call && handleSelectContract(row.call)}
                        className={cn(
                          'cursor-pointer py-1.5 text-bull',
                          selectedContract?.symbol === row.call?.symbol && 'bg-bull/15 font-semibold',
                        )}
                      >
                        {fmtPrice(row.call?.bid)}
                      </td>
                      <td
                        onClick={() => row.call && handleSelectContract(row.call)}
                        className={cn(
                          'cursor-pointer py-1.5 text-foreground',
                          selectedContract?.symbol === row.call?.symbol && 'bg-bull/15 font-semibold',
                        )}
                      >
                        {fmtPrice(row.call?.ask ?? row.call?.lastPrice)}
                      </td>

                      {/* Strike */}
                      <td className="border-x border-border bg-elevated/60 py-1.5 font-semibold text-foreground">
                        {row.strike.toFixed(2)}
                      </td>

                      {/* PUT 侧 */}
                      <td
                        onClick={() => row.put && handleSelectContract(row.put)}
                        className={cn(
                          'cursor-pointer py-1.5 text-bear',
                          selectedContract?.symbol === row.put?.symbol && 'bg-bear/15 font-semibold',
                        )}
                      >
                        {fmtPrice(row.put?.bid)}
                      </td>
                      <td
                        onClick={() => row.put && handleSelectContract(row.put)}
                        className={cn(
                          'cursor-pointer py-1.5 text-foreground',
                          selectedContract?.symbol === row.put?.symbol && 'bg-bear/15 font-semibold',
                        )}
                      >
                        {fmtPrice(row.put?.ask ?? row.put?.lastPrice)}
                      </td>
                      <td
                        onClick={() => row.put && handleSelectContract(row.put)}
                        className={cn(
                          'cursor-pointer py-1.5 text-muted',
                          selectedContract?.symbol === row.put?.symbol && 'bg-bear/15',
                        )}
                      >
                        {row.put?.impliedVolatility != null ? `${row.put.impliedVolatility}%` : '--'}
                      </td>
                      <td
                        onClick={() => row.put && handleSelectContract(row.put)}
                        className={cn(
                          'cursor-pointer py-1.5 text-muted',
                          selectedContract?.symbol === row.put?.symbol && 'bg-bear/15 font-semibold text-foreground',
                        )}
                      >
                        {row.put?.openInterest ?? '--'}
                      </td>
                    </tr>
                  ))}
                  {(optChainQuery.data?.chain?.length ?? 0) === 0 && (
                    <tr>
                      <td colSpan={9} className="py-8 text-center text-muted">
                        {optChainQuery.isLoading ? '正在加载期权链…' : '暂无期权合约数据'}
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>

          {/* 右侧：期权下单面板 */}
          <div className="flex flex-col gap-3 rounded-xl border border-border bg-surface p-4 lg:col-span-4">
            <div className="text-sm font-semibold text-foreground">期权限价下单 (USDC / DAY)</div>
            {selectedContract ? (
              <div className="rounded-lg border border-border bg-elevated p-3 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-mono font-semibold text-foreground">{selectedContract.symbol}</span>
                  <span className={cn('rounded px-1.5 py-0.5 font-medium', selectedContract.contractType === 'CALL' ? 'bg-bull/15 text-bull' : 'bg-bear/15 text-bear')}>
                    {selectedContract.contractType}
                  </span>
                </div>
                <div className="mt-1 text-muted">
                  行权价 ${selectedContract.strikePrice} · 到期 {selectedContract.expirationDate} · 乘数 {selectedContract.multiplier}
                </div>
              </div>
            ) : (
              <div className="rounded-lg border border-dashed border-border p-3 text-xs text-muted">
                请先在左侧 T 型期权链中点击选择一个 Call 或 Put 合约
              </div>
            )}

            <div className="grid grid-cols-2 gap-1 rounded-lg bg-elevated p-1">
              <button
                type="button"
                onClick={() => handleOptSideChange('BUY')}
                className={cn(
                  'rounded-md py-1.5 text-xs font-semibold',
                  optSide === 'BUY' ? 'bg-bull text-white' : 'text-secondary',
                )}
              >
                买入 BUY
              </button>
              <button
                type="button"
                onClick={() => handleOptSideChange('SELL')}
                className={cn(
                  'rounded-md py-1.5 text-xs font-semibold',
                  optSide === 'SELL' ? 'bg-bear text-white' : 'text-secondary',
                )}
              >
                卖出 SELL
              </button>
            </div>

            <label className="flex flex-col gap-1 text-xs">
              <span className="text-muted">开平仓意图 (positionIntent)</span>
              <select
                value={optIntent}
                onChange={e => setOptIntent(e.target.value as typeof optIntent)}
                className="rounded-lg border border-border bg-base px-3 py-2 text-xs text-foreground outline-none focus:border-accent"
              >
                {optSide === 'BUY' ? (
                  <>
                    <option value="BUY_TO_OPEN">BUY_TO_OPEN (买入开仓)</option>
                    <option value="BUY_TO_CLOSE">BUY_TO_CLOSE (买入平空)</option>
                  </>
                ) : (
                  <>
                    <option value="SELL_TO_CLOSE">SELL_TO_CLOSE (卖出平多)</option>
                    <option value="SELL_TO_OPEN">SELL_TO_OPEN (卖出开空)</option>
                  </>
                )}
              </select>
            </label>

            <label className="flex flex-col gap-1 text-xs">
              <span className="text-muted">权利金限价 (USD / 股)</span>
              <input
                value={optPrice}
                onChange={e => setOptPrice(e.target.value)}
                placeholder="1.50"
                className="rounded-lg border border-border bg-base px-3 py-2 font-mono text-sm text-foreground outline-none focus:border-accent"
              />
            </label>

            <label className="flex flex-col gap-1 text-xs">
              <span className="text-muted">张数 (整张，1张 = {selectedContract?.multiplier || 100} 股)</span>
              <input
                type="number"
                min={1}
                step={1}
                value={optQty}
                onChange={e => setOptQty(e.target.value)}
                className="rounded-lg border border-border bg-base px-3 py-2 font-mono text-sm text-foreground outline-none focus:border-accent"
              />
            </label>

            <label className="flex flex-col gap-1 text-xs">
              <span className="text-muted">支付钱包 (walletType)</span>
              <select
                value={optWallet}
                onChange={e => setOptWallet(e.target.value as 'CARD' | 'MAIN')}
                className="rounded-lg border border-border bg-base px-3 py-2 text-xs text-foreground outline-none focus:border-accent"
              >
                <option value="CARD">资金钱包 (CARD)</option>
                <option value="MAIN">现货钱包 (MAIN)</option>
              </select>
            </label>

            <div className="rounded-lg bg-elevated px-3 py-2 text-xs text-secondary">
              预估总权利金: <span className="font-mono font-semibold text-foreground">${optEstCost} USDC</span>
            </div>

            <button
              type="button"
              disabled={!selectedContract || placeOptMut.isPending}
              onClick={() => placeOptMut.mutate()}
              className={cn(
                'mt-1 w-full rounded-full py-2.5 text-sm font-semibold text-white transition disabled:opacity-50',
                optSide === 'BUY' ? 'bg-bull hover:opacity-90' : 'bg-bear hover:opacity-90',
              )}
            >
              {placeOptMut.isPending ? '提交中…' : `确认提交期权委托 (${optIntent})`}
            </button>
          </div>

          {/* 底部：期权持仓 / 挂单 / 行权 / 历史 */}
          <div className="rounded-xl border border-border bg-surface p-4 lg:col-span-12">
            <div className="mb-3 flex flex-wrap items-center gap-2">
              {(['positions', 'open', 'exercisable', 'history'] as const).map(tab => (
                <button
                  key={tab}
                  type="button"
                  onClick={() => setOptSubTab(tab)}
                  className={cn(
                    'rounded-md px-3 py-1.5 text-xs font-medium',
                    optSubTab === tab ? 'bg-elevated text-foreground' : 'text-muted hover:text-foreground',
                  )}
                >
                  {tab === 'positions'
                    ? `期权持仓 (${optPositionsQuery.data?.positions?.length ?? 0})`
                    : tab === 'open'
                      ? `期权挂单 (${optOpenOrdersQuery.data?.orders?.length ?? 0})`
                      : tab === 'exercisable'
                        ? '可行权持仓'
                        : '期权历史订单'}
                </button>
              ))}
            </div>

            {optSubTab === 'positions' && (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-border text-muted">
                    <tr>
                      <th className="py-2 pr-3">OCC 合约</th>
                      <th className="py-2 pr-3">标的 / 类型</th>
                      <th className="py-2 pr-3">持仓张数</th>
                      <th className="py-2 pr-3">持仓均价</th>
                      <th className="py-2 pr-3">市值</th>
                      <th className="py-2">未实现盈亏</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/50">
                    {(optPositionsQuery.data?.positions ?? []).map(p => (
                      <tr key={p.symbol}>
                        <td className="py-2 pr-3 font-mono font-semibold">{p.symbol}</td>
                        <td className="py-2 pr-3">{p.underlyingSymbol} · {p.contractType}</td>
                        <td className="py-2 pr-3 font-mono">{p.quantity}</td>
                        <td className="py-2 pr-3 font-mono">${fmtPrice(p.avgPrice)}</td>
                        <td className="py-2 pr-3 font-mono">${fmtPrice(p.marketValue)}</td>
                        <td className="py-2 font-mono">${fmtPrice(p.unrealizedPnl)}</td>
                      </tr>
                    ))}
                    {(optPositionsQuery.data?.positions?.length ?? 0) === 0 && (
                      <tr><td colSpan={6} className="py-6 text-center text-muted">暂无期权持仓</td></tr>
                    )}
                  </tbody>
                </table>
              </div>
            )}

            {optSubTab === 'open' && (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-border text-muted">
                    <tr>
                      <th className="py-2 pr-3">OCC 合约</th>
                      <th className="py-2 pr-3">方向 / 意图</th>
                      <th className="py-2 pr-3">限价</th>
                      <th className="py-2 pr-3">张数 / 已成</th>
                      <th className="py-2 pr-3">状态</th>
                      <th className="py-2 text-right">操作</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/50">
                    {(optOpenOrdersQuery.data?.orders ?? []).map(o => (
                      <tr key={o.orderId}>
                        <td className="py-2 pr-3 font-mono font-semibold">{o.symbol}</td>
                        <td className="py-2 pr-3">{o.side} · {o.positionIntent}</td>
                        <td className="py-2 pr-3 font-mono">${fmtPrice(o.limitPrice)}</td>
                        <td className="py-2 pr-3 font-mono">{o.qty} / {o.filledQty}</td>
                        <td className="py-2 pr-3">{o.status}</td>
                        <td className="py-2 text-right">
                          <button
                            type="button"
                            onClick={() => cancelOptMut.mutate(o.orderId)}
                            className="rounded border border-border px-2 py-0.5 text-danger hover:bg-danger/10"
                          >
                            撤单
                          </button>
                        </td>
                      </tr>
                    ))}
                    {(optOpenOrdersQuery.data?.orders?.length ?? 0) === 0 && (
                      <tr><td colSpan={6} className="py-6 text-center text-muted">暂无期权挂单</td></tr>
                    )}
                  </tbody>
                </table>
              </div>
            )}

            {optSubTab === 'exercisable' && (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-border text-muted">
                    <tr>
                      <th className="py-2 pr-3">OCC 合约</th>
                      <th className="py-2 pr-3">可行权张数</th>
                      <th className="py-2 text-right">操作</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/50">
                    {(optExercisableQuery.data?.positions ?? []).map(p => (
                      <tr key={p.symbol}>
                        <td className="py-2 pr-3 font-mono font-semibold">{p.symbol}</td>
                        <td className="py-2 pr-3 font-mono">{p.availableQty || p.quantity}</td>
                        <td className="py-2 text-right">
                          <button
                            type="button"
                            onClick={() => exerciseOptMut.mutate({ symbol: p.symbol, qty: Number(p.availableQty || p.quantity || 1) })}
                            className="rounded bg-accent px-2.5 py-1 text-white"
                          >
                            提交行权
                          </button>
                        </td>
                      </tr>
                    ))}
                    {(optExercisableQuery.data?.positions?.length ?? 0) === 0 && (
                      <tr><td colSpan={3} className="py-6 text-center text-muted">暂无可行权期权</td></tr>
                    )}
                  </tbody>
                </table>
              </div>
            )}

            {optSubTab === 'history' && (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-border text-muted">
                    <tr>
                      <th className="py-2 pr-3">OCC 合约</th>
                      <th className="py-2 pr-3">方向 / 意图</th>
                      <th className="py-2 pr-3">限价 / 均价</th>
                      <th className="py-2 pr-3">张数 / 已成</th>
                      <th className="py-2 pr-3">状态</th>
                      <th className="py-2">时间</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/50">
                    {(optHistQuery.data?.rows ?? []).map(o => (
                      <tr key={o.orderId}>
                        <td className="py-2 pr-3 font-mono font-semibold">{o.symbol}</td>
                        <td className="py-2 pr-3">{o.side} · {o.positionIntent}</td>
                        <td className="py-2 pr-3 font-mono">${fmtPrice(o.limitPrice)} / ${fmtPrice(o.avgFilledPrice)}</td>
                        <td className="py-2 pr-3 font-mono">{o.qty} / {o.filledQty}</td>
                        <td className="py-2 pr-3">{o.status}</td>
                        <td className="py-2 text-muted">{fmtTime(o.createdAt)}</td>
                      </tr>
                    ))}
                    {(optHistQuery.data?.rows?.length ?? 0) === 0 && (
                      <tr><td colSpan={6} className="py-6 text-center text-muted">暂无期权历史订单</td></tr>
                    )}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* ================================================================ */}
      {/* Tab 3: 策略信号 -> 币安实盘自动跟单 (带风控限额与审计日志)         */}
      {/* ================================================================ */}
      {mainTab === 'auto' && <AutoTradePanel />}

      {/* 币安 API Key 配置弹窗 */}
      {configOpen && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-black/60 p-4">
          <div className="w-full max-w-lg rounded-xl border border-border bg-surface p-5 shadow-xl">
            <div className="mb-4 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <KeyRound className="h-4 w-4 text-accent" />
                <h2 className="text-base font-semibold text-foreground">配置币安美股 / 期权 SAPI 凭据</h2>
              </div>
              <button type="button" onClick={() => setConfigOpen(false)} className="text-muted hover:text-foreground">
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="mb-3 flex items-start gap-2 rounded-lg border border-warning/30 bg-warning/10 p-3 text-xs text-warning">
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
              <div>
                凭据仅保存在本机 <code>data/user_data/secrets.json</code> (0600 权限)。请确保在币安后台开通美股交易权限并勾选 API Key 的「启用交易」权限；期权交易需先在币安 App 完成问卷与测评。
              </div>
            </div>

            <div className="flex flex-col gap-3 text-xs">
              <label className="flex flex-col gap-1">
                <span className="text-muted">API Key {configQuery.data?.configured ? `(当前: ${configQuery.data.api_key_masked})` : ''}</span>
                <input
                  value={apiKeyInput}
                  onChange={e => setApiKeyInput(e.target.value)}
                  placeholder="留空则保持原值"
                  className="rounded-lg border border-border bg-base px-3 py-2 font-mono text-foreground outline-none focus:border-accent"
                />
              </label>

              <label className="flex flex-col gap-1">
                <span className="text-muted">签名类型</span>
                <select
                  value={keyTypeInput}
                  onChange={e => setKeyTypeInput(e.target.value as 'HMAC' | 'ED25519')}
                  className="rounded-lg border border-border bg-base px-3 py-2 text-foreground outline-none focus:border-accent"
                >
                  <option value="HMAC">HMAC-SHA256 (标准 API Secret)</option>
                  <option value="ED25519">Ed25519 (PEM 私钥)</option>
                </select>
              </label>

              <label className="flex flex-col gap-1">
                <span className="text-muted">API Secret / Ed25519 PEM 私钥</span>
                <textarea
                  rows={3}
                  value={apiSecretInput}
                  onChange={e => setApiSecretInput(e.target.value)}
                  placeholder={keyTypeInput === 'ED25519' ? '-----BEGIN PRIVATE KEY-----...' : '输入 HMAC Secret (留空保持原值)'}
                  className="rounded-lg border border-border bg-base px-3 py-2 font-mono text-foreground outline-none focus:border-accent"
                />
              </label>

              <label className="flex flex-col gap-1">
                <span className="text-muted">Base URL</span>
                <input
                  value={baseUrlInput}
                  onChange={e => setBaseUrlInput(e.target.value)}
                  className="rounded-lg border border-border bg-base px-3 py-2 font-mono text-foreground outline-none focus:border-accent"
                />
              </label>
            </div>

            <div className="mt-5 flex flex-wrap items-center justify-between gap-2 border-t border-border pt-4">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => testConfigMut.mutate()}
                  disabled={testConfigMut.isPending}
                  className="flex items-center gap-1 rounded-lg border border-border px-3 py-1.5 text-xs text-foreground hover:bg-elevated"
                >
                  {testConfigMut.isSuccess && testConfigMut.data.ok ? (
                    <CheckCircle2 className="h-3.5 w-3.5 text-bull" />
                  ) : testConfigMut.isSuccess && !testConfigMut.data.ok ? (
                    <XCircle className="h-3.5 w-3.5 text-danger" />
                  ) : null}
                  <span>测试连接</span>
                </button>
                <button
                  type="button"
                  onClick={() => signDisclaimerMut.mutate()}
                  disabled={signDisclaimerMut.isPending}
                  className="rounded-lg border border-border px-3 py-1.5 text-xs text-secondary hover:bg-elevated hover:text-foreground"
                >
                  签署美股免责声明
                </button>
              </div>
              <button
                type="button"
                onClick={() => saveConfigMut.mutate()}
                disabled={saveConfigMut.isPending}
                className="rounded-lg bg-accent px-4 py-1.5 text-xs font-semibold text-white hover:opacity-90"
              >
                {saveConfigMut.isPending ? '保存中…' : '保存凭据'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
