"""
ironcondor_backtest_nifty.py     (Project 1 - NIFTY weekly Iron Condor backtest)   version 2

WHAT THIS SCRIPT DOES, IN PLAIN ENGLISH
---------------------------------------
For every weekly NIFTY expiry in the entry Greeks file, it:

  1. ENTERS one Iron Condor (1 lot) on the entry day, at the entry snapshot
     time already fixed in the Greeks file (15:30, or the latest minute at or
     before 15:29).
        - Sell the CALL whose delta is closest to +0.20 (must be above spot).
        - Sell the PUT  whose delta is closest to -0.20 (must be below spot).
        - Buy a CALL 100 points above the short call  (protection wing).
        - Buy a PUT  100 points below the short put   (protection wing).
     Entry prices are the option_close values already stored in the Greeks
     file (the last price each strike traded at or before the snapshot).

  2. WATCHES the position minute by minute using the option files, until the
     FIRST of these three exits happens:
        a) PROFIT TARGET : cost to close the whole position <= 50% of the
                           credit received  (we keep at least half the credit).
        b) STOP LOSS     : loss reaches 1x the credit received, which means the
                           cost to close is >= 2x the credit received.
        c) TIME EXIT     : 15:15 on expiry day, if neither a) nor b) happened.
     Decisions use the CLOSE price of each minute. The exit price of each of
     the 4 legs is the last price it traded at or before that minute.

  3. COSTS: brokerage, STT, exchange charges, IPFT, SEBI charges, GST and
     stamp duty are calculated for all 8 orders (4 at entry, 4 at exit), using
     the rates that were valid on each order date. Each one has its own column.
     Optional slippage (default 0) has its own column too.

  4. MARGIN: the worst possible loss of the trade PLUS exposure margin of 2% of
     the contract value of each of the two short legs. This is how a broker
     blocks margin for a hedged position (see "Margin" below).

  5. Writes ONE trade log CSV (one row per trade), ONE skipped-trades log and a
     small run-settings file listing every setting used.

The script only READS your files. It never changes the Greeks file, the
option files, the spot file or the expiry calendar.

RULES FROM OUR EARLIER DECISIONS (all kept)
-------------------------------------------
- Next-week expiry; entry on the first trading day after the previous expiry
  (already worked out in the Greeks file from the expiry calendar).
- 0.20 delta short strikes, 100-point wings, 1 lot per trade.
- ONE snapshot time and ONE spot value per entry day (Greeks file version 3).
  The script stops with a clear message if it is given an older Greeks file.
- Lot size follows the expiry-date table (50 / 25 / 75 / 65), with the
  30-Jan-2025 monthly exception (25).
- Only regular sessions are watched: Monday to Friday, 09:15 to 15:30.
  Weekend special sessions and Muhurat sessions are ignored.
- A trade whose life (entry day to expiry day) touches a known bad-data day is
  SKIPPED and recorded, not guessed. Today that is only 26-Sep-2025 (option
  files have no rows from 15:01 to 15:29). 10-Oct-2025 was re-checked directly
  on 30-Nov-2026 (spot file and option files) and is complete, so it is traded.
  Expiries skipped by the Greeks script (for example the 20-Oct-2025 expiry,
  whose option file is missing) never reach this script; they are copied into
  the skipped log so every missing expiry is recorded in one place.

COSTS (Zerodha, NSE index options)
----------------------------------
Brokerage is Rs 100 per executed order (Zerodha NRI rate; resident clients pay
Rs 20). STT on option SALES is charged on the premium; its rate was 0.0625%,
then 0.10% from 1-Oct-2024, then 0.15% from 1-Apr-2026. The higher "exercise"
STT is charged on the intrinsic value of an option that is bought and
exercised. This strategy always closes by 15:15 on expiry day, so exercise STT
never applies. Exchange charges and IPFT also changed on certain dates; the
schedules are in the CONFIG section.

MARGIN
------
margin = (wing width - credit per share) x quantity            [worst possible loss, as agreed]
       + 2% x spot at entry x quantity x 2 short legs            [exposure margin]
Brokers add exposure margin (ELM) on every short index option, hedged or not.
Zerodha's own worked examples show it: e.g. a one-lot Nifty 9600/9700 call
spread had SPAN 7,437 plus exposure 14,370. Because of that, real margin for a
hedged iron condor is many times the worst-case loss. This is an approximation:
the exchange SPAN figure changes daily, and extra margin applies on expiry day.
To check it, put one sample trade into the Zerodha margin calculator and compare.
To go back to the old simple rule, set EXPOSURE_MARGIN_RATE = 0 and
MARGIN_MULTIPLIER = 1.5.

THINGS THIS SCRIPT DECIDES THAT WE DID NOT FIX EARLIER (please review)
-----------------------------------------------------------------------
A. The two SHORT strikes must have a price no older than 5 minutes at the
   snapshot (MAX_SHORT_LEG_AGE_MIN). On your real data the strike nearest to
   0.20 delta was within 5 minutes on all 154 entry days, so this changes
   nothing today; it only protects against a stale print picking the strike.
   The run summary prints how many trades this filter actually changed.
B. The short strike's delta must be within 0.05 of 0.20 (MAX_DELTA_GAP).
   Otherwise the trade is skipped, because strikes are missing nearby.
C. The WING prices are not filtered by age (wings trade rarely). A leg price
   older than 15 minutes at entry or exit is only FLAGGED in data_flags.
D. A trade is skipped if a wing is not cheaper than its short strike, or the
   credit is not between 0 and the wing width. Those can only come from bad
   prints.
E. Prices of 0 or below are ignored while watching the trade.
F. SLIPPAGE (new, default 0): SLIPPAGE_POINTS_PER_ORDER moves every fill against
   you (sells fill lower, buys fill higher). Exit DECISIONS still use market
   prices. gross_pnl stays at market prices; slippage_cost is shown separately.
   With 0, every fill is at the minute close. Please run once with 0.5 and 1.0 to
   see how sensitive the result is.
G. STOP LOSS CAN BE UNREACHABLE (new flag): the agreed rule is "loss = credit".
   A 100-point spread can never be worth more than 100, so when the credit is
   50 points or more, the stop level (2 x credit) is above 100 and can never be
   hit. Those trades are flagged STOP_LOSS_UNREACHABLE.
H. DATA GAPS (new flags): if all four legs have no price for a long stretch it
   may be missing data, not a quiet market. The script checks every option row
   of the expiry file (any strike) during the life of the trade and flags
   OPTION_DATA_GAP(day, from-to) for 15 or more minutes with no row at all, and
   NO_ROWS_ON_TRADING_DAY for a whole trading day with no rows (holidays from
   the expiry calendar are not flagged). These are flags only; the trade still runs.
I. EXIT_DEBIT_ABOVE_WING_WIDTH (new flag): the cost to close cannot really exceed
   the wing width. If it does, one leg's last price is old (stale).
J. No intraday high/low is used. A stop level touched and reversed inside one
   minute is not seen. Fills are at the minute close.

HOW TO RUN
----------
Put this file in C:\\Z Files\\Sample_Trading, activate your environment and run it.
It needs pandas, numpy and openpyxl (openpyxl is only for the holiday list).
To try different settings without overwriting results, change RUN_LABEL, for
example "_brokerage20", "_slip0.5" or "_old_margin".

OUTPUT FILES (in OUTPUT_FOLDER)
-------------------------------
ironcondor_trade_log_2023-06-01_2026-05-19<label>.csv        one row per trade
ironcondor_skipped_trades_log_2023-06-01_2026-05-19<label>.csv   every skipped trade
ironcondor_run_settings<label>.csv                           every setting used
"""

