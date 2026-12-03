#!/usr/bin/env python3
"""Bounded official-site evidence research for NEXORA's existing GitHub archive.

Uses only source-listed HTTPS domains. Never guesses email addresses or grants
outreach eligibility. Evidence is published as duplicate-safe research-only
immutable CSV batches; WordPress must independently confirm page content.
"""
import argparse
import csv
import ipaddress
import json
import re
import socket
import ssl
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.robotparser import RobotFileParser
from discover import COLUMNS, archive_feed

UA = 'NEXORA-Research/2.0 (+public business contact evidence)'
ROLES = {'info','contact','hello','office','frontdesk','front-desk','reception','receptionist',
         'admin','administration','appointments','appointment','support','enquiries',
         'inquiries','mail','general','sales','booking','bookings','service','team'}
EMAIL_RE = re.compile(r'(?<![\w.+-])([A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,})(?![\w.-])',re.I)
LINK_RE = re.compile(r'<a\b[^>]*\bhref\s*=\s*["\']([^"\']+)["\']',re.I)
CONTACT_RE = re.compile(r'/(?:contact(?:-us)?|contact-info(?:rmation)?|get-in-touch|about(?:-us)?|office(?:s)?|locations?|appointments?|schedule-an-appointment)(?:/|\.(?:html?|php))?$',re.I)
HEADER = list(dict.fromkeys(COLUMNS + ['candidate_email','evidence_email','evidence_url']))
OPENER = build_opener(type('NoRedirect',(HTTPRedirectHandler,),{'redirect_request':lambda self,*args:None})())
HOST_LOCKS = {}
HOST_MAP_LOCK = threading.Lock()


def safe_url(url, host=None):
    if not isinstance(url,str) or len(url)>512:
        return False
    try:
        p=urlsplit(url)
        if p.scheme.lower()!='https' or not p.hostname or p.username or p.password or p.port or p.query or p.fragment:
            return False
        domain=p.hostname.lower().rstrip('.')
        if host and domain!=host:
            return False
        if not re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}',domain):
            return False
        if any(domain==x or domain.endswith('.'+x) for x in ('localhost','local','internal','example','test','invalid')):
            return False
        return True
    except (ValueError,TypeError):
        return False


def public_dns(host):
    try:
        answers=socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)
        return bool(answers) and all(ipaddress.ip_address(item[4][0]).is_global for item in answers)
    except (OSError, ValueError):
        return False


def request(url,host,max_bytes=130000):
    if not safe_url(url,host) or not public_dns(host):
        return 0,b'',url
    for _ in range(2):
        try:
            # Conservative pacing; the per-host lock below prevents simultaneous
            # research of duplicate business records at the same website.
            time.sleep(0.15)
            response=OPENER.open(Request(url,headers={'User-Agent':UA,'Accept':'text/html,text/plain'}),timeout=6)
        except HTTPError as exc:
            if exc.code in (301,302,303,307,308):
                nxt=urljoin(url,exc.headers.get('Location',''))
                if not safe_url(nxt,host):
                    return 0,b'',url
                url=nxt
                continue
            return exc.code,b'',url
        except (URLError,TimeoutError,ssl.SSLError,OSError):
            return 0,b'',url
        with response:
            code=response.status
            content_type=response.headers.get('Content-Type','').lower()
            if content_type and not any(t in content_type for t in ('text/html','text/plain','application/xhtml+xml')):
                return code,b'',url
            content=response.read(max_bytes+1)
            return (code, content if len(content)<=max_bytes else b'',url)
    return 0,b'',url


def get_robots(host):
    root='https://'+host+'/robots.txt'
    code,body,_=request(root,host,max_bytes=16000)
    if code in (404,410):
        return True
    if code!=200 or not body:
        return None
    robots=RobotFileParser()
    robots.parse(body.decode('utf-8','replace').splitlines())
    return robots


def allowed_robots(policy,url):
    return policy is True or (policy is not None and policy.can_fetch(UA,url))


def cloudflare_public_emails(html):
    """Decode addresses explicitly published in data-cfemail on the accessed HTML.
    This only translates a site's public email protection format; it never
    constructs an address by guessing a name/domain pair."""
    matches=re.findall(r'data-cfemail=["\']([0-9a-fA-F]{8,508})["\']',html)
    found=[]
    for encoded in matches:
        if len(encoded)%2:continue
        try:
            raw=bytes.fromhex(encoded)
            address=''.join(chr(x^raw[0]) for x in raw[1:]).lower()
        except (ValueError,IndexError):continue
        if len(address)<=254 and EMAIL_RE.fullmatch(address):
            found.append(address)
    return found


