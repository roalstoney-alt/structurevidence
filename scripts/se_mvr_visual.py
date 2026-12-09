"""Presentation projection for the frozen MVR registries."""
from html import escape as h
from datetime import timedelta
from textwrap import wrap
import json

from se_mvr import clock, display_mapping, registry, number
from se_mvr_r03_visual import measurements
from se_mvr_r03_prices import read_references
from se_mvr_collect import REG

STATES = {
    "VERIFIED": ("✓", "Verified"),
    "PARTIALLY_VERIFIED": ("◐", "Partial"),
    "UNKNOWN": ("?", "Unknown"),
    "STALE": ("◷", "Stale"),
    "CONTRADICTING": ("×", "Contradicts"),
    "SUPERSEDED": ("↺", "Superseded"),
    "MATERIAL_RISK": ("!", "Material risk"),
}
SLOTS = ((5, 26), (5, 111), (5, 196), (243, 26), (243, 111), (243, 196))

def href(url, text):
    return f'<a href="{h(url,quote=True)}">{h(text)}</a>'

def evidence_by_id(graph):
    return {node["id"]:node["record"] for node in graph["nodes"] if node["type"]=="EVIDENCE"}

def read_log(name):
    return [json.loads(line) for line in (REG/f"SE_MVR_{name}_REGISTRY.jsonl").read_text().splitlines() if line.strip()]

def group_state(records, relationships, replacements):
    if not records:
        return "UNKNOWN"
    if all(row["id"] in replacements for row in records):
        return "SUPERSEDED"
    active=[row for row in records if row["id"] not in replacements]
    if "CONTRADICTS" in relationships:
        return "CONTRADICTING"
    if all(row["status"]=="STALE_HISTORICAL_REFERENCE" for row in active):
        return "STALE"
    if any(row["status"] in {"VERIFIED","VERIFIED_CHAIN_READ"} and row.get("group_qualification")=="COMPLETE" for row in active):
        return "VERIFIED"
    return "PARTIALLY_VERIFIED"

def projection(asset, metrics, graph):
    slots=[key for key,metric in metrics.items() if metric["asset"]==asset]
    if slots!=[f"{asset}-M{i:02d}" for i in range(1,7)]:
        raise ValueError(f"unexpected six-slot metric registry: {slots}")
    by_id=evidence_by_id(graph)
    nodes={node["id"]:node for node in graph["nodes"]}
    claim=nodes[f"{asset}-CLAIM"]
    scope={item["id"] for item in nodes.values() if item["asset"]==asset and item["type"] in {"METRIC","CLAIM","RISK","GAP"}}
    source_edges={key:[] for key in by_id}
    links={}
    for edge in graph["edges"]:
        if edge["from"] in source_edges:
            source_edges[edge["from"]].append(edge)
        if edge["from"] in slots and edge["to"]==claim["id"] and edge["type"] in {"QUALIFIES","SUPPORTS","CONTRADICTS","DEPENDS_ON"}:
            links.setdefault(edge["from"],[]).append(edge["type"])
    if set(links)!=set(slots):
        raise ValueError("the graph projection requires registered claim edges")
    mapping=display_mapping()
    captures=[]
    for shot in graph["snapshots"]:
        all_ids = [*shot["evidence_ids"],*shot.get("reverified_ids",())]
        visible={i for i in all_ids if i in by_id and by_id[i]["asset"]==asset}
        replacements={edge["to"] for i in visible for edge in source_edges[i] if edge["type"]=="SUPERSEDES"}
        groups={}
        for k in slots:
            ids=[i for i in all_ids if i in visible and by_id[i]["metric_id"]==k]
            related={edge["type"] for i in ids for edge in source_edges[i] if edge["to"] in scope}
            label=list(dict.fromkeys([*links[k],*sorted(related-{"QUALIFIES"})]))
            reading = measurements(k,ids,by_id,mapping)
            if reading.get("evidence_id") in shot.get("reverified_ids",()):
                reading.update(verification=reading["verification"]+" · same response bytes rechecked", change="UNKNOWN")
            groups[k]={"ids":ids,"state":group_state([by_id[i] for i in ids],label,replacements),
                       "relationships":label,"reading":reading}
        captures.append({"id":shot["id"],"label":shot["label"],"captured_at":shot["captured_at"],
                         "intended_cutoff":shot["intended_cutoff"],"status":shot["status"],"groups":groups})
    actual=[shot for shot in captures if shot["captured_at"] and any(group["ids"] for group in shot["groups"].values())]
    return {"asset":asset,"claim":claim["id"],"slots":slots,"captures":captures,"real_replay":[shot["id"] for shot in actual],
            "default":actual[-1]["id"] if actual else captures[-1]["id"]}

