"""
Project 4 - Monte Carlo risk simulator for the Project 1 NIFTY weekly Iron Condor backtest.

WHAT IT DOES (plain English)
    Takes the net P&L of every trade in the Project 1 trade log (1 lot, 50% profit target) and
    reshuffles the ORDER of those trades thousands of times. Each shuffle is one "trial".
    The same trades are used every time, so every trial ends at the same final capital.
    Only the path changes: how deep the dips are and how early they come.

    For every trial it records:
      - worst drawdown (largest fall from the highest capital reached so far, starting capital included)
      - worst drawdown inside the first 6 months of trades
      - lowest capital reached
      - capital needed to be able to open every trade in that order (margin check)
      - whether capital hit zero, and whether a trade could not be opened for lack of margin
      - longest run of losing trades

HOW TO RUN
    python montecarlo_risk_simulator.py
    (optional) python montecarlo_risk_simulator.py <input_csv> <output_folder>

OUTPUTS (written to OUTPUT_DIR)
    montecarlo_simulation_results.csv      one row per trial
    Project4_RiskSimulator_Summary.xlsx    summary workbook with charts (formulas read the Trials sheet)
"""
import os
import sys
import math

import numpy as np
import pandas as pd
from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference, Series
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter as L
from openpyxl.worksheet.properties import PageSetupProperties

# ======================================================================
# SETTINGS (change only here)
# ======================================================================
INPUT_CSV = (r"C:\Z Files\backtest_ready_files\project1_ironcondor_backtest_output_file"
             r"\1_script_code_and_output_file_for_1lot_50%profittarget"
             r"\ironcondor_trade_log_2023-06-01_2026-05-19.csv")
OUTPUT_DIR = r"C:\Z Files\backtest_ready_files\project2_montecarlo_risk_simulator_output_file"

STARTING_CAPITAL = 300_000.0        # Rs, agreed starting capital (about 33% above the worst-case need found by the simulation)
N_TRIALS = 5000                     # number of random shuffles
RANDOM_SEED = 42                    # fixed so the run can be repeated exactly
EARLY_WINDOW_MONTHS = 6             # "first 6 months" question
DD_THRESHOLDS = [0.10, 0.20, 0.30, 0.40, 0.50]    # drawdown levels, as share of starting capital
CAPITAL_CONFIDENCE_LEVELS = [0.90, 0.95, 0.99]    # share of shuffles that must be able to open every trade

RESULTS_CSV_NAME = "montecarlo_simulation_results.csv"
EXCEL_NAME = "Project4_RiskSimulator_Summary.xlsx"

REQUIRED_COLUMNS = ["trade_no", "entry_date", "lots", "net_pnl", "margin_used", "cumulative_net_pnl"]


# ======================================================================
# LOADING AND CHECKING THE TRADE LOG
# ======================================================================
def load_trades(path):
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Trade log not found: {path}")
    df = pd.read_csv(path)
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"Trade log is missing columns: {missing}")
    df = df.sort_values("trade_no").reset_index(drop=True)
    if df["trade_no"].duplicated().any():
        raise ValueError("Duplicate trade_no values in the trade log.")
    for c in ("net_pnl", "margin_used", "cumulative_net_pnl"):
        if df[c].isna().any():
            raise ValueError(f"Blank values found in column {c}.")
    if (df["margin_used"] <= 0).any():
        raise ValueError("margin_used must be positive on every trade.")
    if not (df["lots"] == 1).all():
        print("WARNING: not every trade is 1 lot. Position sizing is NOT rescaled by this script.")
    diff = abs(df["net_pnl"].sum() - df["cumulative_net_pnl"].iloc[-1])
    if diff > 0.01:
        raise ValueError(f"net_pnl does not add up to the last cumulative_net_pnl (difference {diff:.2f}).")
    df["entry_date"] = pd.to_datetime(df["entry_date"])
    return df


def trades_in_months(df, months):
    """Number of trades that fit in `months` months at the average trading pace of the data."""
    span_months = (df["entry_date"].max() - df["entry_date"].min()).days / 30.4375
    return max(1, int(round(len(df) * months / span_months))), span_months


# ======================================================================
# SIMULATION
# ======================================================================
def make_permutations(n_trades, n_trials, seed):
    """Each row is a different random order of trade positions 0..n_trades-1."""
    rng = np.random.default_rng(seed)
    base = np.tile(np.arange(n_trades), (n_trials, 1))
    return rng.permuted(base, axis=1)


