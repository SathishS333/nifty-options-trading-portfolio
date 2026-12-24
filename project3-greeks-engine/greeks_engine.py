"""
Project 3 - Black-Scholes Greeks Engine (built from scratch) and its validation

WHAT THIS FILE DOES
    Part A  The ENGINE: small functions that take spot, strike, time to expiry,
            interest rate and volatility, and give back the option price and
            the Greeks (delta, gamma, vega, theta, rho). A second function
            works backwards: given a real market price, it finds the implied
            volatility (IV). The engine uses only Python's own math module.

    Part B  The TEST: the engine is run on every option leg in the Project 1
            trade log (4 legs x 153 trades, at entry and at exit). Each answer
            is checked in several independent ways (see Notes sheet).

INPUT FILES
    1. Project 1 trade log CSV (1 lot, 50% profit target)
    2. RBI 91-day T-bill cut-off yield CSV (risk-free rate, weekly)

OUTPUT FILES
    greeks_validation_results.csv           (one row per option price tested)
    Project3_GreeksEngine_Validation.xlsx   (summary, charts, results, notes)

ASSUMPTIONS (also written in the Excel Notes sheet)
    * Model: Black-Scholes with a continuous dividend yield (set to 0%).
    * Time to expiry: exact clock time from the trade timestamp to 15:30 on
      expiry day, divided by 365 days.
    * Risk-free rate: latest RBI 91-day T-bill cut-off yield on or before the
      trade date (carried forward between weekly auctions).
    * Vega is per 1 volatility point (1%). Theta is per calendar day.
      Rho is per 1% change in the interest rate. Delta and gamma are raw.

HOW TO RUN
    python greeks_engine.py
    (or) python greeks_engine.py trade_log.csv rate_file.csv output_folder

NEEDS: pandas, numpy, scipy, openpyxl.  OPTIONAL: py_vollib (extra cross-check)
    pip install pandas numpy scipy openpyxl py_vollib
"""

import math
import os
import sys
import warnings

import numpy as np
import pandas as pd

# ----------------------------------------------------------------------
# SETTINGS - change only here
# ----------------------------------------------------------------------
TRADE_LOG_CSV = (
    r"C:\Z Files\backtest_ready_files\project1_ironcondor_backtest_output_file"
    r"\1_script_code_and_output_file_for_1lot_50%profittarget"
    r"\ironcondor_trade_log_2023-06-01_2026-05-19.csv"
)
RATE_CSV = r"C:\Z Files\backtest_ready_files\rbi_91day_tbill_cutoff_yields.csv"
OUTPUT_DIR = r"C:\Z Files\backtest_ready_files\project3_greeks_engine_output_file"
RESULTS_CSV_NAME = "greeks_validation_results.csv"
OUTPUT_XLSX_NAME = "Project3_GreeksEngine_Validation.xlsx"

DIVIDEND_YIELD = 0.0          # 0% = ignored (tiny effect on 1-week options)
EXPIRY_CLOCK_TIME = "15:30"   # expiry time on expiry day
DAYS_IN_YEAR = 365.0
# ----------------------------------------------------------------------

LEGS = [("short_call", "call", "short"), ("short_put", "put", "short"),
        ("long_call", "call", "long"), ("long_put", "put", "long")]


# ======================================================================
# PART A - THE ENGINE (uses only the math module)
# ======================================================================
SQRT_2 = math.sqrt(2.0)
SQRT_2PI = math.sqrt(2.0 * math.pi)


def norm_cdf(x):
    """Standard normal cumulative probability."""
    return 0.5 * (1.0 + math.erf(x / SQRT_2))


def norm_pdf(x):
    """Standard normal bell-curve height."""
    return math.exp(-0.5 * x * x) / SQRT_2PI


def _d1_d2(S, K, T, r, q, sigma):
    srt = sigma * math.sqrt(T)
    d1 = (math.log(S / K) + (r - q + 0.5 * sigma * sigma) * T) / srt
    return d1, d1 - srt


def bs_price(S, K, T, r, q, sigma, kind):
    """Black-Scholes price of a European call or put."""
    d1, d2 = _d1_d2(S, K, T, r, q, sigma)
    if kind == "call":
        return S * math.exp(-q * T) * norm_cdf(d1) - K * math.exp(-r * T) * norm_cdf(d2)
    return K * math.exp(-r * T) * norm_cdf(-d2) - S * math.exp(-q * T) * norm_cdf(-d1)


def bs_greeks(S, K, T, r, q, sigma, kind):
    """Delta, gamma, vega (per 1 vol point), theta (per day), rho (per 1%)."""
    d1, d2 = _d1_d2(S, K, T, r, q, sigma)
    eq, er = math.exp(-q * T), math.exp(-r * T)
    pdf1 = norm_pdf(d1)
    sqrtT = math.sqrt(T)
    gamma = eq * pdf1 / (S * sigma * sqrtT)
    vega = S * eq * pdf1 * sqrtT / 100.0
    decay = -S * eq * pdf1 * sigma / (2.0 * sqrtT)
    if kind == "call":
        delta = eq * norm_cdf(d1)
        theta = decay - r * K * er * norm_cdf(d2) + q * S * eq * norm_cdf(d1)
        rho = K * T * er * norm_cdf(d2) / 100.0
    else:
        delta = eq * (norm_cdf(d1) - 1.0)
        theta = decay + r * K * er * norm_cdf(-d2) - q * S * eq * norm_cdf(-d1)
        rho = -K * T * er * norm_cdf(-d2) / 100.0
    return {"delta": delta, "gamma": gamma, "vega": vega,
            "theta": theta / DAYS_IN_YEAR, "rho": rho}


