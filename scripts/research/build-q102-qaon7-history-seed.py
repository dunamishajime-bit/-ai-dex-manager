"""Package the original QAON7 public H1 archive for a sealed Q102 candidate."""

import argparse
import gzip
import hashlib
import json
import math
from pathlib import Path


HOUR_MS = 3_600_000
ANCHOR_TS = 1_740_787_200_000
BAD_BTC_TS = 1_757_768_400_000
SYMBOLS = ("AVAXUSDT", "BTCUSDT")
ARCHIVE = {
    "AVAXUSDT": (
        ("aster-public-v3-h1-early/AVAXUSDT-1h-20250301-20250924.jsonl.gz", "179b9f14a4982d26903fde4ebe3828e91c2a31a33b9019ed0958365001be739c"),
        ("aster-public-v3-h1/AVAXUSDT-1h-20250924-20261001.jsonl.gz", "ce6b9285da57a8ade701c00cceaf580ab051f18f3907beec0c64aec514afcff1"),
        ("FORWARD_HOLDOUT_20261001_20261108/aster-h1/AVAXUSDT-1h-20261001-20261108T20.jsonl.gz", "1d7dd1e997c346685b0ed5b03abb6f958a69514bb0e92ddfe679408110e9ad79"),
    ),
    "BTCUSDT": (
        ("aster-public-v3-h1-early/BTCUSDT-1h-20250301-20250924.jsonl.gz", "b14581251ac605a8cace032c39ef4ec10561974201796d94e62083dfa7e83fd3"),
        ("aster-public-v3-h1/BTCUSDT-1h-20250924-20261001.jsonl.gz", "e4eb9ad9f82ebe335b12ce50d84b4ee0e35f8f940f4c0119746453ed4e13492c"),
        ("FORWARD_HOLDOUT_20261001_20261108/aster-h1/BTCUSDT-1h-20261001-20261108T20.jsonl.gz", "bbae70e00466494544516f3897ca14afe093065f6552c569aa828bfb8cbb8635"),
    ),
}
VERIFIED_BINANCE_PINS = {
    "9e165c9464485ad75b4db225263ab0a3b01e2ba6b060fabb79e550cf894c404b",
    "596723e2c9e64aeacbad0be8bd5d1e5f2878a8ec6545818e4f26e852babfb837",
}
EXPECTED_BTC_RECOVERY = [115947.5, 115947.5, 115566.0, 115706.4, 2159.63]


def parse_rows(data):
    for line in gzip.decompress(data).splitlines():
        if not line.strip():
            continue
        raw = json.loads(line)
        timestamp = int(raw[0])
        if timestamp % HOUR_MS or int(raw[6]) != timestamp + HOUR_MS - 1:
            raise ValueError(f"Invalid closed H1 timestamp: {timestamp}")
        yield [timestamp, *map(float, raw[1:6]), float(raw[7])]


def is_valid(row):
    _, opened, high, low, closed, volume, quote_volume = row
    return (
        all(math.isfinite(value) and value > 0 for value in (opened, high, low, closed))
        and low <= min(opened, closed)
        and high >= max(opened, closed)
        and math.isfinite(volume) and volume >= 0
        and math.isfinite(quote_volume) and quote_volume >= 0
    )


def build(root, binance_path, output):
    recovery_bytes = binance_path.read_bytes()
    recovery_pin = hashlib.sha256(recovery_bytes).hexdigest()
    if recovery_pin not in VERIFIED_BINANCE_PINS:
        raise ValueError("Unexpected Binance archive SHA-256")
    recovery_rows = [row for row in parse_rows(recovery_bytes) if row[0] == BAD_BTC_TS]
    if len(recovery_rows) != 1 or recovery_rows[0][1:6] != EXPECTED_BTC_RECOVERY:
        raise ValueError("Unexpected Binance recovery candle")
    recovered = recovery_rows[0]
    candles = {}
    substitutions = 0
    for symbol in SYMBOLS:
        rows = {}
        for relative, digest in ARCHIVE[symbol]:
            data = (root / relative).read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError(f"Archive SHA-256 mismatch: {relative}")
            for row in parse_rows(data):
                if row[0] in rows and row != rows[row[0]]:
                    raise ValueError(f"Conflicting {symbol} bar: {row[0]}")
                if not is_valid(row):
                    if symbol != "BTCUSDT" or row[0] != BAD_BTC_TS or not is_valid(recovered):
                        raise ValueError(f"Unreconciled {symbol} bar: {row[0]}")
                    row = recovered
                    substitutions += 1
                rows[row[0]] = row
        indices = sorted(rows)
        if not indices or indices != list(range(ANCHOR_TS, indices[-1] + HOUR_MS, HOUR_MS)):
            raise ValueError(f"Missing anchored {symbol} history")
        candles[symbol] = [rows[timestamp] for timestamp in indices]
    if substitutions != 1 or len(candles["AVAXUSDT"]) != len(candles["BTCUSDT"]):
        raise ValueError("Archive symbol coverage or recovered row count did not match")
    payload = {
        "schema": "disdex-q102-qaon7-anchored-h1/v1",
        "anchorTs": ANCHOR_TS,
        "candles": candles,
        "fallback": {"symbol": "BTCUSDT", "openTs": BAD_BTC_TS, "sha256": recovery_pin},
    }
    data = gzip.compress(json.dumps(payload, separators=(",", ":"), allow_nan=False).encode(), mtime=0)
    with output.open("xb") as file:
        file.write(data)
    return {
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "lastTs": candles["AVAXUSDT"][-1][0],
        "rowsPerSymbol": len(candles["AVAXUSDT"]),
        "fallbackSha256": recovery_pin,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("binance", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.archive, args.binance, args.output)))
