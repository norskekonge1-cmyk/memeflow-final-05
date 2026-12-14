# MemeFlow | Which Solana pool deserves a closer look?

A pool can trade millions of dollars in a day without telling you what a particular liquidity provider earned. MemeFlow checks the pool, shows the evidence behind each result and tells you when the comparison is incomplete. It never connects a wallet or trades.

[Watch the narrated demo (2:58)](media/MemeFlow-Final-05.mp4) | [Captions](media/CAPTIONS.srt) | [Sample output](EXPECTED_FRESH_RUN.txt)

## Setup

Extract the ZIP first. In the directory containing `run.py`, use Python 3.11 (standard library only). On Windows, substitute `py -3.11` for `python` if needed. No install step, key or network access is required for the default run.

```sh
python -I -B -X utf8 run.py
```

Read the output in order. Each section answers a different question.

1. **Did a historical comparison change the pick?** At Solana slot `480989674` (13 Dec 2026, 11:23:18 UTC), ranking two executed swaps by gross market-maker fees and by swap volume picked the same pool, `Hz1EtXTG...`. Look for `NO_SELECTION_DELTA`. The run recomputes this from [two captured rows](evidence/matched_slot.json), not a fresh market quote.
2. **Can the price check change a verdict?** Seven fictional controls isolate the rule. Only `SYN-DISAGREE` moves from `ELIGIBLE` to `PRICE-DISPUTED`. Run the paired comparison below to see both sides.
3. **Can we rank the whole set?** In the five-row fictional screen, three rows resolve. One identity fails and another row lacks volume. The two rankings among eligible rows disagree, but `UNIVERSE_SELECTION WITHHELD` is the only defensible result for the full set. The final line says `current_selection=NOT_EMITTED`.

```sh
python -I -B -X utf8 memeflow.py demo --ablation
python -I -B -X utf8 verify_release.py
```

The verifier expects a clean extraction with no extra files. It checks the file manifest, exact offline output, paired comparison and **24 tests**. To run the suites separately:

```sh
python -I -B -X utf8 test_memeflow.py
python -I -B -X utf8 test_final.py
```

The 24 bundled tests (18 CLI, 6 integration) use fixtures and mocked transport. A separate, unbundled run of **57 mocked transport cases** returned one valid result and 56 explicit fallbacks without false success or crashes. Neither test set proves live availability.

## Optional live check (keyless)

```sh
python -I -B -X utf8 run.py --live --timeout 30
```

This requests a WIF price, one Raydium pool and its Solana account. The runner uses one mint, up to three API calls, no application retries and a timeout per request (default 30 seconds; range 1 to 30). It ignores any API key. No raw response is saved. If a provider rate-limits you, stop and try later.

- Mint: `EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm`
- Pool: `EP2ib6dYdEeqD8MfE2ezHCxX3kP3K2eLKkirfPm5eyMx`

**What happened on 14 Dec 2026?** The [recorded live run](evidence/LIVE_RUN.json) finished successfully. CoinGecko's WIF price at 08:32:47 UTC differed from the venue price by 0.012%. Solana confirmed the pool at finalized slot 481343873. The price check passed, but the pool was **NOT-ELIGIBLE** with and without that check. No pool was selected. Venue price time and slot block time were unavailable. The receipt binds the nine files used in the execution, not the entire ZIP. Its output reflects the combined terminal capture; the error stream was not measured separately.

**Independent source check, 14 Dec 2026.** A [separate check of these endpoints](evidence/PUBLIC_SOURCE_PROOF.json) returned the requested WIF and wrapped SOL mints on the Raydium account at finalized slot `481339954`. The venue gave no fee percentage or source price timestamp. Missing does not mean zero. These reads were sequential, not a synchronized quote or a run of this release.

On success, the output includes the CoinGecko price and update time, venue price, and account slot. Look for `live_status=OK`. Check the evidence labels and the `PAIR` line, not just the exit code. A successful request is not proof of a fresh price. Treat a missing price or unverified timestamp as unresolved. On a handled read failure, `LIVE_UNAVAILABLE` and `FALLBACK CAPTURED-HISTORICAL` identify a replay, **not** a live result. The fallback can exit zero without emitting a current decision.

For another Raydium V4 pool, use `memeflow.py live --mint MINT --pool POOL --rpc` with the actual addresses. `memeflow.py screen --mint MINT` inspects only the first page of token pools. Both explicitly request current data. These lower-level commands also work without a key; [.env.example](.env.example) documents the optional environment variable and is not auto-loaded.

