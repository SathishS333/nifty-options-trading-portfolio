"""
live_paper_trader.py     (Project 5 - LIVE PAPER TRADING of an intraday NIFTY Iron Condor)     version 1.0

*** THIS SCRIPT NEVER PLACES A REAL ORDER. IT ONLY READS LIVE PRICES AND KEEPS A DIARY. ***
(There is no order-placing call anywhere in this file. It only uses: profile, instruments, ltp,
 and the live price stream.)

WHAT THIS SCRIPT DOES, IN PLAIN ENGLISH
---------------------------------------
Every trading day you start it before 9:45 am India time (7:15 am Saudi time). Then:

  1. It reads your saved Kite login (api_key + today's access_token) from your private folder.
     It does not print them. It checks that the access token was made TODAY.
  2. It finds the nearest NIFTY weekly expiry (on expiry day itself, that is today = 0-DTE)
     and the lot size, from Kite's instrument list.
  3. It opens the live price stream for NIFTY spot and the option strikes near spot.
  4. At 9:45 am India time it "paper enters" ONE Iron Condor (1 lot):
        - Sells the CALL whose delta is closest to 0.20 (above spot)
        - Sells the PUT  whose delta is closest to 0.20 (below spot)
        - Buys a CALL 100 points above the short call (protection)
        - Buys a PUT  100 points below the short put  (protection)
     Kite does not give delta, so the script works it out itself from each option's live
     price with the same Black-Scholes engine you validated in Project 3.
     The paper fill price of every leg = that option's last traded price (LTP).
  5. It watches the trade on every price update and "paper closes" it at the FIRST of:
        - PROFIT TARGET : cost to close <= 50% of the credit received
        - STOP LOSS     : loss = the credit received (cost to close >= 2 x credit)
        - TIME EXIT     : 3:15 pm India time (never held overnight)
  6. It writes ONE row per day to paper_trades_master.csv (entry, exit, deltas, IV, prices,
     gross P&L, estimated costs, net P&L, status) and ONE row per day to
     connection_health_log.csv (internet / power / restart notes in plain English).
  7. If no valid trade can be made (no data, bad strikes, bad credit, holiday ...) it records
     the day as NO_TRADE with the reason. It never forces a trade.
  8. It stops by itself at 3:30 pm India time (1:00 pm Saudi time).

IF SOMETHING GOES WRONG
-----------------------
  - Internet drops : the price stream reconnects by itself. The gap is logged. After it comes
                     back, exits are checked only once every leg has a FRESH price.
  - Power cut / crash / laptop restart : every entry and exit is saved to disk the moment it
                     happens (live_state.json). Start the script again: it resumes an OPEN
                     trade, never enters twice, and closes out an old unfinished day as
                     INCOMPLETE (it never invents an exit price).
  - A bad price tick or small bug : caught, written to paper_trader_errors.log, script goes on.
  - Excel has the CSV open : the CSV write is retried; the live_state.json file is still safe.
  - Two copies started by mistake : the second one refuses to run.

HONEST LIMITS (also written in the CSV 'notes' column)
-----------------------------------------------------
  - Fills are at the last traded price. A real order pays the bid-ask gap and may be slower.
    Real results would be a little worse. (Project 1 used the same simple assumption.)
  - Costs are ESTIMATES with the Project 1 cost model (Rs 100 brokerage per order for NRI).
  - If the internet is down at the moment a stop-loss level is crossed, the script cannot see it.
    It reacts on the first fresh prices after the connection returns.

FILES IT CREATES (all in OUTPUT_FOLDER)
---------------------------------------
  paper_trades_master.csv       one row per trading day
  connection_health_log.csv     one row per trading day (internet / power / restart notes)
  live_state.json               working memory for crash recovery (do not edit)
  paper_trader_activity_log.txt everything the script prints, with times
  paper_trader_errors.log       only errors / warnings
  paper_trader.lock             stops a second copy from running

HOW TO RUN (every trading morning, laptop plugged in)
-----------------------------------------------------
  1. python kite_login_helper.py        (paste the request_token; makes today's access token)
  2. python live_paper_trader.py
  3. Leave it running. It stops itself at 3:30 pm India time.
  Needs: pip install kiteconnect

BEFORE YOU PUSH THIS FILE TO GITHUB: replace CREDENTIALS_FOLDER below with a harmless
placeholder. Never upload your credentials file.
"""

import csv
import datetime as dt
import io
import json
import math
import os
import sys
import threading
import time
import traceback
from dataclasses import dataclass

SCRIPT_VERSION = "1.0"

# ======================================================================
# CONFIG - the only part you normally edit
# ======================================================================
CREDENTIALS_FOLDER = r"PUT_YOUR_PRIVATE_CREDENTIALS_FOLDER_HERE"   # <-- replace before GitHub!
CREDENTIALS_FILE_NAME = "kite_credentials.txt"
OUTPUT_FOLDER = r"C:\Z Files\backtest_ready_files\project5_paper_trading_live_output"

RISK_FREE_RATE = 0.055       # fixed placeholder (about the recent 91-day T-bill level). Update when you like.
DIVIDEND_YIELD = 0.0         # same as Project 3
DAYS_IN_YEAR = 365.0         # same as Project 3
EXPIRY_CLOCK_TIME = dt.time(15, 30)

# Cost model: the same as Project 1 (Zerodha NRI, NSE index options). Rates checked against
# Zerodha's own charges page: STT 0.15% on the sell premium from 1-Apr-2026, NSE 0.03553%.
BROKERAGE_PER_ORDER = 100.0
SEBI_RATE = 10.0 / 1e7
STAMP_DUTY_BUY_RATE = 0.003 / 100
GST_RATE = 0.18
STT_SELL_RATE_SCHEDULE = [("2023-04-01", 0.0625 / 100), ("2024-10-01", 0.10 / 100), ("2026-04-01", 0.15 / 100)]
EXCHANGE_TXN_RATE_SCHEDULE = [("2023-04-01", 0.05 / 100), ("2024-04-01", 0.0495 / 100),
                              ("2024-10-01", 0.03503 / 100), ("2026-03-01", 0.03553 / 100)]
IPFT_RATE_SCHEDULE = [("2023-04-01", 50.0 / 1e7), ("2026-03-01", 0.0)]

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

LEG_NAMES = ["short_call", "short_put", "long_call", "long_put"]


@dataclass
class Config:
    credentials_folder: str = CREDENTIALS_FOLDER
    credentials_file_name: str = CREDENTIALS_FILE_NAME
    output_folder: str = OUTPUT_FOLDER
    ledger_name: str = "paper_trades_master.csv"
    health_name: str = "connection_health_log.csv"
    state_name: str = "live_state.json"
    lock_name: str = "paper_trader.lock"
    activity_log_name: str = "paper_trader_activity_log.txt"
    error_log_name: str = "paper_trader_errors.log"

    underlying: str = "NIFTY"
    spot_symbol: str = "NSE:NIFTY 50"
    spot_token: int = 256265

    # ---- strategy rules (LOCKED, same as Project 1 except the intraday timing) ----
    target_delta: float = 0.20
    max_delta_gap: float = 0.10          # sanity guard: chosen delta must be within 0.10-0.30
    wing_width: float = 100.0
    lots: int = 1
    profit_fraction: float = 0.50        # close when cost to close <= (1 - this) x credit
    stop_loss_multiple: float = 1.0      # close when loss >= this x credit
    min_option_price: float = 0.05

    # ---- clock (India time) ----
    market_open: dt.time = dt.time(9, 15)
    entry_time: dt.time = dt.time(9, 45)
    late_entry_grace_min: int = 15       # if data is bad/late at 9:45, keep trying until 10:00, then skip
    time_exit: dt.time = dt.time(15, 15)
    exit_deadline: dt.time = dt.time(15, 25)   # no live prices by now -> INCOMPLETE (never a made-up price)
    session_end: dt.time = dt.time(15, 30)
    stall_check_from: dt.time = dt.time(9, 16)

    # ---- data safety ----
    band_points: float = 1500.0          # subscribe strikes within this many points of spot
    spot_max_skew_sec: float = 120.0     # spot tick time vs laptop clock (catches stale data / wrong clock)
    option_max_age_sec: float = 300.0    # option tick may be at most this much older than the spot tick
    stall_seconds: float = 30.0          # no tick for this long = feed is down
    refresh_wait_sec: float = 30.0       # after a gap, wait this long for all 4 legs to refresh
    heartbeat_sec: float = 30.0
    status_print_sec: float = 300.0
    ledger_retry_sec: float = 10.0
    allow_weekend: bool = False          # tests only


