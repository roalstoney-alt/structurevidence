"""Select and render append-only public case assessments alongside frozen case state."""
from __future__ import annotations

from datetime import datetime, time, timedelta
import html
import json
from pathlib import Path
import re
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo


SGT = ZoneInfo('Asia/Singapore')
RECORD_ROOT = 'cases/reviews'
EXTERNAL_ID = 'SE-PHYSICAL-AI-001'
EXTERNAL_SLUG = 'figure-ai-bmw'
EXTERNAL_URL = 'https://github.com/roalstoney-alt/se-dual-case-public/blob/main/SE-PHYSICAL-AI-001.md'
SCHEMA = 'se-public-bounded-case-review-v1'
RECORD_FIELDS = {
    'schema', 'visibility', 'permission', 'review_id', 'case_id', 'case_slug',
    'started_at', 'completed_at', 'scope', 'queries', 'sources', 'findings', 'counterevidence',
    'alternative_explanations', 'conclusion', 'unknowns', 'falsification_conditions', 'limitations',
    'review_complete', 'result', 'new_evidence_ids', 'canonical_state_changed', 'prior_records',
}
SOURCE_FIELDS = {
    'id', 'url', 'publisher', 'role', 'retrieved_at', 'http_status', 'access', 'sha256',
    'published_at', 'boundary', 'direct_fetch_outcome',
}


def load(root, path):
    return json.loads((root / path).read_bytes())


def instant(value):
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        raise ValueError('Review timestamps require an offset')
    return parsed


def render_time(value):
    return f'<time datetime="{esc(value)}">{esc(value[:10])}</time>' if value else 'Unrecorded'


def esc(value):
    return html.escape(str(value), quote=True)


def valid_link(value):
    parts = urlsplit(value)
    return parts.scheme == 'https' and bool(parts.hostname) and not parts.username and not parts.password


def validate_review(record, *, now):
    if record.keys() != RECORD_FIELDS or record['schema'] != SCHEMA:
        raise ValueError('Invalid bounded case review schema')
    if record['visibility'] != 'PUBLIC' or record['permission'] != 'P0' or record['canonical_state_changed'] is not False:
        raise ValueError('Only public assessments without P2 changes may be projected')
    if not re.fullmatch(r'[a-z0-9-]+', record['case_slug']) or not re.fullmatch(r'SE-REVIEW-[A-Z0-9-]+', record['review_id']):
        raise ValueError('Invalid review identity')
    start, end = (instant(record[key]) for key in ('started_at', 'completed_at'))
    if not start < end <= now:
        raise ValueError('Invalid review clocks')
    complete = record['review_complete']
    if not isinstance(complete, bool) or record['result'] != ('BOUNDED_REVIEW_COMPLETE' if complete else 'REVIEW_INCOMPLETE'):
        raise ValueError('Review result and completeness disagree')
    for key in ('scope', 'conclusion', 'limitations'):
        if not isinstance(record[key], str) or not record[key].strip():
            raise ValueError(f'Missing review {key}')
    for key in ('queries', 'counterevidence', 'alternative_explanations', 'findings', 'unknowns', 'falsification_conditions'):
        if not isinstance(record[key], list) or not record[key] or not all(isinstance(item, str) and item.strip() for item in record[key]):
            raise ValueError(f'Missing review {key}')
    if not isinstance(record['sources'], list) or len(record['sources']) < 2:
        raise ValueError('Public assessments require a source and a counterevidence check')
    ids = set()
    available_ids = set()
    for source in record['sources']:
        if source.keys() != SOURCE_FIELDS or not valid_link(source['url']) or source['id'] in ids:
            raise ValueError('Invalid or duplicate source identity')
        if not re.fullmatch(r'SRC-[A-Z0-9-]+', source['id']) or not start <= instant(source['retrieved_at']) <= end:
            raise ValueError('Source identity or time is outside this review')
        ids.add(source['id'])
        access = source['access']
        if access not in {'HTTP_READ', 'PUBLIC_TEXT_READ', 'SOURCE_UNAVAILABLE'}:
            raise ValueError('Source access must be explicit')
        if access != 'SOURCE_UNAVAILABLE':
            available_ids.add(source['id'])
        if access == 'HTTP_READ' and (source['http_status'] != 200 or
            not re.fullmatch(r'[a-f0-9]{64}', source['sha256'] or '')):
            raise ValueError('Direct reads require HTTP 200 and a byte hash')
        if access != 'HTTP_READ' and source['sha256'] is not None:
            raise ValueError('Only a direct byte read may carry a response hash')
    if not available_ids or not set(record['new_evidence_ids']) <= available_ids:
        raise ValueError('Evidence identifiers require accessible primary receipts')
    if len(set(record['new_evidence_ids'])) != len(record['new_evidence_ids']):
        raise ValueError('Duplicate evidence identifiers')
    if not all(re.fullmatch(r'/(?:cases|research/daily)/[a-z0-9/_\-.]+', path) and
               '..' not in path.split('/') for path in record['prior_records']):
        raise ValueError('Prior record path is outside the public research scope')


