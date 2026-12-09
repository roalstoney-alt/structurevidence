"""Value, threshold, and risk projections for the existing MVR atlas."""
from datetime import timedelta
from html import escape as h

from se_mvr import clock, comparable, display_mapping, number, registry, threshold


def compact(value, unit):
    for suffix, scale in (("B", 10**9), ("M", 10**6), ("k", 1000), ("", 1)):
        if abs(value) >= scale or scale == 1:
            rounded = format(value / scale, ".2f").rstrip("0").rstrip(".")
            if rounded == "0" and value:
                rounded = "<0.01"
            simple = {"USD notional/24h": "USD/24h", "stablecoin-units": "units",
                      "syrupUSDC shares": "shares", "USD reported": "USD"}.get(unit,unit)
            return f"{rounded}{suffix} {simple}"


def measurements(slot, ids, records, mapping):
    by_measure = {records[ident]["measure"]:records[ident] for ident in ids}
    row = next((by_measure[measure] for measure in mapping["slots"][slot]["priority"] if measure in by_measure), None)
    result = dict(metric="UNKNOWN", value="UNKNOWN", compact="UNKNOWN", original="UNKNOWN",
                  effective="UNKNOWN", acquired="UNKNOWN", previous="UNKNOWN", change="UNKNOWN", verification="UNKNOWN", basis="")
    if row is None:
        return result
    amount = number(row["normalized_value"])
    result.update(evidence_id=row["id"], metric=row["measure"].replace("_"," "), value=f"{amount:f} {row['unit']}",
                  compact=compact(amount,row["unit"]), basis=row["limitations"], original=f"{row['original_value']} · {row['unit']}",
                  effective=row["effective_at"], acquired=row["first_acquired_at"], verification=row["status"].replace("_"," "))
    prior = records.get(row["previous_comparable"])
    if prior and comparable(row,prior):
        a,b = clock(row["effective_at"]),clock(prior["effective_at"])
        if a and b and a>b and row["status"]!="STALE_HISTORICAL_REFERENCE" and prior["status"]!="STALE_HISTORICAL_REFERENCE":
            before = number(prior["normalized_value"])
            result.update(previous=f"{before:f} {row['unit']}", change=f"{amount - before:+f} {row['unit']}")
    return result


def measure_table(view, metrics, rules):
    shot = next(row for row in view["captures"] if row["id"] == view["default"])
    fields = (("value","Observed"),("original","Source literal / display unit"),("previous","Comparable prior"),
              ("change","Absolute change"),("effective","Effective time"),("acquired","First acquisition"),("verification","Verification"))
    by_slot = {rule["metric_id"]:rule["id"] for rule in rules}
    items = []
    for slot, group in shot["groups"].items():
        m = group["reading"]
        details = "".join(f'<div><dt>{label}</dt><dd data-field="{key}">{h(m[key])}</dd></div>' for key,label in fields)
        threshold_link = f'<p><a href="#threshold-distance">{h(by_slot[slot])} threshold distance</a></p>' if slot in by_slot else ""
        items.append(f'<article data-reading="{slot}"><h4>{h(metrics[slot]["label"])}</h4><p data-field="metric">{h(m["metric"])}</p><dl>{details}</dl><p data-field="basis" class="mvr-reading-basis">{h(m["basis"])}</p>{threshold_link}</article>')
    return f'<section class="mvr-reading"><h3>Measurements in this capture</h3><div class="mvr-reading-grid">{"".join(items)}</div></section>'


