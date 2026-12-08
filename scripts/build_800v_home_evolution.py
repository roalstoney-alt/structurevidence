#!/usr/bin/env python3
"""Project the public 800V DC records used by the homepage. Never write source records."""

import argparse
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASE_DIR = "cases/800vdc/"
CASE_ID = "CML-PDRE-001"
CONFIG = {
    "OEG-CML-001": ("Independent validation", "independent_third_party_validation", 1.2, 4),
    "OEG-CML-002": ("Multi-entity replication", "multi_entity_replication", 0.6, 5),
}
MODEL_VERSION = "800V-HOME-ILLUSTRATION-v1"


def load(path):
    return json.loads((ROOT / path).read_bytes())


def web(path):
    return "/" + str(path).removesuffix("index.html")


def format_node(date, kind, label, path):
    return {"at": date, "kind": kind, "label": label, "href": web(path), "actual_value": None}


def recorded_reviews():
    records = {}
    files = sorted(ROOT.glob("data/case-watch/reviews/*/CML-PDRE-001*.json"))
    files += sorted(ROOT.glob("cases/800vdc/search-review-*.json"))
    files += sorted(ROOT.glob("cases/reviews/*/800vdc/*.json"))
    for path in files:
        relative = path.relative_to(ROOT)
        row = load(relative)
        if row["case_id"] != CASE_ID or row.get("visibility", "PUBLIC") != "PUBLIC":
            raise ValueError(f"Unexpected review scope: {relative}")
        at = row.get("completed_at", row.get("reviewed_at"))
        node = format_node(at, "Record review", row["review_id"], relative) | {"result": row["result"]}
        previous = records.get(row["review_id"])
        if previous and (previous["at"], previous["result"]) != (at, row["result"]):
            raise ValueError(f"Conflicting review identity: {row['review_id']}")
        records[row["review_id"]] = node
    return list(records.values())


def compile_payload():
    case = load(CASE_DIR + "index.json")
    state = load(CASE_DIR + "state-v0.1.json")
    conditions = load(CASE_DIR + "decision-conditions-v0.1.json")
    ledger = load(CASE_DIR + "events/index.json")
    dependency = load(CASE_DIR + "source-dependency-v0.1.json")
    digest = sha256((ROOT / (CASE_DIR + "state-v0.1.json")).read_bytes()).hexdigest()
    records = load(CASE_DIR + "evidence.json")
    if case["case_id"] != CASE_ID or state["case_id"] != CASE_ID or len(records) != 1:
        raise ValueError("Check the official case inventory before regenerating the projection.")
    evidence = records[0]
    claims = []
    for gap, (label, state_key, stake, threshold) in CONFIG.items():
        rule, = [row for row in conditions["conditions"] if row["gap_id"] == gap]
        claim = load("claims/" + rule["claim_id"] + ".json")
        if claim["case_id"] != CASE_ID or claim["state"] != state["states"][state_key]:
            raise ValueError(f"Claim state drift for {gap}")
        claims.append({
            "id": claim["claim_id"], "label": label, "gap_id": gap,
            "qualification": claim["state"], "record_version": claim["version"],
            "case_record_version": state["version"], "case_record_sha256": digest,
            "condition_id": rule["decision_condition_id"], "condition_sha256": rule["record_sha256"],
            "scope": rule["scope"]["question"], "closure": rule["source_evidence_rule"]["exact_closure_test"],
            "missing": claim["next_observable"] if gap == "OEG-CML-001" else rule["source_evidence_rule"]["rule_text"],
            "sample": {"seed": 1, "bound": 0.5, "stake": stake, "threshold": threshold},
        })
    tracked = [format_node(case["as_of"], "Accepted case record", evidence["publisher"],
                           "e/" + evidence["evidence_id"] + "/index.json")]
    labels = {
        "solaredge-ocp-2026": "SolarEdge showcase",
        "sungrow-enerneo-certification-2026": "Sungrow issuer report",
        "vantage-heron-capacity-agreement-2026": "Vantage–Heron capacity",
        "envision-galaxy-800vdc-2026": "Envision operator report",
    }
    for row in ledger["events"]:
        if row["state_changed"]:
            raise ValueError("Review accepted case transitions before projecting them.")
        record = load(row["record_path"])
        if record["event_id"] != row["event_id"]:
            raise ValueError("Unresolved event identity.")
        tracked.append(format_node(record.get("observed_at") or row["retrieved_at"], "Evidence event",
                                   labels[row["record_path"].split("/")[-2]], row["record_path"]))
    note_path = CASE_DIR + "source-notes/power-integrations-ideal-power-sscb-20261012/index.json"
    tracked.append(format_node(load(note_path)["retrieved_at"], "Source note", "SSCB collaboration", note_path))
    correction, = [entry for entry in dependency["fact_evolution_history"]
                   if entry["event"] == "CHINDATA_V2_SUPERSESSION_APPENDED"]
    tracked.append(format_node(correction["event_timestamp"], "Grading correction", "Chindata E4 → E3",
                               CASE_DIR + "source-dependency-review-matrix-v0.1.json"))
    reviews = recorded_reviews()
    history = sorted(tracked + reviews, key=lambda row: datetime.fromisoformat(row["at"].replace("Z", "+00:00")))
    latest_review = max(reviews, key=lambda row: datetime.fromisoformat(row["at"].replace("Z", "+00:00")))
    return {
        "schema": "se-800v-home-evolution-v1", "case_id": CASE_ID, "model_version": MODEL_VERSION,
        "case_state": case["current_state"], "case_cutoff": case["as_of"], "last_review": latest_review,
        "case_support": evidence["supports"],
        "case_limit": evidence["does_not_establish"],
        "source_url": evidence["source_url"], "claims": claims, "history": history,
        "e_process_status": "NOT_CALIBRATED", "e_process_public_score": "DISABLED",
        "claim_watch_status": "PROPOSED_NOT_LIVE",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    body = "// Generated by scripts/build_800v_home_evolution.py from canonical public records.\n"
    body += "const SE800V_HOME_DATA = " + json.dumps(compile_payload(), ensure_ascii=False, separators=(",", ":")) + ";\n"
    for relative in ("assets/800v-home-data.js", "docs/assets/800v-home-data.js"):
        target = ROOT / relative
        if args.check:
            if target.read_text(encoding="utf-8") != body:
                raise SystemExit(f"Stale public projection: {relative}")
        else:
            target.write_text(body, encoding="utf-8")
    print("PASS: canonical 800V DC, two gap rules, append-only history and root/docs projection.")


if __name__ == "__main__":
    main()
