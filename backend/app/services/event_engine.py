"""Event State Machine v3.0 (Phase 1 + Phase 2) ported from BinanceEqnNewsAI v3.0.0.

Phase 1 (zero external API keys required):
  - Hard POLICY envelope (0.75%/trade, 0.3% experiment, 3% daily brake, 2x gross, DD ladder)
  - Cross-market trading session & spread guard (crypto 24/7, US/HK/CN/KR/JP/TW, off-hours, weekend)
  - ATR adaptive structural stop floor (relaxing strict 3600s contiguity for US equity gaps)
  - Multi-timeframe closed-bar coordinates: rangePos4hPct, rangePos48hPct, atr1hPct, chg1h/4h/24h
  - Persistent hot/cold event state machine, macro regimes + reserve (grey rhinos), thesis watches
  - Wave plan arming (entry_zone + structure + SL + TP + horizon) & shadow R-multiple comparison

Phase 2 (live intelligence funnel + dual-layer token bucket AI scheduler):
  - Equation News REST polling (`api.eqn.news/public/v1/news?channel=all`, zero key required)
  - Official Jin10 MCP (`mcp.jin10.com/mcp`, `list_flash` + `list_calendar`, optional API key)
  - Chinese/English entity alias dictionary + A-share/ad/commentary noise isolation
  - Fingerprint dedup (`coalesce_digest_batch`) + evidence_id (`N<hash>`) ledger
  - Dual-layer token bucket (`Tier-0A` emergency / `Tier-0B <=8/h` / `Tier-1 <=4/h, <=56/d`)
"""
from __future__ import annotations

import asyncio
import datetime
import json
import math
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from app.services import ai_provider
from app.services.night_research import _extract_json_block, get_ai_provider_status

UA = "Mozilla/5.0 (compatible; BinanceUSStocksWorkbench/1.0)"
EQN_NEWS_URL = "https://api.eqn.news/public/v1/news?channel=all&limit=25"
JIN10_MCP_URL = "https://mcp.jin10.com/mcp"

# ── v3.0 Hard Risk Envelope (POLICY) ─────────────────────────────────────────
POLICY: dict[str, Any] = {
    "trade_risk": 0.0075,        # 0.75% max equity risk per trade
    "experiment_risk": 0.003,    # 0.30% max risk for sector_mapping experiments
    "event_risk": 0.015,         # 1.50% max concurrent risk per event
    "regime_risk": 0.02,         # 2.00% max concurrent risk per macro regime
    "total_risk": 0.03,          # 3.00% total open risk cap
    "max_gross_multiple": 2.0,   # 2.0x gross notional cap
    "max_positions": 5,
    "day_loss_limit": 0.03,      # 3.00% daily loss circuit breaker
    "friction": 0.002,           # 20bps round-trip fee + slippage estimate
    "min_confidence": 0.68,
    "min_rr_ratio": 1.5,
    "max_entry_spread_pct": 0.30,
    "max_offhours_spread_pct": 0.20,
    "max_weekend_spread_pct": 0.18,
    "tier0_min_gap_sec": 90,
    "tier0_max_per_hour": 8,
    "tier1_max_per_hour": 4,
    "tier1_max_per_day": 56,
    "emergency_min_gap_sec": 30,
    "digest_high_sec": 480,      # 8m
    "digest_standard_sec": 900,  # 15m
    "digest_macro_sec": 1800,    # 30m
}

EVENT_STAGES = (
    "emerging", "confirmed", "intensifying", "plateau",
    "temporarily_easing", "fading", "tail", "resolved", "invalidated",
)
PRICING_STAGES = (
    "unknown", "unreacted", "initial_repricing", "continuing_repricing",
    "partly_priced", "overextended", "absorbed", "contradicted",
)
REGIME_STATUSES = ("escalating", "stalemate", "easing", "ended")
REGIME_DIRECTIONS = ("bullish", "bearish", "mixed", "neutral")
VALID_PLAYBOOKS = (
    "breakout_retest", "catalyst_breakout", "sell_the_news",
    "exhaustion_fade", "sector_mapping", "panic_dip", "risk_exit", "wait",
)

MAX_ACTIVE_EVENTS = 16
MAX_COLD_EVENTS = 80
MAX_MACRO_REGIMES = 5
MAX_THESIS_WATCHES = 12
MAX_SPIKE_SLOTS = 8
MAX_NEWS_AGE_SEC = 1800

TIER1_COINS = {
    "BTC", "ETH", "XAU", "XAG", "PAXG", "XAUT", "XPT", "XPD",
    "SPX", "NDX", "SPY", "QQQ", "DIA", "IWM",
    "OIL", "WTI", "BRENT", "CL", "NATGAS", "COPPER", "EUR", "JPY", "BTCDOM",
}
CRYPTO_24H_COINS = {"BTC", "ETH", "SOL", "HYPE", "BTCDOM"}
ASIA_HK_CN_COINS = {
    "XIAOMI", "HK1810", "BABA", "PDD", "TENCENT", "HK0700", "MEITUAN",
    "KUAISHOU", "POPMART", "BYD", "NIO", "MINIMAX", "ZHIPU", "UNITREE",
}
DUAL_US_ASIA_COINS = {"BABA", "PDD", "NIO", "TSM", "SONY", "ARM", "ASML", "STM", "KORU", "EWY", "EWJ", "EWT"}
ASIA_KR_JP_TW_COINS = {
    "SAMSUNG", "SKHYNIX", "SKHY", "KODEX200", "KORU", "HYUNDAI", "NAVER", "SONY", "FOXCONN", "MEDIATEK",
}
HARD_CATALYST_CHANNELS = {"binance", "major"}

HIGH_PRIORITY_RE = re.compile(
    r"\b(list|listing|delist|hack|exploit|sec|etf|fed|fomc|cpi|rate|tariff|trump|powell|musk|nvidia|nvda|micron|hynix|sandisk|earnings|guidance|bankrupt|approval|launch|airdrop|buyback|burn)\b"
    r"|(上币|上线|下架|黑客|被盗|降息|加息|关税|特朗普|美联储|鲍威尔|财报|英伟达|美光|海力士|存储|芯片|回购|销毁|获批|央行|非农|通胀)",
    re.I,
)
REVERSAL_RE = re.compile(
    r"\b(deny|denied|false|fake|rumor|retract|hack|exploit|cancel|delay)\b"
    r"|(辟谣|虚假|假消息|否认|取消|推迟|黑客|暴雷)",
    re.I,
)
MACRO_RE = re.compile(
    r"\b(fed|fomc|cpi|ppi|pce|nfp|powell|trump|tariff|treasury|rate cut|rate hike)\b"
    r"|(美联储|鲍威尔|降息|加息|关税|特朗普|非农|通胀|美债|央行)",
    re.I,
)
A_SHARE_NOISE_RE = re.compile(
    r"(A股|沪指|深成指|创业板|科创板|北交所|涨停|跌停|深交所|上交所|证监会|"
    r"发行股份购买资产|关联交易草案|募集配套资金|回购股份|股权激励|员工持股计划|"
    r"回购价格不超过|董事会|股东大会|增资扩股|主动终止上市|湖南黄金|中赋科技|岭南控股|兴森科技|精测电子)"
)
JIN10_AD_DROP_RE = re.compile(r"(下载.*壁纸|周历壁纸|金十图示|今日重点关注的财经数据与事件|欢迎进入链接网页)", re.I)
SOFT_COMMENTARY_RE = re.compile(
    r"(经济学家|分析师|策略师|研报指出|研报称|研报|期货盯盘神器|市场深谈|专属文章|机构：|机构预计|咨询数据|展望报告|每日科技要闻速递|最新24小时局势跟踪)",
    re.I,
)

