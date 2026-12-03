#!/usr/bin/env python3
"""Second, independent NEXORA dental contact source: OSM with explicit role-email tags.

One small regional Overpass query per invocation, no API keys, no guessed addresses,
no automatic outreach permissions. OSM records are licensed ODbL 1.0; each row
retains its original OSM URL, provider name and proof-candidate email. Only
same-domain HTTPS practice sites are considered. WordPress separately checks the
published address on the official site before starting its normal approval path.
"""
import argparse
import csv
import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from discover import COLUMNS, archive_feed
import discover_multi  # adds only vetted US bounding boxes to discover.AREAS
from discover import AREAS

PROVIDER='OpenStreetMap contributors'
RIGHTS='Open Database License (ODbL) 1.0; © OpenStreetMap contributors'
LICENSE_URL='https://www.openstreetmap.org/copyright'
OVERPASS='https://overpass-api.de/api/interpreter'
UA='NEXORAResearch/2.0 (public business data; https://github.com/christycharles78-cloud/nexora-research-feed)'
FIELDS=list(dict.fromkeys(COLUMNS+['candidate_email']))
ROLES={'info','contact','office','frontdesk','front-desk','reception','hello','admin',
       'administration','appointments','appointment','enquiries','inquiries','general',
       'support','mail','booking','bookings','schedule','scheduling','patientcare',
       'customerservice','sales','service','team'}
# OSM coordinates are only queries, NOT verified mailing addresses. Limit to the
# US areas already defined by the research worker; other areas stay out of scope.
STATE_BY_AREA={
 'austin':'TX','houston':'TX','dallas':'TX','san_antonio':'TX','fort_worth':'TX',
 'el_paso':'TX','corpus_christi':'TX','plano':'TX','arlington_tx':'TX',
 'miami':'FL','tampa':'FL','orlando':'FL','jacksonville':'FL','fort_lauderdale':'FL',
 'fort_myers':'FL','denver':'CO','colorado_springs':'CO','boulder':'CO',
 'los_angeles':'CA','san_diego':'CA','san_francisco':'CA','sacramento':'CA',
 'san_jose':'CA','fresno':'CA',
 'new_york':'NY','chicago':'IL','atlanta':'GA','phoenix':'AZ','seattle':'WA'
}
EXCLUDED={'facebook.com','instagram.com','yelp.com','google.com','linkedin.com',
          'tiktok.com','linktr.ee','openstreetmap.org','example.com'}
EMAIL=re.compile(r'^[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}$')

def official_site(s):
    if not isinstance(s,str) or len(s)>500 or ';' in s or ' ' in s:
        return ''
    try:
        p=urllib.parse.urlsplit(s)
        domain=(p.hostname or '').lower().rstrip('.')
        if p.scheme!='https' or p.username or p.password or p.port or p.fragment or p.query:
            return ''
        if not re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}',domain):
            return ''
        if any(domain==bad or domain.endswith('.'+bad) for bad in EXCLUDED):
            return ''
        return 'https://'+domain+'/'
    except (TypeError,ValueError):
        return ''

def email_candidate(tags,site):
    domain=urllib.parse.urlsplit(site).hostname.removeprefix('www.')
    candidates=[]
    for field in ('contact:email','email'):
        raw=tags.get(field,'')
        if not isinstance(raw,str):continue
        for address in raw.split(';')[:3]:
            address=address.strip().lower()
            if EMAIL.fullmatch(address):
                local,_,mail_domain=address.partition('@')
                if mail_domain==domain and local in ROLES:
                    candidates.append(address)
    return sorted(set(candidates))[0] if candidates else ''

def convert(element,area):
    if area not in STATE_BY_AREA or not isinstance(element,dict):return None
    kind=element.get('type');ident=element.get('id')
    if kind not in ('node','way','relation') or not isinstance(ident,int) or ident<1:return None
    tags=element.get('tags') or {}
    if not isinstance(tags,dict):return None
    if tags.get('amenity')!='dentist' and tags.get('healthcare')!='dentist':return None
    name=' '.join(str(tags.get('name') or '').split())
    if not 4<=len(name)<=180:return None
    site=official_site(tags.get('contact:website') or tags.get('website'))
    if not site:return None
    candidate=email_candidate(tags,site)
    if not candidate:return None  # email-bearing businesses, not more empty listings
    region=STATE_BY_AREA[area]
    city=' '.join(str(tags.get('addr:city') or area.replace('_tx','').replace('_',' ').title()).split())[:100]
    if not city:return None
    street=' '.join(str(tags.get('addr:street') or '').split())[:150]
    number=' '.join(str(tags.get('addr:housenumber') or '').split())[:25]
    address=(' '.join(x for x in (number,street) if x))[:240]
    source=f'https://www.openstreetmap.org/{kind}/{ident}'
    return {'business_name':name,'industry':'Dental practice','city':city,'region':'US-'+region,
            'country':'United States','address':address,'website':site,'email':'','phone':'',
            'source_url':source,'source_name':PROVIDER,'candidate_email':candidate}