def evaluate(pnl, margin, idx, start, early_trades):
    """
    pnl, margin : 1-D arrays, one value per trade (original order)
    idx         : 2-D array (trials x trades) of trade positions, the order traded in each trial
    Returns a dict of arrays, one value per trial (plus the equity paths).
    """
    paths = pnl[idx]
    mar = margin[idx]
    n_trials, n_trades = paths.shape
    cum = np.cumsum(paths, axis=1)

    equity = np.empty((n_trials, n_trades + 1))
    equity[:, 0] = start
    equity[:, 1:] = start + cum
    peak = np.maximum.accumulate(equity, axis=1)
    dd = peak - equity

    max_dd = dd.max(axis=1)
    dd_early = dd[:, : early_trades + 1].max(axis=1)
    min_equity = equity.min(axis=1)

    # capital needed so that EVERY trade can be opened: equity before the trade >= its margin
    cum_before = np.concatenate([np.zeros((n_trials, 1)), cum[:, :-1]], axis=1)
    required_capital = (mar - cum_before).max(axis=1)
    equity_before = start + cum_before
    blocked_mask = equity_before < mar
    blocked = blocked_mask.any(axis=1)
    first_blocked = np.where(blocked, blocked_mask.argmax(axis=1) + 1, np.nan)

    ruined = min_equity <= 0

    # longest run of losing trades
    loss = paths < 0
    run = np.zeros(n_trials)
    longest = np.zeros(n_trials)
    for t in range(n_trades):
        run = (run + 1) * loss[:, t]
        longest = np.maximum(longest, run)

    return {
        "equity": equity,
        "max_dd": max_dd,
        "dd_early": dd_early,
        "min_equity": min_equity,
        "required_capital": required_capital,
        "ruined": ruined,
        "blocked": blocked,
        "first_blocked": first_blocked,
        "longest_losing_streak": longest.astype(int),
    }


def build_results_frame(res, start):
    n = len(res["max_dd"])
    return pd.DataFrame({
        "trial": np.arange(1, n + 1),
        "max_drawdown_rs": np.round(res["max_dd"], 2),
        "max_drawdown_pct_of_start": np.round(res["max_dd"] / start, 6),
        "drawdown_first_6m_rs": np.round(res["dd_early"], 2),
        "drawdown_first_6m_pct_of_start": np.round(res["dd_early"] / start, 6),
        "min_equity_rs": np.round(res["min_equity"], 2),
        "required_capital_rs": np.round(res["required_capital"], 2),
        "longest_losing_streak": res["longest_losing_streak"],
        "hit_zero": res["ruined"].astype(int),
        "blocked_by_margin": res["blocked"].astype(int),
        "first_blocked_trade_no": res["first_blocked"],
    })


# ======================================================================
# EXCEL WORKBOOK
# ======================================================================
FONT = "Arial"
f_norm = Font(name=FONT, size=10)
f_bold = Font(name=FONT, size=10, bold=True)
f_title = Font(name=FONT, size=16, bold=True, color="1F3864")
f_sub = Font(name=FONT, size=10, italic=True, color="595959")
f_head = Font(name=FONT, size=10, bold=True, color="FFFFFF")
f_input = Font(name=FONT, size=10, color="0000FF")
f_link = Font(name=FONT, size=10, color="008000")
f_sect = Font(name=FONT, size=11, bold=True, color="1F3864")
fill_head = PatternFill("solid", fgColor="1F3864")
fill_sect = PatternFill("solid", fgColor="D9E1F2")
fill_key = PatternFill("solid", fgColor="FFF2CC")
thin = Side(style="thin", color="BFBFBF")
box = Border(left=thin, right=thin, top=thin, bottom=thin)
wrap = Alignment(wrap_text=True, vertical="top")
center = Alignment(horizontal="center", vertical="center", wrap_text=True)
vcenter = Alignment(wrap_text=True, vertical="center")
NUM0 = '#,##0;(#,##0);"-"'
PCT1 = "0.0%"


def nice_bins(values, target_bins=14):
    """Pick a round bin width so the histogram has about target_bins bars."""
    lo, hi = float(np.min(values)), float(np.max(values))
    steps = [50, 100, 200, 250, 500, 1000, 2000, 2500, 5000, 10000, 20000, 25000, 50000, 100000]
    need = (hi - lo) / target_bins
    width = next((st for st in steps if st >= need), steps[-1])
    first = math.floor(lo / width) * width
    n_bins = int(math.floor((hi - first) / width)) + 1       # last upper edge is always above the maximum
    return first, width, n_bins


def sheet_head(ws, row, headers):
    for j, h in enumerate(headers, start=1):
        c = ws.cell(row=row, column=j, value=h)
        c.font, c.fill, c.alignment, c.border = f_head, fill_head, center, box


def section(ws, row, text, last_col):
    ws.cell(row=row, column=1, value=text).font = f_sect
    for j in range(1, last_col + 1):
        ws.cell(row=row, column=j).fill = fill_sect


