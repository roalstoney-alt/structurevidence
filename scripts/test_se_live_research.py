import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from scripts import se_live_research as live
from scripts import se_unified_ops as unified


class LiveResearchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.record = {
            "id": "lr-test-observation", "permission": "P0", "kind": "PUBLIC_OBSERVATION",
            "visibility": "PUBLIC", "title": "Synthetic test notice", "summary": "A test notice was observed.",
            "limitations": "Fixture for local validation.",
            "event_at": "2026-11-01T12:00:00+00:00", "observed_at": "2026-11-02T12:00:00+00:00",
            "knowledge_cutoff": "2026-11-02T12:00:00+00:00", "supersedes": None,
            "sources": [{"url": "https://www.nasdaq.com/23-5-trading", "retrieved_at": "2026-11-02T11:00:00+00:00",
                         "sha256": "a" * 64, "role": "PRIMARY", "depends_on": []}],
        }
        self.approval = {
            "schema": "se-live-owner-review-v1", "reviewer": "roalstoney-alt",
            "decision": "APPROVE_OFFLINE_STAGE", "permission": "P0", "record_id": self.record["id"],
            "approved_at": "2026-11-03T12:00:00+00:00", "content_sha256": live.digest(live.canonical(self.record)),
        }

    def stage(self):
        record = self.root / "candidate.json"
        approval = self.root / "owner-review.json"
        record.write_bytes(live.canonical(self.record))
        approval.write_bytes(live.canonical(self.approval))
        return live.stage(live.ROOT, self.root / "release", record, approval)

    def test_seven_routes_mirror_and_protocol_is_preregistered(self):
        files = live.website_files(live.ROOT, live.load_records(live.ROOT))
        self.assertEqual(len([p for p in files if p.endswith("index.html")
                              and not p.startswith("research/daily/records/")]), 7)
        for name, expected in files.items():
            self.assertEqual((live.ROOT / name).read_bytes(), expected)
            self.assertEqual((live.ROOT / "docs" / name).read_bytes(), expected)
            if name.endswith("index.html"):
                for label in (b"Observations", b"Hypotheses", b"Accepted evidence", b"Open gaps", b"Experimental status", b"Corrections"):
                    self.assertIn(label, expected)
        protocol = json.loads(files[live.PROTOCOL])
        self.assertIsNone(protocol["actual_t0"])
        self.assertEqual(protocol["checkpoints_days"], [1, 7, 30, 90])
        self.assertEqual(protocol["assets"], ["BTC", "ETH", "XRP", "QQQ", "IBIT"])

    def test_permission_levels_and_unknown_fields_fail_closed(self):
        for row in (dict(self.record, permission="P2"), dict(self.record, permission="P3"),
                    dict(self.record, permission="P1"), dict(self.record, visibility="PRIVATE"),
                    dict(self.record, internal_notes="fixture"), dict(self.record, summary="user@example.com")):
            with self.subTest(row=row), self.assertRaises(ValueError):
                live.validate_record(row)
        live.validate_record(dict(self.record, permission="P1", kind="UNVERIFIED_HYPOTHESIS"))

    def test_future_dates_disallowed_and_source_graph_required(self):
        for row in (
            dict(self.record, event_at="2026-11-03T12:00:00+00:00"),
            dict(self.record, sources=[]),
            dict(self.record, sources=[dict(self.record["sources"][0], role="DEPENDENT")]),
            dict(self.record, sources=[dict(self.record["sources"][0], url="https://structurevidence.org/ops/private.json")]),
            dict(self.record, sources=[dict(self.record["sources"][0], url="https://www.nasdaq.com/23-5-trading?token=test")]),
        ):
            with self.subTest(row=row), self.assertRaises(ValueError):
                live.validate_record(row)

    def test_owner_approval_bound_to_permission_and_exact_bytes(self):
        for row, approval in (
            (self.record, dict(self.approval, reviewer="someone-else")),
            (dict(self.record, summary="Substituted summary"), self.approval),
            (self.record, dict(self.approval, permission="P1")),
        ):
            with self.assertRaises(ValueError):
                live.verify_review(row, approval)

    def test_stage_is_idempotent_rejects_conflicting_identity_and_tampering(self):
        target = self.stage()
        self.assertEqual(self.stage(), target)
        trusted = live.digest((target / "manifest.json").read_bytes())
        manifest = live.verify_stage(target, trusted)
        self.assertEqual(manifest["state"], "STAGED_FOR_RELEASE_REVIEW")
        self.record["summary"] = "Different summary for the same identity."
        self.approval["content_sha256"] = live.digest(live.canonical(self.record))
        with self.assertRaisesRegex(ValueError, "identity already exists"):
            self.stage()
        (target / "research/daily/index.html").write_text("changed")
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            live.verify_stage(target, trusted)

    def test_corrections_bind_older_bytes(self):
        newer = dict(self.record, id="lr-fixture-correction", observed_at="2026-11-03T12:00:00+00:00",
                     supersedes={"record_id": self.record["id"], "sha256": live.digest(live.canonical(self.record))})
        live.verify_predecessor(newer, {self.record["id"]: self.record})
        with self.assertRaises(ValueError):
            live.verify_predecessor(newer, {self.record["id"]: dict(self.record, title="different")})

    def test_release_success_needs_native_metadata_tree_and_live_body(self):
        target = self.stage()
        manifest_sha = live.digest((target / "manifest.json").read_bytes())
        manifest = live.verify_stage(target, manifest_sha)
        sha = "a" * 40
        path = f"{live.GITHUB}/deployments/123"
        values = {
            path: live.canonical({"id": 123, "sha": sha, "ref": "main", "environment": "github-pages",
                                  "created_at": "2026-11-03T12:00:00+00:00"}),
            f"{path}/statuses": live.canonical([{"id": 456, "state": "success", "environment_url": live.PUBLIC_ROOT,
                                                "created_at": "2026-11-03T12:03:00+00:00"}]),
        }
        tree = []
        for rel in manifest["files"]:
            data = (target / rel).read_bytes()
            blob = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
            tree += [{"path": name, "sha": blob, "type": "blob"} for name in (rel, f"docs/{rel}")]
            url = "/" + (rel.removesuffix("index.html") if rel.endswith("/index.html") else rel)
            values[live.PUBLIC_ROOT + url] = data
        values[f"{live.GITHUB}/git/trees/{sha}?recursive=1"] = live.canonical({"truncated": False, "tree": tree})
        receipt = live.verify_live(target, manifest_sha, 123, sha, values.__getitem__)
        self.assertEqual(receipt["website_publication"], "PUBLISHED_VERIFIED")
        self.assertEqual(receipt["report_delivery"], "UNVERIFIED")
        values[live.PUBLIC_ROOT + "/research/daily/"] = b"HTTP 200 but old page"
        with self.assertRaisesRegex(ValueError, "different production body"):
            live.verify_live(target, manifest_sha, 123, sha, values.__getitem__)

    def test_handoff_is_deduped_and_excludes_private_receipt_fields(self):
        run = self.root / "run.json"
        ledger = self.root / "ledger.jsonl"
        outcome = dict(unified.new_run("2026-11-01", "fixture"), ended_at="2026-11-01T20:00:00Z",
                       reviews=[{"private_summary": "fixture"}])
        outcome["pipeline"]["cases"] = "PARTIAL"
        run.write_bytes(live.canonical(outcome))
        ledger.write_text(json.dumps({"run_id": outcome["run_id"], "event_id": unified.sha256_text(unified.canonical_json(outcome))}) + "\n")
        out = self.root / "shared/receipt.json"
        self.assertEqual(live.export_handoff(run, ledger, out), live.export_handoff(run, ledger, out))
        exported = json.loads(out.read_text())
        self.assertEqual(set(exported), set(live.HANDOFF_FIELDS))
        self.assertEqual(exported["report_delivery"], "UNVERIFIED")
        self.assertEqual(exported["website_publication"], "UNVERIFIED")
        self.assertEqual(live.verify_handoff(out, live.digest(out.read_bytes())), exported)
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            live.verify_handoff(out, "b" * 64)
        run.write_bytes(live.canonical(dict(outcome, ended_at="2026-11-01T20:10:00Z")))
        with self.assertRaisesRegex(ValueError, "matching ledger"):
            live.export_handoff(run, ledger, out)

    def test_archive_adapter_uses_existing_capture_without_mutating_record(self):
        path = live.ROOT / "cases/800vdc/events/envision-galaxy-800vdc-2026/index.json"
        original = path.read_bytes()
        record = json.loads(original)
        adapted = unified.adapt_archived_envision_event(record, live.ROOT)
        unified.validate_event_record(adapted)
        self.assertNotIn("snapshot_file", record)
        self.assertEqual(path.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
