#!/usr/bin/env python3
"""MVR integrity, one-run evidence projection and conditional research calculations."""
import argparse
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
import json
from pathlib import Path
import re

from se_mvr_collect import REG, append_file, json_bytes, sha, CONTRACTS
from se_mvr_r03_data import enrich
from se_mvr_r03_prices import references, store_references

ASSETS = ("HYPE","SKY","SYRUP")
HISTORICAL = ("2026-12-05", "2026-12-08", "2026-12-09")
CLOCK_FIELDS = ("effective_at","published_at","first_acquired_at","last_verified_at")
ROLES = {"SUPPORTS","CONTRADICTS","DERIVED_FROM","DEPENDS_ON","SUPERSEDES","QUALIFIES","EXPOSES_RISK","PRECEDES","OUTCOME_OF"}
TYPES = {"CLAIM","EVIDENCE","METRIC","SOURCE","RISK","GAP","STRUCTURAL_EVENT","VALUATION_SCENARIO","OUTCOME"}

def read(path):
    def unique(items):
        result = dict(items)
        if len(result)!=len(items):
            raise ValueError("duplicate JSON field")
        return result
    return json.loads(path.read_bytes(), object_pairs_hook=unique)

def registry(name):
    return read(REG / f"SE_MVR_{name}.json")

def display_mapping():
    return read(REG / "R03" / "SE_MVR_R03_METRIC_DISPLAY_MAPPING.json")

def registered_metrics():
    metrics = registry("METRIC_REGISTRY")
    mapping = display_mapping()
    for slot, row in mapping["slots"].items():
        metrics[slot]["measures"].update(row["added_measures"])
        signed = sorted(set(row["added_measures"]) & set(mapping["signed_measures"]))
        if signed:
            metrics[slot]["signed_measures"] = signed
    return metrics

def clock(value):
    if value == "UNKNOWN":
        return None
    stamp=datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError("timestamp requires an offset")
    return stamp.astimezone(timezone.utc)

def number(value):
    if isinstance(value,bool):
        raise ValueError("boolean is not a quantity")
    try:
        n = Decimal(str(value))
    except InvalidOperation as error:
        raise ValueError("invalid quantity") from error
    if not n.is_finite():
        raise ValueError("finite quantity required")
    return n

def token_units(raw_integer, decimals=18):
    integer = int(raw_integer, 16) if isinstance(raw_integer,str) else raw_integer
    if not isinstance(integer,int) or integer<0 or not 0<=decimals<=36:
        raise ValueError("invalid on-chain units")
    return Decimal((0,tuple(map(int,str(integer))),-decimals))

def verify_manifest(capture):
    manifest=read(capture/"acquisition.json")
    for row in manifest["sources"].values():
        raw_name=row["raw_file"]
        if not raw_name:
            continue
        if raw_name!=row["source_id"]+".body" or (capture/raw_name).is_symlink():
            raise ValueError("invalid exact response path")
        raw=(capture/raw_name).read_bytes()
        if sha(raw)!=row["raw_response_sha256"] or len(raw)!=row["byte_count"]:
            raise ValueError("raw receipt mismatch: "+raw_name)
    return manifest

def validate_evidence(row, metrics, sources):
    metric=metrics[row["metric_id"]]
    source=sources[row["source_id"]]
    if row["asset"] not in ASSETS or metric["asset"]!=row["asset"] or row["claim_id"]!=f'{row["asset"]}-CLAIM':
        raise ValueError("asset/metric/claim identity mismatch")
    measure=metric["measures"].get(row["measure"])
    value = number(row["normalized_value"])
    if (measure!=row["unit"] or measure is None or not row["original_value"] or
            value<0 and row["measure"] not in metric.get("signed_measures",())):
        raise ValueError("metric/unit/value mismatch")
    if source["url"]!=row["url"] or source["raw_response_sha256"]!=row["sha256"] or not re.fullmatch("[a-f0-9]{64}",row["sha256"]):
        raise ValueError("invalid source provenance")
    if len(set(row["dependencies"]))!=len(row["dependencies"]) or not set(row["dependencies"])<=sources.keys() or row["source_id"] in row["dependencies"]:
        raise ValueError("invalid source dependencies")
    observed,published,acquired,verified=(clock(row[k]) for k in CLOCK_FIELDS)
    if acquired is None or verified is None or verified<acquired or observed and observed>acquired or published and published>acquired:
        raise ValueError("invalid evidence chronology")
    if acquired!=clock(source["acquired_at"]) or row["status"] not in {"VERIFIED_CHAIN_READ","ATTRIBUTED_PROVIDER","ATTRIBUTED_PUBLISHER","STALE_HISTORICAL_REFERENCE"}:
        raise ValueError("invalid acquisition or verification status")
    if row["kind"]!="DESCRIPTIVE_ACQUISITION" or not row["limitations"] or not row["definition"]:
        raise ValueError("descriptive data cannot be promoted")
    return row