def role_emails(html,host):
    from html import unescape
    source=unescape(html)
    candidates=list(EMAIL_RE.findall(source))
    candidates.extend(cloudflare_public_emails(source))
    # Decode actual mailto links only; never manufacture addresses from URL noise.
    for hit in re.findall(r'mailto:([^"\'\s<>?#]+)',source,re.I):
        candidates.extend(EMAIL_RE.findall(unquote(hit)))
    found=set()
    for candidate in candidates:
        addr=candidate.lower().strip()
        local,_,domain=addr.partition('@')
        if domain==host.removeprefix('www.') and local in ROLES and len(addr)<=254:
            found.add(addr)
    return sorted(found)


def linked_contact_pages(html,current_url,host):
    from html import unescape
    found=[]
    for raw in LINK_RE.findall(html):
        link=unescape(raw).strip()
        if not link or link.startswith(('#','?')):
            continue
        url=urljoin(current_url,link)
        if safe_url(url,host) and CONTACT_RE.search(urlsplit(url).path) and url not in found:
            found.append(url)
        if len(found)>=3:
            break
    return found


def verify_one(row):
    site=str(row.get('website','')).rstrip('/')+'/'
    if not safe_url(site):
        return None
    host=urlsplit(site).hostname.lower()
    with HOST_MAP_LOCK:
        guard=HOST_LOCKS.setdefault(host,threading.Lock())
    with guard:
        return _verify_site(row,site,host)


def _verify_site(row,site,host):
    policy=get_robots(host)
    if not allowed_robots(policy,site):
        return None
    code,body,url=request(site,host)
    if code!=200 or not body or not allowed_robots(policy,url):
        return None
    html=body.decode('utf-8','replace')
    wanted=str(row.get('candidate_email','')).strip().lower()
    pages=[(url,html)]
    for linked in linked_contact_pages(html,url,host)[:3]:
        if not allowed_robots(policy,linked):
            continue
        status,content,final_url=request(linked,host)
        if status==200 and content and allowed_robots(policy,final_url):
            pages.append((final_url,content.decode('utf-8','replace')))
        if len(pages)>=4:
            break
    for page_url,page_html in pages:
        emails=role_emails(page_html,host)
        if not emails:
            continue
        choice=wanted if wanted in emails else emails[0]
        result={k:row.get(k,'') for k in HEADER}
        result['email']=''  # Always RESEARCH only, never send authorization.
        result['evidence_email']=choice
        result['evidence_url']=page_url
        return result
    return None


def candidate_priority(manifest_path,seen_path,limit=100):
    """Take newest explicit role-email candidates FIRST, not behind thousands
    of no-email listings. Never treat the candidate itself as verified. The
    standard archived cursor still processes all listings in due course."""
    if limit<1:return [],set()
    manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
    seen=set(seen_path.read_text(encoding='utf-8').splitlines()) if seen_path.exists() else set()
    selected=[];fresh=set()
    for name in reversed(manifest.get('batches',[])[-100:]):
        if not re.fullmatch(r'batch_[a-f0-9]{16}\.csv',name):continue
        p=manifest_path.parent/'batches'/name
        with p.open(newline='',encoding='utf-8') as f:
            reader=csv.DictReader(f)
            if 'evidence_email' in (reader.fieldnames or []):continue
            for row in reader:
                candidate=str(row.get('candidate_email','')).strip().lower()
                site=str(row.get('website','')).strip()
                if not candidate or not site:continue
                key=__import__('hashlib').sha256((row.get('source_url','')+'|'+site+'|'+candidate).encode('utf-8')).hexdigest()
                if key in seen or key in fresh:continue
                selected.append(row);fresh.add(key)
                if len(selected)>=limit:return selected,fresh
    return selected,fresh


