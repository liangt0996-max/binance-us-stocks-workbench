/** Typed API client for Binance Cryptocurrency (Spot + USDT-M Futures) Multi-Factor, Paper, Live API & Quantclass Bridge. */

export interface CryptoFactorMeta {
  name: string
  category: string
  category_label: string
  source_package: string
  is_cross: boolean
  needs_btc: boolean
  needs_eth: boolean
  default_param: number | string
  description: string
  runnable_crypto: boolean
}

export interface CryptoFactorItem {
  name: string
  param: number | string
  is_sort_asc: boolean
  weight: number
}

export interface CryptoFilterItem {
  name: string
  param: number | string
  expr: string
  ascending: boolean
}

export interface CryptoPreset {
  id: string
  name: string
  source_package: string
  description: string
  market_type: 'swap' | 'spot'
  interval: '1d' | '4h' | '1h'
  direction: 'long_only' | 'short_only' | 'long_short'
  leverage: number
  select_coin_num: number
  hold_period_bars: number
  offset_count: number
  fee_rate: number
  symbols: string[]
  factor_list: CryptoFactorItem[]
  filter_list: CryptoFilterItem[]
  filter_list_post: CryptoFilterItem[]
}

export interface CryptoBacktestRequest {
  preset_id?: string | null
  market_type?: 'swap' | 'spot'
  interval?: '1d' | '4h' | '1h'
  start_date?: string
  end_date?: string
  symbols?: string[]
  factor_list?: CryptoFactorItem[]
  filter_list?: CryptoFilterItem[]
  filter_list_post?: CryptoFilterItem[]
  direction?: 'long_only' | 'short_only' | 'long_short'
  select_coin_num?: number
  hold_period_bars?: number
  offset_count?: number
  leverage?: number
  fee_rate?: number
  slippage_bps?: number
  enable_funding_rate?: boolean
  fallback_funding_rate_8h?: number
  offline_data_dir?: string
  initial_capital?: number
  equity_ma_window?: number
}

export interface CryptoBacktestResult {
  preset_id?: string | null
  config: Record<string, unknown>
  metrics: {
    total_return_pct: number
    annual_return_pct: number
    max_drawdown_pct: number
    sharpe: number
    calmar: number
    win_rate_pct: number
    profit_loss_ratio: number
    total_trades: number
    final_equity: number
    benchmark_return_pct: number
  }
  equity_curve: Array<{
    date: string
    nav: number
    benchmark_nav: number
    drawdown: number
    long_count: number
    short_count: number
    gross_exposure: number
  }>
  latest_positions: Array<{
    symbol: string
    side: 'LONG' | 'SHORT'
    weight: number
    weight_pct: number
    score: number | null
    last_close: number | null
  }>
  latest_target_weights?: Record<string, number>
  cost_breakdown?: {
    total_fee_pct: number
    total_slippage_pct: number
    total_funding_pnl_pct: number
    slippage_bps: number
    enable_funding_rate: boolean
    funding_source: string
  }
  factor_diagnostics: Array<{
    name: string
    param: number | string
    category: string
    is_cross: boolean
    needs_btc: boolean
    valid_ratio_pct: number
    role: 'factor' | 'pre_filter' | 'post_filter'
    is_sort_asc?: boolean
    weight?: number
    expr?: string
  }>
  data_audit: {
    market_type: string
    interval: string
    sources: string[]
    requested_start: string
    requested_end: string
    actual_start: string | null
    actual_end: string | null
    total_bars: number
    symbols_requested: number
    symbols_loaded: number
    btc_aligned: boolean
    no_lookahead_bfill: boolean
    survivorship_audit?: {
      includes_delisted: boolean
      offline_data_dir: string
      note: string
    }
    coverage_by_symbol: Record<string, number>
    warnings: string[]
  }
}

export interface CryptoTickerItem {
  symbol: string
  raw_symbol: string
  last_price: number
  price_change_pct: number
  high_24h: number
  low_24h: number
  quote_volume_24h: number
}

