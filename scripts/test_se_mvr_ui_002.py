"""Independent binding and visual data contract tests; the demo lives in tests only."""
from copy import deepcopy
from pathlib import Path
from datetime import datetime, timezone
import re
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
from build_se_mvr import site
from se_mvr import registry
from se_mvr_visual import group_state, outcome_state, projection, retrospective, timeline

class VisualBindingTests(unittest.TestCase):
    def setUp(self):
        self.graph=registry("EVIDENCE_GRAPH")
        self.metrics=registry("METRIC_REGISTRY")
        self.rules=registry("THRESHOLD_REGISTER")

    def test_exact_coverage_and_slots_from_registry(self):
        cases={
            "HYPE":({"HYPE-M01","HYPE-M05"},set()),
            "SKY":({"SKY-M01","SKY-M04"},{"SKY-M05"}),
            "SYRUP":({"SYRUP-M01","SYRUP-M02","SYRUP-M03","SYRUP-M04"},set()),
        }
        raw={node["id"]:node for node in self.graph["nodes"]}
        for asset,(partial,stale) in cases.items():
            model=projection(asset,self.metrics,self.graph)
            self.assertEqual(model["slots"],[f"{asset}-M{x:02d}" for x in range(1,7)])
            shot=next(row for row in model["captures"] if row["id"]==model["default"])
            self.assertEqual({k for k,v in shot["groups"].items() if v["state"]=="PARTIALLY_VERIFIED"},partial)
            self.assertEqual({k for k,v in shot["groups"].items() if v["state"]=="STALE"},stale)
            for key,g in shot["groups"].items():
                self.assertTrue(all(raw[x]["asset"]==asset and raw[x]["record"]["metric_id"]==key for x in g["ids"]))
            self.assertEqual(len(model["real_replay"]),1)
            self.assertTrue(all(all(v["state"]=="UNKNOWN" for v in s["groups"].values())
                                for s in model["captures"] if s["id"] not in model["real_replay"]))

    def test_full_group_state_requires_explicit_complete_qualification(self):
        row={"id":"TEST","status":"VERIFIED_CHAIN_READ"}
        self.assertEqual(group_state([row],["QUALIFIES"],set()),"PARTIALLY_VERIFIED")
        self.assertEqual(group_state([row|{"status":"VERIFIED","group_qualification":"COMPLETE"}],["SUPPORTS"],set()),"VERIFIED")
        self.assertEqual(group_state([row],["QUALIFIES","CONTRADICTS"],set()),"CONTRADICTING")
        self.assertEqual(group_state([row],["QUALIFIES"],{"TEST"}),"SUPERSEDED")
        self.assertEqual(group_state([row|{"status":"STALE_HISTORICAL_REFERENCE"}],[],set()),"STALE")
        self.assertEqual(group_state([],[],set()),"UNKNOWN")

    def test_explicit_contradiction_binding(self):
        altered=deepcopy(self.graph)
        model=projection("HYPE",self.metrics,altered)
        default=next(row for row in model["captures"] if row["id"]==model["default"])
        ident=default["groups"]["HYPE-M01"]["ids"][0]
        altered["edges"].append({"from":ident,"to":"HYPE-CLAIM","type":"CONTRADICTS"})
        changed=projection("HYPE",self.metrics,altered)
        view=next(row for row in changed["captures"] if row["id"]==model["default"])
        self.assertEqual(view["groups"]["HYPE-M01"]["state"],"CONTRADICTING")
        self.assertEqual(view["groups"]["HYPE-M05"]["state"],"PARTIALLY_VERIFIED")

    def test_timeline_fixture_statuses_and_negative_verified_outcome(self):
        base=projection("HYPE",self.metrics,self.graph)
        observation={"event_id":"DEMO-EVENT", "asset":"HYPE","threshold_id":"HYPE-T01",
                     "event_at":"2026-12-07T03:00:00+00:00","snapshot_id":"DEMO-01",
                     "threshold_status":"DEMONSTRATION ONLY"}
        mature={"event_id":"DEMO-EVENT","hours":24,"status":"VERIFIED_ENDPOINTS","return":"-0.02","claim_relation":"CONTRADICTS"}
        self.assertEqual(outcome_state(observation,mature,datetime(2026,12,8,tzinfo=timezone.utc),24),"PENDING")
        markup=timeline(base,self.rules,[observation],[mature])
        self.assertIn('data-outcome-status="VERIFIED"',markup)
        self.assertIn("Negative asset return -0.02",markup)
        self.assertIn("Contradicts the registered expectation",markup)
        self.assertIn('data-outcome-status="PENDING"',markup)
        missing = observation | {"event_at":"2026-12-01T03:00:00+00:00"}
        self.assertIn('data-outcome-status="UNKNOWN"',timeline(base,self.rules,[missing],[]))
        self.assertIn('data-outcome-status="UNREGISTERED"',markup)
        self.assertIn('data-marker="outcome"',markup)
        self.assertNotIn('data-marker="event"',timeline(base,self.rules,[],[]))

    def test_retrospective_rows_are_excluded_from_actual_playback(self):
        self.assertIn("after the historical cutoff",retrospective("SKY"))
        self.assertIn("SHA-256",retrospective("SYRUP"))
        self.assertIn("No compatible reconstruction",retrospective("HYPE"))
        markup=site()["research/market-value-reconstruction/index.html"].decode()
        self.assertEqual(len(re.findall('data-graph=',markup)),3)
        self.assertNotIn("DEMONSTRATION ONLY",markup)

if __name__=="__main__":
    unittest.main()