import os
import sys

import numpy as np
import pandas as pd

SCRIPT_VERSION = "2"

# ============================================================
# CONFIG - change these paths if your folders are different
# ============================================================

GREEKS_FILE_PATH = r"C:\Z Files\backtest_ready_files\nifty_entry_greeks_calculated_2023-06-01_2026-05-19\nifty_entry_greeks_2023-06-01_2026-05-19.csv"
# Skipped log written by the Greeks script (used only to copy expiry-level
# skips into our skipped log). Optional: nothing breaks if it is missing.
GREEKS_SKIPPED_LOG_PATH = r"C:\Z Files\backtest_ready_files\nifty_entry_greeks_calculated_2023-06-01_2026-05-19\nifty_entry_greeks_skipped_log_2023-06-01_2026-05-19.csv"

OPTIONS_FOLDER = r"C:\Z Files\backtest_ready_files\nifty_options_minutedatas_2023-06-01_2026-05-19"
OPTION_FILENAME_PATTERN = "nifty_options_clean_{expiry}.csv"   # {expiry} = YYYY-MM-DD

# Spot file is used ONLY to show the spot price at exit in the trade log.
SPOT_FILE_PATH = r"C:\Z Files\backtest_ready_files\nifty_spot_minutedatas_2023-06-01_2026-05-19\nifty_spot_backtest_r2_2023-06-01_2026-05-19.csv"

# Expiry calendar workbook: used ONLY for the list of trading holidays, so that a
# holiday is not reported as a missing-data day. Optional.
EXPIRY_CALENDAR_PATH = r"C:\Z Files\backtest_ready_files\nse_bse_expiry_calendar_2021-2026\NSE_BSE_FO_Expiry_Calendar_2021_2026_v5_FINAL.xlsx"
HOLIDAY_SHEET = "Trading Holidays"

OUTPUT_FOLDER = r"C:\Z Files\backtest_ready_files\project1_ironcondor_backtest_output_file"
TRADE_LOG_FILE_NAME = "ironcondor_trade_log_2023-06-01_2026-05-19.csv"
SKIPPED_LOG_FILE_NAME = "ironcondor_skipped_trades_log_2023-06-01_2026-05-19.csv"
RUN_SETTINGS_FILE_NAME = "ironcondor_run_settings.csv"
# Added just before ".csv" in all three output file names. Use it to keep the
# results of different settings side by side. Leave "" for the normal run.
RUN_LABEL = ""

# ---------------- strategy rules ----------------
TARGET_SHORT_DELTA = 0.20          # absolute delta of both short strikes
MAX_DELTA_GAP = 0.05               # skip the trade if nearest delta is further than this
WING_WIDTH_POINTS = 100            # protection legs are this far beyond the short strikes
LOTS_PER_TRADE = 1

MAX_SHORT_LEG_AGE_MIN = 5          # short-leg price at entry may be at most this old
STALE_FLAG_MIN = 15                # any leg price older than this is flagged in data_flags
GAP_FLAG_MINUTES = 15              # this many minutes with no row at all is flagged as a data gap

PROFIT_TARGET_FRACTION = 0.50      # close when cost to close <= (1 - this) x credit
STOP_LOSS_MULTIPLE_OF_CREDIT = 1.0 # close when loss >= this x credit (cost to close >= 2x credit)
TIME_EXIT_CLOCK = "15:15"          # expiry-day exit time if no earlier exit happened

# Only these session hours are watched (Monday to Friday).
SESSION_OPEN_MIN = 9 * 60 + 15
SESSION_CLOSE_MIN = 15 * 60 + 30

# Days that make a trade unreliable. Any trade whose life (entry day to
# expiry day, both included) contains one of these dates is skipped.
EXCLUDED_DATES = {
    "2025-09-26": "option files have no rows from 15:01 to 15:29 on this day (re-checked with "
                 "check_option_gap_days.py: confirmed still missing); trade skipped",
}
# 2025-10-10 was excluded in an earlier version of this script. Both the spot
# file and the option files were re-checked directly (check_spot_gap_days.py
# and check_option_gap_days.py) and found complete for this day, so it is traded.

# Dates whose rows are ignored while watching (special sessions on a weekday
# afternoon). Weekend sessions and evening Muhurat sessions are already
# removed by the weekday and session-hours rule.
IGNORE_ROWS_ON_DATES = {
    "2025-10-21": "Muhurat special session",
}

# ---------------- cost model (see the schedules below) ----------------
BROKERAGE_PER_ORDER = 100.0        # Rs per executed order. Zerodha NRI account: 100. Resident: 20.
SLIPPAGE_POINTS_PER_ORDER = 0.0    # points per order against you (sell lower, buy higher). 0 = none.
SEBI_RATE = 10.0 / 1e7             # Rs 10 per crore of premium value, each side
STAMP_DUTY_BUY_RATE = 0.003 / 100  # 0.003% on the BUY side premium value
GST_RATE = 0.18                    # on brokerage + SEBI + exchange charges + IPFT