def implied_vol(price, S, K, T, r, q, kind, tol=1e-10, max_iter=200):
    """
    Find the volatility that makes the Black-Scholes price equal the market
    price. Newton-Raphson, with a safe bisection step whenever Newton would
    jump outside the bracket. Returns (iv, status, iterations).
    iv is a fraction (0.12 = 12%).
    """
    eq, er = math.exp(-q * T), math.exp(-r * T)
    if kind == "call":
        floor, cap = max(S * eq - K * er, 0.0), S * eq
    else:
        floor, cap = max(K * er - S * eq, 0.0), K * er
    if price <= floor + 1e-9:
        return None, "below_intrinsic", 0
    if price >= cap:
        return None, "above_upper_bound", 0
    lo, hi = 1e-4, 5.0
    if not (bs_price(S, K, T, r, q, lo, kind) < price < bs_price(S, K, T, r, q, hi, kind)):
        return None, "not_bracketed", 0
    sigma = min(max(math.sqrt(2.0 * math.pi / T) * price / S, 0.01), 3.0)
    for i in range(1, max_iter + 1):
        diff = bs_price(S, K, T, r, q, sigma, kind) - price
        if abs(diff) < tol:
            return sigma, "ok", i
        if diff > 0:
            hi = sigma
        else:
            lo = sigma
        d1, _ = _d1_d2(S, K, T, r, q, sigma)
        vega_raw = S * eq * norm_pdf(d1) * math.sqrt(T)
        step = sigma - diff / vega_raw if vega_raw > 1e-12 else None
        if step is None or not (lo < step < hi):
            step = 0.5 * (lo + hi)
        sigma = step
    return sigma, "ok", max_iter


# ======================================================================
# PART B - TEST HELPERS
# ======================================================================
def load_trades(path):
    if not os.path.isfile(path):
        sys.exit("Trade log not found: " + path)
    t = pd.read_csv(path)
    need = ["trade_no", "entry_date", "entry_time", "exit_date", "exit_time",
            "expiry_date", "spot_at_entry", "spot_at_exit"]
    for leg, _, _ in LEGS:
        need += [leg + "_strike", leg + "_entry_px", leg + "_exit_px"]
    miss = [c for c in need if c not in t.columns]
    if miss:
        sys.exit("Trade log is missing columns: " + ", ".join(miss))
    if t["trade_no"].duplicated().any():
        sys.exit("Trade log has duplicate trade numbers.")
    return t.sort_values("trade_no").reset_index(drop=True)


def load_rates(path):
    if not os.path.isfile(path):
        sys.exit("Rate file not found: " + path)
    r = pd.read_csv(path)
    for c in ["auction_date", "cutoff_yield_percent"]:
        if c not in r.columns:
            sys.exit("Rate file is missing column: " + c)
    r = r.dropna(subset=["auction_date", "cutoff_yield_percent"]).copy()
    r["auction_date"] = pd.to_datetime(r["auction_date"])
    r["cutoff_yield_percent"] = r["cutoff_yield_percent"].astype(float)
    if r["auction_date"].duplicated().any():
        sys.exit("Rate file has duplicate dates.")
    if not r["cutoff_yield_percent"].between(0, 20).all():
        sys.exit("Rate file has yields outside 0-20 percent. Please check it.")
    return r.sort_values("auction_date").reset_index(drop=True)


def rate_on(rates, day):
    """Latest auction on or before day. Returns (rate_pct, auction_date)."""
    ok = rates[rates["auction_date"] <= pd.Timestamp(day)]
    if ok.empty:
        sys.exit("No T-bill rate on or before %s" % day)
    row = ok.iloc[-1]
    return float(row["cutoff_yield_percent"]), row["auction_date"].date()


def make_checker():
    """Independent checkers: scipy (always) and py_vollib (if installed)."""
    from scipy.optimize import brentq
    from scipy.stats import norm

    def sp_price(S, K, T, r, q, s, kind):
        d1 = (math.log(S / K) + (r - q + 0.5 * s * s) * T) / (s * math.sqrt(T))
        d2 = d1 - s * math.sqrt(T)
        if kind == "call":
            return S * math.exp(-q * T) * norm.cdf(d1) - K * math.exp(-r * T) * norm.cdf(d2)
        return K * math.exp(-r * T) * norm.cdf(-d2) - S * math.exp(-q * T) * norm.cdf(-d1)

    def sp_iv(price, S, K, T, r, q, kind):
        try:
            return brentq(lambda v: sp_price(S, K, T, r, q, v, kind) - price,
                          1e-4, 5.0, xtol=1e-14, rtol=1e-14)
        except Exception:
            return None

    lib = None
    if DIVIDEND_YIELD == 0.0:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                from py_vollib.black_scholes import black_scholes as v_price
                from py_vollib.black_scholes.implied_volatility import implied_volatility as v_iv
                from py_vollib.black_scholes.greeks import analytical as v_g
            lib = (v_price, v_iv, v_g)
        except Exception:
            lib = None
    return sp_price, sp_iv, lib


