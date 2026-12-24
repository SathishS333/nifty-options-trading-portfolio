"""
Project 2 - Volatility Regime Study (India VIX vs Iron Condor results)

QUESTION THIS SCRIPT ANSWERS
    Did the NIFTY weekly Iron Condor (Project 1, 1 lot, 50% profit target)
    do better or worse depending on how HIGH or LOW India VIX was on the
    day the trade was ENTERED?

HOW IT WORKS (simple)
    1. For every trade, find the India VIX close on the ENTRY day.
    2. Rank that VIX against the previous 252 trading days of VIX.
       - IV Percentile = share of those 252 days where VIX was lower.
       - IV Rank       = where today's VIX sits between the 1-year low and high.
    3. Put the trade in a bucket: Low, Medium or High (by IV Percentile).
    4. Group the trade results (net P&L, already known from Project 1) by bucket.

    The "previous year of VIX" is used ONLY to rank today's VIX.
    It is never compared with P&L. The P&L is simply the finished result of
    each trade, tagged by the VIX bucket it was entered in.

INPUT FILES
    1. Project 1 trade log CSV (1 lot, 50% profit target)
    2. India VIX daily CSV (2022-2026, from NSE, merged file)

OUTPUT (only one file)
    Project2_VolatilityRegimeStudy_Summary.xlsx
        Summary, Charts, Trade_Tags, VIX_Daily, Notes
    The workbook uses live Excel formulas. Change a blue setting and
    everything recalculates.

HOW TO RUN
    python volatility_regime_study.py
    (or)  python volatility_regime_study.py trade_log.csv vix.csv output_folder

NEEDS: pandas, numpy, openpyxl
"""

import os
import sys
import datetime as dt

import numpy as np
import pandas as pd
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference, ScatterChart, Series
from openpyxl.chart.shapes import GraphicalProperties
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

# ----------------------------------------------------------------------
# SETTINGS - change only here
# ----------------------------------------------------------------------
TRADE_LOG_CSV = (
    r"C:\Z Files\backtest_ready_files\project1_ironcondor_backtest_output_file"
    r"\1_script_code_and_output_file_for_1lot_50%profittarget"
    r"\ironcondor_trade_log_2023-06-01_2026-05-19.csv"
)
VIX_CSV = (
    r"C:\Z Files\backtest_ready_files\project2_volatility_regime_study_output_file"
    r"\india_vix_daily_2022_2026.csv"
)
OUTPUT_DIR = r"C:\Z Files\backtest_ready_files\project2_volatility_regime_study_output_file"
OUTPUT_NAME = "Project2_VolatilityRegimeStudy_Summary.xlsx"

LOOKBACK_DAYS = 252      # about 1 year of trading days
LOW_BELOW = 33.33        # IV Percentile below this = Low bucket
HIGH_FROM = 66.67        # IV Percentile at or above this = High bucket
BUCKETS = ["Low", "Medium", "High"]
# ----------------------------------------------------------------------

FONT = "Arial"
BLUE = "0000FF"
GREEN = "008000"
NAVY = "1F3864"
GREY = "F2F2F2"


def f(bold=False, color="000000", size=10, italic=False):
    return Font(name=FONT, bold=bold, color=color, size=size, italic=italic)


HDR_FILL = PatternFill("solid", start_color=NAVY)
IN_FILL = PatternFill("solid", start_color="FFF2CC")
GREY_FILL = PatternFill("solid", start_color=GREY)
THIN = Side(style="thin", color="BFBFBF")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


