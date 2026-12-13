/**
 * 美股财务概况与多标的估值对比页 (US Financials Workbench) — 免费 yfinance 数据源直连。
 *
 * 替代原 TickFlow 付费财务锁定页，支持：
 * - 任意美股代码实时查询核心估值指标 (市值 / TTM PE / Forward PE / PB / ROE / 毛利率 / 营收增速 / 净利率)
 * - 最近 4 个季度三表切换 (利润表 / 资产负债表 / 现金流量表)
 * - 最多 4 只美股同屏横向基本面对比
 */
import { useState, type FormEvent } from 'react'
import { useQueries, useQuery } from '@tanstack/react-query'
import {
  Search, RefreshCw, Plus, X, BarChart2, FileText, Scale, Banknote, GitCompare,
} from 'lucide-react'
import { PageHeader } from '@/components/PageHeader'
import { binanceApi } from '@/lib/binanceApi'
import { cn } from '@/lib/cn'

const POPULAR_US_TICKERS = [
  'NVDA', 'AAPL', 'MSFT', 'TSLA', 'AMZN', 'META',
  'GOOGL', 'AMD', 'AVGO', 'PLTR', 'COIN', 'NFLX',
]

function fmtUsd(v: unknown): string {
  if (typeof v !== 'number' || Number.isNaN(v)) return '--'
  const abs = Math.abs(v)
  const sign = v < 0 ? '-' : ''
  if (abs >= 1e12) return `${sign}$${(abs / 1e12).toFixed(2)}T`
  if (abs >= 1e9) return `${sign}$${(abs / 1e9).toFixed(2)}B`
  if (abs >= 1e6) return `${sign}$${(abs / 1e6).toFixed(2)}M`
  if (abs >= 1e3) return `${sign}$${(abs / 1e3).toFixed(1)}K`
  return `${sign}$${abs.toFixed(2)}`
}