def graph_svg(asset, metrics, view, detailed=False):
    shot=next(row for row in view["captures"] if row["id"]==view["default"])
    ident="map-"+asset.lower()
    edges=[]; nodes=[]
    for key,(x,y) in zip(view["slots"],SLOTS,strict=True):
        group=shot["groups"][key]
        state=group["state"]
        label=metrics[key]["label"]
        left=x<180
        edge_end=x+112 if left else x
        join_x=129 if left else 231
        join_y=86+(y-26)*.29
        edge_label=" / ".join(group["relationships"])
        edges.append(f'<path data-edge="{key}" data-state="{state}" data-relation="{h(edge_label)}" '
                     f'd="M {edge_end} {y+31} C {join_x} {y+31} {join_x} {join_y} {join_x} {join_y}"><title>{h(edge_label)} · {key} to {view["claim"]}</title></path>')
        wrapped=wrap(label,width=16,break_long_words=False,break_on_hyphens=False)
        if len(wrapped)>2:
            raise ValueError("metric label exceeds reserved node space")
        label_markup="".join(f'<tspan x="{x+9}" y="{y+18+i*14}">{h(t)}</tspan>' for i,t in enumerate(wrapped))
        icon,tag=STATES[state]
        classes=f'class="atlas-node" data-metric="{key}" data-state="{state}"'
        if detailed:
            start=f'<a {classes} href="#record-{key}" data-inspect="{key}" aria-label="{h(label)} · {state.replace("_"," ").lower()}">'
            close='</a>'
        else:
            start=f'<g {classes}>'
            close='</g>'
        nodes.append(f'''{start}<title>{h(label)} · {h(state.replace("_"," "))}</title>
<rect x="{x}" y="{y}" width="112" height="74" rx="8"/>
<text class="atlas-node-name">{label_markup}</text><text class="atlas-node-value" data-node-value x="{x+9}" y="{y+49}">{h(group["reading"]["compact"])}</text><text class="atlas-node-status" data-node-status x="{x+9}" y="{y+65}">{icon} {tag}</text>{close}''')
    return f'''<svg class="atlas-graph" id="{ident}" data-graph="{asset}" data-claim="{view["claim"]}" viewBox="0 0 360 280"
role="{'group' if detailed else 'img'}" aria-labelledby="{ident}-label {ident}-desc">
<title id="{ident}-label">{asset} structural evidence graph</title><desc id="{ident}-desc">Six registered metric groups around the working claim. Labels distinguish coverage and missing evidence.</desc>
<g class="atlas-edges" aria-hidden="true">{''.join(edges)}</g>
<g class="atlas-claim"><rect x="129" y="75" width="102" height="124" rx="17"/><text x="180" y="126">{asset}</text>
<text x="180" y="148">WORKING</text><text x="180" y="161">CLAIM</text></g>
{''.join(nodes)}</svg>'''

def state_legend():
    keys=("VERIFIED","PARTIALLY_VERIFIED","UNKNOWN","STALE","CONTRADICTING","SUPERSEDED","MATERIAL_RISK")
    return '<ul class="atlas-legend" aria-label="Graph state legend">'+''.join(
        f'<li data-state="{key}"><span aria-hidden="true">{STATES[key][0]}</span> {h(key.replace("_"," ").capitalize())}</li>' for key in keys)+'</ul>'

def display_time(value):
    if not value or value=="UNKNOWN":
        return "Unknown"
    return clock(value).strftime("%d %b %Y · %H:%M UTC")

def risk_markup(asset,identity, graph):
    risk_id=asset+"-R1"
    assert {"from":risk_id,"to":asset+"-CLAIM","type":"EXPOSES_RISK"} in graph["edges"]
    return f'<p class="atlas-risk" data-state="MATERIAL_RISK" data-risk="{risk_id}"><strong>! Material risk</strong> {h(identity["risk"])}</p>'

def overview_graph(asset, identity, metrics, graph, view, route, events):
    shot=next(row for row in view["captures"] if row["id"]==view["default"])
    groups=shot["groups"]
    partial=sum(row["state"]=="PARTIALLY_VERIFIED" for row in groups.values())
    registered=[row for row in events if row["asset"]==asset]
    latest=max(registered,key=lambda row:clock(row["event_at"])) if registered else None
    count=f"{partial}/6 partially verified"
    return f'''<article class="atlas-overview-map" data-overview="{asset}">
<header><h2>{href(route,asset)}</h2><p>{h(identity["mechanism"])}</p></header>
{graph_svg(asset,metrics,view)}
<p class="atlas-coverage"><strong>{count}</strong><span>{h(display_time(shot["captured_at"]))}</span></p>
<p class="atlas-event-label">{h("Latest event: "+latest["event_id"] if latest else "No registered structural event")}</p>
{risk_markup(asset,identity,graph)}
{href(route,"Open "+asset+" evidence evolution →")}</article>'''

