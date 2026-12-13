import { useState, useRef } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import {
  Code2,
  Play,
  Upload,
  Trash2,
  Sparkles,
  ArrowUpRight,
  ShieldCheck,
  Loader2,
  CheckCircle2,
  AlertCircle,
} from 'lucide-react'
import {
  binanceApi,
  type USStrategyMeta,
  type USStrategyRunResult,
} from '@/lib/binanceApi'

export function USStrategyImportPanel() {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const fileInputRef = useRef<HTMLInputElement>(null)

  const [code, setCode] = useState('')
  const [filename, setFilename] = useState('')
  const [showEditor, setShowEditor] = useState(false)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [runResult, setRunResult] = useState<USStrategyRunResult | null>(null)
  const [notice, setNotice] = useState<{ type: 'ok' | 'err'; text: string } | null>(null)

  const listQuery = useQuery({
    queryKey: ['binance', 'us-strategies'],
    queryFn: binanceApi.listUSStrategies,
  })

  const uniQuery = useQuery({
    queryKey: ['binance', 'tokenized-universe'],
    queryFn: () => binanceApi.getTokenizedUniverse(),
  })

  const loadTemplateMut = useMutation({
    mutationFn: binanceApi.getUSStrategyTemplate,
    onSuccess: data => {
      setCode(data.code)
      setFilename(data.filename)
      setShowEditor(true)
      setNotice({ type: 'ok', text: '已载入币安 24×7 美股代币 Python 策略模板，可直接修改或一键导入' })
    },
  })

  const importMut = useMutation({
    mutationFn: () => binanceApi.importUSStrategy({ code, filename: filename || undefined }),
    onSuccess: data => {
      void qc.invalidateQueries({ queryKey: ['binance', 'us-strategies'] })
      setSelectedId(data.strategy.id)
      setShowEditor(false)
      setNotice({ type: 'ok', text: `策略「${data.strategy.name}」已通过 AST 安全校验并成功导入` })
    },
    onError: (err: Error) => {
      setNotice({ type: 'err', text: err.message })
    },
  })

  const deleteMut = useMutation({
    mutationFn: (id: string) => binanceApi.deleteUSStrategy(id),
    onSuccess: (_, id) => {
      void qc.invalidateQueries({ queryKey: ['binance', 'us-strategies'] })
      if (selectedId === id) setSelectedId(null)
      if (runResult?.strategy_id === id) setRunResult(null)
      setNotice({ type: 'ok', text: `已删除策略 ${id}` })
    },
  })

  const runMut = useMutation({
    mutationFn: (id: string) => binanceApi.runUSStrategy(id, { days: 60 }),
    onSuccess: data => {
      setRunResult(data)
      setSelectedId(data.strategy_id)
      setNotice({
        type: 'ok',
        text: `选股完成：扫描 ${data.universe_count} 只 24×7 美股代币，命中 ${data.signal_count} 个信号（耗时 ${data.elapsed_ms}ms）`,
      })
    },
    onError: (err: Error) => {
      setNotice({ type: 'err', text: `运行失败：${err.message}` })
    },
  })

  const dryRunOrderMut = useMutation({
    mutationFn: (sig: {
      strategy_name: string
      symbol: string
      side: 'BUY' | 'SELL'
      notional_usd: number
      reason: string
      force_dry_run: boolean
    }) => binanceApi.triggerAutoTrade(sig),
    onSuccess: res => {
      setNotice({
        type: res.status === 'REJECTED' || res.status === 'ERROR' ? 'err' : 'ok',
        text: `[${res.status}] ${res.symbol} ${res.side}: ${res.message}`,
      })
    },
    onError: (err: Error) => {
      setNotice({ type: 'err', text: err.message })
    },
  })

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

  const strategies: USStrategyMeta[] = listQuery.data?.items || []

  return (
    <div className="space-y-4">
      {/* 顶部说明与快捷操作栏 */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-surface p-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <span className="inline-flex items-center rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-400">
              币安美股代币 · 24×7 全天候
            </span>
            <span className="text-xs text-muted">
              当前可交易代币池：{uniQuery.data?.total ?? 45} 只（USDC 结算 · 碎股 · 零佣金）
            </span>
          </div>
          <p className="text-xs text-secondary">
            导入你的自研 Python 美股策略（定义 <code className="text-foreground">META</code> 与{' '}
            <code className="text-foreground">generate_signals(market_data, params, context)</code>），一键选股并直连模拟盘或币安代币实盘。
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <input
            ref={fileInputRef}
            type="file"
            accept=".py"
            className="hidden"
            onChange={handleFileUpload}
          />
          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-border bg-elevated px-3 text-xs font-medium text-foreground hover:border-emerald-500/50"
          >
            <Upload className="h-3.5 w-3.5" />
            上传 .py 策略
          </button>
          <button
            type="button"
            onClick={() => loadTemplateMut.mutate()}
            disabled={loadTemplateMut.isPending}
            className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-border bg-elevated px-3 text-xs font-medium text-secondary hover:text-foreground"
          >
            <Sparkles className="h-3.5 w-3.5 text-emerald-400" />
            载入标准模板
          </button>
          <button
            type="button"
            onClick={() => setShowEditor(v => !v)}
            className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-emerald-500 px-3 text-xs font-semibold text-black hover:bg-emerald-400"
          >
            <Code2 className="h-3.5 w-3.5" />
            {showEditor ? '收起编辑器' : '粘贴/编写策略'}
          </button>
        </div>
      </div>

      {/* 提示消息 */}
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

      {/* 策略导入编辑器 */}
      {showEditor && (
        <div className="space-y-3 rounded-xl border border-border bg-surface p-4">
          <div className="flex items-center justify-between gap-2">
            <div className="text-xs font-semibold text-foreground">
              Python 美股策略代码 {filename ? `(${filename})` : ''}
            </div>
            <button
              type="button"
              onClick={() => importMut.mutate()}
              disabled={importMut.isPending || !code.trim()}
              className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-emerald-500 px-4 text-xs font-semibold text-black disabled:opacity-50"
            >
              {importMut.isPending && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              校验并导入策略
            </button>
          </div>
          <textarea
            value={code}
            onChange={e => setCode(e.target.value)}
            rows={14}
            spellCheck={false}
            placeholder="在此粘贴你的 Python 策略源码，或点击上方「上传 .py 策略」/「载入标准模板」..."
            className="w-full rounded-lg border border-border bg-black p-3 font-mono text-xs leading-5 text-emerald-100 focus:border-emerald-500/60 focus:outline-none"
          />
        </div>
      )}

      {/* 已导入策略列表 */}
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
        {strategies.length === 0 ? (
          <div className="col-span-full rounded-xl border border-dashed border-border bg-surface/50 p-8 text-center">
            <Code2 className="mx-auto mb-2 h-8 w-8 text-muted" />
            <p className="text-sm font-medium text-foreground">还没有导入自定义 Python 美股策略</p>
            <p className="mt-1 text-xs text-muted">
              点击上方「载入标准模板」快速体验，或直接上传你的 <code className="text-secondary">.py</code> 策略文件。
            </p>
          </div>
        ) : (
          strategies.map(st => {
            const active = selectedId === st.id
            const running = runMut.isPending && runMut.variables === st.id
            return (
              <div
                key={st.id}
                className={`flex flex-col justify-between rounded-xl border p-4 transition-colors ${
                  active
                    ? 'border-emerald-500/60 bg-emerald-500/5'
                    : 'border-border bg-surface hover:border-border/80'
                }`}
              >
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <h3 className="text-sm font-semibold text-foreground">{st.name}</h3>
                      <p className="font-mono text-[11px] text-muted">
                        {st.id} · v{st.version} · {st.timeframe}
                      </p>
                    </div>
                    <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-medium text-emerald-400">
                      24×7 代币
                    </span>
                  </div>
                  <p className="mt-2 line-clamp-2 text-xs text-secondary">
                    {st.description || '自研 Python 美股代币交易策略'}
                  </p>
                </div>

                <div className="mt-4 flex items-center justify-between gap-2 border-t border-border/60 pt-3">
                  <button
                    type="button"
                    onClick={() => runMut.mutate(st.id)}
                    disabled={runMut.isPending}
                    className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-emerald-500 px-3 text-xs font-semibold text-black hover:bg-emerald-400 disabled:opacity-50"
                  >
                    {running ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
                    运行选股
                  </button>
                  <button
                    type="button"
                    onClick={() => deleteMut.mutate(st.id)}
                    title="删除策略"
                    className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-border text-muted hover:border-rose-500/50 hover:text-rose-400"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            )
          })
        )}
      </div>

      {/* 选股信号结果表 */}
      {runResult && (
        <div className="rounded-xl border border-border bg-surface">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
            <div className="flex items-center gap-2">
              <span className="text-sm font-semibold text-foreground">
                选股结果：{runResult.strategy_name}
              </span>
              <span className="rounded-full bg-elevated px-2 py-0.5 font-mono text-[11px] text-secondary">
                命中 {runResult.signal_count} / {runResult.universe_count} 只
              </span>
            </div>
            <span className="text-xs text-muted">耗时 {runResult.elapsed_ms} ms · USDC 24×7 结算</span>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-border/60 text-[11px] text-muted">
                <tr>
                  <th className="px-4 py-2.5">美股 / 币安代币</th>
                  <th className="px-3 py-2.5">方向</th>
                  <th className="px-3 py-2.5 text-right">参考价</th>
                  <th className="px-3 py-2.5 text-right">评分</th>
                  <th className="px-3 py-2.5 text-right">建议金额</th>
                  <th className="px-3 py-2.5">信号理由</th>
                  <th className="px-4 py-2.5 text-right">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/40">
                {runResult.signals.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="px-4 py-6 text-center text-muted">
                      当前参数下无命中标的
                    </td>
                  </tr>
                ) : (
                  runResult.signals.map(sig => (
                    <tr key={`${sig.symbol}-${sig.side}`} className="hover:bg-elevated/40">
                      <td className="px-4 py-2.5">
                        <div className="flex items-center gap-2">
                          <span className="font-mono font-semibold text-foreground">{sig.symbol}</span>
                          <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 font-mono text-[10px] text-emerald-400">
                            {sig.token_symbol}
                          </span>
                        </div>
                        <div className="text-[11px] text-muted">{sig.name}</div>
                      </td>
                      <td className="px-3 py-2.5">
                        <span
                          className={`rounded px-1.5 py-0.5 font-mono text-[11px] font-semibold ${
                            sig.side === 'BUY'
                              ? 'bg-emerald-500/15 text-emerald-400'
                              : 'bg-rose-500/15 text-rose-400'
                          }`}
                        >
                          {sig.side}
                        </span>
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono text-foreground">
                        {sig.price != null ? `$${sig.price.toFixed(2)}` : '--'}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono text-emerald-400">
                        {sig.score != null ? sig.score.toFixed(2) : '--'}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono text-foreground">
                        ${sig.notional_usd.toFixed(0)} USDC
                      </td>
                      <td className="max-w-xs truncate px-3 py-2.5 text-secondary" title={sig.reason}>
                        {sig.reason}
                      </td>
                      <td className="px-4 py-2.5 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() =>
                              dryRunOrderMut.mutate({
                                strategy_name: runResult.strategy_id,
                                symbol: sig.symbol,
                                side: sig.side === 'SELL' ? 'SELL' : 'BUY',
                                notional_usd: sig.notional_usd,
                                reason: sig.reason,
                                force_dry_run: true,
                              })
                            }
                            className="inline-flex h-7 items-center gap-1 rounded border border-border bg-elevated px-2 text-[11px] text-secondary hover:text-foreground"
                          >
                            <ShieldCheck className="h-3 w-3 text-emerald-400" />
                            模拟下单
                          </button>
                          <button
                            type="button"
                            onClick={() => navigate(`/trade?symbol=${encodeURIComponent(sig.symbol)}`)}
                            className="inline-flex h-7 items-center gap-1 rounded bg-emerald-500/15 px-2 text-[11px] font-medium text-emerald-400 hover:bg-emerald-500/25"
                          >
                            去交易台
                            <ArrowUpRight className="h-3 w-3" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}
