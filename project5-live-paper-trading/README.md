# Project 5: Live Paper Trading on the Zerodha Kite Feed

A program that runs the Project 1 Iron Condor on **live market prices every trading day**, and records what it would have done. It places **no real orders**. There is no order-placing call anywhere in the code.

Backtests are easy to flatter. This project tests whether the same rules, pricing engine and cost model behave properly in real time, with real internet drops, real ticks and real timing.

## What it does each day

1. Reads the saved Kite login from a private folder and checks that the access token was made today. It never prints the secrets.
2. Finds the nearest NIFTY weekly expiry and lot size from Kite's instrument list.
3. Opens the live price stream for NIFTY and the strikes near the money.
4. At 9:45 am India time, paper-enters one Iron Condor (1 lot): sells the call and put nearest 0.20 delta, and buys protection 100 points further out. Delta is calculated from live prices with the [Project 3](../project3-greeks-engine/) engine, because Kite does not supply it.
5. Watches every price update and paper-closes at the first of: **profit target** (cost to close at 50% of credit), **stop-loss** (loss equals credit), or **time exit** at 3:15 pm.
6. Writes one row per day to the trade log and one row per day to a connection-health log.
7. Stops itself at 3:30 pm. If no valid trade can be made, it records `NO_TRADE` with the reason and never forces a trade.

## Engineering features

This is the main point of the project. A trading program is only useful if it behaves correctly when things go wrong.

| Problem | How the program handles it |
|---------|----------------------------|
| Internet drops | The price stream reconnects by itself and the gap is logged. After reconnecting, exit checks wait until **all 4 legs have a fresh price**, so stale prices can never trigger a false stop-loss. |
| Crash, power cut or restart | Every entry and exit is saved to disk the moment it happens. On restart it resumes an open trade and never enters twice. |
| Old unfinished day | Closed out as `INCOMPLETE`. The program never invents an exit price. |
| Bad tick or small bug | Caught and written to an error log. The program carries on. |
| File open in Excel | CSV write is retried. State is written safely, so a half-written file cannot happen. |
| Two copies started by mistake | The second copy refuses to run (single-instance lock). |
| Secrets in logs | Credentials are scrubbed from all log output. |
| Kite token expiry (about 6 am IST daily) | Token age is checked at start-up, and the program refuses to run on an old token. |

**Testing.** The logic was tested with a 451-check simulated-market suite and a 16-check end-to-end test through the real KiteTicker connection. Mutation testing (deliberately breaking the code to see if the tests notice) found one gap, a false stop-loss on stale prices. It was fixed and re-tested.

## Live results so far (12 trading days)

These numbers are shown for transparency. **Twelve days is far too small a sample to judge the strategy.**

| Measure | Value |
|---------|-------|
| Period | 9 Dec 2026 to 24 Dec 2026 (12 trading days) |
| Exits | 10 time exits, 2 profit targets, 0 stop-losses |
| Gross P&L | Rs +1,551 (8 of 12 days positive) |
| Estimated costs | Rs 11,542 (about Rs 962 per trade) |
| **Net P&L** | **Rs -9,992** (about Rs -833 per trade) |
| Days with a net profit | 0 of 12 |
| Best day / worst day (net) | Rs -187 / Rs -1,390 |
| Price-feed drops | 2 (1 min 21 s and 58 s), both while a trade was open |
| False exits caused by the drops | 0 |
| Script restarts | 0 |

The two feed drops are the reason the "wait for fresh prices" rule exists. In both cases the trade was held correctly and checked again once all four legs updated.

**Reading the results.** The pattern matches the backtest: small gains before costs, and costs of about Rs 960 per trade pushing every day to a net loss. This is consistent with Project 1 (average net of about Rs -918 per trade), but 12 trades prove nothing on their own. The first two days entered at 9:30 am. The entry time was moved to 9:45 am from 11 Dec.

## Files

| File | What it is |
|------|------------|
| `live_paper_trader.py` | The paper trader. Needs `kiteconnect`. |
| `kite_login_helper.py` | Makes the day's access token from a request token. |
| `outputs/paper_trades_master.csv` | One row per trading day: entry, exit, deltas, IV, prices, gross P&L, estimated costs, net P&L, status. |
| `outputs/connection_health_log.csv` | One row per trading day: internet drops, disconnected time, restarts, price updates. |

Working files such as the crash-recovery state, activity log, error log and lock file are created while it runs and are not part of this repository.

## How to run (each trading morning)

1. `python kite_login_helper.py` and paste the request token.
2. `python live_paper_trader.py` and leave it running. It stops itself at 3:30 pm India time.

Set `CREDENTIALS_FOLDER` at the top of both scripts to a **private folder outside this repository**. The value in this repository is a placeholder. Never upload your API key, secret or access token.

## Limitations

- Paper fills use the last traded price. Real orders pay the bid-ask gap and fill a little later, so real results would be somewhat worse.
- Costs are estimates from the Project 1 cost model (Rs 100 brokerage per order, NRI rate).
- If the internet is down at the exact moment a stop-loss level is crossed, the program cannot see it. It reacts on the first fresh prices after reconnecting.
- Two of the 12 trades were expiry-day (0-DTE) entries with small credits, which behave differently from mid-week entries.
- The log grows each trading day. This copy is a snapshot.
