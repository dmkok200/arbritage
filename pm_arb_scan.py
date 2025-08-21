# pm_arb_scan.py
from __future__ import annotations
import csv, time
from decimal import Decimal, ROUND_DOWN
from typing import Dict, List, Optional, Tuple
from polymarket_readonly import PMClient

EDGE_BPS = 50     # 0.50c minimum edge (50 bps on $1) to log a trade
MAX_PAGES = 8     # markets pages to scan
LOG_FILE = "arb_trades.csv"

def best_level(levels: List[Dict[str, str]], side: str) -> Tuple[Optional[Decimal], Optional[Decimal]]:
    """
    Return (price, size) for best bid (side='bid') or best ask (side='ask')
    """
    if not levels:
        return None, None
    # book returns price/size as strings
    try:
        if side == "bid":
            p = Decimal(levels[0]["price"])
            q = Decimal(levels[0]["size"])
        else:
            p = Decimal(levels[0]["price"])
            q = Decimal(levels[0]["size"])
        return p, q
    except Exception:
        return None, None

def scan_once(client: PMClient) -> List[Dict]:
    """
    For each binary market, fetch YES and NO books, compute:
      - Buy-both arbitrage if ask_yes + ask_no < 1
      - Mint+sell-both arbitrage if bid_yes + bid_no > 1  (theoretical via split/merge)
    Returns a list of opportunities with executable size (min depth).
    """
    opps = []
    for m in client.iter_simplified_markets(max_pages=MAX_PAGES):
        if not (m.get("active") and not m.get("closed")):
            continue
        toks = m.get("tokens") or []
        if len(toks) != 2:
            continue
        # Map tokens by outcome
        t_yes = next((t for t in toks if (t.get("outcome") or "").lower() == "yes"), None)
        t_no  = next((t for t in toks if (t.get("outcome") or "").lower() == "no"), None)
        if not (t_yes and t_no):
            continue
        y_id, n_id = t_yes.get("token_id"), t_no.get("token_id")
        if not (y_id and n_id):
            continue

        by = client.get_book(y_id)
        bn = client.get_book(n_id)

        y_ask, y_ask_sz = best_level(by.get("asks", []), "ask")
        n_ask, n_ask_sz = best_level(bn.get("asks", []), "ask")
        y_bid, y_bid_sz = best_level(by.get("bids", []), "bid")
        n_bid, n_bid_sz = best_level(bn.get("bids", []), "bid")

        title = m.get("question") or m.get("title") or m.get("condition_id")

        # --- Buy both sides if cheaper than $1 ---
        if y_ask is not None and n_ask is not None and y_ask_sz and n_ask_sz:
            cost = y_ask + n_ask
            edge = Decimal("1.0") - cost
            if edge > Decimal(EDGE_BPS) / Decimal(10000):  # convert bps to $
                q = min(y_ask_sz, n_ask_sz).quantize(Decimal("0.0001"), rounding=ROUND_DOWN)
                if q > 0:
                    opps.append({
                        "type": "BUY_BOTH",
                        "title": title,
                        "yes_ask": float(y_ask),
                        "no_ask": float(n_ask),
                        "edge": float(edge),
                        "size": float(q),
                        "theoretical_pnl": float(edge * q),
                        "yes_id": y_id,
                        "no_id": n_id,
                    })

        # --- Mint + sell both if bids > $1 (split 1 USDC into YES+NO, then sell both) ---
        # Split/merge is part of the Conditional Tokens Framework; this is a theoretical step. :contentReference[oaicite:3]{index=3}
        if y_bid is not None and n_bid is not None and y_bid_sz and n_bid_sz:
            revenue = y_bid + n_bid
            edge = revenue - Decimal("1.0")
            if edge > Decimal(EDGE_BPS) / Decimal(10000):
                q = min(y_bid_sz, n_bid_sz).quantize(Decimal("0.0001"), rounding=ROUND_DOWN)
                if q > 0:
                    opps.append({
                        "type": "MINT_SELL_BOTH",
                        "title": title,
                        "yes_bid": float(y_bid),
                        "no_bid": float(n_bid),
                        "edge": float(edge),
                        "size": float(q),
                        "theoretical_pnl": float(edge * q),
                        "yes_id": y_id,
                        "no_id": n_id,
                    })
        time.sleep(0.05)
    return opps

def log_to_csv(rows: List[Dict], path: str = LOG_FILE):
    if not rows:
        return
    header = list(rows[0].keys())
    new_file = False
    try:
        with open(path, "r", newline="", encoding="utf-8") as _:
            pass
    except FileNotFoundError:
        new_file = True
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=header)
        if new_file:
            w.writeheader()
        for r in rows:
            w.writerow(r)

if __name__ == "__main__":
    client = PMClient()
    opps = scan_once(client)
    for o in opps[:25]:
        print(o)
    log_to_csv(opps)
    print(f"\nLogged {len(opps)} opportunities to {LOG_FILE}")
