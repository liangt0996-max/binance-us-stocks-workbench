import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  ArrowRight,
  FolderArchive,
  Play,
  RefreshCw,
  Search,
  Sparkles,
} from 'lucide-react'
import { binanceApi, type PositionMgmtCatalogResponse } from '@/lib/binanceApi'

const BTC_BENCHMARK_FACTORS = [
  { name: 'Cci', path: 'factors_need_btc_close/Cci.py', note: '需 BTC 基准收盘价（商品通道动量）' },
  { name: 'Cci_v3', path: 'factors_need_btc_close/Cci_v3.py', note: '需 BTC 基准收盘价（CCI 改进版）' },
  { name: 'Corr', path: 'factors_need_btc_close/Corr.py', note: '需 BTC 基准收盘价（相对相关性动量）' },
  { name: 'Psy', path: 'factors_need_btc_close/Psy.py', note: '需 BTC 基准收盘价（相对心理线）' },
  { name: 'BTCBias', path: 'short_strategy_82694/factors/BTCBias.py', note: '落单狗琴月阴 82694 后置过滤因子（BTC 偏离度）' },
  { name: 'CorrBTC', path: 'short_strategy_82694/factors/CorrBTC.py', note: '落单狗琴月阴 82694 前置过滤因子（与 BTC 相关性）' },
  { name: 'HoursSinceSpotAndSwap', path: 'short_strategy_82694/factors/HoursSinceSpotAndSwap.py', note: '落单狗琴月阴 82694 上线时长过滤因子（需现合约双市场）' },
]

const CROSS_SECTION_FACTORS = [
  { name: 'MaxReturn', path: 'sections/MaxReturn.py', note: '全市场横截面最大收益因子' },
]

type CategoryFilter = 'all' | 'ohlcv' | 'btc' | 'section'

