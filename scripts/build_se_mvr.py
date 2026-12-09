#!/usr/bin/env python3
"""Build mirrored static MVR pages for the existing StructEvidence site."""
import argparse
from html import escape as h
import json
from pathlib import Path

from se_mvr import ASSETS, loaded_graph, registry, verify_graph
from se_mvr_collect import ROOT, json_bytes

ROUTE="/research/market-value-reconstruction/"

def link(url, label):
    return f'<a href="{h(url,quote=True)}">{h(label)}</a>'

def frame(label, route, main):
    return f'''<!doctype html>
<html lang="en" class="mvr-document"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<title>{h(label)} | StructEvidence</title>
<link rel="canonical" href="https://structurevidence.org{route}">
<link rel="stylesheet" href="/assets/product.css">
<link rel="stylesheet" href="/assets/se-mvr.css">
<script src="/assets/se-mvr.js" defer></script>
</head>
<body class="product-site"><a class="skip-link" href="#main">Skip to content</a>
<header class="product-header"><nav class="mvr-site-nav" aria-label="StructEvidence">
{link("/","StructEvidence")}{link("/research/","Live Research")}{link("/cases/800vdc/","800V DC")}
</nav></header>
<main class="mvr-wrap" id="main"><nav class="mvr-links" aria-label="Market Value Reconstruction">
{link(ROUTE,"Overview")}{''.join(link(ROUTE+a.lower()+"/", a) for a in ASSETS)}
{link(ROUTE+"methodology/","Methodology")}{link(ROUTE+"validation/","Validation")}</nav>
{main}
</main></body></html>
'''

def value(row):
    integer, dot, fraction=row["normalized_value"].partition(".")
    return f"{int(integer):,}{dot}{fraction[:4]} {row['unit']}"

def observation(row):
    label=row["measure"].replace("_"," ")
    dep=", ".join(row["dependencies"]) if row["dependencies"] else "No dependency recorded"
    prior=row["previous_comparable"] or "Unavailable"
    revision=row["supersedes"] or "No superseding record"
    documentation={
        "eth-supplies":"https://ethereum.org/en/developers/docs/apis/json-rpc/#eth_call",
        "hyper-spot":"https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/spot",
        "hyper-perp":"https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals",
    }
    target=documentation.get(row["source_id"],row["url"])
    return f'''<details class="mvr-source"><summary>{h(label)} · {h(value(row))}</summary>
<dl class="mvr-detail"><dt>Original value</dt><dd>{h(str(row["original_value"]))}</dd>
<dt>Effective observation</dt><dd>{h(row["effective_at"])}</dd><dt>Source published</dt><dd>{h(row["published_at"])}</dd>
<dt>First acquired</dt><dd>{h(row["first_acquired_at"])}</dd><dt>Last verified</dt><dd>{h(row["last_verified_at"])}</dd>
<dt>Previous comparable</dt><dd>{h(prior)}</dd><dt>Verification</dt><dd>{h(row["status"])}</dd>
<dt>Source lineage</dt><dd>{h(dep)}</dd><dt>Revision</dt><dd>{h(revision)}</dd>
<dt>Original source</dt><dd>{link(target,"Open original source")}<br>{h(row["url"])}</dd><dt>SHA-256</dt><dd><code>{h(row["sha256"])}</code></dd></dl>
<p>{h(row["limitations"])}</p></details>'''

def validation_panel(asset,rules, observed):
    cards=[]
    for rule in rules:
        if asset and not rule["id"].startswith(asset+"-"):
            continue
        cards.append(f'''<li><strong>{h(rule["id"])}</strong><p>{h(rule["eligibility"])}</p>
<p><span class="mvr-badge">Missing comparable evidence</span> Distance unavailable · {h(rule["risk"])}</p>
<p>Previous observation unavailable · no registered crossing · no reference price · no matured outcome.</p></li>''')
    return f'''<h2>Prospective validation</h2>
<p><strong>Model not calibrated. Scoring on hold.</strong> Thresholds are provisional. There are no registered crossings or locked prospective price outcomes.</p>
<p>Price checkpoints are 24, 72 and 168 elapsed hours. Outcomes require matched same-venue observations, time coverage and verified rights.</p>
<ul class="mvr-blocks">{''.join(cards)}</ul>'''

