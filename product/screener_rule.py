#!/usr/bin/env python3
"""Published eligibility rule over fixture snapshots -- reuse, not reinvent.

From R2/DEMO/README.md: Eligible = ALL four floors pass (AND combination, as published),
evaluated on the dated GeckoTerminal snapshot:
  reserve_in_usd >= 10,000
  h24_volume_usd >= 50,000
  h24_transactions >= 1,000
  pool_age_hours >= 24

Selection among eligible pools: highest reserve_in_usd, tie-break h24 volume.
A pool verdict is a snapshot property of a pool, never a property of the token.

Audit note 2026-12-07 (product/AUDIT_AND_DISCREPANCIES.md D2): an earlier draft of this
docstring said "OR combination", contradicting the published source; the implementation was
always AND (all_pass) and is unchanged.
"""

from dataclasses import dataclass
from typing import Optional

RESERVE_FLOOR = 10_000.0
VOLUME_FLOOR = 50_000.0
TXNS_FLOOR = 1_000
AGE_FLOOR = 24.0


@dataclass(frozen=True)
class PoolSnapshot:
    address: str
    dex: str
    reserve_in_usd: float
    h24_volume_usd: float
    h24_transactions: int
    base_token_price_usd: Optional[float]
    pool_age_hours: float


@dataclass(frozen=True)
class FloorCheck:
    reserve_ok: bool
    volume_ok: bool
    txns_ok: bool
    age_ok: bool

    def all_pass(self) -> bool:
        return self.reserve_ok and self.volume_ok and self.txns_ok and self.age_ok


@dataclass(frozen=True)
class PoolVerdict:
    pool: PoolSnapshot
    floor_check: FloorCheck
    eligible: bool
    # distances are always recomputed in __post_init__ from the floors, never hand-set
    distance_reserve: float = 0.0
    distance_volume: float = 0.0
    distance_txns: int = 0
    distance_age: float = 0.0

    def __post_init__(self):
        object.__setattr__(self, 'distance_reserve', self.pool.reserve_in_usd - RESERVE_FLOOR)
        object.__setattr__(self, 'distance_volume', self.pool.h24_volume_usd - VOLUME_FLOOR)
        object.__setattr__(self, 'distance_txns', self.pool.h24_transactions - TXNS_FLOOR)
        object.__setattr__(self, 'distance_age', self.pool.pool_age_hours - AGE_FLOOR)


def check_floors(pool: PoolSnapshot) -> FloorCheck:
    return FloorCheck(
        reserve_ok=pool.reserve_in_usd >= RESERVE_FLOOR,
        volume_ok=pool.h24_volume_usd >= VOLUME_FLOOR,
        txns_ok=pool.h24_transactions >= TXNS_FLOOR,
        age_ok=pool.pool_age_hours >= AGE_FLOOR,
    )


def evaluate_pool(pool: PoolSnapshot) -> PoolVerdict:
    fc = check_floors(pool)
    return PoolVerdict(pool=pool, floor_check=fc, eligible=fc.all_pass())


def select_verdict_pool(verdicts: list[PoolVerdict]) -> Optional[PoolVerdict]:
    """Select the verdict pool per published rule: highest reserve, tie-break volume."""
    eligible = [v for v in verdicts if v.eligible]
    if eligible:
        return max(eligible, key=lambda v: (v.pool.reserve_in_usd, v.pool.h24_volume_usd))
    # No eligible pool: deepest evaluated pool as "deepest candidate"
    if verdicts:
        return max(verdicts, key=lambda v: v.pool.reserve_in_usd)
    return None


def format_verdict_line(fixture_id: str, pool_verdict: PoolVerdict, verdict_class: str,
                        cg_state: str, cg_reason: str,
                        floor_status: str, evidence_label: str) -> str:
    """Format the frozen decision-line shape.

    verdict_class is passed explicitly because the CoinGecko cross-check can move a floor-passing
    pool from ELIGIBLE to PRICE-DISPUTED; deriving it from floor-pass alone would make the
    F04 decision-relevant pair unprintable (product/AUDIT_AND_DISCREPANCIES.md D3).
    """
    pool = pool_verdict.pool
    return (f"DECISION {fixture_id} | pool {pool.address[:8]}...{pool.address[-4:]} {pool.dex} | "
            f"verdict={verdict_class} | "
            f"cg={cg_state}/{cg_reason} | floor={floor_status} | evidence={evidence_label}")


def format_json_output(fixture_id: str, pool_verdict: PoolVerdict, verdict_class: str,
                       cg_state: str, cg_reason: str,
                       floor_status: str, evidence_label: str) -> dict:
    """Stable JSON schema for --json output."""
    pool = pool_verdict.pool
    return {
        "fixture_id": fixture_id,
        "pool": {
            "address": pool.address,
            "short_address": pool.address[:8] + "..." + pool.address[-4:],
            "dex": pool.dex,
            "reserve_in_usd": pool.reserve_in_usd,
            "h24_volume_usd": pool.h24_volume_usd,
            "h24_transactions": pool.h24_transactions,
            "base_token_price_usd": pool.base_token_price_usd,
            "pool_age_hours": pool.pool_age_hours,
        },
        "verdict_class": verdict_class,
        "cg_state": cg_state,
        "cg_reason": cg_reason,
        "floor_status": floor_status,
        "evidence_label": evidence_label,
        "floor_check": {
            "reserve_ok": pool_verdict.floor_check.reserve_ok,
            "volume_ok": pool_verdict.floor_check.volume_ok,
            "txns_ok": pool_verdict.floor_check.txns_ok,
            "age_ok": pool_verdict.floor_check.age_ok,
        },
        "distances": {
            "reserve": pool_verdict.distance_reserve,
            "volume": pool_verdict.distance_volume,
            "txns": pool_verdict.distance_txns,
            "age": pool_verdict.distance_age,
        }
    }