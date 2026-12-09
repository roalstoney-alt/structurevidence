#!/usr/bin/env python3
"""Build the Live Research site and stage owner-reviewed public projections."""

import argparse
from datetime import date, datetime, timezone
import hashlib
from html import escape
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = "research/market-structure/mos-se-235-001/protocol-v1.json"
PROGRAM = "/research/market-structure/mos-se-235-001/"
PUBLIC_ROOT = "https://structurevidence.org"
GITHUB = "https://api.github.com/repos/roalstoney-alt/structurevidence"
OWNER = "roalstoney-alt"
ID = re.compile(r"lr-[a-z0-9][a-z0-9-]{2,63}")
SHA = re.compile(r"[a-f0-9]{64}")
RUN = re.compile(r"SE-OPS-[0-9]{8}-2200-[a-f0-9-]{36}")
KINDS = {
    "PUBLIC_OBSERVATION": "P0",
    "OPERATIONAL_STATUS": "P0",
    "UNVERIFIED_HYPOTHESIS": "P1",
}
SOURCE_HOSTS = {
    "structurevidence.org", "www.nasdaq.com", "www.nasdaqtrader.com",
    "www.sec.gov", "www.govinfo.gov", "www.who.int", "www.ecdc.europa.eu",
    "www.catl.com", "www.benanenergy.com", "www.moonwatt.com", "www.vertiv.com",
}
SOURCE_QUERY = re.compile(r"id=(ETA|DN)[a-z0-9-]+", re.IGNORECASE)
HANDOFF_FIELDS = ("schema", "run_id", "date_sgt", "research_execution",
                  "research_review", "website_publication", "report_delivery", "source_run_sha256")
RECORD_FIELDS = {
    "id", "kind", "permission", "visibility", "title", "summary", "limitations",
    "event_at", "observed_at", "knowledge_cutoff", "sources", "supersedes",
}
AEV_FIELDS = {"claim_id", "subject", "verdict", "coverage", "independence", "policy_sha256",
              "alternative", "falsifier", "next_step"}
AEV_VERDICTS = {"SUPPORTED_AS_ATTRIBUTED", "QUALIFIED", "CONTRADICTED", "FALSIFIED",
                "INSUFFICIENT_EVIDENCE", "UNVERIFIED_HYPOTHESIS"}
PILLARS = {
    "market-structure": ("Market structure", "Observe venue access, liquidity and the timing of market activity.", "Program registered. The Nasdaq 23/5 study is awaiting a verified first session."),
    "value-migration": ("Value migration", "Explore how economic value moves between activities when costs or constraints change.", "Proposed. No execution receipt for SE-VMR-001 is verified."),
    "collective-behavior": ("Collective behavior", "Explore observable coordination and how distinct sources support competing explanations.", "Proposed. A protocol and source boundary are open."),
    "human-intent-persistence": ("Human intent persistence", "Explore whether a stated decision goal persists as constraints and information change.", "Proposed. A privacy-safe observation design and consent boundary are open."),
}