def asset_page(asset,identity,records,metrics,graph,rules,risks):
    metric_ids=[key for key in metrics if key.startswith(asset+"-")]
    name=identity["mechanism"]
    captured=graph["snapshots"][-1]
    fresh_count=len({row["metric_id"] for row in records if row["status"]!="STALE_HISTORICAL_REFERENCE" and row["id"] in captured["evidence_ids"]})
    cards=[]
    for metric in metric_ids:
        shown=[row for row in records if row["metric_id"]==metric and row["id"] in captured["evidence_ids"]]
        tags=' '.join(sorted({row["status"] for row in shown})) or "MISSING_METRIC"
        summary=next((row["measure"].replace("_"," ")+" · "+value(row) for row in shown),"Comparable observation unavailable")
        cards.append(f'''<article class="mvr-node" data-metric="{metric}"><button type="button" data-inspect="{metric}" aria-controls="node-inspector">
<strong>{h(metrics[metric]["label"])}</strong><small data-summary>{h(summary)}</small><span class="mvr-badge" data-node-state>{h(tags.replace("_"," "))}</span></button></article>''')
    fallback=''.join(observation(row) for row in records)
    dates=''.join(f'<li>{h(item["label"])} <span class="mvr-badge">{h(item["status"].replace("_"," "))}</span></li>' for item in graph["snapshots"])
    risk_markup=''.join(f'<li><strong>{h(key)}</strong> {h(item["description"])}</li>' for key,item in risks[asset].items())
    return f'''<div class="mvr-hero"><p class="eyebrow">SE-MVR-001 · Structural evidence</p>
<h1>{asset}</h1><p class="mvr-lead">{h(name)}</p>
<p>{h(identity["chain_scope"])} {link(identity["identity_source"],"Verify asset identity")}</p>
<nav class="mvr-links" aria-label="Asset sections">{link("#chain","Evidence Chain")}{link("#evolution","Evidence Evolution")}{link("#history","Record History")}{link("#validation","Prospective Validation")}</nav></div>
<section class="mvr-section" id="chain">
<h2>Evidence Chain</h2><div class="mvr-highlight"><strong>Working claim</strong><p>{h(identity["claim"])}</p></div>
<div class="mvr-chain"><article><h3>Supporting observations</h3><p>{fresh_count} of six metric groups have at least one captured measure. Provider attribution and finality differ by row.</p><p>{link("#source-register","Inspect observed evidence")}</p></article>
<article><h3>Countercheck</h3><p>{h(identity["challenge"])}</p><p>Independent contradictory evidence remains unverified.</p></article>
<article><h3>Material risk and gap</h3><p>{h(identity["risk"])}</p><p>{link("#risks","See open risks")}</p></article></div>
</section>
<section class="mvr-section" id="evolution" data-mvr-asset="{asset}">
<div class="mvr-section-head"><div><h2>Evidence Evolution</h2><p>Replay registered cutoffs and the first captured observation. Gaps retain their dates.</p></div><a href="evidence.json">Evidence graph JSON</a></div>
<div class="mvr-controls">
<label for="replay-date">Observation or cutoff</label>
<select id="replay-date">{''.join(f'<option value="{h(item["id"])}"{" selected" if item==captured else ""}>{h(item["label"])}</option>' for item in graph["snapshots"])}</select>
<div class="mvr-transport"><button id="replay-prev" type="button">Previous</button><button id="replay-play" type="button" aria-pressed="false">Play</button><button id="replay-next" type="button">Next</button></div>
</div>
<p id="replay-state" role="status">Actual acquisition completed {h(captured["captured_at"])}. This asynchronous capture was after the intended cutoff.</p>
<div class="mvr-graph" aria-label="Evidence relationship graph">
<div class="mvr-graph-claim"><span class="mvr-badge">Working claim</span><strong>{h(name)}</strong><span>Six linked metric groups</span></div>
<svg class="mvr-edges" viewBox="0 0 900 60" preserveAspectRatio="none" aria-hidden="true"><path d="M450 0 V21 M150 21 H750 M150 21 V60 M450 21 V60 M750 21 V60"></path></svg>
<div class="mvr-metrics">{''.join(cards)}</div></div>
<div id="node-inspector" class="mvr-inspector" aria-live="polite"><h3>Source inspection</h3><p>Select a metric node to inspect its recorded value, provenance and connected evidence.</p></div>
<noscript><p>Date controls require JavaScript. The initial capture and full source register are shown on this page.</p></noscript>
</section>
<section class="mvr-section" id="history"><h2>Record History</h2><ul class="mvr-history">{dates}</ul>
<p>Append-only revisions retain the original evidence ID and response digest. There are no superseding entries in this baseline.</p>
<h3 id="source-register">Recorded sources and observations</h3>{fallback}</section>
<section class="mvr-section" id="risks"><h2>Open risks</h2><ul>{risk_markup}</ul><p>Risks remain distinct from the strength of an observation.</p></section>
<section class="mvr-section" id="validation">{validation_panel(asset,rules,records)}</section>'''

