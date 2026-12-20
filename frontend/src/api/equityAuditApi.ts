/** Typed API client for the zero-intrusion Equity Audit bypass service (/api/equity-audit). */

export type VetoDecision = 'PASS' | 'DOWNGRADE' | 'PAUSE'

export interface SecFilingAlert {
  ticker: string
  cik: number
  form: string
  accession_number: string
  acceptance_datetime: string
  primary_document: string
  items: string[]
  severity: 'GREEN' | 'YELLOW' | 'RED'
  reason: string
  source_url: string
}

export interface OndoLiquidityVerdict {
  ticker: string
  contract_address: string
  notional_usdt: number
  roundtrip_cost_bps: number | null
  status: 'PASS' | 'WARN' | 'DEFER'
  venues: string[]
  quoted_at: string
  reason: string
}

export interface VetoItem {
  ticker: string
  decision: VetoDecision
  weight_multiplier: number
  as_of: string
  sec_severity: 'GREEN' | 'YELLOW' | 'RED'
  reasons: string[]
  sec_alerts: SecFilingAlert[]
  receipt_count: number
  liquidity: OndoLiquidityVerdict | null
}

export interface VetoCheckResponse {
  count: number
  summary: Record<VetoDecision, number>
  items: VetoItem[]
}

export interface AuditHealthResponse {
  status: string
  sec: {
    watermarks: number
    filings: number
    registry_tickers: number
  }
  receipts_count: number
}

export interface VetoCheckRequest {
  tickers: string[]
  as_of?: string
  lookback_days?: number
  offline_only?: boolean
  check_ondo_liquidity?: boolean
  notional_usdt?: number
  cik_overrides?: Record<string, number>
}

async function reqJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
    ...init,
  })
  if (!res.ok) {
    const text = await res.text().catch(() => '')
    throw new Error(`HTTP ${res.status}: ${text || res.statusText}`)
  }
  return res.json() as Promise<T>
}

export function getEquityAuditHealth(): Promise<AuditHealthResponse> {
  return reqJson<AuditHealthResponse>('/api/equity-audit/health')
}

export function runEquityVetoCheck(body: VetoCheckRequest): Promise<VetoCheckResponse> {
  return reqJson<VetoCheckResponse>('/api/equity-audit/veto-check', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}


export interface AutoSelectRequest {
  top_n?: number
  kind_filter?: 'ALL' | '股票' | '基金'
  cash_reserve_pct?: number
  max_single_weight_pct?: number
  min_price?: number
  run_sec_scan?: boolean
  check_ondo_liquidity?: boolean
  notional_usdt?: number
  as_of_day?: string
}

export interface SelectedStockItem {
  rank: number
  ticker: string
  name: string
  kind: string
  benchmark: string
  close: number
  as_of_day: string
  excess_20d_pct: number
  excess_60d_pct: number
  ann_vol_pct: number
  score: number
  sec_decision: VetoDecision
  sec_severity: 'GREEN' | 'YELLOW' | 'RED'
  weight_multiplier: number
  target_weight_pct: number
  reasons: string[]
}

export interface AutoSelectResponse {
  as_of_day: string
  universe_total: number
  scanned_count: number
  qualified_count: number
  selected_count: number
  vetoed_count: number
  total_equity_weight_pct: number
  cash_reserve_pct: number
  selected: SelectedStockItem[]
  vetoed: Array<{
    ticker: string
    name: string
    score: number
    decision: string
    reasons: string[]
  }>
  paper_targets: Array<{ symbol: string; weight_pct: number }>
}

export function runAutoStockSelect(body: AutoSelectRequest): Promise<AutoSelectResponse> {
  return reqJson<AutoSelectResponse>('/api/equity-audit/auto-select', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function syncAutoSelectToPaper(
  body: AutoSelectRequest & { reason?: string },
): Promise<{ selection: AutoSelectResponse; rebalance: { fills_count?: number; [k: string]: unknown } }> {
  return reqJson('/api/equity-audit/auto-select/sync-paper', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}
