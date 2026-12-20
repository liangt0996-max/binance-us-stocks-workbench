import React, { useEffect, useMemo, useState } from 'react'
import { Loader2, RefreshCw, X } from 'lucide-react'
import {
  binanceCryptoApi,
  type CryptoPositionReviewResponse,
} from '../../api/binanceCryptoApi'

interface Props {
  open: boolean
  accountId: string
  accountName: string
  symbol: string
  onClose: () => void
}

export const PositionKlineReviewModal: React.FC<Props> = ({
  open,
  accountId,
  accountName,
  symbol,
  onClose,
}) => {
  const [interval, setInterval] = useState<'1h' | '4h' | '1d'>('1h')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [data, setData] = useState<CryptoPositionReviewResponse | null>(null)
  const [hoverIdx, setHoverIdx] = useState<number | null>(null)

  const loadReview = async (iv: '1h' | '4h' | '1d') => {
    setLoading(true)
    setError(null)
    try {
      const res = await binanceCryptoApi.getPositionReview(accountId, symbol, iv, 72)
      setData(res)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (!open || !symbol) return
    setHoverIdx(null)
    void loadReview(interval)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, accountId, symbol, interval])

  // Map each trade to the nearest candle index on the x-axis
  const tradeMarkers = useMemo(() => {
    if (!data || !data.bars.length || !data.trades.length) return []
    const barTs = data.bars.map(b => Date.parse(b.time.replace(' ', 'T') + ':00Z'))
    const markers: Array<{
      idx: number
      side: string
      price: number
      time: string
      notional_usdt: number
      realized_pnl_usdt: number
      note: string
    }> = []
    for (const tr of data.trades) {
      const tMs = Date.parse(tr.time.replace(' UTC', 'Z').replace(' ', 'T'))
      if (!Number.isFinite(tMs)) continue
      let bestIdx = 0
      let bestDiff = Infinity
      for (let i = 0; i < barTs.length; i++) {
        const diff = Math.abs(barTs[i] - tMs)
        if (diff < bestDiff) {
          bestDiff = diff
          bestIdx = i
        }
      }
      // Only plot markers within 48h of chart window
      if (bestDiff <= 48 * 3600 * 1000) {
        markers.push({
          idx: bestIdx,
          side: tr.side,
          price: tr.price,
          time: tr.time,
          notional_usdt: tr.notional_usdt,
          realized_pnl_usdt: tr.realized_pnl_usdt,
          note: tr.note || '',
        })
      }
    }
    return markers
  }, [data])

  if (!open) return null

  const bars = data?.bars || []
  const pos = data?.position || null
  const trades = data?.trades || []

  const W = 820
  const H = 290
  const PAD_L = 14
  const PAD_R = 68
  const PAD_T = 18
  const PAD_B = 26
  const plotW = W - PAD_L - PAD_R
  const plotH = H - PAD_T - PAD_B

  let minP = Infinity
  let maxP = -Infinity
  for (const b of bars) {
    if (b.low < minP) minP = b.low
    if (b.high > maxP) maxP = b.high
  }
  if (pos && pos.avg_entry > 0) {
    if (pos.avg_entry < minP) minP = pos.avg_entry
    if (pos.avg_entry > maxP) maxP = pos.avg_entry
  }
  for (const m of tradeMarkers) {
    if (m.price < minP) minP = m.price
    if (m.price > maxP) maxP = m.price
  }
  if (!Number.isFinite(minP) || !Number.isFinite(maxP) || maxP <= minP) {
    minP = 0
    maxP = 1
  } else {
    const pad = (maxP - minP) * 0.08
    minP = Math.max(0, minP - pad)
    maxP = maxP + pad
  }

  const xAt = (i: number) => PAD_L + ((i + 0.5) / Math.max(1, bars.length)) * plotW
  const yAt = (p: number) => PAD_T + ((maxP - p) / Math.max(1e-9, maxP - minP)) * plotH
  const candleW = Math.max(3, Math.min(10, (plotW / Math.max(1, bars.length)) * 0.65))
  const hoveredBar = hoverIdx !== null && bars[hoverIdx] ? bars[hoverIdx] : bars[bars.length - 1] || null

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 backdrop-blur-sm p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-4xl rounded-2xl border border-slate-700/80 bg-slate-900 shadow-2xl overflow-hidden"
        onClick={e => e.stopPropagation()}
      >
        <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-b border-slate-800 bg-slate-950/60">
          <div className="flex flex-wrap items-center gap-2.5">
            <span className="text-sm font-semibold text-white font-mono">{symbol}</span>
            <span className="text-xs px-2 py-0.5 rounded-full border border-slate-700 bg-slate-900 text-slate-300">
              {accountName}
            </span>
            {pos && (
              <span
                className={`text-xs px-2 py-0.5 rounded-full font-mono ${
                  pos.side === 'LONG'
                    ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40'
                    : 'bg-rose-500/20 text-rose-300 border border-rose-500/40'
                }`}
              >
                {pos.side} · 均价 {pos.avg_entry} · 浮盈 {pos.unrealized_pnl_usdt >= 0 ? '+' : ''}
                {pos.unrealized_pnl_usdt.toFixed(2)} ({pos.unrealized_pnl_pct >= 0 ? '+' : ''}
                {pos.unrealized_pnl_pct.toFixed(2)}%)
              </span>
            )}
          </div>
          <div className="flex items-center gap-2">
            <div className="inline-flex rounded-lg border border-slate-800 bg-slate-950 p-0.5 text-xs">
              {(['1h', '4h', '1d'] as const).map(iv => (
                <button
                  key={iv}
                  type="button"
                  onClick={() => setInterval(iv)}
                  className={`px-2.5 py-1 rounded-md font-mono ${
                    interval === iv ? 'bg-emerald-600/30 text-emerald-200 font-semibold' : 'text-slate-400 hover:text-white'
                  }`}
                >
                  {iv.toUpperCase()}
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={() => loadReview(interval)}
              disabled={loading}
              className="p-1.5 rounded-lg border border-slate-700 text-slate-300 hover:bg-slate-800 disabled:opacity-50"
              title="刷新K线"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            </button>
            <button
              type="button"
              onClick={onClose}
              className="p-1.5 rounded-lg border border-slate-700 text-slate-300 hover:bg-slate-800"
              title="关闭"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        <div className="p-5 space-y-4 max-h-[82vh] overflow-y-auto">
          {error && (
            <div className="rounded-lg border border-rose-500/40 bg-rose-950/30 px-3 py-2 text-xs text-rose-200">
              {error}
            </div>
          )}

          {hoveredBar && (
            <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] font-mono text-slate-300 bg-slate-950/70 border border-slate-800 rounded-lg px-3 py-1.5">
              <div className="flex flex-wrap items-center gap-3">
                <span className="text-slate-400">{hoveredBar.time} UTC</span>
                <span>O <b className="text-white">{hoveredBar.open}</b></span>
                <span>H <b className="text-emerald-300">{hoveredBar.high}</b></span>
                <span>L <b className="text-rose-300">{hoveredBar.low}</b></span>
                <span>C <b className="text-white">{hoveredBar.close}</b></span>
              </div>
              <div className="text-slate-400">
                数据源: <span className="text-sky-300">{data?.source || '-'}</span> · ▲ 买入 / ▼ 卖出
              </div>
            </div>
          )}

          <div className="rounded-xl border border-slate-800 bg-slate-950/80 p-2 relative min-h-[295px] flex items-center justify-center">
            {loading && !bars.length ? (
              <div className="flex items-center gap-2 text-xs text-slate-400">
                <Loader2 className="w-4 h-4 animate-spin text-emerald-400" />
                正在拉取 {symbol} 实盘 K 线与成交点位...
              </div>
            ) : !bars.length ? (
              <div className="text-xs text-slate-400">暂无该交易对的 K 线数据</div>
            ) : (
              <svg
                viewBox={`0 0 ${W} ${H}`}
                className="w-full h-auto select-none"
                onMouseLeave={() => setHoverIdx(null)}
              >
                {/* Horizontal price grid */}
                {[0, 0.25, 0.5, 0.75, 1].map(frac => {
                  const p = maxP - frac * (maxP - minP)
                  const y = PAD_T + frac * plotH
                  return (
                    <g key={frac}>
                      <line x1={PAD_L} x2={W - PAD_R} y1={y} y2={y} stroke="#1e293b" strokeWidth={1} />
                      <text x={W - PAD_R + 6} y={y + 3} fill="#94a3b8" fontSize={10} fontFamily="monospace">
                        {p >= 100 ? p.toFixed(2) : p >= 1 ? p.toFixed(4) : p.toFixed(6)}
                      </text>
                    </g>
                  )
                })}

                {/* Position Avg Entry Line */}
                {pos && pos.avg_entry > 0 && (
                  <g>
                    <line
                      x1={PAD_L}
                      x2={W - PAD_R}
                      y1={yAt(pos.avg_entry)}
                      y2={yAt(pos.avg_entry)}
                      stroke="#f59e0b"
                      strokeDasharray="4 4"
                      strokeWidth={1.2}
                    />
                    <text
                      x={PAD_L + 4}
                      y={Math.max(PAD_T + 10, yAt(pos.avg_entry) - 4)}
                      fill="#fbbf24"
                      fontSize={10}
                      fontFamily="monospace"
                    >
                      持仓均价 {pos.avg_entry}
                    </text>
                  </g>
                )}

                {/* Candlesticks */}
                {bars.map((b, i) => {
                  const x = xAt(i)
                  const isUp = b.close >= b.open
                  const color = isUp ? '#10b981' : '#f43f5e'
                  const yOpen = yAt(b.open)
                  const yClose = yAt(b.close)
                  const bodyY = Math.min(yOpen, yClose)
                  const bodyH = Math.max(1.2, Math.abs(yClose - yOpen))
                  return (
                    <g key={i} onMouseEnter={() => setHoverIdx(i)}>
                      <rect
                        x={x - candleW}
                        y={PAD_T}
                        width={candleW * 2}
                        height={plotH}
                        fill={hoverIdx === i ? 'rgba(148,163,184,0.08)' : 'transparent'}
                      />
                      <line x1={x} x2={x} y1={yAt(b.high)} y2={yAt(b.low)} stroke={color} strokeWidth={1} />
                      <rect
                        x={x - candleW / 2}
                        y={bodyY}
                        width={candleW}
                        height={bodyH}
                        fill={color}
                      />
                    </g>
                  )
                })}

                {/* Trade Buy/Sell Markers */}
                {tradeMarkers.map((m, idx) => {
                  const x = xAt(m.idx)
                  const y = yAt(m.price)
                  const isBuy = m.side === 'BUY'
                  return (
                    <g key={idx}>
                      <circle cx={x} cy={y} r={4.5} fill={isBuy ? '#10b981' : '#f43f5e'} stroke="#0f172a" strokeWidth={1.5} />
                      <text
                        x={x}
                        y={isBuy ? y + 15 : y - 9}
                        textAnchor="middle"
                        fill={isBuy ? '#34d399' : '#fb7185'}
                        fontSize={10}
                        fontWeight="bold"
                      >
                        {isBuy ? '▲B' : '▼S'}
                      </text>
                    </g>
                  )
                })}

                {/* X-axis sparse timestamps */}
                {bars.map((b, i) => {
                  const step = Math.max(1, Math.floor(bars.length / 6))
                  if (i % step !== 0 && i !== bars.length - 1) return null
                  return (
                    <text
                      key={`t-${i}`}
                      x={xAt(i)}
                      y={H - 6}
                      textAnchor="middle"
                      fill="#64748b"
                      fontSize={9.5}
                      fontFamily="monospace"
                    >
                      {b.time.slice(5)}
                    </text>
                  )
                })}
              </svg>
            )}
          </div>

          {/* Matching Account Trades for this Symbol */}
          <div className="space-y-2">
            <div className="text-xs font-semibold text-slate-200">
              本子账户 {symbol} 成交复盘明细（{trades.length} 笔）
            </div>
            {trades.length === 0 ? (
              <div className="text-xs text-slate-500 py-3 text-center border border-slate-800/80 rounded-lg">
                该交易对暂无成交记录
              </div>
            ) : (
              <div className="overflow-x-auto rounded-lg border border-slate-800">
                <table className="w-full text-xs">
                  <thead className="bg-slate-950/70 text-slate-400">
                    <tr>
                      <th className="py-2 px-3 text-left">时间</th>
                      <th className="py-2 px-3 text-left">方向</th>
                      <th className="py-2 px-3 text-right">成交价</th>
                      <th className="py-2 px-3 text-right">名义金额</th>
                      <th className="py-2 px-3 text-right">已实现盈亏</th>
                      <th className="py-2 px-3 text-left">来源备注</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {trades.slice(0, 20).map(tr => (
                      <tr key={tr.id} className="hover:bg-slate-800/30">
                        <td className="py-1.5 px-3 font-mono text-slate-300">{tr.time}</td>
                        <td className="py-1.5 px-3">
                          <span className={tr.side === 'BUY' ? 'text-emerald-400 font-semibold' : 'text-rose-400 font-semibold'}>
                            {tr.side}
                          </span>
                        </td>
                        <td className="py-1.5 px-3 text-right font-mono text-white">{tr.price}</td>
                        <td className="py-1.5 px-3 text-right font-mono text-slate-200">${tr.notional_usdt.toFixed(2)}</td>
                        <td className={`py-1.5 px-3 text-right font-mono ${tr.realized_pnl_usdt >= 0 ? 'text-emerald-400' : 'text-rose-400'}`}>
                          {tr.realized_pnl_usdt >= 0 ? '+' : ''}{tr.realized_pnl_usdt.toFixed(2)}
                        </td>
                        <td className="py-1.5 px-3 text-slate-400 truncate max-w-[260px]" title={tr.note}>{tr.note || '-'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
