#!/usr/bin/env python3
"""Render evidence cutoffs and actual review status without advancing either clock.

This projection does not perform a review. All timestamps and results must come
from recorded artifacts; generating the page never makes a case freshly checked.
"""
from __future__ import annotations

import argparse
from datetime import timezone
import html
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    from scripts import case_review_projection as assessments
except ModuleNotFoundError:
    import case_review_projection as assessments

ROOT = Path(__file__).resolve().parents[1]
CASE_IDS = {'CML-PDRE-001', 'SE-BESS-SODIUM-001', 'SE-ONC-NSQNSCLC-CN-001', 'SE-IRK-LAB-001'}
COUNT_FIELDS = ('new_qualifying_evidence_count', 'new_counter_evidence_count')


def load(root: Path, relative: str):
    return json.loads((root / relative).read_text(encoding='utf-8'))


def build(root: Path, *, now=None, period_as_of=None) -> dict:
    registry = load(root, 'data/case-watch/case-registry.json')
    status = load(root, 'data/case-watch/monitoring-status.json')
    inputs = {row['case_id']: row for row in status['cases']}
    assert set(inputs) == {row['case_id'] for row in registry['cases']} == CASE_IDS
    rows = []
    for registered in registry['cases']:
        cid = registered['case_id']
        rel = registered['public_slug'].strip('/')
        path = root / rel / 'index.json'
        if path.is_file():
            record = load(root, rel + '/index.json')
            cutoff = record['as_of']
            material = record['last_material_change']
            state = record['current_state']
            title = record['title']
            question = record['question']
            state_file = record.get('current_snapshot')
            state_file = rel + '/' + state_file if state_file else None
        else:
            record = load(root, registered['audit']['state_file'])
            cutoff = record['knowledge_cutoff']
            material = cutoff[:10]
            state = record['publication_state']
            title = 'Non-squamous NSCLC in China'
            question = 'What published evidence and aggregate data gaps are decision-relevant across distinct clinical contexts?'
            state_file = registered['audit']['state_file']

        settings = inputs[cid]
        latest_public_event = None
        event_index_path = root / rel / 'events/index.json'
        if event_index_path.is_file():
            event_index = load(root, rel + '/events/index.json')
            visible_events = []
            for event in event_index.get('events', []):
                event_record = load(root, event['record_path'])
                if event_record.get('case_index_visible') is True:
                    visible_events.append((event, event_record))
            if visible_events:
                latest, event_record = max(
                    visible_events,
                    key=lambda item: item[0].get('retrieved_at') or item[0].get('published_at') or item[0].get('event_at') or '',
                )
                latest_public_event = {
                    'event_id': latest['event_id'],
                    'subject': event_record.get('subject', latest['event_id']),
                    'url': latest['url'],
                    'claim_status': event_record.get('claim_status'),
                    'state_changed': latest['state_changed'],
                    'retrieved_at': latest.get('retrieved_at'),
                }
        reviewed_at = None
        review_result = None
        review_id = None
        counts = {field: None for field in COUNT_FIELDS}
        review_file = settings.get('latest_review_file')
        if review_file:
            review = load(root, review_file)
            review_id = review['review_id']
            reviewed_at = review['reviewed_at']
            review_result = review['result']
            assert reviewed_at and review_id
            assert review_result in {'NO_STATE_CHANGE', 'REVIEW_INCOMPLETE', 'HUMAN_GATE_REQUIRED'}
            for field in COUNT_FIELDS:
                counts[field] = review.get(field)
                assert counts[field] is None or (isinstance(counts[field], int) and counts[field] >= 0)
            if review_result == 'NO_STATE_CHANGE':
                assert review.get('review_complete') is True
                assert 'search_boundary' in review and review.get('sources_checked')
                assert counts['new_qualifying_evidence_count'] is not None
                assert counts['new_counter_evidence_count'] is not None

        period = settings['period']
        assert period['status'] in {'NOT_YET_REVIEWED', 'NO_STATE_CHANGE', 'REVIEW_INCOMPLETE', 'HUMAN_GATE_REQUIRED'}
        if period['status'] == 'NOT_YET_REVIEWED':
            # An older review may exist, but it cannot masquerade as this period.
            assert settings.get('period_review_id') is None
        else:
            assert review_id is not None
            assert settings['period_review_id'] == review_id
            assert period['status'] == review_result
            reviewed_date = datetime.fromisoformat(reviewed_at.replace('Z', '+00:00')).astimezone(ZoneInfo('Asia/Hong_Kong')).date().isoformat()
            assert period['start'] <= reviewed_date <= period['end'], 'An older review cannot stand in for this period'

        rows.append({'case_id': cid, 'title': title, 'canonical_path': registered['public_slug'],
                     'question': question, 'current_public_state': state,
                     'evidence_state_as_of': cutoff, 'last_material_change': material,
                     'featured': registered['featured'], 'management_status': registered['management_status'],
                     'last_reviewed_at': reviewed_at, 'review_result': review_result,
                     'latest_review_id': review_id, 'latest_review_file': review_file,
                     'latest_public_event': latest_public_event,
                     'period': period, 'period_review_id': settings.get('period_review_id'),
                     'monitoring': settings['monitoring'], **counts})
    iren_tracker = root / 'cases/iren-ai-cloud-transition/tracker-v0.1.json'
    if iren_tracker.is_file():
        tracker = load(root, 'cases/iren-ai-cloud-transition/tracker-v0.1.json')
        if tracker.get('publication_status') == 'PUBLICATION_AUTHORIZED_FOR_EXACT_SHA':
            approval_path = 'cases/iren-ai-cloud-transition/' + tracker['approval_record']
            approval = load(root, approval_path)
            assert approval['publication_authorized'] is True
            rows.append({
                'case_id': tracker['case_id'],
                'title': tracker['title'],
                'canonical_path': '/cases/iren-ai-cloud-transition/',
                'question': ('Which milestones are supported by dated issuer disclosures, and where do contract value, '
                             'delivery, acceptance, ARR, recognized revenue, cash collection, and returns remain distinct?'),
                'current_public_state': 'SUPPORTED_AS_ATTRIBUTED_WITH_OPEN_BOUNDARIES',
                'evidence_state_as_of': tracker['evidence_cutoff'],
                'last_material_change': tracker['evidence_cutoff'],
                'featured': True,
                'management_status': 'ACTIVE',
                'last_reviewed_at': approval['authorized_at_utc'],
                'review_result': approval['decision'],
                'latest_review_id': approval['approval_id'],
                'latest_review_file': approval_path,
                'period': {
                    'id': '2026-10-28',
                    'start': '2026-10-28',
                    'end': '2026-10-28',
                    'status': 'PUBLICATION_AUTHORIZED',
                    'scope': 'Owner-authorized publication of the exact reviewed candidate; separate reviewer identities are not claimed.'
                },
                'period_review_id': approval['approval_id'],
                'monitoring': {'cadence': 'EVENT_DRIVEN', 'enabled': True},
                'new_qualifying_evidence_count': 0,
                'new_counter_evidence_count': 0,
            })
    binance_index = root / 'cases/binance-security-2026/index.json'
    if binance_index.is_file():
        record = load(root, 'cases/binance-security-2026/index.json')
        approval_path = 'cases/binance-security-2026/' + record['publication_approval']
        approval = load(root, approval_path)
        assert approval['publication_authorized'] is True
        assert record['publication_status'] == 'PUBLICATION_AUTHORIZED_WITH_OPEN_CLAIMS'
        rows.append({
            'case_id': record['case_id'],
            'title': record['title'],
            'canonical_path': '/cases/binance-security-2026/',
            'question': record['question'],
            'current_public_state': record['current_state'],
            'evidence_state_as_of': record['evidence_cutoff_utc'],
            'last_material_change': record['last_material_change_utc'],
            'featured': True,
            'management_status': 'ACTIVE',
            'last_reviewed_at': approval['recorded_at_utc'],
            'review_result': approval['decision'],
            'latest_review_id': approval['approval_id'],
            'latest_review_file': approval_path,
            'period': {
                'id': '2026-10-30',
                'start': '2026-10-30',
                'end': '2026-10-30',
                'status': 'CONDITIONAL_PUBLICATION_APPROVED',
                'scope': 'Time-bounded public record; four bounded supports and six unresolved claims remain visible.'
            },
            'period_review_id': approval['approval_id'],
            'monitoring': {'cadence': 'EVENT_DRIVEN', 'enabled': True},
            'new_qualifying_evidence_count': 0,
            'new_counter_evidence_count': 0,
        })
    aico_index = root / 'cases/anthropic-compute-obligations/index.json'
    if aico_index.is_file():
        record = load(root, 'cases/anthropic-compute-obligations/index.json')
        assert record['case_id'] == 'SE-AI-COMPUTE-OBLIGATIONS-001'
        assert record['claim_role_counts'] == {
            'ISSUER_DISCLOSURE': 9,
            'REJECTED_OR_UNSUPPORTED_INFERENCE': 5,
            'SE_DERIVED_CALCULATION': 1,
        }
        assert record['prospectus_dated_at'] == '2026-11-18'
        assert record['sec_filed_at'] == '2026-11-19'
        pending_path = root / 'cases/anthropic-compute-obligations/publication-current-state-v0.3.json'
        activation_path = root / 'cases/anthropic-compute-obligations/publication-current-state-v0.2.json'
        if pending_path.is_file():
            activation = load(root, 'cases/anthropic-compute-obligations/publication-current-state-v0.3.json')
            assert activation['case_id'] == record['case_id']
            assert activation['status'] == 'DEPLOYED_PENDING_LIVE_VERIFICATION'
            assert activation['publication_event_at'] is None
            assert activation['date_published'] is None
            assert activation['external_promotion_authorized'] is False
            assert activation['activation_overlay_deployment'] is None
            assert activation['final_live_verification'] is None
            assert activation['historical_prepublication_rows_rewritten'] is False
            assert activation['source_sha256'] == '0c3a6faad0e1bddc30b108054ec318a0ed5ea509b0ff1d6c8f16a8bdf234424b'
            assert record['deployment_state'] == 'DEPLOYED_PENDING_LIVE_VERIFICATION'
            assert record['structevidence_publication_date'] is None
            initial = activation['initial_pages_deployment']
            reviewed_at = initial['live_verified_at']
            review_result = 'TWO_PHASE_RELEASE_DEPLOYED_FINAL_VERIFICATION_PENDING'
            review_id = initial['github']['deployment_id']
            review_file = 'cases/anthropic-compute-obligations/initial-pages-deployment-receipt-v0.3.json'
            period = {
                'id': 'VERIFIABLE_TWO_PHASE_ACTIVATION',
                'start': initial['owner_authorization']['authorized_at'][:10],
                'end': initial['live_verified_at'][:10],
                'status': 'DEPLOYED_PENDING_LIVE_VERIFICATION',
                'scope': 'Initial deployment observed; activation overlay and final live verification remain required.',
            }
            period_review_id = review_id
        elif activation_path.is_file():
            activation = load(root, 'cases/anthropic-compute-obligations/publication-current-state-v0.2.json')
            assert activation['case_id'] == record['case_id']
            assert activation['status'] == 'PUBLISHED_AND_LIVE_VERIFIED'
            assert activation['historical_prepublication_rows_rewritten'] is False
            assert activation['source_sha256'] == '0c3a6faad0e1bddc30b108054ec318a0ed5ea509b0ff1d6c8f16a8bdf234424b'
            assert record['deployment_state'] == 'APPLIED_AND_LIVE_VERIFIED'
            assert record['publication_authorized'] is True
            assert record['structevidence_publication_date'] == activation['publication_event_at'][:10]
            reviewed_at = activation['live_verified_at']
            review_result = 'PUBLICATION_ACTIVATION_APPROVED'
            review_id = activation['event_id']
            review_file = 'cases/anthropic-compute-obligations/publication-receipt-v0.2.json'
            period = {
                'id': 'OWNER_REVIEW_OF_ATOMIC_PUBLICATION_ACTIVATION',
                'start': activation['publication_event_at'][:10],
                'end': activation['live_verified_at'][:10],
                'status': review_result,
                'scope': 'Exact commit deployment and canonical live URL verified; evidence conclusions unchanged.',
            }
            period_review_id = review_id
        else:
            assert record['structevidence_publication_date'] is None
            reviewed_at = None
            review_result = None
            review_id = None
            review_file = None
            period = {
                'id': 'OWNER_REVIEW_OF_EXACT_MINIMAL_PR_DIFF',
                'start': '2026-11-22',
                'end': '2026-11-22',
                'status': 'NOT_YET_REVIEWED',
                'scope': 'Exact minimal public-release integration diff; publication remains unauthorized.',
            }
            period_review_id = None
        rows.append({
            'case_id': record['case_id'],
            'title': 'Anthropic compute obligations',
            'canonical_path': '/cases/anthropic-compute-obligations/',
            'question': ('What do Anthropic\'s issuer-authored, unaudited SEC disclosures establish about compute '
                         'commitments, timing, liquidity and the limits of debt or cash-burn inference?'),
            'current_public_state': 'ISSUER_ATTRIBUTED_DISCLOSURES_WITH_OPEN_BOUNDARIES',
            'evidence_state_as_of': record['prospectus_dated_at'],
            'last_material_change': record['sec_filed_at'],
            'featured': True,
            'management_status': 'ACTIVE',
            'last_reviewed_at': reviewed_at,
            'review_result': review_result,
            'latest_review_id': review_id,
            'latest_review_file': review_file,
            'period': period,
            'period_review_id': period_review_id,
            'monitoring': {'cadence': 'NOT_CONFIGURED', 'enabled': False},
            'new_qualifying_evidence_count': None,
            'new_counter_evidence_count': None,
        })
    publication_file = root / 'cases/publication-status-v0.1.json'
    if publication_file.is_file():
        observation = load(root, 'cases/publication-status-v0.1.json')
        for status_row in observation['cases']:
            row, = [entry for entry in rows if entry['case_id'] == status_row['case_id']]
            assert status_row['canonical_url'] == 'https://structurevidence.org' + row['canonical_path']
            assert all(entry['http_status'] == 200 for entry in status_row['readbacks'])
            row['publication_observation'] = {
                'observed_at': observation['observed_at'],
                'current_visibility': status_row['current_visibility'],
                'formal_activation_status': status_row['formal_activation_status'],
                'receipt_url': '/cases/publication-status-v0.1.json',
            }
    rows.sort(key=lambda row: (row['last_material_change'], row['case_id']), reverse=True)
    now = now or datetime.now(timezone.utc)
    external = assessments.project(root, rows, now=now, period_as_of=period_as_of or now)
    return {'schema_version': '1.0', 'status_recorded_at': status['status_recorded_at'],
            'timestamp_semantics': {'status_recorded_at': 'Administrative status observation; not a scientific review timestamp.',
                                    'evidence_state_as_of': 'Cutoff of the currently published evidence state; retained until evidence changes.',
                                    'last_reviewed_at': 'Legacy source-pointer projection. Historical publication approvals may appear in this field.',
                                    'latest_recorded_review': 'Most recent valid evidence review attempt. An incomplete attempt remains incomplete.',
                                    'latest_complete_review': 'Most recent record marked complete within its stated review scope.',
                                    'latest_evidence_event': 'Published case event, with its own event, retrieval and scoped-review dates.',
                                    'last_canonical_state_change': 'Last explicit canonical transition in the public state history. Null when absent.',
                                    'administrative_projection_generated_at': 'Generation time for this projection. It does not establish research coverage.'},
            'cases': rows, 'external_provisional_studies': [external]}