# Each schedule is a list of (date the rate starts, rate as a fraction).
# The rate used for an order is the last one whose start date is on or before
# the date of that order.
STT_SELL_RATE_SCHEDULE = [          # STT on option SALES, on premium
    ("2023-04-01", 0.0625 / 100),
    ("2024-10-01", 0.10 / 100),
    ("2026-04-01", 0.15 / 100),
]
EXCHANGE_TXN_RATE_SCHEDULE = [      # NSE index options, on premium, each side
    ("2023-04-01", 0.05 / 100),
    ("2024-04-01", 0.0495 / 100),
    ("2024-10-01", 0.03503 / 100),
    ("2026-03-01", 0.03553 / 100),
]
IPFT_RATE_SCHEDULE = [              # NSE investor protection fund, on premium, each side
    ("2023-04-01", 50.0 / 1e7),
    ("2026-03-01", 0.0),
]

# ---------------- margin ----------------
# margin = [ (wing width - credit per share) x quantity
#            + EXPOSURE_MARGIN_RATE x spot at entry x quantity x 2 short legs ] x MARGIN_MULTIPLIER
EXPOSURE_MARGIN_RATE = 0.02        # exposure margin (ELM) on index options, per short leg
MARGIN_MULTIPLIER = 1.0            # extra safety factor on the total

LEG_NAMES = ["short_call", "short_put", "long_call", "long_put"]
# +1 for legs we sold (we buy them back to close), -1 for legs we bought.
LEG_DEBIT_SIGN = {"short_call": 1.0, "short_put": 1.0, "long_call": -1.0, "long_put": -1.0}

EPS = 1e-9

SETTINGS_TO_RECORD = [
    "SCRIPT_VERSION", "TARGET_SHORT_DELTA", "MAX_DELTA_GAP", "WING_WIDTH_POINTS", "LOTS_PER_TRADE",
    "MAX_SHORT_LEG_AGE_MIN", "STALE_FLAG_MIN", "GAP_FLAG_MINUTES", "PROFIT_TARGET_FRACTION",
    "STOP_LOSS_MULTIPLE_OF_CREDIT", "TIME_EXIT_CLOCK", "BROKERAGE_PER_ORDER", "SLIPPAGE_POINTS_PER_ORDER",
    "SEBI_RATE", "STAMP_DUTY_BUY_RATE", "GST_RATE", "STT_SELL_RATE_SCHEDULE", "EXCHANGE_TXN_RATE_SCHEDULE",
    "IPFT_RATE_SCHEDULE", "EXPOSURE_MARGIN_RATE", "MARGIN_MULTIPLIER", "EXCLUDED_DATES", "IGNORE_ROWS_ON_DATES",
]


# ============================================================
# SMALL HELPERS
# ============================================================

def parse_datetime_column(series, label):
    """Read a date or timestamp column in either style used in our files:
    2023-06-01 09:15:00 (year first)   or   01-06-2023 09:15 (day first)."""
    sample = str(series.dropna().iloc[0]).strip()
    if len(sample) >= 4 and sample[:4].isdigit():
        return pd.to_datetime(series, format="ISO8601")
    for fmt in ("%d-%m-%Y %H:%M", "%d-%m-%Y %H:%M:%S", "%d-%m-%Y"):
        try:
            return pd.to_datetime(series, format=fmt)
        except ValueError:
            continue
    raise ValueError(f"Column {label}: cannot read date style of '{sample}'")


def parse_hhmm(value, label):
    """'15:29' or '15:29:00' -> (15, 29)."""
    parts = str(value).strip().split(":")
    try:
        return int(parts[0]), int(parts[1])
    except (ValueError, IndexError):
        raise ValueError(f"Column {label}: cannot read the time '{value}' (expected HH:MM)")


def with_label(file_name):
    """Insert RUN_LABEL just before the .csv of an output file name."""
    base, ext = os.path.splitext(file_name)
    return f"{base}{RUN_LABEL}{ext}"


def lot_size_for_expiry(expiry):
    """NIFTY lot size by EXPIRY date (our resolved table).
    Weekly expiries between 30-Jan-2025 and 27-Feb-2025 are not listed in the
    table; they sit between two 75-lot stretches, so 75 is used."""
    d = pd.Timestamp(expiry).normalize()
    if d == pd.Timestamp("2025-01-30"):      # monthly exception
        return 25
    if d <= pd.Timestamp("2024-04-25"):
        return 50
    if d <= pd.Timestamp("2024-12-26"):
        return 25
    if d <= pd.Timestamp("2025-12-30"):
        return 75
    return 65


def schedule_rate(schedule, on_date):
    """Rate from a (start date, rate) schedule for the given date."""
    d = pd.Timestamp(on_date).normalize()
    rate = None
    for start, r in schedule:
        if d >= pd.Timestamp(start):
            rate = r
    if rate is None:
        raise ValueError(f"No rate defined for {d.date()} (earliest start is {schedule[0][0]})")
    return rate


# ============================================================
# FILLS, COSTS AND MARGIN
# ============================================================

def fill_prices(market_entry, market_exit):
    """Prices you actually trade at, after slippage. Sells fill lower, buys fill
    higher. A sell price cannot go below zero."""
    s = SLIPPAGE_POINTS_PER_ORDER
    entry = {"short_call": max(0.0, market_entry["short_call"] - s),
             "short_put": max(0.0, market_entry["short_put"] - s),
             "long_call": market_entry["long_call"] + s,
             "long_put": market_entry["long_put"] + s}
    exit_ = {"short_call": market_exit["short_call"] + s,
             "short_put": market_exit["short_put"] + s,
             "long_call": max(0.0, market_exit["long_call"] - s),
             "long_put": max(0.0, market_exit["long_put"] - s)}
    return entry, exit_


def slippage_cost_points(market_entry, market_exit, fill_entry, fill_exit):
    """Total slippage over the 8 orders, in points per share (zero when slippage is zero)."""
    entry = ((market_entry["short_call"] - fill_entry["short_call"]) + (market_entry["short_put"] - fill_entry["short_put"])
             + (fill_entry["long_call"] - market_entry["long_call"]) + (fill_entry["long_put"] - market_entry["long_put"]))
    exit_ = ((fill_exit["short_call"] - market_exit["short_call"]) + (fill_exit["short_put"] - market_exit["short_put"])
             + (market_exit["long_call"] - fill_exit["long_call"]) + (market_exit["long_put"] - fill_exit["long_put"]))
    return entry + exit_


