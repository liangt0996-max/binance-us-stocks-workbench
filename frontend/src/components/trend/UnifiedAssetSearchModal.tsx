import { useEffect, useMemo, useRef, useState } from 'react'
import { Search, X } from 'lucide-react'
import {
  searchUnifiedAssets,
  type AssetSearchScope,
  type UnifiedAssetItem,
} from '@/lib/assetCatalog'
import { cn } from '@/lib/cn'

interface UnifiedAssetSearchModalProps {
  open: boolean
  onClose: () => void
  onSelect: (item: UnifiedAssetItem) => void
}

const SCOPES: Array<{ id: AssetSearchScope; label: string }> = [
  { id: 'all', label: '全部' },
  { id: 'stock-products', label: '美股 · 代币 · 永续' },
  { id: 'us', label: '美股现货' },
  { id: 'xstock', label: '股票代币' },
  { id: 'perp', label: '股票永续' },
  { id: 'crypto', label: '加密现货' },
]

const BADGE_STYLE: Record<UnifiedAssetItem['market'], string> = {
  us: 'border-sky-500/40 bg-sky-500/15 text-sky-300',
  xstock: 'border-violet-500/40 bg-violet-500/15 text-violet-300',
  perp: 'border-amber-500/40 bg-amber-500/15 text-amber-300',
  crypto: 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300',
}

export function UnifiedAssetSearchModal({
  open,
  onClose,
  onSelect,
}: UnifiedAssetSearchModalProps) {
  const [query, setQuery] = useState('')
  const [scope, setScope] = useState<AssetSearchScope>('all')
  const [activeIdx, setActiveIdx] = useState(0)
  const inputRef = useRef<HTMLInputElement>(null)

  const results = useMemo(() => searchUnifiedAssets(query, scope, 30), [query, scope])

  useEffect(() => {
    if (open) {
      setActiveIdx(0)
      setTimeout(() => inputRef.current?.focus(), 20)
    } else {
      setQuery('')
    }
  }, [open])

  useEffect(() => {
    setActiveIdx(0)
  }, [query, scope])

  if (!open) return null

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Escape') {
      e.preventDefault()
      onClose()
    } else if (e.key === 'ArrowDown') {
      e.preventDefault()
      setActiveIdx(i => Math.min(results.length - 1, i + 1))
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActiveIdx(i => Math.max(0, i - 1))
    } else if (e.key === 'Enter') {
      e.preventDefault()
      const picked = results[activeIdx]
      if (picked) {
        onSelect(picked)
        onClose()
      } else if (query.trim()) {
        const clean = query.trim().toUpperCase()
        const isCrypto = clean.endsWith('USDT')
        onSelect({
          id: `${isCrypto ? 'crypto' : 'us'}:${clean}`,
          symbol: clean,
          market: isCrypto ? 'crypto' : 'us',
          name: clean,
          venue: isCrypto ? 'Binance Spot' : 'US Equity',
          productLabel: isCrypto ? '加密现货' : '美股现货',
        })
        onClose()
      }
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/70 px-4 pt-16 backdrop-blur-sm"
      onMouseDown={e => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div
        className="flex w-full max-w-2xl flex-col overflow-hidden rounded-xl border border-border bg-surface shadow-2xl"
        onKeyDown={handleKeyDown}
      >
        {/* Search Input Header */}
        <div className="flex items-center gap-2.5 border-b border-border px-4 py-3">
          <Search className="h-4 w-4 shrink-0 text-accent" />
          <input
            ref={inputRef}
            value={query}
            onChange={e => setQuery(e.target.value)}
            placeholder="搜「英伟达」「NVDA」「TSLA」「BTC」同时区分美股现货 / 股票代币 / 股票永续..."
            className="flex-1 bg-transparent text-sm text-foreground outline-none placeholder:text-muted"
          />
          <kbd className="hidden rounded border border-border bg-elevated px-1.5 py-0.5 font-mono text-[10px] text-secondary sm:inline">
            Esc
          </kbd>
          <button
            type="button"
            onClick={onClose}
            className="rounded-md p-1 text-secondary hover:bg-elevated hover:text-foreground"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Scope Filter Pills */}
        <div className="flex flex-wrap items-center gap-1.5 border-b border-border bg-base/50 px-4 py-2">
          {SCOPES.map(s => (
            <button
              key={s.id}
              type="button"
              onClick={() => setScope(s.id)}
              className={cn(
                'rounded-md px-2.5 py-1 text-[11px] font-medium transition',
                scope === s.id
                  ? 'bg-accent/20 text-accent ring-1 ring-accent/40'
                  : 'text-secondary hover:bg-elevated hover:text-foreground',
              )}
            >
              {s.label}
            </button>
          ))}
        </div>

        {/* Matched Asset Rows */}
        <div className="max-h-[420px] overflow-y-auto divide-y divide-border/50">
          {results.length === 0 ? (
            <div className="px-4 py-8 text-center text-xs text-secondary">
              未找到预设资产，按 Enter 直接查询代码 <strong className="font-mono text-foreground">{query.toUpperCase()}</strong>
            </div>
          ) : (
            results.map((item, idx) => (
              <button
                key={item.id}
                type="button"
                onClick={() => {
                  onSelect(item)
                  onClose()
                }}
                onMouseEnter={() => setActiveIdx(idx)}
                className={cn(
                  'flex w-full items-center justify-between gap-3 px-4 py-2.5 text-left transition',
                  idx === activeIdx ? 'bg-accent/12' : 'hover:bg-elevated/60',
                )}
              >
                <div className="flex min-w-0 items-center gap-3">
                  <span className="w-28 shrink-0 font-mono text-xs font-bold text-foreground">
                    {item.symbol}
                  </span>
                  <span className="truncate text-xs text-secondary">{item.name}</span>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <span className="font-mono text-[10.5px] text-muted">{item.venue}</span>
                  <span
                    className={cn(
                      'rounded border px-1.5 py-0.5 text-[10px] font-medium',
                      BADGE_STYLE[item.market],
                    )}
                  >
                    {item.productLabel}
                  </span>
                </div>
              </button>
            ))
          )}
        </div>
      </div>
    </div>
  )
}
