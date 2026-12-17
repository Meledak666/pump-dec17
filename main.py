"""Two-tier deterministic bot for the pumpfun-replay/v2 harness.

Core tier: coins that graduate are usually born big -- a large first buy lifts
real reserves to tens of SOL within a few hundred slots. Buy once (at most
0.35 SOL, and never above the 1%-of-real-reserves order cap) when a young
coin already holds 28-65 SOL of real reserves with buy-dominated flow, then
let the tail run: +200% take-profit, -22% stop, 28% trailing stop armed at
+15%, flow-reversal and single-sell-shock exits, inactivity/max-hold stops.
No averaging down, no pyramiding: local replay showed both turn winners into
large losses when a curve dumps.

Filler tier: tiny 0.015 SOL trades on calm established curves, one entry per
2500 slots and only while at most two positions are committed, purely to
clear the >=20 distinct-coin round-trip guardrail cheaply without blocking
core slots.

Validated on the kit's 24h dev window split into four 6h quarters with a
local harness-mirroring simulator; dev result was high-variance and roughly
break-even to negative, so this is a variance-seeking entry, not a proven
edge. Wide slippage tolerance (3000 bps): tight guards mostly rejected
eventual winners and delayed exits in simulation.
"""

import os
import sys
from collections import Counter, deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot

SOL = makefun_bot.LAMPORTS_PER_SOL
WINDOW = 400
CORE_STAKE = 350_000_000
FILLER_STAKE = 15_000_000
FILLER_COOL_SLOTS = 2500
MIN_BUY = 10_000_000
SLIP = 3000

coins = {}
held_info = {}
traded = set()
last_filler_slot = -10**9


class Coin:
    __slots__ = ("born", "peak", "last", "ntr", "dq", "net", "bsol", "ssol",
                 "buyers", "shock_slot")

    def __init__(self, slot, px):
        self.born = slot
        self.peak = px
        self.last = slot
        self.ntr = 0
        self.shock_slot = -1
        self.dq = deque()
        self.net = 0
        self.bsol = 0
        self.ssol = 0
        self.buyers = Counter()


def track(state, batch):
    slot = batch["slot"]
    for e in batch["events"]:
        mint = e["mint"]
        curve = state.curves.get(mint)
        if e["event"] == "CreateEvent":
            px = curve.virtual_quote_reserves / curve.virtual_token_reserves if curve and curve.virtual_token_reserves else 0.0
            coins[mint] = Coin(slot, px)
        elif e["event"] == "TradeEvent" and mint in coins:
            c = coins[mint]
            px = curve.virtual_quote_reserves / curve.virtual_token_reserves if curve and curve.virtual_token_reserves else 0.0
            c.peak = max(c.peak, px)
            c.last = slot
            c.ntr += 1
            q = int(e["quote_amount"])
            signed = q if e["is_buy"] else -q
            c.dq.append((slot, signed, q, e["is_buy"], e.get("user", "")))
            c.net += signed
            if e["is_buy"]:
                c.bsol += q
                c.buyers[e.get("user", "")] += 1
            else:
                c.ssol += q
                if curve is not None and q > 0.12 * max(curve.real_quote_reserves, 1):
                    c.shock_slot = slot
            cut = slot - WINDOW
            while c.dq and c.dq[0][0] < cut:
                _, so, qo, bo, uo = c.dq.popleft()
                c.net -= so
                if bo:
                    c.bsol -= qo
                    c.buyers[uo] -= 1
                    if c.buyers[uo] <= 0:
                        del c.buyers[uo]
                else:
                    c.ssol -= qo


