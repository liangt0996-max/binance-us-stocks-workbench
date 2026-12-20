/**
 * 加密市场状态机面板 (BTC Wilder ADX-14 + ATR% 252 根历史波动分位)
 * 挂接在「市场环境 (/regime)」页面，与美股宏观宽度共同构成全市场仓位总闸门。
 */
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Activity, ArrowUpRight, Gauge, RefreshCw, ShieldAlert } from 'lucide-react'
import { binanceCryptoApi, type CryptoMarketRegimeResponse } from '@/api/binanceCryptoApi'
import { cn } from '@/lib/cn'

const INTERVALS = [
  { id: '1h', label: 'BTC · 1H 短周期', desc: '对应 1H 截面多因子/事件策略调仓节奏' },
  { id: '4h', label: 'BTC · 4H 中周期', desc: '对应波段趋势与风控过滤节奏' },
  { id: '1d', label: 'BTC · 1D 大周期', desc: '对应跨周多空方向与宏观波动体制' },
] as const

function stateMeta(state?: string, direction?: string) {
  if (state === 'volatile') {
    return {
      label: '极端波动 (VOLATILE)',
      cls: 'border-danger/40 bg-danger/10 text-danger',
      hint: 'ATR% 突破高波动警戒，建议高倍合约策略临时降为 0.5x 杠杆或收缩敞口。',
    }
  }
  if (state === 'trend') {
    const isLong = direction === 'long'
    return {
      label: isLong ? '单边多头趋势 (TREND · LONG)' : '单边空头趋势 (TREND · SHORT)',
      cls: isLong ? 'border-bull/40 bg-bull/10 text-bull' : 'border-bear/40 bg-bear/10 text-bear',
      hint: isLong
        ? 'ADX14 ≥ 25 且 +DI 占优：顺势做多/急涨轮动类策略占优，纯做空山寨注意防轧空。'
        : 'ADX14 ≥ 25 且 -DI 占优：空头趋势明确，弱势做空/解锁做空类策略顺风。',
    }
  }
  if (state === 'range') {
    return {
      label: '低趋势震荡 (RANGE)',
      cls: 'border-accent/40 bg-accent/10 text-accent',
      hint: 'ADX14 < 20：单边动量较弱，均值回归与截面弱势做空环境相对友好。',
    }
  }
  return {
    label: '趋势过渡期 (TRANSITION)',
    cls: 'border-warning/40 bg-warning/10 text-warning',
    hint: 'ADX14 处于 20~25 临界区：方向尚未彻底走出，维持默认策略杠杆观察。',
  }
}

function RegimeCard({
  label,
  desc,
  data,
  loading,
}: {
  label: string
  desc: string
  data?: CryptoMarketRegimeResponse
  loading: boolean
}) {
  const meta = stateMeta(data?.state, data?.direction)
  const levScale = data?.suggested_leverage_scale ?? 1.0
  return (
    <div className="flex flex-col justify-between rounded-xl border border-border bg-surface p-4">
      <div>
        <div className="flex items-start justify-between gap-2">
          <div>
            <div className="text-sm font-semibold text-foreground">{label}</div>
            <div className="text-[11px] text-muted">{desc}</div>
          </div>
          <span className={cn('shrink-0 rounded-md border px-2 py-0.5 text-[11px] font-semibold', meta.cls)}>
            {loading ? '计算中…' : meta.label}
          </span>
        </div>

        <div className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
          <div className="rounded-lg border border-border/60 bg-elevated/40 p-2.5">
            <div className="text-[10px] text-muted">Wilder ADX-14</div>
            <div className="mt-0.5 font-mono text-base font-bold tabular-nums text-foreground">
              {data?.adx != null ? data.adx.toFixed(1) : '--'}
            </div>
          </div>
          <div className="rounded-lg border border-border/60 bg-elevated/40 p-2.5">
            <div className="text-[10px] text-muted">+DI / -DI</div>
            <div className="mt-0.5 font-mono text-xs font-semibold tabular-nums">
              <span className="text-bull">{data?.plus_di != null ? data.plus_di.toFixed(1) : '--'}</span>
              <span className="mx-1 text-muted">/</span>
              <span className="text-bear">{data?.minus_di != null ? data.minus_di.toFixed(1) : '--'}</span>
            </div>
          </div>
          <div className="rounded-lg border border-border/60 bg-elevated/40 p-2.5">
            <div className="text-[10px] text-muted">ATR% · 252分位</div>
            <div className="mt-0.5 font-mono text-xs font-semibold tabular-nums text-foreground">
              {data?.atr_pct != null ? `${data.atr_pct.toFixed(2)}%` : '--'}
              <span className="ml-1 text-[10px] text-muted">
                ({data?.volatility_percentile != null ? `${data.volatility_percentile}%` : '--'})
              </span>
            </div>
          </div>
          <div className="rounded-lg border border-border/60 bg-elevated/40 p-2.5">
            <div className="text-[10px] text-muted">建议杠杆系数</div>
            <div
              className={cn(
                'mt-0.5 font-mono text-base font-bold tabular-nums',
                levScale < 1 ? 'text-danger' : 'text-bull',
              )}
            >
              {levScale.toFixed(1)}x
            </div>
          </div>
        </div>
      </div>

      <div className="mt-3 rounded-lg border border-border/50 bg-base/60 px-3 py-2 text-xs text-secondary">
        {data?.summary || meta.hint}
      </div>

      <div className="mt-2.5 flex items-center justify-between text-[10px] text-muted">
        <span>样本：{data?.samples ?? 0} 根已收盘 K 线（无前视偏差）</span>
        <span>截至：{data?.as_of || '--'}</span>
      </div>
    </div>
  )
}

