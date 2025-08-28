# kalshi_readonly.py
from __future__ import annotations
import time
from typing import List, Dict, Optional, Tuple
import requests

KALSHI_BASE = "https://api.elections.kalshi.com/trade-api/v2"

class KalshiClient:
    def __init__(self, base_url: str = KALSHI_BASE, timeout: float = 15.0, sleep: float = 0.15):
        self.base_url = base_url.rstrip("/")
        self.s = requests.Session()
        self.timeout = timeout
        self.sleep = sleep

    def get_markets(self, status: str = "open", limit: int = 5000, use_pagination: bool = True) -> List[dict]:
        got: List[dict] = []
        cursor = None
        while True:
            params = {"status": status}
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

    def get_orderbook(self, ticker: str) -> dict:
        r = self.s.get(f"{self.base_url}/markets/{ticker}/orderbook", timeout=self.timeout)
        r.raise_for_status()
        return r.json().get("orderbook", {})

    @staticmethod
    def _best_bid_cents(levels: list[list[int]]) -> Tuple[Optional[int], Optional[int]]:
        if not levels: return None, None
        price_c, qty = levels[-1]
        return int(price_c), int(qty)

    def top_of_book(self, ticker: str) -> dict:
        ob = self.get_orderbook(ticker)
        y_bid_c, yq = self._best_bid_cents(ob.get("yes", []))
        n_bid_c, nq = self._best_bid_cents(ob.get("no", []))
        yes_bid = (y_bid_c / 100.0) if y_bid_c is not None else None
        no_bid  = (n_bid_c / 100.0) if n_bid_c is not None else None
        yes_ask = ((100 - n_bid_c) / 100.0) if n_bid_c is not None else None
        no_ask  = ((100 - y_bid_c) / 100.0) if y_bid_c is not None else None
        return {
            "yes_bid": yes_bid, "yes_bid_qty": yq,
            "no_bid": no_bid,   "no_bid_qty": nq,
            "yes_ask": yes_ask, "yes_ask_qty": nq,
            "no_ask": no_ask,   "no_ask_qty": yq,
        }

    @staticmethod
    def normalize_market(m: dict) -> dict:
        yp = m.get("yes_price")
        yp_d = float(yp)/100.0 if isinstance(yp, (int,float)) else None
        return {
            "venue": "kalshi",
            "ticker": m.get("ticker"),
            "title": m.get("title") or "",
            "category": m.get("category"),
            "status": m.get("status"),
            "yes_price": yp_d,
            "url": f"https://kalshi.com/markets/{str(m.get('ticker') or '').lower()}",
        }