def process_archives(manifest_path,cursor_path,max_check=360,workers=6,
                     priority_seen_path=None,priority=100):
    doc=json.loads(manifest_path.read_text(encoding='utf-8'))
    if doc.get('version')!=1 or not isinstance(doc.get('batches'),list):
        raise ValueError('Invalid source manifest')
    state=json.loads(cursor_path.read_text()) if cursor_path.exists() else {'batch_index':0,'row_offset':0}
    if priority_seen_path is None:
        priority_seen_path=cursor_path.parent/'contact_candidate_priority_seen.txt'
    priority_rows,priority_keys=candidate_priority(manifest_path,priority_seen_path,min(max_check,priority))
    i=max(0,int(state.get('batch_index',0)))
    j=max(0,int(state.get('row_offset',0)))
    work=[]
    names=doc['batches']
    normal_limit=max(0,max_check-len(priority_rows))
    while i<len(names) and len(work)<normal_limit:
        name=names[i]
        if not re.fullmatch(r'batch_[a-f0-9]{16}\.csv',name):
            raise ValueError('Invalid archive filename')
        path=manifest_path.parent/'batches'/name
        with path.open(newline='',encoding='utf-8') as f:
            reader=csv.DictReader(f)
            # Don't read our own evidence batches back into the verification queue.
            if 'evidence_email' in (reader.fieldnames or []):
                i+=1;j=0;continue
            rows=list(reader)
        while j<len(rows) and len(work)<normal_limit:
            work.append(rows[j]);j+=1
        if j>=len(rows):
            i+=1;j=0
    verified=[]
    # A high-priority candidate can also be at the normal sequential cursor.
    # Scan it once per run, but still advance the durable normal cursor.
    prior_keys={(r.get('source_url',''),r.get('website',''),r.get('candidate_email','')) for r in priority_rows}
    scan_rows=priority_rows+[r for r in work if (r.get('source_url',''),r.get('website',''),r.get('candidate_email','')) not in prior_keys]
    if scan_rows:
        with ThreadPoolExecutor(max_workers=min(8,max(1,workers))) as pool:
            for result in pool.map(verify_one,scan_rows):
                if result:verified.append(result)
    for pos in range(0,len(verified),400):
        part=verified[pos:pos+400]
        temp=manifest_path.parent/'evidence.new.csv'
        with temp.open('w',newline='',encoding='utf-8') as f:
            writer=csv.DictWriter(f,fieldnames=HEADER,extrasaction='ignore')
            writer.writeheader();writer.writerows(part)
        archive_feed(temp,manifest_path)
        temp.unlink()
    # Save priority receipts only after evidence batches were archived.
    if priority_keys:
        priority_seen_path.parent.mkdir(parents=True,exist_ok=True)
        prior=set(priority_seen_path.read_text(encoding='utf-8').splitlines()) if priority_seen_path.exists() else set()
        part=priority_seen_path.with_suffix('.tmp')
        part.write_text('\n'.join(sorted(prior|priority_keys))+'\n',encoding='utf-8')
        part.replace(priority_seen_path)
    cursor_path.parent.mkdir(parents=True,exist_ok=True)
    tmp=cursor_path.with_suffix('.tmp')
    tmp.write_text(json.dumps({'batch_index':i,'row_offset':j})+'\n',encoding='utf-8')
    tmp.replace(cursor_path)
    return {'checked':len(scan_rows),'priority_checked':len(priority_rows),'verified':len(verified),
            'cursor':f'{i}:{j}','manifest_batches':len(json.loads(manifest_path.read_text())['batches'])}


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--manifest',type=Path,default=Path('docs/nexora_dental_batches.json'))
    p.add_argument('--cursor',type=Path,default=Path('state/contact_evidence_cursor.json'))
    p.add_argument('--max-check',type=int,default=360)
    p.add_argument('--workers',type=int,default=6)
    p.add_argument('--priority',type=int,default=100)
    args=p.parse_args()
    if not 1<=args.max_check<=1200 or not 1<=args.workers<=8 or not 0<=args.priority<=200:
        p.error('Bounded max-check 1..1200; workers 1..8')
    if not args.manifest.exists():
        print('No archive yet; nothing to verify');return
    stats=process_archives(args.manifest,args.cursor,args.max_check,args.workers,priority=args.priority)
    print('NEXORA: source websites checked {checked} (priority candidates {priority_checked}), published on-domain role emails {verified}; archive {manifest_batches} batches; next source cursor {cursor}. All evidence is research-only.'.format(**stats))

if __name__=='__main__':main()
