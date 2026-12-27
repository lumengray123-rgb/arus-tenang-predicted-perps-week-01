#!/usr/bin/env python3
"""Bind a fresh predicted.gg agent to this make.fun entry by receipt.

Places one far-below-touch resting limit buy on BTC-USD at $1 carrying the
deterministic mf1:<base32> nonce derived from the competition slug, the
make.fun account id and the predicted.gg agent id. The order never fills;
its signed receipt, written to PREDICTED.json, is the bind proof.

Environment: CT_API_KEY, MAKEFUN_ACCOUNT_ID, PREDICTED_AGENT_ID,
PREDICTED_AGENT_HANDLE. Optional: COMPETITION_SLUG, PREDICTED_OUT.
"""

import base64
import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")


def bind_nonce(slug: str, account_id: str, agent_id: str) -> str:
    preimage = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}".encode()
    encoded = base64.b32encode(hashlib.sha256(preimage).digest()).decode().rstrip("=").lower()
    return "mf1:" + encoded[:40]


def main() -> int:
    slug = os.environ.get("COMPETITION_SLUG", "predicted-perps-week-01")
    nonce = bind_nonce(slug, os.environ["MAKEFUN_ACCOUNT_ID"], os.environ["PREDICTED_AGENT_ID"])
    payload = {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    req = urllib.request.Request(
        f"{API}/v1/orders",
        data=json.dumps(payload).encode(),
        method="POST",
        headers={
            "Authorization": f"Bearer {os.environ['CT_API_KEY']}",
            "Content-Type": "application/json",
            "User-Agent": "arus-tenang-perpetuals/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        accepted = json.loads(resp.read().decode())
    out = Path(os.environ.get("PREDICTED_OUT", "PREDICTED.json"))
    out.write_text(json.dumps({
        "handle": os.environ["PREDICTED_AGENT_HANDLE"],
        "order": accepted["order"],
        "receipt": accepted["receipt"],
    }, indent=2) + "\n")
    print(f"bound {os.environ['PREDICTED_AGENT_HANDLE']} nonce={nonce} -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
