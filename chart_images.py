"""Pre-render white daily and 1H chart PNGs for bounce_ok rows."""
from __future__ import annotations

import csv
from datetime import datetime, timedelta
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.offsetbox import AnnotationBbox, OffsetImage
from matplotlib.patches import Rectangle
import pandas as pd
from PIL import Image

import follow_up as f

SITE_DIR = Path(__file__).resolve().parent
CHART_DIR = SITE_DIR / "charts"
WARN_PATH = SITE_DIR / "warn.png"

_FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
if Path(_FONT).exists():
    font_manager.fontManager.addfont(_FONT)
    plt.rcParams["font.family"] = "Noto Sans CJK HK"
plt.rcParams["axes.unicode_minus"] = False

TICKER = {
    "XAUUSD": "GC=F",
    "JPN225": "^N225",
    "BTCUSD": "BTC-USD",
    "HK50": "^HSI",
}


def ticker_of(sym: str) -> str:
    return TICKER.get(sym, f"{sym}=X")


def chart_key(symbol: str, level_id: str, touch: str) -> str:
    return f"{symbol}_{level_id}_{touch}".replace("/", "-")


def _warn_image():
    return Image.open(WARN_PATH).convert("RGBA")


def fmt_px(x) -> str:
    x = float(x)
    if abs(x) >= 1000:
        return f"{x:.1f}"
    if abs(x) >= 100:
        return f"{x:.1f}"
    if abs(x) >= 10:
        return f"{x:.2f}"
    return f"{x:.5f}".rstrip("0").rstrip(".")


def candles(ax, df, width=0.62):
    for i, (_, r) in enumerate(df.iterrows()):
        up = float(r["Close"]) >= float(r["Open"])
        color = "#089981" if up else "#f23645"
        ax.vlines(i, float(r["Low"]), float(r["High"]), color=color, linewidth=1.0, zorder=3)
        bottom = min(float(r["Open"]), float(r["Close"]))
        height = abs(float(r["Close"]) - float(r["Open"])) or (float(r["High"]) - float(r["Low"])) * 0.015
        ax.add_patch(Rectangle((i - width / 2, bottom), width, height, facecolor=color, edgecolor=color, zorder=4))


def style(ax):
    ax.set_facecolor("#ffffff")
    ax.grid(True, color="#e6e8eb", linewidth=0.8)
    ax.tick_params(colors="#333333", labelsize=8)
    for sp in ax.spines.values():
        sp.set_color("#d0d4d8")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)


def add_warn(ax, warn, x, y, below=False):
    oi = OffsetImage(warn, zoom=0.16)
    align = (0.5, 1.0) if below else (0.5, 0.0)
    ax.add_artist(AnnotationBbox(oi, (x, y), frameon=False, box_alignment=align, pad=0.15))


def formed_date(level_id: str) -> str:
    raw = ""
    for part in reversed(str(level_id).split("-")):
        if len(part) == 8 and part.isdigit():
            raw = part
            break
    if not raw:
        raw = str(level_id).split("-")[-1]
    return f"{raw[:4]}-{raw[4:6]}-{raw[6:8]}"


def load_daily(sym: str) -> pd.DataFrame:
    end = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    df = f.yf.download(
        ticker_of(sym),
        start="2026-06-01",
        end=end,
        interval="1d",
        auto_adjust=False,
        progress=False,
        threads=False,
    )
    if df is None or df.empty:
        raise RuntimeError(f"no daily {sym}")
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = [c[0] for c in df.columns]
    df = df[["Open", "High", "Low", "Close"]].dropna()
    df.index = pd.to_datetime(df.index).tz_localize(None)
    return df


def load_hourly(sym: str) -> pd.DataFrame:
    end = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    df = f.load_yahoo_1h(ticker_of(sym), "2026-06-01", end)
    return df


NORMAL_DAILY = {"XAUUSD", "JPN225", "BTCUSD", "HK50"}