def calculate_trade_costs(entry_date, exit_date, quantity, entry_prices, exit_prices):
    """All charges for the 8 orders of one Iron Condor, in rupees.

    Entry orders (on entry_date): SELL short call, SELL short put,
                                  BUY long call,   BUY long put.
    Exit orders  (on exit_date) : BUY short call,  BUY short put,
                                  SELL long call,  SELL long put.
    Prices are per share (premium points). Turnover of an order is
    price x quantity. Returns a dict of components and the total."""
    orders = [
        (entry_date, "SELL", entry_prices["short_call"]),
        (entry_date, "SELL", entry_prices["short_put"]),
        (entry_date, "BUY", entry_prices["long_call"]),
        (entry_date, "BUY", entry_prices["long_put"]),
        (exit_date, "BUY", exit_prices["short_call"]),
        (exit_date, "BUY", exit_prices["short_put"]),
        (exit_date, "SELL", exit_prices["long_call"]),
        (exit_date, "SELL", exit_prices["long_put"]),
    ]
    brokerage = stt = txn = ipft = sebi = stamp = 0.0
    for order_date, side, price in orders:
        turnover = price * quantity
        brokerage += BROKERAGE_PER_ORDER
        txn += turnover * schedule_rate(EXCHANGE_TXN_RATE_SCHEDULE, order_date)
        ipft += turnover * schedule_rate(IPFT_RATE_SCHEDULE, order_date)
        sebi += turnover * SEBI_RATE
        if side == "SELL":
            stt += turnover * schedule_rate(STT_SELL_RATE_SCHEDULE, order_date)
        else:
            stamp += turnover * STAMP_DUTY_BUY_RATE
    gst = GST_RATE * (brokerage + txn + ipft + sebi)

    parts = {
        "brokerage": round(brokerage, 2),
        "stt": round(stt, 2),
        "exchange_charges": round(txn, 2),
        "ipft_charges": round(ipft, 2),
        "sebi_charges": round(sebi, 2),
        "gst": round(gst, 2),
        "stamp_duty": round(stamp, 2),
    }
    parts["total"] = round(sum(parts.values()), 2)   # columns add up exactly
    return parts


def calculate_margin(credit_points, spot, quantity):
    """Margin blocked for the Iron Condor, in rupees: worst possible loss plus
    exposure margin on the two short legs, times MARGIN_MULTIPLIER."""
    max_loss_part = (WING_WIDTH_POINTS - credit_points) * quantity
    exposure_part = EXPOSURE_MARGIN_RATE * spot * quantity * 2
    return {
        "max_loss_part": round(max_loss_part * MARGIN_MULTIPLIER, 2),
        "exposure_part": round(exposure_part * MARGIN_MULTIPLIER, 2),
        "total": round((max_loss_part + exposure_part) * MARGIN_MULTIPLIER, 2),
    }


# ============================================================
# LOADING
# ============================================================