def threshold_distance(rule, rows):
    exact = [row for row in rows if row["metric_id"] == rule["metric_id"] and row["measure"] == rule["measure"]]
    qualified = [row for row in exact if row.get("threshold_eligible") and clock(row["effective_at"])]
    last = qualified[-1] if qualified else None
    peer = [row for row in qualified if last and comparable(row,last)]
    result = threshold(rule, peer)
    operator = rule["operator"]
    period = {"change_up":"Exact 7-day pair or adjacent completed 7-day windows",
              "consecutive":"3 consecutive UTC days","cross_up":"Two comparable observations of the same scope"}[operator]
    numeric = result["distance"]
    if numeric is None and operator == "change_up" and len(peer) == 2:
        older,newer = sorted(peer,key=lambda row:clock(row["effective_at"]))
        before = number(older["normalized_value"])
        if before > 0 and clock(newer["effective_at"]) - clock(older["effective_at"]) == timedelta(days=7):
            numeric = str(number(rule["threshold"]) - (number(newer["normalized_value"])/before - 1))
    qualifying = sorted({row["effective_at"][:10] for row in peer if operator=="consecutive" and
                         row.get("spend_reconciled") and row.get("flow_type")=="EXECUTED_BUYBACK" and
                         number(row.get("usd_spent", 0))>0 and number(row["normalized_value"])>=number(rule["threshold"])})
    unit = "percentage points" if operator=="change_up" or rule["measure"]=="immediate_liquidity_ratio" else (
        "SKY/day" if operator=="consecutive" else "ratio")
    factor = 100 if unit=="percentage points" else 1
    candidate = number(rule["threshold"]) * factor
    distance = number(numeric) * factor if numeric is not None else None
    current = (f"{candidate-distance:f} {unit}" if distance is not None else "UNKNOWN")
    preferred = display_mapping()["slots"][rule["metric_id"]]["priority"]
    related = None
    for measure in preferred:
        observations = [row for row in rows if row["metric_id"] == rule["metric_id"] and
                        row["measure"] == measure and row.get("source_id")]
        if observations:
            row = max(observations,key=lambda item:clock(item["first_acquired_at"]))
            related = {"value":f'{number(row["normalized_value"]):f} {row["unit"]}',
                       "measure":measure.replace("_"," "), "evidence_id":row["id"],
                       "status":row["status"]}
            break
    return {**rule, "comparison_period":period, "current":current, "related_observation":related,
            "signed_distance":f"{distance:+f} {unit}" if distance is not None else "NOT_COMPUTABLE",
            "display_candidate":f"{candidate:f} {unit}", "qualified_utc_dates":qualifying,
            "distance_status":"DESCRIPTIVE_ONLY" if distance is not None else "NOT_COMPUTABLE",
            "missing_conditions":None if distance is not None else rule["eligibility"]}


def thresholds(rules, records):
    items=[]
    for rule in rules:
        entry = threshold_distance(rule,records)
        daily = (f'<p>Qualifying UTC dates · {h(", ".join(entry["qualified_utc_dates"]) or "None observed")}</p>'
                 if entry["operator"]=="consecutive" else "")
        related = entry["related_observation"]
        witness = (f'<p>Related observation · {h(related["value"])} · {h(related["measure"])}. '
                   f'<a href="#record-{h(entry["metric_id"])}">Read the source scope</a></p>' if related else "")
        items.append(f'''<article data-threshold-distance="{h(entry["id"])}"><h3>{h(entry["id"])}</h3>
<dl><div><dt>Observed</dt><dd>{h(entry["current"])}</dd></div><div><dt>Candidate</dt><dd>{h(entry["display_candidate"])}</dd></div>
<div><dt>Target − observed</dt><dd>{h(entry["signed_distance"])}</dd></div></dl>
<p>{h(entry["comparison_period"])} · {h(entry["status"])}</p>{daily}{witness}
<p>{h(entry["missing_conditions"] or entry["eligibility"])} <a href="#risk-{h(entry["risk"])}">Residual risk {h(entry["risk"])}</a></p></article>''')
    return f'<section class="mvr-section mvr-threshold-distance" id="threshold-distance"><h2>Candidate threshold distance</h2><div>{"".join(items)}</div></section>'


def scenario_audit(asset,risks):
    scenarios = [{**row,"gain":"UNKNOWN","loss":"100% of a positive entry (conditional)" if row["total_loss"] else "UNKNOWN",
                  "scenario_return":"−100% at a positive entry, before costs" if row["total_loss"] else "UNKNOWN",
                  "break_even":"NOT_COMPUTABLE"} for row in registry("VALUATION_SCENARIOS")[asset]]
    return {"risks":risks[asset],"scenarios":scenarios}


def risk_panel(asset,risks):
    audit = scenario_audit(asset,risks)
    groups=("Solvency and liquidity","Business","Supply","Timing","Measurement")
    cards = "".join(f'<li id="risk-{key}"><strong>{label}</strong> <span>{h(row["status"])}</span><p>{h(row["description"])}</p></li>'
                    for (key,row),label in zip(audit["risks"].items(),groups,strict=True))
    scenarios = "".join(f'<li><strong>{h(row["id"].split("-",1)[1].replace("_"," ").title())}</strong> · {h(row["assumptions"])} <span>{h(row["scenario_return"])}</span></li>'
                        for row in audit["scenarios"])
    method = audit["scenarios"][0]
    return f'''<section class="mvr-section mvr-risk-panel" id="risks"><h2>Risk and opportunity</h2>
<ul class="mvr-risk-grid">{cards}</ul><h3>Conditional scenarios</h3><p>{h(method["capture_assumption"])} {h(method["method"])}</p>
<ul class="mvr-scenarios">{scenarios}</ul><p>Conditional gain · UNKNOWN. Conditional total-loss stress · 100% of a positive entry, before costs.
Binary break-even · NOT_COMPUTABLE. Probabilities remain unestimated.</p></section>'''
