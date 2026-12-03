#!/usr/bin/env python3
"""Report verified NEW email yield, not just counts of discovered businesses.

Computes metrics across append-only research evidence; counts unique published
on-domain role addresses, and includes new-since-prior-run deltas. This script
never approves an email or changes WordPress recipient eligibility.
"""
import csv
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

BATCH=re.compile(r'^batch_[a-f0-9]{16}\.csv$')

def calculate(manifest,previous=None):
    doc=json.loads(Path(manifest).read_text(encoding='utf-8'))
    sites=set();emails=set();records=0;claimed=0;invalid=0
    for name in doc['batches']:
        if not BATCH.fullmatch(name):raise ValueError('Invalid batch name')
        p=Path(manifest).parent/'batches'/name
        with p.open(newline='',encoding='utf-8') as f:
            for row in csv.DictReader(f):
                if row.get('evidence_email'):
                    claimed+=1
                    email=row['evidence_email'].strip().lower()
                    site=(urlsplit(row.get('website','')).hostname or '').lower().removeprefix('www.')
                    at_domain=email.partition('@')[2]
                    if at_domain==site and email.count('@')==1 and len(email)<255:
                        emails.add(hashlib.sha256(email.encode()).hexdigest())
                    else:invalid+=1
                else:
                    records+=1
                    site=(urlsplit(row.get('website','')).hostname or '').lower().removeprefix('www.')
                    if site:sites.add(site)
    oldset=set((previous or {}).get('email_digests',[]))
    payload={'timestamp_utc':datetime.now(timezone.utc).isoformat(),
             'research_business_rows':records,'unique_research_domains':len(sites),
             'published_email_evidence_rows':claimed,'unique_verified_email_count':len(emails),
             'new_unique_email_since_previous_run':(len(emails-oldset) if previous is not None else None),
             'historical_baseline_initialized':previous is None,
             'invalid_or_off_domain_evidence_rows':invalid,
             'pipeline_note':'Research-only: WordPress must verify source and eligibility'}
    return payload,sorted(emails)

def main():
    manifest=Path('docs/nexora_dental_batches.json')
    out=Path('docs/research_supply_status.json')
    ledger=Path('state/research_email_digests.json')
    if not manifest.exists():
        print('No research archive yet');return
    try:prev=json.loads(ledger.read_text()) if ledger.exists() else None
    except (OSError,ValueError):prev=None
    payload,digests=calculate(manifest,prev)
    out.write_text(json.dumps(payload,indent=2)+'\n',encoding='utf-8')
    ledger.parent.mkdir(parents=True,exist_ok=True)
    ledger.write_text(json.dumps({'email_digests':digests})+'\n',encoding='utf-8')
    print('SUPPLY YIELD',json.dumps(payload,sort_keys=True))

if __name__=='__main__':main()
