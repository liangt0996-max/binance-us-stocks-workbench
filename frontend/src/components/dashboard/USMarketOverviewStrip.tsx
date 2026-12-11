import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Activity, ArrowRight, ArrowUpDown, TrendingUp } from 'lucide-react'
import { binanceApi } from '@/lib/binanceApi'
import { toggleColorScheme, useColorScheme } from '@/lib/colorScheme'
import { cn } from '@/lib/cn'

interface USIndexQuote {
  symbol: string
  name: string
  last_price: number | null
  change_pct: number | null
  bid_price?: number | null
  ask_price?: number | null
}

async function fetchUSIndices(): Promise<{ indices: USIndexQuote[] }> {
  const res = await fetch('/api/binance/market/indices', { credentials: 'include' })
  if (!res.ok) throw new Error(`HTTP ${res.status}`)
  return res.json()
}

const HOT_TICKERS = ['NVDA', 'AAPL', 'TSLA', 'MSFT', 'META', 'AMZN', 'COIN', 'MSTR'] as const

export function USMarketOverviewStrip() {
  const colorScheme = useColorScheme()
  const statusQuery = useQuery({
    queryKey: ['binance', 'market', 'status'],
    queryFn: binanceApi.getMarketStatus,
    refetchInterval: 20_000,
  })
  const indicesQuery = useQuery({
    queryKey: ['binance', 'market', 'indices'],
    queryFn: fetchUSIndices,
    refetchInterval: 25_000,
  })

  const status = statusQuery.data
  const indices = indicesQuery.data?.indices ?? [
    { symbol: 'SPY', name: '标普500', last_price: null, change_pct: null },
    { symbol: 'QQQ', name: '纳指100', last_price: null, change_pct: null },
    { symbol: 'DIA', name: '道琼斯', last_price: null, change_pct: null },
    { symbol: 'IWM', name: '罗素2000', last_price: null, change_pct: null },
  ]

  return (
    <section className="mb-4 rounded-xl border border-border bg-surface p-4">
      {/* 顶部栏：OKX 极简高对比信息条 */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border pb-3">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2">
            <span className="inline-flex h-6 w-6 items-center justify-center rounded-md bg-foreground text-xs font-black text-base">
              US
            </span>
            <span className="text-sm font-semibold tracking-tight text-foreground">
              美股与币安实盘总览
            </span>
          </div>

          {status && (
            <div className="flex items-center gap-2 rounded-full border border-border bg-elevated px-3 py-1 text-[11px]">
              <Activity className="h-3 w-3 text-accent" />
              <span className="font-mono text-foreground">{status.eastern_time}</span>
              <span
                className={cn(
                  'rounded-full px-2 py-0.5 text-[10px] font-medium',
                  status.session === 'RTH'
                    ? 'bg-bull/15 text-bull'
                    : status.session === 'CLOSED'
                      ? 'bg-border text-muted'
                      : 'bg-warning/15 text-warning',
                )}
              >
                {status.session_label}
              </span>
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => toggleColorScheme()}
            className="inline-flex items-center gap-1.5 rounded-full border border-border bg-elevated px-3 py-1.5 text-xs text-secondary transition hover:border-foreground/30 hover:text-foreground"
            title="切换绿涨红跌 / 红涨绿跌"
          >
            <ArrowUpDown className="h-3.5 w-3.5" />
            <span>{colorScheme === 'us' ? '绿涨红跌' : '红涨绿跌'}</span>
          </button>

          <Link
            to="/trade"
            className="inline-flex items-center gap-1.5 rounded-full bg-foreground px-4 py-1.5 text-xs font-semibold text-base transition hover:opacity-85"
          >
            <TrendingUp className="h-3.5 w-3.5" />
            <span>进入币安美股 / 期权交易台</span>
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>
      </div>

      {/* 四大美股宽基 ETF 实时行情卡片 (OKX 网格风) */}
      <div className="mt-3 grid grid-cols-2 gap-2.5 lg:grid-cols-4">
        {indices.map(idx => {
          const pct = idx.change_pct
          const up = pct != null && pct >= 0
          return (
            <Link
              key={idx.symbol}
              to={`/indices?symbol=${encodeURIComponent(idx.symbol)}`}
              className="group flex flex-col justify-between rounded-lg border border-border bg-base/70 p-3 transition hover:border-foreground/30 hover:bg-elevated/60"
            >
              <div className="flex items-center justify-between">
                <span className="font-mono text-xs font-semibold text-foreground">{idx.symbol}</span>
                <span className="text-[11px] text-muted">{idx.name}</span>
              </div>
              <div className="mt-2 flex items-baseline justify-between">
                <span className="font-mono text-lg font-bold tabular-nums text-foreground">
                  {idx.last_price != null ? `$${idx.last_price.toFixed(2)}` : '--'}
                </span>
                <span
                  className={cn(
                    'rounded px-1.5 py-0.5 font-mono text-xs font-semibold tabular-nums',
                    pct == null
                      ? 'text-muted'
                      : up
                        ? 'bg-bull/12 text-bull'
                        : 'bg-bear/12 text-bear',
                  )}
                >
                  {pct != null ? `${up ? '+' : ''}${pct.toFixed(2)}%` : '--'}
                </span>
              </div>
            </Link>
          )
        })}
      </div>

      {/* 热门美股快捷直达 */}
      <div className="mt-3 flex flex-wrap items-center gap-1.5 text-[11px]">
        <span className="mr-1 text-muted">热门美股直达:</span>
        {HOT_TICKERS.map(sym => (
          <Link
            key={sym}
            to={`/trade?symbol=${sym}`}
            className="rounded-full border border-border bg-elevated px-2.5 py-0.5 font-mono text-secondary transition hover:border-foreground/40 hover:text-foreground"
          >
            {sym}
          </Link>
        ))}
      </div>
    </section>
  )
}
