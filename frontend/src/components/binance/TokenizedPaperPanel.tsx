import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  ArrowUpRight,
  CheckCircle2,
  Coins,
  RefreshCw,
  RotateCcw,
  Send,
  ShieldCheck,
} from 'lucide-react'
import {
  binanceApi,
  type AutoTradeReconcileResponse,
  type TokenizedPaperAccount,
} from '@/lib/binanceApi'

function pnlCls(v: number | null | undefined) {
  if (v == null || Number.isNaN(v)) return 'text-secondary'
  if (v > 0) return 'text-emerald-400'
  if (v < 0) return 'text-rose-400'
  return 'text-secondary'
}

export function TokenizedPaperPanel() {
  const [account, setAccount] = useState<TokenizedPaperAccount | null>(null)
  const [reconcile, setReconcile] = useState<AutoTradeReconcileResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const [symbol, setSymbol] = useState('NVDA')
  const [side, setSide] = useState<'BUY' | 'SELL'>('BUY')
  const [notionalUsdc, setNotionalUsdc] = useState('2000')

  const refreshAll = async () => {
    setLoading(true)
    setError(null)
    try {
      const [acct, rec] = await Promise.all([
        binanceApi.getTokenizedPaperAccount(),
        binanceApi.reconcileAutoTradeFills(),
      ])
      setAccount(acct)
      setReconcile(rec)
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载 24×7 模拟盘失败')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    refreshAll()
  }, [])

  const handleOrder = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)
    setNotice(null)
    setSubmitting(true)
    try {
      const res = await binanceApi.placeTokenizedPaperOrder({
        symbol: symbol.trim().toUpperCase(),
        side,
        notional_usdc: Number(notionalUsdc),
        reason: 'manual_24x7_panel',
      })
      setAccount(res.account)
      setNotice(
        `已 24×7 成交：${res.fill.side} ${res.fill.symbol} (${res.fill.token_symbol}) ${res.fill.quantity} 股 @ $${res.fill.fill_price}（价差 ${res.fill.spread_bps} bps）`
      )
      const rec = await binanceApi.reconcileAutoTradeFills()
      setReconcile(rec)
    } catch (err) {
      setError(err instanceof Error ? err.message : '模拟下单失败')
    } finally {
      setSubmitting(false)
    }
  }

  const handleClosePosition = async (sym: string) => {
    setError(null)
    setNotice(null)
    setSubmitting(true)
    try {
      const res = await binanceApi.placeTokenizedPaperOrder({
        symbol: sym,
        side: 'SELL',
        close_all: true,
        reason: 'manual_close_all',
      })
      setAccount(res.account)
      setNotice(`已全平 ${res.fill.symbol} (${res.fill.token_symbol})，成交价 $${res.fill.fill_price}，实现盈亏 ${res.fill.realized_pnl_usdc >= 0 ? '+' : ''}${res.fill.realized_pnl_usdc} USDC`)
    } catch (err) {
      setError(err instanceof Error ? err.message : '平仓失败')
    } finally {
      setSubmitting(false)
    }
  }

  const handleReset = async () => {
    setError(null)
    setNotice(null)
    setSubmitting(true)
    try {
      const acct = await binanceApi.resetTokenizedPaperAccount({
        initial_cash_usdc: 100000,
        spread_bps: 5,
        slippage_bps: 3,
      })
      setAccount(acct)
      setNotice('已重置 24×7 美股代币模拟盘为 100,000 USDC')
    } catch (err) {
      setError(err instanceof Error ? err.message : '重置失败')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface p-4">
        <div>
          <div className="flex items-center gap-2">
            <Coins className="h-4 w-4 text-accent" />
            <h2 className="text-sm font-semibold text-foreground">币安 24×7 美股代币化模拟盘 (USDC 碎股 · 买卖价差撮合)</h2>
            <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[11px] font-medium text-emerald-400">
              24×7 交易中
            </span>
          </div>
          <p className="mt-1 text-xs text-secondary">
            实时买一/卖一盘口 + 滑点撮合、零佣金 USDC 碎股结算，可直接接收「回测 → 仓位管理 v2.3」一键调仓并与自动交易日志对账。
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={refreshAll}
            disabled={loading}
            className="inline-flex h-8 items-center gap-1.5 rounded-btn border border-border bg-base px-3 text-xs text-secondary hover:border-accent/50 hover:text-foreground"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            刷新估值与对账
          </button>
          <button
            type="button"
            onClick={handleReset}
            disabled={submitting}
            className="inline-flex h-8 items-center gap-1.5 rounded-btn border border-border bg-base px-3 text-xs text-secondary hover:border-rose-500/50 hover:text-rose-300"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            重置 100k USDC
          </button>
        </div>
      </div>

      {error && (
        <div role="alert" className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
          {error}
        </div>
      )}
      {notice && (
        <div role="status" className="flex items-center gap-2 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-300">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {/* 4 KPI Cards */}
      {account && (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <div className="rounded-lg border border-border bg-surface p-3.5">
            <div className="text-[11px] text-muted">总权益 (USDC)</div>
            <div className="mt-1 text-xl font-bold text-foreground">
              ${account.total_equity_usdc.toLocaleString(undefined, { minimumFractionDigits: 2 })}
            </div>
            <div className={`text-xs font-medium ${pnlCls(account.total_return_pct)}`}>
              {account.total_return_pct >= 0 ? '+' : ''}
              {account.total_return_pct.toFixed(2)}% ({account.total_pnl_usdc >= 0 ? '+' : ''}${account.total_pnl_usdc.toLocaleString()})
            </div>
          </div>
          <div className="rounded-lg border border-border bg-surface p-3.5">
            <div className="text-[11px] text-muted">可用现金 (USDC)</div>
            <div className="mt-1 text-xl font-bold text-foreground">
              ${account.cash_usdc.toLocaleString(undefined, { minimumFractionDigits: 2 })}
            </div>
            <div className="text-xs text-secondary">初始本金 ${account.initial_cash_usdc.toLocaleString()}</div>
          </div>
          <div className="rounded-lg border border-border bg-surface p-3.5">
            <div className="text-[11px] text-muted">持仓市值 / 浮动盈亏</div>
            <div className="mt-1 text-xl font-bold text-foreground">
              ${account.market_value_usdc.toLocaleString(undefined, { minimumFractionDigits: 2 })}
            </div>
            <div className={`text-xs font-medium ${pnlCls(account.unrealized_pnl_usdc)}`}>
              浮盈 {account.unrealized_pnl_usdc >= 0 ? '+' : ''}${account.unrealized_pnl_usdc.toLocaleString()}
            </div>
          </div>
          <div className="rounded-lg border border-border bg-surface p-3.5">
            <div className="text-[11px] text-muted">已实现盈亏 / 撮合参数</div>
            <div className={`mt-1 text-xl font-bold ${pnlCls(account.realized_pnl_usdc)}`}>
              {account.realized_pnl_usdc >= 0 ? '+' : ''}${account.realized_pnl_usdc.toLocaleString()}
            </div>
            <div className="text-xs text-secondary">
              价差 {account.spread_bps} bps · 滑点 {account.slippage_bps} bps · 0 佣金
            </div>
          </div>
        </div>
      )}

      {/* Quick Order + Reconciliation */}
      <div className="grid gap-4 lg:grid-cols-2">
        <form onSubmit={handleOrder} className="rounded-lg border border-border bg-surface p-4">
          <div className="mb-3 flex items-center gap-1.5 text-xs font-semibold text-foreground">
            <Send className="h-3.5 w-3.5 text-accent" />
            24×7 碎股即时模拟下单
          </div>
          <div className="grid grid-cols-3 gap-3">
            <label className="block text-xs">
              <span className="text-muted">美股代码</span>
              <input
                value={symbol}
                onChange={e => setSymbol(e.target.value)}
                placeholder="NVDA / QQQ / BRK.B"
                className="mt-1 h-8 w-full rounded border border-border bg-base px-2 text-xs uppercase text-foreground"
              />
            </label>
            <label className="block text-xs">
              <span className="text-muted">方向</span>
              <select
                value={side}
                onChange={e => setSide(e.target.value as 'BUY' | 'SELL')}
                className="mt-1 h-8 w-full rounded border border-border bg-base px-2 text-xs text-foreground"
              >
                <option value="BUY">BUY (按卖一价买入)</option>
                <option value="SELL">SELL (按买一价卖出)</option>
              </select>
            </label>
            <label className="block text-xs">
              <span className="text-muted">金额 (USDC)</span>
              <input
                type="number"
                min={5}
                step="any"
                value={notionalUsdc}
                onChange={e => setNotionalUsdc(e.target.value)}
                className="mt-1 h-8 w-full rounded border border-border bg-base px-2 text-xs text-foreground"
              />
            </label>
          </div>
          <div className="mt-3 flex items-center justify-between">
            <span className="text-[11px] text-muted">自动按当前买一/卖一盘口 + 滑点成交，支持碎股。</span>
            <button
              type="submit"
              disabled={submitting}
              className="inline-flex h-8 items-center gap-1.5 rounded-btn bg-accent px-4 text-xs font-semibold text-white hover:bg-accent/90 disabled:opacity-50"
            >
              {submitting ? '撮合中…' : '立即 24×7 模拟成交'}
            </button>
          </div>
        </form>

        <div className="rounded-lg border border-border bg-surface p-4">
          <div className="mb-2.5 flex items-center justify-between">
            <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
              <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
              自动交易 & 成交回执对账闭环
            </div>
            <span className="text-[11px] text-muted">
              {reconcile?.live_binance_checked ? '已连接币安实盘对账' : '当前为模拟盘本地对账'}
            </span>
          </div>
          {reconcile ? (
            <div className="grid grid-cols-3 gap-2 text-center text-xs">
              <div className="rounded bg-base p-2">
                <div className="text-[11px] text-muted">实盘匹配</div>
                <div className="mt-0.5 text-base font-bold text-emerald-400">{reconcile.matched_live}</div>
              </div>
              <div className="rounded bg-base p-2">
                <div className="text-[11px] text-muted">模拟盘成交数</div>
                <div className="mt-0.5 text-base font-bold text-sky-400">{reconcile.paper_trade_count ?? account?.trades.length ?? 0}</div>
              </div>
              <div className="rounded bg-base p-2">
                <div className="text-[11px] text-muted">自动交易日志</div>
                <div className="mt-0.5 text-base font-bold text-foreground">{reconcile.total_auto_logs}</div>
              </div>
            </div>
          ) : (
            <p className="text-xs text-muted">正在加载对账状态…</p>
          )}
          <p className="mt-2.5 text-[11px] text-muted">
            可在「回测 → 仓位管理 v2.3」运行回测后点击「一键同步到 24×7 模拟盘」，自动完成先卖后买调仓闭环。
          </p>
        </div>
      </div>

      {/* Positions Table */}
      <div className="rounded-lg border border-border bg-surface p-4">
        <h3 className="mb-2.5 text-xs font-semibold text-foreground">当前 24×7 美股代币持仓</h3>
        {!account || account.positions.length === 0 ? (
          <p className="text-xs text-muted">暂无持仓。可在上方快捷下单，或在「回测 → 仓位管理 v2.3」点击一键同步模拟盘。</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-left text-xs">
              <thead className="border-b border-border text-[11px] text-muted">
                <tr>
                  <th className="pb-2">美股 / 代币</th>
                  <th className="pb-2">持仓股数</th>
                  <th className="pb-2">持仓均价</th>
                  <th className="pb-2">最新价 (买一/卖一)</th>
                  <th className="pb-2">市值 / 占比</th>
                  <th className="pb-2">未实现盈亏</th>
                  <th className="pb-2 text-right">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/50">
                {account.positions.map(p => (
                  <tr key={p.symbol}>
                    <td className="py-2 font-medium text-foreground">
                      {p.symbol} <span className="text-[11px] text-accent">({p.token_symbol})</span>
                    </td>
                    <td className="py-2 text-foreground">{p.quantity.toFixed(4)}</td>
                    <td className="py-2 text-secondary">${p.avg_cost.toFixed(2)}</td>
                    <td className="py-2 text-secondary">
                      ${p.mark_price.toFixed(2)} <span className="text-[10px] text-muted">({p.bid.toFixed(2)}/{p.ask.toFixed(2)})</span>
                    </td>
                    <td className="py-2 text-foreground">
                      ${p.market_value_usdc.toLocaleString()} <span className="text-[11px] text-muted">({p.weight_pct.toFixed(1)}%)</span>
                    </td>
                    <td className={`py-2 font-medium ${pnlCls(p.unrealized_pnl_usdc)}`}>
                      {p.unrealized_pnl_usdc >= 0 ? '+' : ''}${p.unrealized_pnl_usdc.toFixed(2)} ({p.unrealized_pnl_pct >= 0 ? '+' : ''}{p.unrealized_pnl_pct.toFixed(2)}%)
                    </td>
                    <td className="py-2 text-right">
                      <div className="inline-flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => handleClosePosition(p.symbol)}
                          disabled={submitting}
                          className="rounded border border-rose-500/40 px-2 py-0.5 text-[11px] text-rose-300 hover:bg-rose-500/15"
                        >
                          平仓
                        </button>
                        <Link to={`/trade?symbol=${p.symbol}`} className="inline-flex items-center gap-0.5 text-accent hover:underline">
                          实盘 <ArrowUpRight className="h-3 w-3" />
                        </Link>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Trade Ledger */}
      <div className="rounded-lg border border-border bg-surface p-4">
        <h3 className="mb-2.5 text-xs font-semibold text-foreground">24×7 模拟成交台账（含买卖价差与来源）</h3>
        {!account || account.trades.length === 0 ? (
          <p className="text-xs text-muted">暂无成交记录。</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-left text-xs">
              <thead className="border-b border-border text-[11px] text-muted">
                <tr>
                  <th className="pb-2">时间 (UTC)</th>
                  <th className="pb-2">标的 / 代币</th>
                  <th className="pb-2">方向</th>
                  <th className="pb-2">数量</th>
                  <th className="pb-2">成交价</th>
                  <th className="pb-2">成交额 (USDC)</th>
                  <th className="pb-2">已实现盈亏</th>
                  <th className="pb-2">来源</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/50">
                {account.trades.slice(0, 25).map(t => (
                  <tr key={t.order_id}>
                    <td className="py-1.5 text-secondary">{t.timestamp.slice(0, 19).replace('T', ' ')}</td>
                    <td className="py-1.5 font-medium text-foreground">
                      {t.symbol} <span className="text-[11px] text-accent">({t.token_symbol})</span>
                    </td>
                    <td className={`py-1.5 font-semibold ${t.side === 'BUY' ? 'text-emerald-400' : 'text-rose-400'}`}>{t.side}</td>
                    <td className="py-1.5 text-foreground">{t.quantity.toFixed(4)}</td>
                    <td className="py-1.5 text-foreground">${t.fill_price.toFixed(2)}</td>
                    <td className="py-1.5 text-foreground">${t.notional_usdc.toLocaleString()}</td>
                    <td className={`py-1.5 ${pnlCls(t.realized_pnl_usdc)}`}>
                      {t.side === 'SELL' ? `${t.realized_pnl_usdc >= 0 ? '+' : ''}$${t.realized_pnl_usdc.toFixed(2)}` : '—'}
                    </td>
                    <td className="py-1.5 text-secondary">{t.source}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