# ----------------------------------------------------------------------
# Loading and checking the data
# ----------------------------------------------------------------------
def load_trades(path):
    if not os.path.isfile(path):
        sys.exit("Trade log not found: " + path)
    t = pd.read_csv(path)
    need = ["trade_no", "entry_date", "exit_date", "exit_reason", "net_pnl"]
    miss = [c for c in need if c not in t.columns]
    if miss:
        sys.exit("Trade log is missing columns: " + ", ".join(miss))
    t = t[need].copy()
    t["entry_date"] = pd.to_datetime(t["entry_date"]).dt.date
    t["exit_date"] = pd.to_datetime(t["exit_date"]).dt.date
    t["net_pnl"] = t["net_pnl"].astype(float)
    if t["trade_no"].duplicated().any():
        sys.exit("Trade log has duplicate trade numbers.")
    if t["net_pnl"].isna().any():
        sys.exit("Trade log has blank net_pnl values.")
    return t.sort_values("trade_no").reset_index(drop=True)


def load_vix(path):
    if not os.path.isfile(path):
        sys.exit("VIX file not found: " + path)
    v = pd.read_csv(path)
    need = ["date", "open", "high", "low", "close"]
    miss = [c for c in need if c not in v.columns]
    if miss:
        sys.exit("VIX file is missing columns: " + ", ".join(miss))
    if "weekend_session" not in v.columns:
        v["weekend_session"] = 0
    v["date"] = pd.to_datetime(v["date"]).dt.date
    # Special Saturday/Sunday sessions are left out, same as Project 1.
    v = v[v["weekend_session"] == 0].copy()
    for c in ["open", "high", "low", "close"]:
        v[c] = v[c].astype(float)
    if v["date"].duplicated().any():
        sys.exit("VIX file has duplicate dates.")
    if v["close"].isna().any():
        sys.exit("VIX file has blank close values.")
    return v.sort_values("date").reset_index(drop=True)[
        ["date", "open", "high", "low", "close"]]


def tag_trades(trades, vix, lookback, low_below, high_from):
    """Python version of the same maths the Excel formulas use."""
    pos = {d: i for i, d in enumerate(vix["date"])}
    close = vix["close"].to_numpy()
    out = []
    for _, r in trades.iterrows():
        if r["entry_date"] not in pos:
            sys.exit("No VIX value for entry date %s (trade %d)"
                     % (r["entry_date"], r["trade_no"]))
        i = pos[r["entry_date"]]
        if i + 1 < lookback:
            sys.exit("Not enough VIX history before trade %d" % r["trade_no"])
        w = close[i - lookback + 1: i + 1]
        x = close[i]
        pct = round(float((w < x).sum()) / lookback * 100.0, 4)
        rank = round(float((x - w.min()) / (w.max() - w.min()) * 100.0), 4)
        b = "Low" if pct < low_below else ("Medium" if pct < high_from else "High")
        out.append((x, pct, rank, b))
    t = trades.copy()
    t["entry_vix"] = [o[0] for o in out]
    t["iv_pct"] = [o[1] for o in out]
    t["iv_rank"] = [o[2] for o in out]
    t["bucket"] = [o[3] for o in out]
    return t


def bucket_table(t):
    rows = []
    for b in BUCKETS + ["All"]:
        s = t if b == "All" else t[t["bucket"] == b]
        n = len(s)
        avg = s["net_pnl"].mean() if n else 0.0
        sd = s["net_pnl"].std(ddof=1) if n > 1 else 0.0
        rows.append(dict(bucket=b, n=n, win=(s["net_pnl"] > 0).mean() if n else 0.0,
                         avg=avg, total=s["net_pnl"].sum(), sd=sd,
                         sharpe=(avg / sd if sd else 0.0),
                         se=(sd / np.sqrt(n) if n else 0.0),
                         vix=s["entry_vix"].mean() if n else 0.0))
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------
# Excel helpers
# ----------------------------------------------------------------------
def hdr(ws, row, col, text):
    c = ws.cell(row=row, column=col, value=text)
    c.font = f(True, "FFFFFF")
    c.fill = HDR_FILL
    c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    c.border = BOX
    return c


def put(ws, ref, value, fmt=None, font=None, fill=None, align=None, border=True):
    c = ws[ref]
    c.value = value
    c.font = font or f()
    if fmt:
        c.number_format = fmt
    if fill:
        c.fill = fill
    if align:
        c.alignment = align
    if border:
        c.border = BOX
    return c