def receipt_path(record):
    day = instant(record['completed_at']).astimezone(SGT).date().isoformat()
    return f'{RECORD_ROOT}/{day}/{record["case_slug"]}/{record["review_id"].lower()}.json'


def discover(root, by_id, *, now):
    reviews = {case_id: [] for case_id in by_id}
    identities = set()
    for path in sorted((root / RECORD_ROOT).glob('*/*/*.json')):
        rel = path.relative_to(root).as_posix()
        if path.read_bytes() != (root / 'docs' / rel).read_bytes():
            raise ValueError(f'Review receipt mirror mismatch: {rel}')
        row = load(root, rel)
        validate_review(row, now=now)
        if row['review_id'] in identities or by_id.get(row['case_id']) != row['case_slug'] or rel != receipt_path(row):
            raise ValueError(f'Unexpected receipt identity or path: {rel}')
        identities.add(row['review_id'])
        for prior in row['prior_records']:
            target = root / prior.lstrip('/')
            if not (target / 'index.html' if prior.endswith('/') else target).is_file():
                raise ValueError(f'Missing prior record: {prior}')
        summary = {key: row[key] for key in ('review_id', 'started_at', 'completed_at', 'scope', 'result',
                                            'review_complete', 'new_evidence_ids', 'conclusion')}
        summary['receipt_url'] = '/' + rel
        reviews[row['case_id']].append(summary)
    for rows in reviews.values():
        rows.sort(key=lambda row: (instant(row['completed_at']), row['review_id']), reverse=True)
    return reviews


def legacy_review(root, row):
    path = row.get('latest_review_file')
    research_results = {'NO_STATE_CHANGE', 'REVIEW_INCOMPLETE', 'HUMAN_GATE_REQUIRED'}
    if not path or not row.get('last_reviewed_at') or row.get('review_result') not in research_results:
        return None
    saved = load(root, path)
    if saved.get('reviewed_at') != row['last_reviewed_at'] or not saved.get('sources_checked'):
        return None
    return {'review_id': row['latest_review_id'], 'started_at': None, 'completed_at': saved['reviewed_at'],
            'scope': saved.get('search_boundary') or 'Historical recorded review',
            'result': saved['result'], 'review_complete': saved.get('review_complete') is True,
            'receipt_url': '/' + path}


def latest_event(root, row):
    path = row['canonical_path'].strip('/')
    relative = path + '/events/index.json'
    if not (root / relative).is_file():
        return row.get('latest_public_event')
    events = []
    for item in load(root, relative)['events']:
        doc = load(root, item['record_path'])
        url = item['url']
        parts = urlsplit(url)
        if (item['event_id'] != doc['event_id'] or doc['case_id'] != row['case_id'] or
            parts.scheme != 'https' or parts.netloc != 'structurevidence.org' or
            parts.path.strip('/') + '/index.json' != item['record_path'] or
            not (root / parts.path.strip('/') / 'index.html').is_file()):
            raise ValueError(f'Public case event does not resolve: {url}')
        events.append({
            'event_id': item['event_id'],
            'subject': doc.get('subject') or doc.get('title') or item['event_id'],
            'url': url, 'event_at': item.get('event_at'), 'published_at': item.get('published_at'),
            'retrieved_at': item.get('retrieved_at'), 'event_reviewed_at': doc.get('last_reviewed_at'),
            'claim_status': doc.get('claim_status'), 'state_changed': item['state_changed'],
            'classifications': item.get('classifications', []),
        })
    def chronological_key(item):
        # An old event can be retrieved again; use the documented event or publication date.
        source_clock = item['event_at'] or item['published_at']
        event_day = source_clock.rsplit('/', 1)[-1][:10] if source_clock else ''
        return event_day, instant(item['retrieved_at'])
    return max(events, key=chronological_key, default=None)


def canonical_transition(root, row):
    path = root / row['canonical_path'].strip('/') / 'state_history.json'
    if path.is_file():
        documented = [event['date'] for event in json.loads(path.read_bytes())
                      if event['previous_state'] != 'NO_PUBLIC_BASELINE' and
                      event['previous_state'] != event['new_state']]
        return max(documented, default=None)
    return None


def due_start(row, moment):
    clock = moment.astimezone(SGT)
    day = clock.date()
    if clock.timetz().replace(tzinfo=None) < time(22):
        day -= timedelta(days=1)
    monitoring = row.get('monitoring', {})
    if not monitoring.get('enabled'):
        return None
    cadence = monitoring.get('cadence')
    if cadence == 'DAILY':
        return day
    if cadence == 'WEEKLY':
        return day - timedelta(days=(day.weekday() + 1) % 7)
    return None


def period(row, latest, moment):
    start = due_start(row, moment)
    reviewed_day = instant(latest['completed_at']).astimezone(SGT).date() if latest else None
    return {'start': start.isoformat() if start else None, 'assessed_date': reviewed_day.isoformat() if reviewed_day else None,
            'status': ('OVERDUE' if start and (not reviewed_day or reviewed_day < start) else
                       latest['result'] if latest else 'NO_RECORDED_ASSESSMENT')}


