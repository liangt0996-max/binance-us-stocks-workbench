// 币安美股正股/ETF & 美股期权实盘交易 API 客户端 (/api/binance/*)

async function binanceFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers ?? {}),
    },
    ...init,
  })
  const text = await res.text()
  let data: unknown = null
  if (text) {
    try {
      data = JSON.parse(text)
    } catch {
      data = text
    }
  }
  if (!res.ok) {
    const detail =
      typeof data === 'object' && data !== null && 'detail' in data
        ? String((data as { detail: unknown }).detail)
        : `HTTP ${res.status}`
    throw new Error(detail)
  }
  if (typeof data === 'string') {
    // 后端未提供该接口时会回落到 SPA index.html，避免把 HTML 当数据渲染导致页面崩溃
    throw new Error('后端接口不可用（返回非 JSON），请重启/升级后端服务')
  }
  return data as T
}

export interface BinanceConfig {
  configured: boolean
  trade_ready: boolean
  api_key_masked: string
  has_secret: boolean
  key_type: 'HMAC' | 'ED25519'
  base_url: string
}

export interface USMarketStatus {
  timezone: string
  eastern_time: string
  trade_date: string
  is_trading_day: boolean
  session: 'PRE_MARKET' | 'RTH' | 'AFTER_HOURS' | 'OVERNIGHT' | 'CLOSED'
  session_label: string
  binance_configured: boolean
  binance_trade_ready: boolean
}

export interface USSymbolItem {
  symbol: string
  name: string
  asset_type?: string
  tradability?: string
  fractionable?: boolean
  fractionableEh?: boolean
  overnightSupported?: boolean
  extendedSession?: boolean
  minNotional?: string
  maxNotional?: string
  stepSize?: string
}

export interface USQuote {
  symbol: string
  last_price: number | null
  close: number | null
  prev_close: number | null
  open: number | null
  high: number | null
  low: number | null
  volume: number
  change_pct: number | null
  bid_price: number | null
  ask_price: number | null
  bid_size: number | null
  ask_size: number | null
  timestamp: number
  source: string
}

export interface EquityOrderRow {
  orderId: string
  symbol: string
  quote: string
  side: 'BUY' | 'SELL'
  orderType: string
  limitPrice: string | null
  avgFilledPrice: string | null
  qty: string | null
  notional: string | null
  filledQty: string
  filledTotal: string | null
  fee: string
  session: string | null
  status: string
  createdAt: number
  updatedAt: number
}

export interface EquityTradeRow {
  executionId: string
  orderId: string
  symbol: string
  quote: string
  side: 'BUY' | 'SELL'
  orderType: string
  price: string
  qty: string
  total: string
  executionAt: number
}

export interface OptionContractItem {
  symbol: string
  contractType: 'CALL' | 'PUT'
  strikePrice: string
  multiplier: string
  contractSize: number
  expirationDate: string
  status?: string
  lastPrice?: number | null
  bid?: number | null
  ask?: number | null
  volume?: number
  openInterest?: number
  impliedVolatility?: number | null
  inTheMoney?: boolean
}

export interface OptionChainRow {
  strike: number
  call: OptionContractItem | null
  put: OptionContractItem | null
}

export interface OptionOrderRow {
  orderId: string
  symbol: string
  underlyingSymbol?: string
  contractType?: string
  strikePrice?: string
  side: 'BUY' | 'SELL'
  positionIntent?: string
  limitPrice?: string | null
  avgFilledPrice?: string | null
  qty: string
  filledQty: string
  status: string
  createdAt: number
}

export interface OptionPositionRow {
  symbol: string
  underlyingSymbol?: string
  contractType?: string
  strikePrice?: string
  expirationDate?: string | number
  quantity?: string
  availableQty?: string
  avgPrice?: string
  marketValue?: string
  unrealizedPnl?: string
}