def retrospective(asset):
    rows=registry("HISTORICAL_CHAIN_WITNESSES")["rows"]
    tokens={"SKY":{"SKY","DAI","USDS"},"SYRUP":{"SYRUP"}}
    result=[]
    for day in rows:
        for row in day["ethereum_total_supply"]:
            if row["token"] in tokens.get(asset,()):
                result.append(f'<li><strong>{h(day["date"])} · {h(row["token"])}</strong> {h(row["quantity_decimal_18"])}'
                              f'<br><small>Block {day["block"]["number"]} · first acquired {h(row["first_acquired_at"])} · '
                              f'{href(row["source_url"],"Archive relay")} · SHA-256 <code>{h(row["raw_response_sha256"])}</code></small></li>')
    return '<details class="atlas-retro"><summary>Retrospective reconstruction</summary><p>These reads were acquired after the historical cutoff. The synchronized cutoff snapshots remain unverified. Reconstructions are separate from actual replay.</p>'+(
        '<ul>'+''.join(result)+'</ul>' if result else '<p>No compatible reconstruction exists for this asset.</p>')+'</details>'

def outcome_state(event, row, now, hours):
    if event is None:
        return "UNREGISTERED"
    if now is not None and now < clock(event["event_at"])+timedelta(hours=hours):
        return "PENDING"
    return "VERIFIED" if row and row["status"]=="VERIFIED_ENDPOINTS" else "UNKNOWN"

def timeline_chart(asset, shots, real, events, verified):
    stamps=[clock(row["captured_at"] or row["intended_cutoff"]) for row in shots]
    stamps.extend(clock(event["event_at"]) for event in events)
    stamps.extend(stamp for _,stamp in verified)
    first,last=min(stamps),max(stamps)
    span=max(1,(last-first).total_seconds())
    def position(stamp):
        return round(44+(stamp-first).total_seconds()*476/span,1)
    ticks=[]
    observed=[]
    previous_x = None
    cluster = 0
    for row in shots:
        if row["id"] in real:
            x=position(clock(row["captured_at"]))
            offsets = (0,-13,13,-25,25)
            cluster = (cluster + 1) % len(offsets) if previous_x is not None and x-previous_x<13 else 0
            y = 40 + offsets[cluster]
            previous_x = x
            observed.append(f'<path class="atlas-observation-leader" d="M{x} 40 V{y}"/>'
                            f'<circle data-marker="observation" cx="{x}" cy="{y}" r="5"><title>Actual acquisition · {h(display_time(row["captured_at"]))}</title></circle>')
        if row["intended_cutoff"] and not row["captured_at"]:
            date=clock(row["intended_cutoff"])
            x=position(date)
            ticks.append(f'<g><path d="M{x} 27 V143"/><text x="{x}" y="164">{date.strftime("%d %b")}</text></g>')
    crossings=[]
    for event in events:
        x=position(clock(event["event_at"]))
        crossings.append(f'<path data-marker="event" d="M{x} 77 l6 6 -6 6 -6 -6z"><title>{h(event["event_id"])}</title></path>')
    results=''.join(f'<circle data-marker="outcome" cx="{position(stamp)}" cy="126" r="6"><title>{h(label)}</title></circle>' for label,stamp in verified)
    return f"""<svg class="atlas-timeline-chart" viewBox="0 0 550 172" role="img" aria-label="{asset} timeline with observation, event and outcome lanes">
<g class="atlas-ticks">{''.join(ticks)}</g>
<g class="atlas-rails"><path d="M30 40 H532 M30 83 H532 M30 126 H532"/><text x="12" y="44">A</text><text x="12" y="87">B</text><text x="12" y="130">C</text></g>
{''.join(observed)}{''.join(crossings)}{results}</svg>"""

