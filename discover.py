#!/usr/bin/env python3
"""Bounded Overture Maps Places -> NEXORA RESEARCH CSV converter.

Does not verify contact emails or authorize outreach. Keeps a durable ledger
of place IDs in the repository to avoid repeatedly re-exporting old places.
"""
import argparse
import hashlib
import csv
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlparse

COLUMNS = ['business_name','industry','city','region','country','address','website','email','phone','source_url','source_name']
# Bounded metro extents for modest, sequential public-data downloads.
# xmin,ymin,xmax,ymax in WGS84; these are search extents, not verified addresses.
# Region-limited, bounded metro boxes; each run handles ONE region to control cost.
# All values are approximate longitude/latitude research extents, not addresses.
AREAS = {
    'austin': (-97.85,30.18,-97.63,30.42),
    'houston': (-95.56,29.62,-95.20,29.90),
    'dallas': (-96.97,32.66,-96.61,32.93),
    'san_antonio': (-98.66,29.33,-98.37,29.55),
    'fort_worth': (-97.46,32.66,-97.21,32.86),
    'new_york': (-74.12,40.60,-73.83,40.88),
    'los_angeles': (-118.45,33.93,-118.15,34.17),
    'chicago': (-87.85,41.75,-87.55,42.02),
    'miami': (-80.31,25.68,-80.12,25.86),
    'atlanta': (-84.55,33.65,-84.26,33.88),
    'phoenix': (-112.24,33.32,-111.92,33.62),
    'seattle': (-122.43,47.52,-122.23,47.74),
    'toronto': (-79.64,43.60,-79.20,43.85),
    'vancouver': (-123.24,49.20,-123.02,49.32),
    'montreal': (-73.74,45.44,-73.48,45.62),
    'london': (-0.27,51.43,0.05,51.60),
    'manchester': (-2.34,53.42,-2.13,53.56),
    'birmingham_uk': (-1.99,52.42,-1.79,52.54),
    'dublin': (-6.39,53.27,-6.15,53.41),
    'paris': (2.22,48.79,2.46,48.91),
    'berlin': (13.24,52.43,13.57,52.60),
    'amsterdam': (4.73,52.30,5.02,52.43),
    'madrid': (-3.82,40.33,-3.57,40.50),
}
# Country identifiers in Overture are ISO-3166-1 alpha-2.
COUNTRY_NAMES={'US':'United States','CA':'Canada','GB':'United Kingdom','IE':'Ireland','FR':'France','DE':'Germany','NL':'Netherlands','ES':'Spain'}

SOCIAL = ('facebook.com','instagram.com','yelp.com','google.com','linkedin.com','tiktok.com','linktr.ee')
# Research-only categories. Category-specific sending campaigns must be approved separately.
CATEGORIES = {
    'dental': ('dentist', 'dental', 'orthodont', 'periodont', 'endodont', 'prosthodont', 'oral_surgeon'),
    'real_estate': ('real_estate_agency', 'real_estate_agent', 'real_estate_broker', 'real_estate'),
    'accounting': ('accountant', 'accounting_firm', 'accounting', 'bookkeeper', 'tax_preparation'),
    'legal': ('law_firm', 'lawyer', 'attorney', 'legal_services'),
    'home_services': ('plumber', 'plumbing', 'hvac', 'heating_and_air_conditioning', 'roofing_contractor', 'electrician'),
}
INDUSTRY_LABELS = {'dental':'Dental practice', 'real_estate':'Real estate', 'accounting':'Accounting', 'legal':'Legal services', 'home_services':'Home services'}
# Keep match tokens conservative to avoid classifying unrelated businesses.


def get_category(obj):
    taxonomy = obj.get('taxonomy') or {}
    return str(taxonomy.get('primary') or obj.get('basic_category') or '').lower()

def relevant(obj, vertical='dental'):
    category = get_category(obj).replace(' ', '_').replace('-', '_')
    return any(category == term or category.startswith(term + '_') for term in CATEGORIES[vertical])