def eligible_at(row, cutoff):
    effective,acquired,published=map(clock,(row["effective_at"],row["first_acquired_at"],row["published_at"]))
    return bool(row.get("kind")=="PROSPECTIVE" and effective and acquired and effective<=cutoff and acquired<=cutoff
                and (published is None or published<=cutoff))

def comparable(a,b):
    keys=("asset","metric_id","measure","unit","definition","scope_id")
    return all(a.get(k) is not None and a[k]==b.get(k) for k in keys)

def comparable_chain(rows):
    """Check revision links without reinterpreting prior rows."""
    seen={}
    last_compatible={}
    for row in rows:
        ident=row["id"]
        key=tuple(row[k] for k in ("asset","metric_id","measure","unit","definition","scope_id"))
        if ident in seen or row["previous_comparable"]!=last_compatible.get(key):
            raise ValueError("duplicate evidence or invalid prior comparable row")
        parent=row["supersedes"]
        if parent and (parent not in seen or not comparable(seen[parent],row)):
            raise ValueError("invalid superseding record")
        if row["revision_history"]!=([*seen[parent]["revision_history"],parent] if parent else []):
            raise ValueError("invalid revision history")
        seen[ident]=row
        last_compatible[key]=ident
    return seen

def scenario_return(value, entry):
    value,entry=number(value),number(entry)
    if value<0 or entry<=0:
        raise ValueError("invalid valuation or entry units")
    return value/entry-1

def break_even(gain, loss, cost):
    gain,loss,cost=map(number,(gain,loss,cost))
    if gain<=0 or not 0<loss<=1 or not 0<=cost<gain:
        raise ValueError("requires return-equivalent positive gain and feasible loss/cost fractions")
    return (loss+cost)/(gain+loss)

def threshold(rule, rows):
    result={"status":"MISSING_COMPARABLE_EVIDENCE","distance":None,"previous":None,"first_observed_crossing":None}
    if not rows or any(row.get("metric_id")!=rule["metric_id"] or row.get("measure")!=rule["measure"] for row in rows):
        return result
    try:
        at=lambda row: clock(row["effective_at"])
        rows=sorted(rows,key=at)
        if any(not row.get("threshold_eligible") or not comparable(rows[-1],row)
               or at(row) is None or clock(row["first_acquired_at"])<at(row) for row in rows):
            return result
        times=[at(row) for row in rows]
        if len(set(times))!=len(times):
            return result
        cutoff=number(rule["threshold"])
        values=[number(row["normalized_value"]) for row in rows]
        operator=rule["operator"]
        previous=None
        crossed=False
        if operator=="change_up":
            if len(rows)<3 or any(b-a!=timedelta(days=7) for a,b in zip(times[-3:],times[-2:])) or min(values[-3:-1])<=0:
                return result
            most_recent=values[-1]/values[-2]-1
            previous=values[-2]/values[-3]-1
            tests=[(times[i]-times[i-1]==timedelta(days=7) and values[i-1]>0 and
                    values[i]/values[i-1]-1>=cutoff) for i in range(1,len(rows))]
        elif operator=="consecutive":
            if len(rows)<3 or any(row.get("flow_type")!="EXECUTED_BUYBACK" or number(row.get("usd_spent",0))<=0
                                  or not row.get("spend_reconciled") for row in rows):
                return result
            if any(b-a!=timedelta(days=1) for a,b in zip(times[-3:],times[-2:])):
                return result
            most_recent=min(values[-3:])
            previous=min(values[-4:-1]) if len(rows)>=4 and times[-3]-times[-4]==timedelta(days=1) else None
            tests=[None]+[None]+[times[i]-times[i-2]==timedelta(days=2) and times[i]-times[i-1]==timedelta(days=1)
                                 and min(values[i-2:i+1])>=cutoff for i in range(2,len(rows))]
        elif operator=="cross_up":
            if len(rows)<2 or ("loan" in rule["measure"] and any(not row.get("terms_verified") for row in rows)):
                return result
            most_recent,previous=values[-1],values[-2]
            tests=[value>=cutoff for value in values]
        else:
            raise ValueError("unregistered operator")
        last_pair=tests[-2:]
        crossed=len(last_pair)==2 and last_pair==[False,True]
        first_index=next((i for i in range(1,len(tests)) if tests[i-1:i+1]==[False,True]),None)
        if first_index is not None and operator=="change_up":
            first_index+=1
        first=(rows[first_index]["first_acquired_at"] if first_index is not None else None)
        return {"status":"CANDIDATE_CROSSING" if crossed else "AT_OR_ABOVE" if most_recent>=cutoff else "BELOW",
            "distance":str(cutoff-most_recent),"previous":str(previous) if previous is not None else None,
            "first_observed_crossing":first}
    except (ValueError,TypeError,KeyError):
        return result