def query(area):
    if area not in STATE_BY_AREA or area not in AREAS:raise ValueError('Unapproved US region')
    west,south,east,north=AREAS[area]
    bbox=','.join(map(str,(south,west,north,east)))
    # Only dental practices with an explicitly tagged email, minimizing API load.
    return ('[out:json][timeout:25];('
            'nwr["amenity"="dentist"]["email"]('+bbox+');'
            'nwr["amenity"="dentist"]["contact:email"]('+bbox+');'
            'nwr["healthcare"="dentist"]["email"]('+bbox+');'
            'nwr["healthcare"="dentist"]["contact:email"]('+bbox+');'
            ');out body 250;')

def fetch(area):
    data=urllib.parse.urlencode({'data':query(area)}).encode('utf-8')
    request=urllib.request.Request(OVERPASS,data=data,headers={
        'User-Agent':UA,'Accept':'application/json','Content-Type':'application/x-www-form-urlencoded'},method='POST')
    with urllib.request.urlopen(request,timeout=35) as response:
        if response.status!=200:raise RuntimeError('Overpass HTTP '+str(response.status))
        raw=response.read(850000)
        if len(raw)>=850000:raise ValueError('Oversize Overpass reply; refusing truncated data')
    parsed=json.loads(raw)
    elements=parsed.get('elements')
    if not isinstance(elements,list):raise ValueError('Unexpected Overpass data')
    return elements[:500]

def load_known(manifest):
    seen=set()
    if not manifest.exists():return seen
    m=json.loads(manifest.read_text(encoding='utf-8'))
    for name in m.get('batches',[])[-24:]:
        if not re.fullmatch(r'batch_[a-f0-9]{16}\.csv',name):continue
        file=manifest.parent/'batches'/name
        if not file.exists():continue
        with file.open(newline='',encoding='utf-8') as f:
            for row in csv.DictReader(f):
                seen.add((str(row.get('business_name','')).strip().lower(),
                    str(row.get('website','')).strip().lower()))
    return seen

def save(elements,area,feed,seen_path,max_new=120):
    previously=set(seen_path.read_text(encoding='utf-8').splitlines()) if seen_path.exists() else set()
    existing=load_known(feed.with_name('nexora_dental_batches.json'))
    gathered=[];new_ids=[];unique=set()
    for element in elements:
        row=convert(element,area)
        if row is None:continue
        eid=f'{element["type"]}:{element["id"]}'
        key=(row['business_name'].lower(),row['website'].lower())
        if eid in previously or key in existing or key in unique:continue
        unique.add(key);gathered.append(row);new_ids.append(eid)
        if len(gathered)>=max_new:break
    if not gathered:return {'new':0,'checked':len(elements),'retained':len(previously)}
    feed.parent.mkdir(parents=True,exist_ok=True)
    temp=feed.with_suffix('.new.csv')
    with temp.open('w',newline='',encoding='utf-8') as f:
        writer=csv.DictWriter(f,fieldnames=FIELDS,extrasaction='ignore');writer.writeheader();writer.writerows(gathered)
    # Archive first, then publish rotating latest feed and durable seen IDs.
    archive_feed(temp,feed.with_name('nexora_dental_batches.json'))
    temp.replace(feed)
    seen_path.parent.mkdir(parents=True,exist_ok=True)
    tmp=seen_path.with_suffix('.new.txt')
    tmp.write_text('\n'.join(sorted(previously.union(new_ids)))+'\n',encoding='utf-8')
    tmp.replace(seen_path)
    return {'new':len(gathered),'checked':len(elements),'retained':len(previously)+len(new_ids)}

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--output',type=Path,default=Path('docs/nexora_dental_research.csv'))
    p.add_argument('--seen',type=Path,default=Path('state/osm_seen_ids.txt'))
    p.add_argument('--cursor',type=Path,default=Path('state/osm_area_cursor.txt'))
    p.add_argument('--max-new',type=int,default=120)
    args=p.parse_args()
    if not 1<=args.max_new<=120:p.error('maximum 120 contact-bearing rows')
    areas=sorted(STATE_BY_AREA)
    index=int(args.cursor.read_text().strip()) if args.cursor.exists() and args.cursor.read_text().strip().isdigit() else 0
    area=areas[index%len(areas)]
    try:
        data=fetch(area)
    except (urllib.error.URLError,urllib.error.HTTPError,TimeoutError,RuntimeError,ValueError) as exc:
        print('OSM supplemental source unavailable for '+area+': '+type(exc).__name__+'. Existing research unchanged.')
        return
    stats=save(data,area,args.output,args.seen,args.max_new)
    args.cursor.parent.mkdir(parents=True,exist_ok=True)
    args.cursor.write_text(str(index+1)+'\n',encoding='utf-8')
    print('OSM supplemental dental source: '+area+'; explicit role-address candidates '+str(stats['new'])+
          '; OSM elements inspected '+str(stats['checked'])+'; no contacts approved or sent. '+
          'Data © OpenStreetMap contributors, ODbL 1.0.')

if __name__=='__main__':main()
