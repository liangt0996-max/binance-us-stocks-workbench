// 涨跌配色管理 — 默认美股惯例 (绿涨红跌 'us'), 支持一键切回 A 股惯例 (红涨绿跌 'cn')
import { useEffect, useState } from 'react'

const KEY = 'tf-color-scheme'
const EVENT = 'tf-color-scheme-change'

export type MarketColorScheme = 'us' | 'cn'

export function getColorScheme(): MarketColorScheme {
  try {
    return localStorage.getItem(KEY) === 'cn' ? 'cn' : 'us'
  } catch {
    return 'us'
  }
}

export function applyColorScheme(scheme: MarketColorScheme) {
  document.documentElement.classList.toggle('cn-colors', scheme === 'cn')
  window.dispatchEvent(new CustomEvent(EVENT, { detail: scheme }))
}

export function setColorScheme(scheme: MarketColorScheme) {
  try {
    localStorage.setItem(KEY, scheme)
  } catch {
    // ignore storage errors
  }
  applyColorScheme(scheme)
}

export function toggleColorScheme(): MarketColorScheme {
  const next: MarketColorScheme = getColorScheme() === 'us' ? 'cn' : 'us'
  setColorScheme(next)
  return next
}

export function initColorScheme() {
  applyColorScheme(getColorScheme())
}

export function useColorScheme(): MarketColorScheme {
  const [scheme, set] = useState<MarketColorScheme>(getColorScheme)
  useEffect(() => {
    applyColorScheme(getColorScheme())
    const onChange = () => {
      const value = getColorScheme()
      document.documentElement.classList.toggle('cn-colors', value === 'cn')
      set(value)
    }
    window.addEventListener(EVENT, onChange)
    window.addEventListener('storage', onChange)
    return () => {
      window.removeEventListener(EVENT, onChange)
      window.removeEventListener('storage', onChange)
    }
  }, [])
  return scheme
}