export interface WalletBalances {
  configured: boolean
  funding: Record<string, { free: string; locked: string; freeze?: string }>
  spot: Record<string, { free: string; locked: string }>
  errors?: string[]
}

export const binanceApi = {
  getConfig: () => binanceFetch<BinanceConfig>('/api/binance/config'),
  saveConfig: (body: { api_key?: string; api_secret?: string; key_type?: string; base_url?: string }) =>
    binanceFetch<BinanceConfig & { status: string }>('/api/binance/config', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  testConfig: () =>
    binanceFetch<{ ok: boolean; message: string; trade_ready?: boolean }>('/api/binance/config/test', {
      method: 'POST',
    }),
  signDisclaimer: () =>
    binanceFetch<{ status: string; result: unknown }>('/api/binance/account/disclaimer', {
      method: 'POST',
    }),
  getMarketStatus: () => binanceFetch<USMarketStatus>('/api/binance/market/status'),
  getBalances: () => binanceFetch<WalletBalances>('/api/binance/account/balances'),
  searchSymbols: (q = '', limit = 50) =>
    binanceFetch<{ source: string; total: number; symbols: USSymbolItem[] }>(
      `/api/binance/market/symbols?q=${encodeURIComponent(q)}&limit=${limit}`,
    ),
  getQuote: (symbol: string) =>
    binanceFetch<{ quote: USQuote; rules: USSymbolItem | null }>(
      `/api/binance/market/quote/${encodeURIComponent(symbol)}`,
    ),
  placeEquityOrder: (body: {
    symbol: string
    side: 'BUY' | 'SELL'
    order_type: 'LIMIT' | 'MARKET'
    price?: string
    quantity?: string
    notional?: string
    quote_asset?: string
    time_in_force?: 'DAY' | 'GTC'
    trading_session?: 'RTH' | 'EXTENDED' | '24H'
    wallet_type?: 'CARD' | 'MAIN'
    tokenize?: boolean
  }) =>
    binanceFetch<{ status: string; orderId: string; clientOrderId: string }>('/api/binance/equity/order', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  cancelEquityOrder: (order_id: string) =>
    binanceFetch<{ orderId: string; status: string }>('/api/binance/equity/order/cancel', {
      method: 'POST',
      body: JSON.stringify({ order_id }),
    }),
  cancelAllEquityOrders: () =>
    binanceFetch<{ success: boolean }>('/api/binance/equity/order/cancel-all', { method: 'POST' }),
  getOpenEquityOrders: () =>
    binanceFetch<{ orders: EquityOrderRow[]; configured: boolean }>('/api/binance/equity/orders/open'),
  getEquityOrderHistory: (days = 30) =>
    binanceFetch<{ total: number; rows: EquityOrderRow[]; configured: boolean }>(
      `/api/binance/equity/orders/history?days=${days}`,
    ),
  getEquityTrades: (days = 30) =>
    binanceFetch<{ total: number; rows: EquityTradeRow[]; configured: boolean }>(
      `/api/binance/equity/trades?days=${days}`,
    ),
  getOptionExpirations: (symbol: string) =>
    binanceFetch<{ symbol: string; source: string; expirations: Array<{ expirationDate: string; rootSymbol: string }> }>(
      `/api/binance/options/expirations/${encodeURIComponent(symbol)}`,
    ),
  getOptionChain: (symbol: string, expiration: string) =>
    binanceFetch<{ symbol: string; expiration: string; source: string; count: number; chain: OptionChainRow[] }>(
      `/api/binance/options/chain/${encodeURIComponent(symbol)}?expiration=${encodeURIComponent(expiration)}`,
    ),
  placeOptionOrder: (body: {
    symbol: string
    side: 'BUY' | 'SELL'
    quantity: number
    price: string
    position_intent?: 'BUY_TO_OPEN' | 'SELL_TO_CLOSE' | 'SELL_TO_OPEN' | 'BUY_TO_CLOSE'
    wallet_type?: 'CARD' | 'MAIN'
    strike_price?: string
    contract_type?: 'CALL' | 'PUT'
  }) =>
    binanceFetch<{ status: string; orderId?: string; clientOrderId: string }>('/api/binance/options/order', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  cancelOptionOrder: (order_id: string) =>
    binanceFetch<{ orderId: string; status: string }>('/api/binance/options/order/cancel', {
      method: 'POST',
      body: JSON.stringify({ order_id }),
    }),
  exerciseOption: (symbol: string, quantity: number) =>
    binanceFetch<{ status: string }>('/api/binance/options/exercise', {
      method: 'POST',
      body: JSON.stringify({ symbol, quantity }),
    }),
  getOptionPositions: () =>
    binanceFetch<{ positions: OptionPositionRow[]; configured: boolean }>('/api/binance/options/positions'),
  getExercisableOptions: () =>
    binanceFetch<{ positions: OptionPositionRow[]; configured: boolean }>('/api/binance/options/exercisable'),
  getOpenOptionOrders: () =>
    binanceFetch<{ orders: OptionOrderRow[]; configured: boolean }>('/api/binance/options/orders/open'),
  getOptionOrderHistory: (days = 30) =>
    binanceFetch<{ total: number; rows: OptionOrderRow[]; configured: boolean }>(
      `/api/binance/options/orders/history?days=${days}`,
    ),
  getSectors: () =>
    binanceFetch<{
      sectors: Array<{
        symbol: string
        name: string
        en: string
        last_price: number | null
        change_pct: number | null
        volume: number
      }>
    }>('/api/binance/market/sectors'),
  getMarketRegime: (historyDays = 45) =>
    binanceFetch<USMarketRegimeData>(`/api/binance/market/regime?history_days=${historyDays}`),
  getMarketRecap: () =>
    binanceFetch<USMarketRecapData>('/api/binance/market/recap'),
  getMovers: (params?: { preset?: string; sort_by?: string; limit?: number }) => {
    const q = new URLSearchParams()
    if (params?.preset) q.set('preset', params.preset)
    if (params?.sort_by) q.set('sort_by', params.sort_by)
    if (params?.limit) q.set('limit', String(params.limit))
    return binanceFetch<USMoversResponse>(`/api/binance/scanner/movers?${q.toString()}`)
  },
  getCryptoMovers: (params?: { universe?: string; sort_by?: string; limit?: number }) => {
    const q = new URLSearchParams()
    if (params?.universe) q.set('universe', params.universe)
    if (params?.sort_by) q.set('sort_by', params.sort_by)
    if (params?.limit) q.set('limit', String(params.limit))
    return binanceFetch<USMoversResponse>(`/api/binance/scanner/crypto-movers?${q.toString()}`)
  },
  getOptionsRadar: (symbol: string, expiration?: string) => {
    const q = expiration ? `?expiration=${encodeURIComponent(expiration)}` : ''
    return binanceFetch<USOptionsRadarResponse>(`/api/binance/scanner/options/${encodeURIComponent(symbol)}${q}`)
  },
  getDataPresets: () =>
    binanceFetch<{ presets: Array<{ id: string; name: string; description: string; count: number }> }>(
      '/api/binance/data/presets',
    ),
  getFinancials: (symbol: string) =>
    binanceFetch<{
      symbol: string
      name: string
      sector?: string
      industry?: string
      metrics: Record<string, number | null>
      quarterly_income: Array<Record<string, unknown>>
      quarterly_balance_sheet: Array<Record<string, unknown>>
      quarterly_cashflow: Array<Record<string, unknown>>
    }>(`/api/binance/financials/${encodeURIComponent(symbol)}`),
  syncUSData: (body?: { symbols?: string[]; preset?: string; days?: number; include_minute?: boolean; minute_freq?: string }) =>
    binanceFetch<{
      status: string
      symbols_synced: number
      daily_rows: number
      adj_factor_rows?: number
      minute_rows?: number
      enriched_rows: number
      error?: string | null
    }>('/api/binance/data/sync', {
      method: 'POST',
      body: JSON.stringify(body ?? { preset: 'core', days: 365, include_minute: true, minute_freq: '5m' }),
    }),
  getEquityPositions: () =>
    binanceFetch<{
      configured: boolean
      positions: Array<{
        symbol: string
        quantity: number
        avg_cost: number | null
        last_price: number | null
        change_pct: number | null
        market_value: number | null
        unrealized_pnl: number | null
        pnl_pct: number | null
      }>
    }>('/api/binance/equity/positions'),
  getAutoTradeConfig: () =>
    binanceFetch<{ config: AutoTradeConfig }>('/api/binance/auto-trade/config'),
  updateAutoTradeConfig: (patch: Partial<AutoTradeConfig>) =>
    binanceFetch<{ status: string; config: AutoTradeConfig }>('/api/binance/auto-trade/config', {
      method: 'POST',
      body: JSON.stringify(patch),
    }),
  triggerAutoTrade: (body: {
    strategy_name: string
    symbol: string
    side: 'BUY' | 'SELL'
    notional_usd?: number
    quantity?: number
    limit_price?: number
    reason?: string
    force_dry_run?: boolean
  }) =>
    binanceFetch<AutoTradeLogRow>('/api/binance/auto-trade/trigger', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  getAutoTradeLogs: (limit = 50) =>
    binanceFetch<{ logs: AutoTradeLogRow[] }>(`/api/binance/auto-trade/logs?limit=${limit}`),
  getTokenizedUniverse: (q = '', onlyTradable = true) =>
    binanceFetch<{ source: string; trading_hours: string; quote_asset: string; total: number; items: TokenizedAssetItem[] }>(
      `/api/binance/tokenized/universe?q=${encodeURIComponent(q)}&only_tradable=${onlyTradable}`,
    ),
  listUSStrategies: () =>
    binanceFetch<{ items: USStrategyMeta[] }>('/api/binance/us-strategies'),
  getUSStrategyTemplate: () =>
    binanceFetch<{ filename: string; code: string }>('/api/binance/us-strategies/template'),
  importUSStrategy: (body: { code: string; filename?: string }) =>
    binanceFetch<{ status: string; strategy: USStrategyMeta }>('/api/binance/us-strategies/import', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  deleteUSStrategy: (id: string) =>
    binanceFetch<{ status: string; deleted: string }>(`/api/binance/us-strategies/${encodeURIComponent(id)}`, {
      method: 'DELETE',
    }),
  runUSStrategy: (id: string, body?: { params?: Record<string, unknown>; symbols?: string[]; days?: number }) =>
    binanceFetch<USStrategyRunResult>(`/api/binance/us-strategies/${encodeURIComponent(id)}/run`, {
      method: 'POST',
      body: JSON.stringify(body || {}),
    }),
  listUSFrameworks: () =>
    binanceFetch<{ items: USBacktestFrameworkMeta[] }>('/api/binance/us-backtest/frameworks'),
  getUSBacktestTemplate: () =>
    binanceFetch<{ filename: string; code: string }>('/api/binance/us-backtest/template'),
  importUSFramework: (body: { code: string; filename?: string }) =>
    binanceFetch<{ status: string; framework: USBacktestFrameworkMeta }>('/api/binance/us-backtest/frameworks/import', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  deleteUSFramework: (id: string) =>
    binanceFetch<{ status: string; deleted: string }>(`/api/binance/us-backtest/frameworks/${encodeURIComponent(id)}`, {
      method: 'DELETE',
    }),
  runUSFrameworkBacktest: (body: {
    framework_id: string
    strategy_id: string
    initial_cash_usd?: number
    slippage_bps?: number
    max_positions?: number
    hold_days?: number
    benchmark?: string
    days?: number
    symbols?: string[]
    params?: Record<string, unknown>
  }) =>
    binanceFetch<USBacktestRunReport>('/api/binance/us-backtest/run', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  getPositionMgmtPresets: () =>
    binanceFetch<PositionMgmtCatalogResponse>('/api/binance/position-mgmt/presets'),
  runPositionMgmtBacktest: (body: {
    strategy_pool: PositionMgmtSubStrategySpec[]
    position_strategy?: string
    rotation_lookback?: number
    rate_limit?: number
    initial_cash_usdc?: number
    fee_bps?: number
    slippage_bps?: number
    days?: number
    start_date?: string
    end_date?: string
    capital_flow?: PositionMgmtCapitalFlowSpec
  }) =>
    binanceFetch<PositionMgmtRunReport>('/api/binance/position-mgmt/run', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  getTokenizedPaperAccount: () =>
    binanceFetch<TokenizedPaperAccount>('/api/binance/paper/account'),
  placeTokenizedPaperOrder: (body: {
    symbol: string
    side: 'BUY' | 'SELL'
    notional_usdc?: number
    quantity?: number
    close_all?: boolean
    reason?: string
  }) =>
    binanceFetch<{ status: string; fill: TokenizedPaperTrade; account: TokenizedPaperAccount }>('/api/binance/paper/order', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  rebalanceTokenizedPaper: (body: {
    targets: Array<{ symbol: string; weight_pct: number }>
    reason?: string
  }) =>
    binanceFetch<{ status: string; fills_count: number; fills: TokenizedPaperTrade[]; account: TokenizedPaperAccount }>('/api/binance/paper/rebalance', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  resetTokenizedPaperAccount: (body: {
    initial_cash_usdc?: number
    spread_bps?: number
    slippage_bps?: number
  }) =>
    binanceFetch<TokenizedPaperAccount>('/api/binance/paper/reset', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  reconcileAutoTradeFills: () =>
    binanceFetch<AutoTradeReconcileResponse>('/api/binance/auto-trade/reconcile'),
  getUsPaperSchedulerStatus: () =>
    binanceFetch<UsPaperSchedulerStatus>('/api/binance/paper/scheduler/status'),
  startUsPaperScheduler: (body: {
    preset_id: string
    rebalance_interval_hours?: number
    custom_symbols?: string[] | string
    days?: number
    run_immediately?: boolean
  }) =>
    binanceFetch<UsPaperRunResult>('/api/binance/paper/scheduler/start', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  stopUsPaperScheduler: () =>
    binanceFetch<UsPaperSchedulerStatus>('/api/binance/paper/scheduler/stop', {
      method: 'POST',
    }),
  runUsPaperStrategyNow: (body: {
    preset_id: string
    custom_symbols?: string[] | string
    days?: number
    rebalance?: boolean
  }) =>
    binanceFetch<UsPaperRunResult>('/api/binance/paper/scheduler/run-now', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
}

export interface AutoTradeConfig {
  enabled: boolean
  dry_run: boolean
  max_order_notional_usd: number
  max_daily_orders: number
  max_daily_notional_usd: number
  default_order_type: string
  default_trading_session: string
  default_wallet_type: string
  tokenize: boolean
  allowed_symbols: string[]
  blocked_symbols: string[]
}

export interface AutoTradeLogRow {
  id: string
  ts: number
  trade_date: string
  strategy_name: string
  symbol: string
  side: string
  notional_usd: number
  quantity: number | null
  limit_price: number | null
  dry_run: boolean
  status: string
  order_id: string | null
  reason: string
  message: string
}

export interface USMarketRegimeData {
  as_of_et: string
  session: string
  phase: {
    code: 'risk_on' | 'rotation' | 'caution' | 'risk_off' | 'panic' | string
    score: number
    label: string
    meaning: string
    action: string
    tone: 'bull' | 'accent' | 'warning' | 'bear' | string
  }
  vix: {
    symbol: string
    last_price: number | null
    prev_close: number | null
    change_pct: number | null
    zone: { code: string; label: string; tone: string }
  }
  indices: Array<{
    symbol: string
    name: string
    last_price: number | null
    change_pct: number | null
    volume: number | null
  }>
  sector_summary: {
    total: number
    advancing: number
    declining: number
    advance_ratio_pct: number | null
    leaders: Array<{ symbol: string; name: string; change_pct: number | null }>
    laggards: Array<{ symbol: string; name: string; change_pct: number | null }>
  }
  sectors: Array<{
    symbol: string
    name: string
    en: string
    last_price: number | null
    change_pct: number | null
    volume: number
  }>
  breadth: {
    available: boolean
    latest_date: string | null
    universe_size: number
    advancers: number
    decliners: number
    unchanged: number
    advance_ratio_pct: number | null
    above_ma20_pct: number | null
    above_ma50_pct: number | null
    new_high_52w: number
    new_low_52w: number
    history: Array<{
      date: string
      total: number
      advancers: number
      decliners: number
      advance_ratio_pct: number | null
      above_ma20_pct: number | null
      above_ma50_pct: number | null
      new_high_52w: number
      new_low_52w: number
      spy_close: number | null
      spy_ret_pct: number | null
    }>
  }
  updated_at: number
}

export interface USMoverRow {
  symbol: string
  last_price: number | null
  prev_close: number | null
  open: number | null
  change_pct: number | null
  gap_pct: number | null
  range_pct: number | null
  volume: number
  dollar_volume: number
  tags: string[]
  source: string
  market?: string
  base_asset?: string
  high_24h?: number | null
  low_24h?: number | null
}

export interface USMoversResponse {
  as_of_et: string
  session: string
  preset: string
  sort_by: string
  total_scanned: number
  market?: string
  source?: string
  abnormal_count?: number
  warning?: string | null
  rows: USMoverRow[]
}

export interface USOptionsRadarResponse {
  symbol: string
  underlying_price: number | null
  expiration: string | null
  expirations: string[]
  summary: {
    total_contracts: number
    call_volume: number
    put_volume: number
    call_oi: number
    put_oi: number
    put_call_vol_ratio: number | null
    put_call_oi_ratio: number | null
    max_pain: number | null
    max_pain_diff_pct: number | null
    atm_iv_pct: number | null
    expected_move_pct: number | null
    sentiment: string
  } | null
  unusual_contracts: Array<{
    contract: string
    contract_type: 'CALL' | 'PUT' | string
    strike: number
    last_price: number | null
    bid: number | null
    ask: number | null
    volume: number
    open_interest: number
    vol_oi_ratio: number
    iv_pct: number | null
    premium_usd: number
    is_unusual: boolean
  }>
  error?: string
  updated_at?: number
}

export interface USMarketRecapData {
  as_of_et: string
  session: string
  phase: USMarketRegimeData['phase']
  vix: USMarketRegimeData['vix']
  indices: USMarketRegimeData['indices']
  sector_summary: USMarketRegimeData['sector_summary']
  top_gainers: USMoverRow[]
  top_losers: USMoverRow[]
  markdown: string
}


export interface TokenizedAssetItem {
  symbol: string
  token_symbol: string
  name: string
  exchange: string
  asset_type: string
  multiplier: number
  quote_asset: string
  tradability: string
  fractionable: boolean
  trading_hours: string
  tokenized: boolean
}

export interface USStrategyMeta {
  id: string
  name: string
  version: string
  description: string
  market: string
  timeframe: string
  entry_fn: string
  filename?: string
  params?: Array<{ key: string; label?: string; type?: string; default?: unknown }>
  created_at?: string
  updated_at?: string
}

export interface USStrategySignal {
  symbol: string
  token_symbol: string
  name: string
  side: 'BUY' | 'SELL' | string
  score: number | null
  price: number | null
  notional_usd: number
  quantity: number | null
  order_type: string
  trading_session: string
  trading_hours: string
  reason: string
}

export interface USStrategyRunResult {
  strategy_id: string
  strategy_name: string
  trading_hours: string
  universe_count: number
  signal_count: number
  elapsed_ms: number
  params: Record<string, unknown>
  signals: USStrategySignal[]
}

export interface USBacktestFrameworkMeta {
  id: string
  name: string
  version: string
  description: string
  supports_24x7: boolean
  supports_fractional: boolean
  filename?: string
  created_at?: string
  updated_at?: string
}

export interface USBacktestRunReport {
  framework_id: string
  framework_name: string
  strategy_id: string
  strategy_name: string
  trading_hours: string
  universe_count: number
  elapsed_ms: number
  metrics: {
    initial_cash_usd: number
    final_equity_usd: number
    total_return_pct: number
    benchmark_return_pct: number
    excess_return_pct: number
    sharpe: number
    max_drawdown_pct: number
    win_rate_pct: number
    trade_count: number
  }
  equity_curve: Array<{ date: string; equity: number; benchmark: number }>
  trades: Array<{
    date: string
    symbol: string
    token_symbol?: string
    side: string
    price: number
    quantity: number
    notional_usd: number
    pnl_usd: number
    reason: string
  }>
}


export interface PositionMgmtSubStrategySpec {
  name: string
  factor_type: string
  lookback_days: number
  hold_days: number
  top_n: number
  cap_weight: number
  exit_cooldown: number
  max_hold_days: number
  re_timing_ma: number
  symbols?: string[]
}

export interface PositionMgmtCapitalFlowSpec {
  name: 'none' | 'DrawdownAdd' | 'ScheduledDCA' | string
  dd_threshold?: number
  original_ratio?: number
  period_days?: number
  amount_usdc?: number
}

export interface PositionMgmtPreset {
  id: string
  name: string
  description: string
  position_strategy: string
  rotation_lookback: number
  rate_limit: number
  initial_cash_usdc: number
  fee_bps: number
  slippage_bps: number
  days: number
  capital_flow?: PositionMgmtCapitalFlowSpec
  strategy_pool: PositionMgmtSubStrategySpec[]
}

export interface PositionMgmtCatalogResponse {
  framework_version: string
  framework_installed: boolean
  installed_packages?: {
    position_mgmt: boolean
    position_mgmt_trading: boolean
    babiq_rotation: boolean
    momentum_factors_69: number
    short_strategy_75107?: boolean
    short_strategy_82694?: boolean
  }
  modules: {
    positions: string[]
    signals: string[]
    capital_flows: string[]
    factors: string[]
    momentum_factors?: string[]
  }
  default_universe: string[]
  presets: PositionMgmtPreset[]
}

export interface PositionMgmtDataAudit {
  source: string
  adjusted: boolean
  no_lookahead_bfill: boolean
  requested_symbols: number
  loaded_symbols: number
  missing_symbols: string[]
  total_trading_days: number
  start_date: string
  end_date: string
  warnings: string[]
  symbols_detail: Array<{
    symbol: string
    bars: number
    missing_days: number
    coverage_pct: number
    first_date: string | null
    last_date: string | null
  }>
}

export interface PositionMgmtRunReport {
  framework: string
  generated_at: string
  data_audit?: PositionMgmtDataAudit
  period: { start_date: string; end_date: string; trading_days: number }
  config: Record<string, unknown>
  metrics: {
    cumulative_nav: number
    final_equity_usdc: number
    total_invested_usdc: number
    net_profit_usdc: number
    total_return_pct: number
    annual_return_pct: number
    max_drawdown_pct: number
    max_dd_start: string
    max_dd_end: string
    calmar_ratio: number
    ulcer_index: number
    return_to_ulcer: number
    sharpe_ratio: number
    win_rate_pct: number
    profit_loss_ratio: number
    max_consec_win: number
    max_consec_loss: number
    volatility_ann_pct: number
    spy_return_pct: number
    excess_return_pct: number
  }
  sub_strategies: Array<{
    index: number
    name: string
    factor_type: string
    cap_weight: number
    re_timing_ma: number
    final_nav: number
    total_return_pct: number
    max_drawdown_pct: number
    active_ratio_pct: number
  }>
  capital_flow_events: Array<{
    date: string
    rule: string
    type: string
    amount_usdc: number
    nav: number
    drawdown_pct: number | null
  }>
  yearly_returns: Array<{ period: string; return_pct: number }>
  monthly_returns: Array<{ period: string; return_pct: number }>
  latest_holdings: Array<{
    symbol: string
    token_symbol: string
    weight_pct: number
    target_usdc: number
    last_price: number
    trading_hours: string
    quote_asset: string
  }>
  curve: Array<{
    date: string
    nav: number
    spy_nav: number
    equity_usdc: number
    invested_usdc: number
    drawdown_pct: number
    position_ratio_pct: number
    holding_count: number
    max_single_weight_pct: number
    cash_flow_usdc: number
    sub_navs: Record<string, number>
  }>
}


export interface TokenizedPaperPosition {
  symbol: string
  token_symbol: string
  quantity: number
  avg_cost: number
  mark_price: number
  bid: number
  ask: number
  market_value_usdc: number
  weight_pct: number
  unrealized_pnl_usdc: number
  unrealized_pnl_pct: number
  trading_hours: string
  quote_asset: string
}

export interface TokenizedPaperTrade {
  order_id: string
  timestamp: string
  symbol: string
  token_symbol: string
  side: string
  quantity: number
  fill_price: number
  notional_usdc: number
  bid: number
  ask: number
  spread_bps: number
  slippage_bps: number
  fee_usdc: number
  realized_pnl_usdc: number
  quote_source: string
  source: string
  reason: string
  status: string
  trading_hours: string
}

export interface TokenizedPaperAccount {
  account_name: string
  quote_asset: string
  trading_hours: string
  initial_cash_usdc: number
  cash_usdc: number
  market_value_usdc: number
  total_equity_usdc: number
  realized_pnl_usdc: number
  unrealized_pnl_usdc: number
  total_pnl_usdc: number
  total_return_pct: number
  spread_bps: number
  slippage_bps: number
  fee_bps: number
  positions: TokenizedPaperPosition[]
  trades: TokenizedPaperTrade[]
  updated_at?: string
}

export interface AutoTradeReconcileResponse {
  checked_at: string
  live_binance_checked: boolean
  total_auto_logs: number
  matched_live: number
  matched_paper: number
  dry_run_or_pending: number
  paper_trade_count: number
  records: Array<{
    timestamp: string
    symbol: string
    token_symbol: string
    side: string
    notional_usd: number
    client_order_id: string
    reconcile_status: string
  }>
}

export interface UsPaperHoldingSignal {
  symbol: string
  token_symbol: string
  weight_pct: number
  target_usdc: number
  last_price: number
  trading_hours?: string
  quote_asset?: string
}

export interface UsPaperSchedulerLog {
  timestamp: string
  trigger: string
  preset_id: string
  preset_name: string
  status: 'ok' | 'error'
  fills_count: number
  summary: string
}

export interface UsPaperSchedulerStatus {
  running: boolean
  preset_id: string
  preset_name: string
  rebalance_interval_hours: number
  custom_symbols: string[]
  days: number
  last_run_at: string | null
  next_run_at: string | null
  last_error: string | null
  last_fills_count: number
  last_holdings: UsPaperHoldingSignal[]
  last_metrics: {
    total_return_pct?: number | null
    annual_return_pct?: number | null
    max_drawdown_pct?: number | null
    sharpe_ratio?: number | null
  } | null
  run_count: number
  recent_logs: UsPaperSchedulerLog[]
}

export interface UsPaperRunResult {
  status: UsPaperSchedulerStatus
  account: TokenizedPaperAccount
  latest_holdings: UsPaperHoldingSignal[]
  fills_count: number
}
