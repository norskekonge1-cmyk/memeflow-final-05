# Historical CoinGecko decision display (minimal derived media)

**Source attribution for this display:** [Powered by CoinGecko](https://www.coingecko.com/en/api/) · [On-chain data provided by GeckoTerminal](https://www.geckoterminal.com).

On **2026-12-12**, MemeFlow's frozen rule resolved one WIF/Raydium pool observation as **CORROBORATED**, divergence **0.017401%** against the 5% threshold. The price-derived reserve floor was accepted (`accept_reserve_floor=true`).

| Frozen comparison | Result |
|---|---|
| Verdict with the CoinGecko reference | **ELIGIBLE** |
| Verdict without the reference | **ELIGIBLE** |
| Selected pool | `EP2ib6dY…eyMx` — unchanged |
| Predeclared outcome | **NULL_DELTA** |

The corroboration label and reserve-floor acceptance moved; the verdict class and selected pool did not. This is a null decision delta, not a better-pool, yield, income, recurrence or independent-market-confirmation claim. CoinGecko's market API and GeckoTerminal are related data sources, not independent third-party confirmation of each other.

This is a minimal historical own-app media display, not a raw response, replay fixture, current quote, or static market dataset. The CLI requests current data only in explicit live mode (run.py --live, memeflow.py live or memeflow.py screen --mint); no captured response body is included in this candidate.
