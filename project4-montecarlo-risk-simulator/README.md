# Project 4: Monte Carlo Risk Simulator

How much capital would the Project 1 strategy have needed to survive, and how bad could the dips have been if the trades had come in a different order? This project answers that by reshuffling the real trade results 5,000 times.

**Result in one line:** about Rs 2,24,000 of capital was enough to open every trade in 99% of reshuffles, and the account ends at the same loss no matter how the trades are ordered.

## Method

1. Take the net P&L of the 153 real trades from Project 1.
2. Shuffle their order randomly, 5,000 times (fixed random seed 42, so results can be repeated).
3. For each shuffle, run a pretend account starting with Rs 3,00,000. Add each trade's P&L in turn, and block margin for each trade.
4. Record the worst drawdown, the lowest balance, whether a trade could not be opened for lack of margin, and the longest losing streak.

Starting capital of Rs 3,00,000 is about 33% above the worst-case capital need found in the results.

## Results

| Measure | Value |
|---------|-------|
| Shuffles run | 5,000 |
| Final capital (identical in every shuffle) | Rs 1,59,540 |
| Worst drawdown, real trade order | Rs 1,40,718 |
| Worst drawdown, median shuffle | Rs 1,40,488 |
| Worst drawdown, 95th percentile | Rs 1,41,106 |
| Worst drawdown, worst shuffle | Rs 1,42,460 |
| Shuffles where the worst drawdown was no worse than the real order's | 77.2% |
| Shuffles where capital hit zero | 0 |
| Shuffles where a trade was blocked for lack of margin | 0 |
| Longest losing streak, typical shuffle | 12 trades |
| Longest losing streak, worst shuffle | 33 trades |
| Largest single-trade margin | Rs 83,896 |

**Capital needed to open every trade:**

| Confidence | Capital needed |
|------------|----------------|
| 90% of shuffles | Rs 2,22,883 |
| 95% of shuffles | Rs 2,23,647 |
| 99% of shuffles | Rs 2,24,473 |
| Every shuffle | Rs 2,25,658 |

## How to read this

- **The final result does not depend on order.** Every shuffle ends at Rs 1,59,540, because the trades add up to a total loss of Rs 1,40,460. Shuffling changes how deep and how early the dips are. It cannot change the total.
- **The real order was close to typical.** Its worst drawdown (Rs 1,40,718) is within Rs 230 of the median shuffle. About 77% of shuffles did no worse, so the real history was slightly unlucky, not unusually so.
- **A drawdown this large is a certainty, not a risk.** The worst dip is close to the total loss, because the strategy loses steadily. This simulator measures the pain of a losing strategy. It is not evidence that the strategy is safe.

## Files

| File | What it is |
|------|------------|
| `montecarlo_risk_simulator.py` | The simulator. Reads the Project 1 trade log and writes results. |
| `outputs/montecarlo_simulation_results.csv` | One row per shuffle (5,000 rows) with drawdown, lowest balance, losing streak and capital needed. |
| `outputs/Project4_RiskSimulator_Summary.xlsx` | Results workbook with the summary tables and conclusion. |

## How to run

Set the trade-log location and the settings at the top of the script (starting capital, number of shuffles, seed). It needs `numpy`, `pandas` and `openpyxl`.

## Limitations

- Shuffling assumes trades are independent of each other. Real losses can cluster in volatile periods, and a shuffle breaks that clustering.
- Margin is the Project 1 estimate (worst-case loss plus 2% exposure margin). Real broker margin changes daily.
- Only the 153 historical trades are used. The future can contain trades worse than any in the sample.