def build_excel(path, trades, res, real, results_df, bands, info):
    n_trials = len(results_df)
    n_trades = len(trades)
    start = info["start"]

    wb = Workbook()
    ws_sum = wb.active
    ws_sum.title = "Summary"
    ws_cht = wb.create_sheet("Charts")
    ws_dst = wb.create_sheet("Distribution")
    ws_bnd = wb.create_sheet("Equity_Bands")
    ws_tr = wb.create_sheet("Trials")
    ws_nt = wb.create_sheet("Notes")

    # ------------------------------------------------------------ Trials
    cols = list(results_df.columns)
    sheet_head(ws_tr, 1, cols)
    ws_tr.row_dimensions[1].height = 45
    fmts = {"max_drawdown_rs": NUM0, "max_drawdown_pct_of_start": PCT1, "drawdown_first_6m_rs": NUM0,
            "drawdown_first_6m_pct_of_start": PCT1, "min_equity_rs": NUM0, "required_capital_rs": NUM0}
    for i, row in enumerate(results_df.itertuples(index=False), start=2):
        for j, (cname, v) in enumerate(zip(cols, row), start=1):
            if isinstance(v, float) and math.isnan(v):
                v = None
            elif hasattr(v, "item"):
                v = v.item()
            c = ws_tr.cell(row=i, column=j, value=v)
            c.font = f_input
            if cname in fmts:
                c.number_format = fmts[cname]
    TR_LAST = n_trials + 1
    for j in range(1, len(cols) + 1):
        ws_tr.column_dimensions[L(j)].width = 17
    ws_tr.freeze_panes = "B2"
    ws_tr.auto_filter.ref = f"A1:{L(len(cols))}{TR_LAST}"

    def T(col_name):
        c = L(cols.index(col_name) + 1)
        return f"Trials!${c}$2:${c}${TR_LAST}"

    # ------------------------------------------------------------ Summary
    ws = ws_sum
    ws.sheet_view.showGridLines = False
    ws["A1"] = "Project 4 - Monte Carlo Risk Simulator: Results Summary"
    ws["A1"].font = f_title
    ws["A2"] = (f"Input: the {n_trades} trades of the Project 1 Iron Condor backtest (1 lot, 50% profit target, June 2023 to May 2026, 3 years). "
                f"The order of the trades is reshuffled {n_trials:,} times; the trades themselves never change.")
    ws["A2"].font = f_sub
    ws.merge_cells("A2:D2")
    ws["A2"].alignment = wrap
    ws.row_dimensions[2].height = 30
    ws["A3"] = ("Colour guide: blue = typed in by the script (settings and facts about the input trades), "
                "green = read from the Trials sheet, black = calculated on this sheet.")
    ws["A3"].font = f_sub

    r = 5
    section(ws, r, "1. Settings and facts about the input trades", 4)
    r += 1
    sheet_head(ws, r, ["Item", "Value", "What it means in plain English"])
    ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=4)
    r += 1
    S = {}   # name -> row
    settings = [
        ("start", "Starting capital (Rs)", start, NUM0, "Money in the account before the first trade."),
        ("n_trials", "Number of shuffles", f"=COUNT({T('trial')})", "#,##0", "Each shuffle is one random order of the same trades."),
        ("n_trades", "Trades in each shuffle", n_trades, "0", "All trades of the backtest, one lot each."),
        ("seed", "Random seed", info["seed"], "0", "Fixed number so the same shuffles can be repeated exactly."),
        ("early", "Trades counted as the first 6 months", info["early_trades"], "0", f"About {info['early_trades']} trades at the average pace of {n_trades / info['span_months']:.1f} trades a month."),
        ("max_margin", "Largest margin needed for one trade (Rs)", info["max_margin"], NUM0, "Estimated margin of the most expensive single trade in the backtest."),
        ("total_pnl", "Total net P&L of all trades (Rs)", info["total_pnl"], NUM0, "Same in every shuffle, because the same trades are only reordered."),
        ("final_cap", "Final capital in every shuffle (Rs)", "=B{start}+B{total_pnl}", NUM0, "Starting capital plus total net P&L. Shuffling cannot change this."),
        ("real_dd", "Worst drawdown in the real order (Rs)", info["real_dd"], NUM0, "Largest fall from the highest capital so far (starting capital counts), in the order the trades really happened."),
    ]
    for key, label, val, fmt, expl in settings:
        S[key] = r
        r += 1
    r = S["start"]
    for key, label, val, fmt, expl in settings:
        if isinstance(val, str):
            val = val.format(**S)
        ws.cell(row=r, column=1, value=label).font = f_norm
        c = ws.cell(row=r, column=2, value=val)
        c.number_format = fmt
        c.font = f_link if (isinstance(val, str) and "Trials!" in val) else (f_norm if isinstance(val, str) else f_input)
        ws.cell(row=r, column=3, value=expl).font = f_norm
        ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=4)
        for j in range(1, 5):
            ws.cell(row=r, column=j).border = box
            ws.cell(row=r, column=j).alignment = vcenter if j != 2 else Alignment(horizontal="right", vertical="center")
        ws.row_dimensions[r].height = 28
        r += 1

    r += 1
    section(ws, r, "2. Headline answers (calculated live from the Trials sheet)", 4)
    r += 1
    sheet_head(ws, r, ["Measure", "Value", "What it means in plain English"])
    ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=4)
    r += 1
    H = {}
    head_rows = [
        ("p_zero", "Shuffles where capital fell to zero or below", f"=AVERAGE({T('hit_zero')})", PCT1, "Share of shuffles that wiped out the account at some point."),
        ("p_block", "Shuffles where a trade could not be opened (capital below its margin)", f"=AVERAGE({T('blocked_by_margin')})", PCT1, "Share of shuffles where, before some trade, capital was lower than the margin that trade needed."),
        ("dd_med", "Worst drawdown, typical shuffle (Rs)", f"=MEDIAN({T('max_drawdown_rs')})", NUM0, "Half of the shuffles had a worst drawdown below this, half above."),
        ("dd_95", "Worst drawdown, 95th percentile (Rs)", f"=PERCENTILE({T('max_drawdown_rs')},0.95)", NUM0, "Only 5% of shuffles had a deeper worst drawdown than this."),
        ("dd_max", "Worst drawdown, worst shuffle (Rs)", f"=MAX({T('max_drawdown_rs')})", NUM0, "The deepest dip found in any shuffle."),
        ("dd_rank", "Share of shuffles whose worst drawdown was no worse than the real order's", f"=COUNTIF({T('max_drawdown_rs')},\"<=\"&B{S['real_dd']})/B{S['n_trials']}", PCT1, "Low = the real order was unlucky. High = the real order was lucky."),
    ]
    for lvl in CAPITAL_CONFIDENCE_LEVELS:
        head_rows.append((f"cap_{int(round(lvl * 100))}", f"Capital needed to open every trade in {lvl:.0%} of shuffles (Rs)",
                          f"=PERCENTILE({T('required_capital_rs')},{lvl})", NUM0,
                          f"With this much capital, {lvl:.0%} of shuffles could open every single trade (margin met every time)."))
    head_rows += [
        ("cap_all", "Capital needed to open every trade in all shuffles (Rs)", f"=MAX({T('required_capital_rs')})", NUM0, "Enough for even the worst shuffle."),
        ("st_med", "Longest losing streak, typical shuffle (trades)", f"=MEDIAN({T('longest_losing_streak')})", "0", "Most losing trades in a row, typical shuffle."),
        ("st_max", "Longest losing streak, worst shuffle (trades)", f"=MAX({T('longest_losing_streak')})", "0", "Most losing trades in a row in any shuffle."),
    ]
    for key, label, val, fmt, expl in head_rows:
        H[key] = r
        ws.cell(row=r, column=1, value=label).font = f_norm
        c = ws.cell(row=r, column=2, value=val)
        c.number_format = fmt
        c.font = f_link
        ws.cell(row=r, column=3, value=expl).font = f_norm
        ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=4)
        for j in range(1, 5):
            ws.cell(row=r, column=j).border = box
            ws.cell(row=r, column=j).alignment = vcenter if j != 2 else Alignment(horizontal="right", vertical="center")
        ws.row_dimensions[r].height = 30
        r += 1
    for key in ("p_zero", "p_block", f"cap_{int(round(CAPITAL_CONFIDENCE_LEVELS[1] * 100))}"):
        for j in range(1, 5):
            ws.cell(row=H[key], column=j).fill = fill_key

    r += 1
    section(ws, r, "3. How often did the worst drawdown reach each level?", 4)
    r += 1
    sheet_head(ws, r, ["Drawdown level (share of starting capital)", "Whole 3 years", "First 6 months only", "Level in Rs"])
    ws.row_dimensions[r].height = 30
    r += 1
    TH0 = r
    for th in DD_THRESHOLDS:
        c = ws.cell(row=r, column=1, value=th)
        c.font, c.number_format, c.alignment = f_input, "0%", Alignment(horizontal="left")
        c = ws.cell(row=r, column=2, value=f"=COUNTIF({T('max_drawdown_pct_of_start')},\">=\"&A{r})/$B${S['n_trials']}")
        c.font, c.number_format = f_link, PCT1
        c = ws.cell(row=r, column=3, value=f"=COUNTIF({T('drawdown_first_6m_pct_of_start')},\">=\"&A{r})/$B${S['n_trials']}")
        c.font, c.number_format = f_link, PCT1
        c = ws.cell(row=r, column=4, value=f"=A{r}*$B${S['start']}")
        c.font, c.number_format = f_norm, NUM0
        for j in range(1, 5):
            ws.cell(row=r, column=j).border = box
        r += 1
    ws.cell(row=r, column=1,
            value="Reading: each percentage is the share of the shuffles whose worst fall reached at least that level. "
                  "Levels are measured against the starting capital.").font = f_sub
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)
    ws.cell(row=r, column=1).alignment = wrap
    ws.row_dimensions[r].height = 30

    r += 2
    section(ws, r, "4. Conclusion", 4)
    p95 = f"cap_{int(round(CAPITAL_CONFIDENCE_LEVELS[1] * 100))}"
    p99 = f"cap_{int(round(CAPITAL_CONFIDENCE_LEVELS[2] * 100))}"
    concl = [
        f'="With a starting capital of Rs "&TEXT(B{S["start"]},"#,##0")&", capital fell to zero in "&TEXT(B{H["p_zero"]},"0.0%")&" of the "&TEXT(B{S["n_trials"]},"#,##0")&" shuffles, and a trade could not be opened for lack of margin in "&TEXT(B{H["p_block"]},"0.0%")&"."',
        f'="The worst dip was Rs "&TEXT(B{H["dd_med"]},"#,##0")&" in a typical shuffle, Rs "&TEXT(B{H["dd_95"]},"#,##0")&" or more in the worst 5% of shuffles, and Rs "&TEXT(B{H["dd_max"]},"#,##0")&" in the worst shuffle. The real order had Rs "&TEXT(B{S["real_dd"]},"#,##0")&"."',
        f'="To be able to open every trade in 95% of shuffles you need about Rs "&TEXT(B{H[p95]},"#,##0")&" of capital, and about Rs "&TEXT(B{H[p99]},"#,##0")&" for 99%."',
        f'="Every shuffle ends at Rs "&TEXT(B{S["final_cap"]},"#,##0")&", because the trades lose Rs "&TEXT(-B{S["total_pnl"]},"#,##0")&" in total. Shuffling changes how deep and how early the dips are, not whether the account ends lower."',
    ]
    for k, t in enumerate(concl):
        rr = r + 1 + k
        ws.cell(row=rr, column=1, value=t).font = f_norm
        ws.merge_cells(start_row=rr, start_column=1, end_row=rr, end_column=4)
        ws.cell(row=rr, column=1).alignment = wrap
        ws.row_dimensions[rr].height = 36
    for col, w in zip("ABCD", (62, 22, 40, 34)):
        ws.column_dimensions[col].width = w

    # ------------------------------------------------------------ Distribution
    wd = ws_dst
    wd.sheet_view.showGridLines = False
    wd["A1"] = "Distribution tables (feed the histograms on the Charts sheet)"
    wd["A1"].font = f_title
    blocks = [
        ("Worst drawdown per shuffle (Rs)", "max_drawdown_rs", "max_dd", 1),
        ("Capital needed to open every trade (Rs)", "required_capital_rs", "required_capital", 8),
    ]
    DIST = {}
    for title, cname, rkey, c0 in blocks:
        first, width, n_bins = nice_bins(res[rkey])
        wd.cell(row=3, column=c0, value=title).font = f_sect
        for j in range(c0, c0 + 5):
            wd.cell(row=3, column=j).fill = fill_sect
        wd.cell(row=2, column=c0, value="Bin width (Rs)").font = f_norm
        c = wd.cell(row=2, column=c0 + 1, value=width)
        c.font, c.number_format = f_input, NUM0
        for j, h in enumerate(["From (Rs)", "To (Rs, not included)", "Label", "Shuffles", "Share"], start=c0):
            cc = wd.cell(row=4, column=j, value=h)
            cc.font, cc.fill, cc.alignment, cc.border = f_head, fill_head, center, box
        a, b, lab, cnt, shr = (L(c0 + k) for k in range(5))
        rng_ = T(cname)
        for k in range(n_bins):
            rr = 5 + k
            lo_cell = wd.cell(row=rr, column=c0, value=(first if k == 0 else f"={b}{rr - 1}"))
            lo_cell.font = f_input if k == 0 else f_norm
            lo_cell.number_format = NUM0
            wd.cell(row=rr, column=c0 + 1, value=f"={a}{rr}+${L(c0 + 1)}$2").number_format = NUM0
            wd.cell(row=rr, column=c0 + 2, value=f'=TEXT({a}{rr}/1000,"0.0")&"k-"&TEXT({b}{rr}/1000,"0.0")&"k"')
            wd.cell(row=rr, column=c0 + 3, value=f'=COUNTIFS({rng_},">="&{a}{rr},{rng_},"<"&{b}{rr})').font = f_link
            wd.cell(row=rr, column=c0 + 4, value=f"={cnt}{rr}/$B${S['n_trials']}".replace("$B$", "Summary!$B$")).number_format = PCT1
            for j in range(c0, c0 + 5):
                wd.cell(row=rr, column=j).border = box
                if j == c0 and k == 0:
                    wd.cell(row=rr, column=j).font = f_input
                elif j == c0 + 3:
                    wd.cell(row=rr, column=j).font = f_link
                else:
                    wd.cell(row=rr, column=j).font = f_norm
        tot = 5 + n_bins
        wd.cell(row=tot, column=c0, value="Total").font = f_bold
        wd.cell(row=tot, column=c0 + 3, value=f"=SUM({cnt}5:{cnt}{tot - 1})").font = f_bold
        wd.cell(row=tot + 1, column=c0, value="Check: equals number of shuffles").font = f_sub
        wd.cell(row=tot + 1, column=c0 + 3,
                value=f'=IF({cnt}{tot}=Summary!$B${S["n_trials"]},"OK","MISMATCH")').font = f_bold
        DIST[rkey] = (c0, n_bins)
        wd.column_dimensions[L(c0)].width = 16
        wd.column_dimensions[L(c0 + 1)].width = 20
        wd.column_dimensions[L(c0 + 2)].width = 14
        wd.column_dimensions[L(c0 + 3)].width = 12
        wd.column_dimensions[L(c0 + 4)].width = 10
    wd.column_dimensions["G"].width = 4

    # ------------------------------------------------------------ Equity_Bands
    wb_ = ws_bnd
    wb_.sheet_view.showGridLines = False
    sheet_head(wb_, 1, ["Trade number", "5th percentile capital (Rs)", "Median capital (Rs)", "95th percentile capital (Rs)",
                        "Real order capital (Rs)", "Starting capital (Rs)"])
    wb_.row_dimensions[1].height = 45
    for t_no in range(n_trades + 1):
        rr = 2 + t_no
        vals = [t_no, float(bands[0][t_no]), float(bands[1][t_no]), float(bands[2][t_no]), float(real["equity"][0][t_no])]
        for j, v in enumerate(vals, start=1):
            c = wb_.cell(row=rr, column=j, value=v)
            c.font = f_input
            c.number_format = "0" if j == 1 else NUM0
        c = wb_.cell(row=rr, column=6, value=f"=Summary!$B${S['start']}")
        c.font, c.number_format = f_link, NUM0
    BND_LAST = n_trades + 2
    for j in range(1, 7):
        wb_.column_dimensions[L(j)].width = 22
    wb_.freeze_panes = "A2"
    wb_.cell(row=BND_LAST + 2, column=1,
             value="Capital after each trade number (0 = before the first trade), across all shuffles. The percentile columns "
                   "are calculated by the script; the real-order column follows the trade log.").font = f_sub

    # ------------------------------------------------------------ Charts
    wc = ws_cht
    wc.sheet_view.showGridLines = False
    wc["A1"] = "Charts"
    wc["A1"].font = f_title
    wc["A2"] = "The histograms read the Distribution sheet, which counts the Trials sheet with formulas."
    wc["A2"].font = f_sub

    def fix(ch, title, xt, yt, w=17, h=9):
        ch.title = title
        ch.x_axis.title = xt
        ch.y_axis.title = yt
        ch.width, ch.height = w, h
        ch.roundedCorners = False
        ch.x_axis.delete = False
        ch.y_axis.delete = False
        if ch.legend is not None:
            ch.legend.overlay = False
            ch.legend.position = "b"
        ch.title.overlay = False
        ch.x_axis.title.overlay = False
        ch.y_axis.title.overlay = False
        ch.x_axis.tickLblPos = "low"

    fan = LineChart()
    for col, name, colr, dash in ((2, "5th percentile", "7F7F7F", "dash"), (3, "Median", "1F3864", None),
                                  (4, "95th percentile", "7F7F7F", "dash"), (5, "Real order", "C55A11", None)):
        s = Series(Reference(wb_, min_col=col, min_row=2, max_row=BND_LAST), title=name)
        s.graphicalProperties.line.solidFill = colr
        s.graphicalProperties.line.width = 22000 if name in ("Median", "Real order") else 15000
        if dash:
            s.graphicalProperties.line.dashStyle = dash
        s.smooth = False
        fan.series.append(s)
    fan.set_categories(Reference(wb_, min_col=1, min_row=2, max_row=BND_LAST))
    fix(fan, "Capital after each trade: the range across all shuffles (Rs, axis does not start at zero)", "Trade number", "Rs", w=34, h=10)
    fan.y_axis.number_format = "#,##0"
    fan.y_axis.scaling.min = math.floor(min(float(np.min(bands[0])), float(np.min(real["equity"]))) / 50000) * 50000
    fan.y_axis.scaling.max = (math.ceil(start / 50000) + 1) * 50000
    fan.x_axis.tickLblSkip = 10
    fan.x_axis.tickMarkSkip = 10
    wc.add_chart(fan, "A4")

    for (rkey, anchor, title, xt, colr) in (
            ("max_dd", "A26", "Worst drawdown in each shuffle: how many shuffles per range", "Worst drawdown range (Rs)", "1F3864"),
            ("required_capital", "L26", "Capital needed to open every trade: how many shuffles per range", "Capital range (Rs)", "548235")):
        c0, n_bins = DIST[rkey]
        ch = BarChart()
        ch.type = "col"
        ch.grouping = "clustered"
        ch.add_data(Reference(wd, min_col=c0 + 3, min_row=4, max_row=4 + n_bins), titles_from_data=True)
        ch.set_categories(Reference(wd, min_col=c0 + 2, min_row=5, max_row=4 + n_bins))
        ch.series[0].graphicalProperties.solidFill = colr
        ch.legend = None
        ch.gapWidth = 15
        fix(ch, title, xt, "Number of shuffles", w=17, h=9)
        wc.add_chart(ch, anchor)

    # ------------------------------------------------------------ Notes
    wn = ws_nt
    wn.sheet_view.showGridLines = False
    wn["A1"] = "Notes: method, assumptions and limits"
    wn["A1"].font = f_title
    sections = [
        ("Method", [
            f"The input is the net P&L and the margin of each of the {n_trades} trades in the Project 1 trade log (1 lot, 50% profit target, June 2023 to May 2026).",
            f"The order of the trades is reshuffled {n_trials:,} times with a fixed random seed ({info['seed']}). Each shuffle uses every trade exactly once, so every shuffle has the same total.",
            "For each shuffle the capital is followed trade by trade, starting from the starting capital. A trade keeps its own margin when it moves to a new position.",
        ]),
        ("Definitions", [
            "Drawdown = highest capital reached so far (the starting capital counts as the first peak) minus the current capital. Worst drawdown = the largest such fall in the shuffle.",
            "Capital needed to open every trade = for the order traded, the largest of (the trade's margin minus the profit or loss made before it). With at least this much capital, no trade is ever blocked.",
            "Blocked = capital before a trade is lower than that trade's margin. The simulation still counts the trade afterwards, so later drawdowns are what the numbers would be if trading could continue.",
            "Percentile: the 95th percentile of worst drawdown means 95% of shuffles had a worst drawdown at or below that figure.",
        ]),
        ("Assumptions and limits", [
            "Only the order of trades changes. Trades are treated as independent. In real markets, bad trades often cluster in certain market conditions, so real clustering can be worse than a random shuffle.",
            "No new trades are invented, and each shuffle uses every trade exactly once, so the total result never changes between shuffles. A method that draws trades with replacement would also vary the total; it is not used here.",
            "Position size is fixed at 1 lot. Lot size changed over time (50, 25, 75, 65), so rupee results of different years are not directly comparable.",
            "Margin is the estimate used in Project 1 (worst-case loss plus 2% exposure margin). Real broker margin can be higher, especially near expiry.",
            "The input strategy loses money after costs. This simulator measures how deep the dips can get and how much capital is needed; it does not show the strategy making money.",
            "Percentages of drawdown are measured against the starting capital, not against the running peak.",
        ]),
        ("Checks done on the script", [
            "Tested against a hand-worked 5-trade example, and against a slow trade-by-trade loop on random data (no differences).",
            "Every shuffle contains each trade exactly once, and every shuffle ends at the same final capital.",
            "The required-capital figure was tested both ways: with exactly that capital no trade is blocked, with 1 rupee less one is.",
            "Re-running with the same seed gives the same results.",
        ]),
    ]
    rr = 3
    for title, lines in sections:
        wn.cell(row=rr, column=1, value=title).font = f_sect
        wn.cell(row=rr, column=1).fill = fill_sect
        rr += 1
        for t in lines:
            wn.cell(row=rr, column=1, value="- " + t).font = f_norm
            wn.cell(row=rr, column=1).alignment = wrap
            wn.row_dimensions[rr].height = 30 if len(t) < 170 else 44
            rr += 1
        rr += 1
    wn.column_dimensions["A"].width = 150

    for _w in (ws_sum, ws_cht, ws_dst, ws_bnd, ws_nt):
        _w.page_setup.orientation = "landscape"
        _w.page_setup.fitToWidth = 1
        _w.page_setup.fitToHeight = 0
        _w.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws_tr.page_setup.orientation = "landscape"
    ws_tr.print_title_rows = "1:1"
    ws_sum.sheet_properties.tabColor = "1F3864"
    ws_cht.sheet_properties.tabColor = "548235"
    wb.calculation.fullCalcOnLoad = True
    wb.save(path)
    return S, H