export interface CryptoPaperPosition {
  symbol: string
  market_type: 'swap' | 'spot'
  side: 'LONG' | 'SHORT'
  qty: number
  signed_qty: number
  avg_entry: number
  mark_price: number
  notional_usdt: number
  margin_usdt: number
  leverage: number
  unrealized_pnl_usdt: number
  unrealized_pnl_pct: number
  updated_at: string
}

export interface CryptoPaperTrade {
  id: string
  time: string
  symbol: string
  market_type: string
  side: 'BUY' | 'SELL'
  qty: number
  price: number
  notional_usdt: number
  fee_usdt: number
  realized_pnl_usdt: number
  note: string
}

export interface CryptoPaperSummary {
  account_id?: string
  initial_usdt: number
  cash_usdt: number
  equity_usdt: number
  available_margin_usdt: number
  used_margin_usdt: number
  unrealized_pnl_usdt: number
  realized_pnl_usdt: number
  total_fees_usdt: number
  total_return_pct: number
  long_notional_usdt: number
  short_notional_usdt: number
  gross_exposure_usdt: number
  net_exposure_usdt: number
  leverage_ratio: number
  positions: CryptoPaperPosition[]
  trades: CryptoPaperTrade[]
  updated_at: string
}

export interface CryptoPaperAccountOverview {
  account_id: string
  name: string
  preset_id: string
  scheduler_preset_id?: string
  preset_mismatch?: boolean
  expected_preset_id?: string | null
  ledger_strategy_mismatch?: boolean
  ledger_mismatch_presets?: string[]
  interval: '1h' | '4h' | '1d'
  leverage: number
  initial_usdt: number
  created_at?: string
  equity_usdt: number
  cash_usdt: number
  unrealized_pnl_usdt: number
  realized_pnl_usdt: number
  total_fees_usdt: number
  total_return_pct: number
  positions_count: number
  trades_count: number
  available_margin_usdt?: number
  used_margin_usdt?: number
  long_notional_usdt?: number
  short_notional_usdt?: number
  leverage_ratio?: number
  net_exposure_usdt: number
  gross_exposure_usdt: number
  positions: CryptoPaperPosition[]
  trades: CryptoPaperTrade[]
  updated_at: string
  running: boolean
  mode: string
  schedule_mode?: string
  next_run_at?: string | null
  last_run_at: string | null
  last_status: string
  last_message: string
  last_signal_audit?: CryptoSignalAudit | null
}

export interface CryptoSignalAudit {
  latest_bar_time: string
  interval: string
  market_type: string
  sources: string[]
  universe_count: number
  pre_filter_passed_count: number
  post_filter_passed_count: number
  post_filter_passed: boolean
  selected_count: number
  selected_symbols: string[]
  kline_continuity?: {
    interval: string
    checked_symbols: number
    clean_symbols: number
    clean_ratio_pct: number
    gapped_count?: number
    stale_count?: number
    total_missing_bars: number
    status: 'ok' | 'warn' | 'degraded'
  }
  hold_period_bars?: number
  offset_count?: number
  leverage?: number
  is_flat_cash: boolean
}

export interface CryptoPaperAccountsResponse {
  accounts: CryptoPaperAccountOverview[]
  totals: {
    account_count: number
    running_count: number
    initial_usdt: number
    equity_usdt: number
    cash_usdt: number
    unrealized_pnl_usdt: number
    realized_pnl_usdt: number
    total_fees_usdt: number
    total_return_pct: number
    positions_count: number
    trades_count: number
  }
}

export interface CryptoLiveStatus {
  configured: boolean
  credential_source: string
  api_key_masked: string
  spot_base_url: string
  fapi_base_url: string
  http_proxy: string
  supported_markets: string[]
}

export interface CryptoConnectivityResult {
  configured: boolean
  public_vision_spot: { ok: boolean; detail: string }
  spot_endpoint: { ok: boolean; detail: string }
  fapi_endpoint: { ok: boolean; detail: string }
  auth_spot: { ok: boolean; detail: string }
  auth_fapi: { ok: boolean; detail: string }
}

