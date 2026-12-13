import { useState, useRef } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  Upload,
  Sparkles,
  Code2,
  Play,
  Trash2,
  Loader2,
  CheckCircle2,
  AlertCircle,
} from 'lucide-react'
import {
  binanceApi,
  type USBacktestFrameworkMeta,
  type USBacktestRunReport,
  type USStrategyMeta,
} from '@/lib/binanceApi'

function EquityCurveSvg({
  curve,
}: {
  curve: Array<{ date: string; equity: number; benchmark: number }>
}) {
  if (!curve || curve.length < 2) return null
  const w = 720
  const h = 210
  const pad = 28
  const allVals = curve.flatMap(p => [p.equity, p.benchmark])
  const minV = Math.min(...allVals)
  const maxV = Math.max(...allVals)
  const span = Math.max(maxV - minV, 1)

  const xOf = (i: number) => pad + (i / (curve.length - 1)) * (w - pad * 2)
  const yOf = (v: number) => h - pad - ((v - minV) / span) * (h - pad * 2)

  const eqPts = curve.map((p, i) => `${xOf(i).toFixed(1)},${yOf(p.equity).toFixed(1)}`).join(' ')
  const bmPts = curve.map((p, i) => `${xOf(i).toFixed(1)},${yOf(p.benchmark).toFixed(1)}`).join(' ')

  return (
    <div className="rounded-xl border border-border bg-black/60 p-3">
      <div className="mb-2 flex items-center justify-between text-[11px] text-muted">
        <div className="flex items-center gap-4">
          <span className="flex items-center gap-1.5 text-emerald-400">
            <span className="inline-block h-2 w-2 rounded-full bg-emerald-400" />
            策略净值 (USDC)
          </span>
          <span className="flex items-center gap-1.5 text-slate-400">
            <span className="inline-block h-2 w-2 rounded-full bg-slate-400" />
            SPY 基准
          </span>
        </div>
        <span className="font-mono">
          {curve[0].date} → {curve[curve.length - 1].date}
        </span>
      </div>
      <svg viewBox={`0 0 ${w} ${h}`} className="h-52 w-full">
        <polyline fill="none" stroke="#64748b" strokeWidth="1.5" strokeDasharray="4 3" points={bmPts} />
        <polyline fill="none" stroke="#00B87C" strokeWidth="2.2" points={eqPts} />
      </svg>
    </div>
  )
}

