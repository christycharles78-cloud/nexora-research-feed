#!/usr/bin/env python3
"""Optional, real-site old-versus-new evidence check (500 distinct websites).

Runs only when manually requested in GitHub Actions. Uses the *same sites*,
compliant robots checks and no lead sending. Persists aggregate counts only;
not a substitute for SMTP/inbox delivery or WordPress eligibility measurements.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

import enrich_verified as modern

LEGACY_ROLES={'info','contact','hello','office','frontdesk','front-desk','reception','receptionist',
 'admin','administration','appointments','appointment','support','enquiries','inquiries','mail',
 'general','sales','booking','bookings','service','team'}
LEGACY_LINK = re.compile(r'/(?:contact(?:-us)?|contact-info(?:rmation)?|get-in-touch|about(?:-us)?|office(?:s)?|locations?|appointments?|schedule-an-appointment)(?:/|\.(?:html?|php))?$',re.I)


def legacy_email(html,host):
    from html import unescape
    from urllib.parse import unquote
    source=unescape(html)
    hits=modern.EMAIL_RE.findall(source)
    hits.extend(modern.cloudflare_public_emails(source))
    for part in re.findall(r'mailto:([^"\'\s<>?#]+)',source,re.I):
        hits.extend(modern.EMAIL_RE.findall(unquote(part)))
    return any(v.lower().partition('@')[0] in LEGACY_ROLES and
               v.lower().partition('@')[2]==host.removeprefix('www.') for v in hits)


def legacy_verify(row):
    from urllib.parse import urljoin
    website=str(row.get('website','')).rstrip('/')+'/'
    if not modern.safe_url(website):return False
    host=urlsplit(website).hostname.lower()
    policy=modern.get_robots(host)
    if not modern.allowed_robots(policy,website):return False
    status,body,url=modern.request(website,host)
    if status!=200 or not body or not modern.allowed_robots(policy,url):return False
    html=body.decode('utf-8','replace')
    if legacy_email(html,host):return True
    links=[v for v in modern.linked_contact_pages(html,url,host) if LEGACY_LINK.search(urlsplit(v).path)][:3]
    for link in links:
        if not modern.allowed_robots(policy,link):continue
        status,data,final=modern.request(link,host)
        if status==200 and data and modern.allowed_robots(policy,final):
            if legacy_email(data.decode('utf-8','replace'),host):return True
    return False


def collect_sites(manifest,max_sites):
    doc=json.loads(Path(manifest).read_text(encoding='utf-8'))
    seen=set();sites=[]
    for name in reversed(doc.get('batches',[])):
        if not re.fullmatch(r'batch_[0-9a-f]{16}\.csv',name):continue
        p=Path(manifest).parent/'batches'/name
        with p.open(newline='',encoding='utf-8') as stream:
            for row in csv.DictReader(stream):
                website=str(row.get('website','')).rstrip('/')+'/'
                if (row.get('evidence_email') or not modern.safe_url(website)):
                    continue
                host=urlsplit(website).hostname.lower().removeprefix('www.')
                if host in seen:continue
                seen.add(host);sites.append(row)
                if len(sites)>=max_sites:return sites
    return sites


def compare(row):
    # Both versions request the same host in separate bounded passes.
    try:was=legacy_verify(row)
    except Exception:was=False
    try:new=modern.verify_one(row) is not None
    except Exception:new=False
    return was,new


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--manifest',type=Path,default=Path('docs/nexora_dental_batches.json'))
    p.add_argument('--output',type=Path,default=Path('docs/texas_extractor_benchmark.json'))
    p.add_argument('--sample',type=int,default=500)
    p.add_argument('--workers',type=int,default=6)
    a=p.parse_args(argv)
    if not 1<=a.sample<=500 or not 1<=a.workers<=8:p.error('sample 1..500 workers 1..8')
    rows=collect_sites(a.manifest,a.sample)
    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        outcomes=list(pool.map(compare,rows))
    old=sum(o for o,_ in outcomes);new=sum(n for _,n in outcomes)
    data={'sites_tested':len(outcomes),'old_sites_with_on_domain_role_email':old,
          'new_sites_with_on_domain_role_email':new,
          'new_only':sum(n and not o for o,n in outcomes),
          'old_only':sum(o and not n for o,n in outcomes),
          'method':'Same site list, independent permitted HTTPS fetches; outcomes may change across requests',
          'not_send_authorization':True}
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')
    print('OLD vs NEW evidence, real sites:',data)

if __name__=='__main__':main()