ENTITY_ALIAS_RULES: list[tuple[re.Pattern[str], list[str]]] = [
    (re.compile(r"\b(nvidia|nvda|nvdl)\b|英伟达|黄仁勋", re.I), ["NVDA"]),
    (re.compile(r"\b(micron|mu)\b|美光", re.I), ["MU"]),
    (re.compile(r"\b(amd)\b|超威半导体", re.I), ["AMD"]),
    (re.compile(r"\b(tsmc|tsm)\b|台积电", re.I), ["TSM"]),
    (re.compile(r"\b(broadcom|avgo)\b|博通", re.I), ["AVGO"]),
    (re.compile(r"\b(intel|intc)\b|英特尔", re.I), ["INTC"]),
    (re.compile(r"\b(asml)\b|阿斯麦", re.I), ["ASML"]),
    (re.compile(r"\b(marvell|mrvl)\b|迈威尔", re.I), ["MRVL"]),
    (re.compile(r"\b(sandisk|sndk)\b|闪迪", re.I), ["SNDK"]),
    (re.compile(r"\b(supermicro|smci)\b|超微电脑", re.I), ["SMCI"]),
    (re.compile(r"\b(palantir|pltr)\b", re.I), ["PLTR"]),
    (re.compile(r"\b(crowdstrike|crwd)\b", re.I), ["CRWD"]),
    (re.compile(r"\b(tesla|tsla)\b|特斯拉|马斯克", re.I), ["TSLA"]),
    (re.compile(r"\b(apple|aapl)\b|苹果", re.I), ["AAPL"]),
    (re.compile(r"\b(microsoft|msft)\b|微软", re.I), ["MSFT"]),
    (re.compile(r"\b(google|googl|alphabet)\b|谷歌", re.I), ["GOOGL"]),
    (re.compile(r"\b(amazon|amzn)\b|亚马逊", re.I), ["AMZN"]),
    (re.compile(r"\b(meta)\b|脸书", re.I), ["META"]),
    (re.compile(r"\b(coinbase|coin)\b", re.I), ["COIN"]),
    (re.compile(r"\b(microstrategy|mstr)\b|微策略", re.I), ["MSTR", "BTC"]),
    (re.compile(r"\b(sk hynix|hynix)\b|海力士", re.I), ["SKHYNIX"]),
    (re.compile(r"\b(samsung)\b|三星", re.I), ["SAMSUNG"]),
    (re.compile(r"\b(xiaomi)\b|小米", re.I), ["XIAOMI"]),
    (re.compile(r"\b(alibaba|baba)\b|阿里巴巴|阿里", re.I), ["BABA"]),
    (re.compile(r"\b(tencent)\b|腾讯", re.I), ["TENCENT"]),
    (re.compile(r"\b(nasdaq|qqq)\b|纳斯达克|纳指", re.I), ["QQQ"]),
    (re.compile(r"\b(s&p|spy|spx)\b|标普", re.I), ["SPY"]),
    (re.compile(r"\b(gold|xau|paxg)\b|金价|现货黄金|国际黄金|COMEX黄金|(?<![湖南山东赤峰中金西部])黄金(?!矿|集团|股|珠宝|饰品|公告|草案)", re.I), ["XAU"]),
    (re.compile(r"\b(silver|xag)\b|白银|银价", re.I), ["XAG"]),
    (re.compile(r"\b(crude|oil|wti|brent|opec)\b|原油|油价|欧佩克", re.I), ["CL"]),
    (re.compile(r"\b(bitcoin|btc)\b|比特币|大饼", re.I), ["BTC"]),
    (re.compile(r"\b(ethereum|eth)\b|以太坊|以太", re.I), ["ETH"]),
    (re.compile(r"\b(solana|sol)\b|索拉纳", re.I), ["SOL"]),
    (re.compile(r"\b(hyperliquid|hype)\b", re.I), ["HYPE"]),
    (re.compile(r"\b(ionq)\b|量子计算", re.I), ["IONQ"]),
    (re.compile(r"\b(ceg|constellation)\b|核电|小型堆", re.I), ["CEG", "OKLO", "SMR"]),
]


# ── Storage helpers ──────────────────────────────────────────────────────────
def _gov_dir(data_dir: Path) -> Path:
    d = data_dir / "governance"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _state_path(data_dir: Path) -> Path:
    return _gov_dir(data_dir) / "event_state_v3.json"