def load_greeks(path):
    """Read the entry Greeks file and check it is the version-3 layout."""
    if not os.path.exists(path):
        sys.exit(f"STOP: Greeks file not found:\n  {path}")
    df = pd.read_csv(path, dtype={"entry_date": str, "time_used": str, "option_time": str,
                                  "expiry_date": str, "option_type": str})
    needed = ["entry_date", "time_used", "option_time", "option_age_min", "expiry_date", "strike",
              "option_type", "spot_price", "option_close", "delta"]
    missing = [c for c in needed if c not in df.columns]
    if missing:
        sys.exit("STOP: the Greeks file does not have these columns: " + ", ".join(missing) +
                 "\n  It must be the version-3 file made by calculate_entry_greeks.py "
                 "(with option_time and option_age_min).")
    df["entry_dt"] = parse_datetime_column(df["entry_date"], "entry_date").dt.normalize()
    df["expiry_dt"] = parse_datetime_column(df["expiry_date"], "expiry_date").dt.normalize()
    df["option_type"] = df["option_type"].str.strip().str.upper()
    for c in ["strike", "spot_price", "option_close", "delta", "option_age_min"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def load_spot(path):
    """Spot closes by minute, only to show spot at exit. Returns None if unavailable."""
    if not os.path.exists(path):
        print(f"NOTE: spot file not found, spot_at_exit will be blank:\n  {path}")
        return None
    df = pd.read_csv(path, usecols=["timestamp_ist", "close"], dtype={"timestamp_ist": str})
    df["ts"] = parse_datetime_column(df["timestamp_ist"], "timestamp_ist")
    df = df.dropna(subset=["close"]).sort_values("ts").drop_duplicates("ts", keep="last")
    return pd.Series(df["close"].values, index=pd.DatetimeIndex(df["ts"]))


def load_trading_holidays(path, sheet_name):
    """Set of trading-holiday dates from the calendar workbook. Returns an empty
    set (with a note) if the workbook cannot be read."""
    if not path or not os.path.exists(path):
        print("NOTE: expiry calendar not found, so trading holidays are unknown. Holidays inside a "
              "trade may then be flagged as NO_ROWS_ON_TRADING_DAY.")
        return set()
    try:
        df = pd.read_excel(path, sheet_name=sheet_name, header=1)
        return set(pd.to_datetime(df["Date"]).dropna().dt.normalize().tolist())
    except Exception as e:
        print(f"NOTE: could not read the holiday sheet ({e}). Holidays inside a trade may be "
              f"flagged as NO_ROWS_ON_TRADING_DAY.")
        return set()


def spot_at_or_before(spot_series, ts):
    """Latest spot close at or before ts, on the SAME trading day only."""
    if spot_series is None:
        return float("nan")
    pos = spot_series.index.searchsorted(ts, side="right") - 1
    if pos < 0:
        return float("nan")
    found_ts = spot_series.index[pos]
    if found_ts.normalize() != pd.Timestamp(ts).normalize():
        return float("nan")
    return float(spot_series.iloc[pos])


def load_leg_bars(option_path, legs, entry_ts, expiry_dt):
    """Close prices of the 4 legs after the entry moment, up to 15:15 on expiry day.

    legs: dict leg_name -> (strike, option_type).
    Returns (bars, n_ignored_bad_prices, file_minutes):
      bars         leg_name -> Series (index = minute timestamp, value = close)
      file_minutes set of every minute that has at least one row for ANY strike
                   in the file, between the entry day and expiry (used only to
                   spot missing-data stretches).
    Only Monday-Friday regular session minutes are kept."""
    df = pd.read_csv(option_path, usecols=["timestamp_ist", "strike", "option_type", "close"],
                     dtype={"timestamp_ist": str, "option_type": str})
    df["option_type"] = df["option_type"].str.strip().str.upper()

    time_exit_h, time_exit_m = parse_hhmm(TIME_EXIT_CLOCK, "TIME_EXIT_CLOCK")
    time_exit_min = time_exit_h * 60 + time_exit_m
    ignore_days = list(IGNORE_ROWS_ON_DATES)
    entry_dt = pd.Timestamp(entry_ts).normalize()

    # every minute that has any row at all (parse only the distinct timestamps)
    all_ts = pd.DatetimeIndex(parse_datetime_column(pd.Series(df["timestamp_ist"].unique()), "timestamp_ist")).floor("min")
    all_day = all_ts.normalize()
    all_min = all_ts.hour * 60 + all_ts.minute
    keep_all = ((all_day >= entry_dt) & (all_day <= expiry_dt) & (all_ts.weekday < 5)
                & (all_min >= SESSION_OPEN_MIN) & (all_min <= SESSION_CLOSE_MIN)
                & ~all_ts.strftime("%Y-%m-%d").isin(ignore_days)
                & ~((all_day == expiry_dt) & (all_min > time_exit_min)))
    file_minutes = set(all_ts[keep_all])

    bars = {}
    n_bad = 0
    for name, (strike, opt_type) in legs.items():
        sub = df[(df["option_type"] == opt_type) & ((df["strike"] - strike).abs() < 0.01)]
        if sub.empty:
            bars[name] = pd.Series([], dtype=float, index=pd.DatetimeIndex([]))
            continue
        ts = parse_datetime_column(sub["timestamp_ist"], "timestamp_ist")
        s = pd.DataFrame({"ts": ts.values, "close": pd.to_numeric(sub["close"], errors="coerce").values})
        s["ts"] = pd.to_datetime(s["ts"])

        day = s["ts"].dt.normalize()
        minute_of_day = s["ts"].dt.hour * 60 + s["ts"].dt.minute
        keep = (s["ts"] > entry_ts) & (day <= expiry_dt)
        keep &= s["ts"].dt.weekday < 5
        keep &= (minute_of_day >= SESSION_OPEN_MIN) & (minute_of_day <= SESSION_CLOSE_MIN)
        keep &= ~(day.dt.strftime("%Y-%m-%d").isin(ignore_days))
        keep &= ~((day == expiry_dt) & (minute_of_day > time_exit_min))
        s = s[keep]

        bad = s["close"].isna() | (s["close"] <= 0)
        n_bad += int(bad.sum())
        s = s[~bad].sort_values("ts").drop_duplicates("ts", keep="last")
        bars[name] = pd.Series(s["close"].values, index=pd.DatetimeIndex(s["ts"]))
    return bars, n_bad, file_minutes


# ============================================================
# STRIKE SELECTION
# ============================================================

def pick_short_strike(rows, option_type, spot, require_fresh):
    """Row of the strike whose |delta| is closest to the target.
    Call must be above spot, put below spot, delta solved, price positive.
    Ties go to the strike further from spot (the safer one)."""
    r = rows[(rows["option_type"] == option_type) & rows["delta"].notna() & (rows["option_close"] > 0)]
    r = r[r["strike"] > spot] if option_type == "CE" else r[r["strike"] < spot]
    if require_fresh:
        r = r[r["option_age_min"] <= MAX_SHORT_LEG_AGE_MIN]
    if r.empty:
        return None
    r = r.assign(_gap=(r["delta"].abs() - TARGET_SHORT_DELTA).abs().round(6),
                 _dist=(r["strike"] - spot).abs())
    r = r.sort_values(["_gap", "_dist"], ascending=[True, False])
    return r.iloc[0]


def find_leg_row(rows, option_type, strike):
    r = rows[(rows["option_type"] == option_type) & ((rows["strike"] - strike).abs() < 0.01)]
    return None if r.empty else r.iloc[0]


# ============================================================
# TRADE SIMULATION
# ============================================================

def simulate_exit(bars, entry_px, entry_last_print, entry_ts, expiry_dt, credit):
    """Walk through the minutes after entry and find the first exit.

    At every minute where any of the 4 legs printed a price, each leg's value
    is its latest price so far (starting from its entry price). The cost to
    close is: short call + short put - long call - long put.
    Returns (result_dict, None) or (None, reason_text)."""
    all_ts = sorted(set().union(*[set(s.index) for s in bars.values()]))
    if not all_ts:
        return None, "no option rows after entry for the four legs"
    idx = pd.DatetimeIndex(all_ts)

    values = {}
    last_seen = {}
    for name in LEG_NAMES:
        aligned = bars[name].reindex(idx)
        printed = aligned.notna().values
        values[name] = aligned.ffill().fillna(entry_px[name]).values
        seen = pd.Series(np.where(printed, idx.values, np.datetime64("NaT")), index=idx)
        last_seen[name] = seen.ffill().fillna(pd.Timestamp(entry_last_print[name]))

    debit = sum(LEG_DEBIT_SIGN[n] * values[n] for n in LEG_NAMES)
    target_level = credit * (1.0 - PROFIT_TARGET_FRACTION)
    stop_level = credit * (1.0 + STOP_LOSS_MULTIPLE_OF_CREDIT)
    target_hit = debit <= target_level + EPS
    stop_hit = debit >= stop_level - EPS
    hits = np.where(target_hit | stop_hit)[0]

    time_exit_h, time_exit_m = parse_hhmm(TIME_EXIT_CLOCK, "TIME_EXIT_CLOCK")
    if len(hits) > 0:
        i = int(hits[0])
        reason = "profit_target" if target_hit[i] else "stop_loss"
        exit_ts = idx[i]
    else:
        i = len(idx) - 1
        reason = "time_exit"
        if idx[i].normalize() != expiry_dt:
            return None, "no option rows on expiry day up to the time exit, so the trade cannot be closed properly"
        exit_ts = expiry_dt + pd.Timedelta(hours=time_exit_h, minutes=time_exit_m)

    exit_px = {n: float(values[n][i]) for n in LEG_NAMES}
    exit_age = {n: round((exit_ts - last_seen[n].iloc[i]).total_seconds() / 60.0, 1) for n in LEG_NAMES}
    pnl_path = np.concatenate([[0.0], credit - debit[: i + 1]])   # 0 = the entry moment
    return {
        "reason": reason, "exit_ts": exit_ts, "exit_px": exit_px, "exit_age": exit_age,
        "debit": float(debit[i]), "best_pts": float(pnl_path.max()), "worst_pts": float(pnl_path.min()),
        "n_bars": i + 1,
    }, None


def detect_option_gaps(file_minutes, entry_ts, exit_ts, holidays):
    """Flags for stretches of the trade's life where the option file has no row
    at all (any strike). file_minutes = set of minutes that have a row."""
    flags = []
    entry_day = entry_ts.normalize()
    exit_day = exit_ts.normalize()
    for d in pd.bdate_range(entry_day, exit_day):
        if d in holidays or d.strftime("%Y-%m-%d") in IGNORE_ROWS_ON_DATES:
            continue
        start = d + pd.Timedelta(minutes=SESSION_OPEN_MIN)
        end = d + pd.Timedelta(minutes=SESSION_CLOSE_MIN)
        if d == entry_day:
            start = max(start, entry_ts + pd.Timedelta(minutes=1))
        if d == exit_day:
            end = min(end, exit_ts)
        if end < start:
            continue
        expected = pd.date_range(start, end, freq="min")
        if len(expected) < GAP_FLAG_MINUTES:
            continue
        present = [m in file_minutes for m in expected]
        if not any(present):
            flags.append(f"NO_ROWS_ON_TRADING_DAY({d.date()})")
            continue
        run_start = None
        run_end = None
        run_len = 0
        for m, ok in zip(list(expected) + [None], present + [True]):
            if not ok:
                if run_start is None:
                    run_start = m
                    run_len = 0
                run_end = m
                run_len += 1
            elif run_start is not None:
                if run_len >= GAP_FLAG_MINUTES:
                    flags.append(f"OPTION_DATA_GAP({d.date()} {run_start:%H:%M}-{run_end:%H:%M}, {run_len}min)")
                run_start = None
    return flags


# ============================================================
# MAIN
# ============================================================

TRADE_COLUMNS = [
    "trade_no", "entry_date", "entry_time", "entry_is_fallback", "expiry_date",
    "exit_date", "exit_time", "exit_reason", "days_held", "lot_size", "lots", "quantity",
    "spot_at_entry", "spot_at_exit",
    "short_call_strike", "short_put_strike", "long_call_strike", "long_put_strike",
    "short_call_distance_pts", "short_put_distance_pts", "short_call_delta", "short_put_delta",
    "short_call_entry_px", "short_put_entry_px", "long_call_entry_px", "long_put_entry_px",
    "short_call_exit_px", "short_put_exit_px", "long_call_exit_px", "long_put_exit_px",
    "entry_credit_pts", "exit_debit_pts", "pnl_pts_before_costs",
    "gross_pnl", "slippage_cost", "brokerage", "stt", "exchange_charges", "ipft_charges", "sebi_charges", "gst",
    "stamp_duty", "transaction_cost", "net_pnl",
    "margin_max_loss_part", "margin_exposure_part", "margin_used", "return_on_margin_pct",
    "cumulative_net_pnl", "best_pnl_during_trade", "worst_pnl_during_trade",
    "bars_watched", "max_entry_leg_age_min", "max_exit_leg_age_min", "data_flags",
]


def write_run_settings(path):
    rows = [{"setting": name, "value": str(globals()[name])} for name in SETTINGS_TO_RECORD]
    rows.append({"setting": "RUN_LABEL", "value": RUN_LABEL})
    pd.DataFrame(rows).to_csv(path, index=False)


def main():
    os.makedirs(OUTPUT_FOLDER, exist_ok=True)
    trade_path = os.path.join(OUTPUT_FOLDER, with_label(TRADE_LOG_FILE_NAME))
    skipped_path = os.path.join(OUTPUT_FOLDER, with_label(SKIPPED_LOG_FILE_NAME))
    settings_path = os.path.join(OUTPUT_FOLDER, with_label(RUN_SETTINGS_FILE_NAME))

    print("Loading entry Greeks file...")
    greeks = load_greeks(GREEKS_FILE_PATH)
    groups = sorted(greeks.groupby(["entry_dt", "expiry_dt"]).groups.keys())
    print(f"{len(greeks)} rows, {len(groups)} entry days (one per expiry).")

    print("Loading spot file (only for spot at exit)...")
    spot_series = load_spot(SPOT_FILE_PATH)
    holidays = load_trading_holidays(EXPIRY_CALENDAR_PATH, HOLIDAY_SHEET)
    print(f"Settings: brokerage Rs {BROKERAGE_PER_ORDER:g} per order, slippage {SLIPPAGE_POINTS_PER_ORDER:g} point(s) per order, "
          f"exposure margin {EXPOSURE_MARGIN_RATE * 100:g}% per short leg, margin multiplier {MARGIN_MULTIPLIER:g}.")

    excluded_ts = {pd.Timestamp(k): v for k, v in EXCLUDED_DATES.items()}

    trades = []
    skipped = []
    n_age_filter_changed = 0

    def skip(entry_dt, expiry_dt, reason):
        skipped.append({"entry_date": entry_dt.strftime("%Y-%m-%d"),
                        "expiry_date": expiry_dt.strftime("%Y-%m-%d"), "reason": reason})
        print(f"  SKIPPED expiry {expiry_dt.date()}: {reason}")

    for entry_dt, expiry_dt in groups:
        rows = greeks[(greeks["entry_dt"] == entry_dt) & (greeks["expiry_dt"] == expiry_dt)]

        # ---- the entry day must use ONE snapshot time and ONE spot value ----
        if rows["time_used"].nunique() != 1 or rows["spot_price"].round(4).nunique() != 1:
            skip(entry_dt, expiry_dt, "entry day has more than one snapshot time or spot value "
                                      "(Greeks file is not version 3)")
            continue
        snap_h, snap_m = parse_hhmm(rows["time_used"].iloc[0], "time_used")
        entry_ts = entry_dt + pd.Timedelta(hours=snap_h, minutes=snap_m)
        entry_time_label = f"{snap_h:02d}:{snap_m:02d}"
        spot = float(rows["spot_price"].iloc[0])

        # ---- known bad-data days inside the life of the trade ----
        bad = [(d, why) for d, why in excluded_ts.items() if entry_dt <= d <= expiry_dt]
        if bad:
            skip(entry_dt, expiry_dt, f"{bad[0][0].date()}: {bad[0][1]}")
            continue

        # ---- short strikes ----
        sc = pick_short_strike(rows, "CE", spot, require_fresh=True)
        sp = pick_short_strike(rows, "PE", spot, require_fresh=True)
        if sc is None or sp is None:
            side = "call" if sc is None else "put"
            skip(entry_dt, expiry_dt, f"no usable short {side} strike (needs solved delta, positive price, "
                                      f"out of the money, price at most {MAX_SHORT_LEG_AGE_MIN} min old)")
            continue
        sc_any = pick_short_strike(rows, "CE", spot, require_fresh=False)
        sp_any = pick_short_strike(rows, "PE", spot, require_fresh=False)
        if sc_any["strike"] != sc["strike"] or sp_any["strike"] != sp["strike"]:
            n_age_filter_changed += 1

        gap_c = abs(abs(sc["delta"]) - TARGET_SHORT_DELTA)
        gap_p = abs(abs(sp["delta"]) - TARGET_SHORT_DELTA)
        if gap_c > MAX_DELTA_GAP or gap_p > MAX_DELTA_GAP:
            skip(entry_dt, expiry_dt, f"nearest delta to {TARGET_SHORT_DELTA} is too far "
                                      f"(call gap {gap_c:.3f}, put gap {gap_p:.3f}, limit {MAX_DELTA_GAP})")
            continue

        # ---- wings ----
        lc = find_leg_row(rows, "CE", sc["strike"] + WING_WIDTH_POINTS)
        lp = find_leg_row(rows, "PE", sp["strike"] - WING_WIDTH_POINTS)
        if lc is None or lp is None:
            which = "call" if lc is None else "put"
            skip(entry_dt, expiry_dt, f"wing {which} strike is not in the Greeks file")
            continue
        if not (lc["option_close"] > 0 and lp["option_close"] > 0):
            skip(entry_dt, expiry_dt, "a wing has no positive entry price")
            continue
        if lc["option_close"] >= sc["option_close"] or lp["option_close"] >= sp["option_close"]:
            skip(entry_dt, expiry_dt, "a wing price is not lower than its short strike price (bad or stale print)")
            continue

        leg_rows = {"short_call": sc, "short_put": sp, "long_call": lc, "long_put": lp}
        entry_px = {n: float(leg_rows[n]["option_close"]) for n in LEG_NAMES}
        entry_age = {n: float(leg_rows[n]["option_age_min"]) for n in LEG_NAMES}
        entry_last_print = {}
        for n in LEG_NAMES:
            h, m = parse_hhmm(leg_rows[n]["option_time"], "option_time")
            entry_last_print[n] = entry_dt + pd.Timedelta(hours=h, minutes=m)

        credit = round(entry_px["short_call"] + entry_px["short_put"]
                       - entry_px["long_call"] - entry_px["long_put"], 4)
        if not (0 < credit < WING_WIDTH_POINTS):
            skip(entry_dt, expiry_dt, f"entry credit {credit} points is not between 0 and the wing width")
            continue

        lot_size = lot_size_for_expiry(expiry_dt)
        quantity = lot_size * LOTS_PER_TRADE

        # ---- watch the trade ----
        option_path = os.path.join(OPTIONS_FOLDER, OPTION_FILENAME_PATTERN.format(expiry=expiry_dt.strftime("%Y-%m-%d")))
        if not os.path.exists(option_path):
            skip(entry_dt, expiry_dt, f"option file not found: {os.path.basename(option_path)}")
            continue
        legs = {"short_call": (sc["strike"], "CE"), "short_put": (sp["strike"], "PE"),
                "long_call": (lc["strike"], "CE"), "long_put": (lp["strike"], "PE")}
        bars, n_bad, file_minutes = load_leg_bars(option_path, legs, entry_ts, expiry_dt)
        result, why = simulate_exit(bars, entry_px, entry_last_print, entry_ts, expiry_dt, credit)
        if result is None:
            skip(entry_dt, expiry_dt, why)
            continue

        # ---- money ----
        exit_ts = result["exit_ts"]
        exit_date = exit_ts.normalize()
        pnl_pts = round(credit - result["debit"], 4)
        gross_pnl = round(pnl_pts * quantity, 2)                  # at market prices
        fill_entry, fill_exit = fill_prices(entry_px, result["exit_px"])
        slip_cost = round(slippage_cost_points(entry_px, result["exit_px"], fill_entry, fill_exit) * quantity, 2)
        costs = calculate_trade_costs(entry_dt, exit_date, quantity, fill_entry, fill_exit)
        net_pnl = round(gross_pnl - slip_cost - costs["total"], 2)
        margin = calculate_margin(credit, spot, quantity)
        rom = round(net_pnl / margin["total"] * 100.0, 3) if margin["total"] > 0 else float("nan")

        flags = []
        stale_entry = [f"{n}={entry_age[n]:g}min" for n in LEG_NAMES if entry_age[n] > STALE_FLAG_MIN]
        if stale_entry:
            flags.append("STALE_ENTRY_PRICE(" + ", ".join(stale_entry) + ")")
        stale_exit = [f"{n}={result['exit_age'][n]:g}min" for n in LEG_NAMES if result["exit_age"][n] > STALE_FLAG_MIN]
        if stale_exit:
            flags.append("STALE_EXIT_PRICE(" + ", ".join(stale_exit) + ")")
        if n_bad:
            flags.append(f"IGNORED_NON_POSITIVE_PRICES({n_bad})")
        if credit * (1.0 + STOP_LOSS_MULTIPLE_OF_CREDIT) >= WING_WIDTH_POINTS:
            flags.append(f"STOP_LOSS_UNREACHABLE(credit={credit:g})")
        if result["debit"] > WING_WIDTH_POINTS + 0.5:
            flags.append(f"EXIT_DEBIT_ABOVE_WING_WIDTH(debit={result['debit']:.2f})")
        flags += detect_option_gaps(file_minutes, entry_ts, exit_ts, holidays)

        trade = {
            "trade_no": len(trades) + 1,
            "entry_date": entry_dt.strftime("%Y-%m-%d"),
            "entry_time": entry_time_label,
            "entry_is_fallback": entry_time_label != "15:30",
            "expiry_date": expiry_dt.strftime("%Y-%m-%d"),
            "exit_date": exit_date.strftime("%Y-%m-%d"),
            "exit_time": exit_ts.strftime("%H:%M"),
            "exit_reason": result["reason"],
            "days_held": int((exit_date - entry_dt).days),
            "lot_size": lot_size, "lots": LOTS_PER_TRADE, "quantity": quantity,
            "spot_at_entry": round(spot, 2),
            "spot_at_exit": round(spot_at_or_before(spot_series, exit_ts), 2),
            "short_call_strike": sc["strike"], "short_put_strike": sp["strike"],
            "long_call_strike": lc["strike"], "long_put_strike": lp["strike"],
            "short_call_distance_pts": round(sc["strike"] - spot, 2),
            "short_put_distance_pts": round(spot - sp["strike"], 2),
            "short_call_delta": round(float(sc["delta"]), 4), "short_put_delta": round(float(sp["delta"]), 4),
            "short_call_entry_px": entry_px["short_call"], "short_put_entry_px": entry_px["short_put"],
            "long_call_entry_px": entry_px["long_call"], "long_put_entry_px": entry_px["long_put"],
            "short_call_exit_px": result["exit_px"]["short_call"], "short_put_exit_px": result["exit_px"]["short_put"],
            "long_call_exit_px": result["exit_px"]["long_call"], "long_put_exit_px": result["exit_px"]["long_put"],
            "entry_credit_pts": credit, "exit_debit_pts": round(result["debit"], 4),
            "pnl_pts_before_costs": pnl_pts,
            "gross_pnl": gross_pnl, "slippage_cost": slip_cost,
            "brokerage": costs["brokerage"], "stt": costs["stt"], "exchange_charges": costs["exchange_charges"],
            "ipft_charges": costs["ipft_charges"], "sebi_charges": costs["sebi_charges"], "gst": costs["gst"],
            "stamp_duty": costs["stamp_duty"], "transaction_cost": costs["total"],
            "net_pnl": net_pnl,
            "margin_max_loss_part": margin["max_loss_part"], "margin_exposure_part": margin["exposure_part"],
            "margin_used": margin["total"], "return_on_margin_pct": rom,
            "cumulative_net_pnl": 0.0,   # filled below
            "best_pnl_during_trade": round(result["best_pts"] * quantity, 2),
            "worst_pnl_during_trade": round(result["worst_pts"] * quantity, 2),
            "bars_watched": result["n_bars"],
            "max_entry_leg_age_min": max(entry_age.values()),
            "max_exit_leg_age_min": max(result["exit_age"].values()),
            "data_flags": "; ".join(flags),
        }
        trades.append(trade)
        print(f"Trade {trade['trade_no']:>3}: entry {trade['entry_date']} {entry_time_label} | "
              f"short {sc['strike']:.0f}CE/{sp['strike']:.0f}PE | exit {trade['exit_date']} {trade['exit_time']} "
              f"{result['reason']:<13} | net P&L Rs {net_pnl:>10.2f}" + ("  [FLAGS]" if flags else ""))

    # ---- cumulative P&L ----
    running = 0.0
    for t in trades:
        running = round(running + t["net_pnl"], 2)
        t["cumulative_net_pnl"] = running

    # ---- copy expiry-level skips made earlier by the Greeks script ----
    earlier_skips = []
    if os.path.exists(GREEKS_SKIPPED_LOG_PATH):
        try:
            g = pd.read_csv(GREEKS_SKIPPED_LOG_PATH)
            g = g[g["strike"].isna() & ~g["reason"].astype(str).str.startswith("WARNING")]
            for _, r in g.iterrows():
                earlier_skips.append({
                    "entry_date": "" if pd.isna(r.get("entry_date")) else r["entry_date"],
                    "expiry_date": r["expiry_date"],
                    "reason": "(skipped earlier by the Greeks script) " + str(r["reason"])})
        except Exception as e:   # the log is only a convenience
            print(f"NOTE: could not read the Greeks skipped log ({e}); continuing without it.")

    pd.DataFrame(trades, columns=TRADE_COLUMNS).to_csv(trade_path, index=False)
    pd.DataFrame(earlier_skips + skipped, columns=["entry_date", "expiry_date", "reason"]).to_csv(skipped_path, index=False)
    write_run_settings(settings_path)

    # ---- short run summary ----
    print()
    print("=" * 70)
    print("RUN SUMMARY")
    print("=" * 70)
    print(f"Entry days in the Greeks file : {len(groups)}")
    print(f"Trades completed              : {len(trades)}")
    print(f"Skipped in this script        : {len(skipped)}")
    print(f"Skipped earlier (Greeks script, expiry level): {len(earlier_skips)}")
    print(f"Trades where the 5-minute freshness filter changed a short strike: {n_age_filter_changed}")
    if trades:
        tl = pd.DataFrame(trades)
        wins = int((tl["net_pnl"] > 0).sum())
        gross_wins = int((tl["gross_pnl"] > 0).sum())
        print(f"Exit reasons                  : " + ", ".join(f"{k} {v}" for k, v in tl["exit_reason"].value_counts().items()))
        print(f"Winning trades before costs   : {gross_wins} of {len(tl)}  ({gross_wins / len(tl) * 100:.1f}%)")
        print(f"Winning trades after costs    : {wins} of {len(tl)}  ({wins / len(tl) * 100:.1f}%)")
        print(f"Total gross P&L               : Rs {tl['gross_pnl'].sum():,.2f}")
        print(f"Total slippage                : Rs {tl['slippage_cost'].sum():,.2f}")
        print(f"Total brokerage               : Rs {tl['brokerage'].sum():,.2f}")
        print(f"Total costs (all charges)     : Rs {tl['transaction_cost'].sum():,.2f}")
        print(f"Total net P&L                 : Rs {tl['net_pnl'].sum():,.2f}")
        print(f"Average net P&L per trade     : Rs {tl['net_pnl'].mean():,.2f}")
        print(f"Best / worst trade            : Rs {tl['net_pnl'].max():,.2f} / Rs {tl['net_pnl'].min():,.2f}")
        print(f"Average margin per trade      : Rs {tl['margin_used'].mean():,.2f}")
        print("Trades carrying each data flag:")
        any_flag = False
        for key in ["STALE_ENTRY_PRICE", "STALE_EXIT_PRICE", "IGNORED_NON_POSITIVE_PRICES", "STOP_LOSS_UNREACHABLE",
                    "EXIT_DEBIT_ABOVE_WING_WIDTH", "OPTION_DATA_GAP", "NO_ROWS_ON_TRADING_DAY"]:
            n = int(tl["data_flags"].fillna("").str.contains(key, regex=False).sum())
            if n:
                any_flag = True
                print(f"   {key:<30}: {n}")
        if not any_flag:
            print("   none")
    print()
    print(f"Trade log written to:\n  {trade_path}")
    print(f"Skipped-trades log written to:\n  {skipped_path}")
    print(f"Run settings written to:\n  {settings_path}")


if __name__ == "__main__":
    main()