# ======================================================================
# MAIN
# ======================================================================
def main(input_csv=INPUT_CSV, output_dir=OUTPUT_DIR):
    os.makedirs(output_dir, exist_ok=True)
    trades = load_trades(input_csv)
    pnl = trades["net_pnl"].to_numpy(dtype=float)
    margin = trades["margin_used"].to_numpy(dtype=float)
    n_trades = len(trades)
    early_trades, span_months = trades_in_months(trades, EARLY_WINDOW_MONTHS)
    early_trades = min(early_trades, n_trades)

    idx = make_permutations(n_trades, N_TRIALS, RANDOM_SEED)
    # safety: each shuffle must use every trade exactly once
    assert (np.sort(idx, axis=1) == np.arange(n_trades)).all(), "shuffle is not a true permutation"
    res = evaluate(pnl, margin, idx, STARTING_CAPITAL, early_trades)
    real = evaluate(pnl, margin, np.arange(n_trades)[None, :], STARTING_CAPITAL, early_trades)

    # every shuffle must end at the same capital
    finals = res["equity"][:, -1]
    assert np.allclose(finals, STARTING_CAPITAL + pnl.sum()), "final capital differs between shuffles"

    results_df = build_results_frame(res, STARTING_CAPITAL)
    csv_path = os.path.join(output_dir, RESULTS_CSV_NAME)
    results_df.to_csv(csv_path, index=False)

    bands = np.percentile(res["equity"], [5, 50, 95], axis=0)
    info = {"start": STARTING_CAPITAL, "seed": RANDOM_SEED, "early_trades": early_trades, "span_months": span_months,
            "max_margin": float(margin.max()), "total_pnl": float(pnl.sum()), "real_dd": float(real["max_dd"][0])}
    xlsx_path = os.path.join(output_dir, EXCEL_NAME)
    build_excel(xlsx_path, trades, res, real, results_df, bands, info)

    req = res["required_capital"]
    print("=" * 70)
    print("RUN SUMMARY - Project 4 Monte Carlo risk simulator")
    print("=" * 70)
    print(f"Input trade log          : {input_csv}")
    print(f"Trades used              : {n_trades}  (entries {trades['entry_date'].min().date()} to {trades['entry_date'].max().date()}, {span_months:.1f} months)")
    print(f"Shuffles                 : {N_TRIALS}   random seed {RANDOM_SEED}")
    print(f"Starting capital (Rs)    : {STARTING_CAPITAL:,.0f}")
    print(f"Total net P&L (Rs)       : {pnl.sum():,.2f}   (same in every shuffle)")
    print(f"Final capital (Rs)       : {STARTING_CAPITAL + pnl.sum():,.2f}   (same in every shuffle)")
    print(f"Largest trade margin (Rs): {margin.max():,.0f}")
    print(f"First-6-months window    : {early_trades} trades")
    print("-" * 70)
    print(f"Real order worst drawdown (Rs)       : {real['max_dd'][0]:,.0f}")
    print(f"Worst drawdown, median shuffle (Rs)  : {np.median(res['max_dd']):,.0f}")
    print(f"Worst drawdown, 95th percentile (Rs) : {np.percentile(res['max_dd'], 95):,.0f}")
    print(f"Worst drawdown, worst shuffle (Rs)   : {res['max_dd'].max():,.0f}")
    print(f"Shuffles where capital hit zero      : {res['ruined'].mean():.1%}")
    print(f"Shuffles with a trade blocked by margin: {res['blocked'].mean():.1%}")
    for lvl in CAPITAL_CONFIDENCE_LEVELS:
        print(f"Capital to open every trade, {lvl:.0%} of shuffles (Rs): {np.percentile(req, lvl * 100):,.0f}")
    print(f"Capital to open every trade, all shuffles (Rs)    : {req.max():,.0f}")
    for th in DD_THRESHOLDS:
        print(f"Worst drawdown >= {th:.0%} of start: whole period {np.mean(res['max_dd'] / STARTING_CAPITAL >= th):.1%}, "
              f"first 6 months {np.mean(res['dd_early'] / STARTING_CAPITAL >= th):.1%}")
    print("-" * 70)
    print(f"Saved: {csv_path}")
    print(f"Saved: {xlsx_path}")
    print("Open the Excel file once and press Save, so the calculated values are stored in it.")
    return res, real, results_df


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) == 2:
        main(args[0], args[1])
    elif len(args) == 0:
        main()
    else:
        print("Usage: python montecarlo_risk_simulator.py [input_csv output_folder]")
        sys.exit(1)