#!/usr/bin/env python3
"""Run bounded autonomous evidence checks and stage an offline public projection."""

from collections import Counter
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
import re
import subprocess
from urllib.error import URLError
from urllib.parse import urlsplit

if __package__:
    from . import se_live_research as live
else:
    import se_live_research as live


POLICY = "research/aev-policy-v1.json"
P0_P1 = {"P0", "P1"}
MAX_CHECKS = 8
RELATIONS = {"SUPPORT", "CHALLENGE", "CONTRADICT", "FALSIFY", "CONTEXT"}
INDEPENDENCE = "EMPIRICAL_INDEPENDENCE_NOT_ESTABLISHED"
SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"


def now_utc():
    return datetime.now(timezone.utc).isoformat()


def policy(root):
    path = root / POLICY
    data = live.read_json(path)
    if (data["schema"], data["policy"]) != ("se-aev-policy-v1", "SE-AEV-001"):
        raise ValueError("unrecognized evidence policy")
    policy_sha = live.digest(path.read_bytes())
    if (root / "docs" / POLICY).read_bytes() != path.read_bytes():
        raise ValueError("research policy mirror differs")
    ids = set()
    for rule in data["rules"]:
        if rule["id"] in ids or rule["mode"] not in P0_P1 | {"P2", "P3", "PROPOSED"}:
            raise ValueError("duplicate or unknown rule")
        ids.add(rule["id"])
        checks = rule["checks"]
        if len(checks) > MAX_CHECKS or rule["mode"] == "P0" and not (
            any(check["relation"] == "SUPPORT" for check in checks)
            and any(check["relation"] in {"CHALLENGE", "CONTRADICT", "FALSIFY"} for check in checks)
        ):
            raise ValueError("unbounded or one-sided public rule")
        if rule["mode"] != "P0" and checks:
            raise ValueError("this policy only retrieves sources for public documentary checks")
        seen = set()
        urls = set()
        for check in checks:
            live.public_url(check["url"])
            if (check["id"] in seen or check["url"] in urls or check["relation"] not in RELATIONS
                    or not set(check["depends_on"]) <= seen or not check["anchors"]
                    or any(len(anchor) < 8 for anchor in check["anchors"])):
                raise ValueError("invalid source plan")
            seen.add(check["id"])
            urls.add(check["url"])
        if "protected_protocol_sha256" in rule:
            if live.digest((root / live.PROTOCOL).read_bytes()) != rule["protected_protocol_sha256"]:
                raise ValueError("frozen experiment protocol differs")
    return policy_sha, data["rules"]


