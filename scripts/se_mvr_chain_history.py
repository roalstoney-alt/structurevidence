#!/usr/bin/env python3
"""Reconstruct finalized Ethereum points at historical cutoffs without backdating acquisition."""
from datetime import datetime, timezone
from pathlib import Path
import argparse
import subprocess

from se_mvr import CONTRACTS, HISTORICAL, append_file, clock, json_bytes, read, sha, token_units

PRIMARY="https://ethereum-rpc.publicnode.com"
SECONDARY="https://eth.drpc.org"

def reconstruct(initial, output):
    output.mkdir(mode=0o700,parents=True,exist_ok=False)
    exchanges=[]
    def batch(name, provider, requests):
        start=datetime.now(timezone.utc).isoformat()
        payload=[{"jsonrpc":"2.0","id":i,"method":method,"params":params} for i,method,params in requests]
        result=subprocess.run(["curl","-sS","--proto","=https","--max-time","10","--connect-timeout","5",
            "--max-filesize","3000000","-H","Content-Type: application/json","--data-binary",json_bytes(payload).decode(),
            "-w","\n%{http_code}",provider],capture_output=True)
        end=datetime.now(timezone.utc).isoformat()
        if b"\n" in result.stdout:
            raw,status=result.stdout.rsplit(b"\n",1)
        else:
            raw,status=b"",b"000"
        digest=sha(raw) if raw else None
        filename=name+".body"
        if raw:
            append_file(output/filename,raw)
        exchanges.append({"id":name,"source":provider,"http_status":int(status) if status.isdigit() else 0,
            "started_at":start,"acquired_at":end,"request":payload,"sha256":digest,"raw_file":filename if raw else None})
        if status!=b"200" or not raw:
            return {}
        try:
            response=read(output/filename)
            if not isinstance(response,list):
                return {}
            return {row["id"]:row.get("result") for row in response if isinstance(row,dict) and "id" in row and row.get("result") is not None}
        except (ValueError,TypeError):
            return {}
    last=next(row["result"] for row in read(initial/"eth-block.body") if row["id"]=="final")
    top=int(last["number"],16)
    times={day:int(clock(day+"T00:00:00+00:00").timestamp()) for day in HISTORICAL}
    bracket={day:[top-50000,top] for day in times}
    found={}
    bottom=batch("lower-bound",PRIMARY,[("lower","eth_getBlockByNumber",[hex(top-50000),False])]).get("lower")
    if bottom and int(bottom["timestamp"],16)<min(times.values()) and int(last["timestamp"],16)>max(times.values()):
        for i in range(17):
            seeks=[(day,"eth_getBlockByNumber",[hex((low+high)//2),False])
                   for day,(low,high) in bracket.items() if high-low>1]
            if not seeks:
                break
            points=batch(f"search-{i:02}",PRIMARY,seeks)
            if len(points)!=len(seeks):
                break
            for day, point in points.items():
                pos=int(point["number"],16)
                side=0 if int(point["timestamp"],16)<=times[day] else 1
                bracket[day][side]=pos
        triplets=[(day+"-"+str(i),"eth_getBlockByNumber",[hex(n),False])
                  for day,(a,b) in bracket.items() if b-a==1 for i,n in enumerate((a,b))]
        proofs=batch("cutoff-brackets",PRIMARY,triplets) if triplets else {}
        for day,t in times.items():
            previous,following=proofs.get(day+"-0"),proofs.get(day+"-1")
            if previous and following and int(previous["timestamp"],16)<=t<int(following["timestamp"],16) and following["parentHash"]==previous["hash"]:
                found[day]=(previous,following)
    check=[(day+"-anchor","eth_getBlockByNumber",[block["number"],False])
           for day,(block,_) in found.items()]
    for day,(block,_) in found.items():
        check += [(day+"-"+token,"eth_call",[{"to":address,"data":"0x18160ddd"},block["number"]]) for token,address in CONTRACTS.items()]
    observations=batch("archive-supplies",PRIMARY,check) if check else {}
    independent={}
    for offset in range(0,len(check),3):
        independent.update(batch(f"independent-{offset//3:02}",SECONDARY,check[offset:offset+3]))
    rows=[]
    for day in times:
        block, following=found.get(day,(None,None))
        row={"date":day,"cutoff":day+"T00:00:00+00:00","kind":"HISTORICAL_CHAIN_WITNESS",
            "historical_snapshot_status":"HISTORICAL_SNAPSHOT_UNVERIFIED","status":"NO_PARTIAL_CHAIN_WITNESS",
            "block":None,"next_block":None,"ethereum_total_supply":[],"independent_relay_anchor":False}
        if block:
            row.update({"block":{"number":int(block["number"],16),"hash":block["hash"],"timestamp":int(block["timestamp"],16)},
                "next_block":{"number":int(following["number"],16),"hash":following["hash"],"timestamp":int(following["timestamp"],16)}})
            anchor=observations.get(day+"-anchor",{}).get("hash")==block["hash"]
            independent_anchor=independent.get(day+"-anchor",{}).get("hash")==block["hash"]
            row["independent_relay_anchor"]=independent_anchor
            if anchor:
                for key,address in CONTRACTS.items():
                    literal=observations.get(day+"-"+key)
                    other=independent.get(day+"-"+key)
                    if literal:
                        row["ethereum_total_supply"].append({"token":key.upper(),"address":address,"raw_value":literal,
                            "token_units":str(token_units(literal)),
                            "decimals_basis":"18 verified by the baseline read; historical decimals not independently queried",
                            "independent_relay_value_match":independent_anchor and other==literal})
            row["status"]="PARTIAL_CHAIN_RECONSTRUCTION" if row["ethereum_total_supply"] else "BLOCK_BRACKET_VERIFIED_ARCHIVE_STATE_UNAVAILABLE"
        rows.append(row)
    result={"schema":"se-mvr-historical-chain-witness-v1","acquisition_finished_at":datetime.now(timezone.utc).isoformat(),
        "rows":rows,"exchanges":exchanges,"limitations":"Late descriptive reconstruction on one chain. Does not establish availability at each cutoff or cross-source synchronization."}
    append_file(output/"historical-witness.json",json_bytes(result))
    append_file(output/"historical-raw.sha256","".join(f'{x["sha256"]}  {x["raw_file"]}\n' for x in exchanges if x["sha256"]).encode())
    for row in rows:
        print(row["date"],row["status"],len(row["ethereum_total_supply"]),row["independent_relay_anchor"])

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("initial",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    root=Path(__file__).resolve().parents[1]
    if args.output.resolve().is_relative_to(root):
        raise SystemExit("historical raw responses must remain outside the checkout")
    reconstruct(args.initial,args.output)
