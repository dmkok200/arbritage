# polymarket_readonly.py
from __future__ import annotations
import time
from typing import Dict, List, Optional
import requests

CLOB = "https://clob.polymarket.com"
GAMMA = "https://gamma-api.polymarket.com"

class PMClient:
    def __init__(self, timeout: float = 15.0, sleep: float = 0.15):
        self.s = requests.Session()
        # Friendly headers to avoid rare CDN/proxy quirks that sometimes yield empty payloads
        self.s.headers.update({
            "User-Agent": "Mozilla/5.0",
            "Accept": "application/json",
        })
        self.timeout = timeout
        self.sleep = sleep

    # -------- Simplified markets --------
    def iter_simplified_markets(self, max_pages: int = 20):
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
                yield m.copy()
            cursor = payload.get("next_cursor", "LTE=")
            pages += 1
            if cursor == "LTE=":
                break
            if self.sleep:
                time.sleep(self.sleep)

    # -------- Full markets (richer metadata) --------
    def iter_markets_full(self, max_pages: int = 20):
        cursor = ""
        pages = 0
        while pages < max_pages:
            url = f"{CLOB}/markets"
            params = {}
            if cursor != "":
                params["next_cursor"] = cursor
            r = self.s.get(url, params=params, timeout=self.timeout)
            r.raise_for_status()
            payload = r.json()
            data = payload.get("data", [])
            for m in data:
                yield m.copy()
            cursor = payload.get("next_cursor", "LTE=")
            pages += 1
            if cursor == "LTE=":
                break
            if self.sleep:
                time.sleep(self.sleep)

    # -------- Books --------
    def get_book(self, token_id: str) -> dict:
        url = f"{CLOB}/book"
        r = self.s.get(url, params={"token_id": token_id}, timeout=self.timeout)
        r.raise_for_status()
        return r.json()

    def get_midpoint(self, token_id: str) -> Optional[float]:
        url = f"{CLOB}/midpoint"
        r = self.s.get(url, params={"token_id": token_id}, timeout=self.timeout)
        r.raise_for_status()
        j = r.json()
        mid = j.get("mid")
        try:
            return float(mid) if mid is not None else None
        except (TypeError, ValueError):
            return None

    # -------- History --------
    def get_history(self, token_id: str, interval: str = "1h"):
        url = f"{CLOB}/prices-history"
        r = self.s.get(url, params={"market": token_id, "interval": interval}, timeout=self.timeout)
        r.raise_for_status()
        return r.json().get("history", [])

    # -------- Helpers: robust title/slug --------
    @staticmethod
    def market_title(m: dict) -> str:
        for k in ("question","title","name","market_question","event_title","eventTitle","prompt"):
            v = m.get(k)
            if v:
                return str(v)
        ev = m.get("event") or {}
        for k in ("title","name","question"):
            v = ev.get(k)
            if v:
                return str(v)
        return ""

    @staticmethod
    def market_slug(m: dict) -> str:
        for k in ("market_slug","slug","marketSlug"):
            v = m.get(k)
            if v:
                return str(v)
        return ""