export interface LiveBinanceAccount {
  configured: boolean
  spot_balances: Array<{ asset: string; free: number; locked: number; total: number }>
  futures_summary: {
    total_wallet_balance: number
    total_margin_balance: number
    available_balance: number
    total_unrealized_profit: number
    total_maint_margin: number
    can_trade: boolean
  } | null
  futures_positions: Array<{
    symbol: string
    raw_symbol: string
    side: 'LONG' | 'SHORT'
    qty: number
    signed_qty: number
    entry_price: number
    mark_price: number
    notional_usdt: number
    unrealized_pnl: number
    liquidation_price: number
    leverage: number
  }>
  errors: string[]
}

export interface BridgeAuditResult {
  ready_for_live: boolean
  ready_for_paper: boolean
  blockers: number
  warnings: number
  checks: Array<{ item: string; status: 'PASS' | 'WARN' | 'FAIL'; detail: string }>
}

export interface LiveReconcileDiffResult {
  configured: boolean
  equity_usdt: number
  diffs: Array<{
    symbol: string
    current_notional_usdt: number
    target_weight_pct: number
    target_notional_usdt: number
    delta_usdt: number
    suggested_action: string
  }>
  errors: string[]
}

export interface CryptoPortfolioResult {
  allocation_mode: string
  preset_ids: string[]
  metrics: {
    total_return_pct: number
    annual_return_pct: number
    max_drawdown_pct: number
    sharpe: number
    calmar: number
    final_equity: number
    benchmark_return_pct: number
  }
  equity_curve: Array<{
    date: string
    nav: number
    benchmark_nav: number
    drawdown: number
    active_strategies: number
  }>
  sub_strategies: Array<{
    preset_id: string
    name: string
    configured_weight: number
    latest_active_weight: number
    total_return_pct: number
    max_drawdown_pct: number
    sharpe: number
  }>
  correlation_matrix: Record<string, Record<string, number>>
  combined_target_weights: Record<string, number>
}

export interface CryptoSchedulerStatus {
  account_id?: string
  enabled: boolean
  worker_alive: boolean
  mode: 'paper' | 'dry_run' | 'live'
  preset_id: string
  interval?: '1h' | '4h' | '1d'
  interval_hours: number
  leverage: number
  allow_live_orders: boolean
  schedule_mode?: string
  next_run_at?: string | null
  last_run_at: string | null
  last_status: string
  last_message: string
  last_signal_audit?: CryptoSignalAudit | null
  logs: Array<{
    time: string
    account_id?: string
    preset_id: string
    interval?: string
    mode: string
    status: string
    target_count: number
    executed_orders: number
    detail: string
  }>
}

export interface CryptoEnvDiagnostics {
  runtime: string
  pyodide_used: boolean
  python_version: string
  platform: string
  registered_factors: number
  frameworks_intact: boolean
  frameworks: Array<{ name: string; present: boolean }>
  cache_writable: boolean
  api_configured: boolean
  http_proxy: string
  spot_base_url: string
  fapi_base_url: string
  local_launch_hint: string
  launcher_scripts_present: boolean
}

export interface NativePathCheckResult {
  exists: boolean
  path: string
  expected_matched?: string[]
  ready?: boolean
  sample_total_mb?: number
  files: Array<{ name: string; is_dir: boolean; size_mb: number }>
  summary: string
}

export interface NativeFactorAudit {
  all_present: boolean
  missing_items: string[]
  coin_factors: string[]
  position_factors: string[]
  position_strategies: string[]
  timing_signals?: string[]
  total_available_factors?: number
  total_available_sections?: number
}

export interface NativeBmacStatus {
  framework_present: boolean
  running: boolean
  pid: number | null
  exit_code: number | null
  storage_path: string
  storage_ready: boolean
  storage_summary: string
  kline_count_1h: number
  proxy: string
  enabled_hour_offsets: string[]
  funding_rate: boolean
  use_api_kline: boolean
  started_at: string | null
  logs_tail: string
}