## How CoinGecko API is used

[Powered by CoinGecko](https://www.coingecko.com/en/api/) | [On-chain data provided by GeckoTerminal](https://www.geckoterminal.com)

CoinGecko's `/api/v3/simple/token_price/solana` supplies the token's USD reference and update time. GeckoTerminal's `/api/v2/networks/solana/pools/{address}` supplies the venue price, pool identities, reserves, volume, activity and creation time. These are related services, not independent price witnesses.

A pool must clear **all four** floors: $10,000 in reserve, $50,000 of volume over 24 hours, 1,000 transactions over 24 hours and 24 hours of age. The price check then asks whether the reference supports the venue price used to value reserves.

| Reference | Interpretation |
|---|---|
| Within 5% | `CORROBORATED`. Keep the baseline class. |
| Plausible difference above 5% | `DISAGREEMENT`. An otherwise eligible pool becomes `PRICE-DISPUTED`. |
| Missing, over 60 minutes old, over 5 minutes in the future, or implausibly scaled | Do not count this as corroboration. In the control cases, the baseline class stands. A passing floor alone is not confirmation. The keyless live runner falls back when the reference is missing or unusable. |

[Historical WIF comparison](docs/REAL_WIF_DECISION.md): on 12 Dec the 0.017401% difference corroborated the price, but the same pool passed with or without the reference. The label changed. The decision did not.

## How Solana is used

The keyless run requests finalized commitment. The live path compares the requested pool and base mint with the venue response. A separate [Solana getAccountInfo](https://solana.com/docs/rpc/http/getaccountinfo) read reports the pool's owner program, executable flag and decoded data length. The adapter requires the Raydium V4 program owner, a non-executable 752-byte account and the correct 32-byte base and quote mints at offsets 400 and 432. It prints the finalized slot. Receipt time is not the block time, and market prices are not slot-synchronized.

The historical comparison uses derived [Solana transaction](https://solana.com/docs/rpc/http/gettransaction) fields, transaction signatures and market observations from the same slot. The offline run checks that the two documented vault balances moved in opposite directions, fee components sum correctly, and the arithmetic matches:

```text
gross market-maker fee in USD = (mm_fee / amount_in) * matched swap volume in USD
```

That component excludes protocol, host and limit-order fees. The captured rows include source hashes, not raw provider payloads. Replay checks local consistency; it does not independently re-fetch or authenticate every original receipt. Neither a single fill nor a pool's daily volume establishes an individual LP's fee share, net profit or a better selection strategy.

## Universe coverage and selection

A measured zero is a value. A missing required field (`REFUSED_FIELD`) or bad identity (`REFUSED_IDENTITY`) is not. Rejected rows have no verdict. For the same eligible subset, the candidate ranks by reserve with volume as tie-breaker; the comparison ranks by 24-hour volume. An incomplete or non-unique set cannot support a whole-universe winner. The first page of a public API is not a complete universe.

## What was built from 1 Dec 2026 onward

| December 2026 | Integration work |
|---|---|
| 6-7 | Same-mint Solana pool screen, four floors, CoinGecko reference and paired comparison. |
| 8-11 | Separate missing, stale and unusable readings from disagreement. Trace individual fee components to finalized transactions. |
| 12 | Record the WIF comparison and ship synthetic controls that demonstrate what would change a verdict. |
| 13 | Compare a fixed set of pools with explicit coverage, then test a two-pool historical comparison in one slot. |
| 14 | Bring the offline checks and an opt-in live read under one command, with an explicit historical fallback. |

## Screenshots

The first two images are archived inspection views. This release runs in a terminal. The archived UI inset at 1:27 in the video shows an earlier test count; the release check at 2:25 covers the current 24 tests.

### Inspection: 21 events, no defensible recommendation

![Pool inspection with an empty shortlist](screenshots/01-inspection-overview.png)

### Trace: one finalized swap and its market context

![Solana receipt and CoinGecko volume displayed separately](screenshots/02-solana-coingecko-trace.png)

[Powered by CoinGecko API](https://www.coingecko.com/en/api/). Slot `478276943` is a different example from the default replay. The daily candle gives context, not a denominator for the fee on one swap.

### Verification: 18 CLI tests and 6 integration tests

![Test commands and results from the release demo](screenshots/04-offline-tests.png)
