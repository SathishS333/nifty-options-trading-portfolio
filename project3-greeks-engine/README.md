# Project 3: Greeks Engine

An options pricing and risk calculator written from scratch. It prices options with Black-Scholes, solves implied volatility from market prices, and computes all five Greeks. It was then tested on 1,224 real NIFTY option prices from the Project 1 trades.

**Result in one line:** every validation check passed, including an exact match against the independent `py_vollib` library and against the delta stored in the Project 1 trade log.

## What it does

| Function | Plain meaning |
|----------|---------------|
| Black-Scholes price | The fair value of a European call or put. |
| Implied volatility (IV) | The volatility that makes the formula price equal the real market price. Solved with Newton-Raphson, with a bisection fallback for safety. |
| Delta | How much the option price moves for a 1 point move in NIFTY. |
| Gamma | How fast delta itself changes. |
| Vega | Rupee change for a 1 volatility point move. |
| Theta | Rupee change per calendar day (time decay). |
| Rho | Rupee change for a 1% move in the interest rate. |

The core engine uses Python's `math` module only. `numpy` and `pandas` are used only by the test harness.

## Inputs and conventions

- **Time to expiry:** exact clock time from the trade timestamp to 15:30 on expiry day, divided by 365.
- **Risk-free rate:** the latest RBI 91-day T-bill cut-off yield on or before each trade date.
- **Dividend yield:** 0%.
- Volatility is not an input. It is solved from the market price.

## How it was validated

The test set is 1,224 real option prices: 153 trades × 4 legs × 2 moments (entry and exit). IV was solved for all 1,224 (100%).

| Check | What it proves | Result |
|-------|----------------|--------|
| Price round trip | Solving IV then re-pricing returns the original price | Largest difference 9.96e-11. PASS |
| IV vs `scipy` root finder | Solver agrees with a standard numerical method | Largest difference 6.1e-10. PASS |
| Price vs `scipy` formula | Pricing formula matches an independent implementation | Largest difference 5.5e-12. PASS |
| Delta, gamma, vega, theta, rho vs bump-and-reprice | Each Greek formula equals the real price change when the input is nudged | All PASS |
| Put-call parity | Call and put prices stay consistent | PASS |
| `py_vollib` library | Price, IV, delta, gamma, vega, theta and rho match an independent public library | All PASS, matching to about 10 decimal places or better |
| Greek ranges | Delta inside its limits, gamma and vega above zero | 0 rows broke a rule. PASS |
| Project 1 delta | Engine delta equals the delta stored in the Project 1 log for all 306 short legs at entry | Largest gap 0.00005 (rounding). PASS |
| Textbook example | S=42, K=40, r=10%, σ=20%, T=0.5 years gives call 4.7594 and put 0.8086 | PASS |

The bump-and-reprice check is the strongest one. It uses no Greek formula at all, so a mistake in a formula would show up as a disagreement.

## What the data shows

Average implied volatility was **12.7% at entry and 21.2% at exit**. The exit average is pulled up by stop-loss trades, where the market had moved sharply. IV was solved for 612 of 612 entry prices and 612 of 612 exit prices.

## Files

| File | What it is |
|------|------------|
| `greeks_engine.py` | The pricing and Greeks engine, plus the solver. Project 5 reuses it to find 0.20 delta strikes on live prices. |
| `outputs/greeks_validation_results.csv` | One row per option price (1,224 rows) with IV and all Greeks. |
| `outputs/Project3_GreeksEngine_Validation.xlsx` | Validation workbook: every check, its tolerance, its result, and notes. |

## How to run

Set the input and output locations at the top of the script, then run `python greeks_engine.py`. The test harness needs `pandas`, `numpy` and `openpyxl`. The `scipy` and `py_vollib` comparison checks run only if those libraries are installed.

## Limitations

- Black-Scholes assumes one constant volatility for all strikes. A volatility smile is visible in the data, so one flat volatility does not describe every strike.
- There is no official published Greeks value to compare against. Greeks are tested for internal consistency and against another library, not against an official answer.
- Exit prices at stop-loss or deep in the money can sit at or below intrinsic value because of bid-ask effects. Those rows are listed in the workbook, not forced.
- Deep in-the-money options carry almost no volatility information, so their IV is loosely pinned down even though the price round trip is exact.