def esc(value) -> str:
    return html.escape(str(value), quote=True)


def date(value) -> str:
    return f'<time datetime="{esc(value)}">{esc(value[:10])}</time>'


def render_row(row: dict) -> str:
    path = row['canonical_path']
    extra = ' · FOLDED FROM HOMEPAGE' if row['management_status'] == 'FOLDED' else ''
    label = row['current_public_state'].replace('_', ' ')
    if row['case_id'] == 'CML-PDRE-001':
        label = 'SINGLE INSTANCE EVIDENCE'
    elif row['case_id'] == 'SE-ONC-NSQNSCLC-CN-001':
        label = 'RESEARCH PREVIEW'
    klass = 'not-established' if 'NOT ESTABLISHED' in label and 'INCOMPLETE' not in label else 'pending'
    if row['case_id'] == 'CML-PDRE-001':
        klass = 'observed'
    elif row['case_id'] in {'SE-IREN-AI-CLOUD-001', 'SE-BINANCE-SECURITY-001', 'SE-AI-COMPUTE-OBLIGATIONS-001'}:
        klass = 'supported'
    period = row['period']
    if period['status'] == 'NOT_YET_REVIEWED':
        review = f'<strong>Pending review · {esc(period["id"])}</strong><br><small>No completed review recorded for this period.</small>'
        planned = row['monitoring'].get('configured_start_at')
        if planned:
            review += '<br><small>Configured start: ' + esc(planned[:16].replace('T', ' ')) + ' +08:00</small>'
    else:
        review = date(row['last_reviewed_at']) + f'<br><strong>{esc(period["status"].replace("_", " "))}</strong>'
        review += f'<br><small>{esc(period["id"])} · {esc(period["scope"])}</small>'
    if row['latest_review_file']:
        review += f'<br><a href="/{esc(row["latest_review_file"])}">Review record</a>'
    publication = row.get('publication_observation')
    if publication:
        review += (f'<br><small>Website visibility verified. Formal activation: '
                   f'{esc(publication["formal_activation_status"].replace("_", " ").lower())}. '
                   f'<a href="{esc(publication["receipt_url"])}">Publication receipt</a></small>')
    public_event = row.get('latest_evidence_event')
    assessment = row.get('latest_bounded_assessment')
    if assessment:
        status = row['current_review_period']['status']
        review = (f'<strong>{esc(assessment["result"])}</strong> · {date(assessment["completed_at"])}'
                  f'<br><a href="{esc(row["review_summary_url"])}">Current evidence assessment</a> · '
                  f'<a href="{esc(assessment["receipt_url"])}">Dated review and sources</a>'
                  f'<br><small>Review period status: {esc(status)} · Canonical state transition: '
                  f'{assessments.render_time(row["last_canonical_state_change"])}</small>'
                  f'<details><summary>Earlier review and administrative record</summary>{review}</details>')
    if public_event:
        boundary = 'canonical state changed' if public_event['state_changed'] else 'canonical state unchanged'
        claim_status = public_event.get('claim_status') or 'ATTRIBUTED PUBLIC EVENT'
        review += (f'<br><small>Latest public evidence event: <a href="{esc(public_event["url"])}">'
                   f'{esc(public_event["subject"])}</a> · {esc(claim_status)} · {esc(boundary)}</small>')
    return (f'<tr data-case-id="{esc(row["case_id"])}"><td><a href="{esc(path)}"><strong>{esc(row["title"])}</strong></a>'
            f'<br><small>{esc(row["case_id"])}{extra}</small></td><td>{esc(row["question"])}</td>'
            f'<td><span class="state {klass}">{esc(label)}</span></td>'
            f'<td>{date(row["last_material_change"])}</td><td>{date(row["evidence_state_as_of"])}</td>'
            f'<td>{review}</td></tr>')