def fd_greeks(S, K, T, r, q, sigma, kind):
    """Greeks by bumping inputs and re-pricing (no Greek formulas used)."""
    P = lambda s_, k_, t_, r_, v_: bs_price(s_, k_, t_, r_, q, v_, kind)
    h = S * 1e-6
    delta = (P(S + h, K, T, r, sigma) - P(S - h, K, T, r, sigma)) / (2 * h)
    h2 = S * 1e-4
    gamma = (P(S + h2, K, T, r, sigma) - 2 * P(S, K, T, r, sigma)
             + P(S - h2, K, T, r, sigma)) / (h2 * h2)
    e = 1e-5
    vega = (P(S, K, T, r, sigma + e) - P(S, K, T, r, sigma - e)) / (2 * e) / 100.0
    tau = T * 1e-5
    theta = -(P(S, K, T + tau, r, sigma) - P(S, K, T - tau, r, sigma)) / (2 * tau) / DAYS_IN_YEAR
    rho = (P(S, K, T, r + e, sigma) - P(S, K, T, r - e, sigma)) / (2 * e) / 100.0
    return {"delta": delta, "gamma": gamma, "vega": vega, "theta": theta, "rho": rho}


def build_rows(trades, rates):
    sp_price, sp_iv, lib = make_checker()
    q = DIVIDEND_YIELD
    rows = []
    for moment in ("entry", "exit"):
        for _, tr in trades.iterrows():
            day = tr[moment + "_date"]
            stamp = pd.Timestamp(str(day) + " " + str(tr[moment + "_time"]))
            expiry_ts = pd.Timestamp(str(tr["expiry_date"]) + " " + EXPIRY_CLOCK_TIME)
            T = (expiry_ts - stamp).total_seconds() / (DAYS_IN_YEAR * 86400.0)
            r_pct, r_date = rate_on(rates, day)
            r = r_pct / 100.0
            S = float(tr["spot_at_" + moment])
            for leg, kind, side in LEGS:
                K = float(tr[leg + "_strike"])
                px = float(tr[leg + "_" + moment + "_px"])
                row = dict(trade_no=int(tr["trade_no"]), moment=moment, leg=leg,
                           option_type=kind, side=side, timestamp=stamp,
                           expiry=expiry_ts, spot=S, strike=K,
                           moneyness_pct=(K / S - 1.0) * 100.0,
                           market_price=px, rate_pct=r_pct, rate_auction_date=r_date,
                           years_to_expiry=T, days_to_expiry=T * DAYS_IN_YEAR)
                if T <= 0 or px <= 0 or S <= 0 or K <= 0:
                    row["status"] = "bad_input"
                    rows.append(row)
                    continue
                iv, status, iters = implied_vol(px, S, K, T, r, q, kind)
                row["status"] = status
                row["iterations"] = iters
                if iv is None:
                    rows.append(row)
                    continue
                g = bs_greeks(S, K, T, r, q, iv, kind)
                model = bs_price(S, K, T, r, q, iv, kind)
                row.update(iv_pct=iv * 100.0, model_price=model,
                           err_roundtrip=abs(model - px),
                           delta=g["delta"], gamma=g["gamma"], vega=g["vega"],
                           theta=g["theta"], rho=g["rho"])
                # --- check: scipy price and scipy IV
                row["err_scipy_price"] = abs(sp_price(S, K, T, r, q, iv, kind) - model)
                siv = sp_iv(px, S, K, T, r, q, kind)
                if siv is not None:
                    row["err_scipy_iv"] = abs(siv - iv) * 100.0
                # --- check: finite-difference Greeks
                fd = fd_greeks(S, K, T, r, q, iv, kind)
                for k in ("delta", "gamma", "vega", "theta", "rho"):
                    row["err_fd_" + k] = abs(fd[k] - g[k])
                # --- check: put-call parity inside the engine
                c_ = bs_price(S, K, T, r, q, iv, "call")
                p_ = bs_price(S, K, T, r, q, iv, "put")
                row["err_parity"] = abs((c_ - p_) - (S * math.exp(-q * T) - K * math.exp(-r * T)))
                # --- check: sensible ranges
                ok_delta = (0 <= g["delta"] <= 1) if kind == "call" else (-1 <= g["delta"] <= 0)
                row["range_ok"] = int(ok_delta and g["gamma"] > 0 and g["vega"] > 0)
                # --- check: py_vollib (optional)
                if lib is not None:
                    v_price, v_iv, v_g = lib
                    f = "c" if kind == "call" else "p"
                    try:
                        row["err_lib_price"] = abs(v_price(f, S, K, T, r, iv) - model)
                        row["err_lib_iv"] = abs(v_iv(px, S, K, T, r, f) - iv) * 100.0
                        row["err_lib_delta"] = abs(v_g.delta(f, S, K, T, r, iv) - g["delta"])
                        row["err_lib_gamma"] = abs(v_g.gamma(f, S, K, T, r, iv) - g["gamma"])
                        row["err_lib_vega"] = abs(v_g.vega(f, S, K, T, r, iv) - g["vega"])
                        row["err_lib_theta"] = abs(v_g.theta(f, S, K, T, r, iv) - g["theta"])
                        row["err_lib_rho"] = abs(v_g.rho(f, S, K, T, r, iv) - g["rho"])
                    except Exception:
                        pass
                # --- compare with Project 1 entry delta (short legs, entry only)
                if moment == "entry" and side == "short":
                    p1 = tr.get(leg + "_delta")
                    if p1 is not None and not pd.isna(p1):
                        row["p1_delta"] = float(p1)
                        row["err_vs_p1_delta"] = g["delta"] - float(p1)
                rows.append(row)
    cols = ["trade_no", "moment", "leg", "option_type", "side", "timestamp", "expiry",
            "spot", "strike", "moneyness_pct", "market_price", "rate_pct",
            "rate_auction_date", "years_to_expiry", "days_to_expiry", "status",
            "iterations", "iv_pct", "model_price", "err_roundtrip", "delta", "gamma",
            "vega", "theta", "rho", "err_scipy_price", "err_scipy_iv", "err_fd_delta",
            "err_fd_gamma", "err_fd_vega", "err_fd_theta", "err_fd_rho", "err_parity",
            "range_ok", "err_lib_price", "err_lib_iv", "err_lib_delta", "err_lib_gamma",
            "err_lib_vega", "err_lib_theta", "err_lib_rho", "p1_delta", "err_vs_p1_delta"]
    df = pd.DataFrame(rows)
    for c in cols:
        if c not in df.columns:
            df[c] = np.nan
    return df[cols], lib is not None