# ======================================================================
# SMALL HELPERS
# ======================================================================
def to_ist(value):
    """Turn what the Kite library gives (a naive datetime in the computer's own timezone) into an
    exact India-time datetime. Safe whatever timezone the laptop is set to."""
    if value is None:
        return None
    try:
        if value.tzinfo is None:
            return dt.datetime.fromtimestamp(value.timestamp(), IST)   # naive -> treated as local
        return value.astimezone(IST)
    except Exception:
        return None


def fmt_secs(s):
    s = int(round(s))
    if s < 60:
        return "%d s" % s
    m, sec = divmod(s, 60)
    if m < 60:
        return "%d min %d s" % (m, sec) if sec else "%d min" % m
    h, m = divmod(m, 60)
    return "%d h %d min" % (h, m)


def iso(t):
    return t.isoformat(timespec="seconds") if t else ""


def parse_iso(s):
    return dt.datetime.fromisoformat(s) if s else None


def clean_ascii(s):
    return str(s).encode("ascii", "replace").decode("ascii")


def rnd(x, n=2):
    return "" if x is None else round(float(x), n)


class RealClock:
    def now(self):
        return dt.datetime.now(dt.timezone.utc).astimezone(IST)

    def mono(self):
        return time.monotonic()

    def sleep(self, s):
        time.sleep(s)


class StopScript(Exception):
    """A serious problem: stop with a clear message."""


# ======================================================================
# GREEKS ENGINE  (copied from Project 3 greeks_engine.py - uses only the math module)
# ======================================================================
SQRT_2 = math.sqrt(2.0)
SQRT_2PI = math.sqrt(2.0 * math.pi)


def norm_cdf(x):
    return 0.5 * (1.0 + math.erf(x / SQRT_2))


def norm_pdf(x):
    return math.exp(-0.5 * x * x) / SQRT_2PI


def _d1_d2(S, K, T, r, q, sigma):
    srt = sigma * math.sqrt(T)
    d1 = (math.log(S / K) + (r - q + 0.5 * sigma * sigma) * T) / srt
    return d1, d1 - srt


def bs_price(S, K, T, r, q, sigma, kind):
    d1, d2 = _d1_d2(S, K, T, r, q, sigma)
    if kind == "call":
        return S * math.exp(-q * T) * norm_cdf(d1) - K * math.exp(-r * T) * norm_cdf(d2)
    return K * math.exp(-r * T) * norm_cdf(-d2) - S * math.exp(-q * T) * norm_cdf(-d1)


def bs_delta(S, K, T, r, q, sigma, kind):
    d1, _ = _d1_d2(S, K, T, r, q, sigma)
    eq = math.exp(-q * T)
    return eq * norm_cdf(d1) if kind == "call" else eq * (norm_cdf(d1) - 1.0)


def implied_vol(price, S, K, T, r, q, kind, tol=1e-10, max_iter=200):
    """Newton-Raphson with a bisection safety net. Returns (iv, status, iterations); iv is a fraction."""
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
# COSTS  (same model as Project 1)
# ======================================================================
def schedule_rate(schedule, on_date):
    rate = None
    for start, r in schedule:
        if on_date >= dt.date.fromisoformat(start):
            rate = r
    if rate is None:
        raise ValueError("No rate defined for %s" % on_date)
    return rate


def calculate_trade_costs(trade_date, quantity, entry_prices, exit_prices):
    """All charges for the 8 orders of one Iron Condor, in rupees (both entry and exit on trade_date)."""
    orders = [("SELL", entry_prices["short_call"]), ("SELL", entry_prices["short_put"]),
              ("BUY", entry_prices["long_call"]), ("BUY", entry_prices["long_put"]),
              ("BUY", exit_prices["short_call"]), ("BUY", exit_prices["short_put"]),
              ("SELL", exit_prices["long_call"]), ("SELL", exit_prices["long_put"])]
    brokerage = stt = txn = ipft = sebi = stamp = 0.0
    for side, price in orders:
        turnover = price * quantity
        brokerage += BROKERAGE_PER_ORDER
        txn += turnover * schedule_rate(EXCHANGE_TXN_RATE_SCHEDULE, trade_date)
        ipft += turnover * schedule_rate(IPFT_RATE_SCHEDULE, trade_date)
        sebi += turnover * SEBI_RATE
        if side == "SELL":
            stt += turnover * schedule_rate(STT_SELL_RATE_SCHEDULE, trade_date)
        else:
            stamp += turnover * STAMP_DUTY_BUY_RATE
    gst = GST_RATE * (brokerage + txn + ipft + sebi)
    parts = {"brokerage": round(brokerage, 2), "stt": round(stt, 2), "exchange_charges": round(txn, 2),
             "ipft_charges": round(ipft, 2), "sebi_charges": round(sebi, 2), "gst": round(gst, 2),
             "stamp_duty": round(stamp, 2)}
    parts["total"] = round(sum(parts.values()), 2)
    return parts


# ======================================================================
# PURE RULE FUNCTIONS  (easy to test)
# ======================================================================
def evaluate_exit(credit, cost_to_close, cfg):
    """Returns 'PROFIT_TARGET', 'STOP_LOSS' or None. credit and cost are in points per share."""
    eps = 1e-9
    if cost_to_close <= credit * (1.0 - cfg.profit_fraction) + eps:
        return "PROFIT_TARGET"
    if cost_to_close >= credit * (1.0 + cfg.stop_loss_multiple) - eps:
        return "STOP_LOSS"
    return None


def pick_short_strike(candidates, target_delta):
    """candidates: list of (strike, abs_delta, ...). Closest delta to target; tie -> the strike nearer spot
    is the one with the larger delta, so prefer the larger delta."""
    if not candidates:
        return None
    return min(candidates, key=lambda c: (abs(c["abs_delta"] - target_delta), -c["abs_delta"]))


# ======================================================================
# FILES: atomic writes, CSV upserts, logs, single-instance lock
# ======================================================================
def atomic_write_text(path, text, retries=8, delay=0.25):
    tmp = path + ".tmp"
    last = None
    for attempt in range(retries):
        try:
            with open(tmp, "w", newline="", encoding="utf-8") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
            return
        except OSError as e:
            last = e
            if attempt < retries - 1:       # no pointless wait after the last try
                time.sleep(delay)
    raise last


LEDGER_COLUMNS = [
    "trade_date", "weekday", "status", "exit_reason_or_note", "expiry_date", "lots", "lot_size", "quantity",
    "entry_time_ist", "entry_spot", "years_to_expiry_at_entry",
    "short_call_symbol", "short_call_strike", "short_call_delta", "short_call_iv_pct", "short_call_entry_price",
    "short_put_symbol", "short_put_strike", "short_put_delta", "short_put_iv_pct", "short_put_entry_price",
    "long_call_symbol", "long_call_strike", "long_call_entry_price",
    "long_put_symbol", "long_put_strike", "long_put_entry_price",
    "credit_points", "credit_rupees", "profit_target_cost_points", "stop_loss_cost_points",
    "exit_time_ist", "exit_spot", "short_call_exit_price", "short_put_exit_price",
    "long_call_exit_price", "long_put_exit_price", "cost_to_close_points",
    "gross_pnl_points", "gross_pnl_rupees",
    "brokerage", "stt", "exchange_charges", "ipft_charges", "sebi_charges", "gst", "stamp_duty",
    "total_costs", "net_pnl_rupees",
    "best_pnl_rupees_seen", "worst_pnl_rupees_seen",
    "feed_drops_during_trade", "longest_feed_gap_sec_during_trade", "connectivity_note",
    "price_basis", "notes",
]

HEALTH_COLUMNS = [
    "trade_date", "weekday", "day_result", "feed_drops", "total_disconnected_sec", "total_disconnected_text",
    "longest_gap_sec", "longest_gap_text", "longest_gap_start_ist", "script_restarts", "script_down_sec",
    "script_down_text", "first_start_ist", "price_updates_received", "note",
]


