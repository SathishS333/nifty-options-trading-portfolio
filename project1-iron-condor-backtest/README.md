# Project 1: NIFTY Weekly Iron Condor Backtest

A cost-aware backtest of a short-premium options strategy on NIFTY 50 weekly options. It uses real minute-level option and spot data for about three years, with walk-forward validation of its main setting.

**Result in one line:** the strategy wins most trades before costs, but the edge is only about Rs 39 per trade, and trading costs of about Rs 957 per trade turn it into a net loss of Rs 140,460.

## The strategy

An Iron Condor sells one call and one put, and buys a further-out call and put as protection. It earns the premium if NIFTY stays inside a range.

| Rule | Setting |
|------|---------|
| Instrument | NIFTY weekly options, next-week expiry |
| Entry | First trading day after the previous expiry, at the 15:30 snapshot (or the last minute at or before 15:29) |
| Short strikes | Call and put with delta nearest 0.20 |
| Protection | Long call and long put 100 points beyond the short strikes |
| Size | 1 lot per trade (lot size follows the NSE table: 50, 25, 75, 65) |
| Profit target | Close when the cost to close is 50% of the credit received |
| Stop-loss | Close when the loss equals the credit received |
| Time exit | 15:15 on expiry day if neither exit has happened |

Exit decisions are checked every minute on the minute close price. Trades touching known bad-data days are skipped and written to a skipped-trades log instead of being guessed.

## Cost model

Applied to all 8 orders of every trade, using the rate in force on each date: brokerage (Rs 100 per order, Zerodha NRI rate), STT on option sales, NSE exchange charges, IPFT, SEBI fee, 18% GST, and stamp duty.

## Results (153 trades, entries 2 June 2023 to 13 May 2026)

| Measure | Value |
|---------|-------|
| Win rate before costs | 68.0% |
| Win rate after costs | 26.8% |
| Gross P&L | Rs +5,987 |
| Total costs | Rs 146,447 |
| **Net P&L** | **Rs -140,460** |
| Average gross P&L per trade | Rs 39 |
| Average cost per trade | Rs 957 |
| Maximum drawdown | Rs -140,718 |
| Worst single trade (net) | Rs -4,376 |

| Exit type | Trades | Total net P&L |
|-----------|--------|---------------|
| Profit target | 104 | Rs -13,955 |
| Stop-loss | 49 | Rs -126,505 |

Wins are small, because the profit target keeps only half the credit. Losses are large, because the stop-loss gives back the full credit. Brokerage is 84% of all costs.

## Walk-forward test

To check that the profit-target setting was not just tuned to fit the past, it was re-chosen each step using only earlier data, then applied to the next unseen year.

| Approach (test years 2024-2026) | Net P&L |
|----------------------------------|---------|
| Walk-forward (target picked from past data only) | Rs -108,802 |
| Fixed 50% target | Rs -111,887 |

The difference is Rs 3,085, which is 2.8% of the loss. That is no real difference. Every target (40%, 50%, 60%, 70%) lost money in every year, so tuning this one setting does not rescue the strategy.

## Does more size or a wider target help?

| Scenario | Net P&L | Win rate after costs |
|----------|---------|----------------------|
| 1 lot, 50% target (base) | Rs -140,460 | 27% |
| 2 lots, 50% target | Rs -136,488 | 53% |
| 3 lots, 50% target | Rs -132,515 | 67% |
| 1 lot, 70% target | Rs -143,583 | 39% |

More lots lift the win rate after costs, because the flat brokerage is spread over more size. The total loss shrinks only slightly, because statutory charges grow with lot size. A wider target adds stop-losses and makes the result worse.

## Conclusion

At these strikes and exit rules, this textbook Iron Condor does not earn enough before costs to survive realistic Indian brokerage and statutory charges. The result is reported as found, not tuned.

## Files

| File | What it is |
|------|------------|
| `ironcondor_backtest_nifty.py` | The backtester. It only reads data files and never changes them. |
| `outputs/ironcondor_trade_log_2023-06-01_2026-05-19.csv` | One row per trade: strikes, prices, exit reason, each cost, net P&L, margin. |
| `outputs/Project1_IronCondor_Backtest_Summary_WalkForward.xlsx` | Results workbook: summary, charts, scenarios, walk-forward, yearly view, full trade log, notes. |

## How to run

Set the file locations in the settings block at the top of the script, then run `python ironcondor_backtest_nifty.py`. It needs `pandas`, `numpy` and `openpyxl`. The inputs are an entry-Greeks file, the minute-level option files, a spot file and an expiry calendar. They are not included in this repository because of their size.

## Limitations

- Fills use the minute-close price. No bid-ask spread or slippage is modelled (the script has a slippage setting, which was left at 0 for the headline result).
- Intraday highs and lows are not used, so a stop level touched and reversed within one minute is not seen.
- The margin figure is an estimate (worst-case loss plus 2% exposure margin), not a broker's exact SPAN figure.
- Years differ in length and lot size, so rupee results across years are not directly comparable.
