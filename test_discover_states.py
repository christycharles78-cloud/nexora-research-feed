"""Offline tests for additive NEXORA FL/CO/CA public-source discovery."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import discover_states as expansion


class TestSafeStateExpansion(unittest.TestCase):
    def original_record(self, region='US-FL', category='orthodontist', website='https://clinic-fl.example.org/'):
        return ('a' * 32, 'Family Smile Clinic', '21 First Ave', 'Orlando', region,
                'US', 'healthcare_service', category,
                ['healthcare_service', category], [], [website] if website else [],
                ['info@clinic-fl.example.org'])

    def test_every_supported_state_query_is_restricted(self):
        for state in ('FL', 'CO', 'CA'):
            sql = expansion.build_sql(state)
            self.assertIn(f"= '{state}'", sql)
            self.assertNotIn("= 'TX'", sql)
            self.assertIn('taxonomy.hierarchy', sql)
            self.assertIn('LIMIT 60000', sql)
            self.assertNotIn('bbox.', sql)

    def test_invalid_state_and_injection_rejected(self):
        for state in ('TX', 'NY', 'FL\';DROP TABLE places;--', '', 'fl'):
            with self.assertRaises(ValueError):
                expansion.build_sql(state)

    def test_invalid_release_or_candidate_limit_rejected(self):
        with self.assertRaises(ValueError):
            expansion.build_sql('FL', release='2026-11-18.0\';DROP TABLE t')
        with self.assertRaises(ValueError):
            expansion.build_sql('CO', max_candidates=120001)

    def test_florida_specialty_keeps_correct_region_and_email_as_hint(self):
        row = expansion.state_record(self.original_record(), 'FL')
        self.assertIsNotNone(row)
        self.assertEqual(row['addresses'][0]['region'], 'US-FL')
        self.assertEqual(row['emails'], ['info@clinic-fl.example.org'])
        self.assertIn(row['taxonomy']['primary'], ('dentist', 'orthodontist'))

    def test_rejects_wrong_state(self):
        self.assertIsNone(expansion.state_record(self.original_record(region='US-TX'), 'FL'))
        self.assertIsNone(expansion.state_record(self.original_record(region='US-CA'), 'CO'))

    def test_rejects_no_website(self):
        self.assertIsNone(expansion.state_record(self.original_record(website=''), 'FL'))

    def test_rejects_non_us(self):
        row = list(self.original_record())
        row[5] = 'CA'
        self.assertIsNone(expansion.state_record(row, 'FL'))

    def test_filter_before_shared_archive_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            path = base/'unfiltered.jsonl'
            def sample(region):
                return {'id':'a' * 32, 'addresses':[{'country':'US', 'region':region}],
                        'names': {'primary':'Family Smile Clinic'},'taxonomy':{'primary':'dentist'},
                        'websites':['https://example.org']}
            path.write_text('\n'.join([json.dumps(sample('US-FL')),
                             json.dumps(sample('US-CA')), 'bad json',
                             json.dumps(sample('US-TX'))]) + '\n')
            seen = base/'state/seen.txt'; output=base/'docs/out.csv'
            with patch.object(expansion.tx, 'configure_conversion'), patch.object(
                    expansion.discover, 'process', return_value=(1, 1)) as process:
                self.assertEqual(expansion.archive_new(path,seen,output,'FL',max_batches=1),1)
                selected=Path(process.call_args.args[0][0]).name
                self.assertEqual(selected,'state_research.jsonl')

    def test_no_real_email_sent_by_discovery(self):
        # Discovery contains no network send hooks, credentials or SMTP imports.
        src = Path(expansion.__file__).read_text(encoding='utf-8')
        for token in ('smtplib', 'send_email(', 'wp_mail(', 'approve_contact('):
            self.assertNotIn(token,src)


if __name__ == '__main__':
    unittest.main()