export interface NativeTradingStatus {
  framework_present: boolean
  running: boolean
  pid: number | null
  exit_code: number | null
  realtime_data_path: string
  is_simulate: 'debug' | 'simulate' | 'none'
  exchange_name: string
  preset_id: string
  hold_period: string
  leverage: number
  position_strategy?: 'FixedRatioStrategy' | 'RotationStrategy' | string
  rotation_factor?: string
  rotation_param?: number
  factor_audit?: NativeFactorAudit | null
  started_at: string | null
  logs_tail: string
}

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`
    try {
      const body = await resp.json()
      if (body?.detail) detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    } catch {
      // ignore parse failure
    }
    throw new Error(detail)
  }
  return resp.json() as Promise<T>
}

export interface CryptoFeedHealthItem {
  id: string
  name: string
  role: string
  status: 'ok' | 'degraded' | 'offline' | 'idle'
  cache_age_minutes: number | null
  records: number
  latency_ms: number | null
  detail: string
}

export interface CryptoFeedHealthResponse {
  checked_at: string
  active_probe: boolean
  healthy_count: number
  total_count: number
  proxy?: {
    detected: boolean
    source: string
    proxy_url: string | null
    localhost_bypassed: boolean
  }
  feeds: CryptoFeedHealthItem[]
}

export interface CryptoMarketRegimeResponse {
  version: string
  status: 'ready' | 'insufficient'
  state: 'trend' | 'range' | 'transition' | 'volatile'
  direction: 'long' | 'short' | 'neutral'
  adx: number | null
  plus_di: number | null
  minus_di: number | null
  atr_pct: number | null
  volatility_percentile: number | null
  suggested_leverage_scale: number
  samples: number
  as_of: string
  summary: string
  symbol: string
  interval: string
  sources?: string[]
}

export interface CryptoScorecardHorizonStat {
  settled_count: number
  win_rate_pct: number | null
  avg_return_pct: number | null
  avg_alpha_pct: number | null
}

export interface CryptoScorecardObservation {
  id: string
  account_id: string
  preset_id: string
  interval: string
  recorded_at: string
  weights: Record<string, number>
  settlements: Record<
    string,
    {
      settled_at: string
      portfolio_return_pct: number
      levered_return_pct: number
      btc_return_pct: number
      alpha_pct: number
      hit: boolean
      priced_symbols: number
    }
  >
}

export interface CryptoSignalScorecardResponse {
  account_id: string
  total_observations: number
  horizons: Record<string, CryptoScorecardHorizonStat>
  observations: CryptoScorecardObservation[]
  evaluated_at: string
}

export interface CryptoEquityPerpCatalogResponse {
  total_tradfi_perps: number
  total_excluded_from_crypto: number
  categories: Record<string, { count: number; bases: string[]; symbols: string[] }>
}

export interface CryptoPositionReviewResponse {
  account_id: string
  symbol: string
  interval: string
  market_type: string
  source: string
  bars: Array<{ time: string; open: number; high: number; low: number; close: number; volume: number }>
  position: CryptoPaperPosition | null
  trades: CryptoPaperTrade[]
}

export const binanceCryptoApi = {
  getFactors: () =>
    fetchJson<{ total: number; by_category: Record<string, number>; factors: CryptoFactorMeta[] }>(
      '/api/binance/crypto/factors',
    ),
  getPresets: () =>
    fetchJson<{ total: number; presets: CryptoPreset[] }>('/api/binance/crypto/presets'),
  getUniverse: () =>
    fetchJson<{ symbols: string[]; intervals: string[]; markets: Array<{ id: string; label: string }> }>(
      '/api/binance/crypto/universe',
    ),
  getDynamicUniverse: (topN = 40) =>
    fetchJson<{ symbols: string[]; count: number; source: string }>(
      `/api/binance/crypto/universe/dynamic?top_n=${topN}`,
    ),
  getTickers: (marketType: 'swap' | 'spot' = 'swap') =>
    fetchJson<{ tickers: CryptoTickerItem[]; source: string; warnings: string[] }>(
      `/api/binance/crypto/tickers?market_type=${encodeURIComponent(marketType)}`,
    ),
  runBacktest: (payload: CryptoBacktestRequest) =>
    fetchJson<CryptoBacktestResult>('/api/binance/crypto/backtest', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  listPaperAccounts: () => fetchJson<CryptoPaperAccountsResponse>('/api/binance/crypto/paper/accounts'),
  createPaperAccount: (payload: {
    preset_id: string
    name?: string
    interval?: '1h' | '4h' | '1d'
    leverage?: number
    initial_usdt?: number
    account_id?: string
  }) =>
    fetchJson<{ account: CryptoPaperAccountOverview; summary: CryptoPaperSummary }>(
      '/api/binance/crypto/paper/accounts',
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    ),
  deletePaperAccount: (accountId: string) =>
    fetchJson<{ deleted: string }>(`/api/binance/crypto/paper/accounts/${encodeURIComponent(accountId)}`, {
      method: 'DELETE',
    }),
  getPaperSummary: (accountId = 'default') =>
    fetchJson<CryptoPaperSummary>(
      `/api/binance/crypto/paper/summary?account_id=${encodeURIComponent(accountId)}`,
    ),
  placePaperOrder: (payload: {
    account_id?: string
    symbol: string
    market_type: 'swap' | 'spot'
    side: 'BUY' | 'SELL'
    notional_usdt?: number
    qty?: number
    leverage?: number
    reduce_only?: boolean
    note?: string
  }) =>
    fetchJson<{ trade: CryptoPaperTrade; summary: CryptoPaperSummary }>('/api/binance/crypto/paper/order', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  rebalancePaper: (payload: {
    account_id?: string
    target_weights: Record<string, number>
    market_type: 'swap' | 'spot'
    leverage?: number
    source_strategy?: string
  }) =>
    fetchJson<{
      executed_count: number
      executed_trades: CryptoPaperTrade[]
      skipped_symbols: string[]
      summary: CryptoPaperSummary
    }>('/api/binance/crypto/paper/rebalance', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  resetPaper: (initialUsdt = 10000, accountId = 'default') =>
    fetchJson<CryptoPaperSummary>('/api/binance/crypto/paper/reset', {
      method: 'POST',
      body: JSON.stringify({ initial_usdt: initialUsdt, account_id: accountId }),
    }),
  getLiveStatus: () => fetchJson<CryptoLiveStatus>('/api/binance/crypto/live/status'),
  saveLiveConfig: (payload: {
    api_key?: string
    api_secret?: string
    spot_base_url?: string
    fapi_base_url?: string
    http_proxy?: string
    clear_keys?: boolean
  }) =>
    fetchJson<CryptoLiveStatus>('/api/binance/crypto/live/config', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  testLiveConnectivity: () =>
    fetchJson<CryptoConnectivityResult>('/api/binance/crypto/live/test', { method: 'POST' }),
  getLiveAccount: () => fetchJson<LiveBinanceAccount>('/api/binance/crypto/live/account'),
  placeLiveOrder: (payload: {
    symbol: string
    market_type: 'swap' | 'spot'
    side: 'BUY' | 'SELL'
    order_type?: 'MARKET' | 'LIMIT'
    quantity?: number
    quote_order_qty?: number
    price?: number
    leverage?: number
    reduce_only?: boolean
    dry_run?: boolean
  }) =>
    fetchJson<Record<string, unknown>>('/api/binance/crypto/live/order', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  auditBridge: (payload: {
    strategy_name: string
    market_type: string
    interval: string
    direction: string
    leverage: number
    select_coin_num: number
    hold_period_bars: number
    offset_count: number
    factor_list: CryptoFactorItem[]
    filter_list: CryptoFilterItem[]
    filter_list_post: CryptoFilterItem[]
  }) =>
    fetchJson<BridgeAuditResult>('/api/binance/crypto/bridge/audit', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  exportQuantclassConfig: (payload: {
    strategy_name: string
    market_type: string
    interval: string
    direction: string
    leverage: number
    select_coin_num: number
    hold_period_bars: number
    offset_count: number
    factor_list: CryptoFactorItem[]
    filter_list: CryptoFilterItem[]
    filter_list_post: CryptoFilterItem[]
  }) =>
    fetchJson<{ filename: string; code: string }>('/api/binance/crypto/bridge/export-config', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  reconcileLiveDiff: (targetWeights: Record<string, number>) =>
    fetchJson<LiveReconcileDiffResult>('/api/binance/crypto/bridge/reconcile-diff', {
      method: 'POST',
      body: JSON.stringify({ target_weights: targetWeights }),
    }),
  runPortfolioBacktest: (payload: {
    preset_ids: string[]
    allocation_mode: 'fixed_ratio' | 'rotation' | 'shared_margin'
    weights?: number[]
    top_k?: number
    rotation_lookback_bars?: number
    equity_ma_window?: number
    interval?: '1d' | '4h' | '1h'
    start_date?: string
    end_date?: string
    initial_capital?: number
    slippage_bps?: number
    enable_funding_rate?: boolean
    max_gross_leverage?: number
  }) =>
    fetchJson<CryptoPortfolioResult>('/api/binance/crypto/portfolio/backtest', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  exportPortfolioV241: (payload: {
    preset_ids: string[]
    allocation_mode?: 'fixed_ratio' | 'rotation' | 'shared_margin'
    leverage?: number
    hold_period?: string
    combo_name?: string
    max_gross_leverage?: number
  }) =>
    fetchJson<{ filename: string; combo_name: string; preset_ids: string[]; allocation_mode: string; cap_ratios: number[]; code: string }>(
      '/api/binance/crypto/portfolio/export-v241',
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    ),
  getSchedulerStatus: (accountId = 'default') =>
    fetchJson<CryptoSchedulerStatus>(
      `/api/binance/crypto/scheduler/status?account_id=${encodeURIComponent(accountId)}`,
    ),
  updateSchedulerConfig: (payload: {
    account_id?: string
    enabled?: boolean
    mode?: 'paper' | 'dry_run' | 'live'
    preset_id?: string
    interval?: '1h' | '4h' | '1d'
    interval_hours?: number
    leverage?: number
    allow_live_orders?: boolean
  }) =>
    fetchJson<CryptoSchedulerStatus>('/api/binance/crypto/scheduler/config', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  runSchedulerNow: (payload?: {
    account_id?: string
    preset_id?: string
    mode?: 'paper' | 'dry_run' | 'live'
    interval?: '1h' | '4h' | '1d'
    leverage?: number
  }) =>
    fetchJson<{ log: CryptoSchedulerStatus['logs'][number]; status: CryptoSchedulerStatus }>(
      '/api/binance/crypto/scheduler/run-now',
      {
        method: 'POST',
        body: JSON.stringify(payload || {}),
      },
    ),
  getEnvDiagnostics: () => fetchJson<CryptoEnvDiagnostics>('/api/binance/crypto/env/diagnostics'),
  checkNativePath: (path: string, kind: 'trading' = 'trading') =>
    fetchJson<NativePathCheckResult>('/api/binance/crypto/native/check-path', {
      method: 'POST',
      body: JSON.stringify({ path, kind }),
    }),
  getNativeTradingStatus: () =>
    fetchJson<NativeTradingStatus>('/api/binance/crypto/native/trading/status'),
  startNativeTrading: (payload: {
    realtime_data_path: string
    is_simulate: 'debug' | 'simulate' | 'none'
    exchange_name?: string
    preset_id: string
    preset_ids?: string[]
    cap_ratios?: number[]
    hold_period: string
    leverage: number
    confirm_real_trading?: boolean
    position_strategy?: 'FixedRatioStrategy' | 'RotationStrategy'
    rotation_factor?: string
    rotation_param?: number
    hour_offset?: string
    account_type?: '普通账户' | '统一账户'
    has_spot?: boolean
    is_pure_long?: boolean
    proxy?: string
    re_timing?: { name: string; params?: unknown[] }
    enable_regime_guard?: boolean
    custom_accounts_dir?: string
    min_kline_num?: number
    get_kline_num?: number
  }) =>
    fetchJson<NativeTradingStatus>('/api/binance/crypto/native/trading/start', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  stopNativeTrading: () =>
    fetchJson<NativeTradingStatus>('/api/binance/crypto/native/trading/stop', { method: 'POST' }),
  getNativeTradingLedger: () =>
    fetchJson<{
      isolated_data_dir_exists: boolean
      latest_equity: number | null
      total_orders: number
      equity_curves: Array<{ scope: string; name: string; latest_time: string; latest_equity: number | null; rows: number }>
      regime_guard: null | {
        updated_at: string
        recommended_leverage_scale: number
        reasons: string[]
      }
    }>('/api/binance/crypto/native/trading/ledger'),
  syncNativeRegimeGuard: () =>
    fetchJson<{
      updated_at: string
      recommended_leverage_scale: number
      reasons: string[]
    }>('/api/binance/crypto/native/trading/regime-guard/sync', { method: 'POST' }),
  getNativeBmacStatus: () =>
    fetchJson<NativeBmacStatus>('/api/binance/crypto/native/bmac/status'),
  startNativeBmac: (payload: {
    storage_path?: string
    kline_count_1h?: number
    proxy?: string
    enabled_hour_offsets?: string[]
    funding_rate?: boolean
  }) =>
    fetchJson<NativeBmacStatus>('/api/binance/crypto/native/bmac/start', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  closeAllPaperPositions: (accountId: string = 'default') =>
    fetchJson<{
      ok: boolean
      scope: string
      closed_accounts: Array<{ account_id: string; name: string; closed_orders: number }>
      total_closed_orders: number
      accounts_data: CryptoPaperAccountsResponse
    }>('/api/binance/crypto/paper/close-all', {
      method: 'POST',
      body: JSON.stringify({ account_id: accountId }),
    }),
  closeAllLivePositions: (payload?: { symbol?: string; dry_run?: boolean }) =>
    fetchJson<{
      ok: boolean
      dry_run: boolean
      closed_count: number
      results: Array<{ symbol: string; side: string; qty: number; result: unknown }>
      errors: string[]
    }>('/api/binance/crypto/live/close-all', {
      method: 'POST',
      body: JSON.stringify(payload || { dry_run: true }),
    }),
  stopNativeBmac: () =>
    fetchJson<NativeBmacStatus>('/api/binance/crypto/native/bmac/stop', { method: 'POST' }),
  getEquityPerpCatalog: () =>
    fetchJson<CryptoEquityPerpCatalogResponse>('/api/binance/crypto/equity-perps/catalog'),
  getFeedsHealth: (probe: boolean = false) =>
    fetchJson<CryptoFeedHealthResponse>(`/api/binance/crypto/feeds/health?probe=${probe ? 'true' : 'false'}`),
  getSignalScorecard: (accountId?: string) =>
    fetchJson<CryptoSignalScorecardResponse>(
      accountId
        ? `/api/binance/crypto/paper/scorecard?account_id=${encodeURIComponent(accountId)}`
        : '/api/binance/crypto/paper/scorecard',
    ),
  getMarketRegime: (symbol: string = 'BTC-USDT', interval: string = '1h', marketType: string = 'swap') =>
    fetchJson<CryptoMarketRegimeResponse>(
      `/api/binance/crypto/market/regime?symbol=${encodeURIComponent(symbol)}&interval=${encodeURIComponent(interval)}&market_type=${encodeURIComponent(marketType)}`,
    ),
  getPositionReview: (accountId: string, symbol: string, interval: string = '1h', bars: number = 72) =>
    fetchJson<CryptoPositionReviewResponse>(
      `/api/binance/crypto/paper/position-review?account_id=${encodeURIComponent(accountId)}&symbol=${encodeURIComponent(symbol)}&interval=${encodeURIComponent(interval)}&bars=${bars}`,
    ),
  syncMonitorAlerts: () =>
    fetchJson<{ ok: boolean; emitted_count: number; events: Array<Record<string, unknown>> }>(
      '/api/binance/crypto/monitor/sync-alerts',
      { method: 'POST', body: JSON.stringify({}) },
    ),
}