def probability_sensitivity(gain, loss, cost, coordinates):
    gain,loss,cost=map(number,(gain,loss,cost))
    boundary=break_even(gain,loss,cost)
    rows=[]
    for value in coordinates:
        p=number(value)
        if not 0<=p<=1:
            raise ValueError("probability sensitivity coordinate outside [0, 1]")
        rows.append({"coordinate":str(p),"estimated_probability":False,
                     "conditional_expression_value":str(p*gain-(1-p)*loss-cost),
                     "break_even":str(boundary)})
    return rows

def outcome(event, points, now_at, hours, window_minutes=5):
    if hours not in (24,72,168):
        raise ValueError("unregistered outcome horizon")
    start=clock(event["event_at"])
    end=start+timedelta(hours=hours)
    if now_at < end:
        return {"status":"PENDING","return":None,"btc_relative_return":None,"mfe":None,"mae":None}
    def choose(asset, at):
        eligible=[p for p in points if p["asset"]==asset and p["venue"]==event["venue"]
                  and p["quote"]==event["quote"] and number(p["price"])>0
                  and at-timedelta(minutes=window_minutes)<=clock(p["effective_at"])<=at
                  and clock(p["first_acquired_at"])<=now_at]
        return max(eligible,key=lambda p:clock(p["effective_at"])) if eligible else None
    asset=event["asset"]
    first,last=choose(asset,start),choose(asset,end)
    btc0,btc1=choose("BTC",start),choose("BTC",end)
    if not first or not last:
        return {"status":"UNKNOWN","return":None,"btc_relative_return":None,"mfe":None,"mae":None}
    ret=scenario_return(last["price"],first["price"])
    relative=str(ret-scenario_return(btc1["price"],btc0["price"])) if btc0 and btc1 else None
    interval=timedelta(hours=1)
    at=start+interval
    path=[]
    while at<end:
        p=choose(asset,at)
        if p is None:
            break
        path.append(number(p["price"]))
        at+=interval
    lengths_complete=at==end and len(path)>=23
    path.extend([number(first["price"]),number(last["price"])])
    return {"status":"VERIFIED_ENDPOINTS","return":str(ret),"btc_relative_return":relative,
            "mfe":str(scenario_return(max(path),first["price"])) if lengths_complete else None,
            "mae":str(scenario_return(min(path),first["price"])) if lengths_complete else None}