export function USBacktestFrameworkPanel() {
  const qc = useQueryClient()
  const fileRef = useRef<HTMLInputElement>(null)

  const [code, setCode] = useState('')
  const [filename, setFilename] = useState('')
  const [showEditor, setShowEditor] = useState(false)
  const [frameworkId, setFrameworkId] = useState('')
  const [strategyId, setStrategyId] = useState('')
  const [initialCash, setInitialCash] = useState(10000)
  const [slippageBps, setSlippageBps] = useState(5)
  const [holdDays, setHoldDays] = useState(5)
  const [days, setDays] = useState(90)
  const [report, setReport] = useState<USBacktestRunReport | null>(null)
  const [notice, setNotice] = useState<{ type: 'ok' | 'err'; text: string } | null>(null)

  const fwQuery = useQuery({
    queryKey: ['binance', 'us-backtest-frameworks'],
    queryFn: binanceApi.listUSFrameworks,
  })

  const stQuery = useQuery({
    queryKey: ['binance', 'us-strategies'],
    queryFn: binanceApi.listUSStrategies,
  })

  const loadTplMut = useMutation({
    mutationFn: binanceApi.getUSBacktestTemplate,
    onSuccess: data => {
      setCode(data.code)
      setFilename(data.filename)
      setShowEditor(true)
      setNotice({ type: 'ok', text: '已载入币安 24×7 美股代币 Python 回测框架模板' })
    },
  })

  const importMut = useMutation({
    mutationFn: () => binanceApi.importUSFramework({ code, filename: filename || undefined }),
    onSuccess: data => {
      void qc.invalidateQueries({ queryKey: ['binance', 'us-backtest-frameworks'] })
      setFrameworkId(data.framework.id)
      setShowEditor(false)
      setNotice({ type: 'ok', text: `回测框架「${data.framework.name}」已通过校验并成功导入` })
    },
    onError: (err: Error) => {
      setNotice({ type: 'err', text: err.message })
    },
  })

  const deleteMut = useMutation({
    mutationFn: (id: string) => binanceApi.deleteUSFramework(id),
    onSuccess: (_, id) => {
      void qc.invalidateQueries({ queryKey: ['binance', 'us-backtest-frameworks'] })
      if (frameworkId === id) setFrameworkId('')
      setNotice({ type: 'ok', text: `已删除回测框架 ${id}` })
    },
  })

  const runMut = useMutation({
    mutationFn: () =>
      binanceApi.runUSFrameworkBacktest({
        framework_id: effectiveFrameworkId,
        strategy_id: effectiveStrategyId,
        initial_cash_usd: initialCash,
        slippage_bps: slippageBps,
        hold_days: holdDays,
        days,
        benchmark: 'SPY',
      }),
    onSuccess: data => {
      setReport(data)
      setNotice({
        type: 'ok',
        text: `回测完成：总收益 ${data.metrics.total_return_pct}%（SPY 基准 ${data.metrics.benchmark_return_pct}%），共 ${data.metrics.trade_count} 笔成交`,
      })
    },
    onError: (err: Error) => {
      setNotice({ type: 'err', text: `回测执行失败：${err.message}` })
    },
  })

  const frameworks: USBacktestFrameworkMeta[] = fwQuery.data?.items || []
  const strategies: USStrategyMeta[] = stQuery.data?.items || []
  const effectiveFrameworkId = frameworkId || frameworks[0]?.id || ''
  const effectiveStrategyId = strategyId || strategies[0]?.id || ''

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0]
    if (!f) return
    setFilename(f.name)
    const reader = new FileReader()
    reader.onload = () => {
      setCode(String(reader.result || ''))
      setShowEditor(true)
    }
    reader.readAsText(f)
    e.target.value = ''
  }

  return (
    <div className="space-y-4">
      {/* 顶部框架导入工具条 */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-surface p-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <span className="inline-flex items-center rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-400">
              Python 回测框架插件 · 24×7 美股代币
            </span>
          </div>
          <p className="text-xs text-secondary">
            导入你的自研 Python 回测框架（定义 <code className="text-foreground">FRAMEWORK_META</code> 与{' '}
            <code className="text-foreground">run_backtest(strategy_module, market_data, config)</code>），直接对接已导入的美股策略与 SPY 基准。
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <input ref={fileRef} type="file" accept=".py" className="hidden" onChange={handleFileUpload} />
          <button
            type="button"
            onClick={() => fileRef.current?.click()}
            className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-border bg-elevated px-3 text-xs font-medium text-foreground hover:border-emerald-500/50"
          >
            <Upload className="h-3.5 w-3.5" />
            上传 .py 回测框架
          </button>
          <button
            type="button"
            onClick={() => loadTplMut.mutate()}
            disabled={loadTplMut.isPending}
            className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-border bg-elevated px-3 text-xs font-medium text-secondary hover:text-foreground"
          >
            <Sparkles className="h-3.5 w-3.5 text-emerald-400" />
            载入框架模板
          </button>
          <button
            type="button"
            onClick={() => setShowEditor(v => !v)}
            className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-emerald-500 px-3 text-xs font-semibold text-black hover:bg-emerald-400"
          >
            <Code2 className="h-3.5 w-3.5" />
            {showEditor ? '收起编辑器' : '粘贴/编写框架'}
          </button>
        </div>
      </div>

      {notice && (
        <div
          className={`flex items-center gap-2 rounded-lg border px-3 py-2 text-xs ${
            notice.type === 'ok'
              ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
              : 'border-rose-500/30 bg-rose-500/10 text-rose-300'
          }`}
        >
          {notice.type === 'ok' ? (
            <CheckCircle2 className="h-4 w-4 shrink-0" />
          ) : (
            <AlertCircle className="h-4 w-4 shrink-0" />
          )}
          <span>{notice.text}</span>
        </div>
      )}

      {showEditor && (
        <div className="space-y-3 rounded-xl border border-border bg-surface p-4">
          <div className="flex items-center justify-between gap-2">
            <div className="text-xs font-semibold text-foreground">
              Python 回测框架代码 {filename ? `(${filename})` : ''}
            </div>
            <button
              type="button"
              onClick={() => importMut.mutate()}
              disabled={importMut.isPending || !code.trim()}
              className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-emerald-500 px-4 text-xs font-semibold text-black disabled:opacity-50"
            >
              {importMut.isPending && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              校验并导入框架
            </button>
          </div>
          <textarea
            value={code}
            onChange={e => setCode(e.target.value)}
            rows={14}
            spellCheck={false}
            placeholder="在此粘贴你的 Python 回测框架源码..."
            className="w-full rounded-lg border border-border bg-black p-3 font-mono text-xs leading-5 text-emerald-100 focus:border-emerald-500/60 focus:outline-none"
          />
        </div>
      )}

      {/* 回测参数与执行面板 */}
      <div className="grid grid-cols-1 gap-3 rounded-xl border border-border bg-surface p-4 md:grid-cols-6">
        <div className="md:col-span-2">
          <label className="mb-1 block text-[11px] text-muted">选择回测框架</label>
          <div className="flex items-center gap-1.5">
            <select
              value={effectiveFrameworkId}
              onChange={e => setFrameworkId(e.target.value)}
              className="h-9 w-full rounded-lg border border-border bg-black px-2.5 text-xs text-foreground"
            >
              {frameworks.length === 0 && <option value="">请先导入回测框架</option>}
              {frameworks.map(fw => (
                <option key={fw.id} value={fw.id}>
                  {fw.name} ({fw.id})
                </option>
              ))}
            </select>
            {effectiveFrameworkId && (
              <button
                type="button"
                onClick={() => deleteMut.mutate(effectiveFrameworkId)}
                title="删除当前框架"
                className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-border text-muted hover:text-rose-400"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        </div>

        <div className="md:col-span-2">
          <label className="mb-1 block text-[11px] text-muted">选择美股策略（来自策略栏）</label>
          <select
            value={effectiveStrategyId}
            onChange={e => setStrategyId(e.target.value)}
            className="h-9 w-full rounded-lg border border-border bg-black px-2.5 text-xs text-foreground"
          >
            {strategies.length === 0 && <option value="">请先在「策略」栏导入策略</option>}
            {strategies.map(st => (
              <option key={st.id} value={st.id}>
                {st.name} ({st.id})
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="mb-1 block text-[11px] text-muted">初始资金 (USDC)</label>
          <input
            type="number"
            value={initialCash}
            onChange={e => setInitialCash(Number(e.target.value) || 10000)}
            className="h-9 w-full rounded-lg border border-border bg-black px-2.5 font-mono text-xs text-foreground"
          />
        </div>

        <div>
          <label className="mb-1 block text-[11px] text-muted">滑点 (bps) / 持有日</label>
          <div className="grid grid-cols-2 gap-1.5">
            <input
              type="number"
              value={slippageBps}
              onChange={e => setSlippageBps(Number(e.target.value) || 0)}
              title="双边盘口滑点 (bps)"
              className="h-9 w-full rounded-lg border border-border bg-black px-2 font-mono text-xs text-foreground"
            />
            <input
              type="number"
              value={holdDays}
              onChange={e => setHoldDays(Number(e.target.value) || 5)}
              title="持仓天数"
              className="h-9 w-full rounded-lg border border-border bg-black px-2 font-mono text-xs text-foreground"
            />
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 md:col-span-6">
          <div className="flex items-center gap-2 text-xs text-muted">
            <span>历史窗口：</span>
            {[60, 90, 180].map(d => (
              <button
                key={d}
                type="button"
                onClick={() => setDays(d)}
                className={`rounded-md px-2.5 py-1 font-mono text-[11px] ${
                  days === d
                    ? 'bg-emerald-500/20 font-semibold text-emerald-400'
                    : 'bg-elevated text-secondary hover:text-foreground'
                }`}
              >
                {d}天
              </button>
            ))}
          </div>

          <button
            type="button"
            disabled={!effectiveFrameworkId || !effectiveStrategyId || runMut.isPending}
            onClick={() => runMut.mutate()}
            className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-emerald-500 px-5 text-xs font-semibold text-black hover:bg-emerald-400 disabled:opacity-50"
          >
            {runMut.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
            运行美股代币回测
          </button>
        </div>
      </div>

      {/* 回测报告展示 */}
      {report && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
            {[
              {
                label: '策略总收益',
                val: `${report.metrics.total_return_pct >= 0 ? '+' : ''}${report.metrics.total_return_pct}%`,
                accent: report.metrics.total_return_pct >= 0 ? 'text-emerald-400' : 'text-rose-400',
              },
              {
                label: 'SPY 基准收益',
                val: `${report.metrics.benchmark_return_pct >= 0 ? '+' : ''}${report.metrics.benchmark_return_pct}%`,
                accent: 'text-foreground',
              },
              {
                label: '夏普比率',
                val: String(report.metrics.sharpe),
                accent: 'text-foreground',
              },
              {
                label: '最大回撤',
                val: `-${report.metrics.max_drawdown_pct}%`,
                accent: 'text-rose-400',
              },
              {
                label: '平仓胜率',
                val: `${report.metrics.win_rate_pct}%`,
                accent: 'text-emerald-400',
              },
              {
                label: '总成交笔数',
                val: String(report.metrics.trade_count),
                accent: 'text-foreground',
              },
            ].map(k => (
              <div key={k.label} className="rounded-xl border border-border bg-surface p-3">
                <div className="text-[11px] text-muted">{k.label}</div>
                <div className={`mt-1 font-mono text-lg font-bold ${k.accent}`}>{k.val}</div>
              </div>
            ))}
          </div>

          <EquityCurveSvg curve={report.equity_curve} />

          <div className="rounded-xl border border-border bg-surface">
            <div className="border-b border-border px-4 py-2.5 text-xs font-semibold text-foreground">
              逐笔美股代币成交记录（最近 {Math.min(report.trades.length, 50)} 笔）
            </div>
            <div className="max-h-72 overflow-auto">
              <table className="w-full text-left text-xs">
                <thead className="sticky top-0 bg-surface text-[11px] text-muted">
                  <tr className="border-b border-border/60">
                    <th className="px-4 py-2">日期</th>
                    <th className="px-3 py-2">标的 / 代币</th>
                    <th className="px-3 py-2">方向</th>
                    <th className="px-3 py-2 text-right">成交价</th>
                    <th className="px-3 py-2 text-right">股数</th>
                    <th className="px-3 py-2 text-right">金额 (USDC)</th>
                    <th className="px-3 py-2 text-right">盈亏</th>
                    <th className="px-4 py-2">原因</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/40">
                  {report.trades.slice(0, 50).map((t, i) => (
                    <tr key={`${t.date}-${t.symbol}-${i}`} className="hover:bg-elevated/40">
                      <td className="px-4 py-2 font-mono text-secondary">{t.date}</td>
                      <td className="px-3 py-2 font-mono">
                        <span className="font-semibold text-foreground">{t.symbol}</span>
                        {t.token_symbol && (
                          <span className="ml-1.5 rounded bg-emerald-500/15 px-1 py-0.5 text-[10px] text-emerald-400">
                            {t.token_symbol}
                          </span>
                        )}
                      </td>
                      <td className="px-3 py-2">
                        <span
                          className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                            t.side === 'BUY'
                              ? 'bg-emerald-500/15 text-emerald-400'
                              : 'bg-rose-500/15 text-rose-400'
                          }`}
                        >
                          {t.side}
                        </span>
                      </td>
                      <td className="px-3 py-2 text-right font-mono">${Number(t.price).toFixed(2)}</td>
                      <td className="px-3 py-2 text-right font-mono">{Number(t.quantity).toFixed(4)}</td>
                      <td className="px-3 py-2 text-right font-mono">${Number(t.notional_usd).toFixed(2)}</td>
                      <td
                        className={`px-3 py-2 text-right font-mono ${
                          t.pnl_usd > 0
                            ? 'text-emerald-400'
                            : t.pnl_usd < 0
                            ? 'text-rose-400'
                            : 'text-muted'
                        }`}
                      >
                        {t.side === 'SELL'
                          ? `${t.pnl_usd >= 0 ? '+' : ''}$${Number(t.pnl_usd).toFixed(2)}`
                          : '--'}
                      </td>
                      <td className="px-4 py-2 text-secondary">{t.reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