export function MomentumFactorsPanel() {
  const [catalog, setCatalog] = useState<PositionMgmtCatalogResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [category, setCategory] = useState<CategoryFilter>('all')

  const load = async () => {
    setLoading(true)
    setError(null)
    try {
      const data = await binanceApi.getPositionMgmtPresets()
      setCatalog(data)
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载动量因子库失败')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
  }, [])

  const ohlcvFactors = catalog?.modules?.momentum_factors ?? []

  const allItems = useMemo(() => {
    const items: Array<{
      name: string
      category: 'ohlcv' | 'btc' | 'section'
      path: string
      note: string
      runnable: boolean
    }> = [
      ...ohlcvFactors.map(name => ({
        name,
        category: 'ohlcv' as const,
        path: `factors/${name}.py`,
        note: '单标的 OHLCV 动量因子 · 支持 24×7 美股代币轮动回测',
        runnable: true,
      })),
      ...BTC_BENCHMARK_FACTORS.map(f => ({
        name: f.name,
        category: 'btc' as const,
        path: f.path,
        note: f.note,
        runnable: false,
      })),
      ...CROSS_SECTION_FACTORS.map(f => ({
        name: f.name,
        category: 'section' as const,
        path: f.path,
        note: f.note,
        runnable: false,
      })),
    ]
    return items
  }, [ohlcvFactors])

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    return allItems.filter(item => {
      if (category !== 'all' && item.category !== category) return false
      if (q && !item.name.toLowerCase().includes(q) && !item.note.toLowerCase().includes(q)) {
        return false
      }
      return true
    })
  }, [allItems, category, query])

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface p-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <Sparkles className="h-4 w-4 text-accent" />
            <h2 className="text-sm font-semibold text-foreground">
              动量江湖 · 69 个经典动量因子库（美股 24×7 代币化直连回测）
            </h2>
            <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[11px] font-medium text-emerald-400">
              {ohlcvFactors.length} 个可直接回测
            </span>
          </div>
          <p className="mt-1 text-xs text-secondary">
            原包完整归档于 <code className="text-foreground">backend/frameworks/momentum_factors_69/</code>（64 个单标的 OHLCV + 4 个 BTC 基准 + 1 个截面因子）。点击任意可回测因子，自动带入「回测 → 仓位管理 v2.3」轮动策略。
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Link
            to="/screener"
            className="inline-flex h-8 items-center gap-1.5 rounded-btn border border-border bg-base px-3 text-xs text-secondary hover:border-accent/50 hover:text-foreground"
          >
            查看「策略」库
            <ArrowRight className="h-3 w-3" />
          </Link>
          <button
            type="button"
            onClick={load}
            disabled={loading}
            className="inline-flex h-8 items-center gap-1.5 rounded-btn border border-border bg-base px-3 text-xs text-secondary hover:border-accent/50 hover:text-foreground"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            刷新
          </button>
        </div>
      </div>

      {error && (
        <div role="alert" className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
          {error}
        </div>
      )}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="rounded-lg border border-border bg-surface p-3">
          <div className="text-[11px] text-muted">因子库总数</div>
          <div className="mt-1 text-lg font-bold text-foreground">{allItems.length}</div>
          <div className="text-[11px] text-secondary">动量江湖经典动量包</div>
        </div>
        <div className="rounded-lg border border-border bg-surface p-3">
          <div className="text-[11px] text-muted">24×7 美股可回测 (OHLCV)</div>
          <div className="mt-1 text-lg font-bold text-emerald-400">{ohlcvFactors.length}</div>
          <div className="text-[11px] text-secondary">已通过 importlib 动态装载</div>
        </div>
        <div className="rounded-lg border border-border bg-surface p-3">
          <div className="text-[11px] text-muted">需 BTC 基准因子</div>
          <div className="mt-1 text-lg font-bold text-sky-400">{BTC_BENCHMARK_FACTORS.length}</div>
          <div className="text-[11px] text-secondary">Cci / Cci_v3 / Corr / Psy</div>
        </div>
        <div className="rounded-lg border border-border bg-surface p-3">
          <div className="text-[11px] text-muted">横截面因子</div>
          <div className="mt-1 text-lg font-bold text-amber-400">{CROSS_SECTION_FACTORS.length}</div>
          <div className="text-[11px] text-secondary">sections/MaxReturn.py</div>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface p-3">
        <div className="relative min-w-[240px] flex-1 max-w-md">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-muted" />
          <input
            value={query}
            onChange={e => setQuery(e.target.value)}
            placeholder="搜索因子名（如 RSI / Bias / Slope / MACD / KDJ / Ulcer）…"
            className="h-8 w-full rounded border border-border bg-base pl-8 pr-3 text-xs text-foreground placeholder:text-muted focus:border-accent/60 focus:outline-none"
          />
        </div>
        <div className="inline-flex rounded-md border border-border bg-base p-0.5 text-xs">
          {(
            [
              ['all', `全部 (${allItems.length})`],
              ['ohlcv', `美股可回测 (${ohlcvFactors.length})`],
              ['btc', `BTC 基准 (${BTC_BENCHMARK_FACTORS.length})`],
              ['section', `截面 (${CROSS_SECTION_FACTORS.length})`],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => setCategory(id)}
              className={`rounded px-2.5 py-1 text-xs transition-colors ${
                category === id
                  ? 'bg-accent font-semibold text-white'
                  : 'text-secondary hover:text-foreground'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {loading && !catalog ? (
        <div className="rounded-lg border border-border bg-surface p-8 text-center text-xs text-muted">
          正在扫描 69 个动量因子源码…
        </div>
      ) : (
        <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
          {filtered.map(item => (
            <div
              key={`${item.category}-${item.name}`}
              className="flex flex-col justify-between rounded-lg border border-border bg-surface p-3 transition-colors hover:border-accent/40"
            >
              <div>
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-xs font-semibold text-foreground">
                    {item.name}
                  </span>
                  {item.runnable ? (
                    <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-medium text-emerald-400">
                      美股可回测
                    </span>
                  ) : item.category === 'btc' ? (
                    <span className="rounded bg-sky-500/15 px-1.5 py-0.5 text-[10px] font-medium text-sky-400">
                      BTC 基准
                    </span>
                  ) : (
                    <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-medium text-amber-300">
                      截面因子
                    </span>
                  )}
                </div>
                <p className="mt-1 text-[11px] text-secondary">{item.note}</p>
              </div>
              <div className="mt-2.5 flex items-center justify-between border-t border-border/50 pt-2 text-[11px]">
                <span className="inline-flex items-center gap-1 truncate font-mono text-[10px] text-muted">
                  <FolderArchive className="h-3 w-3 shrink-0" />
                  {item.path}
                </span>
                <div className="flex shrink-0 items-center gap-1.5">
                  <Link
                    to={`/backtest?market=crypto&factor=${encodeURIComponent(item.name)}`}
                    className="inline-flex items-center gap-1 rounded bg-emerald-500/15 px-2 py-0.5 text-[11px] font-medium text-emerald-400 hover:bg-emerald-600 hover:text-white"
                  >
                    <Play className="h-2.5 w-2.5" />
                    加密回测
                  </Link>
                  {item.runnable && (
                    <Link
                      to={`/backtest?factor=${encodeURIComponent(item.name)}`}
                      className="inline-flex items-center gap-1 rounded bg-accent/15 px-2 py-0.5 text-[11px] font-medium text-accent hover:bg-accent hover:text-white"
                    >
                      美股回测
                    </Link>
                  )}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
