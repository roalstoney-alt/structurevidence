#!/usr/bin/env python3
"""Build mirrored static MVR pages for the existing StructEvidence site."""
import argparse
from html import escape as h
import json
from pathlib import Path

from se_mvr import ASSETS, clock, loaded_graph, registered_metrics, registry, verify_graph
from se_mvr_collect import ROOT, json_bytes
from se_mvr_visual import (
    STATES, display_time, graph_svg, overview_graph, projection, read_log,
    retrospective, risk_markup, state_legend, timeline,
)

from se_mvr_r03_visual import measure_table, risk_panel, thresholds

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
<link rel="icon" href="/assets/favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/assets/product.css">
<link rel="stylesheet" href="/assets/se-mvr.css">
<link rel="stylesheet" href="/assets/se-mvr-ui-002.css">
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

def asset_page(asset,identity,records,metrics,graph,rules,risks,events,outcomes,view):
    source_sections=[]
    for metric in view["slots"]:
        rows=[row for row in records if row["metric_id"]==metric]
        fallback=''.join(observation(row) for row in rows) or '<p>No observation is registered for this metric.</p>'
        source_sections.append(f'<details class="atlas-record" id="record-{metric}"><summary>{h(metrics[metric]["label"])}</summary>{fallback}</details>')
    date_options=''.join(
        f'<button type="button" data-date="{h(row["id"])}" data-gap="{str(not row["captured_at"]).lower()}" aria-label="{h(row["label"])}" aria-pressed="{str(row["id"]==view["default"]).lower()}">'
        +h(clock(row["captured_at"]).strftime("%d %b %H:%M") if row["captured_at"]
            else clock(row["intended_cutoff"]).strftime("%d %b")+" · cutoff")
        +'</button>' for row in view["captures"])
    real_count=len(view["real_replay"])
    acquisition=next(row for row in view["captures"] if row["id"]==view["default"])
    replay_boundary="One actual snapshot. Playback is unavailable." if real_count==1 else (
        "The replay includes actual captures only. Select an unverified cutoff to see its gaps." if real_count else
        "No actual observations are available for replay.")
    payload=json.dumps({**view,"states":STATES},ensure_ascii=False).replace("<","\\u003c")
    sky_note=link(ROUTE+"sky/supply-flows-2026-12-25/", "SKY supply flows · 25 Dec 2026") if asset=="SKY" else ""
    static_disabled=" disabled" if real_count<2 else ""
    return f'''<header class="atlas-asset-head">
<p class="eyebrow">SE-MVR-001 · Evidence evolution</p>
<h1>{asset} <span>{h(identity["mechanism"])}</span></h1>
<nav class="mvr-links" aria-label="Asset sections">{link("#evolution","Evidence Evolution")}{link("#chain","Evidence Chain")}{link("#history","Record History")}{link("#validation","Prospective Validation")}{sky_note}</nav></header>
<section class="atlas-case" id="evolution" data-mvr-asset="{asset}" aria-labelledby="evolution-title">
<div class="atlas-section-title"><h2 id="evolution-title">Structural evidence</h2><a href="evidence.json">Evidence graph JSON</a></div>
<div class="atlas-replay"><div id="replay-date" role="group" aria-label="Observation date and time in UTC" aria-describedby="replay-note">{date_options}</div>
<div class="atlas-transport" role="group" aria-label="Replay controls">
<button type="button" id="replay-prev" aria-describedby="replay-note" disabled>Previous</button>
<button type="button" id="replay-play" aria-describedby="replay-note" aria-pressed="false"{static_disabled}>Play</button>
<button type="button" id="replay-next" aria-describedby="replay-note" disabled>Next</button>
<button type="button" id="replay-reset" aria-describedby="replay-note" disabled>Reset</button></div>
<p id="replay-note">{h(replay_boundary)}</p></div>
<p id="replay-state" role="status">Actual acquisition · {h(display_time(acquisition["captured_at"]))}</p>
<div class="atlas-case-grid"><div class="atlas-canvas">
{graph_svg(asset,metrics,view,detailed=True)}
<p class="atlas-edge-key">Lines show registered claim relationships. A dashed line marks missing or stale evidence for the selected date.</p>
{state_legend()}
{risk_markup(asset,identity,graph)}</div>
<aside id="node-inspector" class="atlas-inspector" aria-label="Source inspection" aria-live="polite">
<h3>Working claim</h3><p>{h(identity["claim"])}</p><p>Select a graph node to inspect its observations, lineage and original source.</p>
<p>{link("#source-register","Browse source records")}</p></aside></div>
{measure_table(view,metrics,rules)}
<noscript><p>The initial graph and source records are readable without JavaScript. Date and playback controls require JavaScript.</p></noscript>
<script type="application/json" id="atlas-data">{payload}</script>
</section>
<section class="mvr-section" id="chain"><h2>Evidence Chain</h2><p>{h(identity["challenge"])} The graph marks contradictions only where a registered evidence relationship supports them.</p>
<p>{h(identity["chain_scope"])} {link(identity["identity_source"],"Verify asset identity")}</p></section>
<section class="mvr-section" id="history"><h2>Record History</h2>
{retrospective(asset)}
<h3 id="source-register">Source records by metric</h3>{''.join(source_sections)}</section>
{thresholds([rule for rule in rules if rule["metric_id"].startswith(asset+"-")],records)}
{risk_panel(asset,risks)}
<section class="mvr-section atlas-validation" id="validation"><h2>Structural event and manifestation</h2>
<p>Candidate thresholds and market checkpoints are displayed separately. Prospective scoring remains on hold.</p>
{timeline(view,rules,events,outcomes)}</section>'''