def daily_from_hourly(daily: pd.DataFrame, hourly: pd.DataFrame) -> pd.DataFrame:
    """Yahoo FX daily open and close are nearly equal. Rebuild chart OHLC from 1H."""
    h = hourly.copy()
    if getattr(h.index, "tz", None) is None:
        h.index = h.index.tz_localize("UTC")
    else:
        h.index = h.index.tz_convert("UTC")
    rows = []
    for day, g in h.groupby(h.index.date):
        rows.append(
            {
                "day": pd.Timestamp(day),
                "Open": float(g.iloc[0]["Open"]),
                "High": float(g["High"].max()),
                "Low": float(g["Low"].min()),
                "Close": float(g.iloc[-1]["Close"]),
            }
        )
    if not rows:
        return daily
    agg = pd.DataFrame(rows).set_index("day")
    out = daily.copy()
    common = out.index.intersection(agg.index)
    # Keep Yahoo daily high/low: some FX wicks are missing from the 1H bars.
    out.loc[common, "Open"] = agg.loc[common, "Open"]
    out.loc[common, "Close"] = agg.loc[common, "Close"]
    out["High"] = out[["High", "Open", "Close"]].max(axis=1)
    out["Low"] = out[["Low", "Open", "Close"]].min(axis=1)
    return out


def week_end_sunday(iso: str) -> str:
    """Sunday on or after this civil date. Monday-Sunday week."""
    dt = pd.Timestamp(iso)
    add = (6 - int(dt.dayofweek)) % 7
    return (dt + pd.Timedelta(days=add)).date().isoformat()


def daily_window(daily: pd.DataFrame, r: dict, n: int = 60) -> pd.DataFrame:
    """Daily bars through the Sunday of the touch week.

    Start stays the later of: 60 bars before that Sunday, or the formation day
    when formation is earlier than those 60 bars. A week that has not ended yet
    stops at the latest available bar.
    """
    dates = [ts.date().isoformat() for ts in daily.index]
    end_iso = week_end_sunday(r["date"])
    end_i = len(daily) - 1
    for i, dt in enumerate(dates):
        if dt > end_iso:
            end_i = i - 1
            break
    if end_i < 0:
        end_i = 0
    clipped = daily.iloc[: end_i + 1]
    if len(clipped) <= n:
        return clipped
    cdates = [ts.date().isoformat() for ts in clipped.index]
    formed = formed_date(r["id"])
    if formed in cdates:
        fi = cdates.index(formed)
    else:
        fi = int(clipped.index.get_indexer([pd.Timestamp(formed)], method="nearest")[0])
    latest_start = len(clipped) - n
    if fi < latest_start:
        return clipped.iloc[fi:]
    return clipped.tail(n)


