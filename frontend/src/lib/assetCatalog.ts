export type UnifiedMarket = 'us' | 'crypto' | 'perp' | 'xstock'

export interface UnifiedAssetItem {
  id: string
  symbol: string
  market: UnifiedMarket
  name: string
  venue: string
  productLabel: string
  aliases?: string
}

const US_EQUITIES: Array<[string, string, string]> = [
  ['NVDA', '英伟达 NVIDIA', 'NASDAQ'],
  ['TSLA', '特斯拉 Tesla', 'NASDAQ'],
  ['AAPL', '苹果 Apple', 'NASDAQ'],
  ['MSFT', '微软 Microsoft', 'NASDAQ'],
  ['META', 'Meta Platforms 脸书', 'NASDAQ'],
  ['GOOGL', '谷歌 Alphabet Google', 'NASDAQ'],
  ['AMZN', '亚马逊 Amazon', 'NASDAQ'],
  ['AVGO', '博通 Broadcom', 'NASDAQ'],
  ['AMD', '超威半导体 AMD', 'NASDAQ'],
  ['TSM', '台积电 TSMC', 'NYSE'],
  ['PLTR', 'Palantir', 'NASDAQ'],
  ['COIN', 'Coinbase', 'NASDAQ'],
  ['MSTR', 'MicroStrategy 策略', 'NASDAQ'],
  ['HOOD', 'Robinhood 罗宾汉', 'NASDAQ'],
  ['SPY', '标普500 ETF', 'NYSE Arca'],
  ['QQQ', '纳斯达克100 ETF', 'NASDAQ'],
  ['LLY', '礼来 Eli Lilly', 'NYSE'],
  ['COST', '好市多 Costco', 'NASDAQ'],
  ['PG', '宝洁 Procter & Gamble', 'NYSE'],
  ['CEG', 'Constellation Energy 核电', 'NASDAQ'],
  ['VST', 'Vistra 电力', 'NYSE'],
  ['ORCL', '甲骨文 Oracle', 'NYSE'],
  ['NFLX', '奈飞 Netflix', 'NASDAQ'],
  ['MU', '美光 Micron', 'NASDAQ'],
  ['ARM', 'ARM Holdings', 'NASDAQ'],
  ['ASML', '阿斯麦 ASML', 'NASDAQ'],
  ['SMCI', '超微电脑 Super Micro', 'NASDAQ'],
  ['CRWD', 'CrowdStrike', 'NASDAQ'],
  ['CRCL', 'Circle', 'NYSE'],
  ['MCD', '麦当劳 McDonald’s', 'NYSE'],
  ['JPM', '摩根大通 JPMorgan', 'NYSE'],
  ['WMT', '沃尔玛 Walmart', 'NYSE'],
  ['BABA', '阿里巴巴 Alibaba', 'NYSE'],
  ['PDD', '拼多多 PDD', 'NASDAQ'],
  ['NIO', '蔚来 NIO', 'NYSE'],
]

// Bybit xStocks spot tokens (verified symbolType=xstocks)
const XSTOCK_TOKENS: Array<[string, string]> = [
  ['NVDA', '英伟达 NVIDIA'],
  ['TSLA', '特斯拉 Tesla'],
  ['AAPL', '苹果 Apple'],
  ['GOOGL', '谷歌 Alphabet Google'],
  ['AMZN', '亚马逊 Amazon'],
  ['META', 'Meta Platforms 脸书'],
  ['COIN', 'Coinbase'],
  ['HOOD', 'Robinhood 罗宾汉'],
  ['CRCL', 'Circle'],
  ['MCD', '麦当劳 McDonald’s'],
  ['SPCX', 'SpaceX 太空探索'],
]

// Curated Binance USDⓈ-M Equity Perpetuals (active USDT equity perpetual bases)
const BINANCE_EQUITY_PERP_BASES = [
  'NVDA', 'TSLA', 'AAPL', 'MSFT', 'META', 'GOOGL', 'AMZN', 'AVGO', 'AMD', 'TSM',
  'PLTR', 'COIN', 'MSTR', 'HOOD', 'CRCL', 'SPY', 'QQQ', 'IWM', 'TQQQ', 'SQQQ',
  'INTC', 'MU', 'QCOM', 'ORCL', 'DIS', 'UBER', 'CSCO', 'HD', 'SOXL', 'MRVL',
  'WMT', 'JPM', 'V', 'BRKB', 'RKLB', 'SPCX', 'ARM', 'LLY', 'NVO', 'DELL',
  'IBM', 'NOW', 'CRM', 'AMAT', 'CRWD', 'NFLX', 'COST', 'HIMS', 'RIVN', 'GME',
  'ADBE', 'ASML', 'LRCX', 'KLAC', 'SMCI', 'SONY', 'CAT', 'TXN', 'GEV', 'VRT',
  'SNOW', 'APP', 'SOFI', 'PANW', 'PYPL', 'GS', 'SMH', 'KO', 'RDDT', 'NET',
  'VST', 'SHOP', 'MRNA', 'IONQ', 'MARA', 'PDD', 'BABA', 'DDOG', 'ANET', 'OKLO',
  'XOM', 'UNH', 'NKE', 'MCD', 'CEG', 'BAC', 'IBKR', 'OXY', 'MELI', 'IBIT',
  'SOXX', 'NIO', 'JNJ',
] as const