def capture_summary(snapshots):
    """Count actual acquisitions once per snapshot, independent of asset count."""
    times=sorted(clock(row["captured_at"]) for row in snapshots if row.get("captured_at"))
    if not times:
        return "No acquisition has been recorded."
    dates={stamp.date() for stamp in times}
    period=times[0].strftime("%d %b %Y")
    if len(dates)>1:
        period+=" – "+times[-1].strftime("%d %b %Y")
    return (f"Latest capture · {display_time(times[-1].isoformat())}. "
            f"Recorded {len(times)} {'captures' if len(times)!=1 else 'capture'} across {len(dates)} UTC "
            f"{'dates' if len(dates)>1 else 'date'} ({period}).")


def site():
    a=registry("ASSET_REGISTRY"); metrics=registered_metrics(); rules=registry("THRESHOLD_REGISTER")
    graph=loaded_graph(); risks=registry("RISK_REGISTER")
    snapshots=graph["snapshots"]
    evidence=[node["record"] for node in graph["nodes"] if node["type"]=="EVIDENCE"]
    events=read_log("EVENT")
    outcomes=read_log("OUTCOME")
    views={asset:projection(asset,metrics,graph) for asset in ASSETS}
    maps=''.join(overview_graph(asset,a[asset],metrics,graph,views[asset],ROUTE+asset.lower()+"/",events) for asset in ASSETS)
    start=f'''<header class="atlas-landing"><p class="eyebrow">SE-MVR-001 · Market structure research</p>
<h1>Market Value Reconstruction</h1>
<p>Trace what was observed across HYPE, SKY and SYRUP, and where evidence stops.</p></header>
<section class="atlas-overview" aria-label="Three-asset structural overview">{maps}</section>
{state_legend()}
<section class="mvr-section"><h2>Read the research record</h2>
<p>{h(capture_summary(snapshots))} The daily cutoff is 00:00 UTC. Multiple captures on the same day count as one observation date. Historical reconstructions and unverified cutoffs are excluded.</p>
<p>HYPE tests how trading activity reaches token holders. SKY tests issuer surplus and capital resilience. SYRUP tests credit and redemption liquidity. The methodology links each hypothesis to its null and the graph links evidence to original sources.</p>
<p>{link(ROUTE+"methodology/","Methodology")} · {link(ROUTE+"validation/","Structural event and manifestation")}</p></section>'''
    files={ROUTE.strip("/")+"/index.html":frame("Market Value Reconstruction",ROUTE,start).encode()}
    for asset in ASSETS:
        route=ROUTE+asset.lower()+"/"
        records=[row for row in evidence if row["asset"]==asset]
        content=asset_page(asset,a[asset],records,metrics,graph,rules,risks,events,outcomes,views[asset])
        files[route.strip("/")+"/index.html"]=frame(asset+" evidence",route,content).encode()
        nodes=[node for node in graph["nodes"] if node["asset"]==asset]
        ids={node["id"] for node in nodes}
        linked=[edge for edge in graph["edges"] if edge["from"] in ids]
        targets={edge["to"] for edge in linked}
        nodes.extend(node for node in graph["nodes"] if node["id"] in targets-ids)
        asset_graph={"schema":graph["schema"],"asset":asset,"nodes":nodes,"edges":linked,"metrics":
                      {key:val for key,val in metrics.items() if val["asset"]==asset},
                      "thresholds":[rule for rule in rules if rule["id"].startswith(asset+"-")],"snapshots":
                      [{**shot,"evidence_ids":[ident for ident in shot["evidence_ids"] if ident in ids],
                        "reverified_ids":[ident for ident in shot.get("reverified_ids",()) if ident in ids]} for shot in snapshots]}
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
    timelines=''.join(f'<section class="mvr-section" id="timeline-{asset.lower()}"><h2>{asset} structural timeline</h2>'
                      +timeline(views[asset],rules,events,outcomes)+'</section>' for asset in ASSETS)
    validation='<div class="atlas-landing"><p class="eyebrow">SE-MVR-001 · Prospective validation</p><h1>Structural event and manifestation</h1><p>Observation, crossing and outcome clocks remain separate.</p></div>'+timelines+validation[validation.index('<section'):]
    validation+='<section class="mvr-section"><h2>Paper-only comparison</h2><ul>'+''.join(
        f'<li>{h(p["paper"][key])}</li>' for key in ("A","B","C"))+'</ul><p>'+h(p["paper"]["matching"])+'</p></section>'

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
