"""Expose reference availability while retaining Coinbase values in private captures."""
from datetime import timedelta
import json

from se_mvr_collect import REG, append_file


def references(prices, sources, capture_id, cutoff, clock):
    rows = {row["asset"]:row for row in prices}
    for asset in ("HYPE","SKY","SYRUP","BTC"):
        source = sources["price-"+asset.lower()]
        row = rows.get(asset)
        if row is None:
            status = "SOURCE_UNAVAILABLE" if source["access"] != "READ" else "CHECK_FAILED"
            effective = "UNKNOWN"
            lag = None
        else:
            effective = row["effective_at"]
            lag = (clock(row["first_acquired_at"]) - clock(effective)).total_seconds()
            status = "VERIFIED_RECEIPT" if 0 <= lag <= timedelta(minutes=5).total_seconds() else "STALE"
        yield {"capture_id":capture_id, "date_utc":cutoff[:10], "asset":asset, "venue":"Coinbase Exchange",
               "quote":"USD","kind":"DAILY_REFERENCE","effective_at":effective,
               "first_acquired_at":source["acquired_at"],"lag_seconds":lag,"status":status,
               "sha256":source["raw_response_sha256"], "public_values":"WITHHELD_PENDING_RIGHTS_CLEARANCE",
               "daily_cutoff_status":"MANUAL_INTRADAY_REFERENCE", "source_url":source["url"]}


def store_references(capture_id, rows):
    directory = REG / "R03" / "prices"
    directory.mkdir(parents=True,exist_ok=True)
    append_file(directory / (capture_id+".jsonl"),"".join(json.dumps(row,sort_keys=True)+"\n" for row in rows).encode())


def read_references():
    return [json.loads(line) for path in sorted((REG/"R03"/"prices").glob("*.jsonl"))
            for line in path.read_text().splitlines()]