# ======================================================================
# EXCEL
# ======================================================================
from openpyxl import Workbook  # noqa: E402
from openpyxl.chart import Reference, ScatterChart, Series  # noqa: E402
from openpyxl.chart.shapes import GraphicalProperties  # noqa: E402
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side  # noqa: E402
from openpyxl.utils import get_column_letter  # noqa: E402
from openpyxl.worksheet.properties import PageSetupProperties  # noqa: E402

FONT = "Arial"
NAVY, BLUE, GREEN = "1F3864", "0000FF", "008000"
HDR_FILL = PatternFill("solid", start_color=NAVY)
IN_FILL = PatternFill("solid", start_color="FFF2CC")
GREY_FILL = PatternFill("solid", start_color="F2F2F2")
THIN = Side(style="thin", color="BFBFBF")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def fnt(bold=False, color="000000", size=10, italic=False):
    return Font(name=FONT, bold=bold, color=color, size=size, italic=italic)


def put(ws, ref, value, fmt=None, font=None, fill=None, align=None, border=True):
    c = ws[ref]
    c.value = value
    c.font = font or fnt()
    if fmt:
        c.number_format = fmt
    if fill:
        c.fill = fill
    if align:
        c.alignment = align
    if border:
        c.border = BOX
    return c


def hdr(ws, row, col, text):
    c = ws.cell(row=row, column=col, value=text)
    c.font = fnt(True, "FFFFFF")
    c.fill = HDR_FILL
    c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    c.border = BOX


def style_chart(ch, title, w, h):
    ch.title = title
    ch.title.overlay = False
    ch.roundedCorners = False
    ch.width, ch.height = w, h
    if ch.legend is not None:
        ch.legend.overlay = False
        ch.legend.position = "b"
    ch.x_axis.delete = False
    ch.y_axis.delete = False


def scatter_series(ws, xcol, ycol, r1, r2, title, color, size=5):
    s = Series(Reference(ws, min_col=ycol, min_row=r1, max_row=r2),
               Reference(ws, min_col=xcol, min_row=r1, max_row=r2),
               title=title)
    s.marker.symbol = "circle"
    s.marker.size = size
    s.marker.graphicalProperties = GraphicalProperties(solidFill=color)
    s.marker.graphicalProperties.line.solidFill = color
    s.graphicalProperties.line.noFill = True
    s.smooth = False
    return s