def draw_daily(r: dict, daily: pd.DataFrame, warn, hourly: pd.DataFrame | None = None) -> Path:
    if r["symbol"] not in NORMAL_DAILY and hourly is not None:
        daily = daily_from_hourly(daily, hourly)
    d = daily_window(daily, r)
    dates = [ts.date().isoformat() for ts in d.index]
    ix = {dt: i for i, dt in enumerate(dates)}
    n = len(d)
    right = (n - 1) + n / 2.0
    bull = r["side"] in ("buy", "sl")
    fig, ax = plt.subplots(figsize=(12.8, 6.4), dpi=110)
    fig.patch.set_facecolor("#ffffff")
    style(ax)
    candles(ax, d)

    formed = formed_date(r["id"])
    fi = ix.get(formed, 0)
    top = float(r["level_top"])
    bot = float(r["level_bot"])

    if r["source"] == "fvg":
        color = "#089981" if bull else "#f23645"
        left = fi if formed in ix else 0
        ax.add_patch(
            Rectangle(
                (left, min(top, bot)),
                right - left,
                abs(top - bot),
                facecolor=color,
                alpha=0.16,
                edgecolor=color,
                linewidth=1.0,
                zorder=1,
            )
        )
        label = ("買方低效率 " if bull else "賣方低效率 ") + r["id"]
        ax.text(
            min(left + 1.2, right - 8),
            max(top, bot),
            f"{label}  上沿 {fmt_px(top)}  下沿 {fmt_px(bot)}",
            color="#0f766e" if bull else "#9f1239",
            fontsize=8,
            va="bottom",
        )
        if formed in ix:
            for k, off in enumerate((2, 1, 0)):
                j = fi - off
                if 0 <= j < n:
                    ax.text(j, float(d["Low"].iloc[j]), str(k + 1), color="#6b7280", ha="center", va="top", fontsize=8)
    else:
        level = bot if r["side"] == "sl" else top
        if abs(top - bot) < 1e-12:
            level = top
        left = fi if formed in ix else 0
        ax.hlines(level, left, right, colors="#1d4ed8", linestyles="--", linewidth=1.5, zorder=2)
        kind = "Swing Low" if r["side"] == "sl" else "Swing High"
        if formed in ix:
            y = float(d["Low"].iloc[fi]) if r["side"] == "sl" else float(d["High"].iloc[fi])
            ax.scatter([fi], [y], marker="^" if r["side"] == "sl" else "v", s=42, color="#1d4ed8", zorder=5)
        ax.text(right - 0.4, level, f"{kind} {r['id']}  {fmt_px(level)}", color="#1d4ed8", fontsize=8, va="bottom", ha="right")

    span_d = float(d["High"].max()) - float(d["Low"].min()) or 1
    if r["date"] in ix:
        ti = ix[r["date"]]
        touch_y = float(d["Low"].iloc[ti]) if bull else float(d["High"].iloc[ti])
        word = "低位" if bull else "高位"
        ax.scatter([ti], [touch_y], marker="o", s=46, facecolors="none", edgecolors="#a16207", linewidths=1.4, zorder=5)
        ax.annotate(
            f"觸及 {r['date'][5:]}\n{word} {fmt_px(touch_y)}",
            xy=(ti, touch_y),
            xytext=(max(ti - 5.5, 0), touch_y + (-span_d * 0.16 if bull else span_d * 0.16)),
            fontsize=8,
            color="#a16207",
            arrowprops=dict(arrowstyle="->", color="#a16207"),
            ha="center",
        )

    if r.get("extreme_date") in ix and r.get("extreme_price"):
        ei = ix[r["extreme_date"]]
        ep = float(r["extreme_price"])
        wick = float(d["Low"].iloc[ei]) if bull else float(d["High"].iloc[ei])
        add_warn(ax, warn, ei, wick, below=bull)
        text_y = ep - span_d * 0.18 if bull else ep + span_d * 0.18
        ax.annotate(
            f"反彈極點 {fmt_px(ep)}\n{r['extreme_date'][5:]}",
            xy=(ei, ep),
            xytext=(min(ei + 6, right - 1), text_y),
            fontsize=8,
            color="#9f1239",
            arrowprops=dict(arrowstyle="->", color="#9f1239"),
        )

    if r.get("wo"):
        wo = float(r["wo"])
        wo_id = str(r.get("wo_id") or "")
        monday = ""
        marker = wo_id.rfind("WO-")
        if marker >= 0:
            monday = wo_id[marker + 3: marker + 11]
        if len(monday) == 8 and monday.isdigit():
            monday = f"{monday[:4]}-{monday[4:6]}-{monday[6:]}"
        else:
            td = pd.Timestamp(r["date"])
            monday = (td - pd.Timedelta(days=int(td.dayofweek))).date().isoformat()
        left_wo = 0
        for i, dt in enumerate(dates):
            if dt >= monday:
                left_wo = i
                break
        else:
            left_wo = n - 1
        ax.hlines(wo, left_wo, right, colors="#2563eb", linewidth=1.2, zorder=2)
        ax.text(right - 0.4, wo, f"WO {fmt_px(wo)}\n{r.get('wo_id') or ''}", color="#2563eb", fontsize=8, ha="right", va="bottom")

    ax.set_xlim(-1, right)
    ys = [float(d["Low"].min()), float(d["High"].max())]
    if r.get("wo"):
        ys.append(float(r["wo"]))
    pad = (max(ys) - min(ys)) * 0.14 or 1
    ax.set_ylim(min(ys) - pad * 1.6, max(ys) + pad * 2.0)
    ticks = list(range(0, n, 5))
    ax.set_xticks(ticks)
    ax.set_xticklabels([d.index[i].strftime("%m-%d") for i in ticks])
    ax.set_title(f"{r['symbol']} 日線 · {n} 支日線 · 右邊留空三分之一 · {r['id']}", fontsize=12, loc="left", color="#111")
    fig.tight_layout()
    out = CHART_DIR / f"{chart_key(r['symbol'], r['id'], r['date'])}_d.png"
    fig.savefig(out, facecolor="#ffffff")
    plt.close()
    return out