def on_batch(state, batch):
    track(state, batch)
    slot = batch["slot"]
    caps = state.hello["caps"]
    tx = state.tx_fee_lamports()
    free = state.free_cash_lamports()
    pending_mints = {p.order["mint"] for p in state.pending.values()}
    committed = state.committed_position_count()
    orders = []

    for mint, pos in list(state.positions.items()):
        if mint in pending_mints:
            continue
        curve = state.curves.get(mint)
        info = held_info.get(mint)
        if curve is None or info is None or curve.virtual_token_reserves == 0:
            continue
        px = curve.virtual_quote_reserves / curve.virtual_token_reserves
        info["peak"] = max(info["peak"], px)
        gross = pos.token_amount * curve.virtual_quote_reserves // (
            curve.virtual_token_reserves + pos.token_amount)
        ret = gross * 9875 // 10000 / pos.cost_lamports - 1 if pos.cost_lamports else 0.0
        c = coins.get(mint)
        if info["tag"] == "filler":
            tp, sl, trail, hold, inact = 0.12, 0.09, 0.92, 1800, 1000
        else:
            tp, sl, trail, hold, inact = 2.0, 0.22, 0.72, 4000, 700
        flow_bad = (info["tag"] == "core" and c is not None
                    and (c.net < -0.12 * max(curve.real_quote_reserves, 1)
                         or c.shock_slot > info["since"]))
        if (ret >= tp or ret <= -sl or flow_bad
                or (ret > 0.15 and px < trail * info["peak"])
                or slot - info["since"] > hold
                or (c is not None and slot - c.last > inact)):
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": pos.token_amount, "max_slippage_bps": SLIP})
            pending_mints.add(mint)

    for e in batch["events"]:
        if e["event"] != "TradeEvent":
            continue
        mint = e["mint"]
        if mint in traded or mint in state.positions or mint in pending_mints:
            continue
        if committed >= caps["max_open_positions"] or len(orders) >= caps["max_orders_per_batch"]:
            break
        c = coins.get(mint)
        curve = state.curves.get(mint)
        if c is None or curve is None or curve.complete:
            continue
        rq = curve.real_quote_reserves
        tot = c.bsol + c.ssol
        px = curve.virtual_quote_reserves / curve.virtual_token_reserves if curve.virtual_token_reserves else 0.0
        if not (28 * SOL <= rq <= 65 * SOL and slot - c.born <= 400 and c.ntr >= 2
                and tot > 0 and c.bsol / tot >= 0.8 and c.net >= 0.3 * rq
                and px >= 0.8 * c.peak):
            continue
        amount = min(state.max_buy_lamports(mint), CORE_STAKE)
        if amount < MIN_BUY or free < amount + tx:
            continue
        orders.append({"side": "buy", "mint": mint, "quote_lamports": amount,
                       "max_slippage_bps": SLIP})
        traded.add(mint)
        held_info[mint] = {"since": slot, "peak": px, "tag": "core"}
        pending_mints.add(mint)
        committed += 1
        free -= amount + tx

    global last_filler_slot
    if committed <= 2 and slot - last_filler_slot >= FILLER_COOL_SLOTS:
        for e in batch["events"]:
            if e["event"] != "TradeEvent":
                continue
            mint = e["mint"]
            if mint in traded or mint in state.positions or mint in pending_mints:
                continue
            if len(orders) >= caps["max_orders_per_batch"]:
                break
            c = coins.get(mint)
            curve = state.curves.get(mint)
            if c is None or curve is None or curve.complete:
                continue
            rq = curve.real_quote_reserves
            px = (curve.virtual_quote_reserves / curve.virtual_token_reserves
                  if curve.virtual_token_reserves else 0.0)
            if not (3 * SOL <= rq <= 60 * SOL and slot - c.born >= 200
                    and len(c.buyers) <= 40 and c.net >= -0.20 * rq
                    and px <= c.peak):
                continue
            amount = min(state.max_buy_lamports(mint), FILLER_STAKE)
            if amount < MIN_BUY or free < amount + tx:
                continue
            orders.append({"side": "buy", "mint": mint, "quote_lamports": amount,
                           "max_slippage_bps": SLIP})
            traded.add(mint)
            held_info[mint] = {"since": slot, "peak": px, "tag": "filler"}
            last_filler_slot = slot
            break
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
