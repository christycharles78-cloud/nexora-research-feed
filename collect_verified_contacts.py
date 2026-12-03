#!/usr/bin/env python3
"""NEXORA immutable verified-contact CSV archive (research-only candidates).

Converts previously published official-site email EVIDENCE into NEXORA's exact
CSV-intake columns. No network, address guessing, approval, SMTP or contact-form
submission. Existing WordPress campaign policy independently verifies the
published address after import. Commit docs/ and state/ as normal.
"""
import argparse
import csv
import hashlib
import io
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

CSV_FIELDS = ['business_name','industry','city','region','country','address','website',
              'email','phone','source_url','source_name','evidence_url','source_rights']
ROLE = {'info','contact','office','frontdesk','front-desk','reception','hello','admin',
        'appointments','appointment','inquiries','enquiries','general','support',
        'team','mail','booking','bookings','schedule','scheduling','patientcare','customerservice'}
NAME_RE = re.compile(r'^batch_[0-9a-f]{16}\.csv$')
EMAIL_RE = re.compile(r'^[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,63}$', re.I)


def host(url):
    if not isinstance(url,str) or len(url)>512:
        return ''
    try:
        parts=urlsplit(url)
        if (parts.scheme!='https' or not parts.hostname or parts.username or parts.password
                or parts.port or parts.query or parts.fragment):
            return ''
        name=parts.hostname.lower().rstrip('.')
        if name.startswith('www.'):
            name=name[4:]
        if not re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}',name):
            return ''
        return name
    except (TypeError,ValueError):
        return ''


def candidate(record):
    if not isinstance(record,dict):
        return None
    country=str(record.get('country','')).strip().lower()
    if country not in ('united states','us','usa','united states of america'):
        return None
    if str(record.get('industry','')).strip().lower() not in ('dental practice','dental practices','dentist','dental clinic','dental clinics'):
        return None
    website=str(record.get('website','')).strip()
    evidence=str(record.get('evidence_url','')).strip()
    email=str(record.get('evidence_email','')).strip().lower()
    domain=host(website)
    if not domain or domain!=host(evidence) or not EMAIL_RE.fullmatch(email):
        return None
    local,maildomain=email.split('@',1)
    if maildomain!=domain or local not in ROLE:
        return None
    business=str(record.get('business_name','')).strip()
    if not business or len(business)>180:
        return None
    row={field: str(record.get(field,'')).strip() for field in CSV_FIELDS}
    row['email']=email
    row['source_url']=evidence
    row['evidence_url']=evidence
    row['source_name']='Official business website'
    source=str(record.get('source_name','')).lower()
    row['source_rights']='OpenStreetMap ODbL 1.0' if 'openstreetmap' in source else 'Overture Maps Places ODbL 1.0'
    return row


def load_manifest(path):
    if not path.exists():
        return []
    data=json.loads(path.read_text(encoding='utf-8'))
    if data.get('version')!=1 or not isinstance(data.get('batches'),list):
        raise ValueError('Invalid input manifest')
    return data['batches']


def csv_blob(rows):
    buffer=io.StringIO(newline='')
    writer=csv.DictWriter(buffer,fieldnames=CSV_FIELDS,extrasaction='ignore',lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode('utf-8')


def build(source_manifest,output_dir,output_manifest,ledger_path,max_per_batch=500):
    if max_per_batch<1 or max_per_batch>500:
        raise ValueError('Batch size must be from 1 to 500')
    sources=load_manifest(source_manifest)
    if output_manifest.exists():
        manifest=json.loads(output_manifest.read_text(encoding='utf-8'))
        if manifest.get('version')!=1 or not isinstance(manifest.get('batches'),list):
            raise ValueError('Invalid existing bulk manifest')
    else:
        manifest={'version':1,'batches':[]}
    ledger=json.loads(ledger_path.read_text(encoding='utf-8')) if ledger_path.exists() else {'seen_emails':[]}
    seen=set(ledger.get('seen_emails',[]))
    new=[]
    for name in sources:
        if isinstance(name,dict):
            name=name.get('filename','')
        if not NAME_RE.fullmatch(str(name)):
            raise ValueError('Unsafe source batch filename')
        file=source_manifest.parent/'batches'/str(name)
        if not file.is_file() or file.stat().st_size>1048576:
            raise ValueError('Missing or oversized input batch: '+str(name))
        if not hashlib.sha256(file.read_bytes()).hexdigest().startswith(str(name)[6:22]):
            raise ValueError('Input archive checksum mismatch: '+str(name))
        with file.open(newline='',encoding='utf-8-sig') as f:
            reader=csv.DictReader(f)
            if 'evidence_email' not in (reader.fieldnames or []) or 'evidence_url' not in (reader.fieldnames or []):
                continue
            for raw in reader:
                row=candidate(raw)
                if row and row['email'] not in seen:
                    new.append(row)
                    seen.add(row['email'])
    output_dir.mkdir(parents=True,exist_ok=True)
    n=0
    # Immutable batches are appended, NEVER rewritten. The source ledger
    # prevents re-exporting addresses if old evidence batches repeat.
    for index in range(0,len(new),max_per_batch):
        rows=new[index:index+max_per_batch]
        blob=csv_blob(rows)
        if len(blob)>3145728:
            raise ValueError('Output CSV exceeds 3MiB WordPress intake limit')
        digest=hashlib.sha256(blob).hexdigest()
        name='batch_'+digest[:16]+'.csv'
        outfile=output_dir/name
        if outfile.exists() and outfile.read_bytes()!=blob:
            raise ValueError('Immutable batch file differs')
        outfile.write_bytes(blob)
        if not any(v.get('filename')==name for v in manifest['batches']):
            manifest['batches'].append({'filename':name,'sha256':digest,'rows':len(rows)})
        n+=len(rows)
    # Atomic publication locally; GitHub Actions commits both in one commit.
    output_manifest.parent.mkdir(parents=True,exist_ok=True)
    ledger_path.parent.mkdir(parents=True,exist_ok=True)
    mtmp=output_manifest.with_suffix('.tmp')
    mtmp.write_text(json.dumps(manifest,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    mtmp.replace(output_manifest)
    ltmp=ledger_path.with_suffix('.tmp')
    ltmp.write_text(json.dumps({'seen_emails':sorted(seen)},indent=2)+'\n',encoding='utf-8')
    ltmp.replace(ledger_path)
    return {'new_candidates':n,'total_batches':len(manifest['batches']),'total_exported_emails':len(seen)}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,default=Path('docs/nexora_dental_batches.json'))
    p.add_argument('--output-dir',type=Path,default=Path('docs/bulk_contacts'))
    p.add_argument('--output-manifest',type=Path,default=Path('docs/nexora_bulk_contacts.json'))
    p.add_argument('--ledger',type=Path,default=Path('state/bulk_contacts_seen.json'))
    p.add_argument('--batch-size',type=int,default=500)
    a=p.parse_args()
    result=build(a.source,a.output_dir,a.output_manifest,a.ledger,a.batch_size)
    print('NEXORA bulk verified-contact CSV: '+json.dumps(result,sort_keys=True))
    print('RESEARCH CANDIDATES ONLY: WordPress still independently verifies evidence and applies existing enrollment/stop policy.')

if __name__=='__main__':main()
