#!/usr/bin/env python3
"""Acceptance checks for dated case assessments and the generated projections."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest

import case_review_projection as review
from export_case_review_status import ROOT, export


class AssessmentProjectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.now = datetime.fromisoformat('2027-01-10T15:00:00+00:00')
        self.case = {'case_id': 'CML-PDRE-001', 'canonical_path': '/cases/800vdc/', 'title': '800V',
                     'current_public_state': 'FROZEN', 'evidence_state_as_of': '2026-09-20',
                     'monitoring': {'cadence': 'DAILY', 'enabled': True}}
        baseline = review.load(ROOT, 'cases/review-status.json')
        self.example = review.load(ROOT, baseline['cases'][0]['latest_bounded_assessment']['receipt_url'].lstrip('/'))

    def store(self, suffix, day_offset=0, complete=False):
        row = deepcopy(self.example)
        end = self.now - timedelta(days=day_offset, minutes=1)
        start = end - timedelta(minutes=10)
        row.update(case_id='CML-PDRE-001', case_slug='800vdc', review_id='SE-REVIEW-TEST-' + suffix,
                   started_at=start.isoformat(), completed_at=end.isoformat(), prior_records=[],
                   result='BOUNDED_REVIEW_COMPLETE' if complete else 'REVIEW_INCOMPLETE', review_complete=complete)
        for source in row['sources']:
            source['retrieved_at'] = (start + timedelta(minutes=1)).isoformat()
        rel = review.receipt_path(row)
        for base in (self.root, self.root / 'docs'):
            path = base / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(row), encoding='utf-8')
        return row

    def project(self):
        case = deepcopy(self.case)
        review.project(self.root, [case], now=self.now, period_as_of=self.now)
        return case

    def test_later_incomplete_is_visible_and_retains_earlier_complete_review(self):
        new = self.store('NEW')
        old = self.store('OLD', 3, complete=True)
        case = self.project()
        self.assertEqual(case['latest_recorded_review']['review_id'], new['review_id'])
        self.assertEqual(case['latest_bounded_assessment']['review_id'], new['review_id'])
        self.assertEqual(case['latest_complete_review']['review_id'], old['review_id'])
        self.assertEqual(case['current_review_period']['status'], 'REVIEW_INCOMPLETE')
        self.assertEqual(case['current_public_state'], 'FROZEN')
        self.assertEqual(case['evidence_state_as_of'], '2026-09-20')
        self.assertIsNone(case['last_canonical_state_change'])

    def test_overdue_and_missing_are_detected_without_timestamps_filled_in(self):
        before = self.project()
        self.assertIsNone(before['latest_recorded_review'])
        self.assertIsNone(before['latest_bounded_assessment'])
        self.assertIsNone(before['current_review_period']['assessed_date'])
        self.assertTrue(review.audit_freshness([before], as_of=self.now))
        self.store('OLD', 1, complete=True)
        stale = self.project()
        self.assertEqual(stale['current_review_period']['status'], 'OVERDUE')
        self.assertTrue(review.audit_freshness([stale], as_of=self.now))
        self.store('NOW')
        self.assertEqual(review.audit_freshness([self.project()], as_of=self.now), [])

    def test_administration_cannot_supply_evidence_dates(self):
        self.case.update(publication_observation={'observed_at': self.now.isoformat()})
        row = self.project()
        self.assertIsNone(row['latest_recorded_review'])
        self.assertIsNone(row['latest_complete_review'])
        self.assertEqual(row['current_review_period']['status'], 'OVERDUE')

    def test_validates_projection_inventory_and_case_event_links(self):
        mirrors = export(check=True)
        cases = {case['case_id']: case for case in mirrors['cases']}
        self.assertEqual(len(cases), 7)
        external, = mirrors['external_provisional_studies']
        self.assertEqual(external['category'], 'EXTERNAL_PROVISIONAL')
        self.assertNotIn(external['case_id'], cases)
        self.assertEqual(cases['CML-PDRE-001']['latest_evidence_event']['event_reviewed_at'], '2026-11-10')
        self.assertEqual(cases['CML-PDRE-001']['last_canonical_state_change'], '2026-09-20')
        for row in [*cases.values(), external]:
            assessment = row['latest_bounded_assessment']
            self.assertIsNotNone(assessment)
            path = row['review_summary_url'].lstrip('/') + 'index.html'
            raw = (ROOT / path).read_bytes()
            self.assertEqual(raw, (ROOT / 'docs' / path).read_bytes())
            self.assertIn(assessment['receipt_url'].encode(), raw)
            if event := row.get('latest_evidence_event'):
                self.assertIn(event['url'].encode(), raw)
        for case_id in ('SE-IRK-LAB-001', 'SE-ONC-NSQNSCLC-CN-001'):
            self.assertIsNotNone(cases[case_id]['latest_evidence_event'])
        self.assertEqual(cases['SE-ONC-NSQNSCLC-CN-001']['management_status'], 'FOLDED')

    def test_duplicate_identity_and_invalid_provenance_are_rejected(self):
        result = self.store('ONE')
        relative = review.receipt_path(result)
        target = self.root / 'docs' / relative
        target.write_text('{}', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'mirror mismatch'):
            self.project()
        result['canonical_state_changed'] = True
        with self.assertRaisesRegex(ValueError, 'P2'):
            review.validate_review(result, now=self.now)


if __name__ == '__main__':
    unittest.main()
