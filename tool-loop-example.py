#!/usr/bin/env python3
"""NEAR price tracking bot — Bybit primary, OKX fallback, RPC sanity check.

Poll NEAR/USDT price every N seconds, log to CSV, print alerts when the
price crosses thresholds or moves more than X% between polls.

Usage: python3 near_price_bot.py --interval 60 --alert-move 2.0 --until 3600
"""

import argparse
import csv
import json
import time
import urllib.request
from datetime import datetime, timezone

BYBIT_TICKER = "https://api.bybit.com/v5/market/tickers?category=spot&symbol=NEARUSDT"
OKX_TICKER = "https://www.okx.com/api/v5/market/ticker?instId=NEAR-USDT"
NEAR_RPC = "https://rpc.mainnet.near.org"
LOG_CSV = "near_prices.csv"


def ts():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def http_json(url, payload=None, timeout=10):
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
    req = urllib.request.Request(
        url, data=data,
        headers={"User-Agent": "near-price-bot/1.0", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def bybit_price():
    data = http_json(BYBIT_TICKER)
    for t in data.get("result", {}).get("list", []):
        if t.get("symbol") == "NEARUSDT":
            return float(t["lastPrice"])
    raise RuntimeError("NEARUSDT not in Bybit response")


def okx_price():
    data = http_json(OKX_TICKER)
    return float(data["data"][0]["last"])


def rpc_block_height():
    body = {"jsonrpc": "2.0", "id": 1, "method": "block", "params": {"finality": "final"}}
    r = http_json(NEAR_RPC, payload=body)
    return int(r["result"]["header"]["height"])


def get_price():
    """Bybit -> OKX with retry/backoff. Logs chain sanity once per fallback."""
    last_err = None
    for i in range(4):
        try:
            if i % 2 == 0:
                return bybit_price(), "bybit"
            return okx_price(), "okx"
        except Exception as e:
            last_err = e
            try:
                h = rpc_block_height()
                print(f"[{ts()}] chain alive block={h}; source failed: {e}", flush=True)
            except Exception as e2:
                print(f"[{ts()}] rpc check failed too: {e2}", flush=True)
            time.sleep(min(2 ** i, 30))
    raise RuntimeError(f"all price sources failed: {last_err}")


def main():
    ap = argparse.ArgumentParser(description="NEAR price tracking bot")
    ap.add_argument("--interval", type=int, default=60, help="poll interval seconds")
    ap.add_argument("--alert-move", type=float, default=2.0, help="alert if %% change vs last logged price exceeds")
    ap.add_argument("--min-price", type=float, default=0.0, help="alert if price below")
    ap.add_argument("--max-price", type=float, default=None, help="alert if price above")
    ap.add_argument("--until", type=int, default=86400, help="run for N seconds (0 = forever)")
    args = ap.parse_args()

    started = time.time()
    last_price = None
    header = False
    print(f"[{ts()}] NEAR price bot started (interval={args.interval}s)", flush=True)

    while args.until == 0 or (time.time() - started) < args.until:
        try:
            price, source = get_price()
        except Exception as e:
            print(f"[{ts()}] ERROR {e}", flush=True)
            time.sleep(args.interval)
            continue

        row = [ts(), f"{price:.4f}", source]

        if last_price is not None and last_price > 0:
            pct = (price - last_price) / last_price * 100.0
            if abs(pct) >= args.alert_move:
                print(f"[{ts()}] ALERT move {pct:+.2f}% ({last_price:.4f} -> {price:.4f}) [src={source}]", flush=True)
        if price < args.min_price:
            print(f"[{ts()}] ALERT price below {args.min_price} ({price:.4f}) [src={source}]", flush=True)
        if args.max_price is not None and price > args.max_price:
            print(f"[{ts()}] ALERT price above {args.max_price} ({price:.4f}) [src={source}]", flush=True)

        with open(LOG_CSV, "a", newline="") as fh:
            w = csv.writer(fh)
            if not header:
                w.writerow(["ts", "price_usd", "source"])
                header = True
            w.writerow([ts(), f"{price:.4f}", source])

        last_price = price
        time.sleep(args.interval)
    print(f"[{ts()}] done (ran {int(time.time() - started)}s)", flush=True)


if __name__ == "__main__":
    main()