export function CryptoRegimePanel() {
  const q1h = useQuery({
    queryKey: ['binance-crypto', 'market-regime', 'BTC-USDT', '1h'],
    queryFn: () => binanceCryptoApi.getMarketRegime('BTC-USDT', '1h'),
    staleTime: 60_000,
    refetchInterval: 120_000,
  })
  const q4h = useQuery({
    queryKey: ['binance-crypto', 'market-regime', 'BTC-USDT', '4h'],
    queryFn: () => binanceCryptoApi.getMarketRegime('BTC-USDT', '4h'),
    staleTime: 120_000,
  })
  const q1d = useQuery({
    queryKey: ['binance-crypto', 'market-regime', 'BTC-USDT', '1d'],
    queryFn: () => binanceCryptoApi.getMarketRegime('BTC-USDT', '1d'),
    staleTime: 300_000,
  })

  const queries = [q1h, q4h, q1d]
  const anyVolatile = queries.some(q => q.data?.state === 'volatile')
  const anyFetching = queries.some(q => q.isFetching)

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-surface px-4 py-3">
        <div className="flex items-center gap-2.5">
          <Gauge className="h-4 w-4 text-amber-400" />
          <div>
            <div className="text-sm font-semibold text-foreground">
              加密货币 BTC 多周期市场状态机（Wilder ADX-14 + 252-Bar 波动分位）
            </div>
            <div className="text-[11px] text-muted">
              与加密多策略模拟盘共用同一引擎；极端波动时自动触发「监控中心」预警与 0.5x 减半杠杆提示
            </div>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => queries.forEach(q => q.refetch())}
            disabled={anyFetching}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-elevated/60 px-2.5 py-1 text-xs text-foreground hover:bg-elevated disabled:opacity-50"
          >
            <RefreshCw className={cn('h-3 w-3', anyFetching && 'animate-spin')} />
            刷新 BTC 状态
          </button>
          <Link
            to="/paper"
            className="inline-flex items-center gap-1 rounded-lg border border-amber-500/30 bg-amber-500/10 px-2.5 py-1 text-xs font-medium text-amber-400 hover:bg-amber-500/20"
          >
            <Activity className="h-3 w-3" />
            前往加密模拟盘
            <ArrowUpRight className="h-3 w-3" />
          </Link>
        </div>
      </div>

      {anyVolatile && (
        <div className="flex items-center gap-2 rounded-xl border border-danger/40 bg-danger/10 px-4 py-2.5 text-xs text-danger">
          <ShieldAlert className="h-4 w-4 shrink-0" />
          <span>
            检测到 BTC 处于极端波动状态（VOLATILE），建议检查高倍合约策略（如 3x 琴月阴）的保证金安全垫，并已同步推送至监控中心。
          </span>
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        {INTERVALS.map((iv, idx) => (
          <RegimeCard
            key={iv.id}
            label={iv.label}
            desc={iv.desc}
            data={queries[idx].data}
            loading={queries[idx].isLoading}
          />
        ))}
      </div>
    </section>
  )
}
