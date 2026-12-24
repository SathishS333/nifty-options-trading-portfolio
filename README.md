# NIFTY Options Trading Portfolio

Five connected Python projects that test one options-selling idea honestly, from historical backtest to live paper trading. Everything uses real NIFTY 50 data, real Indian trading costs, and checks of its own results.

The main finding is a negative one, and it is the point of the work. A textbook weekly Iron Condor on NIFTY makes a small profit before costs, and the costs take all of it. Each project below is a different way of proving that carefully, and of showing what a trader would need to know before risking money.

## The five projects

| # | Project | Question it answers | Key result |
|---|---------|---------------------|------------|
| 1 | [Iron Condor backtest](project1-iron-condor-backtest/) | Would this strategy have made money after real costs? | 153 trades, net **Rs -140,460**. Wins 68% of trades before costs, 27% after. |
| 2 | [Volatility regime study](project2-volatility-regime-study/) | Does the level of India VIX change the result? | Every VIX bucket loses. The gap between buckets is within statistical noise. |
| 3 | [Greeks engine](project3-greeks-engine/) | Can I price options and measure risk correctly, from scratch? | Black-Scholes engine built from scratch. 1,224 real option prices, every check passed. |
| 4 | [Monte Carlo risk simulator](project4-montecarlo-risk-simulator/) | How much capital would this strategy need to survive? | 5,000 reshuffles of the trade order. About Rs 224,000 needed to open every trade in 99% of them. |
| 5 | [Live paper trading](project5-live-paper-trading/) | Does the same rule-set behave sensibly on a live market feed? | 12 live trading days on the real Zerodha Kite feed, no real orders. Handled two internet drops with no false exits. |

## How the projects connect

1. **Project 1** produces the trade log: every trade, every leg, every cost.
2. **Projects 2, 3 and 4** each take that trade log and examine it from a different side: market regime (2), pricing correctness (3), and capital risk (4).
3. **Project 5** reuses the Project 1 rules and the Project 3 pricing engine on a live data feed, to see how the idea behaves outside a backtest.

## What this portfolio shows

- **Cost-aware testing.** Brokerage, STT, exchange charges, SEBI fees, GST, stamp duty and IPFT are applied to every order at the rate that applied on that date.
- **Honest validation.** Walk-forward testing, significance checks, independent cross-checks against another library, and results that are reported even when they are negative.
- **Pricing and risk fundamentals.** Black-Scholes pricing, implied volatility, all five Greeks, drawdown, margin, and capital sizing.
- **Reliable live systems.** Automatic reconnection, crash recovery, and a rule that the system never invents a price when data is missing.

## Repository layout

```
nifty-options-trading-portfolio/
├── project1-iron-condor-backtest/        script + outputs/
├── project2-volatility-regime-study/     script + outputs/
├── project3-greeks-engine/               script + outputs/
├── project4-montecarlo-risk-simulator/   script + outputs/
└── project5-live-paper-trading/          scripts + outputs/
```

Each project folder has its own README with the method, the results and the limits. The `outputs/` folder holds the real result files (CSV and Excel) produced by that project's script.

## Honest limitations

- Backtest and paper fills use the last traded price. No bid-ask spread or slippage is modelled, so real results would be somewhat worse.
- Costs come from published fee schedules, not from a broker statement.
- The raw minute-level market data used by Projects 1 to 3 is large and is not included in this repository.
- Project 5 covers only 12 trading days. That is far too few to judge the strategy, and it is shown for transparency.
- This is a learning and demonstration project. It is not investment advice.

## Running the scripts

Each script keeps its file locations in a settings block at the top (for example `TRADE_LOG_CSV` or `OUTPUT_DIR`). They currently point to the author's own folder layout. Change them to your own paths before running. Project 5 also needs your own Zerodha Kite API access. Never share or upload your API key, secret or access token.

Main libraries: `pandas`, `numpy`, `scipy`, `openpyxl`, and `kiteconnect` for Project 5.