def _config_path(data_dir: Path) -> Path:
    return _gov_dir(data_dir) / "event_config.json"


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _utc_iso(ts: float | None = None) -> str:
    dt = datetime.datetime.fromtimestamp(ts if ts is not None else time.time(), tz=datetime.timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _fnv1a(text: str) -> str:
    h = 2166136261
    for ch in text:
        h ^= ord(ch)
        h = (h * 16777619) & 0xFFFFFFFF
    return f"{h:08x}"


def _clean_coin(symbol: str) -> str:
    s = (symbol or "").upper().strip()
    s = re.sub(r"(_USDT\.SWAP|USDT|USD)$", "", s)
    return s


# ── Config & State ───────────────────────────────────────────────────────────
def load_event_config(data_dir: Path) -> dict[str, Any]:
    p = _config_path(data_dir)
    default = {
        "jin10_api_key": "",
        "channels": "main,binance,tradfi,tfmoves,major,korean,elon,cz,hl",
        "max_daily_calls": 56,
        "enabled": True,
        "auto_patrol_enabled": True,
        "patrol_interval_min": 60,
        "daily_review_enabled": True,
        "daily_review_hour_bjt": 8,
    }
    if not p.exists():
        return default
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return {**default, **raw}
    except Exception:
        pass
    return default


def save_event_config(data_dir: Path, patch: dict[str, Any]) -> dict[str, Any]:
    cfg = load_event_config(data_dir)
    if "channels" in patch and patch["channels"] is not None:
        cfg["channels"] = str(patch["channels"]).strip() or cfg["channels"]
    if "max_daily_calls" in patch and patch["max_daily_calls"] is not None:
        cfg["max_daily_calls"] = max(4, min(200, int(patch["max_daily_calls"])))
    if "enabled" in patch and patch["enabled"] is not None:
        cfg["enabled"] = bool(patch["enabled"])
    if "auto_patrol_enabled" in patch and patch["auto_patrol_enabled"] is not None:
        cfg["auto_patrol_enabled"] = bool(patch["auto_patrol_enabled"])
    if "patrol_interval_min" in patch and patch["patrol_interval_min"] is not None:
        cfg["patrol_interval_min"] = max(15, min(720, int(patch["patrol_interval_min"])))
    if "daily_review_enabled" in patch and patch["daily_review_enabled"] is not None:
        cfg["daily_review_enabled"] = bool(patch["daily_review_enabled"])
    if "daily_review_hour_bjt" in patch and patch["daily_review_hour_bjt"] is not None:
        cfg["daily_review_hour_bjt"] = max(0, min(23, int(patch["daily_review_hour_bjt"])))
    if "jin10_api_key" in patch and patch["jin10_api_key"] is not None:
        val = str(patch["jin10_api_key"]).strip()
        if val != "__KEEP__":
            cfg["jin10_api_key"] = val
    _atomic_write_json(_config_path(data_dir), cfg)
    return {
        "channels": cfg["channels"],
        "max_daily_calls": cfg["max_daily_calls"],
        "enabled": cfg["enabled"],
        "auto_patrol_enabled": cfg["auto_patrol_enabled"],
        "patrol_interval_min": cfg["patrol_interval_min"],
        "daily_review_enabled": cfg["daily_review_enabled"],
        "daily_review_hour_bjt": cfg["daily_review_hour_bjt"],
        "jin10_configured": bool(cfg.get("jin10_api_key")),
    }


def _initial_state(now: float | None = None) -> dict[str, Any]:
    ts = now if now is not None else time.time()
    day = datetime.datetime.fromtimestamp(ts, tz=datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d")
    return {
        "schema": 3,
        "updated_at": ts,
        "day": day,
        "last_bias": "",
        "last_ai_at": 0.0,
        "last_fast_at": 0.0,
        "last_emergency_at": 0.0,
        "tier0_call_history": [],
        "tier1_call_history": [],
        "daily_usage": {"calls": 0, "digest": 0, "tier0": 0, "failed": 0},
        "seen_news": {},
        "news_history": [],
        "noise_news": [],
        "macro_calendar": [],
        "evidence": [],
        "macro_regimes": {},
        "reserve": {},
        "events": {},
        "cold_events": {},
        "spike_watches": {},
        "plans": {},
        "shadow_results": [],
        "audit": [],
        "funnel": {"received": 0, "filtered": 0, "triggered": 0, "plans_armed": 0},
        "risk": {"peak": 100000.0, "dd": 0.0, "max_dd": 0.0, "losses": 0, "scale": 1.0},
        "news_sources": {
            "eqn": {"available": None, "reason": "尚未拉取", "last_at": 0},
            "jin10": {"available": None, "reason": "未配置 Key", "last_at": 0},
        },
    }


def load_event_state(data_dir: Path) -> dict[str, Any]:
    p = _state_path(data_dir)
    if not p.exists():
        return _initial_state()
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and raw.get("schema") == 3:
            return raw
    except Exception:
        pass
    return _initial_state()


def save_event_state(data_dir: Path, state: dict[str, Any]) -> None:
    state["updated_at"] = time.time()
    _atomic_write_json(_state_path(data_dir), state)


def reset_event_state(data_dir: Path) -> dict[str, Any]:
    st = _initial_state()
    save_event_state(data_dir, st)
    return st


# ── Pure-Math Helpers (Session, Stop Floor, Closed-Bar Coordinates, DD Brake) ─
def drawdown_brake_scale(dd: float, consecutive_losses: int = 0) -> float:
    """Single source of truth: delegates directly to risk_gate.drawdown_brake."""
    from app.services.risk_gate import drawdown_brake

    scale, _ = drawdown_brake(dd)
    if consecutive_losses >= 3:
        scale *= 0.5
    return round(scale, 3)


def get_market_session_info(symbol: str, market: str = "crypto", utc_ts: float | None = None) -> dict[str, Any]:
    coin = _clean_coin(symbol)
    mkt = (market or "crypto").lower()
    if mkt == "crypto" and coin in CRYPTO_24H_COINS:
        return {
            "state": "crypto_24_7",
            "label": "加密 24×7",
            "is_equity": False,
            "alloc_cap": 1.0,
            "max_spread_pct": POLICY["max_entry_spread_pct"],
        }
    dt = datetime.datetime.fromtimestamp(utc_ts if utc_ts is not None else time.time(), tz=datetime.timezone.utc)
    day = dt.weekday()  # Mon=0 .. Sun=6
    mins = dt.hour * 60 + dt.minute
    is_weekend = (day == 5) or (day == 6 and mins < 22 * 60) or (day == 4 and mins >= 22 * 60)
    is_eq = mkt in ("us", "xstock") or (coin not in TIER1_COINS and coin not in CRYPTO_24H_COINS)
    if is_weekend:
        return {
            "state": "weekend_closed",
            "label": "周末休市薄盘口",
            "is_equity": is_eq,
            "alloc_cap": 0.35 if is_eq else 0.65,
            "max_spread_pct": POLICY["max_weekend_spread_pct"],
        }
    if not is_eq:
        return {
            "state": "regular_active",
            "label": "主流活跃时段",
            "is_equity": False,
            "alloc_cap": 1.0,
            "max_spread_pct": POLICY["max_entry_spread_pct"],
        }
    in_hk_cn = 60 <= mins <= 510
    in_kr_jp = 0 <= mins <= 450
    in_us = 750 <= mins <= 1260
    if coin in DUAL_US_ASIA_COINS:
        active = in_us or in_hk_cn or in_kr_jp
    elif coin in ASIA_HK_CN_COINS:
        active = in_hk_cn
    elif coin in ASIA_KR_JP_TW_COINS:
        active = in_kr_jp
    else:
        active = in_us
    if active:
        return {
            "state": "regular_active",
            "label": "母市场正盘/盘前",
            "is_equity": True,
            "alloc_cap": 1.0,
            "max_spread_pct": POLICY["max_entry_spread_pct"],
        }
    return {
        "state": "off_hours_thin",
        "label": "母市场休市夜盘",
        "is_equity": True,
        "alloc_cap": 0.55,
        "max_spread_pct": POLICY["max_offhours_spread_pct"],
    }


def compute_min_struct_stop_pct(symbol: str, atr1h_pct: float, horizon: str = "swing") -> float:
    coin = _clean_coin(symbol)
    atr_frac = (atr1h_pct / 100.0) if atr1h_pct > 0 and math.isfinite(atr1h_pct) else 0.0
    is_t1 = coin in TIER1_COINS
    floor_pct = 0.008 if is_t1 else 0.018
    atr_mult = 1.15 if is_t1 else 1.35
    if horizon == "swing":
        atr_mult = max(atr_mult, 2.0)
    cap_pct = 0.045 if is_t1 else 0.060
    return round(min(cap_pct, max(floor_pct, atr_frac * atr_mult)), 5)


def compute_bar_structure(
    bars: list[dict[str, Any]],
    *,
    symbol: str = "BTCUSDT",
    market: str = "crypto",
) -> dict[str, Any]:
    """Compute strictly closed-bar coordinates (`rangePos4hPct`, `rangePos48hPct`, `atr1hPct`).

    Relaxes strict wall-clock contiguity for US stocks so overnight/weekend gaps don't zero out ATR.
    """
    closed = [b for b in bars if b.get("closed", True) is not False and float(b.get("close", 0) or 0) > 0]
    sess = get_market_session_info(symbol, market)
    if len(closed) < 5:
        return {"available": False, "session": sess, "bars_used": len(closed)}

    closes = [float(b["close"]) for b in closed]
    highs = [float(b.get("high", b["close"])) for b in closed]
    lows = [float(b.get("low", b["close"])) for b in closed]
    p_now = closes[-1]

    s4_h, s4_l = max(highs[-4:]), min(lows[-4:])
    s48_h, s48_l = max(highs[-48:]), min(lows[-48:])

    # Wilder-style TR average over last 14 closed bars (gap-tolerant for US equities)
    tr_vals: list[float] = []
    start = max(1, len(closed) - 14)
    for i in range(start, len(closed)):
        tr = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
        tr_vals.append(tr)
    atr_abs = (sum(tr_vals) / len(tr_vals)) if tr_vals else 0.0
    atr_pct = (atr_abs / p_now * 100.0) if p_now > 0 else 0.0

    def _pct(back: int) -> float:
        idx = max(0, len(closes) - 1 - back)
        base = closes[idx]
        return round((p_now - base) / base * 100.0, 2) if base > 0 else 0.0

    return {
        "available": True,
        "symbol": symbol.upper(),
        "market": market.lower(),
        "last_close": round(p_now, 4),
        "bars_used": len(closed),
        "high4h": round(s4_h, 4),
        "low4h": round(s4_l, 4),
        "range_pos_4h_pct": round((p_now - s4_l) / (s4_h - s4_l) * 100.0, 1) if s4_h > s4_l else 50.0,
        "high48h": round(s48_h, 4),
        "low48h": round(s48_l, 4),
        "range_pos_48h_pct": round((p_now - s48_l) / (s48_h - s48_l) * 100.0, 1) if s48_h > s48_l else 50.0,
        "atr1h_pct": round(atr_pct, 2),
        "min_stop_intraday_pct": round(compute_min_struct_stop_pct(symbol, atr_pct, "intraday") * 100.0, 2),
        "min_stop_swing_pct": round(compute_min_struct_stop_pct(symbol, atr_pct, "swing") * 100.0, 2),
        "chg1_pct": _pct(1),
        "chg4_pct": _pct(4),
        "chg24_pct": _pct(24),
        "session": sess,
    }


# ── Phase 2: News Ingestion, Entity Aliasing & Fingerprint Dedup ─────────────
def extract_symbols_from_text(text: str) -> list[str]:
    found: list[str] = []
    for pat, coins in ENTITY_ALIAS_RULES:
        if pat.search(text):
            for c in coins:
                if c not in found:
                    found.append(c)
    return found[:6]


def classify_news_item(item: dict[str, Any], allowed_channels: set[str], now: float) -> tuple[bool, str, str, list[str]]:
    """Return (accepted, skip_reason, signal_tier, matched_coins)."""
    ch = str(item.get("channel") or "main").lower()
    text = f"{item.get('title', '')} {item.get('description', '')}"
    pub_ts = float(item.get("published_at") or now)
    age_sec = now - pub_ts
    matched = extract_symbols_from_text(text)

    if ch not in allowed_channels and ch not in ("jin10_flash", "manual"):
        return False, "未订阅频道", "T2_CONTEXT", matched
    if age_sec < -300 and ch != "manual":
        return False, "未来时间戳异常", "T2_CONTEXT", matched
    if age_sec > MAX_NEWS_AGE_SEC and ch != "manual":
        return False, f"旧闻({int(age_sec // 60)}m前)", "T2_CONTEXT", matched
    if ch == "jin10_flash" and JIN10_AD_DROP_RE.search(text):
        return False, "广告/图示", "T2_CONTEXT", matched
    if ch == "jin10_flash" and A_SHARE_NOISE_RE.search(text) and not MACRO_RE.search(text):
        non_cn = [
            s for s in matched
            if s in (
                "NVDA", "TSLA", "AAPL", "MSFT", "GOOGL", "AMZN", "META", "AMD",
                "BTC", "ETH", "SOL", "BNB", "XRP", "DOGE", "QQQ", "SPY", "SPX", "CL", "XAU", "GOLD",
            )
        ]
        if not non_cn:
            return False, "A股公司公告噪音", "T2_CONTEXT", []

    is_rev = bool(REVERSAL_RE.search(text))
    is_soft = bool(SOFT_COMMENTARY_RE.search(text))
    is_hard = ch in HARD_CATALYST_CHANNELS or bool(HIGH_PRIORITY_RE.search(text))
    if not matched and not (ch in ("tradfi", "tfmoves", "binance", "major", "korean", "manual") or is_hard or MACRO_RE.search(text)):
        return False, "未命中白名单合约", "T2_CONTEXT", []

    if is_rev or (is_hard and not is_soft and ch in HARD_CATALYST_CHANNELS):
        tier = "T0_EMERGENCY"
    elif (matched and not is_soft) or ch == "manual":
        tier = "T1_DIRECT"
    else:
        tier = "T2_CONTEXT"
    return True, "", tier, matched


FP_STRIP_RE = re.compile(r"[\s\d.%+\-，。、：；！？【】\[\]()（）]")


def coalesce_digest_batch(raw_batch: list[dict[str, Any]]) -> list[dict[str, Any]]:
    tier_rank = {"T0_EMERGENCY": 3, "T1_DIRECT": 2, "T2_CONTEXT": 1}
    dedup: dict[str, dict[str, Any]] = {}
    for n in raw_batch:
        base = str(n.get("title") or n.get("description") or "")
        fp = FP_STRIP_RE.sub("", base)[:18].lower()
        key = f"{n.get('channel', '')}|{fp}" if len(fp) >= 6 else f"id|{n.get('no', '')}"
        prev = dedup.get(key)
        if not prev or tier_rank.get(n.get("signal_tier", ""), 1) >= tier_rank.get(prev.get("signal_tier", ""), 1):
            dedup[key] = n
    t0 = [x for x in dedup.values() if x.get("signal_tier") == "T0_EMERGENCY"]
    t1 = [x for x in dedup.values() if x.get("signal_tier") == "T1_DIRECT"]
    t2 = [x for x in dedup.values() if x.get("signal_tier") == "T2_CONTEXT"]
    picked = t0[-6:]
    picked.extend(t1[-max(0, 8 - len(picked)):])
    picked.extend(t2[-min(3, max(0, 10 - len(picked))):])
    picked.sort(key=lambda x: float(x.get("published_at") or 0))
    return picked


def _http_get_json(url: str, timeout: float = 6.0) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _fetch_eqn_news_sync() -> dict[str, Any]:
    try:
        payload = _http_get_json(EQN_NEWS_URL, timeout=6.0)
        raw_items = payload.get("items") if isinstance(payload, dict) else None
        if raw_items is None and isinstance(payload, dict):
            raw_items = payload.get("data")
        if not isinstance(raw_items, list):
            raw_items = []
        items: list[dict[str, Any]] = []
        now = time.time()
        for r in raw_items:
            if not isinstance(r, dict):
                continue
            title = str(r.get("title") or r.get("headline") or "").strip()
            desc = str(r.get("description") or r.get("body") or r.get("content") or "").strip()
            if not title and not desc:
                continue
            ts = float(r.get("timestamp") or r.get("ts") or r.get("publishedAt") or now)
            if ts > 1e12:
                ts /= 1000.0
            no = f"eqn:{r['no']}" if r.get("no") is not None else f"eqn:{_fnv1a(title + str(int(ts)))}"
            items.append({
                "no": no,
                "origin": "eqn.news",
                "channel": str(r.get("channel") or "main").lower(),
                "title": title[:220],
                "description": desc[:600],
                "published_at": ts,
            })
        return {"available": True, "reason": f"获取 {len(items)} 条", "items": items}
    except Exception as exc:
        return {"available": False, "reason": f"方程式新闻暂不可达 ({type(exc).__name__})", "items": []}


def _parse_mcp_body(raw_body: str) -> dict[str, Any]:
    for line in reversed(raw_body.splitlines()):
        if line.startswith("data: "):
            return json.loads(line[6:])
    return json.loads(raw_body)


def _fetch_jin10_mcp_sync(api_key: str) -> dict[str, Any]:
    if not api_key:
        return {"available": False, "reason": "未配置金十 MCP Key", "items": [], "calendar": []}
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "Authorization": f"Bearer {api_key}",
        "User-Agent": UA,
    }
    def _rpc(name: str, req_id: int) -> list[dict[str, Any]]:
        body = json.dumps({
            "jsonrpc": "2.0",
            "id": req_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": {}},
        }).encode("utf-8")
        req = urllib.request.Request(JIN10_MCP_URL, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=20.0) as resp:
            rpc = _parse_mcp_body(resp.read().decode("utf-8"))
        txt = ((rpc.get("result") or {}).get("content") or [{}])[0].get("text") or "{}"
        parsed = json.loads(txt)
        return ((parsed.get("data") or {}).get("items")) or []

    try:
        try:
            flash_raw = _rpc("list_flash", 1)
        except Exception:
            flash_raw = _rpc("list_flash", 3)
        items: list[dict[str, Any]] = []
        now = time.time()
        for r in flash_raw:
            content = str(r.get("content") or "").strip()
            if not content:
                continue
            no = f"jin10:{r.get('url') or _fnv1a(content)}"
            items.append({
                "no": no,
                "origin": "jin10_mcp",
                "channel": "jin10_flash",
                "title": content[:220],
                "description": content[:600],
                "published_at": now,
            })
        cal: list[dict[str, Any]] = []
        try:
            cal = _rpc("list_calendar", 2)[:10]
        except Exception:
            pass
        return {"available": True, "reason": f"获取快讯 {len(items)} 条", "items": items, "calendar": cal}
    except Exception as exc:
        return {"available": False, "reason": f"金十 MCP 暂不可达 ({type(exc).__name__})", "items": [], "calendar": []}


# ── Evidence, State Machine & Dual-Layer Token Bucket ────────────────────────
WS_RE = re.compile(r"\s+")


def _add_evidence(state: dict[str, Any], item: dict[str, Any], now: float) -> str:
    title = str(item.get("title") or item.get("description") or "")[:200]
    ev_id = "N" + _fnv1a(WS_RE.sub("", title).lower() or str(item.get("no")))
    ev_list: list[dict[str, Any]] = state.setdefault("evidence", [])
    if any(e.get("id") == ev_id for e in ev_list):
        return ev_id
    ev_list.append({
        "id": ev_id,
        "at": float(item.get("published_at") or now),
        "origin": item.get("origin", ""),
        "channel": item.get("channel", ""),
        "title": title,
        "symbols": item.get("matched_symbols", []),
    })
    if len(ev_list) > 200:
        state["evidence"] = ev_list[-200:]
    return ev_id


def _prune_buckets(state: dict[str, Any], now: float) -> None:
    state["tier0_call_history"] = [ts for ts in state.get("tier0_call_history", []) if now - ts < 3600]
    state["tier1_call_history"] = [ts for ts in state.get("tier1_call_history", []) if now - ts < 3600]
    cur_day = datetime.datetime.fromtimestamp(now, tz=datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d")
    if state.get("day") != cur_day:
        state["day"] = cur_day
        state["daily_usage"] = {"calls": 0, "digest": 0, "tier0": 0, "failed": 0}


def evaluate_ai_schedule(state: dict[str, Any], batch: list[dict[str, Any]], now: float, *, force: bool = False, max_daily_calls: int | None = None) -> dict[str, Any]:
    _prune_buckets(state, now)
    if force:
        return {"fire": True, "mode": "manual", "reason": "手动触发研判"}
    if not batch:
        return {"fire": False, "mode": "idle", "reason": "无新增情报"}
    has_t0 = any(n.get("signal_tier") == "T0_EMERGENCY" for n in batch)
    if has_t0 and len(state["tier0_call_history"]) < POLICY["tier0_max_per_hour"]:
        if now - float(state.get("last_fast_at") or 0) >= POLICY["tier0_min_gap_sec"]:
            return {"fire": True, "mode": "tier0_reflex", "reason": "一手硬催化/反转词"}
    usage = state.get("daily_usage", {})
    daily_cap = int(max_daily_calls) if (max_daily_calls is not None and int(max_daily_calls) > 0) else int(POLICY["tier1_max_per_day"])
    if int(usage.get("digest", 0)) >= daily_cap:
        return {"fire": False, "mode": "bucket_full", "reason": f"已达日均 Tier-1 上限({daily_cap})"}
    if len(state["tier1_call_history"]) >= POLICY["tier1_max_per_hour"]:
        return {"fire": False, "mode": "bucket_full", "reason": "已达小时 Tier-1 令牌桶上限(4/h)"}
    has_t1 = any(n.get("signal_tier") == "T1_DIRECT" for n in batch)
    req_gap = POLICY["digest_high_sec"] if len(batch) >= 3 and has_t1 else (POLICY["digest_standard_sec"] if has_t1 else POLICY["digest_macro_sec"])
    if now - float(state.get("last_ai_at") or 0) >= req_gap:
        return {"fire": True, "mode": "tier1_digest", "reason": f"增量微批·桶{len(state['tier1_call_history']) + 1}/{POLICY['tier1_max_per_hour']}h"}
    return {"fire": False, "mode": "cooldown", "reason": "微批聚合冷却中"}


def normalize_audit_entry(raw: dict[str, Any]) -> dict[str, Any]:
    ts = float(raw.get("ts") or raw.get("at") or 0.0)
    mode = str(raw.get("mode") or raw.get("type") or "event")
    action = str(raw.get("action") or raw.get("type") or mode)
    detail = str(raw.get("detail") or raw.get("reason") or "")
    ok = bool(raw.get("ok", True))
    ms = int(raw.get("ms") or 0)
    return {
        "ts": ts,
        "at": ts,
        "type": str(raw.get("type") or mode),
        "mode": mode,
        "action": action,
        "symbol": str(raw.get("symbol") or ""),
        "detail": detail,
        "reason": str(raw.get("reason") or detail),
        "ok": ok,
        "ms": ms,
        "news_new": int(raw.get("news_new") or 0),
        "news_sent": int(raw.get("news_sent") or 0),
        "used_llm": bool(raw.get("used_llm", False)),
    }


def append_audit(
    state: dict[str, Any],
    *,
    ts: float,
    category: str,
    action: str,
    detail: str,
    symbol: str = "",
    ok: bool = True,
    ms: int = 0,
    news_new: int = 0,
    news_sent: int = 0,
    used_llm: bool = False,
) -> None:
    arr = state.setdefault("audit", [])
    arr.append(normalize_audit_entry({
        "ts": ts,
        "at": ts,
        "type": category,
        "mode": category,
        "action": action,
        "symbol": symbol,
        "detail": detail,
        "reason": detail,
        "ok": ok,
        "ms": ms,
        "news_new": news_new,
        "news_sent": news_sent,
        "used_llm": used_llm,
    }))
    if len(arr) > 60:
        state["audit"] = arr[-60:]


def settle_shadow_results(
    state: dict[str, Any],
    *,
    symbol: str,
    bars: list[dict[str, Any]] | None = None,
    last_close: float | None = None,
    now: float | None = None,
) -> int:
    """Auto-settle tracking shadow_results rows against live OHLCV bars (hit_tp / hit_sl / expired / mark-to-market)."""
    shadows = state.get("shadow_results")
    if not shadows:
        return 0
    sym = symbol.upper().strip()
    now_ts = float(now if now is not None else time.time())
    hi = lo = close = 0.0
    if bars:
        b = bars[-1]
        close = float(b.get("close") or 0.0)
        hi = float(b.get("high") or close)
        lo = float(b.get("low") or close)
    elif last_close and last_close > 0:
        hi = lo = close = float(last_close)
    if close <= 0:
        return 0

    plans_by_id = {str(p.get("id") or ""): p for p in (state.get("plans") or {}).values() if isinstance(p, dict)}
    settled_count = 0
    for r in shadows:
        if not isinstance(r, dict) or r.get("outcome") != "tracking":
            continue
        if str(r.get("symbol") or "").upper() != sym:
            continue
        p = plans_by_id.get(str(r.get("plan_id") or "")) or (state.get("plans") or {}).get(sym)
        entry = float(r.get("entry_price") or 0.0)
        if entry <= 0 and isinstance(p, dict):
            z = p.get("entry_zone") or [0.0, 0.0]
            if isinstance(z, list) and len(z) == 2:
                entry = (float(z[0]) + float(z[1])) / 2.0
        sl = float(r.get("stop_price") or (p.get("stop_price") if isinstance(p, dict) else 0.0) or 0.0)
        tp = float(r.get("take_profit_price") or (p.get("take_profit_price") if isinstance(p, dict) else 0.0) or 0.0)
        exp = float(r.get("expires_at") or (p.get("expires_at") if isinstance(p, dict) else 0.0) or 0.0)
        if entry <= 0:
            continue

        is_short = str(r.get("ai_side") or "long").lower() == "short"
        sign = -1.0 if is_short else 1.0
        hit_tp = tp > 0 and ((lo <= tp) if is_short else (hi >= tp))
        hit_sl = sl > 0 and ((hi >= sl) if is_short else (lo <= sl))
        expired = exp > 0 and now_ts >= exp

        if hit_tp:
            pnl = (tp - entry) / entry * 100.0 * sign
            r["outcome"] = "hit_tp"
            r["pnl_pct"] = round(pnl, 2)
            r["settled_at"] = now_ts
            r["note"] = f"止盈命中 @ {tp:.2f}（入场 {entry:.2f} / 净收益 {pnl:+.2f}%）"
            settled_count += 1
        elif hit_sl:
            pnl = (sl - entry) / entry * 100.0 * sign
            r["outcome"] = "hit_sl"
            r["pnl_pct"] = round(pnl, 2)
            r["settled_at"] = now_ts
            r["note"] = f"止损触发 @ {sl:.2f}（入场 {entry:.2f} / 净收益 {pnl:+.2f}%）"
            settled_count += 1
        elif expired:
            pnl = (close - entry) / entry * 100.0 * sign
            r["outcome"] = "expired"
            r["pnl_pct"] = round(pnl, 2)
            r["settled_at"] = now_ts
            r["note"] = f"计划到期按现价 {close:.2f} 结算（入场 {entry:.2f} / 收益 {pnl:+.2f}%）"
            settled_count += 1
        else:
            pnl = (close - entry) / entry * 100.0 * sign
            r["pnl_pct"] = round(pnl, 2)
            r["mark_price"] = round(close, 4)
    return settled_count


def _record_reject(state: dict[str, Any], sym: str, reason: str, now: float) -> None:
    arr = state.setdefault("rejected_plans", [])
    arr.append({"ts": now, "symbol": sym, "reason": reason[:140]})
    if len(arr) > 15:
        del arr[:-15]


def compute_structural_plan_levels(
    *,
    side: str,
    structure: dict[str, Any],
    horizon: str = "swing",
    rr_target: float = 2.0,
) -> dict[str, Any] | None:
    """Pure-code deterministic pricing from live K-line structure & ATR floor (LLM never invents prices)."""
    if not structure or not structure.get("available"):
        return None
    price = float(structure.get("last_close") or 0.0)
    if price <= 0:
        return None
    sym = str(structure.get("symbol") or "").upper()
    atr_pct = float(structure.get("atr1h_pct") or 0.0) / 100.0
    if atr_pct <= 0:
        atr_pct = 0.015
    min_stop_pct = compute_min_struct_stop_pct(sym, atr_pct * 100.0, horizon)
    stop_pct = max(min_stop_pct * 1.15, atr_pct * 1.8)
    band_half = min(stop_pct * 0.12, max(0.001, atr_pct * 0.15))

    is_short = str(side or "long").lower() == "short"
    if not is_short:
        lo = price * (1.0 - band_half)
        hi = price * (1.0 + band_half)
        mid = (lo + hi) / 2.0
        struct_px = mid * (1.0 - stop_pct * 0.65)
        stop_px = mid * (1.0 - stop_pct)
        risk_dist = mid - stop_px
        tp1_px = mid + 1.5 * risk_dist
        tp_px = mid + max(rr_target, 2.0) * risk_dist
    else:
        lo = price * (1.0 - band_half)
        hi = price * (1.0 + band_half)
        mid = (lo + hi) / 2.0
        struct_px = mid * (1.0 + stop_pct * 0.65)
        stop_px = mid * (1.0 + stop_pct)
        risk_dist = stop_px - mid
        tp1_px = max(0.0, mid - 1.5 * risk_dist)
        tp_px = max(0.0, mid - max(rr_target, 2.0) * risk_dist)

    return {
        "entry_zone": [round(lo, 4), round(hi, 4)],
        "structure_price": round(struct_px, 4),
        "stop_price": round(stop_px, 4),
        "tp1_price": round(tp1_px, 4),
        "take_profit_price": round(tp_px, 4),
        "pricing_source": "code_structural",
    }


def _arm_plan(state: dict[str, Any], d: dict[str, Any], structure: dict[str, Any], now: float) -> bool:
    sym = str(d.get("symbol") or "").upper()
    action = str(d.get("action") or "")
    if not action and d.get("side") in ("long", "short"):
        action = "open_long" if d["side"] == "long" else "open_short"
    if action not in ("open_long", "open_short"):
        return False
    conf = float(d.get("confidence") or 0.0)
    if conf < POLICY["min_confidence"]:
        _record_reject(state, sym, f"置信度 {conf:.2f} < {POLICY['min_confidence']:.2f}", now)
        return False
    zone = d.get("entry_zone")
    if not (isinstance(zone, list) and len(zone) == 2):
        lo_raw = float(d.get("entry_low") or 0.0)
        hi_raw = float(d.get("entry_high") or lo_raw)
        if lo_raw > 0 and hi_raw >= lo_raw:
            zone = [lo_raw, hi_raw]
    stop = float(d.get("stop_price") or 0.0)
    tp = float(d.get("take_profit_price") or 0.0)
    tp1 = float(d.get("tp1_price") or 0.0)
    struct_px = float(d.get("structure_price") or 0.0)
    pricing_source = "explicit"

    # Phase 3 (LLM 去定价权): when LLM outputs Regime Bias only (no prices) or requests code pricing,
    # pure deterministic code computes exact structural entry/SL/TP1/TP2 from live K-line structure.
    has_explicit_prices = bool(
        isinstance(zone, list) and len(zone) == 2 and float(zone[0]) > 0 and stop > 0 and tp > 0 and struct_px > 0
    )
    if (not has_explicit_prices) or str(d.get("pricing_mode") or "") == "code_structural":
        struct_sym_chk = str(structure.get("symbol") or "").upper()
        if structure.get("available") and (not struct_sym_chk or struct_sym_chk == sym):
            auto_lvl = compute_structural_plan_levels(
                side="long" if action == "open_long" else "short",
                structure=structure,
                horizon=str(d.get("horizon") or "swing"),
                rr_target=max(2.0, float(d.get("rr_target") or 2.0)),
            )
            if auto_lvl:
                zone = auto_lvl["entry_zone"]
                struct_px = auto_lvl["structure_price"]
                stop = auto_lvl["stop_price"]
                tp1 = auto_lvl["tp1_price"]
                tp = auto_lvl["take_profit_price"]
                pricing_source = "code_structural"
    if not (isinstance(zone, list) and len(zone) == 2 and float(zone[0]) > 0 and float(zone[1]) >= float(zone[0])):
        _record_reject(state, sym, "缺少有效入场区间 entry_zone", now)
        return False
    lo, hi = float(zone[0]), float(zone[1])
    sign = 1.0 if action == "open_long" else -1.0
    if not (stop > 0 and tp > 0 and struct_px > 0):
        _record_reject(state, sym, "止损/止盈/结构位不完整", now)
        return False
    # Hard structural ordering: long => stop < structure < lo <= hi < tp
    if sign > 0 and not (stop < struct_px < lo and tp > hi):
        _record_reject(state, sym, "多单价位顺序违规(需 stop < structure < entry < tp)", now)
        return False
    if sign < 0 and not (stop > struct_px > hi and tp < lo):
        _record_reject(state, sym, "空单价位顺序违规(需 stop > structure > entry > tp)", now)
        return False
    mid_entry = (lo + hi) / 2.0
    struct_sym = str(structure.get("symbol") or "").upper()
    same_sym = bool(struct_sym) and struct_sym == sym
    ref_close = float(structure.get("last_close") or 0.0) if (structure.get("available") and same_sym) else 0.0
    if ref_close > 0:
        dev_pct = abs(mid_entry - ref_close) / ref_close
        if dev_pct > 0.20:
            _record_reject(state, sym, f"入场均价 {mid_entry:.2f} 偏离现价 {ref_close:.2f} 达 {dev_pct*100:.1f}% (>20%)", now)
            return False
    atr_pct = float(structure.get("atr1h_pct") or 0.0) if same_sym else 0.0
    horizon = str(d.get("horizon") or "swing")
    min_stop_pct = compute_min_struct_stop_pct(sym, atr_pct, horizon)
    actual_stop_pct = abs(mid_entry - stop) / mid_entry
    if actual_stop_pct < min_stop_pct:
        _record_reject(state, sym, f"止损过窄 {actual_stop_pct*100:.2f}% < ATR地板 {min_stop_pct*100:.2f}%", now)
        return False
    friction = mid_entry * POLICY["friction"]
    rr = (abs(tp - mid_entry) - friction) / (abs(mid_entry - stop) + friction)
    if rr < POLICY["min_rr_ratio"]:
        _record_reject(state, sym, f"净盈亏比 {rr:.2f} < {POLICY['min_rr_ratio']:.2f}", now)
        return False

    plans = state.setdefault("plans", {})
    if len(plans) >= 12 and sym not in plans:
        return False
    plans[sym] = {
        "id": f"P{int(now)}_{sym}",
        "symbol": sym,
        "side": "long" if sign > 0 else "short",
        "event_id": str(d.get("event_id") or ""),
        "playbook": str(d.get("playbook") or "catalyst_breakout"),
        "horizon": horizon,
        "entry_zone": [round(lo, 4), round(hi, 4)],
        "structure_price": round(struct_px, 4),
        "stop_price": round(stop, 4),
        "tp1_price": round(tp1 if tp1 > 0 else (mid_entry + sign * 1.5 * abs(mid_entry - stop)), 4),
        "take_profit_price": round(tp, 4),
        "pricing_source": pricing_source,
        "invalidation_condition": str(d.get("invalidation_condition") or "")[:120],
        "rr_net": round(rr, 2),
        "confidence": round(conf, 2),
        "status": "armed",
        "reason": str(d.get("reason") or "")[:120],
        "created_at": now,
        "expires_at": now + max(15, min(2880, int(d.get("expire_minutes") or 180))) * 60,
    }
    state["funnel"]["plans_armed"] = int(state["funnel"].get("plans_armed", 0)) + 1
    shadows = state.setdefault("shadow_results", [])
    shadows.append({
        "ts": now,
        "symbol": sym,
        "plan_id": plans[sym]["id"],
        "ai_side": "long" if sign > 0 else "short",
        "baseline_side": "flat",
        "entry_price": round(mid_entry, 4),
        "stop_price": round(stop, 4),
        "take_profit_price": round(tp, 4),
        "expires_at": plans[sym]["expires_at"],
        "outcome": "tracking",
        "pnl_pct": 0.0,
        "note": f"已装配追踪（入场 {mid_entry:.2f} / 止损 {stop:.2f} / 止盈 {tp:.2f} / 净R:R {rr:.2f}）",
    })
    if len(shadows) > 30:
        del shadows[:-30]
    return True


def _apply_ai_updates(state: dict[str, Any], parsed: dict[str, Any], valid_ev_ids: set[str], structure: dict[str, Any], now: float) -> None:
    if parsed.get("market_bias"):
        state["last_bias"] = str(parsed["market_bias"])[:200]
    decisions_raw = parsed.get("decisions") or []
    dec_note = str(parsed.get("decision_note") or "").strip()
    target_sym = str(structure.get("symbol") or "").upper()
    if not decisions_raw and (dec_note or parsed.get("market_bias")):
        _record_reject(
            state,
            target_sym or "TARGET",
            f"模型未出单：{dec_note or state.get('last_bias', '当前盈亏比或催化不足')[:100]}",
            now,
        )

    # 1. Macro regimes + reserve (grey rhinos / latent)
    for ru in (parsed.get("regime_updates") or [])[:5]:
        rid = str(ru.get("regime_id") or "").strip()[:60]
        if not rid:
            continue
        status = ru.get("status") if ru.get("status") in REGIME_STATUSES else "stalemate"
        direction = ru.get("direction") if ru.get("direction") in REGIME_DIRECTIONS else "neutral"
        ev_refs = [x for x in (ru.get("evidence_ids") or []) if x in valid_ev_ids]
        target = state["macro_regimes"].get(rid) or state["reserve"].get(rid) or {
            "regime_id": rid,
            "created_at": now,
            "support": [],
            "oppose": [],
            "revision": 0,
        }
        target.update({
            "title": str(ru.get("title") or rid)[:80],
            "status": status,
            "direction": direction,
            "summary": str(ru.get("summary") or "")[:180],
            "category": str(ru.get("category") or "其他"),
            "grey_rhino": bool(ru.get("grey_rhino")),
            "invalidation": str(ru.get("invalidation") or "")[:140],
            "updated_at": now,
            "revision": int(target.get("revision", 0)) + 1,
        })
        bucket = "oppose" if ru.get("effect") == "oppose" else "support"
        for eid in ev_refs:
            if eid not in target[bucket]:
                target[bucket].append(eid)
        if status == "ended" or target["grey_rhino"]:
            state["macro_regimes"].pop(rid, None)
            state["reserve"][rid] = target
        else:
            state["reserve"].pop(rid, None)
            if len(state["macro_regimes"]) < MAX_MACRO_REGIMES or rid in state["macro_regimes"]:
                state["macro_regimes"][rid] = target
            else:
                state["reserve"][rid] = target

    # 2. Hot/Cold Event Pool
    for eu in (parsed.get("event_updates") or [])[:6]:
        eid = str(eu.get("event_id") or "").strip()[:80]
        if not eid:
            continue
        stage = eu.get("stage") if eu.get("stage") in EVENT_STAGES else "emerging"
        tier = eu.get("tier") if eu.get("tier") in ("structural", "sector", "pulse") else "pulse"
        ev_refs = [x for x in (eu.get("evidence_ids") or []) if x in valid_ev_ids]
        ev_obj = state["events"].get(eid) or state["cold_events"].get(eid) or {
            "event_id": eid,
            "created_at": now,
            "evidence_ids": [],
            "revision": 0,
        }
        ev_obj.update({
            "title": str(eu.get("title") or eid)[:100],
            "stage": stage,
            "tier": tier,
            "symbols": [str(x).upper() for x in (eu.get("symbols") or [])][:6],
            "pricing": (eu.get("pricing") or [])[:4],
            "reason": str(eu.get("reason") or "")[:180],
            "updated_at": now,
            "revision": int(ev_obj.get("revision", 0)) + 1,
        })
        for ref in ev_refs:
            if ref not in ev_obj["evidence_ids"]:
                ev_obj["evidence_ids"].append(ref)
        if stage in ("resolved", "invalidated"):
            state["events"].pop(eid, None)
            state["cold_events"].pop(eid, None)
        elif stage in ("fading", "tail") and tier in ("structural", "sector"):
            state["events"].pop(eid, None)
            state["cold_events"][eid] = ev_obj
        else:
            state["cold_events"].pop(eid, None)
            state["events"][eid] = ev_obj

    # Trim hot -> cold
    if len(state["events"]) > MAX_ACTIVE_EVENTS:
        sorted_ids = sorted(state["events"].keys(), key=lambda k: state["events"][k].get("updated_at", 0))
        for drop_id in sorted_ids[: len(state["events"]) - MAX_ACTIVE_EVENTS]:
            ev_drop = state["events"].pop(drop_id)
            if ev_drop.get("tier") in ("structural", "sector"):
                state["cold_events"][drop_id] = ev_drop
    if len(state["cold_events"]) > MAX_COLD_EVENTS:
        c_ids = sorted(state["cold_events"].keys(), key=lambda k: state["cold_events"][k].get("updated_at", 0))
        for drop_id in c_ids[: len(state["cold_events"]) - MAX_COLD_EVENTS]:
            state["cold_events"].pop(drop_id, None)

    # 3. Thesis / Spike Watches
    watches = state.setdefault("spike_watches", {})
    for wu in (parsed.get("watch_updates") or [])[:6]:
        sym = str(wu.get("symbol") or "").upper()
        if not sym:
            continue
        if wu.get("status") == "closed":
            watches.pop(sym, None)
            continue
        kind = "thesis" if wu.get("kind") == "thesis" else "spike"
        if sym not in watches:
            existing_kind = sum(1 for v in watches.values() if v.get("kind") == kind)
            if existing_kind >= (MAX_THESIS_WATCHES if kind == "thesis" else MAX_SPIKE_SLOTS):
                continue
        watches[sym] = {
            "symbol": sym,
            "kind": kind,
            "dir": wu.get("dir") if wu.get("dir") in ("up", "down") else "up",
            "status": str(wu.get("status") or "observing"),
            "event_id": str(wu.get("event_id") or ""),
            "confirm_level": wu.get("confirm_level"),
            "invalidate_level": wu.get("invalidate_level"),
            "note": str(wu.get("note") or "")[:100],
            "updated_at": now,
        }

    # 4. Arm strictly validated wave plans
    for d in (parsed.get("decisions") or [])[:4]:
        _arm_plan(state, d, structure, now)


def _ingest_news_batch(
    state: dict[str, Any],
    raw_items: list[dict[str, Any]],
    allowed_channels: set[str],
    now: float,
) -> list[dict[str, Any]]:
    accepted: list[dict[str, Any]] = []
    seen = state.setdefault("seen_news", {})
    for it in raw_items:
        no = str(it.get("no") or "")
        if not no or no in seen:
            continue
        seen[no] = now
        state["funnel"]["received"] = int(state["funnel"].get("received", 0)) + 1
        ok, skip_reason, tier, matched = classify_news_item(it, allowed_channels, now)
        if not ok:
            state["funnel"]["filtered"] = int(state["funnel"].get("filtered", 0)) + 1
            state["noise_news"].append({
                "at": now,
                "origin": it.get("origin", ""),
                "channel": it.get("channel", ""),
                "skip_reason": skip_reason,
                "title": str(it.get("title") or "")[:120],
            })
            continue
        state["funnel"]["triggered"] = int(state["funnel"].get("triggered", 0)) + 1
        enriched = {
            **it,
            "signal_tier": tier,
            "matched_symbols": matched,
        }
        enriched["evidence_id"] = _add_evidence(state, enriched, now)
        state["news_history"].append(enriched)
        accepted.append(enriched)

    if len(seen) > 2000:
        for k in list(seen.keys())[:500]:
            seen.pop(k, None)
    state["news_history"] = state["news_history"][-60:]
    state["noise_news"] = state["noise_news"][-30:]
    return accepted


def get_public_event_state(
    data_dir: Path,
    *,
    symbol: str = "BTCUSDT",
    market: str = "crypto",
    structure: dict[str, Any] | None = None,
    state_override: dict[str, Any] | None = None,
    cfg_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    now = time.time()
    state = state_override if state_override is not None else load_event_state(data_dir)
    _prune_buckets(state, now)
    cfg = cfg_override if cfg_override is not None else load_event_config(data_dir)
    sess = get_market_session_info(symbol, market, now)
    return {
        "schema": 3,
        "policy": POLICY,
        "session": sess,
        "structure": structure,
        "config": {
            "channels": cfg["channels"],
            "max_daily_calls": cfg["max_daily_calls"],
            "enabled": cfg["enabled"],
            "auto_patrol_enabled": bool(cfg.get("auto_patrol_enabled", True)),
            "patrol_interval_min": int(cfg.get("patrol_interval_min", 60)),
            "daily_review_enabled": bool(cfg.get("daily_review_enabled", True)),
            "daily_review_hour_bjt": int(cfg.get("daily_review_hour_bjt", 8)),
            "jin10_configured": bool(cfg.get("jin10_api_key")),
        },
        "scheduler": state.get("scheduler", {}),
        "rejected_plans": list(reversed(state.get("rejected_plans", [])[-15:])),
        "ai_provider": get_ai_provider_status(),
        "token_bucket": {
            "tier0_hour": len(state["tier0_call_history"]),
            "tier0_max_hour": POLICY["tier0_max_per_hour"],
            "tier1_hour": len(state["tier1_call_history"]),
            "tier1_max_hour": POLICY["tier1_max_per_hour"],
            "daily_digest": int(state.get("daily_usage", {}).get("digest", 0)),
            "daily_max": cfg["max_daily_calls"],
        },
        "last_bias": state.get("last_bias", ""),
        "last_ai_at": state.get("last_ai_at", 0.0),
        "funnel": state.get("funnel", {}),
        "news_sources": state.get("news_sources", {}),
        "macro_regimes": list(state.get("macro_regimes", {}).values()),
        "reserve": list(state.get("reserve", {}).values()),
        "events": list(state.get("events", {}).values()),
        "cold_events": list(state.get("cold_events", {}).values()),
        "spike_watches": list(state.get("spike_watches", {}).values()),
        "plans": list(state.get("plans", {}).values()),
        "shadow_results": state.get("shadow_results", [])[-20:],
        "news_history": list(reversed(state.get("news_history", [])[-25:])),
        "noise_news": list(reversed(state.get("noise_news", [])[-15:])),
        "macro_calendar": state.get("macro_calendar", [])[:10],
        "audit": [normalize_audit_entry(a) for a in reversed(state.get("audit", [])[-20:]) if isinstance(a, dict)],
        "risk": state.get("risk", {}),
    }


def ingest_manual_headline(
    data_dir: Path,
    *,
    title: str,
    symbol: str = "",
    channel: str = "manual",
) -> dict[str, Any]:
    now = time.time()
    state = load_event_state(data_dir)
    cfg = load_event_config(data_dir)
    allowed = {c.strip().lower() for c in cfg["channels"].split(",") if c.strip()}
    item = {
        "no": f"manual:{int(now * 1000)}",
        "origin": "manual",
        "channel": channel,
        "title": title.strip()[:220],
        "description": title.strip()[:600],
        "published_at": now,
    }
    accepted = _ingest_news_batch(state, [item], allowed, now)
    if accepted and symbol and _clean_coin(symbol) not in accepted[0]["matched_symbols"]:
        accepted[0]["matched_symbols"].insert(0, _clean_coin(symbol))
    save_event_state(data_dir, state)
    return {"accepted": len(accepted), "items": accepted}


async def run_event_cycle(
    data_dir: Path,
    *,
    symbol: str,
    market: str,
    interval: str,
    bars: list[dict[str, Any]],
    force: bool = True,
) -> dict[str, Any]:
    now = time.time()
    state = load_event_state(data_dir)
    cfg = load_event_config(data_dir)
    allowed = {c.strip().lower() for c in cfg["channels"].split(",") if c.strip()}
    structure = compute_bar_structure(bars, symbol=symbol, market=market)

    # Fetch Phase 2 live news sources in parallel
    eqn_res, jin10_res = await asyncio.gather(
        asyncio.to_thread(_fetch_eqn_news_sync),
        asyncio.to_thread(_fetch_jin10_mcp_sync, cfg.get("jin10_api_key", "")),
    )
    state["news_sources"]["eqn"] = {
        "available": eqn_res["available"],
        "reason": eqn_res["reason"],
        "last_at": now,
    }
    state["news_sources"]["jin10"] = {
        "available": jin10_res["available"],
        "reason": jin10_res["reason"],
        "last_at": now,
    }
    if jin10_res.get("calendar"):
        state["macro_calendar"] = jin10_res["calendar"][:10]

    raw_items = (eqn_res.get("items") or []) + (jin10_res.get("items") or [])
    new_accepted = _ingest_news_batch(state, raw_items, allowed, now)

    # Feed coalesced batch: always merge newly accepted items with recent manual/high-signal memory
    hist_tail = state.get("news_history", [])[-8:]
    merged_map: dict[str, dict[str, Any]] = {}
    for item in hist_tail + new_accepted:
        k = str(item.get("no") or item.get("evidence_id") or item.get("title") or "")
        if k:
            merged_map[k] = item
    raw_for_ai = list(merged_map.values())
    batch = coalesce_digest_batch(raw_for_ai)
    sched = evaluate_ai_schedule(state, batch, now, force=force, max_daily_calls=cfg.get("max_daily_calls"))
    ai_status = get_ai_provider_status()

    used_llm = False
    ok_ai = False
    ai_failed = False
    t0 = time.perf_counter()
    if sched["fire"] and ai_status["configured"] and batch:
        valid_ev_ids = {str(e.get("id")) for e in state.get("evidence", []) if e.get("id")}
        prompt_payload = {
            "now_utc": _utc_iso(now),
            "target_symbol": symbol.upper(),
            "market": market.lower(),
            "interval": interval,
            "structure": structure,
            "macro_regimes": list(state.get("macro_regimes", {}).values())[:5],
            "active_events": list(state.get("events", {}).values())[:8],
            "news_batch": [
                {
                    "evidence_id": n.get("evidence_id"),
                    "channel": n.get("channel"),
                    "tier": n.get("signal_tier"),
                    "symbols": n.get("matched_symbols"),
                    "title": n.get("title"),
                }
                for n in batch
            ],
        }
        sys_msg = (
            "你是事件状态机 v3.0 决策器，必须且只输出合法 JSON，严格使用以下字段名：\n"
            "{\n"
            '  "market_bias": "一句话概括当前盘面+事件综合偏置",\n'
            '  "decision_note": "一句说明为什么出单或观望",\n'
            '  "regime_updates": [{"regime_id":"英文短ID","title":"主线标题","status":"developing|active|stalemate|ended","direction":"risk_on|risk_off|neutral","category":"宏观|AI|加密|地缘|其他","grey_rhino":false,"effect":"support|oppose","summary":"一句逻辑","invalidation":"失效条件","evidence_ids":["N..."]}],\n'
            '  "event_updates": [{"event_id":"英文短ID","title":"事件标题","stage":"emerging|active|fading|tail|resolved|invalidated","tier":"structural|sector|pulse","symbols":["NVDA"],"reason":"一句因果与影响","evidence_ids":["N..."]}],\n'
            '  "watch_updates": [{"symbol":"NVDA","direction":"up|down","thesis":"观察条件"}],\n'
            '  "decisions": [{"symbol":"target_symbol","side":"long|short","horizon":"swing|intraday","confidence":0.72,"entry_low":0,"entry_high":0,"structure_price":0,"stop_price":0,"take_profit_price":0,"reason":"一句理由","evidence_ids":["N..."]}]\n'
            "}\n"
            "硬规则：1) 如果 news_batch 里有 T0/T1 或与 target_symbol 相关的事件（含 manual 注入），必须在 event_updates（和/或 regime_updates）中建档。\n"
            "2) evidence_ids 只能引用输入 news_batch 中真实存在的 evidence_id。\n"
            "3) Phase 3 职责分工（LLM 仅定方向与叙事，严禁猜精确价格）：如果存在明确宏观主线或热事件方向偏置，请在 decisions 中给出 1 条方向偏置对象 {symbol, action: open_long|open_short, playbook, horizon, confidence, invalidation_condition, reason}，不要填具体价格，后端纯代码引擎将基于实时 K 线结构与 ATR 地板自动计算入场区间、止损、1.5R 减半位与 2.0R 止盈位；若无方向则填 [] 并在 decision_note 写明原因。"
        )
        try:
            raw_txt = await asyncio.wait_for(
                ai_provider.generate_ai_text(
                    [
                        {"role": "system", "content": sys_msg},
                        {"role": "user", "content": json.dumps(prompt_payload, ensure_ascii=False)},
                    ],
                    temperature=0.2,
                    max_tokens=1200,
                ),
                timeout=35.0,
            )
            parsed = _extract_json_block(raw_txt)
            if isinstance(parsed, dict):
                _apply_ai_updates(state, parsed, valid_ev_ids, structure, now)
                used_llm = True
                ok_ai = True
        except Exception:
            ai_failed = True
            state["daily_usage"]["failed"] = int(state["daily_usage"].get("failed", 0)) + 1

    # Deterministic fallback when LLM unconfigured/unavailable (still updates honest state without fake trades)
    if not used_llm and new_accepted:
        for n in new_accepted[:4]:
            eid = f"EV_{_fnv1a(n.get('title', '') + n.get('channel', ''))}"
            state["events"][eid] = {
                "event_id": eid,
                "title": n.get("title", "")[:80],
                "stage": "emerging",
                "tier": "sector" if n.get("matched_symbols") else "pulse",
                "symbols": n.get("matched_symbols", []),
                "evidence_ids": [n.get("evidence_id")],
                "reason": "未配置或跳过 LLM，已按规则建档等待研判",
                "updated_at": now,
                "revision": 1,
            }
        state["last_bias"] = (
            f"本轮捕获 {len(new_accepted)} 条有效情报；{symbol.upper()} 48h 区间位置 "
            f"{structure.get('range_pos_48h_pct', '-')}% ({structure['session']['label']})。"
        )
    elif not used_llm and not state.get("last_bias"):
        state["last_bias"] = (
            f"当前无新快讯；{symbol.upper()} 48h 位 {structure.get('range_pos_48h_pct', '-')}% · "
            f"4h 位 {structure.get('range_pos_4h_pct', '-')}% · ATR1h {structure.get('atr1h_pct', '-')}%。"
        )

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    if sched["fire"]:
        state["last_ai_at"] = now
        state["daily_usage"]["calls"] = int(state["daily_usage"].get("calls", 0)) + (1 if used_llm else 0)
        if sched["mode"] == "tier0_reflex":
            state["last_fast_at"] = now
            state["tier0_call_history"].append(now)
            state["daily_usage"]["tier0"] = int(state["daily_usage"].get("tier0", 0)) + (1 if used_llm else 0)
        else:
            state["tier1_call_history"].append(now)
            state["daily_usage"]["digest"] = int(state["daily_usage"].get("digest", 0)) + (1 if used_llm else 0)

    settle_shadow_results(state, symbol=symbol, bars=bars, last_close=structure.get("last_close"), now=now)
    append_audit(
        state,
        ts=now,
        category=str(sched["mode"]),
        action=f"{sched['mode']} · {'空间模型' if used_llm else '规则'}",
        symbol=symbol.upper(),
        detail=f"{sched['reason']} · 新入池 {len(new_accepted)} / 送研判 {len(batch)} · {elapsed_ms}ms",
        ok=(ok_ai or not used_llm) and not ai_failed,
        ms=elapsed_ms,
        news_new=len(new_accepted),
        news_sent=len(batch),
        used_llm=used_llm,
    )
    save_event_state(data_dir, state)

    return {
        "new_accepted": len(new_accepted),
        "used_llm": used_llm,
        "schedule": sched,
        "state": get_public_event_state(
            data_dir, symbol=symbol, market=market, structure=structure,
            state_override=state, cfg_override=cfg,
        ),
    }


async def run_scheduler_tick(
    data_dir: Path,
    *,
    fetch_bars_fn: Any = None,
    force_patrol: bool = False,
    force_review: bool = False,
) -> dict[str, Any]:
    """Check & execute hourly auto-patrol and 08:00 BJT daily Coach review."""
    now = time.time()
    bjt_now = datetime.datetime.fromtimestamp(now, tz=datetime.timezone(datetime.timedelta(hours=8)))
    bjt_day = bjt_now.strftime("%Y-%m-%d")
    cfg = load_event_config(data_dir)
    state = load_event_state(data_dir)
    sched = state.setdefault("scheduler", {})
    actions: list[str] = []

    # 1. Hourly auto-patrol
    interval_sec = max(15, int(cfg.get("patrol_interval_min", 60))) * 60
    last_patrol = float(sched.get("last_patrol_at") or 0.0)
    if force_patrol or (cfg.get("auto_patrol_enabled", True) and (now - last_patrol) >= interval_sec):
        bars = []
        if callable(fetch_bars_fn):
            try:
                bars = await asyncio.to_thread(fetch_bars_fn, "BTCUSDT", "crypto", "1h", 120)
            except Exception:
                bars = []
        try:
            await run_event_cycle(
                data_dir,
                symbol="BTCUSDT",
                market="crypto",
                interval="1h",
                bars=bars,
                force=False,
            )
            state = load_event_state(data_dir)
            sched = state.setdefault("scheduler", {})
            sched["last_patrol_at"] = now
            sched["last_patrol_status"] = "ok"
            append_audit(
                state,
                ts=now,
                category="auto_patrol",
                action="每小时自动巡检",
                symbol="BTCUSDT",
                detail="定时巡检已完成（BTCUSDT 1h）",
            )
            save_event_state(data_dir, state)
            actions.append("patrol")
        except Exception as exc:
            sched["last_patrol_at"] = now
            sched["last_patrol_status"] = f"error: {type(exc).__name__}"
            save_event_state(data_dir, state)

    # 2. Daily review at 08:00 BJT
    target_hour = int(cfg.get("daily_review_hour_bjt", 8))
    last_day = str(sched.get("last_daily_review_day") or "")
    due_review = (
        cfg.get("daily_review_enabled", True)
        and bjt_now.hour >= target_hour
        and last_day != bjt_day
    )
    if force_review or due_review:
        try:
            from app.services.daily_brief import run_unified_daily_brief

            rev = await run_unified_daily_brief(data_dir)
            state = load_event_state(data_dir)
            sched = state.setdefault("scheduler", {})
            sched["last_daily_review_day"] = bjt_day
            sched["last_daily_review_at"] = now
            summary = str(rev.get("summary") or "已完成三合一每日复盘")[:160]
            sched["last_daily_review_summary"] = summary
            append_audit(
                state,
                ts=now,
                category="daily_review",
                action=f"每日 {target_hour:02d}:00 复盘",
                symbol="PORTFOLIO",
                detail=summary,
            )
            save_event_state(data_dir, state)
            actions.append("daily_review")
        except Exception as exc:
            state = load_event_state(data_dir)
            sched = state.setdefault("scheduler", {})
            sched["last_daily_review_day"] = bjt_day
            sched["last_daily_review_at"] = now
            sched["last_daily_review_summary"] = f"复盘异常: {type(exc).__name__}"
            save_event_state(data_dir, state)

    return {"actions": actions, "scheduler": sched, "bjt_now": bjt_now.strftime("%Y-%m-%d %H:%M")}


def get_active_regime_bias(data_dir: Path, symbol: str) -> dict[str, Any]:
    """Phase 5 Regime Gate: return active directional bias (+1 / -1 / 0) for `symbol` from event state."""
    sym = str(symbol or "").upper().strip()
    try:
        st = load_event_state(data_dir)
    except Exception:
        return {"symbol": sym, "direction": 0, "label": "中性无事件偏置", "source": "none"}

    now = time.time()
    # 1. Direct armed / submitted wave plan for this symbol
    plan = (st.get("plans") or {}).get(sym)
    if isinstance(plan, dict) and float(plan.get("expires_at") or 0.0) > now:
        side = str(plan.get("side") or "").lower()
        if side in ("long", "short"):
            return {
                "symbol": sym,
                "direction": 1 if side == "long" else -1,
                "label": f"事件波段偏{'多' if side == 'long' else '空'} ({plan.get('playbook', 'event')})",
                "source": "plan",
                "confidence": float(plan.get("confidence") or 0.0),
            }

    # 2. Active macro regimes affecting this symbol or market
    for rid, reg in (st.get("macro_regimes") or {}).items():
        if not isinstance(reg, dict):
            continue
        assets = [str(a).upper() for a in (reg.get("affected_assets") or [])]
        if sym in assets or "ALL" in assets or ("CRYPTO" in assets and sym.endswith("USDT")):
            bias = str(reg.get("bias") or reg.get("direction") or "").lower()
            if bias in ("bullish", "long", "risk_on"):
                return {"symbol": sym, "direction": 1, "label": f"宏观主线偏多 ({rid})", "source": "macro_regime"}
            if bias in ("bearish", "short", "risk_off"):
                return {"symbol": sym, "direction": -1, "label": f"宏观主线偏空 ({rid})", "source": "macro_regime"}

    return {"symbol": sym, "direction": 0, "label": "中性无事件偏置", "source": "none"}


def list_active_regime_biases(data_dir: Path, symbols: list[str]) -> list[dict[str, Any]]:
    return [get_active_regime_bias(data_dir, s) for s in symbols]
