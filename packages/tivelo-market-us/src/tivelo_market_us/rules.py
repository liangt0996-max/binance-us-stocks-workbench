"""美股及币安美股/期权交易规则与代码校验。"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

# 美股核心交易规则常量
SETTLEMENT_CYCLE_DAYS = 0         # T+0 允许当日回转交易
HAS_PRICE_LIMITS = False          # 无 A 股涨跌停限制
MIN_FRACTIONAL_QTY = Decimal("0.000000001")
DEFAULT_QUOTE_ASSET = "USDC"
DEFAULT_COMMISSION_RATE = 0.0     # 币安美股零佣金

# 核心四大美股指数 ETF (同时支持币安交易与 yfinance 历史/实时数据)
US_CORE_INDEX_NAMES: dict[str, str] = {
    "SPY": "标普500",
    "QQQ": "纳指100",
    "DIA": "道琼斯",
    "IWM": "罗素2000",
}
US_CORE_INDEX_SYMBOLS: tuple[str, ...] = tuple(US_CORE_INDEX_NAMES.keys())

_CN_SYMBOL_RE = re.compile(r"^\d{6}\.(SH|SZ|BJ)$", re.IGNORECASE)
_US_EQUITY_RE = re.compile(r"^[A-Z]{1,6}([.\-][A-Z]{1,2})?$")
# OCC 期权代码: 1-6位标的 + YYMMDD + C/P + 8位行权价(千分位), 如 NVDA260930C00100000
_OCC_OPTION_RE = re.compile(r"^[A-Z0-9]{1,6}\d{6}[CP]\d{8}$")


def is_cn_symbol(symbol: str) -> bool:
    return bool(_CN_SYMBOL_RE.match((symbol or "").strip()))


def is_occ_option_symbol(symbol: str) -> bool:
    return bool(_OCC_OPTION_RE.match((symbol or "").strip().upper()))


def is_us_equity_symbol(symbol: str) -> bool:
    s = (symbol or "").strip().upper()
    if s.startswith("^"):
        return len(s) >= 2 and s[1:].isalnum()
    return bool(_US_EQUITY_RE.match(s))


def normalize_us_symbol(symbol: str) -> str:
    """规范化美股代码: 去空格转大写，统一为币安/美股标准 Ticker。"""
    return (symbol or "").strip().upper()


def _parse_positive_decimal(value: str | float | int | None, field: str) -> Decimal:
    if value is None or str(value).strip() == "":
        raise ValueError(f"{field} 不能为空")
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{field} 不是合法数字: {value!r}") from exc
    if dec <= 0:
        raise ValueError(f"{field} 必须大于 0")
    return dec


def validate_binance_equity_order(
    *,
    symbol: str,
    side: str,
    order_type: str,
    price: str | float | None = None,
    quantity: str | float | None = None,
    notional: str | float | None = None,
    time_in_force: str = "DAY",
    trading_session: str | None = None,
) -> dict[str, str]:
    """按币安 `/sapi/v1/equity/order/place` 字段组合矩阵校验并构造参数。

    矩阵规则:
      - BUY  + LIMIT  : 必填 price, quantity, tradingSession; 禁传 notional
      - BUY  + MARKET : 必填 notional; 禁传 price, quantity, tradingSession
      - SELL + LIMIT  : 必填 price, quantity, tradingSession; 禁传 notional
      - SELL + MARKET : 必填 quantity; 禁传 price, notional, tradingSession
      - 碎股 GTC 订单  : 必须搭配 tradingSession = EXTENDED 或 24H
    """
    sym = normalize_us_symbol(symbol)
    if not is_us_equity_symbol(sym):
        raise ValueError(f"无效的美股代码: {symbol!r}")

    side_u = side.strip().upper()
    if side_u not in ("BUY", "SELL"):
        raise ValueError(f"无效的买卖方向: {side!r} (应为 BUY 或 SELL)")

    otype_u = order_type.strip().upper()
    if otype_u not in ("LIMIT", "MARKET"):
        raise ValueError(f"无效的订单类型: {order_type!r} (应为 LIMIT 或 MARKET)")

    tif_u = (time_in_force or "DAY").strip().upper()
    if tif_u not in ("DAY", "GTC"):
        raise ValueError(f"无效的有效期: {time_in_force!r} (应为 DAY 或 GTC)")

    params: dict[str, str] = {
        "symbol": sym,
        "side": side_u,
        "orderType": otype_u,
    }

    if otype_u == "LIMIT":
        if notional is not None and str(notional).strip() != "":
            raise ValueError("LIMIT 限价单不允许传入 notional")
        p_dec = _parse_positive_decimal(price, "price")
        q_dec = _parse_positive_decimal(quantity, "quantity")
        session_u = (trading_session or "RTH").strip().upper()
        if session_u not in ("RTH", "EXTENDED", "24H"):
            raise ValueError(f"无效的交易时段: {trading_session!r} (应为 RTH / EXTENDED / 24H)")
        is_fractional = (q_dec % 1) != 0
        if is_fractional and tif_u == "GTC" and session_u == "RTH":
            raise ValueError("碎股 GTC 限价单必须搭配 tradingSession=EXTENDED 或 24H")
        params["price"] = f"{p_dec.normalize():f}"
        params["quantity"] = f"{q_dec.normalize():f}"
        params["timeInForce"] = tif_u
        params["tradingSession"] = session_u
    else:
        if price is not None and str(price).strip() != "":
            raise ValueError("MARKET 市价单不允许传入 price")
        if trading_session is not None and str(trading_session).strip() != "":
            raise ValueError("MARKET 市价单不允许传入 tradingSession")
        if tif_u == "GTC":
            raise ValueError("MARKET 市价单仅支持 DAY，不支持 GTC")
        if side_u == "BUY":
            if quantity is not None and str(quantity).strip() != "":
                raise ValueError("BUY MARKET 市价买单应传入 notional (USDC 金额)，不能传 quantity")
            n_dec = _parse_positive_decimal(notional, "notional")
            params["notional"] = f"{n_dec.normalize():f}"
        else:
            if notional is not None and str(notional).strip() != "":
                raise ValueError("SELL MARKET 市价卖单应传入 quantity (股数)，不能传 notional")
            q_dec = _parse_positive_decimal(quantity, "quantity")
            params["quantity"] = f"{q_dec.normalize():f}"

    return params


def validate_binance_option_order(
    *,
    symbol: str,
    side: str,
    quantity: int | str,
    price: str | float,
    position_intent: str | None = None,
    strike_price: str | float | None = None,
    contract_type: str | None = None,
) -> dict[str, str]:
    """按币安 `/sapi/v1/equity/option/order/place` 校验期权下单参数。

    规则:
      - 仅支持 LIMIT + timeInForce=DAY + 整张合约 (>= 1)
      - positionIntent 必须与 side 匹配 (BUY_* 配 BUY, SELL_* 配 SELL)
      - 卖出 PUT 时限价不得高于行权价
    """
    sym = normalize_us_symbol(symbol)
    if not is_occ_option_symbol(sym):
        raise ValueError(f"无效的 OCC 期权合约代码: {symbol!r} (示例: NVDA260930C00100000)")

    side_u = side.strip().upper()
    if side_u not in ("BUY", "SELL"):
        raise ValueError(f"无效的买卖方向: {side!r}")

    q_dec = _parse_positive_decimal(quantity, "quantity")
    if (q_dec % 1) != 0 or q_dec < 1:
        raise ValueError("期权下单数量必须为大于等于 1 的整数张")

    p_dec = _parse_positive_decimal(price, "price")
    if p_dec < Decimal("0.01"):
        raise ValueError("期权限价权利金最低为 0.01 USD")

    if strike_price is not None and (contract_type or "").upper() == "PUT" and side_u == "SELL":
        s_dec = _parse_positive_decimal(strike_price, "strike_price")
        if p_dec > s_dec:
            raise ValueError(f"卖出 PUT 限价 ({p_dec}) 不得高于行权价 ({s_dec})")

    params: dict[str, str] = {
        "symbol": sym,
        "side": side_u,
        "quantity": str(int(q_dec)),
        "price": f"{p_dec.normalize():f}",
        "quoteAsset": DEFAULT_QUOTE_ASSET,
        "timeInForce": "DAY",
    }

    if position_intent:
        pi_u = position_intent.strip().upper()
        valid_buy = ("BUY_TO_OPEN", "BUY_TO_CLOSE")
        valid_sell = ("SELL_TO_OPEN", "SELL_TO_CLOSE")
        if side_u == "BUY" and pi_u not in valid_buy:
            raise ValueError(f"BUY 方向对应的 positionIntent 应为 {valid_buy}，收到 {pi_u}")
        if side_u == "SELL" and pi_u not in valid_sell:
            raise ValueError(f"SELL 方向对应的 positionIntent 应为 {valid_sell}，收到 {pi_u}")
        params["positionIntent"] = pi_u

    return params