const CRYPTO_SPOT_LIST: Array<[string, string]> = [
  ['BTCUSDT', '比特币 Bitcoin'],
  ['ETHUSDT', '以太坊 Ethereum'],
  ['SOLUSDT', 'Solana 索拉纳'],
  ['BNBUSDT', '币安币 BNB'],
  ['XRPUSDT', '瑞波币 XRP'],
  ['DOGEUSDT', '狗狗币 Dogecoin'],
  ['AVAXUSDT', '雪崩 Avalanche'],
  ['LINKUSDT', 'Chainlink'],
  ['SUIUSDT', 'Sui'],
  ['ADAUSDT', '艾达币 Cardano'],
  ['AAVEUSDT', 'Aave'],
  ['UNIUSDT', 'Uniswap'],
  ['OPUSDT', 'Optimism'],
  ['ARBUSDT', 'Arbitrum'],
  ['NEARUSDT', 'Near Protocol'],
  ['TONUSDT', 'Toncoin'],
  ['PEPEUSDT', 'Pepe'],
  ['LTCUSDT', '莱特币 Litecoin'],
]

const NAME_MAP = new Map<string, string>(
  [...US_EQUITIES.map(([s, n]) => [s, n] as const), ...XSTOCK_TOKENS],
)

export const UNIFIED_ASSET_CATALOG: UnifiedAssetItem[] = [
  ...US_EQUITIES.map(([sym, name, venue]) => ({
    id: `us:${sym}`,
    symbol: sym,
    market: 'us' as const,
    name,
    venue,
    productLabel: '美股现货',
    aliases: '美股 股票 equity stock',
  })),
  ...XSTOCK_TOKENS.map(([ticker, name]) => ({
    id: `xstock:${ticker}XUSDT`,
    symbol: `${ticker}XUSDT`,
    market: 'xstock' as const,
    name: `${name} · xStocks`,
    venue: 'Bybit',
    productLabel: '股票代币现货',
    aliases: `${ticker} 美股代币 股票代币 代币化股票 xstocks`,
  })),
  ...BINANCE_EQUITY_PERP_BASES.map(base => {
    const cname = NAME_MAP.get(base) ?? base
    return {
      id: `perp:${base}USDT`,
      symbol: `${base}USDT`,
      market: 'perp' as const,
      name: `${cname} · 美股永续`,
      venue: 'Binance USDⓈ-M',
      productLabel: '股票永续',
      aliases: `${base} 美股永续 股票永续 合约 perp`,
    }
  }),
  ...CRYPTO_SPOT_LIST.map(([pair, name]) => ({
    id: `crypto:${pair}`,
    symbol: pair,
    market: 'crypto' as const,
    name,
    venue: 'Binance Spot',
    productLabel: '加密现货',
    aliases: `${pair.replace('USDT', '')} 加密 crypto`,
  })),
]

function norm(s: string): string {
  return s.toUpperCase().replace(/[\s/'’.\-_]/g, '')
}

export type AssetSearchScope = 'all' | 'stock-products' | UnifiedMarket

export function searchUnifiedAssets(
  query: string,
  scope: AssetSearchScope = 'all',
  limit = 24,
): UnifiedAssetItem[] {
  const q = norm(query)
  const pool = UNIFIED_ASSET_CATALOG.filter(item => {
    if (scope === 'all') return true
    if (scope === 'stock-products') return item.market === 'us' || item.market === 'xstock' || item.market === 'perp'
    return item.market === scope
  })

  if (!q) {
    // Default curated top items across all product types
    if (scope === 'stock-products') {
      return pool.filter(i => ['NVDA', 'NVDAXUSDT', 'NVDAUSDT', 'TSLA', 'TSLAXUSDT', 'TSLAUSDT', 'AAPL', 'AAPLXUSDT', 'AAPLUSDT', 'COIN', 'COINXUSDT', 'COINUSDT'].includes(i.symbol)).slice(0, limit)
    }
    return pool.slice(0, limit)
  }

  const scored: Array<{ item: UnifiedAssetItem; score: number }> = []
  for (const item of pool) {
    const sym = norm(item.symbol)
    const base = sym.replace(/X?USDT$/, '')
    const name = norm(item.name)
    const aliases = norm(item.aliases ?? '')
    let score = 0
    if (sym === q || base === q) score = 100
    else if (sym.startsWith(q) || base.startsWith(q)) score = 80
    else if (name.includes(q)) score = 70
    else if (sym.includes(q)) score = 55
    else if (aliases.includes(q)) score = 30
    if (score > 0) {
      // Slightly prefer exact ticker match order: US spot -> xStock -> Perp -> Crypto
      const kindTie = item.market === 'us' ? 4 : item.market === 'xstock' ? 3 : item.market === 'perp' ? 2 : 1
      scored.push({ item, score: score * 10 + kindTie })
    }
  }

  scored.sort((a, b) => b.score - a.score)
  return scored.slice(0, limit).map(s => s.item)
}