def official_site(obj):
    urls=[]
    for u in obj.get('websites') or []:
        if not isinstance(u, str):
            continue
        p=urlparse(u)
        domain=(p.hostname or '').lower()
        if p.scheme!='https' or not domain or '.' not in domain or any(domain==s or domain.endswith('.'+s) for s in SOCIAL):
            continue
        try:
            invalid_authority = bool(p.username or p.password or p.port)
        except ValueError:
            continue
        if invalid_authority or len(u)>500:
            continue
        urls.append('https://'+domain+'/')
    return urls[0] if len(set(urls))==1 else ''

def convert(obj, vertical='dental'):
    if not isinstance(obj, dict) or not relevant(obj, vertical):
        return None
    ident=str(obj.get('id') or '')
    if not re.fullmatch(r'[a-fA-F0-9-]{32,36}', ident):
        return None
    name=(obj.get('names') or {}).get('primary') or ''
    name=' '.join(str(name).split())
    if len(name)<4 or len(name)>190:
        return None
    addresses=obj.get('addresses') or []
    a=addresses[0] if addresses and isinstance(addresses[0],dict) else {}
    if (a.get('country') or '').upper() not in COUNTRY_NAMES:
        return None
    site=official_site(obj)
    if not site:
        return None
    region=str(a.get('region') or '').strip()
    city=str(a.get('locality') or '').strip()
    if not region or not city:
        return None
    # Never import Overture email as independently verified. NEXORA will
    # check permitted official contact pages separately.
    return {'business_name':name,'industry':INDUSTRY_LABELS[vertical],'city':city,
            'region':region,'country':COUNTRY_NAMES[(a.get('country') or '').upper()],'address':str(a.get('freeform') or '')[:255],
            'website':site,'email':'','phone':'',
            'source_url':'https://docs.overturemaps.org/guides/places/',
            'source_name':f'Overture Maps Places, place ID {ident}'}

def archive_feed(csv_path, manifest_path):
    """Publish immutable content-addressed batches and append-only index.

    Only called for a complete validated 1..500 row research-only CSV.
    Never silently replace/remove an archive; Git commits include archive+manifest.
    """
    content=csv_path.read_bytes()
    if len(content)>1048576:
        raise ValueError('Research batch exceeds WordPress 1 MiB bound')
    reader=list(csv.DictReader(content.decode('utf-8').splitlines()))
    if not 1<=len(reader)<=500 or any(r.get('email') or r.get('industry')!='Dental practice' for r in reader):
        raise ValueError('Batch must contain 1..500 research-only rows without email')
    name='batch_'+hashlib.sha256(content).hexdigest()[:16]+'.csv'
    batchdir=manifest_path.parent/'batches'
    batchdir.mkdir(parents=True,exist_ok=True)
    batch=batchdir/name
    if batch.exists() and batch.read_bytes()!=content:
        raise ValueError('Unexpected content digest collision')
    if not batch.exists():
        temp=batch.with_suffix('.tmp')
        temp.write_bytes(content)
        temp.replace(batch)
    if manifest_path.exists():
        manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
        if manifest.get('version')!=1 or not isinstance(manifest.get('batches'),list):
            raise ValueError('Unexpected research manifest schema')
        names=manifest['batches']
    else:
        names=[]
    if name not in names:
        if len(names)>=10000:
            raise ValueError('Manifest limit reached: rotate repository archive after coordinated upgrade')
        names.append(name)
        temp=manifest_path.with_suffix('.tmp')
        temp.write_text(json.dumps({'version':1,'batches':names},indent=2)+'\n',encoding='utf-8')
        temp.replace(manifest_path)
    return name