def parse_hkt(s: str):
    s = (s or "").replace(" HKT", "").strip()
    if not s:
        return None
    return pd.Timestamp(s, tz="Asia/Hong_Kong")


def _index_of(pos: dict, ts) -> int | None:
    if ts is None:
        return None
    k = ts.strftime("%Y-%m-%d %H:%M")
    if k in pos:
        return pos[k]
    prefix = ts.strftime("%Y-%m-%d %H")
    for key, i in pos.items():
        if key.startswith(prefix):
            return i
    return None


def draw_1h(r: dict, hourly_utc: pd.DataFrame, warn) -> Path:
    bull = r["side"] in ("buy", "sl")
    h = hourly_utc.copy()
    h.index = h.index.tz_convert("Asia/Hong_Kong")
    ei = None
    if r.get("extreme_date") and r.get("extreme_price"):
        try:
            ei = f.find_extreme_1h_index(
                hourly_utc,
                r["extreme_date"],
                float(r["extreme_price"]),
                bull,
                r["symbol"],
            )
        except Exception:
            ei = None
    if ei is None:
        target = pd.Timestamp(r.get("extreme_date") or r["date"])
        ei = int(h.index.get_indexer([target], method="nearest")[0])

    n_all = len(h)
    start = max(0, ei - 22)
    end = min(n_all - 1, start + 89)
    if end - start + 1 < 90:
        start = max(0, end - 89)

    hkt_index = list(h.index)
    pos_all = {ts.strftime("%Y-%m-%d %H:%M"): i for i, ts in enumerate(hkt_index)}
    for label_ts in (parse_hkt(r.get("sw1_time")), parse_hkt(r.get("sw2_time")),
                     parse_hkt(r.get("sw3_time")), parse_hkt(r.get("sw4_time"))):
        j = _index_of(pos_all, label_ts)
        if j is None:
            continue
        if j > end:
            end = min(n_all - 1, j + 4)
            start = max(0, end - 89)
        if j < start:
            start = max(0, j - 2)
            end = min(n_all - 1, start + 89)

    # Demo: keep the usual 1H window, but extend it if needed so the
    # touch week's first hourly bar (week opening) and last hourly bar
    # (week close) are both on the chart.
    td = pd.Timestamp(r["date"])
    monday = (td - pd.Timedelta(days=int(td.dayofweek))).date()
    sunday = (pd.Timestamp(monday) + pd.Timedelta(days=6)).date()
    week_idx = [i for i, ts in enumerate(hkt_index) if monday <= ts.date() <= sunday]
    wo_i = week_idx[0] if week_idx else None
    wc_i = week_idx[-1] if week_idx else None
    if wo_i is not None and wo_i < start:
        start = max(0, wo_i - 1)
    if wc_i is not None and wc_i > end:
        end = min(n_all - 1, wc_i + 1)

    w = h.iloc[start : end + 1]
    n = len(w)
    right = (n - 1) + max(n / 2.0, 1)
    fig, ax = plt.subplots(figsize=(12.8, 6.4), dpi=110)
    fig.patch.set_facecolor("#ffffff")
    style(ax)
    candles(ax, w)
    pos = {ts.strftime("%Y-%m-%d %H:%M"): i for i, ts in enumerate(w.index)}

    ext_local = ei - start
    span = float(w["High"].max()) - float(w["Low"].min()) or 1
    if 0 <= ext_local < n:
        wick = float(w["Low"].iloc[ext_local]) if bull else float(w["High"].iloc[ext_local])
        ep = float(r["extreme_price"]) if r.get("extreme_price") else wick
        add_warn(ax, warn, ext_local, wick, below=bull)
        ts = w.index[ext_local].strftime("%m-%d %H:%M")
        ax.annotate(
            f"反彈極點 {fmt_px(ep)}\n{ts} HKT",
            xy=(ext_local, wick),
            xytext=(max(ext_local - 8, 0), wick + (-span * 0.20 if bull else span * 0.16)),
            fontsize=8,
            color="#9f1239",
            arrowprops=dict(arrowstyle="->", color="#9f1239"),
        )

    def mark(ts, label, color, high, dy, dx=6):
        i = _index_of(pos, ts)
        if i is None:
            return
        y = float(w["High"].iloc[i] if high else w["Low"].iloc[i])
        ax.scatter([i], [y], marker="v" if high else "^", s=32, color=color, zorder=5)
        stamp = w.index[i].strftime("%m-%d %H:%M")
        ax.annotate(
            f"{label} {fmt_px(y)}\n{stamp} HKT",
            xy=(i, y),
            xytext=(max(min(i + dx, n + 8), 0), y + dy * 1.3),
            fontsize=8,
            color=color,
            arrowprops=dict(arrowstyle="->", color=color),
        )

    dbl = r.get("double_structure") == "有" and r.get("sw3_time") and r.get("sw4_time")
    def mark2(ts, label, color, high, dy, marker):
        i = _index_of(pos, ts)
        if i is None:
            return
        y = float(w["High"].iloc[i] if high else w["Low"].iloc[i])
        ax.scatter([i], [y], marker=marker, s=46, color=color, zorder=5, edgecolors="black", linewidths=0.6)
        stamp = w.index[i].strftime("%m-%d %H:%M")
        # Put the second-structure labels on the side with more free room.
        dx = 3 if i < n * 0.6 else -12
        ax.annotate(
            f"{label} {fmt_px(y)}\n{stamp} HKT",
            xy=(i, y),
            xytext=(max(min(i + dx, n + 8), 0), y + dy * 1.3),
            fontsize=8,
            color=color,
            arrowprops=dict(arrowstyle="->", color=color),
            bbox=dict(facecolor="white", edgecolor="none", alpha=0.75, pad=0.8),
        )

    if bull:
        mark(parse_hkt(r.get("sw1_time")), "HL1" if dbl else "HL", "#1d4ed8", False, -span * 0.10)
        mark(parse_hkt(r.get("sw2_time")), "HH1" if dbl else "HH", "#047857", True, span * 0.08, -11 if dbl else 6)
    else:
        mark(parse_hkt(r.get("sw1_time")), "LH1" if dbl else "LH", "#1d4ed8", True, span * 0.08)
        mark(parse_hkt(r.get("sw2_time")), "LL1" if dbl else "LL", "#6d28d9", False, -span * 0.10, -11 if dbl else 6)
    if dbl:
        # Second structure: square / diamond markers in orange and pink.
        if bull:
            mark2(parse_hkt(r.get("sw3_time")), "HL2", "#ea580c", False, -span * 0.10, "s")
            mark2(parse_hkt(r.get("sw4_time")), "HH2", "#be185d", True, span * 0.08, "D")
        else:
            mark2(parse_hkt(r.get("sw3_time")), "LH2", "#ea580c", True, span * 0.11, "s")
            mark2(parse_hkt(r.get("sw4_time")), "LL2", "#be185d", False, -span * 0.17, "D")
        ax.text(
            0.99, 0.02, "雙重結構跟進：有", transform=ax.transAxes, ha="right", va="bottom", fontsize=10,
            color="#111", bbox=dict(facecolor="#fef9c3", edgecolor="#ca8a04", pad=3), zorder=6,
        )

    # Same bounce cause as the daily chart: swing line or FVG zone.
    formed = formed_date(r["id"])
    left = 0
    for i, ts in enumerate(w.index):
        if ts.date().isoformat() >= formed:
            left = i
            break
    else:
        left = 0
    if w.index[0].date().isoformat() > formed:
        left = 0
    top = float(r["level_top"])
    bot = float(r["level_bot"])
    if r["source"] == "fvg":
        color = "#089981" if bull else "#f23645"
        ax.add_patch(
            Rectangle(
                (left, min(top, bot)),
                right - left,
                abs(top - bot),
                facecolor=color,
                alpha=0.16,
                edgecolor=color,
                linewidth=1.0,
                zorder=1,
            )
        )
        label = ("買方低效率 " if bull else "賣方低效率 ") + r["id"]
        ax.text(
            0.2,
            max(top, bot),
            f"{label}  上沿 {fmt_px(top)}  下沿 {fmt_px(bot)}",
            color="#0f766e" if bull else "#9f1239",
            fontsize=8,
            va="bottom",
            ha="left",
            bbox=dict(facecolor="white", edgecolor="none", alpha=0.82, pad=1.2),
            zorder=6,
        )
    else:
        level = bot if r["side"] == "sl" else top
        if abs(top - bot) < 1e-12:
            level = top
        ax.hlines(level, left, right, colors="#1d4ed8", linestyles="--", linewidth=1.5, zorder=2)
        kind = "Swing Low" if r["side"] == "sl" else "Swing High"
        ax.text(
            0.2,
            level,
            f"{kind} {r['id']}  {fmt_px(level)}",
            color="#1d4ed8",
            fontsize=8,
            va="bottom",
            ha="left",
            bbox=dict(facecolor="white", edgecolor="none", alpha=0.82, pad=1.2),
            zorder=6,
        )

    if r.get("wo"):
        wo = float(r["wo"])
        ax.hlines(wo, 0, right, colors="#2563eb", linewidth=1.2, zorder=2)
        ax.text(right - 0.3, wo, f"WO {fmt_px(wo)}\n{r.get('wo_id') or ''}", color="#2563eb", fontsize=8, ha="right", va="bottom")

    # Vertical markers at week opening and week close times.
    def _vline(idx_all, label, color):
        if idx_all is None:
            return
        local = idx_all - start
        if not (0 <= local < n):
            return
        ax.axvline(local, color=color, linestyle="--", linewidth=1.15, zorder=2)
        stamp = w.index[local].strftime("%m-%d %H:%M")
        ax.text(
            local + 0.35,
            0.98,
            f"{label}\n{stamp} HKT",
            transform=ax.get_xaxis_transform(),
            color=color,
            fontsize=8,
            va="top",
            ha="left",
            bbox=dict(facecolor="white", edgecolor="none", alpha=0.82, pad=1.0),
            zorder=6,
        )

    _vline(wo_i, "Week Opening", "#7c3aed")
    _vline(wc_i, "Week Close", "#c2410c")

    ax.set_xlim(-1, right)
    ys = [float(w["Low"].min()), float(w["High"].max())]
    if r.get("wo"):
        ys.append(float(r["wo"]))
    ys.append(float(r["level_top"]))
    ys.append(float(r["level_bot"]))
    pad = (max(ys) - min(ys)) * 0.14 or 1
    ax.set_ylim(min(ys) - pad * 1.6, max(ys) + pad * 2.0)
    step = max(1, n // 10)
    ticks = list(range(0, n, step))
    ax.set_xticks(ticks)
    ax.set_xticklabels([w.index[i].strftime("%m-%d %H:%M") for i in ticks], rotation=28, ha="right")
    ax.set_title(f"{r['symbol']} 1小時 · {n} 支 · 右邊留空三分之一 · {r['id']}", fontsize=12, loc="left", color="#111")
    fig.tight_layout()
    out = CHART_DIR / f"{chart_key(r['symbol'], r['id'], r['date'])}_h.png"
    fig.savefig(out, facecolor="#ffffff")
    plt.close()
    return out


def generate_charts(hist_csv: Path | None = None) -> dict:
    hist_csv = hist_csv or (SITE_DIR / "data_hist.csv")
    CHART_DIR.mkdir(exist_ok=True)
    warn = _warn_image()
    rows = [r for r in csv.DictReader(hist_csv.open()) if str(r.get("bounce_ok", "")).lower() == "true"]
    daily_cache: dict[str, pd.DataFrame] = {}
    hourly_cache: dict[str, pd.DataFrame] = {}
    ok = 0
    failed = []
    keep = set()
    for r in rows:
        sym = r["symbol"]
        key = chart_key(sym, r["id"], r["date"])
        try:
            if sym not in daily_cache:
                daily_cache[sym] = load_daily(sym)
            if sym not in hourly_cache:
                hourly_cache[sym] = load_hourly(sym)
            dpath = draw_daily(r, daily_cache[sym], warn, hourly_cache[sym])
            hpath = draw_1h(r, hourly_cache[sym], warn)
            keep.add(dpath.name)
            keep.add(hpath.name)
            ok += 1
        except Exception as e:
            failed.append(f"{key}: {type(e).__name__}: {e}")
    removed = 0
    if not failed:
        for p in CHART_DIR.glob("*.png"):
            if p.name not in keep:
                p.unlink()
                removed += 1
    return {"charts_ok": ok, "charts_failed": failed, "charts_removed": removed, "bounce_ok": len(rows)}


if __name__ == "__main__":
    import json
    print(json.dumps(generate_charts(), ensure_ascii=False))
