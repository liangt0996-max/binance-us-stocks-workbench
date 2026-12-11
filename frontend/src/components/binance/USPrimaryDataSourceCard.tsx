import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery } from '@tanstack/react-query'
import { CheckCircle2, Database, KeyRound, Radio, ArrowUpRight, AlertTriangle } from 'lucide-react'
import { binanceApi } from '@/lib/binanceApi'
import { toast } from '@/components/Toast'
import { cn } from '@/lib/cn'

export function USPrimaryDataSourceCard() {
  const [preset, setPreset] = useState<string>('core')

  const cfgQuery = useQuery({
    queryKey: ['binance', 'config'],
    queryFn: () => binanceApi.getConfig(),
    staleTime: 60_000,
  })

  const presetsQuery = useQuery({
    queryKey: ['binance', 'data-presets'],
    queryFn: () => binanceApi.getDataPresets(),
    staleTime: 10 * 60_000,
  })

  const syncMut = useMutation({
    mutationFn: () =>
      binanceApi.syncUSData({ preset, days: 365, include_minute: true, minute_freq: '5m' }),
    onSuccess: (res) => {
      toast(
        `美股仓库同步完成：${res.symbols_synced} 只标的 · ${res.daily_rows} 条日K · ${res.adj_factor_rows ?? 0} 条复权 · ${res.minute_rows ?? 0} 条分钟线`,
        'success',
      )
    },
    onError: (err: Error) => toast(`美股同步失败: ${err.message}`, 'error'),
  })

  const cfg = cfgQuery.data
  const presets = presetsQuery.data?.presets ?? [
    { id: 'core', name: '美股精选核心池', description: '', count: 45 },
    { id: 'nasdaq100', name: '纳斯达克 100 (NDX)', description: '', count: 112 },
    { id: 'sp500_top', name: '标普 500 头部全行业池', description: '', count: 200 },
  ]

  return (
    <section className="rounded-card border border-accent/35 bg-surface p-5">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <Radio className="h-4 w-4 text-accent" />
            <h2 className="text-sm font-semibold text-foreground">
              Binance US Equities + yfinance（当前默认美股主数据源）
            </h2>
            <span className="rounded-full bg-bull/15 px-2 py-0.5 text-[10px] font-semibold text-bull">
              已启用 · 免付费订阅
            </span>
          </div>
          <p className="text-xs text-secondary">
            历史日 K、拆股分红复权因子、分钟 K 线、季报三表与期权链由 <span className="font-mono text-foreground">yfinance</span> 免费直连；
            美股正股/期权实盘盘口与下单由 <span className="font-mono text-foreground">Binance SAPI (/sapi/v1/equity/*)</span> 驱动。
          </p>
        </div>

        <Link
          to="/binance-trade"
          className="inline-flex items-center gap-1.5 rounded-btn bg-accent px-3 py-1.5 text-xs font-medium text-white hover:bg-accent/90"
        >
          <KeyRound className="h-3.5 w-3.5" />
          配置币安 API / 实盘终端
          <ArrowUpRight className="h-3.5 w-3.5" />
        </Link>
      </div>

      <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-3">
        <div className="rounded-lg border border-border bg-base p-3">
          <div className="text-[11px] text-muted">行情与基本面 (yfinance)</div>
          <div className="mt-1 flex items-center gap-1.5 text-xs font-medium text-bull">
            <CheckCircle2 className="h-3.5 w-3.5" />
            日K / 复权 / 5m分钟线 / 财报 / 期权链就绪
          </div>
        </div>

        <div className="rounded-lg border border-border bg-base p-3">
          <div className="text-[11px] text-muted">币安实盘 API 凭证</div>
          <div className="mt-1 flex items-center gap-1.5 text-xs font-medium">
            {cfg?.trade_ready ? (
              <span className="inline-flex items-center gap-1.5 text-bull">
                <CheckCircle2 className="h-3.5 w-3.5" />
                实盘交易已就绪 ({cfg.key_type})
              </span>
            ) : cfg?.configured ? (
              <span className="inline-flex items-center gap-1.5 text-warning">
                <AlertTriangle className="h-3.5 w-3.5" />
                仅配置 API Key（需补充 Secret 解锁下单）
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5 text-secondary">
                <AlertTriangle className="h-3.5 w-3.5 text-warning" />
                未配置（行情/回测/模拟盘可免费使用）
              </span>
            )}
          </div>
        </div>

        <div className="rounded-lg border border-border bg-base p-3">
          <div className="text-[11px] text-muted">本地回测/选股仓库同步</div>
          <div className="mt-1.5 flex items-center gap-2">
            <select
              value={preset}
              onChange={e => setPreset(e.target.value)}
              className="min-w-0 flex-1 rounded border border-border bg-surface px-2 py-1 text-[11px] text-foreground"
            >
              {presets.map(p => (
                <option key={p.id} value={p.id}>
                  {p.name} ({p.count})
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={() => syncMut.mutate()}
              disabled={syncMut.isPending}
              className="inline-flex shrink-0 items-center gap-1 rounded bg-elevated px-2.5 py-1 text-[11px] font-medium text-foreground hover:bg-accent hover:text-white disabled:opacity-50"
            >
              <Database className={cn('h-3 w-3', syncMut.isPending && 'animate-spin')} />
              {syncMut.isPending ? '同步中' : '同步'}
            </button>
          </div>
        </div>
      </div>
    </section>
  )
}