def serial(d):
    return (d - dt.date(1899, 12, 30)).days


def style_chart(ch, title, w=16.5, h=8.2):
    ch.title = title
    ch.title.overlay = False
    ch.roundedCorners = False
    ch.width, ch.height = w, h
    if ch.legend is not None:
        ch.legend.overlay = False
        ch.legend.position = "b"
    ch.x_axis.delete = False
    ch.y_axis.delete = False


def build_excel(trades_tagged, vix, path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    wc = wb.create_sheet("Charts")
    wt = wb.create_sheet("Trade_Tags")
    wv = wb.create_sheet("VIX_Daily")
    wn = wb.create_sheet("Notes")

    nt = len(trades_tagged)
    nv = len(vix)
    t_last = nt + 1
    v_last = nv + 1

    # ---------------- VIX_Daily ----------------
    for j, h in enumerate(["Date", "Open", "High", "Low", "Close"], 1):
        hdr(wv, 1, j, h)
    for i, r in enumerate(vix.itertuples(index=False), 2):
        c = wv.cell(row=i, column=1, value=r.date)
        c.number_format = "dd-mmm-yyyy"
        for j, val in enumerate([r.open, r.high, r.low, r.close], 2):
            c = wv.cell(row=i, column=j, value=float(val))
            c.number_format = "0.00"
        for j in range(1, 6):
            wv.cell(row=i, column=j).font = f(color=BLUE)
    for col, w in zip("ABCDE", [14, 10, 10, 10, 10]):
        wv.column_dimensions[col].width = w
    wv.freeze_panes = "A2"

    vdate = "VIX_Daily!$A$2:$A$%d" % v_last
    vclose = "VIX_Daily!$E$2:$E$%d" % v_last

    # ---------------- Summary: settings ----------------
    ws.sheet_view.showGridLines = False
    put(ws, "A1", "Project 2 - Volatility Regime Study", font=f(True, NAVY, 16), border=False)
    put(ws, "A2", "NIFTY weekly Iron Condor (1 lot, 50% profit target): results grouped by "
                  "India VIX level on the day of entry", font=f(italic=True, color="595959"),
        border=False)

    put(ws, "A4", "Settings (blue cells can be changed)", font=f(True, NAVY, 11), border=False)
    put(ws, "A5", "VIX lookback (trading days)", fill=GREY_FILL)
    put(ws, "B5", LOOKBACK_DAYS, "0", f(color=BLUE), IN_FILL)
    put(ws, "A6", "Low bucket: IV Percentile below", fill=GREY_FILL)
    put(ws, "B6", LOW_BELOW, "0.00", f(color=BLUE), IN_FILL)
    put(ws, "A7", "High bucket: IV Percentile at or above", fill=GREY_FILL)
    put(ws, "B7", HIGH_FROM, "0.00", f(color=BLUE), IN_FILL)
    put(ws, "C5", "About 1 year of trading days. Used only to rank today's VIX.",
        font=f(italic=True, color="595959"), border=False)
    put(ws, "C6", "About one third. Medium bucket is between the two lines.",
        font=f(italic=True, color="595959"), border=False)
    put(ws, "C7", "About two thirds.", font=f(italic=True, color="595959"), border=False)

    # ---------------- Summary: table ----------------
    TH = 17                       # table header row
    r0 = TH + 1                   # first bucket row
    rl = r0 + 2                   # last bucket row
    ra = rl + 1                   # all trades row
    put(ws, "A%d" % (TH - 1), "Results by VIX bucket (P&L is net of all costs, in Rs)",
        font=f(True, NAVY, 11), border=False)
    heads = ["Bucket", "Rule (IV Percentile)", "Trades", "Win rate", "Avg P&L per trade",
             "Total P&L", "Std dev of P&L", "Sharpe-style ratio", "Std error of avg",
             "Avg entry VIX"]
    for j, h in enumerate(heads, 1):
        hdr(ws, TH, j, h)
    ws.row_dimensions[TH].height = 32

    tb = "Trade_Tags!$J$2:$J$%d" % t_last   # bucket column
    tp = "Trade_Tags!$E$2:$E$%d" % t_last   # net pnl
    tq = "Trade_Tags!$K$2:$K$%d" % t_last   # pnl squared
    tw = "Trade_Tags!$L$2:$L$%d" % t_last   # win flag
    tv = "Trade_Tags!$G$2:$G$%d" % t_last   # entry vix
    money = '#,##0;[Red]-#,##0;"-"'
    for k, b in enumerate(BUCKETS):
        r = r0 + k
        put(ws, "A%d" % r, b, font=f(True))
        rule = {0: '="below "&TEXT($B$6,"0.0")',
                1: '=TEXT($B$6,"0.0")&" to below "&TEXT($B$7,"0.0")',
                2: '=TEXT($B$7,"0.0")&" and above"'}[k]
        put(ws, "B%d" % r, rule)
        put(ws, "C%d" % r, '=COUNTIF(%s,$A%d)' % (tb, r), "0", f(color=GREEN))
        put(ws, "D%d" % r, '=IF(C%d=0,0,SUMIF(%s,$A%d,%s)/C%d)' % (r, tb, r, tw, r),
            "0.0%", f(color=GREEN))
        put(ws, "E%d" % r, '=IF(C%d=0,0,SUMIF(%s,$A%d,%s)/C%d)' % (r, tb, r, tp, r),
            money, f(color=GREEN))
        put(ws, "F%d" % r, '=SUMIF(%s,$A%d,%s)' % (tb, r, tp), money, f(color=GREEN))
        put(ws, "G%d" % r,
            '=IF(C%d<2,0,SQRT(MAX(0,(SUMIF(%s,$A%d,%s)-C%d*E%d^2)/(C%d-1))))'
            % (r, tb, r, tq, r, r, r), money, f(color=GREEN))
        put(ws, "H%d" % r, '=IF(G%d=0,0,E%d/G%d)' % (r, r, r), "0.00")
        put(ws, "I%d" % r, '=IF(C%d<2,0,G%d/SQRT(C%d))' % (r, r, r), money)
        put(ws, "J%d" % r, '=IF(C%d=0,0,SUMIF(%s,$A%d,%s)/C%d)' % (r, tb, r, tv, r),
            "0.00", f(color=GREEN))
    r = ra
    put(ws, "A%d" % r, "All trades", font=f(True), fill=GREY_FILL)
    put(ws, "B%d" % r, "-", fill=GREY_FILL)
    put(ws, "C%d" % r, "=SUM(C%d:C%d)" % (r0, rl), "0", f(True), GREY_FILL)
    put(ws, "D%d" % r, "=SUM(%s)/C%d" % (tw, r), "0.0%", f(True, GREEN), GREY_FILL)
    put(ws, "E%d" % r, "=SUM(%s)/C%d" % (tp, r), money, f(True, GREEN), GREY_FILL)
    put(ws, "F%d" % r, "=SUM(F%d:F%d)" % (r0, rl), money, f(True), GREY_FILL)
    put(ws, "G%d" % r,
        "=SQRT(MAX(0,(SUM(%s)-C%d*E%d^2)/(C%d-1)))" % (tq, r, r, r), money,
        f(True, GREEN), GREY_FILL)
    put(ws, "H%d" % r, "=IF(G%d=0,0,E%d/G%d)" % (r, r, r), "0.00", f(True), GREY_FILL)
    put(ws, "I%d" % r, "=G%d/SQRT(C%d)" % (r, r), money, f(True), GREY_FILL)
    put(ws, "J%d" % r, "=AVERAGE(%s)" % tv, "0.00", f(True, GREEN), GREY_FILL)

    put(ws, "A%d" % (ra + 1),
        "Check: trades in the three buckets add up to the trade log count -> ",
        font=f(italic=True, color="595959"), border=False)
    put(ws, "F%d" % (ra + 1), '=IF(C%d=COUNT(%s),"OK","MISMATCH")' % (ra, tp),
        font=f(True, GREEN), border=False)

    # ---------------- Summary: noise check ----------------
    NR = ra + 4
    put(ws, "A%d" % (NR - 1), "Is the difference real or just noise?",
        font=f(True, NAVY, 11), border=False)
    avg_rng = "$E$%d:$E$%d" % (r0, rl)
    name_rng = "$A$%d:$A$%d" % (r0, rl)
    se_rng = "$I$%d:$I$%d" % (r0, rl)
    put(ws, "A%d" % NR, "Best bucket (highest avg P&L)", fill=GREY_FILL)
    put(ws, "B%d" % NR, "=INDEX(%s,MATCH(MAX(%s),%s,0))" % (name_rng, avg_rng, avg_rng),
        font=f(True))
    put(ws, "A%d" % (NR + 1), "Worst bucket (lowest avg P&L)", fill=GREY_FILL)
    put(ws, "B%d" % (NR + 1), "=INDEX(%s,MATCH(MIN(%s),%s,0))" % (name_rng, avg_rng, avg_rng),
        font=f(True))
    put(ws, "A%d" % (NR + 2), "Gap in avg P&L (best minus worst)", fill=GREY_FILL)
    put(ws, "B%d" % (NR + 2), "=MAX(%s)-MIN(%s)" % (avg_rng, avg_rng), money)
    put(ws, "A%d" % (NR + 3), "Std error of that gap", fill=GREY_FILL)
    put(ws, "B%d" % (NR + 3),
        "=SQRT(INDEX(%s,MATCH(MAX(%s),%s,0))^2+INDEX(%s,MATCH(MIN(%s),%s,0))^2)"
        % (se_rng, avg_rng, avg_rng, se_rng, avg_rng, avg_rng), money)
    put(ws, "A%d" % (NR + 4), "Gap divided by its std error", fill=GREY_FILL)
    put(ws, "B%d" % (NR + 4), "=IF(B%d=0,0,B%d/B%d)" % (NR + 3, NR + 2, NR + 3), "0.00")
    put(ws, "C%d" % (NR + 4),
        "Rule of thumb: below 2 means the gap could easily be luck.",
        font=f(italic=True, color="595959"), border=False)
    for k in range(5):
        ws.cell(row=NR + k, column=2).alignment = Alignment(horizontal="right")

    # ---------------- Summary: headline ----------------
    put(ws, "A9", "Headline answer", font=f(True, NAVY, 11), border=False)
    put(ws, "A10",
        '="Best bucket by average P&L per trade: "&B%d&" VIX (Rs "&TEXT(MAX(%s),"#,##0;-#,##0")&" per trade). '
        'Worst: "&B%d&" VIX (Rs "&TEXT(MIN(%s),"#,##0;-#,##0")&" per trade)."'
        % (NR, avg_rng, NR + 1, avg_rng), border=False)
    put(ws, "A11",
        '=IF(MAX(%s)<=0,"Every VIX bucket loses money after costs, so no VIX filter turns this strategy profitable.",'
        '"At least one VIX bucket made money after costs.")' % avg_rng, border=False)
    put(ws, "A12",
        '=IF(B%d>=2,"The gap between best and worst bucket is large compared with its noise, so VIX level may matter.",'
        '"The gap between best and worst bucket is small compared with its noise (ratio "&TEXT(B%d,"0.0")&"), '
        'so this data does not prove that VIX level matters.")' % (NR + 4, NR + 4),
        border=False)
    put(ws, "A13",
        '="Trades tested: "&C%d&" (entry dates "&TEXT(MIN(Trade_Tags!$B$2:$B$%d),"dd-mmm-yyyy")&" to "'
        '&TEXT(MAX(Trade_Tags!$B$2:$B$%d),"dd-mmm-yyyy")&")."' % (ra, t_last, t_last),
        font=f(color="595959"), border=False)
    for rr in (10, 11, 12):
        ws["A%d" % rr].font = f(True if rr == 10 else False)

    widths = {"A": 40, "B": 26, "C": 10, "D": 11, "E": 16, "F": 14, "G": 14, "H": 14,
              "I": 14, "J": 13}
    for k, w in widths.items():
        ws.column_dimensions[k].width = w

    # ---------------- Trade_Tags ----------------
    th = ["Trade no", "Entry date", "Exit date", "Exit reason", "Net P&L (Rs)",
          "VIX row", "Entry-day VIX close", "IV Percentile", "IV Rank", "Bucket",
          "P&L squared", "Win (1/0)"]
    for j, h in enumerate(th, 1):
        hdr(wt, 1, j, h)
    wt.row_dimensions[1].height = 30
    for i, r in enumerate(trades_tagged.itertuples(index=False), 2):
        wt.cell(row=i, column=1, value=int(r.trade_no)).font = f(color=BLUE)
        c = wt.cell(row=i, column=2, value=r.entry_date)
        c.number_format = "dd-mmm-yyyy"
        c.font = f(color=BLUE)
        c = wt.cell(row=i, column=3, value=r.exit_date)
        c.number_format = "dd-mmm-yyyy"
        c.font = f(color=BLUE)
        wt.cell(row=i, column=4, value=r.exit_reason).font = f(color=BLUE)
        c = wt.cell(row=i, column=5, value=float(r.net_pnl))
        c.number_format = money
        c.font = f(color=BLUE)
        wt.cell(row=i, column=6, value="=MATCH(B%d,%s,0)" % (i, vdate)).font = f(color=GREEN)
        c = wt.cell(row=i, column=7, value="=INDEX(%s,F%d)" % (vclose, i))
        c.number_format = "0.00"
        c.font = f(color=GREEN)
        win = ("INDEX(%s,F{i}-Summary!$B$5+1):INDEX(%s,F{i})" % (vclose, vclose)).format(i=i)
        c = wt.cell(row=i, column=8,
                    value='=IF(F%d<Summary!$B$5,"n/a",ROUND(SUMPRODUCT(--(%s<G%d))/Summary!$B$5*100,4))'
                          % (i, win, i))
        c.number_format = "0.0"
        c.font = f(color=GREEN)
        c = wt.cell(row=i, column=9,
                    value='=IF(F%d<Summary!$B$5,"n/a",ROUND((G%d-MIN(%s))/(MAX(%s)-MIN(%s))*100,4))'
                          % (i, i, win, win, win))
        c.number_format = "0.0"
        c.font = f(color=GREEN)
        c = wt.cell(row=i, column=10,
                    value='=IF(H%d="n/a","n/a",IF(H%d<Summary!$B$6,"Low",IF(H%d<Summary!$B$7,"Medium","High")))'
                          % (i, i, i))
        c.font = f(color=GREEN)
        c = wt.cell(row=i, column=11, value="=E%d^2" % i)
        c.number_format = "#,##0"
        c.font = f()
        wt.cell(row=i, column=12, value="=IF(E%d>0,1,0)" % i).font = f()
    for col, w in zip("ABCDEFGHIJKL", [9, 13, 13, 14, 13, 9, 13, 12, 10, 10, 14, 10]):
        wt.column_dimensions[col].width = w
    wt.freeze_panes = "A2"

    # ---------------- Charts ----------------
    wc.sheet_view.showGridLines = False
    put(wc, "A1", "Charts - all numbers come from the Summary sheet",
        font=f(True, NAVY, 14), border=False)

    cats = Reference(ws, min_col=1, min_row=r0, max_row=rl)

    def bar(col, title, anchor, ytitle, fmt, color):
        ch = BarChart()
        ch.type = "col"
        ch.add_data(Reference(ws, min_col=col, min_row=TH, max_row=rl), titles_from_data=True)
        ch.set_categories(cats)
        style_chart(ch, title, 12.5, 7.6)
        ch.legend = None
        ch.y_axis.title = ytitle
        ch.y_axis.title.overlay = False
        ch.x_axis.title = "VIX bucket at entry"
        ch.x_axis.title.overlay = False
        ch.x_axis.tickLblPos = "low"
        ch.y_axis.number_format = fmt
        ch.y_axis.majorGridlines = ch.y_axis.majorGridlines
        ch.series[0].graphicalProperties = GraphicalProperties(solidFill=color)
        ch.gapWidth = 80
        wc.add_chart(ch, anchor)

    bar(5, "Average P&L per trade by VIX bucket (Rs)", "A3", "Rs per trade", "#,##0", "1F3864")
    bar(4, "Win rate by VIX bucket", "J3", "Share of winning trades", "0%", "2E75B6")
    bar(8, "Sharpe-style ratio by VIX bucket", "A20", "Avg P&L / Std dev", "0.00", "548235")

    sc = ScatterChart()
    sc.style = 2
    style_chart(sc, "India VIX history and trade entry days", 25.5, 8.6)
    sc.scatterStyle = "lineMarker"
    xs = Reference(wv, min_col=1, min_row=2, max_row=v_last)
    ys = Reference(wv, min_col=5, min_row=2, max_row=v_last)
    s1 = Series(ys, xs, title="India VIX close")
    s1.marker.symbol = "none"
    s1.graphicalProperties.line.solidFill = "7F7F7F"
    s1.graphicalProperties.line.width = 12000
    s1.smooth = False
    sc.series.append(s1)
    xe = Reference(wt, min_col=2, min_row=2, max_row=t_last)
    ye = Reference(wt, min_col=7, min_row=2, max_row=t_last)
    s2 = Series(ye, xe, title="VIX on trade entry day")
    s2.marker.symbol = "circle"
    s2.marker.size = 5
    s2.marker.graphicalProperties = GraphicalProperties(solidFill="C00000")
    s2.marker.graphicalProperties.line.solidFill = "C00000"
    s2.graphicalProperties.line.noFill = True
    s2.smooth = False
    sc.series.append(s2)
    sc.x_axis.number_format = "mmm-yy"
    sc.x_axis.scaling.min = serial(vix["date"].iloc[0])
    sc.x_axis.scaling.max = serial(vix["date"].iloc[-1])
    sc.x_axis.majorUnit = 183
    sc.x_axis.title = "Date"
    sc.x_axis.title.overlay = False
    sc.y_axis.title = "India VIX"
    sc.y_axis.title.overlay = False
    sc.y_axis.scaling.min = 0
    sc.x_axis.tickLblPos = "low"
    wc.add_chart(sc, "A37")

    # ---------------- Notes ----------------
    wn.sheet_view.showGridLines = False
    put(wn, "A1", "Notes, definitions and limits", font=f(True, NAVY, 14), border=False)
    notes = [
        ("What was done",
         "Each Project 1 trade was tagged with the India VIX close on its entry day, then "
         "grouped into Low, Medium or High VIX. Results are the finished net P&L of each trade."),
        ("Why entry day VIX",
         "The trade is decided on the entry day, so the VIX known on that day is the only "
         "VIX that could have been used to decide. Using the exit day VIX would look into the future."),
        ("Entry time",
         "Trades enter at the 15:29 or 15:30 minute bar, so the daily VIX close is known at that time."),
        ("IV Percentile",
         "Share of the last N trading days (setting B5, default 252) on which VIX closed lower than "
         "the entry-day VIX. The window includes the entry day."),
        ("IV Rank",
         "(Entry VIX - lowest VIX in the window) / (highest - lowest) x 100. Shown for information. "
         "Buckets use IV Percentile."),
        ("Buckets",
         "Low: percentile below B6. High: percentile at or above B7. Medium: between. The 33 / 67 "
         "lines are a simple one-third split, chosen before looking at results. They are settings, "
         "not proven best values. Do not change them after seeing results to make the chart look better."),
        ("Sharpe-style ratio",
         "Average P&L per trade divided by its standard deviation. It is per trade, not yearly, so "
         "it cannot be compared with yearly Sharpe numbers elsewhere."),
        ("Std error",
         "Std dev divided by the square root of the trade count. It shows how much an average "
         "could move by luck alone. Small buckets have large std errors."),
        ("Weekend sessions",
         "Six special Saturday/Sunday NSE sessions are left out of the VIX history, the same way "
         "Project 1 skips weekend sessions."),
        ("Limit 1 - small sample",
         "About 150 trades split in three buckets leaves roughly 30 to 70 trades each. Differences "
         "between buckets can easily be luck. See the noise check on the Summary sheet."),
        ("Limit 2 - one strategy, one period",
         "Only one strategy (Iron Condor) over about 3 years (June 2023 to May 2026). The result "
         "may not hold for other strategies or other years."),
        ("Limit 3 - VIX mix",
         "Most entries happened when VIX was fairly calm. High VIX days are fewer, so conclusions "
         "about high VIX are weaker."),
        ("Data sources",
         "Trades: Project 1 trade log (1 lot, 50% profit target, full cost model). "
         "VIX: NSE India VIX daily history, 2022 to 2026, merged and checked."),
        ("Colour code",
         "Blue = typed inputs and raw data. Black = formulas. Green = formulas that read another sheet."),
    ]
    hdr(wn, 3, 1, "Topic")
    hdr(wn, 3, 2, "Explanation")
    for k, (a, b) in enumerate(notes, 4):
        put(wn, "A%d" % k, a, font=f(True), align=Alignment(vertical="top", wrap_text=True))
        put(wn, "B%d" % k, b, align=Alignment(vertical="top", wrap_text=True))
        wn.row_dimensions[k].height = max(30, 15 * (len(b) // 95 + 1))
    wn.column_dimensions["A"].width = 30
    wn.column_dimensions["B"].width = 105

    from openpyxl.worksheet.properties import PageSetupProperties
    for sh in (ws, wc, wn):
        sh.page_setup.orientation = "landscape"
        sh.page_setup.fitToWidth = 1
        sh.page_setup.fitToHeight = 0
        sh.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)

    wb.calculation.fullCalcOnLoad = True   # Excel calculates all formulas when it opens the file
    wb.save(path)


# ----------------------------------------------------------------------
def main():
    trade_csv, vix_csv, out_dir = TRADE_LOG_CSV, VIX_CSV, OUTPUT_DIR
    if len(sys.argv) >= 3:
        trade_csv, vix_csv = sys.argv[1], sys.argv[2]
    if len(sys.argv) >= 4:
        out_dir = sys.argv[3]

    trades = load_trades(trade_csv)
    vix = load_vix(vix_csv)
    tagged = tag_trades(trades, vix, LOOKBACK_DAYS, LOW_BELOW, HIGH_FROM)
    tab = bucket_table(tagged)

    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, OUTPUT_NAME)
    build_excel(tagged, vix, out)

    print("Trades read      :", len(trades))
    print("VIX days used    :", len(vix), "(weekend sessions left out)")
    print("Lookback (days)  :", LOOKBACK_DAYS)
    print()
    print("%-8s %6s %9s %12s %12s %9s" % ("Bucket", "Trades", "Win rate", "Avg P&L",
                                          "Total P&L", "Sharpe"))
    for r in tab.itertuples():
        print("%-8s %6d %8.1f%% %12.2f %12.2f %9.3f" % (r.bucket, r.n, r.win * 100, r.avg,
                                                         r.total, r.sharpe))
    print()
    print("Saved:", out)
    print("Open the file in Excel (not a preview window) so the formulas calculate,")
    print("then press Ctrl+S once to store the numbers.")


if __name__ == "__main__":
    main()