def timeline(view, rules, events, outcomes):
    asset=view["asset"]
    shots=view["captures"]
    latest=max((clock(row["captured_at"]) for row in shots if row["captured_at"]),default=None)
    real=set(view["real_replay"])
    current_events=[row for row in events if row["asset"]==asset]
    markers=[]
    for shot in shots:
        if shot["id"] in real:
            markers.append(f'<li class="atlas-observed" data-observation="{h(shot["id"])}">● {h(display_time(shot["captured_at"]))}</li>')
    observed=''.join(markers) or '<li>No captured observations</li>'
    event_markers=''.join(f'<li data-event="{h(e["event_id"])}">◆ {h(e["event_id"])} · {h(display_time(e["event_at"]))}</li>' for e in current_events) or '<li>No registered crossing</li>'
    current_outcomes={(row["event_id"],row["hours"]):row for row in outcomes}
    labels={"UNREGISTERED":"No structural event registered","UNKNOWN":"Required evidence absent","PENDING":"Registered event; checkpoint has not matured","VERIFIED":"Verified endpoint"}
    entries=[]
    mature=[]
    mature_stamps=[]
    for rule in (r for r in rules if r["id"].startswith(asset+"-")):
        related=[event for event in current_events if event["threshold_id"]==rule["id"]] or [None]
        for event in related:
            event_id=event["event_id"] if event else None
            spans=[]
            for horizon in (24,72,168):
                row=current_outcomes.get((event_id,horizon))
                status=outcome_state(event,row,latest,horizon)
                content=labels[status]
                if status=="VERIFIED":
                    direction="Negative" if number(row["return"])<0 else "Flat" if number(row["return"])==0 else "Positive"
                    relative=row.get("btc_relative_return")
                    content=f'{direction} asset return {row["return"]}; BTC relative {relative if relative is not None else "unknown"}'
                    if row.get("claim_relation")=="CONTRADICTS":
                        content+=" · Contradicts the registered expectation"
                    mature_stamps.append((f"{event_id} · T+{horizon}h",clock(event["event_at"])+timedelta(hours=horizon)))
                    mature.append(f'<li data-mature="{h(event_id)}">● {h(event_id)} · T+{horizon}h</li>')
                spans.append(f'<li data-outcome-status="{status}"><strong>T+{horizon}h · {status}</strong><span>{h(content)}</span></li>')
            snapshot=event["snapshot_id"] if event else "No event"
            crossing=display_time(event["event_at"]) if event else "Unknown"
            check=event["threshold_status"] if event else "Missing comparable evidence"
            reference=event.get("reference_price","Unknown") if event else "Unknown"
            missing=event.get("missing_conditions",rule["eligibility"]) if event else rule["eligibility"]
            if isinstance(missing,list):
                missing="; ".join(missing)
            entries.append(f'''<details class="atlas-threshold"><summary>{h(rule["id"])} · {h(check)}</summary>
<dl class="mvr-detail"><dt>Pre-event snapshot</dt><dd>{h(snapshot)}</dd><dt>Candidate threshold</dt><dd>{h(rule["threshold"])} · {h(rule["operator"].replace("_"," "))}</dd>
<dt>Missing conditions or scope</dt><dd>{h(missing)}</dd><dt>Residual risk</dt><dd>{h(rule["risk"])}</dd>
<dt>First observed crossing</dt><dd>{h(crossing)}</dd><dt>Reference price</dt><dd>{h(str(reference))}</dd></dl>
<ul class="atlas-checkpoints">{''.join(spans)}</ul></details>''')
    slot_view=''.join(f'<li>{h(row["intended_cutoff"][:10])} UTC · unverified cutoff</li>' for row in shots if not row["captured_at"])
    prices=[]
    for ref in read_references():
        if ref["asset"] not in {asset,"BTC"}:
            continue
        prices.append(f'<li data-price-reference="{h(ref["asset"])}">{h(ref["asset"])} / USD · {h(ref["venue"])} · '
                      f'{h(display_time(ref["effective_at"]))} · {h(ref["status"].replace("_"," "))}</li>')
    price_section = '<details class="atlas-price"><summary>Daily reference prices · receipts</summary><p>Observed trades collected independently from the business data. Quotes remain in the restricted local research store. Manual intraday captures leave the 00:00 UTC cutoffs unverified.</p><ul>'+"".join(prices)+'</ul></details>'
    mature_markup=''.join(mature) or '<li>No verified matured outcomes</li>'
    return f'''<div class="atlas-timeline" data-timeline="{asset}">
{timeline_chart(asset,shots,real,current_events,mature_stamps)}
<ol class="atlas-gap-dates" aria-label="Unverified historical cutoffs">{slot_view}</ol>
<div class="atlas-lane" data-lane="observations"><h3>A · Evidence observations</h3><ol>{observed}</ol></div>
<div class="atlas-lane" data-lane="events"><h3>B · Registered structural events</h3><ol>{event_markers}</ol></div>
<div class="atlas-lane" data-lane="outcomes"><h3>C · Matured market outcomes</h3><ol>{mature_markup}</ol></div>
</div>
<p class="atlas-outcome-key"><strong>Pending</strong> · {labels["PENDING"]}. <strong>Unknown</strong> · {labels["UNKNOWN"]}. <strong>Verified</strong> · {labels["VERIFIED"]}.</p>
{price_section}
<div class="atlas-thresholds">{''.join(entries)}</div>'''
