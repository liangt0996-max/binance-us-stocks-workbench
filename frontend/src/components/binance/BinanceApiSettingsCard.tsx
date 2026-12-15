import { useCallback, useEffect, useState } from 'react'
import {
  AlertTriangle,
  CheckCircle2,
  KeyRound,
  RefreshCw,
  ShieldCheck,
  Trash2,
  Wallet,
  Wifi,
} from 'lucide-react'
import {
  binanceCryptoApi,
  type CryptoConnectivityResult,
  type CryptoEnvDiagnostics,
  type CryptoLiveStatus,
  type LiveBinanceAccount,
} from '@/api/binanceCryptoApi'

export function BinanceApiSettingsCard() {
  const [status, setStatus] = useState<CryptoLiveStatus | null>(null)
  const [apiKey, setApiKey] = useState('')
  const [apiSecret, setApiSecret] = useState('')
  const [spotUrl, setSpotUrl] = useState('https://api.binance.com')
  const [fapiUrl, setFapiUrl] = useState('https://fapi.binance.com')
  const [httpProxy, setHttpProxy] = useState('')

  const [connResult, setConnResult] = useState<CryptoConnectivityResult | null>(null)
  const [account, setAccount] = useState<LiveBinanceAccount | null>(null)
  const [envDiag, setEnvDiag] = useState<CryptoEnvDiagnostics | null>(null)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null)
  const [closingKey, setClosingKey] = useState<string | null>(null)

  const loadStatus = useCallback(async () => {
    try {
      const [st, diag] = await Promise.all([binanceCryptoApi.getLiveStatus(), binanceCryptoApi.getEnvDiagnostics()])
      setEnvDiag(diag)
      setStatus(st)
      setSpotUrl(st.spot_base_url || 'https://api.binance.com')
      setFapiUrl(st.fapi_base_url || 'https://fapi.binance.com')
      setHttpProxy(st.http_proxy || '')
      if (st.configured) {
        const acct = await binanceCryptoApi.getLiveAccount()
        setAccount(acct)
      }
    } catch (err) {
      setMsg({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    }
  }, [])

  useEffect(() => {
    loadStatus()
  }, [loadStatus])

  const handleSave = async () => {
    setBusy(true)
    setMsg(null)
    try {
      const st = await binanceCryptoApi.saveLiveConfig({
        api_key: apiKey.trim() || undefined,
        api_secret: apiSecret.trim() || undefined,
        spot_base_url: spotUrl.trim(),
        fapi_base_url: fapiUrl.trim(),
        http_proxy: httpProxy.trim(),
      })
      setStatus(st)
      setApiKey('')
      setApiSecret('')
      setMsg({ kind: 'ok', text: '币安 API 配置已保存在本机（不会上传至 Git 仓库）。' })
      if (st.configured) {
        const acct = await binanceCryptoApi.getLiveAccount()
        setAccount(acct)
      }
    } catch (err) {
      setMsg({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setBusy(false)
    }
  }

  const handleLiveClose = async (symbol: string | undefined, dryRun: boolean) => {
    const label = symbol ? `实盘持仓 ${symbol}` : '全部实盘永续持仓'
    if (!dryRun && !window.confirm(`确认通过币安实盘市价单${symbol ? `平掉 ${symbol}` : '一键全平所有永续合约持仓'}？（仅减仓 Reduce-Only）`)) {
      return
    }
    setClosingKey(symbol || (dryRun ? '__ALL_DRY__' : '__ALL_LIVE__'))
    setMsg(null)
    try {
      const res = await binanceCryptoApi.closeAllLivePositions({ symbol, dry_run: dryRun })
      if (res.errors && res.errors.length > 0) {
        setMsg({ kind: 'err', text: `${label}${dryRun ? '演练' : '平仓'}部分异常：${res.errors.join('；')}` })
      } else {
        setMsg({
          kind: 'ok',
          text: `${dryRun ? '[演练 Dry-Run] ' : ''}${label}已提交 ${res.closed_count} 笔 Reduce-Only 市价平仓单。`,
        })
      }
      if (!dryRun) {
        await loadStatus()
      }
    } catch (e) {
      setMsg({ kind: 'err', text: e instanceof Error ? e.message : String(e) })
    } finally {
      setClosingKey(null)
    }
  }

  const handleClear = async () => {
    setBusy(true)
    setMsg(null)
    try {
      const st = await binanceCryptoApi.saveLiveConfig({ clear_keys: true })
      setStatus(st)
      setAccount(null)
      setMsg({ kind: 'ok', text: '已清空本机保存的币安 API Key 与 Secret。' })
    } catch (err) {
      setMsg({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setBusy(false)
    }
  }

  const handleTest = async () => {
    setBusy(true)
    setMsg(null)
    try {
      const res = await binanceCryptoApi.testLiveConnectivity()
      setConnResult(res)
    } catch (err) {
      setMsg({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setBusy(false)
    }
  }

  const handleRefreshAccount = async () => {
    setBusy(true)
    setMsg(null)
    try {
      const acct = await binanceCryptoApi.getLiveAccount()
      setAccount(acct)
    } catch (err) {
      setMsg({ kind: 'err', text: err instanceof Error ? err.message : String(err) })
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-4 rounded-lg border border-amber-500/30 bg-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <KeyRound className="h-4 w-4 text-amber-400" />
          <h3 className="text-sm font-semibold text-foreground">
            币安 API 设置与真实账户看板（现货 Spot + U 本位永续合约 Futures）
          </h3>
        </div>
        <span
          className={`inline-flex items-center gap-1 rounded px-2 py-0.5 text-[11px] font-medium ${
            status?.configured
              ? 'bg-emerald-500/15 text-emerald-400'
              : 'bg-amber-500/15 text-amber-300'
          }`}
        >
          <ShieldCheck className="h-3.5 w-3.5" />
          {status?.configured ? `已配置密钥 (${status.api_key_masked})` : '未配置 API Key'}
        </span>
      </div>

      <p className="text-xs text-secondary">
        填写你的币安 API Key / Secret（建议先勾选「只读」查看账户余额与持仓，确认无误后再开启现货/合约交易权限）。密钥仅写入本机{' '}
        <code className="rounded bg-base px-1 py-0.5 font-mono text-[11px]">backend/data_cache/binance_api_config.json</code>，绝不提交到代码仓。
      </p>

      <div className="grid grid-cols-1 gap-2.5 text-xs md:grid-cols-2">
        <label className="space-y-1">
          <span className="text-secondary">Binance API Key</span>
          <input
            type="password"
            value={apiKey}
            onChange={e => setApiKey(e.target.value)}
            placeholder={status?.configured ? `已保存 (${status.api_key_masked})，留空则保持不变` : '粘贴你的 Binance API Key'}
            className="w-full rounded border border-border bg-base px-2.5 py-1.5 font-mono text-foreground"
          />
        </label>
        <label className="space-y-1">
          <span className="text-secondary">Binance API Secret</span>
          <input
            type="password"
            value={apiSecret}
            onChange={e => setApiSecret(e.target.value)}
            placeholder={status?.configured ? '已保存，留空则保持不变' : '粘贴你的 Binance API Secret'}
            className="w-full rounded border border-border bg-base px-2.5 py-1.5 font-mono text-foreground"
          />
        </label>
        <label className="space-y-1">
          <span className="text-secondary">现货 API 地址 (Spot BaseURL)</span>
          <input
            type="text"
            value={spotUrl}
            onChange={e => setSpotUrl(e.target.value)}
            className="w-full rounded border border-border bg-base px-2.5 py-1.5 font-mono text-foreground"
          />
        </label>
        <label className="space-y-1">
          <span className="text-secondary">U 本位合约 API 地址 (Futures BaseURL)</span>
          <input
            type="text"
            value={fapiUrl}
            onChange={e => setFapiUrl(e.target.value)}
            className="w-full rounded border border-border bg-base px-2.5 py-1.5 font-mono text-foreground"
          />
        </label>
        <label className="space-y-1 md:col-span-2">
          <span className="text-secondary">可选 HTTP/HTTPS 代理（如本机直连币安受限时填写，例如 http://127.0.0.1:7890）</span>
          <input
            type="text"
            value={httpProxy}
            onChange={e => setHttpProxy(e.target.value)}
            placeholder="留空则直连"
            className="w-full rounded border border-border bg-base px-2.5 py-1.5 font-mono text-foreground"
          />
        </label>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          disabled={busy}
          onClick={handleSave}
          className="rounded-btn bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
        >
          保存 API 配置
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={handleTest}
          className="inline-flex items-center gap-1 rounded-btn border border-border bg-base px-3 py-1.5 text-xs text-foreground hover:bg-elevated disabled:opacity-50"
        >
          <Wifi className="h-3.5 w-3.5 text-sky-400" /> 测试连通性
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={handleRefreshAccount}
          className="inline-flex items-center gap-1 rounded-btn border border-border bg-base px-3 py-1.5 text-xs text-foreground hover:bg-elevated disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 text-emerald-400 ${busy ? 'animate-spin' : ''}`} /> 刷新我的币安账户
        </button>
        {status?.configured && (
          <button
            type="button"
            disabled={busy}
            onClick={handleClear}
            className="inline-flex items-center gap-1 rounded-btn border border-danger/30 px-2.5 py-1.5 text-xs text-danger hover:bg-danger/10"
          >
            <Trash2 className="h-3.5 w-3.5" /> 清空密钥
          </button>
        )}
      </div>

      {msg && (
        <div
          className={`flex items-center gap-2 rounded border px-3 py-2 text-xs ${
            msg.kind === 'ok'
              ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
              : 'border-danger/40 bg-danger/10 text-danger'
          }`}
        >
          {msg.kind === 'ok' ? <CheckCircle2 className="h-4 w-4" /> : <AlertTriangle className="h-4 w-4" />}
          <span>{msg.text}</span>
        </div>
      )}

      {connResult && (
        <div className="grid grid-cols-1 gap-2 rounded border border-border bg-base/60 p-3 text-xs sm:grid-cols-2 lg:grid-cols-3">
          {[
            ['公开行情 (vision)', connResult.public_vision_spot],
            ['现货节点', connResult.spot_endpoint],
            ['合约节点', connResult.fapi_endpoint],
            ['现货账户鉴权', connResult.auth_spot],
            ['合约账户鉴权', connResult.auth_fapi],
          ].map(([label, item]) => {
            const r = item as { ok: boolean; detail: string }
            return (
              <div key={label as string} className="rounded border border-border/60 bg-surface p-2">
                <div className="flex items-center justify-between">
                  <span className="font-medium text-foreground">{label as string}</span>
                  <span className={r.ok ? 'text-emerald-400' : 'text-amber-400'}>
                    {r.ok ? '正常' : '未通'}
                  </span>
                </div>
                <p className="mt-1 text-[11px] text-secondary">{r.detail}</p>
              </div>
            )
          })}
        </div>
      )}

      {account && (
        <div className="space-y-3 rounded-lg border border-border bg-base/40 p-3">
          <div className="flex items-center gap-2 text-xs font-semibold text-foreground">
            <Wallet className="h-4 w-4 text-emerald-400" />
            我的币安真实账户概览
          </div>
          {account.errors.length > 0 && (
            <div className="rounded border border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-[11px] text-amber-300">
              {account.errors.join('；')}
            </div>
          )}

          {account.futures_summary && (
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 text-xs">
              <div className="rounded border border-border bg-surface p-2">
                <div className="text-[11px] text-secondary">合约钱包余额</div>
                <div className="mt-0.5 font-mono font-semibold text-foreground">
                  {account.futures_summary.total_wallet_balance} USDT
                </div>
              </div>
              <div className="rounded border border-border bg-surface p-2">
                <div className="text-[11px] text-secondary">合约保证金权益</div>
                <div className="mt-0.5 font-mono font-semibold text-foreground">
                  {account.futures_summary.total_margin_balance} USDT
                </div>
              </div>
              <div className="rounded border border-border bg-surface p-2">
                <div className="text-[11px] text-secondary">合约可用保证金</div>
                <div className="mt-0.5 font-mono font-semibold text-foreground">
                  {account.futures_summary.available_balance} USDT
                </div>
              </div>
              <div className="rounded border border-border bg-surface p-2">
                <div className="text-[11px] text-secondary">合约未实现盈亏</div>
                <div
                  className={`mt-0.5 font-mono font-semibold ${
                    account.futures_summary.total_unrealized_profit >= 0 ? 'text-emerald-400' : 'text-rose-400'
                  }`}
                >
                  {account.futures_summary.total_unrealized_profit >= 0 ? '+' : ''}
                  {account.futures_summary.total_unrealized_profit} USDT
                </div>
              </div>
            </div>
          )}

          {account.futures_positions.length > 0 && (
            <div className="overflow-x-auto">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <div className="text-[11px] font-medium text-secondary">
                  U 本位永续合约持仓（{account.futures_positions.length}）
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    data-testid="live-close-all-dry-btn"
                    onClick={() => handleLiveClose(undefined, true)}
                    disabled={closingKey !== null}
                    className="rounded border border-sky-700/60 bg-sky-950/40 px-2.5 py-1 text-[11px] text-sky-200 hover:bg-sky-900/50 disabled:opacity-50"
                  >
                    {closingKey === '__ALL_DRY__' ? '演练中...' : '演练全平 (Dry-Run)'}
                  </button>
                  <button
                    type="button"
                    data-testid="live-close-all-btn"
                    onClick={() => handleLiveClose(undefined, false)}
                    disabled={closingKey !== null}
                    className="rounded border border-rose-700/70 bg-rose-600/85 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-rose-500 disabled:opacity-50"
                  >
                    {closingKey === '__ALL_LIVE__' ? '平仓中...' : '实盘一键全平'}
                  </button>
                </div>
              </div>
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-border text-secondary">
                    <th className="py-1">币种</th>
                    <th className="py-1">方向/杠杆</th>
                    <th className="py-1">数量</th>
                    <th className="py-1">开仓/标记价</th>
                    <th className="py-1">强平价</th>
                    <th className="py-1 text-right">浮动盈亏</th>
                    <th className="py-1 text-right">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {account.futures_positions.map(p => (
                    <tr key={p.symbol} className="border-b border-border/40">
                      <td className="py-1 font-mono text-foreground">{p.symbol}</td>
                      <td className="py-1">
                        <span
                          className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                            p.side === 'LONG' ? 'bg-emerald-500/15 text-emerald-400' : 'bg-rose-500/15 text-rose-400'
                          }`}
                        >
                          {p.side} {p.leverage}x
                        </span>
                      </td>
                      <td className="py-1 font-mono text-secondary">{p.qty}</td>
                      <td className="py-1 font-mono text-secondary">
                        {p.entry_price} / {p.mark_price}
                      </td>
                      <td className="py-1 font-mono text-amber-300">{p.liquidation_price}</td>
                      <td
                        className={`py-1 text-right font-mono ${
                          p.unrealized_pnl >= 0 ? 'text-emerald-400' : 'text-rose-400'
                        }`}
                      >
                        {p.unrealized_pnl >= 0 ? '+' : ''}
                        {p.unrealized_pnl} U
                      </td>
                      <td className="py-1 text-right">
                        <button
                          type="button"
                          onClick={() => handleLiveClose(p.symbol, false)}
                          disabled={closingKey !== null}
                          className="rounded border border-rose-700/60 px-2 py-0.5 text-[11px] text-rose-300 hover:bg-rose-950/50 disabled:opacity-50"
                        >
                          {closingKey === p.symbol ? '平仓中...' : '平仓'}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {account.spot_balances.length > 0 && (
            <div>
              <div className="mb-1 text-[11px] font-medium text-secondary">
                现货非零资产（前 {account.spot_balances.length} 项）
              </div>
              <div className="flex flex-wrap gap-2">
                {account.spot_balances.slice(0, 12).map(b => (
                  <span
                    key={b.asset}
                    className="rounded border border-border bg-surface px-2 py-1 font-mono text-[11px] text-foreground"
                  >
                    {b.asset}: {b.total}
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {envDiag && (
        <div className="rounded-lg border border-border bg-base/50 p-3 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-semibold text-foreground">
              原生 Python 后端运行环境自检（零 Pyodide 浏览器依赖）
            </span>
            <span className="rounded bg-emerald-500/15 px-2 py-0.5 text-[11px] font-medium text-emerald-400">
              Python {envDiag.python_version} · {envDiag.registered_factors} 个因子就绪
            </span>
          </div>
          <div className="mt-2 grid grid-cols-1 gap-1.5 text-[11px] text-secondary sm:grid-cols-3">
            <div>
              原包完整性：{envDiag.frameworks_intact ? '6/6 原封完好' : '部分缺失'}
            </div>
            <div>
              本地缓存目录：{envDiag.cache_writable ? '可读写' : '不可写'}
            </div>
            <div>
              一键启动脚本：{envDiag.launcher_scripts_present ? 'start_local.sh / .bat 就绪' : '未检测到'}
            </div>
          </div>
          <p className="mt-1.5 text-[11px] text-muted">{envDiag.local_launch_hint}</p>
        </div>
      )}
    </div>
  )
}
