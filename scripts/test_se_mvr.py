import copy
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
from se_mvr import (
    ASSETS, break_even, clock, comparable, comparable_chain, eligible_at, outcome, probability_sensitivity, registry,
    scenario_return, threshold, token_units, validate_evidence, verify_graph, verify_manifest, with_capture_rows,
)
from se_mvr_collect import append_file, sha
from build_se_mvr import site

T=datetime(2026,12,10,tzinfo=timezone.utc)
def iso(day):
    return (T+timedelta(days=day)).isoformat()

def series(rule, values, step=1, scope="SAME-LOAN-12"):
    return [{"asset":rule["id"].split("-")[0],"metric_id":rule["metric_id"],"measure":rule["measure"],"unit":"fraction",
             "scope_id":scope,"definition":"as registered","effective_at":iso(i*step),"first_acquired_at":iso(i*step),
             "normalized_value":value,"threshold_eligible":True,"terms_verified":True} for i,value in enumerate(values)]

class MvrEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.graph=registry("EVIDENCE_GRAPH")
        self.manifest=registry("SOURCE_MANIFEST")
        self.metrics=registry("METRIC_REGISTRY")
        self.nodes=[node["record"] for node in self.graph["nodes"] if node["type"]=="EVIDENCE"]
        self.rules={row["id"]:row for row in registry("THRESHOLD_REGISTER")}

    def test_exact_assets_native_and_ethereum_identity(self):
        identities=registry("DAILY_BASELINE")["verified_asset_identities"]
        self.assertEqual(tuple(sorted(identities)),ASSETS)
        self.assertTrue(identities["HYPE"]["native_gas"])
        self.assertIsNone(identities["HYPE"]["erc20_contract"])
        self.assertNotEqual(identities["SKY"]["address"],identities["SYRUP"]["address"])
        self.assertEqual(identities["SKY"]["block_hash"],identities["SYRUP"]["block_hash"])

    def test_measures_units_and_wrong_asset(self):
        for row in self.nodes:
            self.assertEqual(validate_evidence(row,self.metrics,self.manifest["sources"]),row)
        for change in ({"unit":"BTC"},{"asset":"BTC"},{"sha256":"0"*64},{"normalized_value":"NaN"},{"dependencies":["bad"]}):
            with self.assertRaises(ValueError):
                validate_evidence(self.nodes[0]|change,self.metrics,self.manifest["sources"])

    def test_chronology_and_no_leakage(self):
        row=self.nodes[0]
        for change in ({"effective_at":iso(5)},{"published_at":iso(5)},{"first_acquired_at":"UNKNOWN"},{"last_verified_at":iso(-9)}):
            with self.assertRaises(ValueError):
                validate_evidence(row|change,self.metrics,self.manifest["sources"])
        eligible=dict(kind="PROSPECTIVE",effective_at=iso(-1),first_acquired_at=iso(-1),published_at="UNKNOWN")
        self.assertTrue(eligible_at(eligible,T))
        self.assertFalse(eligible_at(eligible|{"first_acquired_at":iso(1)},T))
        self.assertFalse(eligible_at(eligible|{"effective_at":"UNKNOWN"},T))
        self.assertFalse(any(eligible_at(row,T) for row in self.nodes))

    def test_duplicate_and_revision_history(self):
        row=self.nodes[0]
        with self.assertRaises(ValueError):
            comparable_chain([row,row])
        child=row|{"id":"new","previous_comparable":row["id"],"supersedes":row["id"],"revision_history":[row["id"]]}
        self.assertEqual(len(comparable_chain([row,child])),2)
        with self.assertRaises(ValueError):
            comparable_chain([row,child|{"scope_id":"other"}])

    def test_append_only_and_actual_bytes(self):
        with TemporaryDirectory() as td:
            d=Path(td)
            original=b"preserved response"
            append_file(d/"source.body",original)
            append_file(d/"source.body",original)
            with self.assertRaises(ValueError):
                append_file(d/"source.body",b"mutated")
            (d/"acquisition.json").write_text(json.dumps({"sources":{"source":{"raw_file":"source.body","source_id":"source",
                 "raw_response_sha256":sha(original),"byte_count":len(original)}}}))
            self.assertIn("sources",verify_manifest(d))
            (d/"source.body").write_bytes(b"tampered")
            with self.assertRaises(ValueError):
                verify_manifest(d)

    def test_graph_missing_and_stale(self):
        verify_graph(self.graph)
        self.assertIsNotNone(next(row for row in self.nodes if row["status"]=="STALE_HISTORICAL_REFERENCE"))
        self.assertTrue(all(not snap["evidence_ids"] for snap in self.graph["snapshots"][:-1]))
        self.assertTrue(all(snap["status"]=="HISTORICAL_SNAPSHOT_UNVERIFIED" for snap in self.graph["snapshots"][:-1]))
        bad=copy.deepcopy(self.graph)
        bad["edges"][0]["to"]="bad"
        with self.assertRaises(ValueError):
            verify_graph(bad)

    def test_supply_reconciliation_and_distinct_definitions(self):
        from decimal import Decimal
        self.assertEqual(str(token_units(hex(12345678901234567890123456789))),"12345678901.234567890123456789")
        values={x["measure"]:Decimal(x["normalized_value"]) for x in self.nodes if x["metric_id"]=="SKY-M01"}
        self.assertEqual(values["combined_issuer_supply"],values["dai_supply"]+values["usds_supply"])
        row=self.nodes[0]
        self.assertTrue(comparable(row,row))
        self.assertFalse(comparable(row,row|{"definition":"new mapping"}))
        self.assertFalse(comparable(row,row|{"scope_id":"bridge replica"}))

    def test_matched_loan_and_independent_event(self):
        r=self.rules["SYRUP-T01"]
        rows=series(r,["1.49","1.50"])
        finding=threshold(r,rows)
        self.assertEqual(finding["status"],"CANDIDATE_CROSSING")
        self.assertEqual(finding["first_observed_crossing"],iso(1))
        self.assertEqual(threshold(r,[rows[0],rows[1]|{"scope_id":"different loan"}])["status"],"MISSING_COMPARABLE_EVIDENCE")
        self.assertEqual(threshold(r,[rows[0],rows[1]|{"terms_verified":False}])["status"],"MISSING_COMPARABLE_EVIDENCE")
        self.assertEqual(threshold(self.rules["SYRUP-T02"],[])["status"],"MISSING_COMPARABLE_EVIDENCE")

    def test_buyback_not_burn_or_allocation(self):
        r=self.rules["SKY-T01"]
        rows=[row|{"flow_type":"EXECUTED_BUYBACK","usd_spent":"60000","spend_reconciled":True} for row in
              series(r,["2000000","2500000","2500000","2600000"])]
        self.assertEqual(threshold(r,rows)["status"],"CANDIDATE_CROSSING")
        for change in ({"flow_type":"BURN"},{"flow_type":"ALLOCATION"},{"usd_spent":"0"},{"spend_reconciled":False}):
            self.assertEqual(threshold(r,rows[:-1]+[rows[-1]|change])["status"],"MISSING_COMPARABLE_EVIDENCE")

    def test_change_requires_previous_window(self):
        r=self.rules["HYPE-T02"]
        rows=series(r,["100","101","123"],step=7)
        self.assertEqual(threshold(r,rows)["status"],"CANDIDATE_CROSSING")
        self.assertEqual(threshold(r,rows)["first_observed_crossing"],iso(14))
        self.assertEqual(threshold(r,rows[1:])["status"],"MISSING_COMPARABLE_EVIDENCE")
        self.assertEqual(threshold(r,series(r,["100","101","123"],step=6))["status"],"MISSING_COMPARABLE_EVIDENCE")

    def test_outcome_waiting_missing_overlap_and_endpoint_only(self):
        entry={"asset":"HYPE","venue":"source-1","quote":"USD","event_at":iso(0)}
        end=[entry|{"price":p,"effective_at":iso(i),"first_acquired_at":iso(i)} for i,p in enumerate(("100","110","99"))]
        self.assertEqual(outcome(entry,end,T,24)["status"],"PENDING")
        self.assertEqual(outcome(entry,end[:1],clock(iso(1)),24)["status"],"UNKNOWN")
        matured=outcome(entry,end,clock(iso(1)),24)
        self.assertEqual(matured["return"],"0.1")
        self.assertIsNone(matured["mfe"])
        self.assertIsNone(matured["btc_relative_return"])
        self.assertEqual(outcome(entry|{"event_at":iso(1)},end,clock(iso(2)),24)["return"],"-0.1")

    def test_manual_extension_deduplicates_rereads(self):
        earliest=self.nodes[0]
        later=earliest|{"id":earliest["id"]+"-later"}
        result=with_capture_rows([earliest],[earliest,later])
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]["previous_comparable"],earliest["id"])

    def test_conditional_math_no_calibrated_probabilities(self):
        self.assertEqual(scenario_return("0","2"),-1)
        self.assertEqual(scenario_return("3","2"),.5)
        self.assertEqual(break_even("0.24","0.16","0.04"),.5)
        sensitivities=probability_sensitivity("0.24","0.16","0.04",["0","0.5","1"])
        self.assertTrue(all(not row["estimated_probability"] for row in sensitivities))
        self.assertEqual([row["conditional_expression_value"] for row in sensitivities],["-0.20","0.000","0.20"])
        for args in (("0","0.5","0"),("0.2","1.1","0"),("0.2","0.1","0.2")):
            with self.assertRaises(ValueError):
                break_even(*args)
        self.assertTrue(all(row["probability"]=="PROBABILITY_NOT_ESTIMATED"
                            for asset in ASSETS for row in registry("VALUATION_SCENARIOS")[asset]))
        self.assertEqual(registry("VALIDATION_PROTOCOL")["model_status"],"NOT_CALIBRATED")
        self.assertEqual(len(site()),9)

if __name__=="__main__":
    unittest.main()
