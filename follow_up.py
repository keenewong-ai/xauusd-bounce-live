"""1H follow-up after a daily bounce_ok (G5–G8). Daily bounce rules stay unchanged."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import yfinance as yf

HK = ZoneInfo("Asia/Hong_Kong")
UTC = ZoneInfo("UTC")

# Map a Yahoo daily date onto 1H bars (same session rules as the group 1H script).
SESSION = {
    "XAUUSD": ("America/New_York", "cme"),
    "JPN225": ("Asia/Tokyo", "calendar"),
    "HK50": ("Asia/Hong_Kong", "calendar"),
    "BTCUSD": ("UTC", "calendar"),
}
FX_SESSION = ("Europe/London", "calendar")

# Keep this module free of refresh_live imports to avoid a cycle.
ATR_LEN = 14
MIN_ATR_MULT = 0.5


def rma(series: pd.Series, length: int) -> pd.Series:
    return series.ewm(alpha=1 / length, adjust=False).mean()


def atr_wilder(high: pd.Series, low: pd.Series, close: pd.Series, length: int = 14) -> pd.Series:
    prev_close = close.shift(1)
    tr = pd.concat(
        [(high - low), (high - prev_close).abs(), (low - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    return rma(tr, length)


def is_bounce_ok(r: dict) -> bool:
    return str(r.get("bounce_ok", "")).strip().lower() in ("1", "true", "yes", "y", "ok")

FOLLOW_BARS_1H = 48
CONSEC_CANDLES = 3
# bullish sides: buy FVG / swing low
BULLISH_SIDES = {"buy", "sl"}


def is_bullish(side: str) -> bool:
    return str(side or "").lower() in BULLISH_SIDES


def daily_bar_index(df: pd.DataFrame, d: date) -> int | None:
    dates = [ts.date() for ts in df.index]
    for i, x in enumerate(dates):
        if x == d:
            return i
    return None


def week_end_sunday(d: date) -> date:
    """Sunday on or after this civil date. Monday-Sunday week."""
    return d + timedelta(days=(6 - d.weekday()) % 7)


def extreme_from_daily(df: pd.DataFrame, touch_i: int, side: str) -> dict[str, Any] | None:
    """G5: touch bar + at most the next 5 daily bars, not past that week's Sunday.

    A bounce starts and ends in the same Monday-Sunday week.
    Bullish = lowest low, bearish = highest high.
    """
    if touch_i < 0 or touch_i >= len(df):
        return None
    end_i = min(touch_i + 5, len(df) - 1)
    week_end = week_end_sunday(df.index[touch_i].date())
    while end_i > touch_i and df.index[end_i].date() > week_end:
        end_i -= 1
    sl = df.iloc[touch_i : end_i + 1]
    if sl.empty:
        return None
    bull = is_bullish(side)
    if bull:
        i = int(sl["Low"].values.argmin())
        price = float(sl["Low"].iloc[i])
    else:
        i = int(sl["High"].values.argmax())
        price = float(sl["High"].iloc[i])
    bar_i = touch_i + i
    ts = df.index[bar_i]
    return {
        "extreme_price": price,
        "extreme_date": ts.date().isoformat(),
        "extreme_i": bar_i,
    }


def load_yahoo_1h(ticker: str, start: str, end_exclusive: str) -> pd.DataFrame:
    df = yf.download(
        ticker,
        start=start,
        end=end_exclusive,
        interval="1h",
        auto_adjust=False,
        progress=False,
        threads=False,
    )
    if df is None or df.empty:
        raise RuntimeError(f"No 1h data for {ticker}")
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = [c[0] for c in df.columns]
    df = df.rename(columns=str.title)
    need = ["Open", "High", "Low", "Close"]
    for c in need:
        if c not in df.columns:
            raise RuntimeError(f"{ticker} 1h missing {c}: {list(df.columns)}")
    df = df[need].dropna(how="any").copy()
    idx = pd.to_datetime(df.index)
    if getattr(idx, "tz", None) is None:
        idx = idx.tz_localize("UTC")
    else:
        idx = idx.tz_convert("UTC")
    df.index = idx
    df = df.sort_index()
    df["ATR"] = atr_wilder(df["High"], df["Low"], df["Close"], ATR_LEN)
    return df


def _session_of(symbol: str) -> tuple[str, str]:
    return SESSION.get(str(symbol or "").upper(), FX_SESSION)


def session_slice(h1: pd.DataFrame, extreme_d: date, symbol: str) -> pd.DataFrame:
    tz_name, rule = _session_of(symbol)
    tz = ZoneInfo(tz_name)
    idx = h1.index
    if getattr(idx, "tz", None) is None:
        idx = idx.tz_localize("UTC")
    local = idx.tz_convert(tz)
    if rule == "cme":
        start = datetime(extreme_d.year, extreme_d.month, extreme_d.day, 18, 0, tzinfo=tz) - timedelta(days=1)
        end = datetime(extreme_d.year, extreme_d.month, extreme_d.day, 18, 0, tzinfo=tz)
        mask = (local >= start) & (local < end)
        return h1.loc[mask]
    mask = pd.Series([ts.date() == extreme_d for ts in local], index=h1.index)
    return h1.loc[mask]


def find_extreme_1h_index(
    df_1h: pd.DataFrame,
    extreme_date: str,
    extreme_price: float,
    bullish: bool,
    symbol: str = "",
) -> int | None:
    """T0 = first 1H bar in the Yahoo daily session that printed the extreme.

    Do not search neighbouring days with low<=extreme / high>=extreme: a later
    session can trade through the level and pull T0 forward by a day.
    """
    target = date.fromisoformat(extreme_date)
    sl = session_slice(df_1h, target, symbol)
    if sl.empty:
        return None
    eps = max(abs(extreme_price) * 1e-6, 1e-8)
    if bullish:
        hits = sl.index[(sl["Low"] - extreme_price).abs() <= eps]
        ts = hits[0] if len(hits) > 0 else sl.index[int(sl["Low"].values.argmin())]
    else:
        hits = sl.index[(sl["High"] - extreme_price).abs() <= eps]
        ts = hits[0] if len(hits) > 0 else sl.index[int(sl["High"].values.argmax())]
    loc = df_1h.index.get_loc(ts)
    if isinstance(loc, slice):
        loc = loc.start
    elif hasattr(loc, "min"):
        loc = int(loc.min())
    return int(loc)


def _consec_ok(sl: pd.DataFrame, bullish: bool, n: int = CONSEC_CANDLES) -> bool:
    if len(sl) < n:
        return False
    o = sl["Open"].values
    c = sl["Close"].values
    if bullish:
        flags = c > o
    else:
        flags = c < o
    run = 0
    for f in flags:
        run = run + 1 if f else 0
        if run >= n:
            return True
    return False


def impulse_ok(window: pd.DataFrame, extreme_price: float, bullish: bool, atr: float) -> bool:
    if window is None or window.empty:
        return False
    if _consec_ok(window, bullish):
        return True
    if np.isnan(atr) or atr <= 0:
        return False
    if bullish:
        move = float(window["High"].max()) - extreme_price
    else:
        move = extreme_price - float(window["Low"].min())
    return move >= MIN_ATR_MULT * atr


def structure_follow_up(df_1h: pd.DataFrame, start_i: int, extreme_price: float, bullish: bool) -> dict[str, Any]:
    """G7–G8 on the 48 1H bars after the extreme bar. mid must be at/after start_i."""
    end_i = min(start_i + FOLLOW_BARS_1H - 1, len(df_1h) - 1)
    out = {
        "structure_ok": False,
        "sw1_time": "",
        "sw2_time": "",
        "window_complete": end_i >= start_i + FOLLOW_BARS_1H - 1,
    }
    if start_i >= len(df_1h) or start_i > end_i:
        return out

    highs = df_1h["High"].values
    lows = df_1h["Low"].values
    # Need left bar for the first mid: mid can start at start_i, left = start_i-1
    confirm_from = start_i + 1  # confirm of mid=start_i
    hl_mid = None
    hl_confirm = None
    inter_ext = None

    last_confirm = min(end_i, len(df_1h) - 1)
    for confirm_i in range(max(confirm_from, 2), last_confirm + 1):
        mid = confirm_i - 1
        left = confirm_i - 2
        if mid < start_i:
            continue
        h_m, h_l, h_r = float(highs[mid]), float(highs[left]), float(highs[confirm_i])
        l_m, l_l, l_r = float(lows[mid]), float(lows[left]), float(lows[confirm_i])

        if hl_mid is None:
            if bullish and l_m < l_l and l_m < l_r and l_m > extreme_price:
                hl_mid = mid
                hl_confirm = confirm_i
                inter_ext = float(np.max(highs[start_i : mid + 1]))
                out["sw1_time"] = _fmt_ts(df_1h.index[mid])
            elif (not bullish) and h_m > h_l and h_m > h_r and h_m < extreme_price:
                hl_mid = mid
                hl_confirm = confirm_i
                inter_ext = float(np.min(lows[start_i : mid + 1]))
                out["sw1_time"] = _fmt_ts(df_1h.index[mid])
            continue

        # After HL/LH is confirmed, look for break of the intermediate extreme
        if confirm_i <= hl_confirm:
            continue
        if bullish and float(highs[confirm_i]) >= inter_ext:
            out["structure_ok"] = True
            out["sw2_time"] = _fmt_ts(df_1h.index[confirm_i])
            return out
        if (not bullish) and float(lows[confirm_i]) <= inter_ext:
            out["structure_ok"] = True
            out["sw2_time"] = _fmt_ts(df_1h.index[confirm_i])
            return out

        # Also allow the mid/right of later bars in the window (use every bar after HL confirm)
        # The loop already walks each confirm_i as a bar index after hl_confirm.
    return out


def structure_until(df_1h: pd.DataFrame, start_i: int, ref_price: float, bullish: bool, end_i: int) -> dict[str, Any]:
    """Same 3-bar swing and break rules as structure_follow_up, limited to bars <= end_i.

    Returns the swing index (p1 = HL/LH) and the break index (p2 = HH/LL).
    """
    out = {"ok": False, "p1": None, "p2": None}
    if start_i >= len(df_1h) or start_i > end_i:
        return out
    highs = df_1h["High"].values
    lows = df_1h["Low"].values
    hl_mid = None
    hl_confirm = None
    inter_ext = None
    last_confirm = min(end_i, len(df_1h) - 1)
    for confirm_i in range(max(start_i + 1, 2), last_confirm + 1):
        mid = confirm_i - 1
        if mid < start_i:
            continue
        if hl_mid is None:
            l_m, l_l, l_r = float(lows[mid]), float(lows[mid - 1]), float(lows[confirm_i])
            h_m, h_l, h_r = float(highs[mid]), float(highs[mid - 1]), float(highs[confirm_i])
            if bullish and l_m < l_l and l_m < l_r and l_m > ref_price:
                hl_mid = mid
                hl_confirm = confirm_i
                inter_ext = float(np.max(highs[start_i : mid + 1]))
            elif (not bullish) and h_m > h_l and h_m > h_r and h_m < ref_price:
                hl_mid = mid
                hl_confirm = confirm_i
                inter_ext = float(np.min(lows[start_i : mid + 1]))
            continue
        if confirm_i <= hl_confirm:
            continue
        if bullish and float(highs[confirm_i]) >= inter_ext:
            out.update(ok=True, p1=hl_mid, p2=confirm_i)
            return out
        if (not bullish) and float(lows[confirm_i]) <= inter_ext:
            out.update(ok=True, p1=hl_mid, p2=confirm_i)
            return out
    if hl_mid is not None:
        out["p1"] = hl_mid
    return out


def double_structure(df_1h: pd.DataFrame, first: dict[str, Any], bullish: bool, end_i: int) -> dict[str, Any]:
    """Repeat the structure once after the first HH/LL.

    Search starts on the bar after the first break. The second HL must be higher
    than the first HL (bearish: second LH lower than the first LH).
    """
    if not first.get("ok"):
        return {"ok": False, "p1": None, "p2": None}
    p1 = first["p1"]
    ref = float(df_1h["Low"].iloc[p1]) if bullish else float(df_1h["High"].iloc[p1])
    return structure_until(df_1h, first["p2"] + 1, ref, bullish, end_i)


def impulse_done_by(df_1h: pd.DataFrame, start_i: int, end_i: int, extreme_price: float, bullish: bool, atr: float) -> bool:
    """Existing impulse rule, but it must be satisfied on a bar <= end_i."""
    for e in range(start_i, min(end_i, len(df_1h) - 1) + 1):
        if impulse_ok(df_1h.iloc[start_i : e + 1], extreme_price, bullish, atr):
            return True
    return False


def week_bounds_1h(df_1h: pd.DataFrame, touch: date) -> tuple[int, bool]:
    """Last 1H bar whose HKT date is on/before the touch week's Sunday, and whether that week is over."""
    sunday = week_end_sunday(touch)
    hk = df_1h.index
    if getattr(hk, "tz", None) is None:
        hk = hk.tz_localize("UTC")
    hk = hk.tz_convert(HK)
    last = -1
    for i, ts in enumerate(hk):
        if ts.date() <= sunday:
            last = i
    over = len(hk) > 0 and hk[-1].date() > sunday
    return last, over