def canonical(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_json(path):
    def unique_keys(pairs):
        row = {}
        for key, value in pairs:
            if key in row:
                raise ValueError(f"duplicate JSON field: {key}")
            row[key] = value
        return row
    if path.is_symlink() or path.stat().st_size > 256_000:
        raise ValueError("input file must be bounded and must not be a symlink")
    return json.loads(path.read_bytes(), object_pairs_hook=unique_keys)


def checked_time(value):
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        raise ValueError("timestamps require an offset")
    return parsed


def public_text(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError("missing or unbounded public text")
    if re.search(r"[<>@]|[a-z]+://|/(?:Users|private|tmp|home)/|Bearer\s|token\s*=", value, re.I):
        raise ValueError("public text contains markup, contact or internal material")


def public_url(value):
    parts = urlsplit(value)
    if (parts.scheme != "https" or parts.netloc not in SOURCE_HOSTS or parts.fragment
            or parts.query and not (parts.netloc == "www.nasdaqtrader.com" and SOURCE_QUERY.fullmatch(parts.query))
            or re.search(r"[\\%]|(?:^|/)\.{1,2}(?:/|$)|/(?:ops|admin|private|internal|data)(?:/|$)", parts.path, re.I)):
        raise ValueError("source URL is outside the approved public boundary")


def validate_record(row):
    if not isinstance(row, dict) or row.keys() not in (RECORD_FIELDS, RECORD_FIELDS | {"aev"}):
        raise ValueError("projection has missing or unexpected fields")
    if not ID.fullmatch(row["id"]) or row["visibility"] != "PUBLIC":
        raise ValueError("record identity or visibility is invalid")
    if row["kind"] not in KINDS or KINDS[row["kind"]] != row["permission"]:
        raise ValueError("only the matching P0 and P1 kinds are eligible")
    for field, limit in (("title", 120), ("summary", 800), ("limitations", 500)):
        public_text(row[field], limit)
    if "aev" in row:
        aev = row["aev"]
        if (aev.keys() != AEV_FIELDS or not re.fullmatch(r"[a-z0-9-]{3,64}", aev["claim_id"])
                or not re.fullmatch(r"[A-Z0-9-]{3,64}", aev["subject"])
                or not SHA.fullmatch(aev["policy_sha256"]) or aev["verdict"] not in AEV_VERDICTS
                or aev["coverage"] not in {"COMPLETE_FOR_REGISTERED_SCOPE", "INCOMPLETE", "NOT_APPLICABLE"}
                or aev["independence"] != "EMPIRICAL_INDEPENDENCE_NOT_ESTABLISHED"
                or (row["permission"] == "P1") != (aev["verdict"] == "UNVERIFIED_HYPOTHESIS")
                or (row["kind"] == "OPERATIONAL_STATUS") != (aev["verdict"] == "INSUFFICIENT_EVIDENCE")):
            raise ValueError("invalid autonomous research projection")
        for field in ("alternative", "falsifier", "next_step"):
            public_text(aev[field], 420)
    observed = checked_time(row["observed_at"])
    if checked_time(row["knowledge_cutoff"]) > observed:
        raise ValueError("knowledge cutoff exceeds observation time")
    if row["event_at"] is not None and checked_time(row["event_at"]) > observed:
        raise ValueError("event exceeds observation time")
    supersedes = row["supersedes"]
    if supersedes is not None:
        if (not isinstance(supersedes, dict) or supersedes.keys() != {"record_id", "sha256"}
                or not ID.fullmatch(supersedes["record_id"]) or not SHA.fullmatch(supersedes["sha256"])
                or supersedes["record_id"] == row["id"]):
            raise ValueError("invalid correction link")
    sources = row["sources"]
    if not isinstance(sources, list) or len(sources) not in range(0, 9):
        raise ValueError("source list is not bounded")
    if row["kind"] == "PUBLIC_OBSERVATION" and not sources:
        raise ValueError("public observation needs a verified source receipt")
    seen = set()
    for item in sources:
        if item.keys() != {"url", "retrieved_at", "sha256", "role", "depends_on"}:
            raise ValueError("unexpected source fields")
        public_url(item["url"])
        if item["url"] in seen or not SHA.fullmatch(item["sha256"]):
            raise ValueError("duplicate source or invalid snapshot digest")
        if checked_time(item["retrieved_at"]) > observed:
            raise ValueError("source retrieved after observation")
        if item["role"] not in {"PRIMARY", "ATTRIBUTED", "DEPENDENT"}:
            raise ValueError("unrecognized source role")
        parents = item["depends_on"]
        if not isinstance(parents, list) or not set(parents) <= seen or (item["role"] == "DEPENDENT" and not parents):
            raise ValueError("source dependency missing or out of order")
        seen.add(item["url"])


def verify_review(row, approval):
    validate_record(row)
    if "aev" in row:
        raise ValueError("autonomous records must come from the deterministic research path")
    expected = {
        "schema": "se-live-owner-review-v1",
        "reviewer": OWNER,
        "decision": "APPROVE_OFFLINE_STAGE",
        "permission": row["permission"],
        "record_id": row["id"],
        "content_sha256": digest(canonical(row)),
    }
    if approval.keys() != set(expected) | {"approved_at"} or any(approval[key] != value for key, value in expected.items()):
        raise ValueError("owner review does not cover the exact candidate")
    if not checked_time(row["observed_at"]) <= checked_time(approval["approved_at"]) <= datetime.now(timezone.utc):
        raise ValueError("approval time outside the permitted window")
    return expected["content_sha256"]


def page(route, title, body):
    return (f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)} | StructEvidence</title>
<link rel="canonical" href="{PUBLIC_ROOT}{route}">
<link rel="stylesheet" href="/assets/product.css">
<link rel="stylesheet" href="/assets/live-research.css"></head>
<body><header class="product-header"><nav class="lr-nav" aria-label="Research navigation">
<a href="/">StructEvidence</a><a href="/research/">Live Research</a>
<a href="/research/daily/">Daily records</a><a href="/cases/">Evidence cases</a>
</nav></header><main id="main" class="lr-main">{body}</main></body></html>
""").encode()


def boundary(observations, hypotheses, accepted, gaps, status, corrections):
    sections = [
        ("Observations", observations), ("Hypotheses", hypotheses),
        ("Accepted evidence", accepted), ("Open gaps", gaps),
        ("Experimental status", status), ("Corrections", corrections),
    ]
    return '<div class="lr-boundary">' + "".join(
        f"<section><h2>{heading}</h2><p>{escape(value)}</p></section>"
        for heading, value in sections
    ) + "</div>"


def website_files(root, records):
    protocol_path = root / PROTOCOL
    protocol = read_json(protocol_path)
    raw_protocol = protocol_path.read_bytes()
    if protocol["status"] != "REGISTERED_PRE_T0" or protocol["actual_t0"] is not None:
        raise ValueError("T0 changes require an appended receipt and a reviewed renderer revision")
    data = {}

    def put(route, title, heading, detail, blocks):
        data[route.strip("/") + "/index.html"] = page(
            route, title, f"<h1>{escape(heading)}</h1>{detail}{blocks}")

    navigation = '<ul class="lr-programs">' + "".join(
        f'<li><a href="/research/{slug}/">{title}</a><p>{description}</p></li>'
        for slug, (title, description, _) in PILLARS.items()
    ) + "</ul>"
    put("/research/", "Live Research", "Live Research",
        '<p class="lr-lead">Follow public research questions, study protocols and new observations as records become available.</p>'
        + navigation + ('<p><a href="/research/market-value-reconstruction/">Market Value Reconstruction</a> · Research preview</p>'
                        if (root / "research/market-value-reconstruction/index.html").is_file() else ""),
        boundary("Read the dated public projections in Daily records.", "Each proposed question has a separate research status.",
                 "Formal conclusions are maintained in the evidence cases.", "Studies list the data and review still needed.",
                 "The market-structure protocol is registered before T0. Three programs are proposed.",
                 "Corrections appear as new records with links to their predecessors."))

    for slug, (title, description, status) in PILLARS.items():
        detail = f'<p class="lr-lead">{description}</p>'
        if slug == "market-structure":
            detail += f'<p><a href="{PROGRAM}">MOS-SE-235-001 · Nasdaq 23/5 protocol</a></p>'
        put(f"/research/{slug}/", title, title, detail,
            boundary("No program observations have been released here.", "Research questions are exploratory until tested.",
                     "No accepted evidence is recorded for this program.", "See the registered protocol when available.",
                     status, "No program corrections have been released."))

    hypothesis_items = "".join(
        f"<li><strong>{escape(item['id'])}</strong> {escape(item['statement'])}</li>"
        for item in protocol["hypotheses"]
    )
    source_items = "".join(
        f'<li><a href="{escape(item["url"], quote=True)}">{escape(item["title"])}</a></li>'
        for item in protocol["sources"]
    )
    detail = (
        '<p class="lr-lead">Registered before T0. First-session trading verification is pending.</p>'
        '<p>Planned T0 is 7 December 2026 at 09:00 UTC+7. '
        'The study follows BTC, ETH, XRP, QQQ and IBIT at T+1, T+7, T+30 and T+90.</p>'
        f'<p><a href="protocol-v1.json">Frozen protocol JSON</a><br>SHA-256 <code>{digest(raw_protocol)}</code></p>'
        f'<details><summary>Registered hypotheses and schedule sources</summary><ul>{hypothesis_items}</ul><ul>{source_items}</ul></details>'
    )
    put(PROGRAM, protocol["title"], "MOS-SE-235-001", detail,
        boundary("Nasdaq has announced the planned session schedule.", "See the frozen hypotheses in the protocol.",
                 "The announcement establishes the planned schedule. Actual T0 awaits the first-session receipt.",
                 "Venue-attributed trade prints and qualified baseline data are pending.",
                 "Registered before T0. No trading or results are recorded.", "No protocol corrections are recorded."))
    data[PROTOCOL] = raw_protocol

    ordered = sorted(records.values(), key=lambda row: (checked_time(row["observed_at"]), row["id"]), reverse=True)
    nav = "".join(
        f'<li><a href="records/{row["id"]}/">{escape(row["title"])}</a>'
        + (f' · Corrects <a href="records/{row["supersedes"]["record_id"]}/">{row["supersedes"]["record_id"]}</a>' if row["supersedes"] else "")
        + "</li>" for row in ordered
    )
    put("/research/daily/", "Daily research records", "Daily research records",
        f'<ul>{nav}</ul>' if nav else '<p class="lr-lead">The release set contains no approved dated records.</p>',
        boundary("Records retain observation time and original event time where known.",
                 "P1 hypotheses are explicitly unverified.", "Formal changes are published through the evidence-case process.",
                 "A missing period means coverage has not been verified.", "Proposed and registered studies retain their own status.",
                 "Corrections link to their earlier record."))
    feed = [{"id": row["id"], "kind": row["kind"], "observed_at": row["observed_at"],
             "event_at": row["event_at"], "sha256": digest(canonical(row)),
             "url": f"{PUBLIC_ROOT}/research/daily/records/{row['id']}/"} for row in ordered]
    data["research/daily/feed.json"] = canonical({"schema": "se-live-research-feed-v1", "records": feed})
    for row in ordered:
        record_id = row["id"]
        path = f"/research/daily/records/{record_id}/"
        source_links = "".join(f'<li><a href="{escape(source["url"], quote=True)}">{escape(source["url"])}</a></li>'
                               for source in row["sources"])
        predecessor = row["supersedes"]
        correction = (f'<p><a href="../{predecessor["record_id"]}/">Earlier record</a><br>'
                      f'SHA-256 <code>{predecessor["sha256"]}</code></p>' if predecessor else "")
        aev = row.get("aev")
        assessment = ""
        if aev:
            assessment = (
                f'<p>Claim <code>{escape(aev["claim_id"])}</code> · '
                f'{escape(aev["verdict"].replace("_", " ").title())}</p>'
                f'<p>Coverage: {escape(aev["coverage"].replace("_", " ").lower())}. '
                'Independent empirical confirmation has yet to be established.</p>'
                f'<p>Evidence cutoff {escape(row["knowledge_cutoff"])}.</p>'
                f'<dl><dt>Competing explanation</dt><dd>{escape(aev["alternative"])}</dd>'
                f'<dt>What would change this conclusion?</dt><dd>{escape(aev["falsifier"])}</dd>'
                f'<dt>Next check</dt><dd>{escape(aev["next_step"])}</dd></dl>'
                f'<p><a href="/research/aev-policy-v1.json">Frozen verification policy</a> · '
                f'<code>{aev["policy_sha256"]}</code></p>'
            )
        kind = "Unverified hypothesis" if row["permission"] == "P1" else row["kind"].replace("_", " ").capitalize()
        put(path, row["title"], row["title"], (
            f'<p data-record-id="{record_id}">{kind}</p><p>{escape(row["summary"])}</p>'
            f'<p>Event time {escape(row["event_at"] or "Unknown")}. Observed {escape(row["observed_at"])}.</p>'
            f'<p><a href="index.json">Structured record</a> · SHA-256 <code>{digest(canonical(row))}</code></p>'
            f'<ul>{source_links}</ul>{assessment}{correction}'),
            boundary("See the timestamped record and source roles.", "P1 entries remain unverified.",
                     "Accepted conclusion is maintained separately.", row["limitations"],
                     "See the relevant program for experimental status.",
                     "This record links an earlier entry." if predecessor else "No correction is linked from this record."))
        data[path.strip("/") + "/index.json"] = canonical(row)
    return data


def write_site(root, files):
    """Update projections while refusing to replace immutable bytes."""
    for rel, data in files.items():
        for prefix in (root, root / "docs"):
            path = prefix / rel
            if (rel == PROTOCOL or rel.startswith("research/daily/records/")) and path.exists():
                if path.read_bytes() != data:
                    raise ValueError(f"immutable bytes differ: {rel}")
    for rel, data in files.items():
        for prefix in (root, root / "docs"):
            path = prefix / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists() or path.read_bytes() != data:
                path.write_bytes(data)


def load_records(root):
    records = {}
    for entry in sorted((root / "research/daily/records").glob("*/index.json")):
        row = read_json(entry)
        validate_record(row)
        if entry.parent.name != row["id"] or row["id"] in records:
            raise ValueError("record identity collision")
        if entry.read_bytes() != canonical(row):
            raise ValueError("record is not stored as canonical bytes")
        records[row["id"]] = row
    for row in records.values():
        verify_predecessor(row, records)
    return records


def verify_predecessor(row, records):
    reference = row["supersedes"]
    if reference is None:
        return
    predecessor = records.get(reference["record_id"])
    if (not predecessor or digest(canonical(predecessor)) != reference["sha256"]
            or checked_time(predecessor["observed_at"]) >= checked_time(row["observed_at"])):
        raise ValueError("correction must bind an earlier record and its exact digest")
    if "aev" in row:
        older = predecessor.get("aev", {})
        if any(row["aev"][key] != older.get(key) for key in ("claim_id", "subject")):
            raise ValueError("correction cannot cross a research claim")


def stage(root, output, candidate_path, approval_path):
    for path in (output, candidate_path, approval_path):
        if path.resolve().is_relative_to(root.resolve()):
            raise ValueError("staging inputs and output belong outside the site checkout")
    row, approval = read_json(candidate_path), read_json(approval_path)
    content_sha = verify_review(row, approval)
    records = load_records(root)
    previous = records.get(row["id"])
    if previous is not None and canonical(previous) != canonical(row):
        raise ValueError("same record identity has different bytes")
    verify_predecessor(row, records)
    records[row["id"]] = row
    return stage_projection(root, output, records, [row["id"]], content_sha)


def stage_projection(root, output, records, record_ids, content_sha, *, autonomous=False):
    record_id = record_ids[-1]
    files = website_files(root, records)
    # Stage only the daily projection. Program pages and protocols have their own reviewed source.
    files = {rel: data for rel, data in files.items() if rel.startswith("research/daily/")}
    metadata = {
        "schema": "se-live-research-stage-v2" if autonomous else "se-live-research-stage-v1",
        "state": "STAGED_AEV_OFFLINE" if autonomous else "STAGED_FOR_RELEASE_REVIEW",
        "record_id": record_id,
        "content_sha256": content_sha,
        "files": {rel: digest(data) for rel, data in sorted(files.items())},
    }
    if autonomous:
        metadata["new_records"] = record_ids
    manifest = canonical(metadata)
    output.mkdir(parents=True, exist_ok=True)
    target = output / record_id
    if target.exists():
        if (target / "manifest.json").read_bytes() != manifest:
            raise ValueError("staged record identity already exists with different bytes")
        verify_stage(target, digest(manifest))
        return target
    work = Path(tempfile.mkdtemp(dir=output, prefix=".live-research-"))
    try:
        for rel, data in files.items():
            for prefix in (work, work / "docs"):
                path = prefix / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        (work / "manifest.json").write_bytes(manifest)
        verify_stage(work, digest(manifest))
        os.rename(work, target)
    finally:
        if work.exists():
            shutil.rmtree(work)
    return target


def verify_stage(bundle, expected_manifest_sha):
    raw = (bundle / "manifest.json").read_bytes()
    if digest(raw) != expected_manifest_sha:
        raise ValueError("manifest digest differs from the trusted handoff")
    manifest = read_json(bundle / "manifest.json")
    record_id = manifest["record_id"]
    schema = manifest.get("schema")
    states = {"se-live-research-stage-v1": "STAGED_FOR_RELEASE_REVIEW",
              "se-live-research-stage-v2": "STAGED_AEV_OFFLINE"}
    if schema not in states or manifest["state"] != states[schema] or not ID.fullmatch(record_id):
        raise ValueError("unexpected release manifest")
    ids = manifest["new_records"] if schema == "se-live-research-stage-v2" else [record_id]
    if not ids or len(ids) != len(set(ids)) or ids[-1] != record_id or any(not ID.fullmatch(i) for i in ids):
        raise ValueError("invalid staged record identities")
    record_path = f"research/daily/records/{record_id}/index.json"
    if (manifest["files"].get(record_path) != manifest["content_sha256"]
            or not {"research/daily/index.html", "research/daily/feed.json", record_path,
                    record_path.removesuffix(".json") + ".html"} <= manifest["files"].keys()):
        raise ValueError("manifest does not bind the approved record and its projections")
    expected_paths = {"manifest.json"}
    for rel, sha in manifest["files"].items():
        if not re.fullmatch(r"research/daily/(?:index\.html|feed\.json|records/lr-[a-z0-9-]+/index\.(?:html|json))", rel):
            raise ValueError("unexpected release path")
        for name in (rel, f"docs/{rel}"):
            file = bundle / name
            if file.is_symlink() or not file.resolve().is_relative_to(bundle.resolve()) or digest(file.read_bytes()) != sha:
                raise ValueError("release body or mirror digest mismatch")
            expected_paths.add(name)
    for identity in ids:
        stem = f"research/daily/records/{identity}/index"
        if any(stem + ext not in expected_paths for ext in (".json", ".html")):
            raise ValueError("new record is missing its public projection")
        row = read_json(bundle / (stem + ".json"))
        validate_record(row)
        if row["id"] != identity or (schema == "se-live-research-stage-v2" and "aev" not in row):
            raise ValueError("new record has an unrelated identity")
        if f'data-record-id="{identity}"'.encode() not in (bundle / (stem + ".html")).read_bytes():
            raise ValueError("new record marker missing")
    actual_paths = {str(file.relative_to(bundle)) for file in bundle.rglob("*") if file.is_file() or file.is_symlink()}
    if actual_paths != expected_paths:
        raise ValueError("bundle contains missing or unexpected files")
    return manifest


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_https(url):
    opener = build_opener(NoRedirect())
    request = Request(url, headers={"User-Agent": "StructEvidence-release-verifier"})
    with opener.open(request, timeout=15) as response:
        body = response.read(2_000_001)
        if response.status != 200 or response.url != url or len(body) > 2_000_000:
            raise ValueError(f"unverified HTTP response for {url}")
        return body


def verify_live(bundle, manifest_sha, deployment_id, commit, fetch=fetch_https):
    manifest = verify_stage(bundle, manifest_sha)
    if deployment_id < 1 or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("invalid deployment identity")
    path = f"{GITHUB}/deployments/{deployment_id}"
    deployment = json.loads(fetch(path))
    statuses = json.loads(fetch(f"{path}/statuses"))
    status = statuses[0] if statuses else {}
    if (deployment.get("id") != deployment_id or deployment.get("sha") != commit
            or deployment.get("ref") not in {"main", "refs/heads/main"}
            or deployment.get("environment") != "github-pages"
            or status.get("state") != "success" or not status.get("id")
            or status.get("environment_url", "").rstrip("/") != PUBLIC_ROOT):
        raise ValueError("no matching successful GitHub Pages deployment receipt")
    if not checked_time(deployment["created_at"]) <= checked_time(status["created_at"]) <= datetime.now(timezone.utc):
        raise ValueError("deployment timestamps do not establish a completed release")
    tree = json.loads(fetch(f"{GITHUB}/git/trees/{commit}?recursive=1"))
    if tree.get("truncated") is not False:
        raise ValueError("deployed Git tree could not be fully checked")
    blobs = {node["path"]: node["sha"] for node in tree["tree"] if node["type"] == "blob"}
    record_id = manifest["record_id"]
    for rel, sha in manifest["files"].items():
        staged = (bundle / rel).read_bytes()
        git_blob = hashlib.sha1(f"blob {len(staged)}\0".encode() + staged).hexdigest()
        if any(blobs.get(path) != git_blob for path in (rel, f"docs/{rel}")):
            raise ValueError(f"deployed tree does not contain the reviewed projection: {rel}")
        public_path = rel.removesuffix("index.html") if rel.endswith("/index.html") else rel
        body = fetch(f"{PUBLIC_ROOT}/{public_path}")
        if digest(body) != sha:
            raise ValueError(f"stale or different production body: {rel}")
        if rel.startswith("research/daily/records/") and rel.endswith("/index.html"):
            identity = rel.split("/")[3]
            if f'data-record-id="{identity}"'.encode() not in body:
                raise ValueError("expected production record marker missing")
    return {
        "schema": "se-live-public-readback-v1", "website_publication": "PUBLISHED_VERIFIED",
        "manifest_sha256": manifest_sha, "record_id": record_id, "deployed_sha": commit,
        "deployment_id": deployment_id, "deployment_status_id": status["id"],
        "checked_at": datetime.now(timezone.utc).isoformat(), "report_delivery": "UNVERIFIED",
    }


def write_once(output, data):
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=output.parent, prefix=".se-record-")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(temporary, output)
        except FileExistsError:
            if output.is_symlink() or output.read_bytes() != data:
                raise ValueError("artifact identity collision")
    finally:
        os.unlink(temporary)


def export_handoff(run_path, ledger_path, output):
    """Emit a small shared receipt without raw case data, draft copy or file paths."""
    run = read_json(run_path)
    if not RUN.fullmatch(run["run_id"]) or not run.get("ended_at"):
        raise ValueError("a completed unified run is required")
    day = date.fromisoformat(run["date_sgt"]).isoformat()
    if run["run_id"][7:15] != day.replace("-", ""):
        raise ValueError("run identity date mismatch")
    run_identity = json.dumps(run, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    if ledger_path.is_symlink() or ledger_path.stat().st_size > 4_000_000:
        raise ValueError("invalid unified run ledger")
    ledger_rows = [json.loads(line) for line in ledger_path.read_text().splitlines() if line]
    bound = [entry for entry in ledger_rows if entry.get("run_id") == run["run_id"]]
    if len(bound) != 1 or bound[0].get("event_id") != digest(run_identity):
        raise ValueError("no unique matching ledger receipt for the completed run")
    cases = run["pipeline"]["cases"]
    if cases not in {"PASS", "PARTIAL", "BLOCKED", "UNVERIFIED"}:
        raise ValueError("unexpected review state")
    value = dict(zip(HANDOFF_FIELDS, ("se-research-handoff-v1", run["run_id"], day,
                 "EXECUTOR_COMPLETED", cases, "UNVERIFIED", "UNVERIFIED", digest(run_path.read_bytes()))))
    data = canonical(value)
    write_once(output, data)
    return digest(data)


def verify_handoff(path, expected_sha):
    row = read_json(path)
    if digest(path.read_bytes()) != expected_sha or not SHA.fullmatch(expected_sha):
        raise ValueError("shared handoff digest mismatch")
    if (row.keys() != set(HANDOFF_FIELDS) or row["schema"] != "se-research-handoff-v1"
            or not RUN.fullmatch(row["run_id"]) or not SHA.fullmatch(row["source_run_sha256"])
            or row["run_id"][7:15] != date.fromisoformat(row["date_sgt"]).strftime("%Y%m%d")
            or row["research_execution"] != "EXECUTOR_COMPLETED"
            or row["research_review"] not in {"PASS", "PARTIAL", "BLOCKED", "UNVERIFIED"}
            or row["website_publication"] != "UNVERIFIED" or row["report_delivery"] != "UNVERIFIED"):
        raise ValueError("shared handoff fields or status are invalid")
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    build = sub.add_parser("build")
    build.add_argument("--check", action="store_true")
    prepare = sub.add_parser("stage")
    prepare.add_argument("--candidate", type=Path, required=True)
    prepare.add_argument("--owner-review", type=Path, required=True)
    prepare.add_argument("--output", type=Path, required=True)
    verify = sub.add_parser("verify-stage")
    verify.add_argument("--bundle", type=Path, required=True)
    verify.add_argument("--manifest-sha256", required=True)
    live = sub.add_parser("verify-live")
    live.add_argument("--bundle", type=Path, required=True)
    live.add_argument("--manifest-sha256", required=True)
    live.add_argument("--deployment-id", type=int, required=True)
    live.add_argument("--expected-sha", required=True)
    live.add_argument("--receipt", type=Path, required=True)
    handoff = sub.add_parser("handoff")
    handoff.add_argument("--run", type=Path, required=True)
    handoff.add_argument("--ledger", type=Path, required=True)
    handoff.add_argument("--output", type=Path, required=True)
    check = sub.add_parser("verify-handoff")
    check.add_argument("--receipt", type=Path, required=True)
    check.add_argument("--sha256", required=True)
    args = parser.parse_args()
    if args.action == "build":
        files = website_files(ROOT, load_records(ROOT))
        if args.check:
            for rel, data in files.items():
                for prefix in (ROOT, ROOT / "docs"):
                    if (prefix / rel).read_bytes() != data:
                        raise ValueError(f"projection differs: {rel}")
        else:
            write_site(ROOT, files)
    elif args.action == "stage":
        target = stage(ROOT, args.output, args.candidate, args.owner_review)
        print(f"{target} {digest((target / 'manifest.json').read_bytes())}")
    elif args.action == "verify-stage":
        print(verify_stage(args.bundle, args.manifest_sha256)["state"])
    elif args.action == "verify-live":
        if args.receipt.resolve().is_relative_to(ROOT):
            raise ValueError("readback receipt belongs outside the site checkout")
        receipt = verify_live(args.bundle, args.manifest_sha256, args.deployment_id, args.expected_sha)
        write_once(args.receipt, canonical(receipt))
        print(receipt["website_publication"])
    elif args.action == "verify-handoff":
        print(verify_handoff(args.receipt, args.sha256)["run_id"])
    else:
        if args.output.resolve().is_relative_to(ROOT):
            raise ValueError("handoff output must be outside the site checkout")
        print(export_handoff(args.run, args.ledger, args.output))


if __name__ == "__main__":
    main()
