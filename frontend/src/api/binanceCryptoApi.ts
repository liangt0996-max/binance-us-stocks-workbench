/** Typed API client for Binance Cryptocurrency (Spot + USDT-M Futures) Quantclass Multi-Factor Engine. */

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
    coverage_by_symbol: Record<string, number>
    warnings: string[]
  }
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
  runBacktest: (payload: CryptoBacktestRequest) =>
    fetchJson<CryptoBacktestResult>('/api/binance/crypto/backtest', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
}