def build_excel(df, path, used_lib, rates):
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    wc = wb.create_sheet("Charts")
    wr = wb.create_sheet("Results")
    wd = wb.create_sheet("Delta_Compare")
    wn = wb.create_sheet("Notes")

    # ---------------- Results ----------------
    cols = list(df.columns)
    L = {c: get_column_letter(i + 1) for i, c in enumerate(cols)}
    nrow = len(df)
    last = nrow + 1
    # extra chart helper columns
    extra = ["iv_call_pct", "iv_put_pct"]
    for j, h in enumerate(cols + extra, 1):
        hdr(wr, 1, j, h)
    wr.row_dimensions[1].height = 32
    fmts = {"timestamp": "dd-mmm-yyyy hh:mm", "expiry": "dd-mmm-yyyy hh:mm",
            "rate_auction_date": "dd-mmm-yyyy", "spot": "#,##0.00", "strike": "#,##0",
            "moneyness_pct": "0.00", "market_price": "0.00", "rate_pct": "0.0000",
            "years_to_expiry": "0.000000", "days_to_expiry": "0.0000", "iv_pct": "0.0000",
            "model_price": "0.0000", "delta": "0.0000", "gamma": "0.000000",
            "vega": "0.0000", "theta": "0.0000", "rho": "0.0000", "p1_delta": "0.0000",
            "err_vs_p1_delta": "0.00000"}
    for i, rec in enumerate(df.itertuples(index=False), 2):
        for j, (c, v) in enumerate(zip(cols, rec), 1):
            if isinstance(v, float) and math.isnan(v):
                v = None
            if isinstance(v, pd.Timestamp):
                v = v.to_pydatetime()
            cell = wr.cell(row=i, column=j, value=v)
            cell.font = fnt()
            if c in fmts:
                cell.number_format = fmts[c]
            elif c.startswith("err_"):
                cell.number_format = "0.0000000"
        iv = rec[cols.index("iv_pct")]
        if iv is not None and not (isinstance(iv, float) and math.isnan(iv)):
            kind = rec[cols.index("option_type")]
            cc = len(cols) + (1 if kind == "call" else 2)
            cell = wr.cell(row=i, column=cc, value=float(iv))
            cell.font = fnt()
            cell.number_format = "0.00"
    for j in range(1, len(cols) + len(extra) + 1):
        wr.column_dimensions[get_column_letter(j)].width = 14
    wr.column_dimensions[L["timestamp"]].width = 18
    wr.column_dimensions[L["expiry"]].width = 18
    wr.freeze_panes = "D2"
    ent_rows = [i + 2 for i, m in enumerate(df["moment"]) if m == "entry"]
    e1, e2 = min(ent_rows), max(ent_rows)

    def rng(c):
        return "Results!$%s$2:$%s$%d" % (L[c], L[c], last)

    # ---------------- Delta_Compare ----------------
    p1 = df[(df["moment"] == "entry") & df["p1_delta"].notna()].reset_index(drop=True)
    for j, h in enumerate(["Trade no", "Leg", "Project 1 delta (from trade log)",
                           "Engine delta (this project)", "Difference"], 1):
        hdr(wd, 1, j, h)
    wd.row_dimensions[1].height = 42
    for i, r_ in enumerate(p1.itertuples(index=False), 2):
        wd.cell(row=i, column=1, value=int(r_.trade_no)).font = fnt()
        wd.cell(row=i, column=2, value=r_.leg).font = fnt()
        c = wd.cell(row=i, column=3, value=float(r_.p1_delta))
        c.number_format, c.font = "0.0000", fnt(color=BLUE)
        c = wd.cell(row=i, column=4, value=float(r_.delta))
        c.number_format, c.font = "0.0000", fnt()
        c = wd.cell(row=i, column=5, value="=D%d-C%d" % (i, i))
        c.number_format, c.font = "0.00000", fnt()
    for col, w in zip("ABCDE", [10, 12, 22, 22, 14]):
        wd.column_dimensions[col].width = w
    wd.freeze_panes = "A2"
    d_last = len(p1) + 1

    # ---------------- Summary ----------------
    ws.sheet_view.showGridLines = False
    put(ws, "A1", "Project 3 - Black-Scholes Greeks Engine: Validation Summary",
        font=fnt(True, NAVY, 16), border=False)
    put(ws, "A2", "Engine written from scratch, tested on every option leg of the Project 1 "
                  "Iron Condor trade log (entry and exit prices)",
        font=fnt(italic=True, color="595959"), border=False)

    put(ws, "A4", "Settings used", font=fnt(True, NAVY, 11), border=False)
    put(ws, "A5", "Dividend yield (%)", fill=GREY_FILL)
    put(ws, "B5", DIVIDEND_YIELD * 100.0, "0.00", fnt(color=BLUE), IN_FILL)
    put(ws, "A6", "Expiry clock time", fill=GREY_FILL)
    put(ws, "B6", EXPIRY_CLOCK_TIME, None, fnt(color=BLUE), IN_FILL)
    put(ws, "A7", "Days in a year for time to expiry", fill=GREY_FILL)
    put(ws, "B7", DAYS_IN_YEAR, "0", fnt(color=BLUE), IN_FILL)
    put(ws, "A8", "Risk-free rate source", fill=GREY_FILL)
    put(ws, "B8", "RBI 91-day T-bill cut-off yield, latest on or before trade date",
        None, fnt(color=BLUE), IN_FILL)
    put(ws, "C5", "These are recorded values. To change them, edit the script and run it again.",
        font=fnt(italic=True, color="595959"), border=False)

    put(ws, "A10", "Headline", font=fnt(True, NAVY, 11), border=False)
    put(ws, "A11", '="Option prices tested: "&COUNTA(%s)&" ("&COUNTIF(%s,"entry")&" at entry, "&COUNTIF(%s,"exit")&" at exit)."'
        % (rng("status"), rng("moment"), rng("moment")), border=False)
    put(ws, "A12", '="Implied volatility solved for "&COUNTIF(%s,"ok")&" of them ("&TEXT(COUNTIF(%s,"ok")/COUNTA(%s),"0.0%%")&"). Not solvable: "&(COUNTA(%s)-COUNTIF(%s,"ok"))&" (see table below)."'
        % (rng("status"), rng("status"), rng("status"), rng("status"), rng("status")), border=False)
    put(ws, "A13", '=IF(COUNTIF(F20:F31,"FAIL")=0,"Every check that was run PASSED.","At least one check FAILED. See the Result column.")',
        font=fnt(True), border=False)

    TH = 19
    put(ws, "A%d" % (TH - 1), "Checks (differences are absolute values; tolerance cells are blue)",
        font=fnt(True, NAVY, 11), border=False)
    for j, h in enumerate(["Check", "What it proves", "Rows tested", "Largest difference",
                           "Tolerance", "Result"], 1):
        hdr(ws, TH, j, h)
    ws.row_dimensions[TH].height = 30
    checks = [
        ("1 Price round trip", "Solved IV puts the model price back on the real market price (Rs)",
         "err_roundtrip", 1e-6),
        ("2 IV vs scipy root finder", "Our Newton solver finds the same IV as scipy brentq (vol points)",
         "err_scipy_iv", 1e-6),
        ("3 Price vs scipy formula", "Our price equals a scipy-based Black-Scholes price (Rs)",
         "err_scipy_price", 1e-8),
        ("4a Delta vs bump-and-reprice", "Formula delta equals price change per 1 point of spot",
         "err_fd_delta", 1e-7),
        ("4b Gamma vs bump-and-reprice", "Formula gamma equals change in delta",
         "err_fd_gamma", 1e-5),
        ("4c Vega vs bump-and-reprice", "Formula vega equals price change per 1 vol point",
         "err_fd_vega", 1e-6),
        ("4d Theta vs bump-and-reprice", "Formula theta equals price change per day",
         "err_fd_theta", 1e-5),
        ("4e Rho vs bump-and-reprice", "Formula rho equals price change per 1% rate",
         "err_fd_rho", 1e-7),
        ("5 Put-call parity (engine)", "Call price minus put price equals spot minus discounted strike (Rs)",
         "err_parity", 1e-8),
    ]
    if used_lib:
        checks += [("6a py_vollib price", "Matches the py_vollib library price (Rs)", "err_lib_price", 1e-8),
                   ("6b py_vollib IV", "Matches the py_vollib implied volatility (vol points)", "err_lib_iv", 1e-6),
                   ("6c py_vollib delta", "Matches the py_vollib delta", "err_lib_delta", 1e-8),
                   ("6d py_vollib gamma", "Matches the py_vollib gamma", "err_lib_gamma", 1e-8),
                   ("6e py_vollib vega", "Matches the py_vollib vega", "err_lib_vega", 1e-8),
                   ("6f py_vollib theta", "Matches the py_vollib theta", "err_lib_theta", 1e-8),
                   ("6g py_vollib rho", "Matches the py_vollib rho", "err_lib_rho", 1e-8)]
    r = TH + 1
    first_check = r
    for name, what, col, tol in checks:
        put(ws, "A%d" % r, name, font=fnt(True))
        put(ws, "B%d" % r, what, align=Alignment(wrap_text=True, vertical="top"))
        put(ws, "C%d" % r, "=COUNT(%s)" % rng(col), "#,##0", fnt(color=GREEN))
        put(ws, "D%d" % r, "=IF(C%d=0,0,MAX(%s))" % (r, rng(col)), "0.0E+00", fnt(color=GREEN))
        put(ws, "E%d" % r, tol, "0.0E+00", fnt(color=BLUE), IN_FILL)
        put(ws, "F%d" % r, '=IF(C%d=0,"not run",IF(D%d<=E%d,"PASS","FAIL"))' % (r, r, r),
            font=fnt(True))
        ws.row_dimensions[r].height = 28
        r += 1
    # range check
    put(ws, "A%d" % r, "7 Greek ranges", font=fnt(True))
    put(ws, "B%d" % r, "Delta inside its limits, gamma and vega above zero (rows that broke a rule)",
        align=Alignment(wrap_text=True, vertical="top"))
    put(ws, "C%d" % r, "=COUNT(%s)" % rng("range_ok"), "#,##0", fnt(color=GREEN))
    put(ws, "D%d" % r, "=C%d-SUM(%s)" % (r, rng("range_ok")), "0", fnt(color=GREEN))
    put(ws, "E%d" % r, 0, "0", fnt(color=BLUE), IN_FILL)
    put(ws, "F%d" % r, '=IF(C%d=0,"not run",IF(D%d<=E%d,"PASS","FAIL"))' % (r, r, r), font=fnt(True))
    ws.row_dimensions[r].height = 28
    r += 1
    last_check = r - 1
    # fix the headline formula range now we know it
    ws["A13"].value = ('=IF(COUNTIF(F%d:F%d,"FAIL")=0,"Every check that was run PASSED.",'
                       '"At least one check FAILED. See the Result column.")' % (first_check, last_check))

    # Project 1 delta comparison
    r += 1
    put(ws, "A%d" % r, "Comparison with the delta stored in your Project 1 trade log (short legs, entry)",
        font=fnt(True, NAVY, 11), border=False)
    r += 1
    cmp0 = r
    dd = "Delta_Compare!$E$2:$E$%d" % d_last
    put(ws, "A%d" % r, "Legs compared", fill=GREY_FILL)
    put(ws, "B%d" % r, "=COUNT(%s)" % dd, "0", fnt(color=GREEN))
    put(ws, "A%d" % (r + 1), "Average gap (engine minus Project 1)", fill=GREY_FILL)
    put(ws, "B%d" % (r + 1), "=AVERAGE(%s)" % dd, "0.00000", fnt(color=GREEN))
    put(ws, "A%d" % (r + 2), "Largest gap, either direction", fill=GREY_FILL)
    put(ws, "B%d" % (r + 2), "=MAX(MAX(%s),-MIN(%s))" % (dd, dd), "0.00000", fnt(color=GREEN))
    put(ws, "A%d" % (r + 3), "Tolerance", fill=GREY_FILL)
    put(ws, "B%d" % (r + 3), 0.001, "0.0000", fnt(color=BLUE), IN_FILL)
    put(ws, "A%d" % (r + 4), "Result", fill=GREY_FILL)
    put(ws, "B%d" % (r + 4), '=IF(B%d=0,"not run",IF(B%d<=B%d,"PASS","FAIL"))' % (cmp0, cmp0 + 2, cmp0 + 3),
        font=fnt(True))
    put(ws, "C%d" % (r + 4), "Delta is stored with 4 decimals in the trade log, so gaps up to about 0.0001 are rounding.",
        font=fnt(italic=True, color="595959"), border=False)

    # IV table
    r += 7
    put(ws, "A%d" % r, "Implied volatility found (annual %)", font=fnt(True, NAVY, 11), border=False)
    r += 1
    for j, h in enumerate(["Moment", "Prices", "Solved", "Average IV %", "Lowest IV %", "Highest IV %"], 1):
        hdr(ws, r, j, h)
    for k, m in enumerate(["entry", "exit"], 1):
        rr = r + k
        put(ws, "A%d" % rr, m, font=fnt(True))
        put(ws, "B%d" % rr, '=COUNTIF(%s,"%s")' % (rng("moment"), m), "0", fnt(color=GREEN))
        put(ws, "C%d" % rr, '=COUNTIFS(%s,"%s",%s,"ok")' % (rng("moment"), m, rng("status")), "0", fnt(color=GREEN))
        put(ws, "D%d" % rr, '=AVERAGEIFS(%s,%s,"%s")' % (rng("iv_pct"), rng("moment"), m), "0.00", fnt(color=GREEN))
        put(ws, "E%d" % rr, '=_xlfn.MINIFS(%s,%s,"%s")' % (rng("iv_pct"), rng("moment"), m),
            "0.00", fnt(color=GREEN))
        put(ws, "F%d" % rr, '=_xlfn.MAXIFS(%s,%s,"%s")' % (rng("iv_pct"), rng("moment"), m),
            "0.00", fnt(color=GREEN))

    # Not-solved list
    r += 4
    put(ws, "A%d" % r, "Prices where IV could not be solved", font=fnt(True, NAVY, 11), border=False)
    r += 1
    for j, h in enumerate(["Reason", "Count"], 1):
        hdr(ws, r, j, h)
    for k, reason in enumerate(["below_intrinsic", "above_upper_bound", "not_bracketed", "bad_input"], 1):
        put(ws, "A%d" % (r + k), reason)
        put(ws, "B%d" % (r + k), '=COUNTIF(%s,"%s")' % (rng("status"), reason), "0", fnt(color=GREEN))
    put(ws, "C%d" % (r + 1), "Market price at or below the option's intrinsic value, so no volatility fits.",
        font=fnt(italic=True, color="595959"), border=False)

    for k, w in {"A": 36, "B": 62, "C": 13, "D": 18, "E": 13, "F": 13}.items():
        ws.column_dimensions[k].width = w

    # ---------------- Charts ----------------
    wc.sheet_view.showGridLines = False
    put(wc, "A1", "Charts - numbers come from the Results and Delta_Compare sheets",
        font=fnt(True, NAVY, 14), border=False)
    ivc, ivp, mny = len(cols) + 1, len(cols) + 2, cols.index("moneyness_pct") + 1
    sm = ScatterChart()
    sm.style = 2
    style_chart(sm, "Implied volatility smile at entry (how IV changes with strike)", 24, 9.5)
    sm.scatterStyle = "lineMarker"
    sm.series.append(scatter_series(wr, mny, ivc, e1, e2, "Calls", "1F3864"))
    sm.series.append(scatter_series(wr, mny, ivp, e1, e2, "Puts", "C00000"))
    sm.x_axis.title = "Strike vs spot (%)"
    sm.x_axis.title.overlay = False
    sm.y_axis.title = "Implied volatility (%)"
    sm.y_axis.title.overlay = False
    sm.x_axis.number_format = "0.0"
    sm.x_axis.tickLblPos = "low"
    wc.add_chart(sm, "A3")

    dc = ScatterChart()
    dc.style = 2
    style_chart(dc, "Engine delta vs Project 1 delta (points should sit on a line)", 12, 9.5)
    dc.scatterStyle = "lineMarker"
    dc.series.append(scatter_series(wd, 3, 4, 2, d_last, "Short legs at entry", "2E75B6", 5))
    dc.x_axis.title = "Project 1 delta"
    dc.x_axis.title.overlay = False
    dc.y_axis.title = "Engine delta"
    dc.y_axis.title.overlay = False
    dc.x_axis.number_format = "0.00"
    dc.y_axis.number_format = "0.00"
    dc.legend = None
    dc.x_axis.tickLblPos = "low"
    wc.add_chart(dc, "A23")

    df2 = ScatterChart()
    df2.style = 2
    style_chart(df2, "Delta gap per leg (engine minus Project 1)", 12, 9.5)
    df2.scatterStyle = "lineMarker"
    df2.series.append(scatter_series(wd, 1, 5, 2, d_last, "Gap", "548235", 4))
    df2.x_axis.title = "Trade number"
    df2.x_axis.title.overlay = False
    df2.y_axis.title = "Delta gap"
    df2.y_axis.title.overlay = False
    df2.y_axis.number_format = "0.0000"
    df2.legend = None
    df2.x_axis.tickLblPos = "low"
    wc.add_chart(df2, "I23")

    # ---------------- Notes ----------------
    wn.sheet_view.showGridLines = False
    put(wn, "A1", "Notes, definitions and limits", font=fnt(True, NAVY, 14), border=False)
    r0, r1 = rates["auction_date"].min().date(), rates["auction_date"].max().date()
    notes = [
        ("What this is",
         "A Black-Scholes pricing and Greeks calculator written from scratch with Python's math "
         "module only, plus an implied volatility solver. It was tested on every option leg of the "
         "Project 1 trade log."),
        ("Inputs per option",
         "Spot, strike, exact time to expiry, risk-free rate, dividend yield, and the real market "
         "price. Volatility is not an input. It is solved from the market price."),
        ("Implied volatility",
         "The volatility that makes the formula price equal the real market price. Newton-Raphson "
         "with a bisection safety net. If a market price is at or below intrinsic value, no "
         "volatility can match it, so IV is not solved and the row is listed in the table."),
        ("Time to expiry",
         "Exact clock time from the trade timestamp to 15:30 on expiry day, divided by 365 days. "
         "Nights and weekends are counted, because the implied volatility is solved with the same "
         "convention."),
        ("Risk-free rate",
         "RBI 91-day T-bill cut-off yield, weekly auctions from %s to %s. For each trade date the "
         "latest auction on or before that date is used. Dividend yield is 0%%." % (r0, r1)),
        ("Greek units",
         "Delta and gamma are raw. Vega is Rs per 1 volatility point. Theta is Rs per calendar day. "
         "Rho is Rs per 1% change in the interest rate."),
        ("Check 1 and 2",
         "The round trip check proves the solver works. It does not prove the formula is right, "
         "because the volatility was solved from the same formula. Checks 2 to 6 test the formula."),
        ("Check 4",
         "Greeks are recomputed by bumping the input and re-pricing, with no Greek formula involved. "
         "If the formula for a Greek had a mistake, the two answers would disagree."),
        ("Check 5",
         "Put-call parity is tested inside the engine (same strike, same volatility). It is not a "
         "test of market prices, because the four legs of one trade have different strikes."),
        ("Check 6",
         "py_vollib is an independent public library. Rows appear only if it was installed when the "
         "script ran."),
        ("Project 1 delta comparison",
         "The trade log stores the delta used to pick the short strikes. The engine's delta for the "
         "same legs, using the same market prices, is compared with it. A small gap is rounding."),
        ("Limit 1",
         "Black-Scholes assumes constant volatility and European exercise. NIFTY options are "
         "European, so this fits. A volatility smile is visible in the data, so one flat volatility "
         "does not describe all strikes."),
        ("Limit 2",
         "There is no official published Greeks value to compare against. Greeks are tested for "
         "internal consistency and against another library, not against an official answer."),
        ("Limit 3",
         "Exit prices at stop-loss or deep in the money can sit at or below intrinsic value because "
         "of bid-ask effects. Those rows are listed, not forced."),
        ("Limit 4",
         "Deep in-the-money options carry almost no volatility information (the price barely "
         "moves when volatility changes), so their IV is loosely pinned down even though the "
         "price round trip is exact. Such rows are not used to judge the smile."),
        ("Colour code",
         "Blue = typed values and tolerances. Black = calculated values. Green = formulas that read "
         "another sheet. The Results sheet holds values calculated by the script."),
    ]
    hdr(wn, 3, 1, "Topic")
    hdr(wn, 3, 2, "Explanation")
    for k, (a, b) in enumerate(notes, 4):
        put(wn, "A%d" % k, a, font=fnt(True), align=Alignment(vertical="top", wrap_text=True))
        put(wn, "B%d" % k, b, align=Alignment(vertical="top", wrap_text=True))
        wn.row_dimensions[k].height = max(30, 15 * (len(b) // 95 + 1))
    wn.column_dimensions["A"].width = 30
    wn.column_dimensions["B"].width = 105

    for sh in (ws, wc, wn):
        sh.page_setup.orientation = "landscape"
        sh.page_setup.fitToWidth = 1
        sh.page_setup.fitToHeight = 0
        sh.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    wb.calculation.fullCalcOnLoad = True
    wb.save(path)


# ======================================================================
def main():
    trade_csv, rate_csv, out_dir = TRADE_LOG_CSV, RATE_CSV, OUTPUT_DIR
    if len(sys.argv) >= 3:
        trade_csv, rate_csv = sys.argv[1], sys.argv[2]
    if len(sys.argv) >= 4:
        out_dir = sys.argv[3]

    trades = load_trades(trade_csv)
    rates = load_rates(rate_csv)
    first, last = trades["entry_date"].min(), trades["exit_date"].max()
    if pd.Timestamp(first) < rates["auction_date"].min():
        sys.exit("Rate file starts after the first trade date.")

    df, used_lib = build_rows(trades, rates)
    os.makedirs(out_dir, exist_ok=True)
    csv_path = os.path.join(out_dir, RESULTS_CSV_NAME)
    xlsx_path = os.path.join(out_dir, OUTPUT_XLSX_NAME)
    df.to_csv(csv_path, index=False, date_format="%Y-%m-%d %H:%M")
    build_excel(df, xlsx_path, used_lib, rates)

    ok = df[df["status"] == "ok"]
    print("Trades read            :", len(trades))
    print("Option prices tested   :", len(df))
    print("IV solved              :", len(ok))
    print("IV not solvable        :", (df['status'] != 'ok').sum(),
          dict(df.loc[df['status'] != 'ok', 'status'].value_counts()))
    print("py_vollib cross-check  :", "run" if used_lib else "NOT run (library not installed)")
    print()
    print("%-28s %14s" % ("Largest difference", "value"))
    for c in ["err_roundtrip", "err_scipy_iv", "err_scipy_price", "err_fd_delta", "err_fd_gamma",
              "err_fd_vega", "err_fd_theta", "err_fd_rho", "err_parity", "err_lib_price",
              "err_lib_iv", "err_lib_delta", "err_lib_gamma", "err_lib_vega", "err_lib_theta",
              "err_lib_rho"]:
        if df[c].notna().any():
            print("%-28s %14.3e" % (c, df[c].max()))
    g = df["err_vs_p1_delta"].dropna()
    if len(g):
        print()
        print("Delta vs Project 1 file: %d legs, average gap %.5f, largest gap %.5f"
              % (len(g), g.mean(), g.abs().max()))
    print()
    print("Saved:", csv_path)
    print("Saved:", xlsx_path)
    print("Open the Excel file in Excel (not a preview window), then press Ctrl+S once.")


if __name__ == "__main__":
    main()