class BodyText(HTMLParser):
    """Keep phrasing from visible text only. Never execute scripts or follow embedded URLs."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.suppressed = []
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "template", "noscript", "head"}:
            self.suppressed.append(tag)

    def handle_endtag(self, tag):
        if self.suppressed and self.suppressed[-1] == tag:
            self.suppressed.pop()
        if tag in {"p", "div", "li", "td", "br", "h1", "h2"}:
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.suppressed:
            self.parts.append(data)


def normalize(text):
    return " ".join(text.casefold().split())


def anchors_match(raw, anchors):
    text = BodyText()
    text.feed(raw.decode("utf-8"))
    text.close()
    rendered = normalize("".join(text.parts))
    # All anchors must occur within a bounded passage. A footer or metadata
    # hit far from the decisive text cannot complete a rule.
    first, *others = map(normalize, anchors)
    return any(all(anchor in rendered[max(0, match.start() - 450):match.end() + 450]
                   for anchor in others) for match in re.finditer(re.escape(first), rendered))


def collect(rule, fetch=None, clock=now_utc):
    checks = []
    for check in rule["checks"]:
        receipt = {"check_id": check["id"], "state": "NOT_ATTEMPTED", "sha256": None,
                   "retrieved_at": None, "attempted_at": None}
        if fetch is not None:
            receipt["attempted_at"] = clock()
            try:
                raw = fetch(check["url"])
                if not isinstance(raw, bytes) or not 0 < len(raw) <= 2_000_000:
                    raise ValueError("unbounded source body")
            except (URLError, TimeoutError, OSError, ValueError):
                receipt["state"] = SOURCE_UNAVAILABLE
            else:
                receipt.update(sha256=live.digest(raw), retrieved_at=clock())
                try:
                    receipt["state"] = "MATCHED" if anchors_match(raw, check["anchors"]) else "ANCHOR_NOT_VERIFIED"
                except (UnicodeError, ValueError):
                    receipt["state"] = "ANCHOR_NOT_VERIFIED"
        checks.append(receipt)
    return checks


def assess(rule, receipts):
    signals = [check["id"] for check, receipt in zip(rule["checks"], receipts, strict=True)
               if check["relation"] == "SUPPORT" and receipt["state"] == "MATCHED"]
    return {"support": signals, "provisional": "SUPPORTED_AS_ATTRIBUTED" if signals else "INSUFFICIENT_EVIDENCE"}


def challenge(rule, receipts):
    evidence = {kind: [] for kind in ("CHALLENGE", "CONTRADICT", "FALSIFY")}
    attempted = []
    for check, receipt in zip(rule["checks"], receipts, strict=True):
        relation = check["relation"]
        if relation in evidence:
            if receipt["state"] != "NOT_ATTEMPTED":
                attempted.append(check["id"])
            if receipt["state"] == "MATCHED":
                evidence[relation].append(check["id"])
    return {"attempted_checks": attempted, "counterevidence": evidence,
            "competing_explanation": rule["alternative"], "independence": INDEPENDENCE}


def validated_conclusion(rule, receipts, assessment, adversarial):
    if assessment != assess(rule, receipts) or adversarial != challenge(rule, receipts):
        raise ValueError("assessment or adversarial findings do not match source receipts")
    for check, receipt in zip(rule["checks"], receipts, strict=True):
        if receipt["check_id"] != check["id"]:
            raise ValueError("review receipt does not match source plan")
        if receipt["state"] == "MATCHED":
            if not live.SHA.fullmatch(receipt["sha256"] or ""):
                raise ValueError("matched source must have a byte receipt")
            live.checked_time(receipt["retrieved_at"])
    coverage = "INCOMPLETE"
    if rule["mode"] == "P1":
        return "UNVERIFIED_HYPOTHESIS", "NOT_APPLICABLE"
    if receipts and all(receipt["state"] == "MATCHED" for receipt in receipts):
        coverage = "COMPLETE_FOR_REGISTERED_SCOPE"
    counter = adversarial["counterevidence"]
    if counter["FALSIFY"]:
        return "FALSIFIED", coverage
    if counter["CONTRADICT"]:
        return "CONTRADICTED", coverage
    if counter["CHALLENGE"] and assessment["support"]:
        return "QUALIFIED", coverage
    return assessment["provisional"], coverage


def protected_assessment(rule, input_root, run_id, cutoff):
    """Validate separately prepared research stages without projecting their private contents."""
    directory = input_root / rule["id"]
    if directory.is_symlink() or not directory.resolve().is_relative_to(input_root):
        raise ValueError("research stage outside the private packet")
    if not directory.is_dir():
        return None
    stages = {}
    previous = None
    for name in ("collection", "assessment", "adversarial"):
        path = directory / (name + ".json")
        stage = live.read_json(path)
        if (stage.keys() != {"schema", "run_id", "claim_id", "at", "previous_sha256", "payload"}
                or stage["schema"] != "se-aev-" + name + "-v1" or stage["run_id"] != run_id
                or stage["claim_id"] != rule["id"] or stage["previous_sha256"] != previous):
            raise ValueError("unbound protected research stage")
        at = live.checked_time(stage["at"])
        if at > live.checked_time(cutoff) or stages and at < prior_at:
            raise ValueError("protected research stage out of order")
        stages[name] = stage["payload"]
        prior_at = at
        previous = live.digest(path.read_bytes())
    collection = stages["collection"]
    if collection.keys() != {"sources", "remaining_gaps", "search_plan_completed"} or not (
        isinstance(collection["search_plan_completed"], bool)
        and isinstance(collection["remaining_gaps"], list)
        and len(collection["remaining_gaps"]) <= 8
        and all(isinstance(gap, str) and 0 < len(gap) <= 500 for gap in collection["remaining_gaps"])
        and isinstance(collection["sources"], list) and len(collection["sources"]) <= MAX_CHECKS
    ):
        raise ValueError("unbounded protected collection")
    if not collection["search_plan_completed"] and not collection["remaining_gaps"]:
        raise ValueError("incomplete coverage requires gaps")
    sources = {}
    source_hashes = set()
    for source in collection["sources"]:
        if (source.keys() != {"id", "url", "sha256", "origin", "scope", "role", "depends_on"}
                or not re.fullmatch(r"[a-z0-9-]{3,64}", source["id"])
                or not live.SHA.fullmatch(source["sha256"]) or source["sha256"] in source_hashes
                or source["id"] in sources or not re.fullmatch(r"[a-z0-9-]{3,64}", source["origin"])
                or source["scope"] != rule["id"] or not set(source["depends_on"]) <= sources.keys()
                or source["role"] not in {"PRIMARY_DIRECT", "PRIMARY_ATTRIBUTED", "DEPENDENT", "CONTEXT"}
                or (source["role"] == "DEPENDENT") != bool(source["depends_on"])):
            raise ValueError("invalid protected source lineage")
        url = urlsplit(source["url"])
        if url.scheme != "https" or not url.hostname or url.username or url.password:
            raise ValueError("invalid source locator")
        path = directory / "captures" / (source["sha256"] + ".body")
        if (path.is_symlink() or not path.resolve().is_relative_to(directory)
                or path.stat().st_size not in range(1, 2_000_001)
                or live.digest(path.read_bytes()) != source["sha256"]):
            raise ValueError("protected source bytes differ")
        sources[source["id"]] = source
        source_hashes.add(source["sha256"])
    assessment, adversarial = stages["assessment"], stages["adversarial"]
    if assessment.keys() != {"support", "causal_inference"} or assessment["causal_inference"] is not False:
        raise ValueError("protected assessment exceeds the evidence protocol")
    if (adversarial.keys() != {"counterevidence", "competing_explanation", "search_completed"}
            or adversarial["competing_explanation"] != rule["alternative"]
            or not isinstance(adversarial["search_completed"], bool)):
        raise ValueError("protected assessment requires bounded adversarial review")
    counter = adversarial["counterevidence"]
    if counter.keys() != {"qualifies", "contradicts", "falsifies"}:
        raise ValueError("invalid protected counterevidence relations")
    groups = {"support": assessment["support"], **counter}
    cited = set()
    for relation, identifiers in groups.items():
        if (not isinstance(identifiers, list) or len(identifiers) != len(set(identifiers))
                or cited.intersection(identifiers) or not set(identifiers) <= sources.keys()):
            raise ValueError("unbound or conflicting protected assessment citation")
        eligible_roles = {"PRIMARY_DIRECT", "PRIMARY_ATTRIBUTED"} if relation in {"support", "qualifies"} else {"PRIMARY_DIRECT"}
        if any(sources[ident]["role"] not in eligible_roles for ident in identifiers):
            raise ValueError("protected assessment cites evidence outside its role")
        cited.update(identifiers)
    complete = collection["search_plan_completed"] and adversarial["search_completed"] and not collection["remaining_gaps"]
    support = groups["support"]
    if counter["falsifies"] and complete and not support:
        verdict = "FALSIFIED"
    elif counter["falsifies"] or counter["contradicts"]:
        verdict = "QUALIFIED" if support else "CONTRADICTED"
    elif support:
        verdict = "QUALIFIED" if counter["qualifies"] else "SUPPORTED_WITHIN_REVIEWED_SCOPE"
    else:
        verdict = "INSUFFICIENT_EVIDENCE"
    return {"verdict": verdict, "coverage": "COMPLETE_FOR_REGISTERED_SCOPE" if complete else "INCOMPLETE",
            "adversarial_receipt_sha256": previous, "independence": INDEPENDENCE,
            "origins_reviewed": len({source["origin"] for source in sources.values()}),
            "counterevidence_count": sum(len(identifiers) for identifiers in counter.values())}


def chain_tip(records, claim_id):
    series = {ident: row for ident, row in records.items()
              if row.get("aev", {}).get("claim_id") == claim_id}
    parents = set()
    for row in series.values():
        live.verify_predecessor(row, records)
        if row["supersedes"]:
            parent = row["supersedes"]["record_id"]
            if parent in parents or parent not in series:
                raise ValueError("public research correction chain fork")
            parents.add(parent)
    tips = series.keys() - parents
    if len(tips) > 1:
        raise ValueError("public research claim has multiple heads")
    return series[next(iter(tips))] if tips else None


def public_record(rule, receipts, verdict, coverage, policy_sha, observed_at, records):
    if rule["mode"] not in P0_P1:
        raise ValueError("protected research cannot enter the automatic projection")
    # Deduplicating by scoped verdict avoids new public events for rereads,
    # template churn and access failures. A complete earlier check stays valid.
    prior = chain_tip(records, rule["id"])
    if prior and (prior["aev"]["verdict"] == verdict or verdict == "INSUFFICIENT_EVIDENCE"):
        return None
    if verdict == "INSUFFICIENT_EVIDENCE" and not any(row["state"] != "NOT_ATTEMPTED" for row in receipts):
        return None
    sources = []
    seen = {}
    for check, receipt in zip(rule["checks"], receipts, strict=True):
        if receipt["state"] != "MATCHED":
            continue
        parents = [seen[ident] for ident in check["depends_on"] if ident in seen]
        if len(parents) != len(check["depends_on"]):
            # Keep a verified condition attributable even when its referred page
            # is temporarily unavailable. The origin counts are never promoted.
            parents = []
        sources.append({"url": check["url"], "retrieved_at": receipt["retrieved_at"],
                        "sha256": receipt["sha256"],
                        "role": "DEPENDENT" if parents else "ATTRIBUTED", "depends_on": parents})
        seen[check["id"]] = check["url"]
    identity = live.digest(live.canonical([policy_sha, rule["id"], verdict, prior["id"] if prior else None]))
    summaries = {
        "SUPPORTED_AS_ATTRIBUTED": "The registered public source supports this attributed statement. " + rule["claim"],
        "QUALIFIED": "The registered public source supports the attributed statement, with a qualification. " + rule["claim"],
        "CONTRADICTED": "A registered public source contradicts this bounded statement. " + rule["claim"],
        "FALSIFIED": "A registered decisive check falsified this bounded statement. " + rule["claim"],
        "INSUFFICIENT_EVIDENCE": "The registered checks did not establish the statement. " + rule["claim"],
        "UNVERIFIED_HYPOTHESIS": rule["claim"],
    }
    kind = ("UNVERIFIED_HYPOTHESIS" if rule["mode"] == "P1" else
            "OPERATIONAL_STATUS" if verdict == "INSUFFICIENT_EVIDENCE" else "PUBLIC_OBSERVATION")
    cutoff = max((live.checked_time(row["retrieved_at"]) for row in sources),
                 default=live.checked_time(observed_at)).isoformat()
    row = {
        "id": "lr-aev-" + identity[:40], "permission": rule["mode"], "kind": kind,
        "visibility": "PUBLIC", "title": rule["title"],
        "summary": summaries[verdict],
        "limitations": ("Bounded check of the registered sources. Source attestations establish what was stated. "
                        "Source coverage and underlying empirical confirmation are separate. Accepted case state is recorded elsewhere."),
        "event_at": None, "observed_at": observed_at, "knowledge_cutoff": cutoff, "sources": sources,
        "supersedes": {"record_id": prior["id"], "sha256": live.digest(live.canonical(prior))} if prior else None,
        "aev": {"subject": rule["subject"], "claim_id": rule["id"], "policy_sha256": policy_sha,
                "verdict": verdict, "coverage": coverage, "independence": INDEPENDENCE,
                "alternative": rule["alternative"], "falsifier": rule["falsifier"], "next_step": rule["next"]},
    }
    live.validate_record(row)
    live.verify_predecessor(row, records)
    return row


def repository_head(root):
    return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=root).strip()


def finalize_cycle(root, output, prepare, records):
    result, additions = prepare["result"], prepare["new_records"]
    if additions:
        identities = []
        for row in additions:
            live.validate_record(row)
            live.verify_predecessor(row, records)
            if row["id"] in records or "aev" not in row:
                raise ValueError("prepared projection has an existing or unrelated identity")
            records[row["id"]] = row
            identities.append(row["id"])
        content_sha = live.digest(live.canonical(additions[-1]))
        target = live.stage_projection(root, output / "release", records, identities, content_sha, autonomous=True)
        result["bundle"] = {"id": target.name, "manifest_sha256": live.digest((target / "manifest.json").read_bytes()),
                            "record_ids": identities, "expected_base_sha": result["request"]["reviewed_tree"]}
    live.write_once(output / "cycle.json", live.canonical(result))
    return result


def run_cycle(root, output, run, *, fetch=None, select=None, research_input=None, clock=now_utc):
    """This path has no production write authority. It emits an immutable local receipt."""
    root, output = root.resolve(), output.resolve()
    if output.is_relative_to(root):
        raise ValueError("verification packets and unpublished bundles must stay outside the public checkout")
    input_root = research_input.resolve(strict=True) if research_input else None
    if input_root and (input_root.is_relative_to(root) or output.is_relative_to(input_root)
                       or not input_root.is_dir()):
        raise ValueError("research inputs must come from a separate restricted directory")
    if not live.RUN.fullmatch(run["run_id"]):
        raise ValueError("unrecognized unified run")
    method_sha, rules = policy(root)
    if select is not None and not (set(select) <= {rule["id"] for rule in rules}):
        raise ValueError("claim outside frozen watch scope")
    receipt_path = output / "cycle.json"
    head = repository_head(root)
    packet_refs = {}
    if input_root:
        for rule in rules:
            path = input_root / rule["id"] / "adversarial.json"
            if path.exists():
                live.read_json(path)
                packet_refs[rule["id"]] = live.digest(path.read_bytes())
    request = {"run_id": run["run_id"], "reviewed_tree": head, "policy_sha256": method_sha,
               "selection": select, "network_enabled": fetch is not None, "protected_packet_refs": packet_refs}
    if receipt_path.exists():
        old = live.read_json(receipt_path)
        if old["request"] != request:
            raise ValueError("same cycle already bound to different inputs")
        if old["bundle"] is not None:
            live.verify_stage(output / "release" / old["bundle"]["id"], old["bundle"]["manifest_sha256"])
        return old
    records = live.load_records(root)
    prepared_path = output / "prepared.json"
    if prepared_path.exists():
        prepared = live.read_json(prepared_path)
        if prepared["result"]["request"] != request:
            raise ValueError("prepared cycle already bound to different inputs")
        return finalize_cycle(root, output, prepared, records)
    additions = []
    decisions = []
    started_at = clock()
    current_reviews = {row["case_id"]: row for row in run["reviews"]}
    for rule in rules:
        review = current_reviews.get(rule["subject"])
        due = (rule["id"] in select if select is not None else
               rule["cadence"] == "DAILY" or rule["cadence"] == "FOLDED" and
               run["internal_workflows"]["sunday_weekly_synthesis"]["due"]
               or review is not None or rule["id"] in packet_refs)
        checks = collect(rule, fetch if due else None)
        assessment = assess(rule, checks)
        adverse = challenge(rule, checks)
        verdict, coverage = validated_conclusion(rule, checks, assessment, adverse)
        approval = {"P2": "FORMAL_STATE_BOUNDARY", "P3": "RESTRICTED_BOUNDARY", "PROPOSED": "METHOD_UNREGISTERED"}
        protected = None
        if not due:
            execution, validity, disposition = "NOT_DUE", "UNASSESSED", "NOT_ELIGIBLE"
        elif rule["mode"] not in P0_P1:
            execution, validity, disposition = "RESEARCH_INPUT_REQUIRED", "UNASSESSED", approval[rule["mode"]]
            if input_root and rule["mode"] in {"P2", "P3"} and (rule["cadence"] != "FOLDED" or
                   run["internal_workflows"]["sunday_weekly_synthesis"]["due"]):
                protected = protected_assessment(rule, input_root, run["run_id"], clock())
            if protected:
                verdict, coverage = protected["verdict"], protected["coverage"]
                execution = "COMPLETE" if coverage == "COMPLETE_FOR_REGISTERED_SCOPE" else "PARTIAL"
                validity = "VALID_UNCERTAINTY_ONLY" if verdict == "INSUFFICIENT_EVIDENCE" else "ATTESTED_JUDGMENT_VALIDATED"
        elif not any(row["state"] != "NOT_ATTEMPTED" for row in checks) and rule["mode"] == "P0":
            execution, validity, disposition = "NOT_ATTEMPTED", "UNASSESSED", "NOT_ELIGIBLE"
        else:
            execution = "COMPLETE" if coverage in {"COMPLETE_FOR_REGISTERED_SCOPE", "NOT_APPLICABLE"} else "PARTIAL"
            validity = "VALID_WITHIN_SCOPE" if verdict != "INSUFFICIENT_EVIDENCE" else "VALID_UNCERTAINTY_ONLY"
            row = public_record(rule, checks, verdict, coverage, method_sha, clock(), records)
            disposition = "DEDUPLICATED"
            if row:
                additions.append(row)
                disposition = "ELIGIBLE_OFFLINE"
        decisions.append({"claim_id": rule["id"], "subject": rule["subject"], "scope": rule["claim"],
                          "research_execution": execution, "conclusion_validity": validity,
                          "verdict": verdict if validity != "UNASSESSED" else None, "coverage": coverage,
                          "review_id": review["review_id"] if review else None,
                          "privilege": rule["mode"], "publication_eligibility": disposition,
                          "protected_assessment": protected,
                          "source_checks": checks, "assessment": assessment, "adversarial": adverse,
                          "discovery_plan": rule["discovery"], "falsifier": rule["falsifier"],
                          "next_step": rule["next"]})
    result = {
        "schema": "se-aev-cycle-v1", "request": request,
        "started_at": started_at, "completed_at": clock(),
        "research_execution": dict(Counter(row["research_execution"] for row in decisions)),
        "conclusion_validity": dict(Counter(row["conclusion_validity"] for row in decisions)),
        "publication": "STAGED_AEV_OFFLINE" if additions else "NO_ELIGIBLE_PROJECTION",
        "production_readback": "NOT_ATTEMPTED", "delivery": "UNVERIFIED",
        "bundle": None, "decisions": decisions,
    }
    prepared = {"result": result, "new_records": additions}
    live.write_once(prepared_path, live.canonical(prepared))
    return finalize_cycle(root, output, prepared, records)
