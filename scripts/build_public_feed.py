#!/usr/bin/env python3
"""Project verified public event identities into the existing public change surfaces."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import html
import json
from pathlib import Path
import re
from urllib.parse import urlsplit
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
SITE = 'https://structurevidence.org'
OBSERVATION = 'cases/publication-status-v0.1.json'
EVENT_PATHS = (
    'cases/800vdc/events/solaredge-ocp-2026/index.json',
    'cases/800vdc/events/sungrow-enerneo-certification-2026/index.json',
    'cases/irkutsk-lab-worker-death/events/ecdc-week-42-2026/index.json',
    'cases/nsq-nsclc-china/events/harmoni-multinational-phase3-2026/index.json',
    'cases/800vdc/events/vantage-heron-capacity-agreement-2026/index.json',
    'cases/800vdc/events/envision-galaxy-800vdc-2026/index.json',
)
LEGACY_EVENT = 'SE-EVENT-CML-PDRE-001-20261013-SOLAREDGE-OCP'
TRUSTED_SOURCE_STATES = {'VERIFIED_PRIMARY_SOURCE', 'PRIMARY_SOURCE_READ'}
ASSET_REF = re.compile(r'^[a-f0-9]{64}$')
MARKERS = ('<!-- verified-public-event-index -->', '<!-- /verified-public-event-index -->')


def load(relative):
    return json.loads((ROOT / relative).read_bytes())


def body_hash(relative):
    return hashlib.sha256((ROOT / relative).read_bytes()).hexdigest()


def read(relative):
    return (ROOT / relative).read_text(encoding='utf-8')


def encode_json(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + '\n'


def check_http_observation(observed, path):
    assert observed['http_status'] == 200 and observed['body_sha256'] == body_hash(path), path


def approved_events():
    projection = load(OBSERVATION)
    observed_by_id = {row['event_id']: row for row in projection['events']}
    rows = []
    for path in EVENT_PATHS:
        record = load(path)
        event_id = record['event_id']
        event_path = Path(path).parent
        url = SITE + '/' + event_path.as_posix() + '/'
        assert record['public_url'] == url and record['state_changed'] is False, event_id
        observed = observed_by_id[event_id]
        assert observed['canonical_url'] == url and observed['record_url'] == url + 'index.json', event_id
        check_http_observation(observed['page'], event_path / 'index.html')
        check_http_observation(observed['record'], path)
        case_events = load(event_path.parent / 'index.json')['events']
        indexed, = [item for item in case_events if item['event_id'] == event_id]
        assert indexed['record_path'] == path and indexed['url'] == url, event_id
        for field in ('event_at', 'published_at', 'retrieved_at', 'classifications', 'state_changed'):
            assert indexed[field] == record[field], (event_id, field)
        snapshot = record.get('snapshot_path') or record.get('snapshot_file')
        attributed = 'NEW_EVIDENCE_EVENT' in record['classifications']
        label = record.get('subject') or record.get('title')
        if attributed:
            assert record['source_role'] == 'OPERATOR_AUTHORED' and record['case_index_visible'] is True
            assert record['evidence_ref'] == event_id
            assert record['claim_ref'] and all(ASSET_REF.fullmatch(ref['capture_sha256']) for ref in record['source_refs'])
            sources = [{'url': ref['url'], 'source_id': ref['source_id'], 'capture_sha256': ref['capture_sha256']}
                       for ref in record['source_refs']]
            evidence_id = record['evidence_ref']
            date = record['event_at']
        else:
            assert record['verification_status'] in TRUSTED_SOURCE_STATES, event_id
            snapshot_path = Path(snapshot) if '/' in snapshot else event_path / snapshot
            assert body_hash(snapshot_path) == record['snapshot_sha256'], event_id
            snapshot_record = load(snapshot_path)
            assert snapshot_record['original_url'] == record['original_url'], event_id
            evidence_id = snapshot_record.get('snapshot_id') or snapshot_record['event_id']
            if event_id == 'SE-EVENT-CML-PDRE-001-20261021-VANTAGE-HERON':
                label = 'Vantage and Heron announce an 800 VDC manufacturing-capacity agreement'
            assert snapshot_record.get('event_id', event_id) == event_id, event_id
            check_http_observation(observed['snapshot'], snapshot_path)
            sources = [{'url': record['original_url']}]
            date = record['event_at'] if re.fullmatch(r'\d{4}-\d{2}-\d{2}', record['event_at']) and record.get('publication_date_precision') != 'MONTH' else None
        assert all(urlsplit(source['url']).scheme == 'https' and urlsplit(source['url']).hostname for source in sources)
        assert datetime.fromisoformat(record['retrieved_at']).tzinfo is not None, event_id
        datetime.fromisoformat(record['published_at'])
        assert label, event_id
        gated = 'HUMAN_GATE_REQUIRED' in record['classifications']
        if attributed:
            transition = record['historical_transition']
            assert transition['canonical_readiness_changed'] is False and transition['public_state_mutated'] is False
            case_state = transition['previous_recorded_state']
        else:
            case_state = record['old_stop']
        assert record.get('candidate_stop', case_state) == case_state, event_id
        row = {
            'id': event_id,
            'type': 'ATTRIBUTED_EVIDENCE_EVENT' if attributed else 'VERIFIED_EVENT',
            'title': label,
            'date': date,
            'event_at': record['event_at'],
            'published_at': record['published_at'],
            **({'publication_date_precision': record['publication_date_precision']} if 'publication_date_precision' in record else {}),
            'retrieved_at': record['retrieved_at'],
            'case_id': record['case_id'],
            'case_url': SITE + '/' + event_path.parent.parent.as_posix() + '/',
            'event_url': url,
            'public_record_url': url + 'index.json',
            'triggering_evidence': evidence_id,
            'triggering_evidence_url': url + 'index.json' if attributed else SITE + '/' + snapshot_path.as_posix(),
            **({'snapshot_sha256': record['snapshot_sha256']} if snapshot else {'claim_ref': record['claim_ref']}),
            'sources': sources,
            'classifications': record['classifications'],
            'previous_state': case_state,
            'new_state': case_state,
            'qualifying_evidence_added': 0,
            'unknowns_resolved': 0,
            'state_changed': False,
            'indexing_scope': 'ALREADY_PUBLIC_FACTUAL_EVENT_ONLY',
            'syndication': 'HELD_HUMAN_GATE_REQUIRED' if gated else 'ELIGIBLE',
        }
        rows.append(row)
    ids = {row['id'] for row in rows}
    assert len(ids) == len(rows) and ids == set(observed_by_id), 'duplicate or unrecognized event'
    return sorted(rows, key=lambda row: (row['retrieved_at'], row['id']), reverse=True)


def date_label(row):
    return row['date'] or row['event_at']


def event_blurb(row):
    if row['syndication'] == 'HELD_HUMAN_GATE_REQUIRED':
        return 'Previously published source event. Interpretation remains subject to human review. The accepted case state is unchanged.'
    return 'Operator-attributed public evidence. The accepted case state is unchanged.'


def escape(value):
    return html.escape(str(value), quote=True)


def article(row):
    kind = 'Attributed public evidence event' if row['type'] == 'ATTRIBUTED_EVIDENCE_EVENT' else 'Verified public source event'
    return (f'<article class="change-entry" id="{escape(row["id"].lower())}">'
            f'<p class="eyebrow">{escape(date_label(row))} · {kind}</p>'
            f'<h3>{escape(row["title"])}</h3><p>{event_blurb(row)}</p>'
            f'<p><a href="{escape(row["event_url"])}">Public event</a> · '
            f'<a href="{escape(row["public_record_url"])}">Source dates and provenance</a></p></article>')


def atom_entry(row, generated_at):
    return (f'<entry><title>{escape(row["title"])}</title><id>{escape(row["event_url"])}</id>'
            f'<link href="{escape(row["event_url"])}"/><updated>{escape(generated_at)}</updated>'
            f'<summary>Source dated {escape(date_label(row))}. {event_blurb(row)}</summary></entry>')


def replace_generated(original, marker_text, block):
    start, end = MARKERS
    region = start + '\n' + block + '\n' + end
    if start not in original:
        assert original.count(marker_text) == 1, marker_text
        return original.replace(marker_text, region + '\n' + marker_text, 1)
    return re.sub(re.escape(start) + '.*?' + re.escape(end), lambda _: region, original, count=1, flags=re.S)


def homepage(feed, page):
    built_at = datetime.fromisoformat(feed['generated_at'])
    research = [row for row in load('research/daily/feed.json')['records']
                if datetime.fromisoformat(row['observed_at']) <= built_at]
    latest = research[0]
    path = urlsplit(latest['url']).path
    assert re.fullmatch(r'/research/daily/records/[a-z0-9-]+/', path), path
    assert load(path.strip('/') + '/index.json')['id'] == latest['id']
    assert (ROOT / path.strip('/') / 'index.html').is_file()
    records = feed['changes']
    values = {
        'cases': len({row['case_id'] for row in records}),
        'verified': sum(row['type'] == 'VERIFIED_EVENT' for row in records),
        'attributed': sum(row['type'] == 'ATTRIBUTED_EVIDENCE_EVENT' for row in records),
        'evidence': sum(row['qualifying_evidence_added'] for row in records),
        'unknowns': sum(row['unknowns_resolved'] for row in records),
        'states': sum(row['state_changed'] for row in records),
    }
    home = read('index.html')
    for key, value in values.items():
        home, count = re.subn(r'(<strong data-activity="' + key + r'">)[^<]+', lambda m: m[1] + str(value), home)
        assert count == 1, key
    for pattern, value in (
        (r'(<strong data-research-record-count>)[^<]+', len(research)),
        (r'(<strong data-publication-baseline-count>)[^<]+', page.count(' · Publication baseline · ')),
        (r'(<a data-latest-research-record href=")[^"]+', path),
    ):
        home, count = re.subn(pattern, lambda m: m[1] + str(value), home)
        assert count == 1, pattern
    return home


def project(generated_at):
    rows = approved_events()
    new = [row for row in rows if row['id'] != LEGACY_EVENT]
    feed = load('changes.json')
    legacy = [row for row in feed['changes'] if row.get('indexing_scope') != 'ALREADY_PUBLIC_FACTUAL_EVENT_ONLY']
    assert {row['id'] for row in legacy} == {'CML-PDRE-001-2026-09-20', LEGACY_EVENT}
    feed.update(generated_at=generated_at, changes=legacy + new,
                note='Recorded accepted transitions and verified or attributed public events. Publication baselines and research observations use separate surfaces. Public event indexing does not accept evidence or change any case state.')
    page = replace_generated(read('changes/index.html'), '<article class="change-entry" id="' + LEGACY_EVENT.lower() + '">',
                             '\n'.join(map(article, new)))
    count = len(re.findall(r'<article class="change-entry" id="[^"]+">', page))
    page = re.sub(r'(<h2 id="change-list">)[^<]+', lambda m: m[1] + str(count) + ' public records', page, count=1)
    atom = replace_generated(read('feed.xml'), '  <entry>\n    <title>SolarEdge',
                             '\n'.join(atom_entry(row, generated_at) for row in new if row['syndication'] == 'ELIGIBLE'))
    atom = re.sub(r'<updated>[^<]+</updated>', '<updated>' + generated_at + '</updated>', atom, count=1)
    entries = ElementTree.fromstring(atom).findall('{http://www.w3.org/2005/Atom}entry')
    atom_ids = {entry.findtext('{http://www.w3.org/2005/Atom}id') for entry in entries}
    assert len(atom_ids) == len(entries), 'duplicate Atom event'
    for row in new:
        assert (row['event_url'] in atom_ids) == (row['syndication'] == 'ELIGIBLE'), row['id']
    return {'changes.json': encode_json(feed), 'changes/index.html': page, 'feed.xml': atom, 'index.html': homepage(feed, page)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    generated_at = load('changes.json')['generated_at'] if args.check else datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')
    assert datetime.fromisoformat(generated_at).tzinfo is not None
    for path, content in project(generated_at).items():
        for target in (ROOT / path, ROOT / 'docs' / path):
            if args.check:
                assert target.read_bytes() == content.encode(), target
            else:
                target.write_text(content, encoding='utf-8')
    print('PASS: public change projections and root/docs mirrors')


if __name__ == '__main__':
    main()
