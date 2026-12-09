#!/usr/bin/env python3
"""Collect allowlisted public MVR research sources. Manual, bounded, read-only."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
REG = ROOT / "ops/research/SE_MVR_001"
HYPER = "https://api.hyperliquid.xyz/info"
ETH = "https://ethereum-rpc.publicnode.com"
CONTRACTS = {
    "sky": "0x56072C95FAA701256059aa122697B133aDEd9279",
    "dai": "0x6B175474E89094C44Da98b954EedeAC495271d0F",
    "usds": "0xdC035D45d973E3EC169d2276DDab16f1e407384F",
    "syrup": "0x643C4E15d7d62Ad0aBeC4a9BD4b001aA3Ef52d66",
}
SOURCE = {
    "hyper-doc": ("HYPE", "Hyperliquid", "Identity and native chain", "https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/hyperevm"),
    "hyper-spot": ("HYPE", "Hyperliquid", "Native asset registry and spot context", HYPER),
    "hyper-perp": ("HYPE", "Hyperliquid", "Native perpetual market contexts", HYPER),
    "hyper-hip3": ("HYPE", "Hyperliquid", "HIP-3 venue list", HYPER),
    "hyper-token": ("HYPE", "Hyperliquid", "Native token attributes and API-reported supply", HYPER),
    "hyper-holders": ("HYPE", "Hypurrscan", "Secondary holder methodology; landing page alone does not verify counts", "https://hypurrscan.io/"),
    "hyper-secondary": ("HYPE", "DefiLlama", "Secondary coverage; fees and revenue definitions not interchangeable", "https://api.llama.fi/summary/fees/hyperliquid"),
    "sky-doc": ("SKY", "Sky", "Official SKY identity", "https://developers.skyeco.com/guides/sky/token-governance-upgrade/key-info/"),
    "sky-routes": ("SKY", "Sky", "Canonical issuance and DAI/USDS conversion", "https://developers.skyeco.com/quick-start/protocol-token-routes/"),
    "sky-financial": ("SKY", "Sky", "Financial dashboard; requires qualified reporting period", "https://financial.skyeco.com/"),
    "sky-accounts": ("SKY", "Sky", "Accounting, settlements and token economics", "https://insights.skyeco.com/sky-documentation"),
    "sky-capital": ("SKY", "Sky", "Capital buffer accounting and dashboard coverage", "https://financial.skyeco.com/risk/capital"),
    "sky-buyback": ("SKY", "Sky", "Buyback flow and completed-execution research lead", "https://financial.skyeco.com/sky/buybacks"),
    "maple-doc": ("SYRUP", "Maple", "Official Ethereum token identity", "https://docs.maple.finance/maple-for-token-holders/mpl-token/faqs"),
    "maple-financial": ("SYRUP", "Maple", "Publisher financial and treasury observations", "https://maple.finance/transparency/financials"),
    "maple-portfolio": ("SYRUP", "Maple", "Publisher portfolio and deposit observations", "https://maple.finance/transparency"),
    "maple-token": ("SYRUP", "Maple", "Governance and buyback allocation policy", "https://maple.finance/syrup"),
    "eth-block": ("SHARED", "Ethereum via PublicNode", "Chain ID and finalized block identity", ETH),
    "eth-supplies": ("SHARED", "Ethereum via PublicNode", "Read-only supply calls at the same finalized block", ETH),
    "fed": ("CONTROL", "Federal Reserve Bank of St. Louis", "Control feasibility: federal funds rate", "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DFF"),
    "treasury": ("CONTROL", "U.S. Treasury", "Control feasibility: daily Treasury rates", "https://home.treasury.gov/resource-center/data-chart-center/interest-rates"),
    "nasdaq": ("CONTROL", "Nasdaq", "Exchange session semantics only", "https://www.nasdaq.com/23-5-trading"),
}
for product in ("HYPE", "SKY", "SYRUP", "BTC"):
    SOURCE["price-"+product.lower()] = (product if product != "BTC" else "CONTROL", "Coinbase Exchange",
        "Last observed USD spot trade; local research only pending data terms clearance",
        f"https://api.exchange.coinbase.com/products/{product}-USD/ticker")

def now():
    return datetime.now(timezone.utc)

def json_bytes(obj):
    return (json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n").encode()

def sha(data):
    return hashlib.sha256(data).hexdigest()

def append_file(path, raw):
    try:
        with path.open("xb") as fp:
            fp.write(raw)
    except FileExistsError:
        if path.read_bytes() != raw:
            raise ValueError(f"append-only conflict at {path}")

def rpc(method, params, ident):
    return {"jsonrpc":"2.0", "method":method, "params":params, "id":ident}

def collect(directory, *, extra_sources=None, extra_requests=None, extra_pinned=None):
    sources = {**SOURCE, **(extra_sources or {})}
    pinned = extra_pinned or {}
    directory.mkdir(mode=0o700, exist_ok=False, parents=True)
    literal_time = now().isoformat()

    def request(source_id, payload=None):
        asset, publisher, purpose, url = sources[source_id]
        fname = f"{source_id}.body"
        bodypath = directory / fname
        headerpath = directory / f"{source_id}.headers"
        args = ["curl", "-sS", "--proto", "=https", "--connect-timeout", "7", "--max-time", "18",
            "--max-filesize", "16000000", "--retry", "1", "--retry-max-time", "23", "--retry-delay", "1",
            "-A", "Mozilla/5.0", "-D", str(headerpath), "-w", "%{http_code}", "-o", str(bodypath)]
        if payload is not None:
            args += ["-H", "Content-Type: application/json", "--data-binary", json.dumps(payload, separators=(",", ":"))]
        acquisition_started = now().isoformat()
        got = subprocess.run([*args, url], capture_output=True)
        acquisition_finished = now().isoformat()
        raw = bodypath.read_bytes() if bodypath.exists() else b""
        header = headerpath.read_text(errors="replace") if headerpath.exists() else ""
        def header_value(name):
            return next(iter(reversed(re.findall(rf"^{name}:\s*(.+)$", header, re.I | re.M))), "").strip() or None
        fmt = header_value("content-type")
        status = int(got.stdout) if got.stdout.isdigit() else 0
        receipt = {
            "source_id":source_id, "asset":asset, "publisher":publisher,"purpose":purpose,"url":url,
            "method":"POST_READ_ONLY" if payload is not None else "GET","request":payload,
            "started_at":acquisition_started,"acquired_at":acquisition_finished,"http_status":status,
            "content_type":fmt,"raw_file":fname if raw else None,"raw_response_sha256":sha(raw) if raw else None,
            "byte_count":len(raw),"cache_age_seconds":header_value("age"),"server_date":header_value("date"),
            "rate_limit_header":header_value("x-ratelimit-limit"),"retry_after":header_value("retry-after"),
            "access":"READ" if status==200 and raw and got.returncode==0 else "SOURCE_UNAVAILABLE",
            "transport_status":got.returncode,
            "source_publication_time":"UNKNOWN",
        }
        return source_id, receipt

    dynamic = {"hyper-spot":{"type":"spotMetaAndAssetCtxs"}, "hyper-perp":{"type":"metaAndAssetCtxs"},
        "hyper-hip3":{"type":"perpDexs"}, "eth-block":[rpc("eth_chainId", [], "chain"),rpc("eth_getBlockByNumber", ["finalized", False], "final")]}
    dynamic.update(extra_requests or {})
    with ThreadPoolExecutor(max_workers=8) as pool:
        receipts = dict(pool.map(lambda key:request(key,dynamic.get(key)), (key for key in sources if key not in ({"hyper-token","eth-supplies"} | pinned.keys()))))

    def data(source_id):
        if receipts[source_id]["access"] != "READ":
            return None
        try:
            return json.loads((directory / receipts[source_id]["raw_file"]).read_bytes())
        except (ValueError, TypeError):
            return None

    followups = {}
    spot = data("hyper-spot")
    if isinstance(spot,list) and spot and isinstance(spot[0],dict):
        native = next((token for token in spot[0].get("tokens",[]) if token.get("name")=="HYPE" and token.get("fullName")=="Hyperliquid" and token.get("evmContract") is None),None)
        if native:
            followups["hyper-token"]={"type":"tokenDetails","tokenId":native["tokenId"]}
    block = data("eth-block")
    if isinstance(block,list):
        result={row["id"]:row.get("result") for row in block}
        if result.get("chain")=="0x1" and isinstance(result.get("final"),dict):
            number=result["final"]["number"]
            followups["eth-supplies"]=[
                rpc("eth_call",[{"to":address,"data":selector}, number],f"{token}-{kind}")
                for token,address in CONTRACTS.items()
                for kind,selector in (("supply","0x18160ddd"),("decimals","0x313ce567"))
            ]
            followups.update({key: build(number) for key, build in pinned.items()})
    with ThreadPoolExecutor(max_workers=2) as pool:
        receipts.update(pool.map(lambda key:request(key,followups[key]),followups))

    for key, source in sources.items():
        if key not in receipts:
            receipts[key] = dict(source_id=key,asset=source[0],publisher=source[1],purpose=source[2],url=source[3],
                acquired_at=None,http_status=None,content_type=None,raw_file=None,raw_response_sha256=None,
                byte_count=0,access="BLOCKED_PREREQUISITE")
    append_file(directory / "acquisition.json", json_bytes({"started_at":literal_time,"completed_at":now().isoformat(),"sources":receipts}))
    append_file(directory / "raw.sha256", "".join(
        f'{row["raw_response_sha256"]}  {row["raw_file"]}\n' for row in receipts.values() if row["raw_file"]).encode())
    for key,row in sorted(receipts.items()):
        print(key,row["http_status"],row["access"],row["byte_count"])
    return receipts

if __name__=="__main__":
    if len(sys.argv)!=2:
        raise SystemExit("usage: python3 scripts/se_mvr_collect.py EXTERNAL_PRIVATE_CAPTURE_DIRECTORY")
    destination=Path(sys.argv[1]).resolve()
    if destination.is_relative_to(ROOT):
        raise SystemExit("raw data must be kept outside the site and repository")
    collect(destination)
