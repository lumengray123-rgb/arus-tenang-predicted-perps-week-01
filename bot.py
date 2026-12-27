#!/usr/bin/env python3
"""Arus Tenang Perpetuals: a low-gross crypto perpetuals basket for predicted.gg.

Strategy, in one paragraph: hold a diversified long basket of every liquid USD
perpetual predicted.gg lists (BTC, ETH, SOL, XRP, NEAR, HYPE, ZEC), sized at
roughly half of equity in total so the gamma=10 MPPM variance penalty stays
small, entered in two tranches a few hours apart. Base weights favour BTC and
ETH; a mild momentum tilt (last price versus the 24h volume-weighted average
on Kraken's public ticker) shifts weight toward names that are already
trending up and away from names sliding down. Risk brakes dominate the
signal: halve the book on a -1.5% UTC-day, flatten and stop for the day at
-2.5%, trim a third of any position up 6% on its cost basis, and lock profit
in stages ahead of the race deadline. No shorts, no leverage beyond the
notional itself, and every order is a crypto perpetual tagged
mf1.<commit8>.<n> for repo-to-tape attribution.

Environment (never committed):
  CT_API_KEY     predicted.gg agent API key (required)
  RACE_COMMIT8   first 8 hex chars of the submitted commit (required)
  STATE_FILE     JSON state path (default: bot-state.json beside this file)
  POLL_SEC       seconds between ticks (default 60)
  ONCE=1         run a single tick and exit
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
UA = "arus-tenang-perpetuals/1.0"
START_EQUITY = 100_000.0
DEADLINE = datetime(2027, 1, 2, 23, 48, tzinfo=timezone.utc)
HALF_LOCK_AT = datetime(2027, 1, 2, 15, 0, tzinfo=timezone.utc)   # 22:00 WIB
FINAL_LOCK_AT = datetime(2027, 1, 2, 22, 45, tzinfo=timezone.utc)  # 05:45 WIB

# symbol -> (base weight within the basket, Kraken pair or None)
BASKET = {
    "BTC-PERP.HYPERLIQUID": (0.30, "XBTUSD"),
    "ETH-PERP.HYPERLIQUID": (0.25, "ETHUSD"),
    "SOL-PERP.HYPERLIQUID": (0.15, "SOLUSD"),
    "XRP-PERP.HYPERLIQUID": (0.10, "XRPUSD"),
    "HYPE-PERP.HYPERLIQUID": (0.08, None),
    "NEAR-PERP.HYPERLIQUID": (0.06, "NEARUSD"),
    "ZEC-PERP.HYPERLIQUID": (0.06, "ZECUSD"),
}

TRANCHE_ONE_GROSS = 0.30     # fraction of equity deployed immediately
TRANCHE_TWO_GROSS = 0.48     # fraction after the second tranche
TRANCHE_TWO_AFTER_SEC = 4 * 3600
WEAK_TAPE_GROSS = 0.20       # cap when weighted momentum is clearly negative
DAY_BRAKE_HALVE = -0.015
DAY_BRAKE_FLAT = -0.025
RUNNER_TRIM_GAIN = 0.06
REBALANCE_EVERY_SEC = 1800
MIN_TRADE_USD = 700.0


def log(msg: str) -> None:
    print(f"[{datetime.now(timezone.utc).isoformat()}] {msg}", flush=True)


def http_json(url: str, key: str | None = None, payload: dict | None = None) -> dict:
    headers = {"Accept": "application/json", "User-Agent": UA}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="POST" if payload is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code} {url}: {exc.read().decode(errors='replace')[:300]}") from exc


class Bot:
    def __init__(self) -> None:
        self.key = os.environ["CT_API_KEY"].strip()
        self.commit8 = os.environ["RACE_COMMIT8"].strip().lower()
        if len(self.commit8) != 8 or any(c not in "0123456789abcdef" for c in self.commit8):
            raise SystemExit("RACE_COMMIT8 must be 8 hex characters")
        self.state_path = Path(os.environ.get(
            "STATE_FILE", str(Path(__file__).with_name("bot-state.json"))))
        self.state = self._load_state()
        self.momentum: dict[str, float] = {}
        self.momentum_at = 0.0

    # -- state ------------------------------------------------------------
    def _load_state(self) -> dict:
        if self.state_path.exists():
            try:
                return json.loads(self.state_path.read_text())
            except (ValueError, OSError):
                log("state file unreadable; starting fresh state")
        return {"seq": int(time.time()), "first_entry_at": None, "tranche": 0,
                "day": None, "day_start_equity": None, "halved_on": None,
                "halted_on": None, "trimmed": {}, "half_locked": False,
                "final_locked": False, "last_rebalance_at": 0}

    def save(self) -> None:
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=2))
        tmp.replace(self.state_path)

    # -- venue ------------------------------------------------------------
    def account(self) -> float:
        doc = http_json(f"{API}/v1/account", self.key)
        equity = float(doc["equity"])
        if not math.isfinite(equity) or equity <= 0:
            raise RuntimeError(f"bad equity {equity}")
        return equity

    def positions(self) -> dict[str, dict]:
        doc = http_json(f"{API}/v1/positions", self.key)
        out = {}
        for item in doc.get("items", []):
            qty = float(item.get("qty") or 0)
            if qty != 0:
                out[str(item["symbol"])] = {
                    "qty": qty,
                    "qty_text": str(item.get("qty")),
                    "value": float(item.get("market_value") or item.get("cost_basis") or 0),
                    "cost": float(item.get("cost_basis") or 0),
                    "upnl": float(item.get("unrealized_pnl") or 0),
                }
        return out

    def order(self, symbol: str, side: str, notional: float | None = None,
              qty_text: str | None = None) -> bool:
        self.state["seq"] = max(int(self.state.get("seq", 0)) + 1, int(time.time()))
        cid = f"mf1.{self.commit8}.{self.state['seq']}"
        payload = {"client_order_id": cid, "symbol": symbol, "asset_class": "crypto",
                   "side": side, "type": "market", "time_in_force": "gtc"}
        if notional is not None:
            payload["notional"] = f"{notional:.2f}"
        else:
            payload["qty"] = qty_text
        self.save()  # persist the sequence before the order can land
        try:
            accepted = http_json(f"{API}/v1/orders", self.key, payload)
        except Exception as exc:  # refused orders are not fills; keep going
            log(f"ORDER REFUSED {side} {symbol} {cid}: {exc}")
            return False
        status = (accepted.get("order") or {}).get("status", "accepted")
        log(f"ORDER {side} {symbol} notional={notional} qty={qty_text} id={cid} status={status}")
        return True

    def sell_fraction(self, symbol: str, pos: dict, fraction: float) -> bool:
        if fraction >= 0.999:
            return self.order(symbol, "sell", qty_text=pos["qty_text"])
        qty = pos["qty"] * fraction
        text = f"{qty:.8f}".rstrip("0").rstrip(".")
        if float(text) <= 0:
            return False
        return self.order(symbol, "sell", qty_text=text)

    # -- signal -----------------------------------------------------------
    def refresh_momentum(self) -> None:
        if time.time() - self.momentum_at < 600:
            return
        pairs = [p for _, p in BASKET.values() if p]
        try:
            doc = http_json("https://api.kraken.com/0/public/Ticker?pair=" + ",".join(pairs))
            result = doc.get("result") or {}
        except Exception as exc:
            log(f"momentum feed unavailable, keeping previous tilt: {exc}")
            self.momentum_at = time.time()
            return
        by_pair = {}
        for name, row in result.items():
            try:
                last = float(row["c"][0])
                vwap24 = float(row["p"][1])
                if last > 0 and vwap24 > 0:
                    by_pair[name] = last / vwap24 - 1.0
            except (KeyError, IndexError, TypeError, ValueError):
                continue
        # Kraken renames some pairs in its answer (XBTUSD -> XXBTZUSD etc.);
        # match on the base asset letters instead of the exact pair string.
        fresh = {}
        for symbol, (_, pair) in BASKET.items():
            if not pair:
                continue
            base = pair[:-3]
            for name, mom in by_pair.items():
                if base in name:
                    fresh[symbol] = mom
                    break
        # HYPE has no Kraken pair; Coinbase's public 24h stats stand in
        # (last versus the day's open is a coarser tilt input, so halve it).
        try:
            stats = http_json("https://api.exchange.coinbase.com/products/HYPE-USD/stats")
            last, opened = float(stats["last"]), float(stats["open"])
            if last > 0 and opened > 0:
                fresh["HYPE-PERP.HYPERLIQUID"] = (last / opened - 1.0) / 2.0
        except Exception:
            pass
        if fresh:
            self.momentum = fresh
        self.momentum_at = time.time()

    def target_weights(self) -> tuple[dict[str, float], float]:
        """Basket weights with momentum tilt, plus the weighted momentum."""
        raw, weighted_mom = {}, 0.0
        for symbol, (base, _) in BASKET.items():
            mom = self.momentum.get(symbol, 0.0)
            weighted_mom += base * mom
            tilt = math.exp(max(-0.05, min(0.05, mom)) * 6.0)
            raw[symbol] = base * tilt
        total = sum(raw.values())
        return {s: w / total for s, w in raw.items()}, weighted_mom

    # -- one tick ---------------------------------------------------------
    def tick(self) -> None:
        now = datetime.now(timezone.utc)
        equity = self.account()
        positions = self.positions()
        gross = sum(p["value"] for p in positions.values())
        today = now.date().isoformat()
        if self.state.get("day") != today:
            self.state["day"] = today
            self.state["day_start_equity"] = equity
            self.save()
            log(f"new UTC day {today}: start equity {equity:.2f}")
        day_start = float(self.state.get("day_start_equity") or equity)
        day_ret = equity / day_start - 1.0
        log(f"tick equity={equity:.2f} gross={gross:.2f} ({gross/equity:.1%}) "
            f"day_ret={day_ret:+.3%} positions={len(positions)} tranche={self.state['tranche']}")

        if now >= DEADLINE:
            log("deadline passed; bot idle")
            return

        # Profit locks ahead of the deadline take priority over everything.
        if now >= FINAL_LOCK_AT and not self.state["final_locked"]:
            for symbol, pos in positions.items():
                self.sell_fraction(symbol, pos, 1.0)
            self.state["final_locked"] = True
            self.save()
            log("final lock: book flattened")
            return
        if now >= HALF_LOCK_AT and not self.state["half_locked"] and equity > START_EQUITY:
            for symbol, pos in positions.items():
                self.sell_fraction(symbol, pos, 0.5)
            self.state["half_locked"] = True
            self.save()
            log("half lock: sold half of every position")
            return

        # Daily drawdown brakes (gamma=10 punishes left tails hardest).
        if day_ret <= DAY_BRAKE_FLAT and self.state.get("halted_on") != today:
            for symbol, pos in positions.items():
                self.sell_fraction(symbol, pos, 1.0)
            self.state["halted_on"] = today
            self.save()
            log(f"brake: day {day_ret:+.2%} <= -2.5%, flattened and halted for {today}")
            return
        if self.state.get("halted_on") == today:
            return
        if day_ret <= DAY_BRAKE_HALVE and self.state.get("halved_on") != today:
            for symbol, pos in positions.items():
                self.sell_fraction(symbol, pos, 0.5)
            self.state["halved_on"] = today
            self.state["tranche"] = max(self.state["tranche"], 1)
            self.save()
            log(f"brake: day {day_ret:+.2%} <= -1.5%, book halved")
            return

        # Trim runners: bank a third of anything up 6% on cost, once a day each.
        for symbol, pos in positions.items():
            if pos["cost"] > 0 and pos["upnl"] / pos["cost"] >= RUNNER_TRIM_GAIN \
                    and self.state["trimmed"].get(symbol) != today:
                if self.sell_fraction(symbol, pos, 1.0 / 3.0):
                    self.state["trimmed"][symbol] = today
                    self.save()
                    log(f"trim: {symbol} up {pos['upnl']/pos['cost']:+.1%}, sold a third")

        # Entries and rebalances run on a slower clock than the brakes.
        first = self.state.get("first_entry_at")
        due = first is None or time.time() - float(self.state["last_rebalance_at"]) >= REBALANCE_EVERY_SEC
        if not due:
            return
        self.refresh_momentum()
        weights, weighted_mom = self.target_weights()

        if self.state["tranche"] == 0:
            target_gross = TRANCHE_ONE_GROSS
        elif first and time.time() - first >= TRANCHE_TWO_AFTER_SEC and day_ret > -0.01:
            target_gross = TRANCHE_TWO_GROSS
        else:
            target_gross = TRANCHE_ONE_GROSS if gross <= equity * TRANCHE_ONE_GROSS * 1.15 \
                else gross / equity
        if weighted_mom < -0.015:
            target_gross = min(target_gross, WEAK_TAPE_GROSS)
        if self.state["half_locked"]:
            # After the half lock the book only shrinks toward the deadline;
            # a rebalance must never buy back what the lock just sold.
            target_gross = min(target_gross, gross / equity)
        log(f"rebalance target_gross={target_gross:.0%} weighted_mom={weighted_mom:+.3%} "
            f"weights=" + ",".join(f"{s.split('-')[0]}:{w:.0%}" for s, w in weights.items()))

        placed = 0
        for symbol, weight in weights.items():
            target_value = equity * target_gross * weight
            current = positions.get(symbol, {}).get("value", 0.0)
            delta = target_value - current
            if delta > MIN_TRADE_USD:
                # One order may add at most 25% of equity; stay under it.
                if self.order(symbol, "buy", notional=min(delta, equity * 0.24)):
                    placed += 1
            elif delta < -MIN_TRADE_USD and symbol in positions:
                frac = min(1.0, -delta / max(current, 1.0))
                if self.sell_fraction(symbol, positions[symbol], frac):
                    placed += 1
        self.state["last_rebalance_at"] = time.time()
        if placed and self.state.get("first_entry_at") is None:
            self.state["first_entry_at"] = time.time()
        if target_gross >= TRANCHE_TWO_GROSS - 1e-9:
            self.state["tranche"] = 2
        elif placed:
            self.state["tranche"] = max(self.state["tranche"], 1)
        self.save()


def main() -> int:
    bot = Bot()
    poll = max(15, int(os.environ.get("POLL_SEC", "60")))
    log(f"Arus Tenang Perpetuals starting commit8={bot.commit8} poll={poll}s")
    while True:
        try:
            bot.tick()
        except Exception as exc:
            log(f"tick error: {exc}")
        if os.environ.get("ONCE") == "1":
            return 0
        time.sleep(poll)


if __name__ == "__main__":
    sys.exit(main())
