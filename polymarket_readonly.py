# polymarket_readonly.py
from __future__ import annotations
import time, math
from typing import Dict, List, Optional, Tuple
import requests

CLOB = "https://clob.polymarket.com"
GAMMA = "https://gamma-api.polymarket.com"

class PMClient:
    def __init__(self, timeout: float = 15.0, sleep: float = 0.15):
        self.s = requests.Session()
        self.timeout = timeout
        self.sleep = sleep

    # -------- Markets --------
    def iter_simplified_markets(self, max_pages: int = 20):
        """
        GET /simplified-markets?next_cursor=...  (binary tokens are included)
        """
        cursor = ""
        pages = 0
        while pages < max_pages:
            url = f"{CLOB}/simplified-markets"
            params = {}
            if cursor != "":
                params["next_cursor"] = cursor
            r = self.s.get(url, params=params, timeout=self.timeout)
            r.raise_for_status()
            payload = r.json()
            data = payload.get("data", [])
            for m in data:
                yield m
            cursor = payload.get("next_cursor", "LTE=")
            pages += 1
            if cursor == "LTE=":
                break
            if self.sleep:
                time.sleep(self.sleep)

    # -------- Pricing & books --------
    def get_book(self, token_id: str) -> dict:
        """
        GET /book?token_id=...
        """
        url = f"{CLOB}/book"
        r = self.s.get(url, params={"token_id": token_id}, timeout=self.timeout)
        r.raise_for_status()
        return r.json()

    def get_midpoint(self, token_id: str) -> Optional[float]:
        """
        GET /midpoint?token_id=...
        """
        url = f"{CLOB}/midpoint"
        r = self.s.get(url, params={"token_id": token_id}, timeout=self.timeout)
        r.raise_for_status()
        j = r.json()
        mid = j.get("mid")
        try:
            return float(mid) if mid is not None else None
        except (TypeError, ValueError):
            return None

    def get_prices(self, token_id: str) -> Dict[str, float]:
        """
        GET /price for bid/ask by side
        """
        out = {}
        for side in ("buy", "sell"):  # buy=bid, sell=ask
            url = f"{CLOB}/price"
            r = self.s.get(url, params={"token_id": token_id, "side": side}, timeout=self.timeout)
            r.raise_for_status()
            p = r.json().get("price")
            out[side] = float(p) if p is not None else math.nan
        return out

    def get_history(self, token_id: str, interval: str = "1h") -> List[Tuple[int, float]]:
        """
        GET /prices-history?market=<token_id>&interval=1h
        returns list of (t, p)
        """
        url = f"{CLOB}/prices-history"
        r = self.s.get(url, params={"market": token_id, "interval": interval}, timeout=self.timeout)
        r.raise_for_status()
        j = r.json()
        hist = []
        for row in j.get("history", []):
            hist.append((int(row["t"]), float(row["p"])))
        return hist

    # -------- Gamma (events, optional) --------
    def get_events(self, **params) -> List[dict]:
        """
        GET https://gamma-api.polymarket.com/events
        (useful later if you extend to multi-outcome / negative-risk baskets)
        """
        r = self.s.get(f"{GAMMA}/events", params=params, timeout=self.timeout)
        r.raise_for_status()
        return r.json()
