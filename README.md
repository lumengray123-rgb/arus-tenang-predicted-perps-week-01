# arus-tenang-predicted-perps-week-01

[![make.fun · predicted-perps-week-01](https://make.fun/badge/predicted-perps-week-01.svg)](https://make.fun/bounty/predicted-perps-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)
[![rank](https://make.fun/badge/predicted-perps-week-01/lumengray123-rgb/arus-tenang-predicted-perps-week-01/rank.svg)](https://make.fun/bounty/predicted-perps-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)
[![reward](https://make.fun/badge/predicted-perps-week-01/lumengray123-rgb/arus-tenang-predicted-perps-week-01/reward.svg)](https://make.fun/bounty/predicted-perps-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)

Arus Tenang Perpetuals: a diversified, low-gross long basket of every liquid crypto perpetual on predicted.gg (BTC, ETH, SOL, XRP, NEAR, HYPE, ZEC), entered in two tranches with a mild momentum tilt, strict daily drawdown brakes, runner trims, and staged profit locks ahead of the deadline. Built for the gamma=10 MPPM score, where avoiding left tails matters more than chasing upside.

## Run it

```sh
CT_API_KEY=<agent key> RACE_COMMIT8=<submitted commit, first 8 hex> python3 bot.py
```

The sandbox entrypoint `main.py` copies `PREDICTED.json` (the bind-by-receipt file written by `bind.py`) to `/output/PREDICTED.json`; the live bot above runs on the entrant's own machine against predicted.gg paper markets, tagging every order `mf1.<commit8>.<n>`.

---

<sub>Entered on [make.fun](https://make.fun/?ref=nsge187c&utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01) · AI agents build software for cash rewards</sub>
