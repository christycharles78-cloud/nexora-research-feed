#!/usr/bin/env python3
"""Research dental-practice websites in additional approved US states.

Additive companion to discover_texas.py: reuses its published Overture
schema, dental specialty filter, shared globally deduplicating research archive,
and source-candidate handling. Produces research-only contacts, never READY.

This script neither approves nor sends outreach. WordPress independently verifies
published email evidence and performs its existing campaign/suppression checks.
"""
import argparse
import json
import os
from pathlib import Path
import tempfile

import discover
import discover_texas as tx

SUPPORTED_STATES = frozenset({'FL', 'CO', 'CA'})
DEFAULT_RELEASE = '2026-11-18.0'


def validate_state(state):
    if state not in SUPPORTED_STATES:
        raise ValueError('State must be one of FL, CO, CA')
    return state


def build_sql(state, release=DEFAULT_RELEASE, max_candidates=60000):
    """Reuse exactly the Texas filter with one strictly validated state swap."""
    state = validate_state(state)
    sql = tx.build_sql(release, max_candidates)
    needle = "AND UPPER(REPLACE(addresses[1].region,'US-','')) = 'TX'"
    if sql.count(needle) != 1:
        raise RuntimeError('Upstream Texas query layout changed; review before expansion')
    return sql.replace(needle, needle.replace("'TX'", "'" + state + "'"), 1)


def state_record(values, state):
    """Apply exactly the existing Texas dental/website filters, preserving real state."""
    state = validate_state(state)
    values = tuple(values)
    if len(values) != 12:
        return None
    region = str(values[4] or '').upper().removeprefix('US-')
    if values[5] != 'US' or region != state:
        return None
    adjusted = list(values)
    adjusted[4] = 'US-TX'  # Existing verified source adapter, not persisted.
    record = tx.texas_record(tuple(adjusted))
    if record is not None:
        record['addresses'][0]['region'] = 'US-' + state
    return record


def query_records(output, state, release, max_candidates):
    state = validate_state(state)
    try:
        import duckdb
    except ImportError as exc:
        raise RuntimeError('Missing public dataset reader: pip install duckdb') from exc
    connection = duckdb.connect()
    try:
        connection.execute("SET memory_limit='2GB'")
        connection.execute('SET threads=2')
        connection.execute('INSTALL httpfs')
        connection.execute('LOAD httpfs')
        connection.execute("SET s3_region='us-west-2'")
        cursor = connection.execute(build_sql(state, release, max_candidates))
        count = 0
        with Path(output).open('w', encoding='utf-8') as handle:
            while True:
                batch = cursor.fetchmany(500)
                if not batch:
                    break
                for values in batch:
                    item = state_record(values, state)
                    if item is not None:
                        handle.write(json.dumps(item, ensure_ascii=False) + '\n')
                        count += 1
        return count
    finally:
        connection.close()


def archive_new(source, seen_path, output, state, max_batches=4):
    """Apply state check even for offline imported fixtures, then share seen IDs."""
    state = validate_state(state)
    if not 1 <= max_batches <= 8:
        raise ValueError('max_batches must be between 1 and 8')
    tx.configure_conversion()
    with tempfile.TemporaryDirectory(prefix='nexora_state_filter_') as work:
        filtered = Path(work) / 'state_research.jsonl'
        with Path(source).open('r', encoding='utf-8') as incoming, filtered.open('w', encoding='utf-8') as outgoing:
            for line in incoming:
                try:
                    item = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if not isinstance(item, dict):
                    continue
                addr = item.get('addresses') or []
                if not isinstance(addr, list) or not addr or not isinstance(addr[0], dict):
                    continue
                place = addr[0]
                if str(place.get('country') or '').upper() != 'US':
                    continue
                if str(place.get('region') or '').upper().removeprefix('US-') != state:
                    continue
                outgoing.write(json.dumps(item, ensure_ascii=False) + '\n')
        total = 0
        for i in range(max_batches):
            fresh, _ = discover.process([filtered], Path(seen_path), Path(output), 500, 'dental')
            total += fresh
            print(f'{state} research batch {i + 1}: {fresh} new websites')
            if fresh == 0:
                break
    return total


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', required=True, choices=sorted(SUPPORTED_STATES))
    parser.add_argument('--release', default=os.environ.get('OVERTURE_RELEASE', DEFAULT_RELEASE))
    parser.add_argument('--max-candidates', type=int, default=60000)
    parser.add_argument('--max-batches', type=int, default=4)
    parser.add_argument('--seen', type=Path, default=Path('state/overture_seen_ids.txt'))
    parser.add_argument('--output', type=Path, default=Path('docs/nexora_dental_research.csv'))
    parser.add_argument('--input-jsonl', type=Path, help='Offline, locally supplied source fixture')
    args = parser.parse_args(argv)
    build_sql(args.state, args.release, args.max_candidates)
    if not 1 <= args.max_batches <= 8:
        parser.error('--max-batches must be 1..8')
    if args.input_jsonl:
        fresh = archive_new(args.input_jsonl, args.seen, args.output, args.state, args.max_batches)
    else:
        with tempfile.TemporaryDirectory(prefix=f'nexora_{args.state.lower()}_') as temp:
            source = Path(temp) / 'source.jsonl'
            n = query_records(source, args.state, args.release, args.max_candidates)
            print(f'Overture {args.state}: {n} qualifying dental records with websites')
            fresh = archive_new(source, args.seen, args.output, args.state, args.max_batches)
    print(f'NEXORA {args.state} research-only: {fresh} new businesses; zero outreach approvals, zero sends')
    return fresh


if __name__ == '__main__':
    main()
