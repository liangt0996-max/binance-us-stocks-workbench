import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Bot, Play, ShieldCheck, ShieldOff } from 'lucide-react'
import { binanceApi, type AutoTradeConfig } from '@/lib/binanceApi'
import { toast } from '@/components/Toast'
import { cn } from '@/lib/cn'

function fmtTime(ts: number): string {
  return new Date(ts).toLocaleString('zh-CN', { hour12: false })
}

export function AutoTradePanel() {
  const qc = useQueryClient()
  const configQuery = useQuery({
    queryKey: ['binance', 'auto-trade', 'config'],
    queryFn: binanceApi.getAutoTradeConfig,
  })
  const logsQuery = useQuery({
    queryKey: ['binance', 'auto-trade', 'logs'],
    queryFn: () => binanceApi.getAutoTradeLogs(50),
    refetchInterval: 10_000,
  })

  const [form, setForm] = useState<AutoTradeConfig>({
    enabled: false,
    dry_run: true,
    max_order_notional_usd: 500,
    max_daily_orders: 10,
    max_daily_notional_usd: 2000,
    default_order_type: 'MARKET',
    default_trading_session: '24H',
    default_wallet_type: 'CARD',
    tokenize: true,
    allowed_symbols: [],
    blocked_symbols: [],
  })
  const [allowedText, setAllowedText] = useState('')
  const [blockedText, setBlockedText] = useState('')

  // 手工演练/触发测试信号表单
  const [sigStrategy, setSigStrategy] = useState('US_Momentum_Breakout')
  const [sigSymbol, setSigSymbol] = useState('NVDA')
  const [sigSide, setSigSide] = useState<'BUY' | 'SELL'>('BUY')
  const [sigNotional, setSigNotional] = useState('200')
  const [sigReason, setSigReason] = useState('突破 20 日高点且放量')

  useEffect(() => {
    const c = configQuery.data?.config
    if (c) {
      setForm(c)
      setAllowedText((c.allowed_symbols || []).join(', '))
      setBlockedText((c.blocked_symbols || []).join(', '))
    }
  }, [configQuery.data])

  const saveMut = useMutation({
    mutationFn: () =>
      binanceApi.updateAutoTradeConfig({
        ...form,
        allowed_symbols: allowedText
          .split(/[\s,]+/)
          .map(s => s.trim().toUpperCase())
          .filter(Boolean),
        blocked_symbols: blockedText
          .split(/[\s,]+/)
          .map(s => s.trim().toUpperCase())
          .filter(Boolean),
      }),
    onSuccess: () => {
      toast('自动跟单风控配置已保存', 'success')
      void qc.invalidateQueries({ queryKey: ['binance', 'auto-trade'] })
    },
    onError: (err: Error) => toast(err.message, 'error'),
  })

  const triggerMut = useMutation({
    mutationFn: () =>
      binanceApi.triggerAutoTrade({
        strategy_name: sigStrategy,
        symbol: sigSymbol,
        side: sigSide,
        notional_usd: Number(sigNotional),
        reason: sigReason,
      }),
    onSuccess: res => {
      const ok = res.status === 'EXECUTED' || res.status === 'DRY_RUN_OK'
      toast(`${res.status}: ${res.message}`, ok ? 'success' : 'error')
      void qc.invalidateQueries({ queryKey: ['binance', 'auto-trade', 'logs'] })
      void qc.invalidateQueries({ queryKey: ['binance', 'equity'] })
    },
    onError: (err: Error) => toast(err.message, 'error'),
  })

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
      {/* 左侧：风控与执行开关配置 */}
      <div className="rounded-xl border border-border bg-surface p-4 lg:col-span-7">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
          <div className="flex items-center gap-2">
            <Bot className="h-4 w-4 text-accent" />
            <div>
              <h2 className="text-sm font-semibold text-foreground">策略信号 → 币安实盘自动跟单</h2>
              <p className="text-xs text-muted">内置单笔/单日风控限额、同日幂等防重与演练模式，默认安全关闭</p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <span
              className={cn(
                'inline-flex items-center gap-1 rounded-full px-3 py-1 text-xs font-medium',
                form.enabled && !form.dry_run
                  ? 'bg-bull/15 text-bull'
                  : form.dry_run
                    ? 'bg-warning/15 text-warning'
                    : 'bg-elevated text-muted',
              )}
            >
              {form.enabled ? <ShieldCheck className="h-3.5 w-3.5" /> : <ShieldOff className="h-3.5 w-3.5" />}
              {form.dry_run ? '演练模式 (Dry-Run)' : form.enabled ? '实盘自动跟单中' : '已关闭'}
            </span>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-3 text-xs sm:grid-cols-2">
          <label className="flex items-center justify-between rounded-lg border border-border bg-base px-3 py-2.5">
            <div>
              <div className="font-medium text-foreground">启用自动跟单总开关</div>
              <div className="text-[11px] text-muted">关闭时拦截一切实盘下单</div>
            </div>
            <input
              type="checkbox"
              checked={form.enabled}
              onChange={e => setForm(f => ({ ...f, enabled: e.target.checked }))}
              className="h-4 w-4"
            />
          </label>

          <label className="flex items-center justify-between rounded-lg border border-border bg-base px-3 py-2.5">
            <div>
              <div className="font-medium text-foreground">演练模式 (Dry-Run)</div>
              <div className="text-[11px] text-muted">仅校验风控并写日志，不发真实单</div>
            </div>
            <input
              type="checkbox"
              checked={form.dry_run}
              onChange={e => setForm(f => ({ ...f, dry_run: e.target.checked }))}
              className="h-4 w-4"
            />
          </label>

          <label className="flex flex-col gap-1">
            <span className="text-muted">单笔下单金额上限 (USD)</span>
            <input
              type="number"
              value={form.max_order_notional_usd}
              onChange={e => setForm(f => ({ ...f, max_order_notional_usd: Number(e.target.value) }))}
              className="rounded-lg border border-border bg-base px-3 py-2 font-mono text-foreground outline-none focus:border-accent"
            />
          </label>

          <label className="flex flex-col gap-1">
            <span className="text-muted">单日最大下单笔数</span>
            <input
              type="number"
              value={form.max_daily_orders}
              onChange={e => setForm(f => ({ ...f, max_daily_orders: Number(e.target.value) }))}
              className="rounded-lg border border-border bg-base px-3 py-2 font-mono text-foreground outline-none focus:border-accent"
            />
          </label>

          <label className="flex flex-col gap-1">
            <span className="text-muted">单日累计买入上限 (USD)</span>
            <input
              type="number"
              value={form.max_daily_notional_usd}
              onChange={e => setForm(f => ({ ...f, max_daily_notional_usd: Number(e.target.value) }))}
              className="rounded-lg border border-border bg-base px-3 py-2 font-mono text-foreground outline-none focus:border-accent"
            />
          </label>

          <label className="flex flex-col gap-1">
            <span className="text-muted">默认交易时段</span>
            <select
              value={form.default_trading_session}
              onChange={e => setForm(f => ({ ...f, default_trading_session: e.target.value }))}
              className="rounded-lg border border-border bg-base px-3 py-2 text-foreground outline-none focus:border-accent"
            >
              <option value="RTH">RTH (常规盘)</option>
              <option value="EXTENDED">EXTENDED (含盘前盘后)</option>
              <option value="24H">24H (24×5)</option>
            </select>
          </label>

          <label className="flex flex-col gap-1">
            <span className="text-muted">允许交易白名单 (逗号分隔，留空不限)</span>
            <input
              value={allowedText}
              onChange={e => setAllowedText(e.target.value)}
              placeholder="NVDA, AAPL, SPY, QQQ"
              className="rounded-lg border border-border bg-base px-3 py-2 font-mono text-foreground outline-none focus:border-accent"
            />
          </label>

          <label className="flex flex-col gap-1">
            <span className="text-muted">禁止交易黑名单 (逗号分隔)</span>
            <input
              value={blockedText}
              onChange={e => setBlockedText(e.target.value)}
              placeholder="例如: MSTR"
              className="rounded-lg border border-border bg-base px-3 py-2 font-mono text-foreground outline-none focus:border-accent"
            />
          </label>
        </div>

        <div className="mt-4 flex justify-end border-t border-border pt-3">
          <button
            type="button"
            disabled={saveMut.isPending}
            onClick={() => saveMut.mutate()}
            className="rounded-full bg-foreground px-5 py-2 text-xs font-semibold text-base transition hover:opacity-85 disabled:opacity-50"
          >
            {saveMut.isPending ? '保存中…' : '保存风控配置'}
          </button>
        </div>
      </div>

      {/* 右侧：信号触发测试 */}
      <div className="rounded-xl border border-border bg-surface p-4 lg:col-span-5">
        <div className="mb-3 flex items-center gap-2 border-b border-border pb-3">
          <Play className="h-4 w-4 text-accent" />
          <div>
            <h2 className="text-sm font-semibold text-foreground">手动触发策略信号测试</h2>
            <p className="text-xs text-muted">外部策略或监控告警可调用 POST /api/binance/auto-trade/trigger</p>
          </div>
        </div>

        <div className="flex flex-col gap-3 text-xs">
          <label className="flex flex-col gap-1">
            <span className="text-muted">策略名称</span>
            <input
              value={sigStrategy}
              onChange={e => setSigStrategy(e.target.value)}
              className="rounded-lg border border-border bg-base px-3 py-2 font-mono text-foreground outline-none focus:border-accent"
            />
          </label>

          <div className="grid grid-cols-2 gap-2">
            <label className="flex flex-col gap-1">
              <span className="text-muted">美股代码</span>
              <input
                value={sigSymbol}
                onChange={e => setSigSymbol(e.target.value.toUpperCase())}
                className="rounded-lg border border-border bg-base px-3 py-2 font-mono uppercase text-foreground outline-none focus:border-accent"
              />
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-muted">方向</span>
              <select
                value={sigSide}
                onChange={e => setSigSide(e.target.value as 'BUY' | 'SELL')}
                className="rounded-lg border border-border bg-base px-3 py-2 text-foreground outline-none focus:border-accent"
              >
                <option value="BUY">BUY (买入)</option>
                <option value="SELL">SELL (卖出)</option>
              </select>
            </label>
          </div>

          <label className="flex flex-col gap-1">
            <span className="text-muted">委托金额 (USDC)</span>
            <input
              value={sigNotional}
              onChange={e => setSigNotional(e.target.value)}
              className="rounded-lg border border-border bg-base px-3 py-2 font-mono text-foreground outline-none focus:border-accent"
            />
          </label>

          <label className="flex flex-col gap-1">
            <span className="text-muted">触发原因 / 备注</span>
            <input
              value={sigReason}
              onChange={e => setSigReason(e.target.value)}
              className="rounded-lg border border-border bg-base px-3 py-2 text-foreground outline-none focus:border-accent"
            />
          </label>

          <button
            type="button"
            disabled={triggerMut.isPending}
            onClick={() => triggerMut.mutate()}
            className="mt-1 w-full rounded-full bg-bull py-2.5 text-xs font-semibold text-white transition hover:opacity-90 disabled:opacity-50"
          >
            {triggerMut.isPending ? '执行中…' : form.dry_run ? '执行风控演练 (Dry-Run)' : '发送实盘策略信号'}
          </button>
        </div>
      </div>

      {/* 底部：执行与风控审计日志 */}
      <div className="rounded-xl border border-border bg-surface p-4 lg:col-span-12">
        <div className="mb-3 text-sm font-semibold text-foreground">
          自动跟单审计日志 ({logsQuery.data?.logs?.length ?? 0})
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-border text-muted">
              <tr>
                <th className="py-2 pr-3">时间</th>
                <th className="py-2 pr-3">策略</th>
                <th className="py-2 pr-3">标的 / 方向</th>
                <th className="py-2 pr-3">金额 (USD)</th>
                <th className="py-2 pr-3">模式</th>
                <th className="py-2 pr-3">结果状态</th>
                <th className="py-2">说明 / 订单号</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/50">
              {(logsQuery.data?.logs ?? []).map(row => (
                <tr key={row.id}>
                  <td className="py-2 pr-3 text-muted">{fmtTime(row.ts)}</td>
                  <td className="py-2 pr-3 font-mono">{row.strategy_name}</td>
                  <td className="py-2 pr-3 font-mono font-semibold">
                    {row.symbol}{' '}
                    <span className={row.side === 'BUY' ? 'text-bull' : 'text-bear'}>{row.side}</span>
                  </td>
                  <td className="py-2 pr-3 font-mono">${row.notional_usd.toFixed(2)}</td>
                  <td className="py-2 pr-3">{row.dry_run ? '演练' : '实盘'}</td>
                  <td className="py-2 pr-3">
                    <span
                      className={cn(
                        'rounded px-1.5 py-0.5 text-[11px] font-medium',
                        row.status === 'EXECUTED' || row.status === 'DRY_RUN_OK'
                          ? 'bg-bull/15 text-bull'
                          : row.status === 'SKIPPED'
                            ? 'bg-warning/15 text-warning'
                            : 'bg-bear/15 text-bear',
                      )}
                    >
                      {row.status}
                    </span>
                  </td>
                  <td className="py-2 text-secondary">
                    {row.message}
                    {row.order_id ? ` · OrderID: ${row.order_id}` : ''}
                  </td>
                </tr>
              ))}
              {(logsQuery.data?.logs?.length ?? 0) === 0 && (
                <tr>
                  <td colSpan={7} className="py-6 text-center text-muted">
                    暂无自动跟单执行记录，可在右侧先发起一次 Dry-Run 演练测试
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