function fmtRatio(v: number | null | undefined, digits = 2): string {
  if (v == null || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

function fmtPct(v: number | null | undefined): string {
  if (v == null || Number.isNaN(v)) return '--'
  return `${(v * 100).toFixed(2)}%`
}

type StatementTab = 'income' | 'balance' | 'cashflow'

function StatementTable({ rows }: { rows: Array<Record<string, unknown>> }) {
  if (!rows || rows.length === 0) {
    return (
      <div className="py-8 text-center text-xs text-muted">
        该标的暂无此维度季度报表数据。
      </div>
    )
  }

  // 提取所有非 period 的财务科目键（过滤全空列）
  const metricKeys = Array.from(
    new Set(rows.flatMap(r => Object.keys(r).filter(k => k !== 'period'))),
  ).filter(k => rows.some(r => typeof r[k] === 'number' && !Number.isNaN(r[k] as number)))

  if (metricKeys.length === 0) {
    return (
      <div className="py-8 text-center text-xs text-muted">
        暂无可展示的数值科目。
      </div>
    )
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-xs">
        <thead className="border-b border-border bg-elevated/60 text-[11px] text-muted">
          <tr>
            <th className="px-3 py-2 font-medium">财务科目</th>
            {rows.map((r, idx) => (
              <th key={String(r.period ?? idx)} className="px-3 py-2 text-right font-mono font-medium">
                {String(r.period ?? `Q${idx + 1}`)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-border/50">
          {metricKeys.slice(0, 18).map(key => (
            <tr key={key} className="hover:bg-elevated/40">
              <td className="px-3 py-2 font-medium text-secondary">{key}</td>
              {rows.map((r, idx) => (
                <td key={String(r.period ?? idx)} className="px-3 py-2 text-right font-mono text-foreground">
                  {fmtUsd(r[key])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function Financials() {
  const [symbol, setSymbol] = useState<string>('NVDA')
  const [input, setInput] = useState<string>('NVDA')
  const [stmtTab, setStmtTab] = useState<StatementTab>('income')
  const [compareList, setCompareList] = useState<string[]>(['NVDA', 'AAPL', 'MSFT'])

  const mainQuery = useQuery({
    queryKey: ['binance', 'financials', symbol],
    queryFn: () => binanceApi.getFinancials(symbol),
    staleTime: 10 * 60_000,
    enabled: Boolean(symbol),
  })

  const compareQueries = useQueries({
    queries: compareList.map(sym => ({
      queryKey: ['binance', 'financials', sym],
      queryFn: () => binanceApi.getFinancials(sym),
      staleTime: 10 * 60_000,
    })),
  })

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault()
    const clean = input.trim().toUpperCase().replace(/[^A-Z0-9.-]/g, '')
    if (!clean) return
    setSymbol(clean)
    setInput(clean)
  }

  const toggleCompare = (sym: string) => {
    setCompareList(prev => {
      if (prev.includes(sym)) return prev.filter(s => s !== sym)
      if (prev.length >= 4) return [...prev.slice(1), sym]
      return [...prev, sym]
    })
  }

  const data = mainQuery.data
  const m = data?.metrics ?? {}

  const activeRows =
    stmtTab === 'income'
      ? data?.quarterly_income ?? []
      : stmtTab === 'balance'
        ? data?.quarterly_balance_sheet ?? []
        : data?.quarterly_cashflow ?? []

  return (
    <div className="min-h-full bg-base pb-12">
      <PageHeader
        title="美股财务概况与估值对比"
        subtitle="免费直连 yfinance 季报三表与核心估值因子 · 支持多标的横向对比"
        right={
          <button
            type="button"
            onClick={() => mainQuery.refetch()}
            disabled={mainQuery.isFetching}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-1.5 text-xs font-medium text-foreground hover:bg-elevated disabled:opacity-50"
          >
            <RefreshCw className={cn('h-3.5 w-3.5', mainQuery.isFetching && 'animate-spin')} />
            刷新财报
          </button>
        }
      />

      <div className="mx-auto max-w-[1440px] space-y-5 px-6 pt-4">
        {/* 搜索栏 + 热门美股快捷标签 */}
        <div className="rounded-xl border border-border bg-surface p-4">
          <div className="flex flex-wrap items-center gap-3">
            <form onSubmit={handleSubmit} className="flex items-center gap-2">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted" />
                <input
                  type="text"
                  value={input}
                  onChange={e => setInput(e.target.value.toUpperCase())}
                  placeholder="输入美股代码，如 NVDA / AAPL"
                  className="w-56 rounded-lg border border-border bg-base py-1.5 pl-8 pr-3 font-mono text-xs text-foreground placeholder:text-muted focus:border-accent focus:outline-none"
                />
              </div>
              <button
                type="submit"
                className="rounded-lg bg-accent px-3.5 py-1.5 text-xs font-medium text-white hover:bg-accent/90"
              >
                查询财报
              </button>
            </form>

            <button
              type="button"
              onClick={() => toggleCompare(symbol)}
              className={cn(
                'inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition-colors',
                compareList.includes(symbol)
                  ? 'border-accent/40 bg-accent/10 text-accent'
                  : 'border-border bg-base text-secondary hover:text-foreground',
              )}
            >
              {compareList.includes(symbol) ? <X className="h-3.5 w-3.5" /> : <Plus className="h-3.5 w-3.5" />}
              {compareList.includes(symbol) ? `已加入对比 (${symbol})` : `加入横向对比 (${symbol})`}
            </button>
          </div>

          <div className="mt-3 flex flex-wrap items-center gap-1.5">
            <span className="mr-1 text-[11px] text-muted">热门美股:</span>
            {POPULAR_US_TICKERS.map(t => (
              <button
                key={t}
                type="button"
                onClick={() => {
                  setSymbol(t)
                  setInput(t)
                }}
                className={cn(
                  'rounded-md border px-2 py-0.5 font-mono text-[11px] font-medium transition-colors',
                  symbol === t
                    ? 'border-accent bg-accent text-white'
                    : 'border-border bg-base text-secondary hover:border-accent/40 hover:text-foreground',
                )}
              >
                {t}
              </button>
            ))}
          </div>
        </div>

        {/* 主标的基本面概览 + 季度三表 */}
        <div className="rounded-xl border border-border bg-surface p-5">
          {mainQuery.isLoading ? (
            <div className="py-10 text-center text-sm text-muted">正在加载 {symbol} 估值与季度财务报表…</div>
          ) : mainQuery.isError || !data ? (
            <div className="py-10 text-center text-sm text-danger">
              加载 {symbol} 财务数据失败，请确认股票代码是否正确后重试。
            </div>
          ) : (
            <div className="space-y-5">
              <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-border pb-3">
                <div className="flex flex-wrap items-center gap-2.5">
                  <BarChart2 className="h-5 w-5 text-accent" />
                  <h2 className="font-mono text-lg font-bold text-foreground">{data.symbol}</h2>
                  <span className="text-sm text-secondary">{data.name}</span>
                  {data.sector && (
                    <span className="rounded-md bg-elevated px-2 py-0.5 text-[11px] text-muted">
                      {data.sector}{data.industry ? ` · ${data.industry}` : ''}
                    </span>
                  )}
                </div>
                <span className="text-[11px] text-muted">数据源: yfinance (免费 · 季报自动更新)</span>
              </div>

              {/* 核心估值与盈利能力 8 宫格 */}
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <div className="rounded-lg border border-border/60 bg-base p-3">
                  <div className="text-[11px] text-muted">总市值 (Market Cap)</div>
                  <div className="mt-1 font-mono text-base font-bold text-foreground">{fmtUsd(m.market_cap)}</div>
                </div>
                <div className="rounded-lg border border-border/60 bg-base p-3">
                  <div className="text-[11px] text-muted">市盈率 (TTM / Forward PE)</div>
                  <div className="mt-1 font-mono text-base font-bold text-foreground">
                    {fmtRatio(m.trailing_pe)} / {fmtRatio(m.forward_pe)}
                  </div>
                </div>
                <div className="rounded-lg border border-border/60 bg-base p-3">
                  <div className="text-[11px] text-muted">市净率 (P/B) / 股息率</div>
                  <div className="mt-1 font-mono text-base font-bold text-foreground">
                    {fmtRatio(m.price_to_book)} / {fmtPct(m.dividend_yield)}
                  </div>
                </div>
                <div className="rounded-lg border border-border/60 bg-base p-3">
                  <div className="text-[11px] text-muted">净资产收益率 (ROE)</div>
                  <div className="mt-1 font-mono text-base font-bold text-accent">{fmtPct(m.roe)}</div>
                </div>
                <div className="rounded-lg border border-border/60 bg-base p-3">
                  <div className="text-[11px] text-muted">毛利率 (Gross Margin)</div>
                  <div className="mt-1 font-mono text-base font-bold text-foreground">{fmtPct(m.gross_margin)}</div>
                </div>
                <div className="rounded-lg border border-border/60 bg-base p-3">
                  <div className="text-[11px] text-muted">营业利润率 (Op Margin)</div>
                  <div className="mt-1 font-mono text-base font-bold text-foreground">{fmtPct(m.operating_margin)}</div>
                </div>
                <div className="rounded-lg border border-border/60 bg-base p-3">
                  <div className="text-[11px] text-muted">营收同比增速 (Rev Growth)</div>
                  <div className={cn(
                    'mt-1 font-mono text-base font-bold',
                    (m.revenue_growth ?? 0) >= 0 ? 'text-bull' : 'text-bear',
                  )}>
                    {fmtPct(m.revenue_growth)}
                  </div>
                </div>
                <div className="rounded-lg border border-border/60 bg-base p-3">
                  <div className="text-[11px] text-muted">净利率 (Profit Margin)</div>
                  <div className="mt-1 font-mono text-base font-bold text-foreground">{fmtPct(m.profit_margin)}</div>
                </div>
              </div>

              {/* 三表切换 Tab */}
              <div>
                <div className="mb-3 flex items-center gap-1 border-b border-border pb-2">
                  {[
                    { key: 'income' as const, label: '季度利润表 (Income)', icon: FileText },
                    { key: 'balance' as const, label: '季度资产负债表 (Balance Sheet)', icon: Scale },
                    { key: 'cashflow' as const, label: '季度现金流量表 (Cash Flow)', icon: Banknote },
                  ].map(tab => {
                    const Icon = tab.icon
                    return (
                      <button
                        key={tab.key}
                        type="button"
                        onClick={() => setStmtTab(tab.key)}
                        className={cn(
                          'inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition-colors',
                          stmtTab === tab.key
                            ? 'bg-accent text-white'
                            : 'text-secondary hover:bg-elevated hover:text-foreground',
                        )}
                      >
                        <Icon className="h-3.5 w-3.5" />
                        {tab.label}
                      </button>
                    )
                  })}
                </div>
                <StatementTable rows={activeRows} />
              </div>
            </div>
          )}
        </div>

        {/* 多标的横向基本面对比面板 */}
        {compareList.length > 0 && (
          <div className="rounded-xl border border-border bg-surface p-5">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <GitCompare className="h-4 w-4 text-accent" />
                <h2 className="text-sm font-semibold text-foreground">多标的横向估值与盈利对比（最多 4 只）</h2>
              </div>
              <div className="flex items-center gap-1.5">
                {compareList.map(sym => (
                  <span
                    key={sym}
                    className="inline-flex items-center gap-1 rounded-md border border-border bg-base px-2 py-0.5 font-mono text-[11px] text-foreground"
                  >
                    {sym}
                    <button
                      type="button"
                      onClick={() => toggleCompare(sym)}
                      className="text-muted hover:text-danger"
                      aria-label={`移除 ${sym}`}
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </span>
                ))}
              </div>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-border bg-elevated/60 text-[11px] text-muted">
                  <tr>
                    <th className="px-3 py-2 font-medium">标的</th>
                    <th className="px-3 py-2 text-right font-medium">总市值</th>
                    <th className="px-3 py-2 text-right font-medium">TTM PE</th>
                    <th className="px-3 py-2 text-right font-medium">Forward PE</th>
                    <th className="px-3 py-2 text-right font-medium">ROE</th>
                    <th className="px-3 py-2 text-right font-medium">毛利率</th>
                    <th className="px-3 py-2 text-right font-medium">营收增速</th>
                    <th className="px-3 py-2 text-right font-medium">净利率</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/50 font-mono">
                  {compareList.map((sym, idx) => {
                    const q = compareQueries[idx]
                    const d = q?.data
                    const dm = d?.metrics ?? {}
                    return (
                      <tr
                        key={sym}
                        onClick={() => {
                          setSymbol(sym)
                          setInput(sym)
                        }}
                        className="cursor-pointer hover:bg-elevated/40"
                      >
                        <td className="px-3 py-2 font-semibold text-foreground">
                          {sym}
                          {d?.sector && <span className="ml-2 font-sans text-[10px] font-normal text-muted">{d.sector}</span>}
                        </td>
                        <td className="px-3 py-2 text-right">{q?.isLoading ? '…' : fmtUsd(dm.market_cap)}</td>
                        <td className="px-3 py-2 text-right">{q?.isLoading ? '…' : fmtRatio(dm.trailing_pe)}</td>
                        <td className="px-3 py-2 text-right">{q?.isLoading ? '…' : fmtRatio(dm.forward_pe)}</td>
                        <td className="px-3 py-2 text-right text-accent">{q?.isLoading ? '…' : fmtPct(dm.roe)}</td>
                        <td className="px-3 py-2 text-right">{q?.isLoading ? '…' : fmtPct(dm.gross_margin)}</td>
                        <td className={cn(
                          'px-3 py-2 text-right',
                          (dm.revenue_growth ?? 0) >= 0 ? 'text-bull' : 'text-bear',
                        )}>
                          {q?.isLoading ? '…' : fmtPct(dm.revenue_growth)}
                        </td>
                        <td className="px-3 py-2 text-right">{q?.isLoading ? '…' : fmtPct(dm.profit_margin)}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