def _fmt_ts(ts) -> str:
    t = pd.Timestamp(ts)
    if t.tzinfo is None:
        t = t.tz_localize("UTC")
    t = t.tz_convert(HK)
    return t.strftime("%Y-%m-%d %H:%M HKT")


def annotate_events(events: list[dict], df_d: pd.DataFrame, df_1h: pd.DataFrame | None, err: str | None = None) -> None:
    """Fill follow-up fields on bounce events for one symbol. Non-ok rows stay empty."""
    empty = {
        "extreme_price": "",
        "extreme_date": "",
        "impulse_ok": "",
        "structure_ok": "",
        "follow_up_ok": "",
        "follow_pending": "",
        "sw1_time": "",
        "sw2_time": "",
        "double_structure": "",
        "sw3_time": "",
        "sw4_time": "",
        "follow_error": err or "",
    }
    dates = [ts.date() for ts in df_d.index]
    date_to_i = {d: i for i, d in enumerate(dates)}

    for r in events:
        for k, v in empty.items():
            r.setdefault(k, v)
        if not is_bounce_ok(r):
            continue
        if df_1h is None:
            r["follow_error"] = err or "no 1h data"
            continue
        d = date.fromisoformat(r["date"])
        touch_i = date_to_i.get(d)
        if touch_i is None:
            r["follow_error"] = "touch date not in daily bars"
            continue
        ext = extreme_from_daily(df_d, touch_i, r.get("side", ""))
        if not ext:
            r["follow_error"] = "no extreme"
            continue
        r["extreme_price"] = ext["extreme_price"]
        r["extreme_date"] = ext["extreme_date"]
        bull = is_bullish(r.get("side", ""))
        ext_i = find_extreme_1h_index(df_1h, ext["extreme_date"], ext["extreme_price"], bull, r.get("symbol", ""))
        if ext_i is None:
            r["follow_error"] = "extreme not found on 1h"
            continue
        start_i = ext_i + 1
        if start_i >= len(df_1h):
            r["follow_pending"] = "true"
            r["impulse_ok"] = "false"
            r["structure_ok"] = "false"
            r["follow_up_ok"] = "false"
            r["double_structure"] = "未完"
            continue
        # Follow-ups must finish within 48 1H bars after the extreme AND inside the
        # touch week (Monday-Sunday, HKT dates).
        end48 = min(start_i + FOLLOW_BARS_1H - 1, len(df_1h) - 1)
        week_last, week_over = week_bounds_1h(df_1h, d)
        limit = min(end48, week_last)
        window_complete = end48 >= start_i + FOLLOW_BARS_1H - 1
        can_continue = (not week_over) and (not window_complete)
        atr = float(df_1h["ATR"].iloc[ext_i]) if ext_i < len(df_1h) else float("nan")
        if np.isnan(atr) and start_i < len(df_1h):
            atr = float(df_1h["ATR"].iloc[start_i])
        ep = ext["extreme_price"]
        imp = impulse_done_by(df_1h, start_i, limit, ep, bull, atr) if limit >= start_i else False
        st = structure_until(df_1h, start_i, ep, bull, limit)
        pending = can_continue and (not st["ok"])
        r["impulse_ok"] = "true" if imp else "false"
        r["structure_ok"] = "true" if st["ok"] else "false"
        # follow_up_ok requires both gates, counted separately above.
        r["follow_up_ok"] = "true" if (imp and st["ok"]) else "false"
        r["follow_pending"] = "true" if pending else "false"
        r["sw1_time"] = _fmt_ts(df_1h.index[st["p1"]]) if st["p1"] is not None else ""
        r["sw2_time"] = _fmt_ts(df_1h.index[st["p2"]]) if st["ok"] else ""
        dbl = double_structure(df_1h, st, bull, limit)
        if dbl["ok"]:
            r["double_structure"] = "有"
            r["sw3_time"] = _fmt_ts(df_1h.index[dbl["p1"]])
            r["sw4_time"] = _fmt_ts(df_1h.index[dbl["p2"]])
        else:
            r["double_structure"] = "未完" if can_continue else "冇"
            r["sw3_time"] = ""
            r["sw4_time"] = ""
        r["follow_error"] = ""
