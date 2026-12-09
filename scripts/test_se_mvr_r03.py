"""R03 numbers use scoped observations; unknowns cannot fabricate trends."""
from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
from se_mvr import ASSETS, display_mapping, loaded_graph, registered_metrics, registry, with_capture_rows
from se_mvr_r03_prices import read_references
from se_mvr_r03_visual import measurements, scenario_audit, threshold_distance
from se_mvr_visual import evidence_by_id, outcome_state, projection


class EnrichmentTests(unittest.TestCase):
    def test_graph_preserves_snapshot_identity_and_resolves_display_bindings(self):
        graph = loaded_graph()
        by_id = evidence_by_id(graph)
        frozen = registry("EVIDENCE_GRAPH")
        self.assertEqual(graph["snapshots"][:len(frozen["snapshots"])],frozen["snapshots"])
        for ident,row in evidence_by_id(frozen).items():
            self.assertEqual(by_id[ident],row)
        for asset,count in (("HYPE",5),("SKY",6),("SYRUP",5)):
            view = projection(asset,registered_metrics(),graph)
            self.assertEqual(len(view["real_replay"]),3)
            recent = next(shot for shot in view["captures"] if shot["id"]==view["default"])
            self.assertEqual(sum(group["reading"]["value"]!="UNKNOWN" for group in recent["groups"].values()),count)
            for shot in view["captures"]:
                for slot,group in shot["groups"].items():
                    self.assertTrue(all(by_id[ident]["metric_id"]==slot for ident in group["ids"]))
                    if not shot["captured_at"]:
                        self.assertEqual(group["reading"]["value"],"UNKNOWN")

    def test_change_needs_advancing_effective_time_and_matching_scope(self):
        def sample(ident,at,value,prior,scope="SKY-ETH"):
            return dict(id=ident,asset="SKY",metric_id="SKY-M04",measure="ethereum_total_supply",
                        unit="SKY",definition="Same",limitations="Unit-test fixture",scope_id=scope,normalized_value=value,original_value=value,
                        effective_at=at,first_acquired_at="2026-12-09T09:00:00+00:00",status="VERIFIED_CHAIN_READ",
                        previous_comparable=prior,supersedes=None,revision_history=[])
        before=sample("a","2026-12-08T03:00:00+00:00","100",None)
        latest=sample("b","2026-12-09T03:00:00+00:00","90","a")
        def value(row):
            return measurements("SKY-M04",["b"],{"a":before,"b":row},display_mapping())["change"]
        self.assertEqual(value(latest),"-10 SKY")
        self.assertEqual(value({**latest,"scope_id":"different"}),"UNKNOWN")
        self.assertEqual(value({**latest,"effective_at":before["effective_at"]}),"UNKNOWN")
        self.assertEqual(value({**latest,"effective_at":"UNKNOWN"}),"UNKNOWN")
        same_time={**before,"id":"c"}
        self.assertEqual(with_capture_rows([before],[same_time]),[])
        with self.assertRaisesRegex(ValueError,"conflicting immutable"):
            with_capture_rows([before],[same_time | {"normalized_value":"120"}])

    def test_signed_distance_and_provisional_conditions(self):
        rules=registry("THRESHOLD_REGISTER")
        actual=list(evidence_by_id(loaded_graph()).values())
        self.assertTrue(all(threshold_distance(rule,actual)["signed_distance"]=="NOT_COMPUTABLE" for rule in rules))
        rule=rules[0]
        def row(day,value):
            return {"metric_id":rule["metric_id"],"measure":rule["measure"],"asset":"HYPE","scope_id":"same",
                    "unit":"addresses","definition":"fixed","effective_at":f"2026-11-{day:02}T00:00:00+00:00",
                    "first_acquired_at":f"2026-11-{day:02}T01:00:00+00:00","normalized_value":str(value),
                    "threshold_eligible":True}
        a,b=row(1,1000),row(8,1030)
        self.assertEqual(threshold_distance(rule,[a,b])["signed_distance"],"-2.00 percentage points")
        self.assertEqual(threshold_distance(rule,[a,row(9,1030)])["signed_distance"],"NOT_COMPUTABLE")
        hit=rules[2]
        daily=[row(day,2600000) | {"asset":"SKY","scope_id":"sky","unit":"SKY","metric_id":hit["metric_id"],
               "measure":hit["measure"],"flow_type":"EXECUTED_BUYBACK","spend_reconciled":True,"usd_spent":"1"}
               for day in (1,2,4)]
        self.assertEqual(threshold_distance(hit,daily)["signed_distance"],"NOT_COMPUTABLE")
        self.assertEqual(len(threshold_distance(hit,daily)["qualified_utc_dates"]),3)

    def test_price_status_has_useful_receipts_and_no_prices(self):
        rows=read_references()
        self.assertEqual(len(rows),12)
        self.assertEqual({row["date_utc"] for row in rows},{"2026-12-09"})
        self.assertEqual({row["asset"] for row in rows},{*ASSETS,"BTC"})
        self.assertTrue(all("price" not in row and row["sha256"] and row["status"]=="VERIFIED_RECEIPT" for row in rows))
        self.assertEqual(outcome_state(None,None,datetime.now(timezone.utc),24),"UNREGISTERED")
        for asset in ASSETS:
            audit=scenario_audit(asset,registry("RISK_REGISTER"))
            self.assertEqual(len(audit["risks"]),5)
            self.assertEqual(sum(s["total_loss"] for s in audit["scenarios"]),1)
            self.assertTrue(all(s["probability"]=="PROBABILITY_NOT_ESTIMATED" for s in audit["scenarios"]))


if __name__=="__main__":
    unittest.main()