def export(root: Path = ROOT, *, check=False) -> dict:
    now = datetime.now(timezone.utc)
    status_path = 'cases/review-status.json'
    previous = load(root, status_path) if (root / status_path).is_file() else {}
    stamp = previous.pop('administrative_projection_generated_at', None)
    public = build(root, now=now, period_as_of=assessments.instant(stamp) if stamp else now)
    if not stamp or (not check and public != previous):
        stamp = now.isoformat(timespec='seconds')
        public = build(root, now=now, period_as_of=assessments.instant(stamp))
    public['administrative_projection_generated_at'] = stamp
    outputs = {status_path: json.dumps(public, ensure_ascii=False, indent=2) + '\n'}
    page = (root / 'cases/index.html').read_text(encoding='utf-8')
    begin = page.index('<table class="watch-table case-index">')
    end = page.index('</table>', begin) + len('</table>')
    table = '<table class="watch-table case-index"><thead><tr><th>CASE</th><th>QUESTION</th><th>CURRENT STATE</th><th>LAST MATERIAL CHANGE</th><th>EVIDENCE STATE AS OF</th><th>RECORDED REVIEW / PERIOD</th></tr></thead><tbody>\n'
    table += '\n'.join(render_row(row) for row in public['cases']) + '\n</tbody></table>'
    page = page[:begin] + table + page[end:]
    start_marker = '<!-- review-clock-note -->'
    end_marker = '<!-- /review-clock-note -->'
    note = (start_marker + '<p>The evidence cutoff, published event and evidence assessment have separate dates. '
            'An incomplete review displays its checked scope and unresolved questions. '
            '<a href="/cases/review-status.json">Review status JSON</a></p>' + end_marker)
    if start_marker in page:
        left = page.index(start_marker)
        right = page.index(end_marker, left) + len(end_marker)
        page = page[:left] + note + page[right:]
    else:
        marker = '<div class="table-scroll"'
        page = page.replace(marker, note + marker, 1)
    external, = public['external_provisional_studies']
    if external['latest_bounded_assessment']:
        assessment = external['latest_bounded_assessment']
        marker = '<!-- external-current-assessment -->'
        end = '<!-- /external-current-assessment -->'
        fragment = (marker + f'<p><a href="{esc(external["review_summary_url"])}">Current provisional assessment</a> · '
                    f'<a href="{esc(assessment["receipt_url"])}">Dated review and sources</a></p>' + end)
        if marker in page:
            left = page.index(marker)
            page = page[:left] + fragment + page[page.index(end, left) + len(end):]
        else:
            left = page.index('</section>', page.index('aria-labelledby="external-research-title"'))
            page = page[:left] + fragment + page[left:]
    outputs['cases/index.html'] = page
    for row in [*public['cases'], external]:
        if assessment := row['latest_bounded_assessment']:
            url = row['review_summary_url'].lstrip('/') + 'index.html'
            outputs[url] = assessments.summary_page(row, load(root, assessment['receipt_url'].lstrip('/')))
    for relative, content in outputs.items():
        for target in (root / relative, root / 'docs' / relative):
            if check:
                if not target.is_file() or target.read_bytes() != content.encode():
                    raise ValueError(f'Stale case projection: {target.relative_to(root)}')
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding='utf-8')
    return public


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Verify generated root/docs projections')
    parser.add_argument('--check-freshness', action='store_true', help='Check due periods at the current Singapore time')
    parser.add_argument('--require-current-on', help='Require a dated assessment for all trackers and the provisional study (YYYY-MM-DD)')
    args = parser.parse_args()
    value = export(check=args.check)
    if args.check_freshness or args.require_current_on:
        moment = datetime.now(timezone.utc)
        rows = value['cases']
        if args.require_current_on:
            moment = datetime.fromisoformat(args.require_current_on + 'T12:00:00+08:00')
            rows = [*rows, *value['external_provisional_studies']]
        overdue = assessments.audit_freshness(rows, as_of=moment, all_cases=bool(args.require_current_on))
        if overdue:
            raise SystemExit('Overdue evidence review:\n' + '\n'.join(overdue))
    print(f'PASS: {len(value["cases"])} case review statuses, evidence clocks and root/docs projections')
