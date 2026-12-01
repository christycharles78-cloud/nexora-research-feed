import csv
import json
import tempfile
import unittest
from pathlib import Path
from discover import convert,process,archive_feed

class WorkerTests(unittest.TestCase):
    def mk(self, name='Pine Dental', ident='99003ee6-e75b-4dd6-8a8a-53a5a716c50d', website='https://pine-dental.example'):
        return {'id':ident,'names':{'primary':name},'taxonomy':{'primary':'dentist'},'addresses':[{'country':'US','region':'TX','locality':'Austin','freeform':'200 Main St'}], 'websites':[website], 'emails':['hello@pine-dental.example']}
    def test_multiple_verticals_research_only(self):
        cases = [('real_estate','real_estate_agency','Real estate'),
                 ('accounting','accountant','Accounting'),
                 ('legal','law_firm','Legal services'),
                 ('home_services','plumber','Home services')]
        for vertical,taxonomy,label in cases:
            with self.subTest(vertical=vertical):
                row=self.mk()
                row['taxonomy']={'primary':taxonomy}
                self.assertIsNone(convert(row))
                result=convert(row,vertical)
                self.assertEqual(result['industry'],label)
                self.assertEqual(result['email'],'')

    def test_research_only(self):
        row=convert(self.mk());self.assertEqual(row['email'],'');self.assertEqual(row['website'],'https://pine-dental.example/')
    def test_no_social_or_irrelevant(self):
        self.assertIsNone(convert(self.mk(website='https://www.facebook.com/pine')))
        row=self.mk();row['taxonomy']={'primary':'restaurant'};self.assertIsNone(convert(row))
    def test_dedup_across_runs(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);src=p/'p.jsonl';src.write_text(json.dumps(self.mk())+'\n');out=p/'out.csv';seen=p/'seen.txt'
            self.assertEqual(process([src],seen,out,500),(1,1));self.assertEqual(process([src],seen,out,500),(0,1))
            with out.open(newline='', encoding='utf-8') as f:
                self.assertEqual(len(list(csv.DictReader(f))),1)
    def test_feed_rotates_below_import_cap(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); src=p/'p.jsonl';out=p/'out.csv';seen=p/'seen.txt'
            all_rows=[]
            for i in range(12):
                row=self.mk(name='Dental Practice '+str(i), ident=f'99003ee6-e75b-4dd6-8a8a-{i:012d}',website=f'https://practice{i}.example')
                all_rows.append(row)
            src.write_text('\n'.join(json.dumps(x) for x in all_rows)+'\n')
            self.assertEqual(process([src],seen,out,5),(5,5))
            self.assertEqual(process([src],seen,out,5),(5,5))
            self.assertEqual(process([src],seen,out,5),(2,2))
            self.assertEqual(process([src],seen,out,5),(0,2))
            with out.open(newline='',encoding='utf-8') as f:
                rows=list(csv.DictReader(f))
            self.assertEqual(len(rows),2)
            self.assertEqual(rows[0]['business_name'],'Dental Practice 10')
    def test_no_empty_feed_on_initial_no_match(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);src=p/'p.jsonl';out=p/'out.csv';seen=p/'seen.txt'
            src.write_text(json.dumps({'id':'abc','taxonomy':{'primary':'restaurant'}})+'\n')
            self.assertEqual(process([src],seen,out,500),(0,0))
            self.assertFalse(out.exists())

    def test_immutable_archive_and_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);src=p/'p.jsonl';out=p/'docs'/'nexora_dental_research.csv';seen=p/'seen.txt'
            all_rows=[self.mk(name=f'Dental Practice {i}',ident=f'99003ee6-e75b-4dd6-8a8a-{i:012d}',website=f'https://practice{i}.example') for i in range(6)]
            src.write_text('\n'.join(json.dumps(x) for x in all_rows)+'\n')
            self.assertEqual(process([src],seen,out,2),(2,2))
            self.assertEqual(process([src],seen,out,2),(2,2))
            self.assertEqual(process([src],seen,out,2),(2,2))
            manifest=json.loads((p/'docs'/'nexora_dental_batches.json').read_text())
            self.assertEqual(len(manifest['batches']),3)
            for name in manifest['batches']:
                self.assertTrue((p/'docs'/'batches'/name).exists())
            self.assertEqual(process([src],seen,out,2),(0,2))
            self.assertEqual(len(json.loads((p/'docs'/'nexora_dental_batches.json').read_text())['batches']),3)

if __name__=='__main__': unittest.main()
