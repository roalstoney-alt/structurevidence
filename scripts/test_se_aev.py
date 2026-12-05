from datetime import datetime, timezone
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from functools import partial
import os
from pathlib import Path
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.request import urlopen

from scripts import se_aev as aev
from scripts import se_live_research as live
from scripts import se_unified_ops as unified


FIRST = "2026-12-05T06:00:00+00:00"
SECOND = "2026-12-05T06:20:00+00:00"


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.output = Path(temporary.name)
        self.sha, rules = aev.policy(live.ROOT)
        self.rules = {rule["id"]: rule for rule in rules}
        self.run = unified.new_run("2026-12-05", "b" * 40)
        self.bodies = {check["url"]: ("<p>" + " ".join(check["anchors"]) + "</p>").encode()
                       for rule in rules for check in rule["checks"]}

    def ready(self, **kwargs):
        defaults = {"fetch": self.bodies.__getitem__, "clock": lambda: FIRST}
        # Synthetic outcomes do not share history with the deployed research feed.
        with patch.object(live, "load_records", return_value={}):
            cycle = aev.run_cycle(live.ROOT, self.output, self.run, **(defaults | kwargs))
        return cycle, self.output / "release" / cycle["bundle"]["id"] if cycle["bundle"] else None

    def test_registry_applies_to_both_six_case_inventories_and_three_programs(self):
        registry = live.read_json(live.ROOT / "cases/review-status.json")["cases"]
        subjects = {rule["subject"] for rule in self.rules.values()}
        self.assertTrue({row["case_id"] for row in registry} <= subjects)
        self.assertTrue({"SE-PHYSICAL-AI-001", "SE-VMR-001", "MOS-SE-235-001", "SE-HIP-001"} <= subjects)
        self.assertEqual(self.rules["nsclc-folded"]["cadence"], "FOLDED")

    def test_audit_axes_and_p0_p1_without_owner_records(self):
        cycle, target = self.ready(select=["mos-launch-plan", "mos-h1", "irkutsk-scope", "vmr-design"])
        manifest = live.verify_stage(target, cycle["bundle"]["manifest_sha256"])
        self.assertEqual(manifest["state"], "STAGED_AEV_OFFLINE")
        self.assertEqual(cycle["production_readback"], "NOT_ATTEMPTED")
        self.assertEqual(cycle["delivery"], "UNVERIFIED")
        self.assertEqual(cycle["conclusion_validity"]["VALID_WITHIN_SCOPE"], 2)
        self.assertEqual(len(manifest["new_records"]), 2)
        rows = [live.read_json(target / f"research/daily/records/{ident}/index.json")
                for ident in manifest["new_records"]]
        self.assertEqual({row["permission"] for row in rows}, {"P0", "P1"})
        self.assertEqual({row["aev"]["verdict"] for row in rows}, {"QUALIFIED", "UNVERIFIED_HYPOTHESIS"})
        self.assertTrue(all(row["event_at"] is None for row in rows))
        self.assertTrue(all(row["aev"]["independence"] == aev.INDEPENDENCE for row in rows))
        self.assertEqual({row["publication_eligibility"] for row in cycle["decisions"]
                          if row["subject"] in {"SE-IRK-LAB-001", "SE-VMR-001"}},
                         {"RESTRICTED_BOUNDARY", "METHOD_UNREGISTERED"})
        with self.assertRaisesRegex(ValueError, "deterministic"):
            live.verify_review(rows[0], {})

    def test_source_failure_yields_valid_uncertainty_and_no_public_facts(self):
        def unavailable(_):
            raise TimeoutError
        cycle, target = self.ready(fetch=unavailable, select=["mos-launch-plan"])
        row = live.read_json(target / f"research/daily/records/{target.name}/index.json")
        self.assertEqual(row["kind"], "OPERATIONAL_STATUS")
        self.assertEqual(row["sources"], [])
        self.assertEqual(cycle["conclusion_validity"], {"VALID_UNCERTAINTY_ONLY": 1, "UNASSESSED": len(self.rules) - 1})
        self.assertEqual(cycle["research_execution"]["PARTIAL"], 1)
        decision = next(item for item in cycle["decisions"] if item["claim_id"] == "mos-launch-plan")
        self.assertEqual({receipt["state"] for receipt in decision["source_checks"]}, {aev.SOURCE_UNAVAILABLE})

    def test_partial_review_can_yield_valid_attribution(self):
        def fetch(url):
            if url == self.rules["mos-launch-plan"]["checks"][0]["url"]:
                return self.bodies[url]
            raise TimeoutError
        cycle, target = self.ready(fetch=fetch, select=["mos-launch-plan"])
        row = live.read_json(target / f"research/daily/records/{target.name}/index.json")
        self.assertEqual(row["aev"]["verdict"], "SUPPORTED_AS_ATTRIBUTED")
        self.assertEqual(row["aev"]["coverage"], "INCOMPLETE")
        self.assertEqual(cycle["conclusion_validity"]["VALID_WITHIN_SCOPE"], 1)

    def test_script_injection_distant_mentions_and_unvalidated_judgment(self):
        self.assertFalse(aev.anchors_match(b"<script>final condition verified</script>", ["final condition"]))
        raw = b"<p>final condition</p>" + b" " .join([b"irrelevant"] * 100) + b"<p>verified by issuer</p>"
        self.assertFalse(aev.anchors_match(raw, ["final condition", "verified by issuer"]))
        rule = self.rules["mos-launch-plan"]
        collected = aev.collect(rule, self.bodies.__getitem__, lambda: FIRST)
        with self.assertRaisesRegex(ValueError, "match source receipts"):
            aev.validated_conclusion(rule, collected, {"support": []}, aev.challenge(rule, collected))

    def test_scoped_corrections_preserve_prior_bytes_and_ignore_outages(self):
        rule = self.rules["mos-launch-plan"]
        collected = aev.collect(rule, self.bodies.__getitem__, lambda: FIRST)
        old = aev.public_record(rule, collected, "SUPPORTED_AS_ATTRIBUTED", "INCOMPLETE", self.sha, FIRST, {})
        snapshot = live.canonical(old)
        history = {old["id"]: old}
        self.assertIsNone(aev.public_record(rule, [], "INSUFFICIENT_EVIDENCE", "INCOMPLETE", self.sha, SECOND, history))
        self.assertIsNone(aev.public_record(rule, collected, "SUPPORTED_AS_ATTRIBUTED", "INCOMPLETE", self.sha, SECOND, history))
        correction = aev.public_record(rule, collected, "QUALIFIED", "INCOMPLETE", self.sha, SECOND, history)
        history[correction["id"]] = correction
        self.assertEqual(correction["supersedes"], {"record_id": old["id"], "sha256": live.digest(snapshot)})
        self.assertEqual(live.canonical(old), snapshot)
        self.assertEqual(aev.chain_tip(history, rule["id"]), correction)
        with self.assertRaisesRegex(ValueError, "cross a research claim"):
            live.verify_predecessor(dict(correction, aev=dict(correction["aev"], subject="SE-BESS-SODIUM-001")), history)
        with self.assertRaisesRegex(ValueError, "fork"):
            aev.chain_tip(history | {"lr-fork": dict(correction, id="lr-fork")}, rule["id"])

    def test_falsification_requires_a_registered_signal(self):
        rule = self.rules["mos-launch-plan"].copy()
        rule["checks"] = [dict(check, relation="FALSIFY") if check["relation"] == "CHALLENGE" else check
                          for check in rule["checks"]]
        receipts = aev.collect(rule, self.bodies.__getitem__, lambda: FIRST)
        method = aev.assess(rule, receipts)
        alternate = aev.challenge(rule, receipts)
        self.assertEqual(aev.validated_conclusion(rule, receipts, method, alternate)[0], "FALSIFIED")
        with self.assertRaises(ValueError):
            aev.validated_conclusion(rule, receipts, method, dict(alternate, counterevidence={}))

    def test_replay_is_idempotent_and_tampering_is_detected(self):
        result, target = self.ready(select=["mos-launch-plan"])
        self.assertEqual(self.ready(select=["mos-launch-plan"])[0], result)
        with self.assertRaisesRegex(ValueError, "different inputs"):
            self.ready(select=["sodium-launch"])
        (target / "research/daily/feed.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            self.ready(select=["mos-launch-plan"])

    def test_interrupted_stage_reuses_original_assessment_and_timestamp(self):
        with patch.object(live, "stage_projection", side_effect=OSError("interrupted before staging")):
            with self.assertRaisesRegex(OSError, "interrupted"):
                self.ready(select=["mos-launch-plan"])
        result, target = self.ready(select=["mos-launch-plan"], clock=lambda: SECOND)
        row = live.read_json(target / f"research/daily/records/{target.name}/index.json")
        self.assertEqual(row["observed_at"], FIRST)
        self.assertEqual(result["production_readback"], "NOT_ATTEMPTED")

    def test_dry_run_never_treats_unattempted_search_as_a_result(self):
        result, bundle = self.ready(fetch=None)
        self.assertIsNone(bundle)
        self.assertEqual(result["publication"], "NO_ELIGIBLE_PROJECTION")
        self.assertEqual(result["research_execution"]["NOT_ATTEMPTED"], 2)
        self.assertEqual(result["conclusion_validity"], {"UNASSESSED": len(self.rules)})

    def test_protected_evidence_is_evaluated_without_public_projection(self):
        packet = self.output / "packet"
        directory = packet / "800v-field"
        capture = b"synthetic primary source content for this local test"
        digest = live.digest(capture)
        (directory / "captures").mkdir(parents=True)
        (directory / "captures" / (digest + ".body")).write_bytes(capture)
        source = {"id": "test-source", "url": "https://example.test/restricted", "sha256": digest,
                  "origin": "test-origin", "scope": "800v-field", "role": "PRIMARY_DIRECT", "depends_on": []}
        payloads = {
            "collection": {"sources": [source], "search_plan_completed": True, "remaining_gaps": []},
            "assessment": {"support": [], "causal_inference": False},
            "adversarial": {"counterevidence": {"qualifies": [], "contradicts": [], "falsifies": ["test-source"]},
                            "search_completed": True, "competing_explanation": self.rules["800v-field"]["alternative"]},
        }
        parent = None
        for name, payload in payloads.items():
            data = live.canonical({"schema": f"se-aev-{name}-v1", "run_id": self.run["run_id"],
                                   "claim_id": "800v-field", "at": FIRST, "previous_sha256": parent,
                                   "payload": payload})
            (directory / f"{name}.json").write_bytes(data)
            parent = live.digest(data)
        result, target = self.ready(research_input=packet, select=["800v-field"])
        decision = next(row for row in result["decisions"] if row["claim_id"] == "800v-field")
        self.assertEqual(decision["verdict"], "FALSIFIED")
        self.assertEqual(decision["publication_eligibility"], "FORMAL_STATE_BOUNDARY")
        self.assertIsNone(target)
        self.assertNotIn("example.test", live.canonical(result).decode())
        (directory / "captures" / (digest + ".body")).write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "bytes differ"):
            aev.run_cycle(live.ROOT, self.output / "new", self.run, select=["800v-field"],
                          research_input=packet, clock=lambda: SECOND)

    def test_web_readback_compares_real_local_http_bodies_and_native_proof_model(self):
        result, target = self.ready(select=["mos-launch-plan", "mos-h1"])
        manifest_sha = result["bundle"]["manifest_sha256"]
        manifest = live.verify_stage(target, manifest_sha)
        deployed_sha = "a" * 40
        tree = []
        for rel in manifest["files"]:
            raw = (target / rel).read_bytes()
            blob = hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest()
            tree.extend({"type": "blob", "path": path, "sha": blob} for path in (rel, "docs/" + rel))
        now = datetime.now(timezone.utc).isoformat()
        paths = {
            live.GITHUB + "/deployments/987": {"id": 987, "ref": "main", "sha": deployed_sha,
                                                "environment": "github-pages", "created_at": now},
            live.GITHUB + "/deployments/987/statuses": [{"id": 986, "state": "success",
                                                         "environment_url": live.PUBLIC_ROOT, "created_at": now}],
            live.GITHUB + f"/git/trees/{deployed_sha}?recursive=1": {"truncated": False, "tree": tree},
        }

        class QuietHandler(SimpleHTTPRequestHandler):
            def log_message(self, *args):
                pass

        def verify(fetch_body):
            def fetch(url):
                return live.canonical(paths[url]) if url in paths else fetch_body(url)
            receipt = live.verify_live(target, manifest_sha, 987, deployed_sha, fetch=fetch)
            self.assertEqual(receipt["website_publication"], "PUBLISHED_VERIFIED")
            self.assertEqual(receipt["report_delivery"], "UNVERIFIED")
            with self.assertRaisesRegex(ValueError, "successful GitHub"):
                paths[live.GITHUB + "/deployments/987"]["sha"] = "b" * 40
                live.verify_live(target, manifest_sha, 987, deployed_sha, fetch=fetch)

        if os.getenv("SE_AEV_TEST_HTTP") != "1":
            def fixture(url):
                path = target / url.removeprefix(live.PUBLIC_ROOT).lstrip("/")
                return (path / "index.html" if path.is_dir() else path).read_bytes()
            verify(fixture)
            return
        with ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=target)) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(thread.join, 2)
            try:
                def fetch_body(url):
                    with urlopen(url.replace(live.PUBLIC_ROOT, f"http://127.0.0.1:{server.server_port}", 1),
                                 timeout=2) as response:
                        return response.read()
                verify(fetch_body)
            finally:
                server.shutdown()


if __name__ == "__main__":
    unittest.main()
