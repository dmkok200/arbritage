#!/usr/bin/env python3
"""
cross_venue_compare.py (v5)
Compare Polymarket x Kalshi markets:
- Uses robust Polymarket title extraction (PMClient.market_title)
- Topic filter and anchor-overlap gating
- Month/year alignment optional
- Fuzzy matching
- Min size filter
- Logs ALL checked pairs to CSV/Excel, and only profitable ones to Trades
"""

from __future__ import annotations
import argparse, csv, re, time, math
from decimal import Decimal, ROUND_DOWN
from typing import Dict, List, Optional, Set, Tuple
from pathlib import Path
try:
    from rapidfuzz.fuzz import token_set_ratio
    HAVE_RAPIDFUZZ = True
except Exception:
    HAVE_RAPIDFUZZ = False

from polymarket_readonly import PMClient
from kalshi_readonly import KalshiClient

# ---- Defaults ----
EDGE_BPS_DEFAULT = 50
TOP_MATCHES_DEFAULT = 800
PER_POLY_EVAL_DEFAULT = 3
PER_POLY_CHECKED_DEFAULT = 3
CHECKED_CSV_DEFAULT = "cross_venue_checked.csv"
TRADES_CSV_DEFAULT = "cross_venue_trades.csv"
EXCEL_DEFAULT = "cross_venue_results.xlsx"
MIN_SIM_EVAL_DEFAULT = 0.35

STOPWORDS = {"will","the","a","an","is","are","to","of","in","on","at","by","and","or"}
MONTHS = {"jan","january","feb","february","mar","march","apr","april","may","jun","june",
          "jul","july","aug","august","sep","sept","september","oct","october","nov","november","dec","december"}

TOPIC_ANCHORS = {
    "politics":{"election","vote","president","parliament","senate","house","primary","nomination","referendum"},
    "macro":{"cpi","inflation","rate","rates","fed","fomc","gdp","unemployment","payrolls","jobs","pce","core","nonfarm","nfp","boe","ecb"},
    "sports":{"vs","match","game","winner","league","cup","season","final"},
    "crypto":{"bitcoin","btc","ethereum","eth","crypto","token","airdrop","halving"},
    "weather":{"hurricane","storm","temperature","rain","el","nino","la","nina"}
}

# ---- Helpers ----
def _tokens(s:str)->List[str]:
    s = (s or "").lower()
    s = re.sub(r"[^a-z0-9 ]+"," ",s)
    return [t for t in s.split() if t and t not in STOPWORDS]

def jaccard(a:Set[str], b:Set[str])->float:
    return len(a&b)/len(a|b) if a and b else 0.0

def fuzzy_sim(a:str,b:str)->float:
    if HAVE_RAPIDFUZZ:
        return token_set_ratio(a or "", b or "")/100.0
    return jaccard(set(_tokens(a)), set(_tokens(b)))

def month_year_signature(s:str)->Set[str]:
    s = (s or "").lower()
    out = {m for m in s.split() if m in MONTHS}
    out |= set(re.findall(r"\b\d{4}\b",s))
    return out

def _topic_from_text(title:str)->Optional[str]:
    t = (title or "").lower()
    for topic, anchors in TOPIC_ANCHORS.items():
        if any(a in t for a in anchors):
            return topic
    return None

def _pm_normalize(m: dict) -> dict:
    """
    Normalize Polymarket market variants into a common structure suitable for matching.
    - Robust title via PMClient.market_title (searches many possible keys)
    - Open/closed detection across 'active/closed' booleans or 'status/state' strings
    - YES/NO token discovery across 'tokens' or 'outcomes' arrays with varied key names
    """
    title = PMClient.market_title(m)

    # Open/closed logic
    is_active = True
    if m.get("active") is not None:
        is_active = bool(m.get("active"))
    if m.get("closed") is not None and m.get("closed"):
        is_active = False
    status = (m.get("status") or m.get("state") or "").lower()
    if status in {"closed", "settled", "resolved"}:
        is_active = False

    # YES/NO discovery
    toks = m.get("tokens") or m.get("outcomes") or []
    def _name_like_yesno(t: dict) -> str:
        return (t.get("outcome") or t.get("name") or t.get("label") or "").lower()

    y = next((t for t in toks if _name_like_yesno(t) == "yes"), None)
    n = next((t for t in toks if _name_like_yesno(t) == "no"), None)

    def _tid(t: Optional[dict]) -> Optional[str]:
        if not t: return None
        return t.get("token_id") or t.get("id") or t.get("tokenId")

    yid, nid = _tid(y), _tid(n)

    return {
        "_pm_title": title,
        "_pm_yes_id": yid,
        "_pm_no_id": nid,
        "_pm_has_binary": bool(yid and nid),
        "_pm_open": is_active,
        "_raw": m,
    }

# ---- Matching ----
def best_k_overlaps(pm:List[dict], k:List[dict], per_poly:int, min_sim:float)->List[Tuple[dict,dict,float]]:
    pairs=[]
    for p in pm:
        pt = p.get("_pm_title") or ""
        cand=[]
        for km in k:
            s=fuzzy_sim(pt, km.get("title") or "")
            if s>=min_sim:
                cand.append((km,s))
        cand.sort(key=lambda x:x[1],reverse=True)
        for km,s in cand[:max(1,per_poly)]:
            pairs.append((p,km,s))
    # dedup
    seen=set(); out=[]
    for p,km,s in pairs:
        key=(p.get("_raw",{}).get("condition_id") or p.get("_raw",{}).get("market_id") or p.get("_pm_yes_id"), km.get("ticker"))
        if key in seen: continue
        seen.add(key); out.append((p,km,s))
    return out