class Visible(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts=[]; self.hidden=[]
    def handle_starttag(self,tag,attrs):
        if tag in {"head","template","style","script"}:
            self.hidden.append(tag)
    def handle_endtag(self,tag):
        if self.hidden and self.hidden[-1]==tag:
            self.hidden.pop()
    def handle_data(self,data):
        if not self.hidden and data.strip():
            self.parts.append(data.strip())

def text(body):
    parser=Visible()
    parser.feed(body)
    return " ".join(parser.parts)

def match_money(label, value):
    found = re.search(label + r"\s*(\$?)([\d.,]+)([KMB])\b",value,re.I)
    if not found:
        return None
    normalized=number(found[2].replace(",",""))*{"K":1000,"M":10**6,"B":10**9}[found[3].upper()]
    return "".join(found.groups()), normalized

def project(capture):
    manifest=verify_manifest(capture)
    sources=manifest["sources"]
    metrics=registered_metrics()
    assets=registry("ASSET_REGISTRY")
    rows=[]
    parses={}
    def body(key):
        row=sources[key]
        return (capture/row["raw_file"]).read_text(encoding="utf-8") if row["access"]=="READ" else ""
    def load(key):
        try:
            ret=json.loads(body(key))
        except ValueError:
            return None
        return ret
    def add(metric, measure, original, value, source_id, definition, scope_id, limitations, effective="UNKNOWN", deps=(), mark="ATTRIBUTED_PROVIDER"):
        raw=sources[source_id]
        m=metrics[metric]
        asset=m["asset"]
        row={
            "id":f'{metric}-{measure}-{raw["raw_response_sha256"][:12]}',"asset":asset,"claim_id":f"{asset}-CLAIM",
            "metric_id":metric,"measure":measure,"original_value":str(original) if isinstance(original,int) else original,
            "normalized_value":str(number(value)),"unit":m["measures"][measure],"effective_at":effective,
            "published_at":"UNKNOWN","first_acquired_at":raw["acquired_at"],"last_verified_at":manifest["completed_at"],
            "source_id":source_id,"url":raw["url"],"sha256":raw["raw_response_sha256"],"dependencies":list(deps),
            "status":mark,"previous_comparable":None,"limitations":limitations,"definition":definition,
            "scope_id":scope_id,"supersedes":None,"revision_history":[],"kind":"DESCRIPTIVE_ACQUISITION",
        }
        # Original values are provider literals; numerical validation applies to normalized units.
        validate_evidence(row,metrics,sources)
        rows.append(row)
    identities={}
    spot=load("hyper-spot")
    if isinstance(spot,list) and len(spot)==2:
        tokens={row["index"]:row for row in spot[0]["tokens"]}
        native=[token for token in tokens.values() if token.get("name")=="HYPE" and token.get("fullName")=="Hyperliquid" and token.get("evmContract") is None]
        if len(native)==1 and "native gas token" in text(body("hyper-doc")).lower():
            token=native[0]
            pairs=[p for p in spot[0]["universe"] if p["tokens"]==[token["index"],0] and tokens[0]["name"]=="USDC"]
            quotes={p["coin"]:p for p in spot[1]}
            if len(pairs)==1 and pairs[0]["name"] in quotes:
                pair=pairs[0]["name"]
                contexts=quotes[pair]
                identities["HYPE"]={"chain":"HyperCore / HyperEVM 999","native_id":token["tokenId"],"native_gas":True,
                                    "erc20_contract":None,"spot_market":pair}
                add("HYPE-M01","spot_turnover",contexts["dayNtlVlm"],contexts["dayNtlVlm"],"hyper-spot",
                    "HyperCore HYPE/USDC dayNtlVlm, rolling day, per market","HYPE-USDC",
                    "Single pair. Venue aggregate and fees are separate. Effective time was not supplied.")
                values=[number(contexts[k]) for k in ("circulatingSupply","totalSupply")]
                if 0<=values[0]<=values[1]:
                    for measure,key in (("reported_circulating_supply","circulatingSupply"),("reported_total_supply","totalSupply")):
                        add("HYPE-M05",measure,contexts[key],contexts[key],"hyper-spot",f"API-reported {key}","HYPE-HYPERCORE",
                            "Attributable read without cap, bridge, unlock or burn reconciliation.")
                parses["hyper-spot"]="PARSED_NATIVE_IDENTITY_AND_METRICS"
    perps=load("hyper-perp")
    if identities.get("HYPE") and isinstance(perps,list) and len(perps)==2:
        pairs=[ctx for meta,ctx in zip(perps[0]["universe"],perps[1],strict=True) if meta["name"]=="HYPE"]
        if len(pairs)==1:
            val=pairs[0]["dayNtlVlm"]
            add("HYPE-M01","perp_coin_turnover",val,val,"hyper-perp","Venue HYPE perpetual dayNtlVlm","HYPE-PERP",
                "Single HYPE perpetual contract, not total Hyperliquid turnover.",deps=("hyper-spot",))
            parses["hyper-perp"]="PARSED_PER_CONTRACT_METRIC"
    block=load("eth-block")
    calls=load("eth-supplies")
    if isinstance(block,list) and isinstance(calls,list):
        chain={item["id"]:item.get("result") for item in block}
        results={item["id"]:item.get("result") for item in calls}
        final=chain["final"]
        at=datetime.fromtimestamp(int(final["timestamp"],16),timezone.utc).isoformat()
        receipt_block=final["number"]
        if chain["chain"]!="0x1" or any(call["params"][1]!=receipt_block for call in sources["eth-supplies"]["request"]):
            raise ValueError("chain or supply pin mismatch")
        for asset, doc in (("SKY","sky-doc"),("SYRUP","maple-doc")):
            contract=contracts_for(asset)
            if contract.lower() in body(doc).lower():
                identities[asset]={"chain":"Ethereum 1","address":contract,"block":int(receipt_block,16),"block_hash":final["hash"],"block_time":at}
        def supply(token):
            raw,dec=results.get(token+"-supply"),results.get(token+"-decimals")
            if not raw or not dec or int(dec,16)!=18:
                raise ValueError("missing result or unsupported decimals for "+token)
            return str(token_units(raw))
        proof="Ethereum ERC-20 totalSupply"
        scope_note="Finalized Ethereum block "+str(int(receipt_block,16))+". "
        for asset,doc in (("SKY","sky-doc"),("SYRUP","maple-doc")):
            if asset not in identities:
                continue
            val=supply(asset.lower())
            original=results[asset.lower()+"-supply"]
            add(f"{asset}-M04","ethereum_total_supply",original,val,"eth-supplies",proof+"; metric basis ERC20 totalSupply",
                asset+"-ETH",scope_note+"Ethereum issued contract total. Circulation, custody and bridges are separate.",at,("eth-block",doc),"VERIFIED_CHAIN_READ")
        if "SKY" in identities:
            for token in ("dai","usds"):
                value=supply(token)
                add("SKY-M01",f"{token}_supply",results[token+"-supply"],value,"eth-supplies",proof,token.upper()+"-ETH",
                    scope_note+"Base ERC20 supply at the same block. No savings token balances or bridged replicas are added.",at,("eth-block","sky-routes"),"VERIFIED_CHAIN_READ")
            total=str(token_units(int(results["dai-supply"],16)+int(results["usds-supply"],16)))
            add("SKY-M01","combined_issuer_supply",total,total,"eth-supplies",proof+"; DAI plus USDS token units",
                "DAI-USDS-ISSUER-SUM",scope_note+"Gross Ethereum issued token units, unadjusted for reserve/escrow offsets, not economic circulating supply or USD mark.",at,("eth-block","sky-routes"),"VERIFIED_CHAIN_READ")
        parses["eth-supplies"]="PARSED_FINALIZED_ETHEREUM_CONTRACT_CALLS"
        parses["eth-block"]="PARSED_FINALIZED_BLOCK_CLOCK"
    sky_text=text(body("sky-accounts"))
    recorded=match_money(r"totaling\s*",sky_text[sky_text.lower().find("protocol-held sky"):]) if "end of q1 2026" in sky_text.lower() else None
    if recorded and recorded[0]=="$146M":
        literal,normalized=recorded
        add("SKY-M05","historical_protocol_held_sky",literal,normalized,"sky-accounts",
            "Publisher Q1 2026 USD valuation of protocol-held SKY","SKY-PROTOCOL-HELD-Q1",
            "Historical publisher reference with period end only. It is neither liquid cash nor a comparable current buffer.",
            "2026-03-31T23:59:59+00:00",mark="STALE_HISTORICAL_REFERENCE")
        parses["sky-accounts"]="PARSED_HISTORICAL_REFERENCE_ONLY"
    for source_id,metric,measure,label,definition in (
        ("maple-portfolio","SYRUP-M01","publisher_aum",r"Assets Under Management","Publisher total AUM"),
        ("maple-portfolio","SYRUP-M01","publisher_deposits",r"Deposits","Publisher total deposits"),
        ("maple-financial","SYRUP-M02","gross_revenue_12m",r"Gross revenue · last 12 months","Publisher gross revenue, trailing 12 months"),
        ("maple-financial","SYRUP-M02","protocol_revenue_12m",r"Protocol revenue · last 12 months","Publisher protocol revenue, trailing 12 months"),
        ("maple-financial","SYRUP-M03","publisher_treasury_balance",r"Current reserves\s+SYRUP","Publisher DAO + SSF SYRUP balance"),
    ):
        match=match_money(label,text(body(source_id)))
        if match:
            literal,value=match
            add(metric,measure,literal,value,source_id,definition,measure.upper(),
                "Publisher display captured. Effective and publication times are unknown; may be rounded or revised.",mark="ATTRIBUTED_PUBLISHER")
            parses[source_id]="PARSED_PUBLISHER_DISPLAY"
    enrich(sources, load, body, add, identities, parses, number, token_units)
    prices=[]
    for asset in (*ASSETS,"BTC"):
        key="price-"+asset.lower()
        result=load(key)
        src=sources[key]
        try:
            if not isinstance(result,dict) or number(result["price"])<=0 or clock(result["time"])>clock(src["acquired_at"]):
                continue
            if not isinstance(result["trade_id"], int):
                continue
        except (KeyError, ValueError, TypeError):
            continue
        prices.append({"asset":asset,"venue":"Coinbase Exchange","quote":"USD","kind":"DESCRIPTIVE_ACQUISITION",
            "price":result["price"],"trade_id":result["trade_id"],"effective_at":result["time"],
            "first_acquired_at":src["acquired_at"],"source_id":key,"sha256":src["raw_response_sha256"],
            "redistribution":"LOCAL_PRIVATE_ONLY"})
        parses[key]="PARSED_PRIVATE_LAST_TRADE"
    for key in sources:
        parses.setdefault(key,"REFERENCE_OR_UNQUALIFIED" if sources[key]["access"]=="READ" else sources[key]["access"])
    comparable_chain(rows)
    return manifest, identities, rows, prices, parses

def contracts_for(asset):
    return CONTRACTS[asset.lower()]

def verify_graph(graph):
    nodes={node["id"]:node for node in graph["nodes"]}
    if len(nodes)!=len(graph["nodes"]) or any(node["type"] not in TYPES for node in nodes.values()):
        raise ValueError("invalid graph nodes")
    unique=set()
    for edge in graph["edges"]:
        key=(edge["from"],edge["type"],edge["to"])
        if key in unique or edge["type"] not in ROLES or edge["from"] not in nodes or edge["to"] not in nodes or edge["from"]==edge["to"]:
            raise ValueError("invalid graph edges")
        unique.add(key)
    return graph

def create_graph(rows, manifest, capture_end):
    metrics=registered_metrics()
    assets=registry("ASSET_REGISTRY")
    rules=registry("THRESHOLD_REGISTER")
    risks=registry("RISK_REGISTER")
    scenarios=registry("VALUATION_SCENARIOS")
    nodes=[]; edges=[]
    def node(ident,kind,asset,label,**metadata):
        nodes.append(dict(id=ident,type=kind,asset=asset,label=label,**metadata))
    def edge(a,kind,b):
        edges.append({"from":a,"to":b,"type":kind})
    for asset,a in assets.items():
        claim=asset+"-CLAIM"
        node(claim,"CLAIM",asset,a["mechanism"],description=a["claim"])
        node(asset+"-GAP","GAP",asset,"Independent qualification gap",description=a["challenge"])
        edge(asset+"-GAP","QUALIFIES",claim)
        for risk,description in risks[asset].items():
            ident=asset+"-"+risk
            node(ident,"RISK",asset,description["description"],status=description["status"])
            edge(ident,"EXPOSES_RISK",claim)
        for scenario in scenarios[asset]:
            node(scenario["id"],"VALUATION_SCENARIO",asset,scenario["assumptions"],status=scenario["probability"])
            edge(scenario["id"],"DEPENDS_ON",claim)
        node(asset+"-OUTCOMES","OUTCOME",asset,"No registered prospective outcomes",status="NOT_STARTED")
        edge(asset+"-OUTCOMES","OUTCOME_OF",claim)
    for metric,row in metrics.items():
        node(metric,"METRIC",row["asset"],row["label"])
        edge(metric,"QUALIFIES",row["asset"]+"-CLAIM")
    for rule in rules:
        node(rule["id"],"STRUCTURAL_EVENT",rule["id"].split("-")[0],"Candidate threshold",status="PROVISIONAL_NOT_FROZEN")
        edge(rule["id"],"DEPENDS_ON",rule["metric_id"])
    used=set()
    for row in rows:
        for ident in [row["source_id"],*row["dependencies"]]:
            if ident not in used:
                provider=manifest["sources"][ident]
                node(ident,"SOURCE",provider["asset"],provider["publisher"],url=provider["url"])
                used.add(ident)
        node(row["id"],"EVIDENCE",row["asset"],row["measure"].replace("_"," "),**{"record":row})
        edge(row["id"],"QUALIFIES",row["metric_id"])
        edge(row["id"],"DERIVED_FROM",row["source_id"])
        for dependency in row["dependencies"]:
            edge(row["id"],"DEPENDS_ON",dependency)
        if row["supersedes"]:
            edge(row["id"],"SUPERSEDES",row["supersedes"])
    shots=[
        {"id":day+"-00Z","label":day+" · 00:00 UTC","intended_cutoff":day+"T00:00:00+00:00",
         "status":"HISTORICAL_SNAPSHOT_UNVERIFIED","captured_at":None,"evidence_ids":[]}
        for day in HISTORICAL
    ]
    shots.append({"id":"acq-"+capture_end[:10],"label":capture_end[:10]+" · actual acquisition",
        "intended_cutoff":None,"status":"DESCRIPTIVE_ASYNCHRONOUS_CAPTURE","captured_at":capture_end,
        "evidence_ids":[row["id"] for row in rows]})
    return verify_graph({"schema":"se-mvr-graph-v1","nodes":nodes,"edges":edges,"snapshots":shots})

def initialize(capture):
    manifest, identities, rows, prices, parses=project(capture)
    end=manifest["completed_at"]
    graph=create_graph(rows,manifest,end)
    metrics=registered_metrics()
    baseline={"schema":"se-mvr-baseline-v1","cuts":graph["snapshots"],"capture_started_at":manifest["started_at"],
        "capture_completed_at":end,"verified_asset_identities":identities,"prices":{"private_source_records":len(prices),
        "status":"LOCAL_PRIVATE_ONLY"},"prospective_records":0,
        "coverage":{asset:{"observed_groups":sorted({row["metric_id"] for row in rows if row["asset"]==asset and row["status"]!="STALE_HISTORICAL_REFERENCE"}),
                          "stale_reference_groups":sorted({row["metric_id"] for row in rows if row["asset"]==asset and row["status"]=="STALE_HISTORICAL_REFERENCE"}),
                          "group_total":sum(item["asset"]==asset for item in metrics.values())} for asset in ASSETS}}
    for kind,data in (("DAILY_BASELINE",baseline),("EVIDENCE_GRAPH",graph),("SOURCE_MANIFEST",
        {**manifest,"interpretation":parses,"raw_retention":"OUTSIDE_GIT_AND_OWNER_ARCHIVE",
         "historical_coverage":"No verified cutoff snapshot for any of the requested dates."})):
        append_file(REG/f"SE_MVR_{kind}.json",json_bytes(data))
    append_file(REG/"SE_MVR_RAW_RESPONSE_HASHES.sha256",(capture/"raw.sha256").read_bytes())
    for name in ("EVENT_REGISTRY","OUTCOME_REGISTRY"):
        append_file(REG/f"SE_MVR_{name}.jsonl",b"")
    append_file(capture/"price-observations.jsonl",b"".join(json_bytes(p).replace(b"\n",b" ") + b"\n" for p in prices))
    return baseline

def with_capture_rows(earlier, incoming):
    seen=comparable_chain(earlier)
    latest={}
    for row in earlier:
        latest[(row["metric_id"],row["measure"],row["scope_id"],row["definition"])]=row
    timed = {(row["metric_id"], row["measure"], row["scope_id"], row["definition"], row["effective_at"]): row
             for row in earlier if row["effective_at"] != "UNKNOWN" and row["status"] == "VERIFIED_CHAIN_READ"}
    additions=[]
    for existing in incoming:
        row=dict(existing)
        if row["id"] in seen:
            continue
        key=(row["metric_id"],row["measure"],row["scope_id"],row["definition"])
        timed_key = (*key, row["effective_at"])
        prior = timed.get(timed_key)
        if prior and row["status"] == "VERIFIED_CHAIN_READ":
            if number(prior["normalized_value"]) != number(row["normalized_value"]):
                raise ValueError("conflicting immutable observation at an existing effective time")
            continue
        row["previous_comparable"]=latest.get(key,{}).get("id")
        latest[key]=row
        additions.append(row)
    comparable_chain([*earlier,*additions])
    return additions

def captures():
    base=registry("EVIDENCE_GRAPH")
    sources=registry("SOURCE_MANIFEST")
    rows=[node["record"] for node in base["nodes"] if node["type"]=="EVIDENCE"]
    shots=list(base["snapshots"])
    manifest={"sources":dict(sources["sources"])}
    for path in sorted((REG/"captures").glob("*.json")):
        receipt=read(path)
        if path.stem != receipt["snapshot"]["id"] or clock(receipt["snapshot"]["captured_at"])<=clock(shots[-1]["captured_at"]):
            raise ValueError("capture journal identity or order mismatch")
        manifest["sources"].update(receipt["sources"])
        for row in receipt["evidence"]:
            validate_evidence(row,registered_metrics(),receipt["sources"])
        rows.extend(receipt["evidence"])
        comparable_chain(rows)
        if receipt["snapshot"]["evidence_ids"]!=[row["id"] for row in receipt["evidence"]]:
            raise ValueError("capture references undeclared evidence")
        # Replayed source bytes can cite an earlier immutable observation. The
        # earlier effective and acquisition times remain attached to that row.
        repeats = [
            row["id"] for row in rows if row["id"] not in receipt["snapshot"]["evidence_ids"]
            and (source := receipt["sources"].get(row["source_id"]))
            and source["access"] == "READ" and source["raw_response_sha256"] == row["sha256"]
        ]
        shots.append({**receipt["snapshot"], "reverified_ids":repeats})
    return base,manifest,rows,shots

def loaded_graph():
    base,manifest,rows,shots=captures()
    if len(shots)==len(base["snapshots"]):
        return verify_graph(base)
    graph=create_graph(rows,manifest,shots[-1]["captured_at"])
    graph["snapshots"]=shots
    return verify_graph(graph)

def append_capture(capture):
    manifest,identities,rows,prices,parses=project(capture)
    end=manifest["completed_at"]
    base,_,existing,shots=captures()
    required=registry("DAILY_BASELINE")["verified_asset_identities"]
    for asset,current in identities.items():
        original=required[asset]
        for field in ("chain","address","native_id"):
            if current.get(field)!=original.get(field):
                raise ValueError("capture changes verified asset identity")
    snapshot_id="capture-"+clock(end).strftime("%Y%m%dT%H%M%S%fZ")
    directory=REG/"captures"
    directory.mkdir(exist_ok=True)
    path=directory/(snapshot_id+".json")
    def store_prices():
        append_file(capture/"price-observations.jsonl",b"".join(
            (json.dumps(price,sort_keys=True,separators=(",",":"))+"\n").encode() for price in prices))
        if "r03-holders" in manifest["sources"]:
            store_references(snapshot_id,references(prices,manifest["sources"],snapshot_id,end,clock))
    if path.exists():
        receipt=read(path)
        if receipt["sources"]!=manifest["sources"]:
            raise ValueError("capture identity collision")
        store_prices()
        return receipt["snapshot"]
    if clock(manifest["started_at"])<=clock(shots[-1]["captured_at"]):
        raise ValueError("capture overlaps an earlier collection window")
    additions=with_capture_rows(existing,rows)
    snapshot={"id":snapshot_id,"label":end[:19].replace("T"," ")+" UTC · actual acquisition",
              "intended_cutoff":None,"captured_at":end,"status":"DESCRIPTIVE_ASYNCHRONOUS_CAPTURE",
              "evidence_ids":[row["id"] for row in additions]}
    store_prices()
    append_file(path,json_bytes({"schema":"se-mvr-capture-append-v1","snapshot":snapshot,
                                 "evidence":additions,"sources":manifest["sources"],"parses":parses}))
    return snapshot

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture",type=Path)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--initialize-baseline",action="store_true")
    mode.add_argument("--append-capture",action="store_true")
    args=parser.parse_args()
    if args.initialize_baseline:
        print(json_bytes(initialize(args.capture)).decode())
    elif args.append_capture:
        print(json_bytes(append_capture(args.capture)).decode())
    else:
        manifest=verify_manifest(args.capture)
        graph=verify_graph(registry("EVIDENCE_GRAPH"))
        assert registry("SOURCE_MANIFEST")["sources"]==manifest["sources"]
        assert (REG/"SE_MVR_RAW_RESPONSE_HASHES.sha256").read_bytes()==(args.capture/"raw.sha256").read_bytes()
        for node in graph["nodes"]:
            if node["type"]=="EVIDENCE":
                validate_evidence(node["record"],registered_metrics(),manifest["sources"])
        print("PASS: raw hashes, published-term boundaries, typed graph and evidence provenance")

if __name__=="__main__":
    main()
