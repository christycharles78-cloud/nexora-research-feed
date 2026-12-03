"""Offline upstream research regression tests. No network needed."""
import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import discover_texas as tx
import enrich_verified as ev
import supply_metrics as metrics
import benchmark_500_sites as bench

class TestTexas(unittest.TestCase):
    def make(self,category='orthodontist',region='US-TX',email='info@clinic1.com'):
        return ('99003ee6-e75b-4dd6-8a8a-53a5a716c50d','Smith Orthodontics','1 Elm Street',
                'Tyler',region,'US','healthcare_service',category,['healthcare_service',category],[],
                ['https://clinic1.com/'],[email])
    def test_full_state_query(self):
        sql=tx.build_sql()
        self.assertIn('addresses[1].region',sql)
        self.assertIn("'TX'",sql)
        self.assertIn('taxonomy.hierarchy',sql)
        self.assertIn('LIMIT 60000',sql)
        self.assertNotIn('bbox.xmin',sql)
    def test_safe_release_format(self):
        with self.assertRaises(ValueError):tx.build_sql("2026-11-18.0';DROP TABLE t")
        with self.assertRaises(ValueError):tx.build_sql(max_candidates=121000)
    def test_dental_specialty_and_state_code(self):
        row=tx.texas_record(self.make())
        self.assertEqual(row['addresses'][0]['region'],'US-TX')
        self.assertIn(row['taxonomy']['primary'],('dentist','orthodontist'))
        self.assertEqual(row['emails'],['info@clinic1.com'])
    def test_avoid_other_states(self):
        self.assertIsNone(tx.texas_record(self.make(region='US-FL')))
    def test_avoid_other_professions(self):
        self.assertIsNone(tx.texas_record(self.make(category='lawyer')))
    def test_no_website(self):
        row=list(self.make());row[10]=[]
        self.assertIsNone(tx.texas_record(tuple(row)))
    def test_archive_resumes_and_deduplicates_ids(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);src=root/'rows.jsonl';seen=root/'state/seen.txt';out=root/'docs/feed.csv'
            records=[]
            for i in range(4):
                v=list(self.make());v[0]=f'{i+1:032x}';v[10]=[f'https://clinic{i}.com/'];v[11]=[f'info@clinic{i}.com']
                records.append(tx.texas_record(tuple(v)))
            src.write_text('\n'.join(json.dumps(r) for r in records)+'\n')
            self.assertEqual(tx.archive_new(src,seen,out,2),4)
            self.assertEqual(tx.archive_new(src,seen,out,2),0)
            self.assertIn('candidate_email',out.read_text())
            self.assertNotIn('info@clinic3.com,,',out.read_text())  # not in sendable email field

class TestEnrichment(unittest.TestCase):
    host='clinic1.com'
    def test_jsonld_escaped_address(self):
        html='<script type="application/ld+json">{"@type":"Dentist","contactPoint":{"email":"info\\u0040clinic1.com"}}</script>'
        self.assertIn('info@clinic1.com',ev.role_emails(html,self.host))
    def test_obfuscated_role_contact(self):
        self.assertIn('frontdesk@clinic1.com',ev.role_emails('frontdesk [at] clinic1 [dot] com',self.host))
    def test_discard_offdomain_and_personal(self):
        self.assertEqual(ev.role_emails('info@gmail.com alice@clinic1.com',self.host),[])
    def test_more_contact_pages_and_valid_domain(self):
        html=''.join(f'<a href="/{part}/">{part}</a>' for part in
                ['contact','about','team','locations','staff','our-team','meet-the-team'])
        pages=ev.linked_contact_pages(html,'https://clinic1.com/',self.host)
        self.assertGreaterEqual(len(pages),6)
        self.assertFalse(any(urlsplit(x).hostname!='clinic1.com' for x in pages))
    def test_no_guess_urls(self):
        self.assertEqual(ev.linked_contact_pages('<a href="https://evil.example/about/">bad</a>',
                          'https://clinic1.com/',self.host),[])
    def test_respect_robots_disallow(self):
        from urllib.robotparser import RobotFileParser
        parser=RobotFileParser();parser.parse(['User-agent: *','Disallow: /team/'])
        self.assertFalse(ev.allowed_robots(parser,'https://clinic1.com/team/'))

    def test_new_extractor_finds_email_on_fifth_linked_page(self):
        from unittest.mock import patch
        home='https://clinic1.com/'
        sections=['about','locations','office','appointments','contact']
        homepage=''.join(f'<a href="/{n}/">{n}</a>' for n in sections)
        pages={home:homepage,**{f'https://clinic1.com/{n}/':'Nothing here' for n in sections}}
        pages['https://clinic1.com/contact/']='info@clinic1.com'
        def request(url,host,max_bytes=130000):
            return (200,pages.get(url,'').encode(),url)
        row={'website':home,'candidate_email':''}
        with patch.object(ev,'get_robots',return_value=True), patch.object(ev,'request',side_effect=request), patch.object(ev,'sitemap_contact_pages',return_value=[]):
            self.assertFalse(bench.legacy_verify(row))
            self.assertIsNotNone(ev.verify_one(row))

class TestMetrics(unittest.TestCase):
    def test_counts_unique_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'batches').mkdir()
            name='batch_'+'a'*16+'.csv'
            p=root/'batches'/name
            with p.open('w',newline='') as f:
                w=csv.DictWriter(f,fieldnames=['website','evidence_email']);w.writeheader()
                w.writerow({'website':'https://clinic1.com','evidence_email':'info@clinic1.com'})
                w.writerow({'website':'https://clinic1.com','evidence_email':'info@clinic1.com'})
                w.writerow({'website':'https://clinic1.com','evidence_email':'test@gmail.com'})
            manifest=root/'manifest.json';manifest.write_text(json.dumps({'batches':[name]}))
            stat,digests=metrics.calculate(manifest)
            self.assertEqual(stat['unique_verified_email_count'],1)
            self.assertIsNone(stat['new_unique_email_since_previous_run'])
            self.assertEqual(stat['invalid_or_off_domain_evidence_rows'],1)
            stat2,_=metrics.calculate(manifest,{'email_digests':digests})
            self.assertEqual(stat2['new_unique_email_since_previous_run'],0)

if __name__=='__main__':unittest.main()
