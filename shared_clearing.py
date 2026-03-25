# -*- coding: utf-8 -*-
from __future__ import annotations
import io, math, re
from typing import Optional, Dict, Tuple, List
import numpy as np
import pandas as pd

def _to_float(v):
    try:
        if v is None: return float("nan")
        s = str(v).replace(",", "").replace("₪", "").strip()
        if s == "": return float("nan")
        return float(s)
    except Exception:
        return float("nan")

def _extract_manager(name: str) -> str:
    s = str(name or "").strip()
    if not s:
        return ""
    # Keep first meaningful token pair as a simple heuristic
    parts = re.split(r"[|/\-]", s)
    s = parts[0].strip() if parts else s
    words = s.split()
    return " ".join(words[:2]).strip() if words else s

def parse_clearing_report(xlsx_bytes: bytes) -> Tuple[Optional[Dict], str]:
    AMOUNT_ALIASES  = ["יתרה", "ערך", "סכום", "balance", "amount", "שווי"]
    FUND_ALIASES    = ["שם הקרן", "קרן", "שם מוצר", "fund", "product", "שם הקופה", "שם הגוף"]
    MANAGER_ALIASES = ["מנהל", "גוף מנהל", "בית השקעות", "manager", "provider", "מנהל ההשקעות"]
    TRACK_ALIASES   = ["מסלול", "track", "שם מסלול"]
    try:
        xls = pd.ExcelFile(io.BytesIO(xlsx_bytes))
    except Exception as e:
        return None, f"לא ניתן לפתוח את הקובץ: {e}"
    all_records=[]
    for sheet in xls.sheet_names:
        try:
            df = pd.read_excel(xls, sheet_name=sheet, header=None)
        except Exception:
            continue
        if df.empty or df.shape[0] < 2:
            continue
        header_idx=None
        for i in range(min(10, len(df))):
            row_vals=[str(v).strip().lower() for v in df.iloc[i].tolist()]
            matches=sum(1 for v in row_vals if any(a.lower() in v for a in AMOUNT_ALIASES + FUND_ALIASES + MANAGER_ALIASES))
            if matches >= 2:
                header_idx=i; break
        if header_idx is None:
            continue
        df_clean = df.iloc[header_idx:].copy().reset_index(drop=True)
        df_clean.columns = [str(c).strip() for c in df_clean.iloc[0].tolist()]
        df_clean = df_clean.iloc[1:].reset_index(drop=True)
        def _find_col(aliases):
            for col in df_clean.columns:
                col_l = col.lower()
                for a in aliases:
                    if a.lower() in col_l:
                        return col
            return None
        fund_col = _find_col(FUND_ALIASES)
        manager_col = _find_col(MANAGER_ALIASES)
        amount_col = _find_col(AMOUNT_ALIASES)
        track_col = _find_col(TRACK_ALIASES)
        if not fund_col and not manager_col: continue
        if not amount_col: continue
        for _, row in df_clean.iterrows():
            fund_name = str(row.get(fund_col, "") or "").strip() if fund_col else ""
            manager_name = str(row.get(manager_col, "") or "").strip() if manager_col else ""
            track_name = str(row.get(track_col, "") or "").strip() if track_col else ""
            amount_val = _to_float(row.get(amount_col, np.nan))
            if not fund_name and not manager_name: continue
            if math.isnan(amount_val) or amount_val <= 0: continue
            if not manager_name and fund_name:
                manager_name = _extract_manager(fund_name)
            all_records.append({"fund": fund_name or manager_name, "manager": manager_name or _extract_manager(fund_name), "track": track_name, "amount": amount_val})
    if not all_records:
        return None, 'לא נמצאו נתונים בקובץ. וודא שהקובץ הוא דו"ח מסלקה תקני עם עמודות שם קרן/מנהל וסכום/יתרה.'
    total = sum(r["amount"] for r in all_records)
    for r in all_records:
        r["weight_pct"] = round(r["amount"] / total * 100, 2) if total > 0 else 0.0
    return {"holdings": all_records, "total_amount": total, "baseline": None}, ""

def compute_baseline_from_holdings(holdings: List[Dict], df_long: pd.DataFrame) -> Optional[Dict]:
    if not holdings: return None
    total = sum(float(r.get("amount",0) or 0) for r in holdings)
    if total <= 0: return None
    result = {"foreign":0.0,"stocks":0.0,"fx":0.0,"illiquid":0.0,"sharpe":0.0,"service":0.0}
    matched=0
    for h in holdings:
        amt=float(h.get("amount",0) or 0)
        if amt<=0: continue
        w = amt/total
        fund = str(h.get("fund") or h.get("product_name") or "").strip().lower()
        manager = str(h.get("manager") or h.get("provider") or "").strip().lower()
        fund_match = df_long[df_long["fund"].astype(str).str.lower().str.strip() == fund] if fund else df_long.iloc[0:0]
        if fund_match.empty and manager:
            fund_match = df_long[df_long["manager"].astype(str).str.lower().str.strip() == manager].head(1)
        if fund_match.empty and manager:
            for word in manager.split():
                if len(word)>2:
                    m=df_long[df_long["manager"].astype(str).str.lower().str.contains(word, na=False)]
                    if not m.empty:
                        fund_match=m.head(1); break
        if not fund_match.empty:
            r = fund_match.iloc[0]
            for key in ["foreign","stocks","fx","illiquid","sharpe","service"]:
                val = _to_float(r.get(key, np.nan))
                if not math.isnan(val): result[key] += val*w
            matched += 1
    return result if matched>0 else None