def upsert_csv(path, columns, key, row, retries=1, delay=0.2):
    """Replace the row with the same key (or add it) and write the whole file atomically.
    If the existing header is different, the old file is kept as a backup first."""
    rows = []
    if os.path.exists(path):
        with open(path, "r", newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            header = reader.fieldnames or []
            existing = list(reader)
        if header != columns:
            stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            atomic_write_text(path + ".old_header_%s.bak" % stamp, open(path, "r", encoding="utf-8").read())
            existing = [{c: r.get(c, "") for c in columns} for r in existing]
        rows = [r for r in existing if r.get(key) != str(row[key])]
    new = {c: row.get(c, "") for c in columns}
    rows.append(new)
    rows.sort(key=lambda r: r.get(key, ""))
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, lineterminator="\r\n")
    w.writeheader()
    for r in rows:
        w.writerow({c: r.get(c, "") for c in columns})
    atomic_write_text(path, buf.getvalue(), retries=retries, delay=delay)


def read_csv_row(path, key, value):
    if not os.path.exists(path):
        return None
    with open(path, "r", newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r.get(key) == value:
                return r
    return None


class Out:
    """Console + activity log + error log. ASCII only. Never prints secrets."""

    def __init__(self, cfg, clock):
        self.cfg, self.clock = cfg, clock
        self.quiet = False          # tests switch the console off
        self.secrets = []           # api_key / access_token: removed from EVERYTHING that gets printed or logged
        self.act = os.path.join(cfg.output_folder, cfg.activity_log_name)
        self.errp = os.path.join(cfg.output_folder, cfg.error_log_name)
        self._err_counts = {}

    def _scrub(self, text):
        text = clean_ascii(text)
        for sec in self.secrets:
            if sec and len(sec) >= 4:
                text = text.replace(sec, "***")
        return text

    def _append(self, path, line):
        line = self._scrub(line)
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass

    def say(self, msg):
        line = "%s | %s" % (self.clock.now().strftime("%Y-%m-%d %H:%M:%S"), self._scrub(msg))
        if not self.quiet:
            try:
                print(line, flush=True)
            except Exception:
                pass
        self._append(self.act, line)

    def warn(self, msg):
        self.say("WARNING: " + msg)
        self._append(self.errp, "%s | WARNING | %s" % (self.clock.now().strftime("%Y-%m-%d %H:%M:%S"), clean_ascii(msg)))

    def err(self, where, exc=None):
        """Error in one tick / one step: log it and carry on. Repeats are thinned out."""
        key = where + (type(exc).__name__ if exc else "")
        n = self._err_counts.get(key, 0) + 1
        self._err_counts[key] = n
        if n <= 5 or n % 200 == 0:
            tb = traceback.format_exc() if exc else ""
            text = "%s | ERROR (%s, seen %d time(s)) | %s\n%s" % (
                self.clock.now().strftime("%Y-%m-%d %H:%M:%S"), where, n, exc, tb)
            self._append(self.errp, text)
            try:
                if not self.quiet:
                    print(self._scrub("%s | ERROR in %s (%s) - details in %s; script continues" % (
                        self.clock.now().strftime("%H:%M:%S"), where, exc, self.cfg.error_log_name)), flush=True)
            except Exception:
                pass


class SingleInstance:
    """Only one copy may run. Uses an OS file lock, which is released automatically if the program dies."""

    def __init__(self, path):
        self.path, self.fh = path, None

    def acquire(self):
        try:
            self.fh = open(self.path, "a+")
            if os.name == "nt":
                import msvcrt
                self.fh.seek(0)
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.fh.seek(0)
            self.fh.truncate()
            self.fh.write("pid %d\n" % os.getpid())
            self.fh.flush()
            return True
        except (OSError, IOError):
            return False

    def release(self):
        try:
            if self.fh:
                self.fh.close()
        except Exception:
            pass


# ======================================================================
# CREDENTIALS (reads only what it needs; never prints values)
# ======================================================================
def read_credentials(cfg, now):
    path = os.path.join(cfg.credentials_folder, cfg.credentials_file_name)
    if not os.path.isfile(path):
        raise StopScript("Cannot find the credentials file. Check CREDENTIALS_FOLDER at the top of this script "
                         "and CREDENTIALS_FILE_NAME. Run kite_login_helper.py first.")
    vals = {}
    with open(path, "r", encoding="utf-8-sig") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip().lower()
            if k in ("api_key", "access_token", "token_generated_at"):
                vals[k] = v.strip().strip('"').strip("'")
    if not vals.get("api_key"):
        raise StopScript("api_key is missing in the credentials file.")
    if not vals.get("access_token"):
        raise StopScript("access_token is missing. Run kite_login_helper.py first (it makes today's token).")
    gen = vals.get("token_generated_at")
    if gen:
        try:
            gdt = dt.datetime.fromisoformat(gen)
            if gdt.tzinfo is None:
                gdt = gdt.replace(tzinfo=IST)
            gdt = gdt.astimezone(IST)
        except ValueError:
            gdt = None      # unreadable stamp: the profile() check later still proves whether the token works
        if gdt is not None:
            # Kite access tokens expire at about 6:00 am India time every day.
            cutoff = dt.datetime.combine(now.date(), dt.time(6, 0), tzinfo=IST)
            if now < cutoff:
                cutoff -= dt.timedelta(days=1)
            if gdt < cutoff:
                raise StopScript("The saved access token was made on %s, which has expired (tokens expire at about 6 am "
                                 "India time). Run kite_login_helper.py first." % gdt.strftime("%d-%b %H:%M"))
    return vals["api_key"], vals["access_token"]


# ======================================================================
# THE TRADER  (all decisions live here; fully testable without a real market)
# ======================================================================
class Quote:
    __slots__ = ("price", "ex_ts", "recv_wall", "recv_mono")

    def __init__(self, price, ex_ts, recv_wall, recv_mono):
        self.price, self.ex_ts, self.recv_wall, self.recv_mono = price, ex_ts, recv_wall, recv_mono


def cfg_session_end(cfg):
    return cfg.session_end


class Trader:
    def __init__(self, cfg, clock, out, feed=None):
        self.cfg, self.clock, self.out, self.feed = cfg, clock, out, feed
        self.lock = threading.RLock()
        self.quotes = {}
        self.chain = {"CE": {}, "PE": {}}
        self.st = None
        self.expiry = None
        self.last_tick_mono = None
        self.ever_connected = False
        self.last_reject = ""
        self.attempts = 0
        self.first_attempt = None
        self.refresh_needed = set()
        self.refresh_deadline = None
        self.ledger_dirty = False
        self.health_dirty = False
        self.last_ledger_try = 0.0
        self.last_hb = None
        self.last_status = None
        self.done = False
        self.stopping = False
        os.makedirs(cfg.output_folder, exist_ok=True)
        self.p_state = os.path.join(cfg.output_folder, cfg.state_name)
        self.p_ledger = os.path.join(cfg.output_folder, cfg.ledger_name)
        self.p_health = os.path.join(cfg.output_folder, cfg.health_name)

    # ---------------- state file ----------------
    def save_state(self):
        self.st["last_heartbeat"] = iso(self.clock.now())
        atomic_write_text(self.p_state, json.dumps(self.st, indent=1, sort_keys=True), retries=12, delay=0.25)

    def load_state(self):
        if not os.path.exists(self.p_state):
            return None
        try:
            with open(self.p_state, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            raise StopScript("live_state.json exists but cannot be read (%s). It may hold an open trade. "
                             "Check paper_trades_master.csv first. Only if you are SURE no trade is open, rename "
                             "live_state.json and start again." % e)

    def new_state(self, today, now):
        return {"schema": 1, "version": SCRIPT_VERSION, "trade_date": today.isoformat(), "status": "WAITING",
                "reason": "", "expiry": "", "lots": self.cfg.lots, "lot_size": 0, "legs": {},
                "entry": {}, "exit": {}, "costs": {}, "gross_pnl_points": None, "net_pnl_rupees": None,
                "best_pnl_points": None, "worst_pnl_points": None, "ledger_frozen": False,
                "notes": [], "day_finalized": False, "last_heartbeat": iso(now),
                "health": {"events": [], "down_since": "", "ticks": 0, "restarts": 0, "script_down_sec": 0.0,
                           "first_start": iso(now), "ever_connected": False, "started_late_note": ""}}

    # ---------------- startup ----------------
    def start_day(self, kite):
        """Returns the list of instrument tokens to stream, or None if there is nothing to run."""
        now = self.clock.now()
        today = now.date()
        old = self.load_state()
        if old and old.get("trade_date") != today.isoformat():
            self.recover_previous(old, now)
            old = None
        if old and old.get("status") == "WAITING":
            lh = parse_iso(old.get("last_heartbeat"))
            if lh is not None and lh.astimezone(IST).time() < dt.time(9, 0):
                old = None      # an early/test start before the market opened: nothing was at stake, start fresh
        if old:
            self.st = old
            h = self.st["health"]
            last = parse_iso(self.st.get("last_heartbeat")) or now
            lo = max(last, dt.datetime.combine(today, dt.time(9, 0), tzinfo=IST))      # only market hours count
            hi = min(now, dt.datetime.combine(today, cfg_session_end(self.cfg), tzinfo=IST))
            secs = max(0.0, (hi - lo).total_seconds())
            if secs > 0:
                h["restarts"] += 1
                h["script_down_sec"] += secs
                h["events"].append({"kind": "script_down", "start": iso(lo), "end": iso(hi), "secs": round(secs, 1)})
                self.out.say("Script was restarted today (it was not running for about %s during market hours). "
                             "Continuing with today's saved state: %s." % (fmt_secs(secs), self.st["status"]))
            else:
                self.out.say("Script restarted. Continuing with today's saved state: %s." % self.st["status"])
        else:
            self.st = self.new_state(today, now)
            row = read_csv_row(self.p_ledger, "trade_date", today.isoformat())
            if row and row.get("status") in ("OPEN", "CLOSED", "NO_TRADE", "INCOMPLETE"):
                # state file was lost but the ledger remembers today: never enter twice
                status = row["status"]
                if status == "OPEN":
                    status = "INCOMPLETE"
                    row["status"] = status
                    row["notes"] = (row.get("notes", "") + " | state file was missing at restart; trade could not be "
                                    "followed, no exit price invented").strip(" |")
                    upsert_csv(self.p_ledger, LEDGER_COLUMNS, "trade_date", row)
                self.st["status"] = status
                self.st["ledger_frozen"] = True
                self.st["reason"] = "restored from ledger (state file was missing)"
                self.out.warn("live_state.json was missing but the ledger already has today's row (%s). "
                              "Will not enter again today." % status)
            if self.st["status"] == "WAITING" and now.time() >= self.cfg.session_end:
                self.out.say("The market is closed for today (after %s India time) and nothing was running earlier, so "
                             "there is nothing to do and no file was written. Start the script before 9:45 am India "
                             "time on a trading day." % self.cfg.session_end.strftime("%H:%M"))
                self.st = None
                return None
            if self.st["status"] == "WAITING" and now.time() > self.cfg.market_open:
                self.st["health"]["started_late_note"] = "Script started late at %s." % now.strftime("%H:%M")
        self.expiry = None
        if self.st["expiry"]:
            self.expiry = dt.date.fromisoformat(self.st["expiry"])
        self.save_state()

        if now.time() >= self.cfg.session_end:
            self.out.say("The market session is already over (after %s India time)." % self.cfg.session_end.strftime("%H:%M"))
            if self.st["status"] == "OPEN":
                self.finish_incomplete("Script started after the session ended with a trade still marked OPEN. "
                                       "No exit price available.")
            elif self.st["status"] == "WAITING":
                self.no_trade("Script was not running during the entry window.")
            self.finalize_day()
            return None

        status = self.st["status"]
        if status == "OPEN":
            toks = [self.cfg.spot_token] + [self.st["legs"][n]["token"] for n in LEG_NAMES]
            self.out.say("Resuming an OPEN trade. Watching 4 legs. Entry was at %s, credit %.2f points."
                         % (self.st["entry"]["time"][11:16], self.st["entry"]["credit"]))
            return toks
        if status != "WAITING":
            self.out.say("Today is already complete (%s). Will only watch the connection until %s for the health log."
                         % (status, self.cfg.session_end.strftime("%H:%M")))
            return [self.cfg.spot_token]
        return self.prepare_chain(kite, today)

    def prepare_chain(self, kite, today):
        cfg = self.cfg
        rows = self.with_retries(lambda: kite.instruments("NFO"), "instrument list")
        opts = [r for r in rows if r.get("name") == cfg.underlying and r.get("segment") == "NFO-OPT"
                and r.get("instrument_type") in ("CE", "PE") and isinstance(r.get("expiry"), dt.date)]
        expiries = sorted({r["expiry"] for r in opts if r["expiry"] >= today})
        if not expiries:
            raise StopScript("No upcoming %s option expiry found in Kite's instrument list." % cfg.underlying)
        self.expiry = expiries[0]
        self.chain = {"CE": {}, "PE": {}}
        lot = None
        for r in opts:
            if r["expiry"] != self.expiry:
                continue
            self.chain[r["instrument_type"]][float(r["strike"])] = {
                "token": int(r["instrument_token"]), "symbol": r["tradingsymbol"], "strike": float(r["strike"])}
            lot = int(r["lot_size"])
        if not lot or lot <= 0:
            raise StopScript("Could not read the lot size from the instrument list.")
        self.st["expiry"] = self.expiry.isoformat()
        self.st["lot_size"] = lot
        dte = (self.expiry - today).days
        self.out.say("Expiry chosen: %s (%d day(s) away%s). Lot size: %d." % (
            self.expiry.isoformat(), dte, ", expiry day = 0-DTE" if dte == 0 else "", lot))
        data = self.with_retries(lambda: kite.ltp([cfg.spot_symbol]), "NIFTY spot price")
        info = data.get(cfg.spot_symbol)
        if not info or not info.get("last_price"):
            raise StopScript("Could not read the NIFTY spot price from Kite.")
        if int(info.get("instrument_token", cfg.spot_token)) != cfg.spot_token:
            raise StopScript("NIFTY 50 instrument token is not what this script expects. Stopping for safety.")
        centre = float(info["last_price"])
        toks = [cfg.spot_token]
        for kind in ("CE", "PE"):
            for k, row in self.chain[kind].items():
                if abs(k - centre) <= cfg.band_points:
                    toks.append(row["token"])
        self.save_state()
        self.out.say("Streaming NIFTY spot + %d option contracts near spot (%.0f)." % (len(toks) - 1, centre))
        return toks

    def with_retries(self, fn, what, tries=4, delay=5.0):
        last = None
        for i in range(tries):
            try:
                return fn()
            except Exception as e:
                last = e
                name = type(e).__name__
                if name in ("TokenException", "PermissionException"):
                    raise StopScript("Kite rejected the login (%s). Run kite_login_helper.py again, then restart." % name)
                self.out.say("Could not get %s (%s). Retrying..." % (what, name))
                self.clock.sleep(delay)
        raise StopScript("Could not get %s after %d tries (%s). Check the internet and start again." % (what, tries, last))

    def recover_previous(self, old, now):
        """Yesterday's (or older) unfinished state: close it out honestly. Never invents prices."""
        self.st = old
        d = old.get("trade_date")
        status = old.get("status")
        did_something = status in ("OPEN", "WAITING") or not old.get("day_finalized")
        if status == "OPEN":
            self.finish_incomplete("Script was not running when this trade needed closing (power cut, laptop off or "
                                   "closed). The exit price is unknown, so none is recorded.", closing_old_day=True)
        elif status == "WAITING":
            self.no_trade("Script was not running during the entry window.", closing_old_day=True)
        if not self.st.get("day_finalized"):
            self.st["health"].setdefault("old_day_note", "")
            self.finalize_day(note_extra="Script was not running at the end of this session; the day was closed out "
                                         "the next time the script started.")
        if did_something:
            self.out.say("Closed out the unfinished record of %s (%s)." % (d, self.st.get("status")))

    # ---------------- tick handling (called from the price-stream thread) ----------------
    def on_ticks(self, ticks):
        try:
            with self.lock:
                self._on_ticks(ticks)
        except Exception as e:
            self.out.err("tick processing", e)

    def _on_ticks(self, ticks):
        if self.st is None or self.stopping:
            return
        now, mono = self.clock.now(), self.clock.mono()
        h = self.st["health"]
        was_down = bool(h["down_since"])
        seen = set()
        for t in ticks:
            try:
                tok = t.get("instrument_token")
                p = t.get("last_price")
                if tok is None or p is None:
                    continue
                p = float(p)
                if not math.isfinite(p) or p <= 0:
                    continue
                ex = to_ist(t.get("exchange_timestamp")) or now
                self.quotes[int(tok)] = Quote(p, ex, now, mono)
                seen.add(int(tok))
            except Exception as e:
                self.out.err("one tick", e)
        if not seen:
            return
        self.last_tick_mono = mono
        h["ticks"] += len(seen)
        h["ever_connected"] = True
        self.ever_connected = True
        if was_down:
            self.close_gap(now, mono, seen)
        elif self.refresh_needed:
            self.refresh_needed -= seen
        if self.st["status"] == "OPEN":
            self.check_exit(now, mono)

    # ---------------- feed health ----------------
    def feed_alive(self, mono):
        h = self.st["health"]
        return (not h["down_since"]) and self.last_tick_mono is not None and \
               (mono - self.last_tick_mono) <= self.cfg.stall_seconds

    def open_gap(self, start, why):
        h = self.st["health"]
        if h["down_since"]:
            return
        h["down_since"] = iso(start)
        self.out.say("PRICE FEED DOWN (%s). The script keeps trying to reconnect." % why)

    def close_gap(self, now, mono, seen):
        h = self.st["health"]
        start = parse_iso(h["down_since"])
        secs = max(0.0, (now - start).total_seconds())
        h["events"].append({"kind": "feed", "start": h["down_since"], "end": iso(now), "secs": round(secs, 1)})
        h["down_since"] = ""
        self.out.say("PRICE FEED BACK after %s." % fmt_secs(secs))
        if self.st["status"] == "OPEN":
            legs = {self.st["legs"][n]["token"] for n in LEG_NAMES}
            self.refresh_needed = legs - seen
            self.refresh_deadline = mono + self.cfg.refresh_wait_sec
            self.out.say("Trade is OPEN: waiting for fresh prices on all 4 legs before checking exits.")
        try:
            self.save_state()
        except Exception as e:
            self.out.err("save after gap", e)

    def on_feed_event(self, kind, detail=""):
        """Called by the price stream: 'connect', 'close', 'error', 'reconnecting', 'noreconnect'."""
        try:
            with self.lock:
                if self.st is None or self.stopping:
                    return
                now = self.clock.now()
                if kind == "connect":
                    self.ever_connected = True
                    self.st["health"]["ever_connected"] = True
                elif kind in ("close", "error", "noreconnect"):
                    if kind == "noreconnect":
                        self.out.warn("The price stream gave up reconnecting. Exits cannot be watched until you restart "
                                      "the script.")
                    self.open_gap(now, "connection %s %s" % (kind, detail))
        except Exception as e:
            self.out.err("feed event", e)

    # ---------------- timer (called about once a second from the main thread) ----------------
    def on_timer(self):
        """Returns True when the session is over and the script should stop."""
        with self.lock:
            if self.st is None:
                return True
            now, mono = self.clock.now(), self.clock.mono()
            cfg = self.cfg
            try:
                h = self.st["health"]
                # silent stall: no price of any kind for stall_seconds while the market should be live
                if (not h["down_since"] and self.last_tick_mono is not None
                        and cfg.stall_check_from <= now.time() < cfg.session_end
                        and (mono - self.last_tick_mono) > cfg.stall_seconds):
                    self.open_gap(now - dt.timedelta(seconds=mono - self.last_tick_mono), "no prices for %d s"
                                  % cfg.stall_seconds)
                status = self.st["status"]
                if status == "WAITING":
                    self.maybe_enter(now, mono)
                elif status == "OPEN":
                    self.check_exit(now, mono, from_timer=True)
                self.housekeeping(now, mono)
            except StopScript:
                raise
            except Exception as e:
                self.out.err("timer", e)
            if now.time() >= cfg.session_end:
                if self.st["status"] == "OPEN":
                    self.finish_incomplete("Session ended with the trade still open and no live prices.")
                elif self.st["status"] == "WAITING":
                    self.no_trade("Session ended before any trade was made.")
                self.finalize_day()
                self.done = True
                return True
            return False

    def housekeeping(self, now, mono):
        cfg = self.cfg
        if self.last_hb is None or (mono - self.last_hb) >= cfg.heartbeat_sec:
            self.last_hb = mono
            try:
                self.save_state()
            except Exception as e:
                self.out.err("heartbeat save", e)
        if (self.ledger_dirty or self.health_dirty) and (mono - self.last_ledger_try) >= cfg.ledger_retry_sec:
            self.last_ledger_try = mono
            self.flush_ledger()
            if self.st["day_finalized"]:
                self.flush_health()
        if self.last_status is None or (mono - self.last_status) >= cfg.status_print_sec:
            self.last_status = mono
            self.print_status(now, mono)

    def print_status(self, now, mono):
        st = self.st
        sp = self.quotes.get(self.cfg.spot_token)
        spot_txt = "spot %.1f" % sp.price if sp else "no spot price yet"
        alive = "feed OK" if self.feed_alive(mono) else "FEED DOWN/QUIET"
        if st["status"] == "OPEN":
            p = self.leg_prices()
            if p:
                cost = p["short_call"] + p["short_put"] - p["long_call"] - p["long_put"]
                pnl = (st["entry"]["credit"] - cost) * self.qty()
                self.out.say("OPEN trade | %s | P&L now Rs %+.0f (target +Rs %.0f, stop -Rs %.0f) | %s" % (
                    spot_txt, pnl, st["entry"]["credit"] * self.cfg.profit_fraction * self.qty(),
                    st["entry"]["credit"] * self.cfg.stop_loss_multiple * self.qty(), alive))
                return
        self.out.say("Status %s | %s | %s" % (st["status"], spot_txt, alive))

    # ---------------- entry ----------------
    def qty(self):
        return int(self.st["lots"]) * int(self.st["lot_size"])

    def maybe_enter(self, now, mono):
        cfg = self.cfg
        entry_dt = dt.datetime.combine(now.date(), cfg.entry_time, tzinfo=IST)
        if now < entry_dt:
            return
        end_dt = entry_dt + dt.timedelta(minutes=cfg.late_entry_grace_min)
        if now > end_dt:
            if self.attempts == 0:
                self.no_trade("Script started after the entry window (%s + %d min). No trade."
                              % (cfg.entry_time.strftime("%H:%M"), cfg.late_entry_grace_min))
            else:
                self.no_trade(self.final_reject_text())
            return
        self.attempts += 1
        if self.first_attempt is None:
            self.first_attempt = now
        ok, reason = self.try_entry(now, mono)
        if not ok and reason != self.last_reject:
            self.out.say("No entry yet: %s" % reason)
        self.last_reject = "" if ok else reason

    def final_reject_text(self):
        if not self.ever_connected:
            return "NO_TRADE - connectivity issue: no market data was received before the entry window ended."
        return "NO_TRADE - %s" % self.last_reject

    def try_entry(self, now, mono):
        cfg, st = self.cfg, self.st
        if not self.chain["CE"]:
            return False, "option chain not loaded"
        if not self.feed_alive(mono):
            return False, "price feed not live"
        sq = self.quotes.get(cfg.spot_token)
        if sq is None:
            return False, "no NIFTY spot price received (market holiday or no data)"
        skew = abs((sq.ex_ts - now).total_seconds())
        if skew > cfg.spot_max_skew_sec:
            return False, ("NIFTY spot tick time is %d s away from the laptop clock - stale data or wrong clock"
                           % skew)
        S = sq.price
        expiry_dt = dt.datetime.combine(self.expiry, EXPIRY_CLOCK_TIME, tzinfo=IST)
        T = (expiry_dt - now).total_seconds() / (DAYS_IN_YEAR * 86400.0)
        if T <= 0:
            return False, "expiry time already passed"
        cands = {"call": [], "put": []}
        for kind, label, side in (("CE", "call", 1), ("PE", "put", -1)):
            for K, row in self.chain[kind].items():
                if (side == 1 and K <= S) or (side == -1 and K >= S):
                    continue
                q = self.quotes.get(row["token"])
                if q is None or q.price < cfg.min_option_price:
                    continue
                if (sq.ex_ts - q.ex_ts).total_seconds() > cfg.option_max_age_sec:
                    continue
                iv, status, _ = implied_vol(q.price, S, K, T, RISK_FREE_RATE, DIVIDEND_YIELD, label)
                if iv is None or not math.isfinite(iv):
                    continue
                d = bs_delta(S, K, T, RISK_FREE_RATE, DIVIDEND_YIELD, iv, label)
                cands[label].append({"strike": K, "abs_delta": abs(d), "delta": d, "iv": iv, "price": q.price,
                                     "row": row})
        sc = pick_short_strike(cands["call"], cfg.target_delta)
        sp = pick_short_strike(cands["put"], cfg.target_delta)
        if sc is None or sp is None:
            return False, "no usable call/put strikes with live prices (%d calls, %d puts)" % (
                len(cands["call"]), len(cands["put"]))
        for leg, name in ((sc, "call"), (sp, "put")):
            if abs(leg["abs_delta"] - cfg.target_delta) > cfg.max_delta_gap:
                return False, "closest %s delta is %.2f - outside the allowed 0.10-0.30 range" % (name, leg["abs_delta"])
        if sc["strike"] <= S or sp["strike"] >= S or sc["strike"] <= sp["strike"]:
            return False, "short strikes are not on the correct sides of spot"
        lc_row = self.chain["CE"].get(sc["strike"] + cfg.wing_width)
        lp_row = self.chain["PE"].get(sp["strike"] - cfg.wing_width)
        if lc_row is None or lp_row is None:
            return False, "protection strike (+/-%d points) does not exist" % cfg.wing_width
        lcq, lpq = self.quotes.get(lc_row["token"]), self.quotes.get(lp_row["token"])
        if lcq is None or lpq is None or lcq.price < cfg.min_option_price or lpq.price < cfg.min_option_price:
            return False, "no live price for a protection leg"
        for q in (lcq, lpq):
            if (sq.ex_ts - q.ex_ts).total_seconds() > cfg.option_max_age_sec:
                return False, "a protection leg price is stale"
        if lcq.price >= sc["price"] or lpq.price >= sp["price"]:
            return False, "protection leg costs as much as the short leg - bad prices"
        credit = sc["price"] + sp["price"] - lcq.price - lpq.price
        if not (0 < credit < cfg.wing_width):
            return False, "credit %.2f points is not between 0 and the wing width" % credit
        # ---- all checks passed: record the paper trade ----
        legs = {
            "short_call": {"symbol": sc["row"]["symbol"], "token": sc["row"]["token"], "strike": sc["strike"],
                           "price": sc["price"], "delta": sc["delta"], "iv": sc["iv"]},
            "short_put": {"symbol": sp["row"]["symbol"], "token": sp["row"]["token"], "strike": sp["strike"],
                          "price": sp["price"], "delta": sp["delta"], "iv": sp["iv"]},
            "long_call": {"symbol": lc_row["symbol"], "token": lc_row["token"], "strike": lc_row["strike"],
                          "price": lcq.price, "delta": None, "iv": None},
            "long_put": {"symbol": lp_row["symbol"], "token": lp_row["token"], "strike": lp_row["strike"],
                         "price": lpq.price, "delta": None, "iv": None},
        }
        st["legs"] = legs
        st["entry"] = {"time": iso(now), "spot": S, "credit": credit, "T": T,
                       "profit_target_cost": credit * (1 - cfg.profit_fraction),
                       "stop_cost": credit * (1 + cfg.stop_loss_multiple),
                       "late_by_sec": round((now - dt.datetime.combine(now.date(), cfg.entry_time, tzinfo=IST)).total_seconds())}
        st["status"] = "OPEN"
        st["reason"] = ""
        st["best_pnl_points"] = 0.0
        st["worst_pnl_points"] = 0.0
        self.save_state()
        self.flush_ledger()
        qty = self.qty()
        self.out.say("PAPER ENTRY: sell %s @%.2f (delta %+.2f) | sell %s @%.2f (delta %+.2f) | buy %s @%.2f | buy %s @%.2f"
                     % (legs["short_call"]["symbol"], sc["price"], sc["delta"], legs["short_put"]["symbol"], sp["price"],
                        sp["delta"], legs["long_call"]["symbol"], lcq.price, legs["long_put"]["symbol"], lpq.price))
        self.out.say("Credit %.2f points = Rs %.0f. Profit target: cost to close <= %.2f. Stop: cost to close >= %.2f. "
                     "Spot %.1f." % (credit, credit * qty, st["entry"]["profit_target_cost"], st["entry"]["stop_cost"], S))
        self.reduce_subscriptions()
        return True, ""

    # ---------------- exit ----------------
    def leg_prices(self):
        out = {}
        for n in LEG_NAMES:
            q = self.quotes.get(self.st["legs"][n]["token"])
            if q is None:
                return None
            out[n] = q.price
        return out

    def legs_refreshed(self, mono):
        if not self.refresh_needed:
            return True
        if self.refresh_deadline is not None and mono >= self.refresh_deadline:
            self.st["notes"].append("After a feed gap not every leg refreshed within %d s; used last known prices."
                                    % self.cfg.refresh_wait_sec)
            self.refresh_needed = set()
            return True
        return False

    def check_exit(self, now, mono, from_timer=False):
        st, cfg = self.st, self.cfg
        if st["status"] != "OPEN":
            return
        prices = self.leg_prices()
        live = prices is not None and self.feed_alive(mono) and self.legs_refreshed(mono)
        if live:
            cost = prices["short_call"] + prices["short_put"] - prices["long_call"] - prices["long_put"]
            pnl = st["entry"]["credit"] - cost
            if st["best_pnl_points"] is None or pnl > st["best_pnl_points"]:
                st["best_pnl_points"] = pnl
            if st["worst_pnl_points"] is None or pnl < st["worst_pnl_points"]:
                st["worst_pnl_points"] = pnl
            reason = evaluate_exit(st["entry"]["credit"], cost, cfg)
            if reason is None and now.time() >= cfg.time_exit:
                reason = "TIME_EXIT"
            if reason:
                self.close_trade(reason, prices, now)
                return
        if now.time() >= cfg.exit_deadline:
            self.finish_incomplete("No live prices were available between %s and %s, so the forced exit could not be "
                                   "recorded. No exit price invented." % (cfg.time_exit.strftime("%H:%M"),
                                                                           cfg.exit_deadline.strftime("%H:%M")))

    def close_trade(self, reason, prices, now):
        st, cfg = self.st, self.cfg
        qty = self.qty()
        entry_prices = {n: st["legs"][n]["price"] for n in LEG_NAMES}
        cost = prices["short_call"] + prices["short_put"] - prices["long_call"] - prices["long_put"]
        gross_pts = st["entry"]["credit"] - cost
        costs = calculate_trade_costs(now.date(), qty, entry_prices, prices)
        net = gross_pts * qty - costs["total"]
        sq = self.quotes.get(cfg.spot_token)
        st["exit"] = {"time": iso(now), "spot": sq.price if sq else None, "prices": prices, "reason": reason,
                      "cost_to_close": cost}
        st["gross_pnl_points"] = gross_pts
        st["costs"] = costs
        st["net_pnl_rupees"] = net
        st["status"] = "CLOSED"
        self.save_state()
        self.flush_ledger()
        self.out.say("PAPER EXIT (%s): cost to close %.2f | gross P&L %+.2f points = Rs %+.0f | est. costs Rs %.0f | NET Rs %+.0f"
                     % (reason, cost, gross_pts, gross_pts * qty, costs["total"], net))
        self.reduce_subscriptions()

    def finish_incomplete(self, text, closing_old_day=False):
        st = self.st
        st["status"] = "INCOMPLETE"
        st["reason"] = text
        st["exit"] = {"time": "", "spot": None, "prices": {}, "reason": "INCOMPLETE", "cost_to_close": None}
        try:
            self.save_state()
        except Exception as e:
            self.out.err("save incomplete", e)
        self.flush_ledger()
        self.out.warn("Trade marked INCOMPLETE: " + text)
        if not closing_old_day:
            self.reduce_subscriptions()

    def no_trade(self, text, closing_old_day=False):
        st = self.st
        st["status"] = "NO_TRADE"
        st["reason"] = text
        try:
            self.save_state()
        except Exception as e:
            self.out.err("save no_trade", e)
        self.flush_ledger()
        self.out.say("NO TRADE today: " + text)
        if not closing_old_day:
            self.reduce_subscriptions()

    def reduce_subscriptions(self):
        """After the entry decision, stop streaming the other strikes (saves internet)."""
        if self.feed is None:
            return
        keep = {self.cfg.spot_token}
        if self.st["status"] == "OPEN":
            keep |= {self.st["legs"][n]["token"] for n in LEG_NAMES}
        try:
            self.feed.keep_only(keep)
        except Exception as e:
            self.out.err("reduce subscriptions", e)

    # ---------------- ledger rows ----------------
    def trade_gap_info(self):
        st = self.st
        e = st.get("entry") or {}
        if not e.get("time"):
            return 0, 0.0
        t0 = parse_iso(e["time"])
        t1 = parse_iso(st["exit"]["time"]) if st.get("exit", {}).get("time") else self.clock.now()
        n, longest = 0, 0.0
        for ev in st["health"]["events"]:
            s, en = parse_iso(ev["start"]), parse_iso(ev["end"])
            if en > t0 and s < t1:
                n += 1
                longest = max(longest, (min(en, t1) - max(s, t0)).total_seconds())
        d = st["health"]["down_since"]
        if d and parse_iso(d) < t1:
            n += 1
            longest = max(longest, (t1 - max(parse_iso(d), t0)).total_seconds())
        return n, longest

    def build_ledger_row(self):
        st, cfg = self.st, self.cfg
        d = dt.date.fromisoformat(st["trade_date"])
        legs, e, x = st.get("legs", {}), st.get("entry", {}), st.get("exit", {})
        qty = int(st["lots"]) * int(st["lot_size"]) if st["lot_size"] else 0
        row = {"trade_date": st["trade_date"], "weekday": d.strftime("%a"), "status": st["status"],
               "expiry_date": st["expiry"], "lots": st["lots"], "lot_size": st["lot_size"], "quantity": qty}
        if st["status"] == "CLOSED":
            row["exit_reason_or_note"] = x.get("reason", "")
        else:
            row["exit_reason_or_note"] = st["reason"]
        if e:
            row.update({"entry_time_ist": e["time"][11:19], "entry_spot": rnd(e["spot"]), "years_to_expiry_at_entry": rnd(e["T"], 6),
                        "credit_points": rnd(e["credit"]), "credit_rupees": rnd(e["credit"] * qty, 0),
                        "profit_target_cost_points": rnd(e["profit_target_cost"]), "stop_loss_cost_points": rnd(e["stop_cost"])})
            for n in LEG_NAMES:
                L = legs[n]
                row["%s_symbol" % n] = L["symbol"]
                row["%s_strike" % n] = rnd(L["strike"], 0)
                row["%s_entry_price" % n] = rnd(L["price"])
                if L.get("delta") is not None:
                    row["%s_delta" % n] = rnd(L["delta"], 4)
                    row["%s_iv_pct" % n] = rnd(L["iv"] * 100, 2)
        if x.get("time"):
            row["exit_time_ist"] = x["time"][11:19]
            row["exit_spot"] = rnd(x.get("spot"))
            for n in LEG_NAMES:
                row["%s_exit_price" % n] = rnd(x["prices"].get(n))
            row["cost_to_close_points"] = rnd(x["cost_to_close"])
        if st["status"] == "CLOSED":
            g = st["gross_pnl_points"]
            row["gross_pnl_points"] = rnd(g)
            row["gross_pnl_rupees"] = rnd(g * qty, 0)
            for k in ("brokerage", "stt", "exchange_charges", "ipft_charges", "sebi_charges", "gst", "stamp_duty"):
                row[k] = st["costs"][k]
            row["total_costs"] = st["costs"]["total"]
            row["net_pnl_rupees"] = rnd(st["net_pnl_rupees"], 0)
        if e:
            if st.get("best_pnl_points") is not None:
                row["best_pnl_rupees_seen"] = rnd(st["best_pnl_points"] * qty, 0)
                row["worst_pnl_rupees_seen"] = rnd(st["worst_pnl_points"] * qty, 0)
            n, longest = self.trade_gap_info()
            row["feed_drops_during_trade"] = n
            row["longest_feed_gap_sec_during_trade"] = rnd(longest, 0)
            row["connectivity_note"] = ("%d feed drop/restart event(s) while the trade was open, longest %s. Exit checks "
                                        "waited for fresh prices after each." % (n, fmt_secs(longest))) if n else \
                "No feed drops while the trade was open."
        row["price_basis"] = "LTP (last traded price); no bid-ask or slippage"
        notes = list(st.get("notes", []))
        if e and e.get("late_by_sec", 0) > 60:
            notes.append("Entered %d s after %d:%02d because data/rules were not valid at %d:%02d." % (
                e["late_by_sec"], cfg.entry_time.hour, cfg.entry_time.minute, cfg.entry_time.hour, cfg.entry_time.minute))
        row["notes"] = " | ".join(notes)
        return row

    def flush_ledger(self):
        if self.st.get("ledger_frozen"):
            return
        try:
            upsert_csv(self.p_ledger, LEDGER_COLUMNS, "trade_date", self.build_ledger_row())
            if self.ledger_dirty:
                self.out.say("Ledger CSV saved (it was locked before - probably open in Excel).")
            self.ledger_dirty = False
        except Exception as e:
            if not self.ledger_dirty:
                self.out.warn("Could not write paper_trades_master.csv (%s). Is it open in Excel? Close it. The trade is "
                              "safe in live_state.json and the CSV will be retried every few seconds." % e)
            self.ledger_dirty = True

    # ---------------- health log ----------------
    def health_summary(self, note_extra=""):
        st = self.st
        h = st["health"]
        feed = [e for e in h["events"] if e["kind"] == "feed"]
        total = sum(e["secs"] for e in feed)
        longest = max(feed, key=lambda e: e["secs"]) if feed else None
        down = h["script_down_sec"]
        parts = []
        if not feed:
            parts.append("Price feed had no drops while the script was running.")
        else:
            parts.append("%d price-feed drop(s), %s in total without prices; longest %s starting %s." % (
                len(feed), fmt_secs(total), fmt_secs(longest["secs"]), longest["start"][11:16]))
        if h["restarts"]:
            parts.append("Script was restarted %d time(s) (laptop sleep, power cut, crash or manual stop); it was not "
                         "running for about %s in total." % (h["restarts"], fmt_secs(down)))
        if h.get("started_late_note"):
            parts.append(h["started_late_note"])
        e = st.get("entry") or {}
        if e:
            n, lg = self.trade_gap_info()
            if n:
                parts.append("%d drop/restart event(s) happened while the trade was open; exits were re-checked on "
                             "fresh prices afterwards." % n)
        if h["down_since"]:
            parts.append("The feed was still down at the end of the session.")
        if (total > 600) or (longest and longest["secs"] > 180) or h["restarts"] or not h["ever_connected"]:
            parts.append("ACTION: check the Wi-Fi / power / laptop settings before the next session.")
        if not h["ever_connected"]:
            parts.append("No price was received at all today (market holiday or no connection).")
        if note_extra:
            parts.append(note_extra)
        return feed, total, longest, down, " ".join(parts)

    def build_health_row(self, note_extra=""):
        st = self.st
        h = st["health"]
        feed, total, longest, down, note = self.health_summary(note_extra)
        d = dt.date.fromisoformat(st["trade_date"])
        res = st["status"]
        if st["status"] == "CLOSED":
            res = "CLOSED (%s)" % st["exit"].get("reason", "")
        return {"trade_date": st["trade_date"], "weekday": d.strftime("%a"), "day_result": res,
                "feed_drops": len(feed), "total_disconnected_sec": rnd(total, 0), "total_disconnected_text": fmt_secs(total),
                "longest_gap_sec": rnd(longest["secs"], 0) if longest else 0,
                "longest_gap_text": fmt_secs(longest["secs"]) if longest else "none",
                "longest_gap_start_ist": longest["start"][11:19] if longest else "",
                "script_restarts": h["restarts"], "script_down_sec": rnd(down, 0), "script_down_text": fmt_secs(down),
                "first_start_ist": h["first_start"][11:19], "price_updates_received": h["ticks"], "note": note}

    def flush_health(self, note_extra=""):
        try:
            upsert_csv(self.p_health, HEALTH_COLUMNS, "trade_date", self.build_health_row(note_extra))
            self.health_dirty = False
            return True
        except Exception as e:
            if not self.health_dirty:
                self.out.warn("Could not write connection_health_log.csv (%s). Will retry." % e)
            self.health_dirty = True
            return False

    def finalize_day(self, note_extra=""):
        st = self.st
        if st.get("day_finalized"):
            return
        h = st["health"]
        if h["down_since"]:
            pass   # still down: summary mentions it
        st["day_finalized"] = True
        st["health_note_extra"] = note_extra
        try:
            self.save_state()
        except Exception as e:
            self.out.err("save finalize", e)
        self.flush_ledger()
        ok = self.flush_health(note_extra)
        feed, total, longest, down, note = self.health_summary(note_extra)
        self.out.say("DAY SUMMARY: %s | %s" % (st["status"], note))
        if not ok or self.ledger_dirty:
            self.write_fallback_files()

    def write_fallback_files(self):
        """Last resort if the CSVs stay locked at the end of the day: separate small files nobody has open."""
        try:
            d = self.st["trade_date"]
            for name, cols, row in (("paper_trade_row_%s.csv" % d, LEDGER_COLUMNS, self.build_ledger_row()),
                                    ("connection_health_row_%s.csv" % d, HEALTH_COLUMNS,
                                     self.build_health_row(self.st.get("health_note_extra", "")))):
                buf = io.StringIO()
                w = csv.DictWriter(buf, fieldnames=cols, lineterminator="\r\n")
                w.writeheader()
                w.writerow({c: row.get(c, "") for c in cols})
                atomic_write_text(os.path.join(self.cfg.output_folder, name), buf.getvalue())
            self.out.warn("The main CSVs were locked all day. Today's rows were saved as separate files "
                          "(paper_trade_row_%s.csv, connection_health_row_%s.csv). Copy them into the master files." % (d, d))
        except Exception as e:
            self.out.err("fallback files", e)


# ======================================================================
# THE LIVE PRICE STREAM (real Kite ticker)
# ======================================================================
class KiteFeed:
    def __init__(self, api_key, access_token, trader, root=None, reconnect_max_delay=10):
        self.api_key, self.access_token, self.trader, self.root = api_key, access_token, trader, root
        self.reconnect_max_delay = reconnect_max_delay
        self.kws = None
        self.tokens = []

    def start(self, tokens):
        try:
            from kiteconnect import KiteTicker
        except ImportError:
            raise StopScript("The 'kiteconnect' package is not installed. Run: pip install kiteconnect")
        self.tokens = list(tokens)
        kws = KiteTicker(self.api_key, self.access_token, reconnect=True, reconnect_max_tries=300,
                         reconnect_max_delay=self.reconnect_max_delay, root=self.root)
        self.kws = kws
        tr = self.trader

        def on_ticks(ws, ticks):
            tr.on_ticks(ticks)

        def on_connect(ws, response):
            tr.on_feed_event("connect")

        def on_open(ws):
            try:
                # first connection: subscribe. On a reconnect the library re-subscribes by itself.
                if not ws.subscribed_tokens:
                    ws.subscribe(self.tokens)
                    ws.set_mode(ws.MODE_FULL, self.tokens)
            except Exception as e:
                tr.out.err("subscribe", e)

        def on_close(ws, code, reason):
            tr.on_feed_event("close", "(%s)" % code)

        def on_error(ws, code, reason):
            tr.on_feed_event("error", "(%s)" % code)

        def on_reconnect(ws, attempts):
            tr.on_feed_event("reconnecting", str(attempts))

        def on_noreconnect(ws):
            tr.on_feed_event("noreconnect")

        kws.on_ticks, kws.on_connect, kws.on_open = on_ticks, on_connect, on_open
        kws.on_close, kws.on_error = on_close, on_error
        kws.on_reconnect, kws.on_noreconnect = on_reconnect, on_noreconnect
        kws.connect(threaded=True)

    def keep_only(self, keep):
        """Stop streaming every token not in keep (called from the main thread)."""
        kws = self.kws
        if kws is None:
            return
        drop = [t for t in list(kws.subscribed_tokens.keys()) if t not in keep]
        self.tokens = [t for t in self.tokens if t in keep]
        if not drop:
            return
        for t in drop:                         # so a reconnect will not re-subscribe them
            kws.subscribed_tokens.pop(t, None)
        try:
            from twisted.internet import reactor

            def _send():
                try:
                    if kws.is_connected():
                        import json as _j
                        kws.ws.sendMessage(_j.dumps({"a": "unsubscribe", "v": drop}).encode("utf-8"))
                except Exception as e:
                    self.trader.out.err("unsubscribe", e)
            reactor.callFromThread(_send)
        except Exception as e:
            self.trader.out.err("unsubscribe", e)

    def stop(self):
        try:
            if self.kws:
                self.kws.stop_retry()
                from twisted.internet import reactor
                reactor.callFromThread(lambda: self.kws._close())
        except Exception:
            pass


# ======================================================================
# MAIN
# ======================================================================
BANNER = """
==============================================================================
 LIVE PAPER TRADING - NIFTY Iron Condor (intraday)          script v%s
 *** NO REAL ORDERS ARE EVER PLACED. This only reads prices and keeps a diary. ***
 Rules: 1 lot | sell ~0.20-delta call and put | buy protection 100 points further out
        enter 9:45 India time | exit at 50%% profit, or loss = credit, or 3:15 pm
 Needs: laptop plugged in, internet on, today's token from kite_login_helper.py
 It stops by itself at 3:30 pm India time (1:00 pm Saudi time).
==============================================================================
"""


def run_session(cfg, clock, out, kite, feed_factory, creds=None):
    """One trading day. Returns the Trader."""
    today = clock.now().date()
    if today.weekday() >= 5 and not cfg.allow_weekend:
        out.say("Today is a weekend (%s). No trading. Nothing to do." % today.strftime("%A"))
        return None
    trader = Trader(cfg, clock, out)
    tokens = trader.start_day(kite)
    if tokens is None:
        return trader
    feed = feed_factory(trader)
    trader.feed = feed
    feed.start(tokens)
    out.say("Live price stream started. Waiting for %s India time entry (now %s)."
            % (cfg.entry_time.strftime("%H:%M"), clock.now().strftime("%H:%M:%S")))
    try:
        while True:
            clock.sleep(1.0)
            if trader.on_timer():
                break
    except KeyboardInterrupt:
        trader.stopping = True
        with trader.lock:
            try:
                trader.save_state()
            except Exception:
                pass
        st = trader.st["status"]
        out.say("Stopped by you (Ctrl+C). Status is %s. %s" % (
            st, "The OPEN trade stays saved. Start the script again to resume it." if st == "OPEN" else ""))
    finally:
        trader.stopping = True
        try:
            feed.stop()
        except Exception:
            pass
    return trader


def main():
    cfg = Config()
    clock = RealClock()
    print(BANNER % SCRIPT_VERSION, flush=True)
    try:
        os.makedirs(cfg.output_folder, exist_ok=True)
    except OSError as e:
        print("Cannot create/open the output folder: %s" % clean_ascii(e))
        return 1
    lock = SingleInstance(os.path.join(cfg.output_folder, cfg.lock_name))
    if not lock.acquire():
        print("Another copy of this script is already running (or the lock file in the output folder cannot be "
              "opened). Close this window; do NOT run two copies.")
        return 1
    out = Out(cfg, clock)
    code = 0
    try:
        today = clock.now().date()
        out.say("Starting. India time now %s." % clock.now().strftime("%H:%M:%S"))
        api_key, token = read_credentials(cfg, clock.now())
        out.secrets = [api_key, token]
        try:
            from kiteconnect import KiteConnect
        except ImportError:
            raise StopScript("The 'kiteconnect' package is not installed. Run: pip install kiteconnect")
        kite = KiteConnect(api_key=api_key)
        kite.set_access_token(token)
        try:
            kite.profile()
        except Exception as e:
            name = type(e).__name__
            if name in ("TokenException", "PermissionException"):
                raise StopScript("Kite rejected today's access token. Run kite_login_helper.py again, then restart.")
            raise StopScript("Could not reach Kite (%s). Check the internet and start again." % name)
        out.say("Kite login verified.")
        run_session(cfg, clock, out, kite, lambda tr: KiteFeed(api_key, token, tr))
        out.say("Done for today. You can close this window.")
    except StopScript as e:
        out.say("STOPPED: %s" % e)
        code = 2
    except Exception as e:
        out.err("main", e)
        out.say("UNEXPECTED ERROR - see %s. If a trade was open it is saved; start the script again." % cfg.error_log_name)
        code = 3
    finally:
        lock.release()
    return code


if __name__ == "__main__":
    sys.exit(main())