def site():
    a=registry("ASSET_REGISTRY"); metrics=registry("METRIC_REGISTRY"); rules=registry("THRESHOLD_REGISTER")
    graph=loaded_graph(); risks=registry("RISK_REGISTER")
    snapshots=graph["snapshots"]
    cards=[]
    evidence=[node["record"] for node in graph["nodes"] if node["type"]=="EVIDENCE"]
    snapshot_evidence=[row for row in evidence if row["id"] in set(snapshots[-1]["evidence_ids"])]
    view_counts={asset:len({row["metric_id"] for row in snapshot_evidence if row["asset"]==asset
                          and row["status"]!="STALE_HISTORICAL_REFERENCE"}) for asset in ASSETS}
    for asset,data in a.items():
        record=min((row for row in snapshot_evidence if row["asset"]==asset),key=lambda row: row["metric_id"],default=None)
        label=(record["measure"].replace("_"," ")+" · "+value(record)) if record is not None else "No observation verified"
        cards.append(f'''<article class="mvr-asset-card"><p class="eyebrow">{asset}</p><h2>{link(ROUTE+asset.lower()+"/",data["mechanism"])}</h2>
<dl class="mvr-detail"><dt>Working claim</dt><dd>{h(data["claim"])}</dd>
<dt>Key captured evidence</dt><dd>{h(label)}</dd><dt>Countercheck</dt><dd>{h(data["challenge"])}</dd>
<dt>Unresolved risk</dt><dd>{h(data["risk"])}</dd><dt>Actual acquisition</dt><dd>{h(record["first_acquired_at"] if record else "UNKNOWN")}</dd>
<dt>Freshness</dt><dd>{h(str(view_counts[asset])+" of 6 groups partially observed. Effective time varies by source.")}</dd></dl>
{link(ROUTE+asset.lower()+"/#evolution","Open evidence evolution")}</article>''')
    start=f'''<div class="mvr-hero"><p class="eyebrow">SE-MVR-001 · Research preview</p><h1>Market Value Reconstruction</h1>
<p class="mvr-lead">Can changes in structural evidence reveal changes in value before market prices reflect them?</p>
<p>Three asset cases track business activity, financial resilience, evidence quality and subsequent outcomes.</p>
<div class="mvr-status"><span class="mvr-badge">Descriptive baseline</span><span class="mvr-badge">Historical cutoffs unverified</span><span class="mvr-badge">Prospective scoring on hold</span></div></div>
<div class="mvr-cards">{''.join(cards)}</div>
<section class="mvr-section"><h2>What the baseline covers</h2><p>The first capture completed {h(snapshots[-1]["captured_at"])}. Dates marked unverified remain visible in each evidence replay. Predictive advantage and commercial demand are unestablished.</p>
<p>{link(ROUTE+"methodology/","Read the methodology")} · {link(ROUTE+"validation/","Inspect validation protocol")}</p></section>'''
    files={ROUTE.strip("/")+"/index.html":frame("Market Value Reconstruction",ROUTE,start).encode()}
    for asset in ASSETS:
        route=ROUTE+asset.lower()+"/"
        records=[row for row in evidence if row["asset"]==asset]
        content=asset_page(asset,a[asset],records,metrics,graph,rules,risks)
        files[route.strip("/")+"/index.html"]=frame(asset+" evidence",route,content).encode()
        nodes=[node for node in graph["nodes"] if node["asset"]==asset]
        ids={node["id"] for node in nodes}
        linked=[edge for edge in graph["edges"] if edge["from"] in ids]
        targets={edge["to"] for edge in linked}
        nodes.extend(node for node in graph["nodes"] if node["id"] in targets-ids)
        asset_graph={"schema":graph["schema"],"asset":asset,"nodes":nodes,"edges":linked,"metrics":
                      {key:val for key,val in metrics.items() if val["asset"]==asset},
                      "thresholds":[rule for rule in rules if rule["id"].startswith(asset+"-")],"snapshots":
                      [{**shot,"evidence_ids":[ident for ident in shot["evidence_ids"] if ident in ids]} for shot in snapshots]}
        verify_graph(asset_graph)
        files[route.strip("/")+"/evidence.json"]=json_bytes(asset_graph)
    hypotheses=registry("HYPOTHESIS_REGISTER"); p=registry("VALIDATION_PROTOCOL")
    methodology='<div class="mvr-hero"><p class="eyebrow">SE-MVR-001</p><h1>Methodology</h1><p class="mvr-lead">Evidence quality, value formation, risk and price outcomes stay separate.</p></div>'
    methodology+='<section class="mvr-section"><h2>Registered hypotheses and nulls</h2><ul class="mvr-blocks">'+''.join(
        f'<li><strong>{h(row["id"])} · {h(row["type"])}</strong><p>{h(row["hypothesis"])}</p><p>Null: {h(row["null"])}</p></li>' for row in hypotheses)+'</ul></section>'
    methodology+='<section class="mvr-section"><h2>Clocks and revisions</h2><p>Intended cutoff 00:00 UTC / 07:00 WIB. Original source publication, effective observation and first acquisition are separate clocks. Unknown publication times stay UNKNOWN. Revisions are explicit links.</p><p>Historical exposure and late acquisitions remain descriptive. Carried-forward data do not count as new evidence.</p></section>'
    scenario_rows=registry("VALUATION_SCENARIOS")
    methodology+='<section class="mvr-section"><h2>Conditional valuation and loss</h2><p>Return = scenario value ÷ reference entry − 1. Binary break-even = (loss + costs) ÷ (gain + loss). Scenario values remain unset except total-loss stress. PROBABILITY_NOT_ESTIMATED.</p><ul>'+''.join(
        f'<li><strong>{h(asset)}</strong><ul>'+''.join(f'<li>{h(row["assumptions"])}</li>' for row in scenario_rows[asset])+'</ul></li>' for asset in ASSETS)+'</ul></section>'
    validation='<div class="mvr-hero"><p class="eyebrow">SE-MVR-001</p><h1>Validation</h1><p class="mvr-lead">The candidate endpoint and paper comparison must be frozen before prospective scoring.</p></div>'
    validation+='<section class="mvr-section"><h2>Primary endpoint</h2><p>'+h(p["primary_endpoint"])+'</p><p>'+h(p["leakage"])+'</p><dl class="mvr-detail">'+''.join(
        f'<dt>{h(k)}</dt><dd>{h(v)}</dd>' for k,v in p["families"].items())+'</dl><p>'+h(p["candidate_acceptance"])+'</p><p>Minimum proposal: 180 prospective UTC dates, with at least 80% common-row coverage per asset.</p></section>'
    validation+='<section class="mvr-section"><h2>Paper-only comparison</h2><ul>'+''.join(
        f'<li>{h(p["paper"][key])}</li>' for key in ("A","B","C"))+'</ul><p>'+h(p["paper"]["matching"])+'</p></section>'
    validation+='<section class="mvr-section">'+validation_panel(None,rules,evidence)+'</section>'
    for slug,label,body in (("methodology","Methodology",methodology),("validation","Validation",validation)):
        route=ROUTE+slug+"/"
        files[route.strip("/")+"/index.html"]=frame(label,route,body).encode()
    return files

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check",action="store_true")
    check=parser.parse_args().check
    for rel,raw in site().items():
        for target in (ROOT/rel,ROOT/"docs"/rel):
            if check:
                if not target.exists() or target.read_bytes()!=raw:
                    raise SystemExit(f"MVR output differs: {target}")
            else:
                target.parent.mkdir(exist_ok=True,parents=True)
                if not target.exists() or target.read_bytes()!=raw:
                    target.write_bytes(raw)
    print("PASS: 6 routes and 3 evidence graphs, exact root/docs mirrors")

if __name__=="__main__":
    main()