def process(input_files, seen_path, output, max_new, vertical='dental'):
    """Publish a bounded, fresh batch; never exceed NEXORA's 500-row limit.

    Retain the last nonempty feed when a run finds no new sites. WordPress
    deduplicates that old feed on its next daily retrieval.
    """
    previous=set()
    if seen_path.exists():
        previous={x.strip() for x in seen_path.read_text(encoding='utf-8').splitlines() if x.strip()}
    added=[]; pending=[]; run_unique=set(); website_keys=set()
    for input_file in input_files:
        with open(input_file,encoding='utf-8') as f:
            for line in f:
                if not line.strip():
                    continue
                try: obj=json.loads(line)
                except json.JSONDecodeError: continue
                ident=str(obj.get('id') or '')
                if ident in previous or ident in run_unique:
                    continue
                run_unique.add(ident)
                item=convert(obj, vertical)
                if item is None:
                    continue
                sitekey=item['website'].lower()
                if sitekey in website_keys:
                    # Don't consume this place ID: the same official site
                    # may later have better metadata, but never duplicate it
                    # in a single published feed.
                    continue
                website_keys.add(sitekey)
                added.append(item);pending.append(ident)
                if len(added)>=max_new: break
        if len(added)>=max_new:break
    output.parent.mkdir(parents=True,exist_ok=True)
    manifest_path=output.with_name('nexora_dental_batches.json')
    # Bootstrap current latest feed into the archive on the first upgraded run.
    # Earlier overwritten history cannot be recreated.
    if output.exists() and not manifest_path.exists():
        # Do not archive a prior non-dental CSV from the rotated multi-industry worker.
        old=list(csv.DictReader(output.open(newline='',encoding='utf-8')))
        if old and all(r.get('industry')=='Dental practice' and not r.get('email') for r in old):
            archive_feed(output,manifest_path)
        else:
            output.unlink()
    if added:
        # Only the newest batch is served. Cumulative feeds would exceed
        # the WordPress importer MAX_ROWS=500 after a few research cycles.
        temp=output.with_suffix('.new.csv')
        with temp.open('w',newline='',encoding='utf-8') as f:
            w=csv.DictWriter(f,fieldnames=COLUMNS,extrasaction='ignore');w.writeheader();w.writerows(added)
        temp.replace(output)
        archive_feed(output,manifest_path)
        seen_path.parent.mkdir(parents=True,exist_ok=True)
        tmpseen=seen_path.with_suffix('.new.txt')
        tmpseen.write_text('\n'.join(sorted(previous.union(pending)))+'\n',encoding='utf-8')
        tmpseen.replace(seen_path)
    elif not output.exists():
        # A first run with no valid candidates should not publish a feed.
        return 0,0
    with output.open(newline='',encoding='utf-8') as f:
        total=sum(1 for _ in csv.DictReader(f))
    return len(added),total

def get_geojson(area, destination):
    if area not in AREAS: raise ValueError('Unsupported configured area')
    bounds=','.join(str(v) for v in AREAS[area])
    subprocess.run(['overturemaps','download','--no-stac','--bbox='+bounds,'-f','geojson','--type=place','-o',str(destination)],check=True,timeout=1500)
    # Overture CLI emits a GeoJSON FeatureCollection; convert it to JSONL.
    parsed=json.loads(destination.read_text(encoding='utf-8'))
    out=destination.with_suffix('.jsonl')
    with open(out,'w',encoding='utf-8') as f:
        for feature in parsed.get('features',[]):
            p=feature.get('properties') or {}
            if 'id' not in p and feature.get('id'):
                p['id']=feature['id']
            f.write(json.dumps(p,ensure_ascii=False)+'\n')
    return out

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--input-jsonl',nargs='*',default=[])
    p.add_argument('--area',choices=sorted(AREAS),default='austin')
    p.add_argument('--category',choices=['dental'],default='dental')
    p.add_argument('--output',type=Path,default=Path('docs/nexora_dental_research.csv'))
    p.add_argument('--seen',type=Path,default=Path('state/overture_seen_ids.txt'))
    p.add_argument('--max-new',type=int,default=500)
    args=p.parse_args()
    if args.max_new<1 or args.max_new>500: p.error('--max-new must be between 1 and 500')
    if args.input_jsonl:
        sources=[Path(f) for f in args.input_jsonl]
        count,total=process(sources,args.seen,args.output,args.max_new,args.category)
    else:
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'places.geojson'
            src=get_geojson(args.area,path)
            count,total=process([src],args.seen,args.output,args.max_new,args.category)
    print(f'Category: {args.category}; new research businesses: {count}; published feed rows: {total}; no outreach eligibility inferred')

if __name__=='__main__':main()
