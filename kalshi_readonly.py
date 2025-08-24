#!/usr/bin/env python3
"""
kalshi_readonly.py
Public (no-auth) Kalshi market-data client + orderbook helpers.

Docs:
- Public base: https://api.elections.kalshi.com/trade-api/v2
- Get markets (with filters like status/series_ticker)
- Get orderbook: /markets/{ticker}/orderbook
- Orderbook shows bids only; derive asks via reciprocity:
    YES_ASK = 100 - best NO bid
    NO_ASK  = 100 - best YES bid
Prices below are exposed in DOLLARS (0.00..1.00).
"""
from __future__ import annotations
import time
import typing as t
try:
    import requests
except ImportError as e:
    raise ImportError("The 'requests' library is not installed. Please install it using 'pip install requests'.") from e

KALSHI_BASE = "https://api.elections.kalshi.com/trade-api/v2"

class KalshiClient:
    def __init__(self, base_url: str = KALSHI_BASE, timeout: float = 15.0, sleep: float = 0.15):
        self.base_url = base_url.rstrip("/")
        self.s = requests.Session()
        self.timeout = timeout
        self.sleep = sleep

    def get_markets(self, status: str = "open", series_ticker: str | None = None,
                    limit: int = 500, use_pagination: bool = True) -> list[dict]:
        """
        GET /markets?status=open[&series_ticker=...]
        Cursor pagination supported; we walk until we reach 'limit' or run out.
        """
        got: list[dict] = []
        cursor = None
        while True:
            params: dict[str, t.Any] = {"status": status}
            if series_ticker:
                params["series_ticker"] = series_ticker
            if cursor:
                params["cursor"] = cursor
            r = self.s.get(f"{self.base_url}/markets", params=params, timeout=self.timeout)
            r.raise_for_status()
            j = r.json()
            mkts = j.get("markets", [])
            got.extend(mkts)
            cursor = j.get("cursor") or None
            if not use_pagination or not cursor or len(got) >= limit:
                break
            if self.sleep:
                time.sleep(self.sleep)
        return got[:limit]

    def get_event(self, event_ticker: str) -> dict:
        r = self.s.get(f"{self.base_url}/events/{event_ticker}", timeout=self.timeout)
        r.raise_for_status()
        return r.json().get("event", {})

    def get_orderbook(self, ticker: str) -> dict:
        r = self.s.get(f"{self.base_url}/markets/{ticker}/orderbook", timeout=self.timeout)
        r.raise_for_status()
        return r.json().get("orderbook", {})

    @staticmethod
    def _best_bid_cents(levels: list[list[int]]) -> tuple[int | None, int | None]:
        """
        levels: array like [[price_cents, qty], ...] sorted ascending by price
        Returns (best_price_cents, qty) or (None, None)
        """
        if not levels:
            return None, None
        price, qty = levels[-1]
        return int(price), int(qty)

    def top_of_book(self, ticker: str) -> dict:
        """
        Returns a dict with YES/NO best bid/ask (in dollars) and sizes (contracts).
        YES_ASK (¢) = 100 - best NO bid (¢)
        NO_ASK  (¢) = 100 - best YES bid (¢)
        """
        ob = self.get_orderbook(ticker)
        y_bid_c, y_bid_q = self._best_bid_cents(ob.get("yes", []))
        n_bid_c, n_bid_q = self._best_bid_cents(ob.get("no", []))

        yes_bid = (y_bid_c or 0) / 100.0 if y_bid_c is not None else None
        no_bid  = (n_bid_c or 0) / 100.0 if n_bid_c is not None else None

        # implied asks from opposite-side best bid
        yes_ask = (100 - n_bid_c) / 100.0 if n_bid_c is not None else None
        no_ask  = (100 - y_bid_c) / 100.0 if y_bid_c is not None else None

        return {
            "yes_bid": yes_bid, "yes_bid_qty": y_bid_q,
            "yes_ask": yes_ask, "yes_ask_qty": n_bid_q,   # ask qty equals opposite best-bid qty
            "no_bid":  no_bid,  "no_bid_qty":  n_bid_q,
            "no_ask":  no_ask,  "no_ask_qty":  y_bid_q,
        }

    @staticmethod
    def normalize_market(m: dict) -> dict:
        # yes_price from /markets is in cents (int) when present
        yp = m.get("yes_price")
        yp_d = float(yp) / 100.0 if isinstance(yp, (int, float)) else None
        return {
            "venue": "kalshi",
            "ticker": m.get("ticker"),
            "title": m.get("title"),
            "status": m.get("status"),
            "category": m.get("category"),
            "event_ticker": m.get("event_ticker"),
            "yes_price": yp_d,
            "url": f"https://kalshi.com/markets/{str(m.get('ticker') or '').lower()}",
        }
