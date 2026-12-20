"""Read-only Ondo RWA (BNB Chain / PancakeSwap) round-trip liquidity verifier.

Strictly read-only GET /bsc/api/v1/routes via KyberSwap V1. Never calls /swap or
requests private keys. Enforces 60s TTL and Pancake venue whitelist.
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Callable

BSC_USDT = "0x55d398326f99059ff775485246999027b3197955"
KYBER_BSC_ROUTES_URL = "https://aggregator-api.kyberswap.com/bsc/api/v1/routes"
PANCAKE_VENUES: frozenset[str] = frozenset(
    {
        "pancake",
        "pancake-v3",
        "pancake-stable",
        "pancake-infinity-cl",
        "pancake-infinity-bin",
        "pancakeswap",
        "pancakeswap-v2",
        "pancakeswap-v3",
    }
)
UNIT_18 = Decimal(10) ** 18
QUOTE_TTL_SECONDS = 60


class QuoteExpiredError(ValueError):
    """Raised when a read-only quote exceeds the 60s TTL."""


@dataclass(frozen=True)
class LiquidityVerdict:
    ticker: str
    contract_address: str
    notional_usdt: float
    roundtrip_cost_bps: float | None
    status: str  # PASS | WARN | DEFER
    venues: tuple[str, ...]
    quoted_at: str
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticker": self.ticker,
            "contract_address": self.contract_address,
            "notional_usdt": self.notional_usdt,
            "roundtrip_cost_bps": self.roundtrip_cost_bps,
            "status": self.status,
            "venues": list(self.venues),
            "quoted_at": self.quoted_at,
            "reason": self.reason,
        }


def _extract_venues(route_summary: dict[str, Any]) -> list[str]:
    venues: list[str] = []
    for path in route_summary.get("route", []):
        for hop in path:
            ex = str(hop.get("exchange", "")).lower().strip()
            if ex:
                venues.append(ex)
    return sorted(set(venues))


class OndoLiquidityChecker:
    """Read-only round-trip slippage & venue checker for BNB Ondo RWA contracts."""

    def __init__(
        self,
        *,
        client_id: str = "binance-us-stocks-workbench",
        max_pass_bps: float = 80.0,
        max_warn_bps: float = 200.0,
        fetcher: Callable[[str, dict[str, str]], dict[str, Any]] | None = None,
    ) -> None:
        self.client_id = client_id
        self.max_pass_bps = max_pass_bps
        self.max_warn_bps = max_warn_bps
        self._fetcher = fetcher or self._default_fetch

    def _default_fetch(self, url: str, headers: dict[str, str]) -> dict[str, Any]:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=12) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _get_route(self, token_in: str, token_out: str, amount_in_wei: int) -> dict[str, Any]:
        qs = urllib.parse.urlencode(
            {
                "tokenIn": token_in,
                "tokenOut": token_out,
                "amountIn": str(amount_in_wei),
                "includedSources": ",".join(sorted(PANCAKE_VENUES)),
            }
        )
        url = f"{KYBER_BSC_ROUTES_URL}?{qs}"
        headers = {
            "X-Client-Id": self.client_id,
            "Accept": "application/json",
            "User-Agent": "BinanceUSStocksWorkbench/1.0",
        }
        payload = self._fetcher(url, headers)
        summary = (payload.get("data") or {}).get("routeSummary")
        if not summary or not summary.get("amountOut"):
            raise ValueError("KyberSwap returned no valid routeSummary")
        return summary

    def check_roundtrip(
        self,
        *,
        ticker: str,
        contract_address: str,
        notional_usdt: float,
        now_utc: datetime | None = None,
        quoted_at_utc: datetime | None = None,
    ) -> LiquidityVerdict:
        now = now_utc or datetime.now(timezone.utc)
        q_at = quoted_at_utc or now
        if (now - q_at).total_seconds() > QUOTE_TTL_SECONDS:
            raise QuoteExpiredError(
                f"Quote older than {QUOTE_TTL_SECONDS}s TTL for {ticker}"
            )

        ticker_u = ticker.upper().strip()
        addr = contract_address.lower().strip()
        if not addr or not addr.startswith("0x") or len(addr) != 42:
            return LiquidityVerdict(
                ticker=ticker_u,
                contract_address=addr,
                notional_usdt=notional_usdt,
                roundtrip_cost_bps=None,
                status="DEFER",
                venues=(),
                quoted_at=q_at.isoformat(),
                reason="Invalid or missing BNB contract address",
            )

        amount_in_wei = int(Decimal(str(notional_usdt)) * UNIT_18)
        if amount_in_wei <= 0:
            raise ValueError("notional_usdt must be positive")

        try:
            buy_leg = self._get_route(BSC_USDT, addr, amount_in_wei)
            token_out_wei = int(buy_leg["amountOut"])
            sell_leg = self._get_route(addr, BSC_USDT, token_out_wei)
            usdt_back_wei = int(sell_leg["amountOut"])
        except Exception as exc:
            return LiquidityVerdict(
                ticker=ticker_u,
                contract_address=addr,
                notional_usdt=notional_usdt,
                roundtrip_cost_bps=None,
                status="DEFER",
                venues=(),
                quoted_at=q_at.isoformat(),
                reason=f"Route unavailable: {exc}",
            )

        venues = sorted(set(_extract_venues(buy_leg) + _extract_venues(sell_leg)))
        non_pancake = [v for v in venues if v not in PANCAKE_VENUES]
        if non_pancake:
            return LiquidityVerdict(
                ticker=ticker_u,
                contract_address=addr,
                notional_usdt=notional_usdt,
                roundtrip_cost_bps=None,
                status="DEFER",
                venues=tuple(venues),
                quoted_at=q_at.isoformat(),
                reason=f"Non-whitelisted venue(s) in route: {', '.join(non_pancake)}",
            )

        rt_loss_ratio = max(0.0, 1.0 - (usdt_back_wei / amount_in_wei))
        rt_bps = round(rt_loss_ratio * 10_000.0, 2)

        if rt_bps <= self.max_pass_bps:
            status, reason = "PASS", f"Round-trip cost {rt_bps} bps <= {self.max_pass_bps} bps"
        elif rt_bps <= self.max_warn_bps:
            status, reason = "WARN", f"Elevated round-trip cost {rt_bps} bps (warn threshold {self.max_pass_bps} bps)"
        else:
            status, reason = "DEFER", f"Excessive round-trip cost {rt_bps} bps > {self.max_warn_bps} bps"

        return LiquidityVerdict(
            ticker=ticker_u,
            contract_address=addr,
            notional_usdt=notional_usdt,
            roundtrip_cost_bps=rt_bps,
            status=status,
            venues=tuple(venues),
            quoted_at=q_at.isoformat(),
            reason=reason,
        )