def pm_top(pm:PMClient, yes_id:str,no_id:str)->dict:
    by=pm.get_book(yes_id); bn=pm.get_book(no_id)
    def best(levels): 
        if not levels: return None,None
        try:
            # PM book uses price/size as strings
            from decimal import Decimal
            return Decimal(levels[0]["price"]), Decimal(levels[0]["size"])
        except Exception:
            return None, None
    y_ask,yq=best(by.get("asks",[]))
    n_ask,nq=best(bn.get("asks",[]))
    return {"yes_ask":float(y_ask) if y_ask is not None else None,"yes_ask_qty":float(yq or 0),
            "no_ask":float(n_ask) if n_ask is not None else None,"no_ask_qty":float(nq or 0)}

def row_writer(path:str, rows:List[Dict]):
    import csv
    if not rows: return
    new=not Path(path).exists()
    with open(path,"a",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0].keys()))
        if new: w.writeheader()
        for r in rows: w.writerow(r)

# ---- Main ----
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--top",type=int,default=TOP_MATCHES_DEFAULT)
    ap.add_argument("--per_poly_eval",type=int,default=PER_POLY_EVAL_DEFAULT)
    ap.add_argument("--per_poly_checked",type=int,default=PER_POLY_CHECKED_DEFAULT)
    ap.add_argument("--edge_bps",type=int,default=EDGE_BPS_DEFAULT)
    ap.add_argument("--pages_pm",type=int,default=6)
    ap.add_argument("--pm_source",choices=["full","simplified"],default="full")
    ap.add_argument("--min_sim_eval",type=float,default=MIN_SIM_EVAL_DEFAULT)
    ap.add_argument("--topic",choices=["politics","macro","sports","crypto","weather","all"],default="politics")
    ap.add_argument("--require_anchor_overlap",action="store_true")
    ap.add_argument("--require_month_match",action="store_true")
    ap.add_argument("--min_qty",type=float,default=0.0)
    ap.add_argument("--checked_csv",default=CHECKED_CSV_DEFAULT)
    ap.add_argument("--trades_csv",default=TRADES_CSV_DEFAULT)
    ap.add_argument("--excel",default=EXCEL_DEFAULT)
    args=ap.parse_args()

    pmc=PMClient(); kcl=KalshiClient()
    pm_raw = list(pmc.iter_markets_full(args.pages_pm)) if args.pm_source=="full" else list(pmc.iter_simplified_markets(args.pages_pm))
    pm_norm = [_pm_normalize(m) for m in pm_raw]
    pm_markets=[m for m in pm_norm if m["_pm_open"] and m["_pm_has_binary"]]
    k_markets=[kcl.normalize_market(m) for m in kcl.get_markets(status="open",limit=2000)]

    # topic filter
    if args.topic!="all":
        pm_markets=[m for m in pm_markets if _topic_from_text(m.get("_pm_title"))==args.topic]
        k_markets=[m for m in k_markets if _topic_from_text(m.get("title"))==args.topic]

    print(f"Loaded {len(pm_markets)} {args.topic} Polymarket and {len(k_markets)} Kalshi markets")

    pairs=best_k_overlaps(pm_markets,k_markets,args.per_poly_eval,args.min_sim_eval)[:args.top]
    rows=[]; trades=[]
    now=int(time.time()); bps_thresh=Decimal(args.edge_bps)/Decimal(10000)

    for p,m,sim in pairs:
        title_pm=p.get("_pm_title") or ""
        yid=p.get("_pm_yes_id"); nid=p.get("_pm_no_id")
        if not (yid and nid): 
            continue

        pm_tob=pm_top(pmc,yid,nid); k_tob=kcl.top_of_book(m["ticker"])

        # Optional gates
        if args.require_month_match:
            if not (month_year_signature(title_pm) & month_year_signature(m.get("title") or "")):
                continue
        if args.require_anchor_overlap:
            if not (set(title_pm.lower().split()) & set((m.get("title") or "").lower().split())):
                continue

        combos=[("PM YES+K NO",pm_tob["yes_ask"],k_tob["no_ask"],pm_tob["yes_ask_qty"],k_tob["no_ask_qty"]),
                ("K YES+PM NO",k_tob["yes_ask"],pm_tob["no_ask"],k_tob["yes_ask_qty"],pm_tob["no_ask_qty"])]
        for lbl,a,b,qa,qb in combos:
            # Build a 'checked' row whenever we have price info
            if a is None or b is None:
                continue
            total=Decimal(str(a))+Decimal(str(b))
            edge=Decimal("1")-total
            size_avail = float(min(qa or 0.0, qb or 0.0))
            row={"ts":now,"pair":lbl,"title_pm":title_pm,"title_k":m.get("title"),
                 "sim":float(sim),"pm_yes_ask":pm_tob["yes_ask"],"pm_no_ask":pm_tob["no_ask"],
                 "k_yes_ask":k_tob["yes_ask"],"k_no_ask":k_tob["no_ask"],
                 "sum_cost":float(total),"edge":float(edge),"size_avail":size_avail,
                 "pm_yes_id":yid,"pm_no_id":nid,"k_ticker":m["ticker"],
                 "profitable": bool(edge>bps_thresh and size_avail>=args.min_qty)}
            rows.append(row)
            # Only add to trades when edge + size meet thresholds
            if row["profitable"]:
                trades.append(row)

    row_writer(args.checked_csv,rows); row_writer(args.trades_csv,trades)
    print(f"Wrote {len(rows)} checked and {len(trades)} trades")
    try:
        import pandas as pd
        with pd.ExcelWriter(args.excel) as xl:
            pd.DataFrame(rows).to_excel(xl,"Checked",index=False)
            pd.DataFrame(trades).to_excel(xl,"Trades",index=False)
    except Exception as e:
        print("Excel skipped:",e)

if __name__=="__main__":
    main()
