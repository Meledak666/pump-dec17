# pump-dec17

[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123/Meledak666/pump-dec17/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123/Meledak666/pump-dec17/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123)

Deterministic paper-trading bot for make.fun's pumpfun-replay/v2 harness
(Pump.fun 6H Paper Sprint, Dec 17). Python 3.13, standard library only;
`vendor/makefun_bot.py` is the kit's official bot shim.

## Strategy

Two tiers, both long-only, sized by the harness cap of 1% of a curve's real
quote reserves:

- **Core (born-big momentum).** Most pump.fun coins that ever graduate are
  born big: a large first buy lifts real reserves to tens of SOL within a few
  hundred slots. The bot buys once, up to 0.35 SOL, when a coin aged at most
  400 slots already holds 28–65 SOL of real reserves with buy-dominated flow
  (buy ratio ≥ 0.8, net inflow ≥ 0.3× reserves over a 400-slot window) and
  price still near its peak. Exits: +200% take-profit, −22% stop, 28%
  trailing stop once up 15%, flow-reversal or single-sell-shock exit,
  inactivity and max-hold time stops.
- **Filler (guardrail turnover).** Tiny 0.015 SOL trades on calm, established
  curves, at most one entry per 2500 slots and only while at most two
  positions are committed, so the ≥20 distinct-coin round-trip guardrail is
  met without blocking core slots or bleeding fees.

No averaging down and no pyramiding: in local replay both turned winners
into large losses when a curve dumped. Slippage tolerance is wide (3000 bps)
because tight guards mostly rejected eventual winners and delayed exits.

## Local validation

Measured with a local simulator mirroring the harness (2-slot latency, 1%
reserve cap, 5 positions, 125 bps curve fees per side, tx fees, persistent
self-impact) on the kit's 24-hour dev window, split into four 6-hour
quarters matching the final window length. The chosen configuration was
roughly break-even-to-negative on dev with high variance across quarters;
it is a variance-seeking entry, not a proven edge. See the strategy notes
in `main.py`.
