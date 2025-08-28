# polymarket_readonly.py
from __future__ import annotations
import time, json, pathlib
from typing import List, Dict, Optional
import requests

CLOB = "https://clob.polymarket.com"
GAMMA = "https://gamma-api.polymarket.com"

class PMClient:
    def __init__(self, timeout: float = 15.0, sleep: float = 0.15):
        self.s = requests.Session()
        self.s.headers.update({
            "User-Agent": "Mozilla/5.0",
            "Accept": "application/json",
            "Accept-Language": "en-US,en;q=0.9",
            "Connection": "keep-alive",
            "Origin": "https://polymarket.com",
            "Referer": "https://polymarket.com/",
        })
        self.timeout = timeout
        self.sleep = sleep

    # ---------- Helpers ----------
    @staticmethod
    def market_title(m: dict) -> str:
        for k in ("question","title","name","market_question","event_title","eventTitle","prompt"):
            v = m.get(k)
            if v: return str(v)
        ev = m.get("event") or {}
        for k in ("title","name","question"):
            v = ev.get(k)
            if v: return str(v)
        return ""

    def _iter_page(self, url: str, max_pages: int = 20):
        cursor = ""
        pages = 0
        while pages < max_pages:
            params = {} if cursor == "" else {"next_cursor": cursor}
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

    # ---------- Market listings ----------
    def iter_simplified_markets(self, max_pages: int = 20):
        yield from self._iter_page(f"{CLOB}/simplified-markets", max_pages=max_pages)

    def iter_markets_full(self, max_pages: int = 20):
        yield from self._iter_page(f"{CLOB}/markets", max_pages=max_pages)

    # ---------- Books / midpoints ----------
    def get_book(self, token_id: str) -> dict:
        r = self.s.get(f"{CLOB}/book", params={"token_id": token_id}, timeout=self.timeout)
        r.raise_for_status()
        return r.json()

    def get_midpoint(self, token_id: str) -> Optional[float]:
        r = self.s.get(f"{CLOB}/midpoint", params={"token_id": token_id}, timeout=self.timeout)
        r.raise_for_status()
        mid = r.json().get("mid")
        try:
            return float(mid) if mid is not None else None
        except (TypeError, ValueError):
            return None

    # ---------- Robust “fetch any” with fallbacks ----------
    def fetch_any_markets(self, max_pages: int = 10, cache_path: str = "polymarket_dump.json") -> List[dict]:
        # 1) simplified
        data = list(self.iter_simplified_markets(max_pages))
        if data: return data
        # 2) full
        data = list(self.iter_markets_full(max_pages))
        if data: return data
        # 3) gamma
        try:
            r = self.s.get(f"{GAMMA}/markets", params={"limit": 2000}, timeout=self.timeout)
            r.raise_for_status()
            j = r.json()
            arr = j.get("markets") or j.get("data") or []
            if arr: return arr
        except Exception:
            pass
        # 4) local cache (optional)
        p = pathlib.Path(cache_path)
        if p.exists():
            try:
                j = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(j, dict):
                    return j.get("data") or j.get("markets") or []
                if isinstance(j, list):
                    return j
            except Exception:
                pass
        return []
