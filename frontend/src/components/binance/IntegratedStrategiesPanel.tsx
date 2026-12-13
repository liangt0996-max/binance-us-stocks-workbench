import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  ArrowRight,
  FolderArchive,
  Layers,
  Play,
  RefreshCw,
  TrendingDown,
  Sparkles,
  Terminal,
} from 'lucide-react'
import {
  binanceApi,
  type PositionMgmtCatalogResponse,
  type PositionMgmtPreset,
} from '@/lib/binanceApi'

const STRATEGY_TYPE_LABELS: Record<string, string> = {
  MultiRotationStrategy: '多因子轮动 (MultiRotation)',
  RotationStrategy: '单因子轮动 (Rotation)',
  FixedRatioStrategy: '固定比例 + 再择时 (FixedRatio)',
}

export function IntegratedStrategiesPanel() {
  const [catalog, setCatalog] = useState<PositionMgmtCatalogResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = async () => {
    setLoading(true)
    setError(null)
    try {
      const data = await binanceApi.getPositionMgmtPresets()
      setCatalog(data)
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载已集成策略库失败')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
  }, [])

  const presets: PositionMgmtPreset[] = catalog?.presets ?? []

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface p-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <Layers className="h-4 w-4 text-accent" />
            <h2 className="text-sm font-semibold text-foreground">
              已集成策略库（巴比Q轮动 · 仓位管理 v2.3 · 空头 75107 / 落单狗琴月阴 82694 · 实盘 v2.4.1）
            </h2>
            <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[11px] font-medium text-emerald-400">
              原包 100% 原封归档
            </span>
          </div>
          <p className="mt-1 text-xs text-secondary">
            所有上传的策略源码均原封保存在 <code className="text-foreground">backend/frameworks/</code>；点击任意美股适配策略可直接带参进入「回测」栏运行，或跳转 24×7 模拟盘/实盘。
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Link
            to="/factors"
            className="inline-flex h-8 items-center gap-1.5 rounded-btn border border-border bg-base px-3 text-xs text-secondary hover:border-accent/50 hover:text-foreground"
          >
            <Sparkles className="h-3.5 w-3.5 text-sky-400" />
            去「因子」栏选 69 动量因子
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

      <div>
        <div className="mb-2.5 flex items-center justify-between">
          <h3 className="text-xs font-semibold text-foreground">
            24×7 美股代币化可执行策略（{presets.length} 个预设）
          </h3>
          <Link to="/backtest" className="inline-flex items-center gap-1 text-xs text-accent hover:underline">
            进入「回测」框架自定义组合
            <ArrowRight className="h-3 w-3" />
          </Link>
        </div>

        {loading && !catalog ? (
          <div className="rounded-lg border border-border bg-surface p-6 text-center text-xs text-muted">
            正在读取已集成策略列表…
          </div>
        ) : (
          <div className="grid gap-3 md:grid-cols-2">
            {presets.map(p => {
              const allSymbols = Array.from(
                new Set(p.strategy_pool.flatMap(s => s.symbols ?? []))
              )
              const factorList = Array.from(
                new Set(p.strategy_pool.map(s => s.factor_type).filter(Boolean))
              )
              return (
                <div
                  key={p.id}
                  className="flex flex-col justify-between rounded-lg border border-border bg-surface p-4 transition-colors hover:border-accent/40"
                >
                  <div>
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <h4 className="text-sm font-semibold text-foreground">{p.name}</h4>
                      <span className="rounded bg-elevated px-2 py-0.5 text-[11px] font-medium text-sky-400">
                        {STRATEGY_TYPE_LABELS[p.position_strategy] ?? p.position_strategy}
                      </span>
                    </div>
                    <p className="mt-1.5 text-xs leading-relaxed text-secondary">
                      {p.description}
                    </p>
                    <div className="mt-3 flex flex-wrap gap-1.5 text-[11px]">
                      <span className="rounded border border-border bg-base px-2 py-0.5 text-secondary">
                        子策略数: <strong className="text-foreground">{p.strategy_pool.length}</strong>
                      </span>
                      <span className="rounded border border-border bg-base px-2 py-0.5 text-secondary">
                        轮动窗口: <strong className="text-foreground">{p.rotation_lookback}d</strong>
                      </span>
                      <span className="rounded border border-border bg-base px-2 py-0.5 text-secondary">
                        单标上限: <strong className="text-foreground">{Math.round((p.rate_limit ?? 0.35) * 100)}%</strong>
                      </span>
                      {factorList.length > 0 && (
                        <span className="rounded border border-border bg-base px-2 py-0.5 text-secondary">
                          因子: <strong className="text-emerald-400">{factorList.slice(0, 3).join(' / ')}</strong>
                        </span>
                      )}
                    </div>
                    {allSymbols.length > 0 && (
                      <div className="mt-2 flex flex-wrap gap-1">
                        {allSymbols.slice(0, 8).map(sym => (
                          <span
                            key={sym}
                            className="rounded bg-base px-1.5 py-0.5 font-mono text-[10px] text-muted"
                          >
                            {sym}
                          </span>
                        ))}
                        {allSymbols.length > 8 && (
                          <span className="rounded bg-base px-1.5 py-0.5 text-[10px] text-muted">
                            +{allSymbols.length - 8}
                          </span>
                        )}
                      </div>
                    )}
                  </div>

                  <div className="mt-4 flex items-center justify-between border-t border-border/60 pt-3">
                    <span className="text-[11px] text-muted">
                      默认回测 {p.days ?? 365} 天 · USDC 结算
                    </span>
                    <Link
                      to={`/backtest?preset=${encodeURIComponent(p.id)}`}
                      className="inline-flex h-7 items-center gap-1.5 rounded-btn bg-accent px-3 text-xs font-semibold text-white hover:bg-accent/90"
                    >
                      <Play className="h-3 w-3" />
                      去回测
                    </Link>
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </div>

      <div>
        <h3 className="mb-2.5 text-xs font-semibold text-foreground">
          已原封归档的实盘策略包与执行框架（独立模块 · 0 修改）
        </h3>
        <div className="grid gap-3 md:grid-cols-2">
          <div className="rounded-lg border border-border bg-surface p-4">
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-center gap-2">
                <TrendingDown className="h-4 w-4 text-sky-400" />
                <h4 className="text-sm font-semibold text-foreground">
                  向东流 · 其他市场新币空头策略 (06_75107)
                </h4>
              </div>
              <span className="rounded bg-sky-500/15 px-2 py-0.5 text-[11px] font-medium text-sky-300">
                合约纯空头 · 正常归档
              </span>
            </div>
            <p className="mt-1.5 text-xs leading-relaxed text-secondary">
              基于 <code className="text-foreground">Volume</code> 与 <code className="text-foreground">其他市场新币</code> 因子筛选做空（<code className="text-foreground">leverage=0.5</code>，含 <code className="text-foreground">listings_all.csv</code> 与 <code className="text-foreground">okx_spot_listing.csv</code>），无硬编码密钥。
            </p>
            <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-border/60 pt-2.5 text-[11px] text-muted">
              <span className="inline-flex items-center gap-1 font-mono">
                <FolderArchive className="h-3.5 w-3.5 text-secondary" />
                backend/frameworks/short_strategy_75107/
              </span>
              <div className="flex items-center gap-2">
                <span className="text-emerald-400">
                  {catalog?.installed_packages?.short_strategy_75107 ? '已就绪' : '检查中'}
                </span>
                <Link
                  to="/backtest?market=crypto&preset=crypto_75107_xiangdongliu"
                  className="inline-flex items-center gap-1 rounded bg-sky-500/15 px-2 py-0.5 font-medium text-sky-300 hover:bg-sky-500 hover:text-white"
                >
                  <Play className="h-2.5 w-2.5" />
                  加密货币回测
                </Link>
              </div>
            </div>
          </div>

          <div className="rounded-lg border border-border bg-surface p-4">
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-center gap-2">
                <TrendingDown className="h-4 w-4 text-emerald-400" />
                <h4 className="text-sm font-semibold text-foreground">
                  落单狗 2.0 · 琴月阴空头策略 (08_82694)
                </h4>
              </div>
              <span className="rounded bg-emerald-500/15 px-2 py-0.5 text-[11px] font-medium text-emerald-400">
                副旗舰纯空头 · 正常归档
              </span>
            </div>
            <p className="mt-1.5 text-xs leading-relaxed text-secondary">
              选币因子 <code className="text-foreground">UpVolumeRatio(300~600)</code> + 前置过滤 <code className="text-foreground">CorrBTC</code> / <code className="text-foreground">HoursSinceSpotAndSwap</code> + 后置过滤 <code className="text-foreground">BTCBias(24)</code>，24H 周期 24 offset，<code className="text-foreground">leverage=0.5</code>。原版复现（2021~2026）：净值 <strong className="text-emerald-400">6.46</strong> · 年化 <strong className="text-emerald-400">41.42%</strong> · 最大回撤 -24.27% · 溃疡比 5.02。
            </p>
            <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-border/60 pt-2.5 text-[11px]">
              <span className="inline-flex items-center gap-1 font-mono text-muted">
                <FolderArchive className="h-3.5 w-3.5 text-secondary" />
                backend/frameworks/short_strategy_82694/
              </span>
              <Link to="/backtest?market=crypto&preset=crypto_82694_qinyueyin" className="text-accent hover:underline">
                用 UpVolumeRatio 去美股回测 →
              </Link>
            </div>
          </div>

          <div className="rounded-lg border border-border bg-surface p-4">
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-center gap-2">
                <Terminal className="h-4 w-4 text-sky-400" />
                <h4 className="text-sm font-semibold text-foreground">
                  多账户实盘交易框架 (position-mgmt-trading v2.4.1)
                </h4>
              </div>
              <span className="rounded bg-sky-500/15 px-2 py-0.5 text-[11px] font-medium text-sky-300">
                80 文件实盘引擎
              </span>
            </div>
            <p className="mt-1.5 text-xs leading-relaxed text-secondary">
              包含多账户调度器、币安/OKX 实盘客户端（<code className="text-foreground">real_trading.py</code>、<code className="text-foreground">rebalance.py</code>）及风控监控脚本，原封保留并可与 Web 模拟盘/实盘联动。
            </p>
            <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-border/60 pt-2.5 text-[11px]">
              <span className="inline-flex items-center gap-1 font-mono text-muted">
                <FolderArchive className="h-3.5 w-3.5 text-secondary" />
                backend/frameworks/position_mgmt_trading/
              </span>
              <div className="flex items-center gap-2">
                <Link to="/paper" className="text-sky-400 hover:underline">
                  24×7 模拟盘 →
                </Link>
                <Link to="/trade" className="text-accent hover:underline">
                  币安实盘 →
                </Link>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
