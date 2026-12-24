# Project 2: Volatility Regime Study

Does the market's fear level change how the Iron Condor performs? This project sorts the 153 trades from [Project 1](../project1-iron-condor-backtest/) by the level of India VIX at entry, and tests whether any group does meaningfully better.

**Result in one line:** every VIX group loses money, and the differences between groups are small enough to be pure chance. A VIX filter does not rescue the strategy.

## Method

1. Take India VIX (the market's expected volatility) for every trading day, 2022 to 2026.
2. For each trade, rank the entry-day VIX against the previous 252 trading days (about one year). This rank is the **IV Percentile**: 80 means VIX is higher than on 80% of days in the past year.
3. Sort trades into three equal-width buckets: **Low** (below 33.33), **Medium**, and **High** (66.67 and above).
4. Compare trade count, win rate, and net P&L per bucket, after all costs.
5. Test whether the gap between buckets is bigger than what luck alone would give.

Using a trailing window means each trade is ranked using only information known on that day, so there is no look-ahead.

## Results

| VIX bucket | Trades | Win rate (after costs) | Average net per trade | Total net P&L | Average entry VIX |
|------------|--------|------------------------|-----------------------|---------------|-------------------|
| Low | 67 | 34.3% | Rs -916 | Rs -61,401 | 11.49 |
| Medium | 31 | 12.9% | Rs -1,088 | Rs -33,715 | 13.23 |
| High | 55 | 25.5% | Rs -824 | Rs -45,343 | 16.81 |
| **All** | **153** | | | **Rs -140,459** | |

(The totals add to Project 1's net P&L; the Rs 1 difference is rounding.)

## Is the difference real?

The gap between the best bucket (High, Rs -824 per trade) and the worst (Medium, Rs -1,088) is about Rs 263 per trade. The standard error (the normal size of random wobble) is Rs 276. The ratio is **0.95**. A ratio below 2 means the gap could easily be luck.

## Conclusion

- No VIX bucket is profitable. Selling premium only in high-VIX or low-VIX conditions does not turn this strategy positive.
- The data does not show that VIX level matters for this strategy. The Medium bucket looks worst, but it has only 31 trades and the gap is within noise.
- The real problem is the one found in Project 1: trading costs are larger than the small edge before costs.

## Files

| File | What it is |
|------|------------|
| `volatility_regime_study.py` | Builds the IV Percentile, assigns buckets, and runs the comparison and significance test. |
| `outputs/india_vix_daily_2022_2026.csv` | Daily India VIX history used (1,218 trading days, 3 Jan 2022 to 2 Dec 2026). |
| `outputs/Project2_VolatilityRegimeStudy_Summary.xlsx` | Results workbook with the bucket tables and the significance check. |

## How to run

Set the file locations at the top of the script. It reads the Project 1 trade log and the VIX file. It needs `pandas`, `numpy` and `openpyxl`.

## Limitations

- Only 153 trades, split into three groups. Small groups produce noisy averages.
- Buckets use fixed cut-offs (33.33 and 66.67). Other cut-offs could give different groupings.
- Only one signal (VIX level) was tested. Other filters, such as trend or event days, were not.