def project(root, rows, *, now, period_as_of):
    slugs = {row['case_id']: row['canonical_path'].strip('/').split('/')[-1] for row in rows}
    reviews = discover(root, dict(slugs, **{EXTERNAL_ID: EXTERNAL_SLUG}), now=now)
    for row in rows:
        signed = reviews[row['case_id']]
        historical = legacy_review(root, row)
        case_reviews = [*signed, *([historical] if historical else [])]
        case_reviews.sort(key=lambda ref: instant(ref['completed_at']), reverse=True)
        row['last_canonical_state_change'] = canonical_transition(root, row)
        row['latest_evidence_event'] = latest_event(root, row)
        row['latest_recorded_review'] = case_reviews[0] if case_reviews else None
        row['latest_complete_review'] = next((entry for entry in case_reviews if entry['review_complete']), None)
        row['latest_bounded_assessment'] = signed[0] if signed else None
        row['review_summary_url'] = row['canonical_path'] + 'current-assessment/' if signed else None
        row['current_review_period'] = period(row, signed[0] if signed else None, period_as_of)
    provisional = reviews[EXTERNAL_ID]
    return {
        'case_id': EXTERNAL_ID, 'category': 'EXTERNAL_PROVISIONAL', 'study_url': EXTERNAL_URL,
        'latest_bounded_assessment': provisional[0] if provisional else None,
        'review_summary_url': '/cases/external/figure-ai-bmw/current-assessment/' if provisional else None,
    }


def audit_freshness(rows, *, as_of, all_cases=False):
    missing = []
    for row in rows:
        due = as_of.astimezone(SGT).date() if all_cases else due_start(row, as_of)
        if due is None:
            continue
        review = row['latest_bounded_assessment']
        actual = instant(review['completed_at']).astimezone(SGT).date() if review else None
        if not actual or actual < due or (all_cases and actual != due):
            missing.append(f'{row["case_id"]}: due {due}, recorded {actual or "none"}')
    return missing


def summary_page(row, record):
    title = row.get('title') or 'Figure AI × BMW provisional study'
    case_url = row.get('canonical_path') or row['study_url']
    assessment = row['latest_bounded_assessment']
    event = row.get('latest_evidence_event')
    latest_complete = row.get('latest_complete_review')
    lists = {}
    for label in ('findings', 'counterevidence', 'alternative_explanations', 'unknowns', 'falsification_conditions', 'queries'):
        lists[label] = '<ul>' + ''.join(f'<li>{esc(value)}</li>' for value in record[label]) + '</ul>'
    source_items = ''.join(f'<li><a href="{esc(item["url"])}">{esc(item["publisher"])}</a> · '
                           f'{esc(item["id"])} · {esc(item["role"])} · {esc(item["access"])} · {esc(item["boundary"])}</li>'
                           for item in record['sources'])
    event_section = ''
    if event:
        clock = f' · Scoped event review {render_time(event.get("event_reviewed_at"))}' if event.get('event_reviewed_at') else ''
        event_section = (f'<p>Latest published case event <a href="{esc(event["url"])}">{esc(event["subject"])}</a>{clock}</p>')
    if row.get('canonical_path'):
        classification = f'<p>Published case state {esc(row["current_public_state"])} · Evidence cutoff {render_time(row["evidence_state_as_of"])}</p>'
    else:
        classification = '<p>This assessment concerns a separately hosted provisional study.</p>'
    previous = ''.join(f'<li><a href="{esc(path)}">{esc(path)}</a></li>' for path in record['prior_records'])
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} · Bounded evidence review | StructEvidence</title>
<link rel="canonical" href="https://structurevidence.org{esc(row['review_summary_url'])}"><link rel="stylesheet" href="/assets/product.css"></head>
<body class="product-site"><main class="product-main" data-review-id="{esc(assessment['review_id'])}"><section class="page-hero">
<p class="eyebrow">Public bounded evidence review</p><h1>{esc(title)}</h1><p><a href="/cases/">Case index</a> · <a href="{esc(case_url)}">Case or study</a> · <a href="{esc(assessment['receipt_url'])}">Dated review receipt and source hashes</a></p>
<p><strong>{esc(record['result'])}</strong> · Started {esc(record['started_at'])} · Completed {esc(record['completed_at'])}</p>
{classification}{event_section}
<p>Latest recorded completed review {render_time(latest_complete['completed_at'] if latest_complete else None)}</p>
<p>Newly indexed source IDs: {esc(', '.join(record['new_evidence_ids']) or 'None in this review')}</p>
<p>{esc(record['scope'])}</p><p>{esc(record['conclusion'])}</p><p>{esc(record['limitations'])}</p>
</section><section class="product-section"><h2>Supporting observations</h2>{lists['findings']}
<h2>Counterevidence and limits</h2>{lists['counterevidence']}<h2>Alternative explanations</h2>{lists['alternative_explanations']}
<h2>Remaining questions</h2>{lists['unknowns']}<h2>What would change the conclusion</h2>{lists['falsification_conditions']}
<h2>Queries</h2>{lists['queries']}<h2>Sources and access</h2><ul>{source_items}</ul>
<h2>Earlier public records</h2><ul>{previous}</ul></section></main></body></html>
'''
