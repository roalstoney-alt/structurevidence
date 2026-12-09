#!/usr/bin/env python3
"""Verify an extracted R03 package, optionally against authorized local raw bodies."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def checked(root, relative):
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise SystemExit(f"Missing or unsafe member {relative}")
    return path


def manifest(root):
    index = json.loads(checked(root,"receipts/RAW_RESPONSE_INDEX.json").read_bytes())
    expected = json.loads(checked(root,"SHA256_MANIFEST.json").read_bytes())
    files = {p.relative_to(root).as_posix() for p in root.rglob("*")
             if p.is_file() and p != root/"SHA256_MANIFEST.json"}
    if files != expected.keys():
        raise SystemExit(f"Unexpected package file set: {files ^ expected.keys()}")
    for label,sha in expected.items():
        if digest(checked(root,label)) != sha:
            raise SystemExit(f"Package checksum mismatch: {label}")
    return index, len(files)


def graph_bindings(root,index):
    sources = {row["sha256"] for row in index if row.get("sha256")}
    count = 0
    for asset in ("hype","sky","syrup"):
        base = "site/research/market-value-reconstruction/"+asset+"/"
        graph = json.loads(checked(root,base+"evidence.json").read_bytes())
        body = checked(root,base+"index.html").read_text()
        match = re.search(r'<script type="application/json" id="atlas-data">(.*?)</script>',body,re.S)
        view = json.loads(match[1])
        records = {node["id"]:node["record"] for node in graph["nodes"] if node["type"]=="EVIDENCE"}
        edges = {(e["from"],e["type"],e["to"]) for e in graph["edges"]}
        shots = {row["id"]:row for row in graph["snapshots"]}
        assert len(view["slots"]) == 6 and graph["asset"] == view["asset"] == asset.upper()
        for shot in view["captures"]:
            registered = shots[shot["id"]]
            allowed = set(registered["evidence_ids"]+registered["reverified_ids"])
            for slot,group in shot["groups"].items():
                ids = group["ids"]
                assert set(ids) <= allowed
                check = group["reading"].get("evidence_id")
                assert check is None or check in ids
                if not shot["captured_at"]:
                    assert not ids and group["reading"]["value"]=="UNKNOWN"
                for ident in ids:
                    row = records[ident]
                    assert row["sha256"] in sources and row["metric_id"] == slot
                    assert (ident,"QUALIFIES",slot) in edges and (ident,"DERIVED_FROM",row["source_id"]) in edges
                    count += 1
    return count


def replay_chain(bundle):
    expected = json.loads(checked(bundle,"receipts/PINNED_RPC_REPLAY.json").read_bytes())
    endpoint = "https://eth.drpc.org"
    checks = 0
    for batch in expected:
        response = subprocess.run(
            ["curl","--silent","--show-error","--fail","--proto","=https","--connect-timeout","5","--max-time","15",
             "--max-filesize","2000000","--user-agent","Mozilla/5.0","--header","Content-Type: application/json",
             "--data-binary",json.dumps(batch["requests"]),endpoint],
            capture_output=True,check=True)
        observed = json.loads(response.stdout)
        if not isinstance(observed,list) or any("result" not in row for row in observed):
            raise SystemExit("Independent Ethereum relay returned an incomplete batch")
        by_id = {row["id"]:row["result"] for row in observed}
        for ident,result in batch["results"].items():
            value = by_id[ident]
            if isinstance(value,dict):
                value = {key:value[key] for key in result}
            if value!=result:
                raise SystemExit(f"Pinned result mismatch: {ident}")
            checks+=1
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle",type=Path,default=Path(__file__).resolve().parent)
    parser.add_argument("--local-root",type=Path,help="Optional authorized original capture directory")
    parser.add_argument("--recheck-chain",action="store_true",help="Replay selected Ethereum calls via an independent public archive relay")
    args = parser.parse_args()
    root = args.bundle.resolve()
    index, files = manifest(root)
    bindings = graph_bindings(root,index)
    bundled = local = missing = absent = 0
    for row in index:
        if not row["sha256"]:
            absent += 1
            continue
        if row["package_path"]:
            if digest(checked(root,row["package_path"])) != row["sha256"]:
                raise SystemExit(f"Original witness checksum mismatch: {row['file']}")
            bundled += 1
        else:
            missing += 1
        if args.local_root:
            if digest(checked(args.local_root,row["capture"]+"/"+row["file"])) != row["sha256"]:
                raise SystemExit(f"Authorized local witness checksum mismatch: {row['file']}")
            local += 1
    result = {"package_files_verified":files,"graph_to_record_bindings_verified":bindings,
              "redistributed_body_hashes_verified":bundled,"excluded_body_hashes":missing,
              "no_body_receipts":absent,"authorized_local_body_hashes_verified":local}
    if args.recheck_chain:
        result["independent_pinned_semantic_checks"] = replay_chain(root)
    print(json.dumps(result,indent=2,sort_keys=True))


if __name__=="__main__":
    main()
