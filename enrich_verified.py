#!/usr/bin/env python3
"""Bounded official-site evidence research for NEXORA's existing GitHub archive.

Uses only source-listed HTTPS domains. Never guesses email addresses or grants
outreach eligibility. Evidence is published as duplicate-safe research-only
immutable CSV batches; WordPress must independently confirm page content.
"""
import argparse
import csv
import http.client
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
         'inquiries','mail','general','sales','booking','bookings','service','team',
         'scheduling','schedule','patientcare','customerservice','frontoffice',
         'newpatients','newpatient','patientservices','careteam'}
EMAIL_RE = re.compile(r'(?<![\w.+-])([A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,})(?![\w.-])',re.I)
LINK_RE = re.compile(r'<a\b[^>]*?\bhref\s*=\s*(?:"([^"]+)"|\'([^\']+)\'|([^\s>]+))',re.I)
CONTACT_RE = re.compile(r'/(?:contact(?:-[a-z0-9-]+)?|contact-info(?:rmation)?|get-in-touch|about(?:-[a-z0-9-]+)?|office(?:s)?|locations?|meet-(?:the-)?team|our-team|team|staff|doctors?|dentists?|appointments?|schedule-an-appointment|request-an-appointment|request-appointment|new-patients?|patient-contact|front-desk)(?:/(?:[a-z0-9-]{1,65}))?(?:/|\.(?:html?|php))?$',re.I)
HEADER = list(dict.fromkeys(COLUMNS + ['candidate_email','evidence_email','evidence_url']))
OPENER = build_opener(type('NoRedirect',(HTTPRedirectHandler,),{'redirect_request':lambda self,*args:None})())
HOST_LOCKS = {}
HOST_MAP_LOCK = threading.Lock()
ROBOTS_CACHE = {}  # process-local only: no persistent robots-policy assumptions
TRANSIENT_HOSTS = set()  # host suffixes with inconclusive DNS, 429/5xx, or HTTPS timeouts
TRANSIENT_LOCK = threading.Lock()


def mark_transient(host):
    if not host:return
    with TRANSIENT_LOCK:
        TRANSIENT_HOSTS.add(host.lower().removeprefix('www.'))



def same_site_hosts(a,b):
    """Only allow canonical apex/www variants; never cross to an unrelated host."""
    aa=str(a).lower().rstrip('.');bb=str(b).lower().rstrip('.')
    return aa==bb or (aa.removeprefix('www.')==bb.removeprefix('www.') and
                       (aa.startswith('www.') or bb.startswith('www.')))

def safe_url(url, host=None):
    if not isinstance(url,str) or len(url)>512:
        return False
    try:
        p=urlsplit(url)
        if p.scheme.lower()!='https' or not p.hostname or p.username or p.password or p.port or p.query or p.fragment:
            return False
        domain=p.hostname.lower().rstrip('.')
        if host and not same_site_hosts(domain,host):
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
    if not safe_url(url,host):
        return 0,b'',url
    if not public_dns(urlsplit(url).hostname):
        # A transient DNS failure must not exhaust a previously unseen office.
        mark_transient(host)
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
            if exc.code in (408,425,429) or exc.code>=500:
                mark_transient(host)
            return exc.code,b'',url
        except (URLError,TimeoutError,ssl.SSLError,OSError):
            mark_transient(host)
            return 0,b'',url
        try:
            # Sites may time out *after* response headers, during chunked
            # body reads. One slow website must not abort the entire workflow.
            with response:
                code=response.status
                content_type=response.headers.get('Content-Type','').lower()
                if content_type and not any(t in content_type for t in ('text/html','text/plain','application/xhtml+xml')):
                    return code,b'',url
                content=response.read(max_bytes+1)
                return (code, content if len(content)<=max_bytes else b'',url)
        except (URLError, TimeoutError, ssl.SSLError, OSError, http.client.HTTPException):
            mark_transient(host)
            return 0,b'',url
    return 0,b'',url


def get_robots(host):
    # Concurrent records for one office chain share a single process-local
    # robots policy. A new GitHub run always retrieves policy afresh.
    with HOST_MAP_LOCK:
        if host in ROBOTS_CACHE:return ROBOTS_CACHE[host]
    root='https://'+host+'/robots.txt'
    code,body,_=request(root,host,max_bytes=16000)
    result=None
    if code in (404,410):result=True
    elif code==200 and body:
        result=RobotFileParser()
        result.parse(body.decode('utf-8','replace').splitlines())
    with HOST_MAP_LOCK:ROBOTS_CACHE[host]=result
    return result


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


def jsonld_role_emails(html):
    """Addresses explicitly published in structured data on the accessed page.

    Bound sizes and depth; never synthesize addresses. Handles JSON escapes that
    a raw HTML email regex would miss. On-domain role checks remain downstream.
    """
    out=[]
    for raw in re.findall(r'<script\b[^>]*type=[\"\']application/ld\+json[\"\'][^>]*>(.*?)</script\s*>',html,re.I|re.S)[:12]:
        try:payload=json.loads(raw.strip())
        except (ValueError,TypeError):continue
        stack=[(payload,0)]
        while stack:
            node,depth=stack.pop()
            if depth>7:continue
            if isinstance(node,dict):
                for key,value in node.items():
                    if key.lower()=='email':
                        if isinstance(value,str):out.append(value)
                        elif isinstance(value,list):out.extend(v for v in value if isinstance(v,str))
                    elif isinstance(value,(dict,list)):stack.append((value,depth+1))
            elif isinstance(node,list):
                stack.extend((v,depth+1) for v in node[:40])
    return out[:100]


def role_emails(html,host):
    from html import unescape
    source=unescape(html)
    candidates=list(EMAIL_RE.findall(source))
    candidates.extend(cloudflare_public_emails(source))
    candidates.extend(jsonld_role_emails(source))
    # Only decode explicitly displayed role [at] website-domain text, never
    # manufacture a possible email from a business name or arbitrary username.
    domain=host.removeprefix('www.')
    displayed_domain=re.escape(domain).replace(r'\.',r'(?:\.|\s*\[dot\]\s*|\s*\(dot\)\s*)')
    for role in ROLES:
        expression=(r'(?<![a-z0-9._%+\-])'+re.escape(role)+
                    r'\s*(?:\[at\]|\(at\)|\s+at\s+)\s*'+displayed_domain+
                    r'(?![a-z0-9-]|\.[a-z0-9])')
        if re.search(expression,source,re.I):
            candidates.append(role+'@'+domain)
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
        link=unescape(next((v for v in raw if v), '')).strip()
        if not link or link.startswith(('#','?')):
            continue
        url=urljoin(current_url,link)
        if safe_url(url,host) and CONTACT_RE.search(urlsplit(url).path) and url not in found:
            found.append(url)
        if len(found)>=8:
            break
    return found


def sitemap_contact_pages(site,host,policy):
    """Discover contact URLs published in an allowed first-party sitemap.

    Many WordPress practice sites expose only a sitemap INDEX, with contact URLs
    inside the pages child. Visit at most one root + two index children (or one
    alternate root), robots-permitting, never crossing to another organization.
    No guessed page URLs, general site crawling, or extra email authority.
    """
    from html import unescape
    roots=['https://'+host+'/sitemap.xml','https://'+host+'/wp-sitemap.xml']
    found=[]; visited=set(); children=[]
    for url in roots:
        if url in visited or not allowed_robots(policy,url):continue
        visited.add(url)
        code,data,final=request(url,host,max_bytes=90000)
        if code!=200 or not data or not allowed_robots(policy,final):continue
        xml=data.decode('utf-8','replace')
        locs=[unescape(v).strip() for v in re.findall(r'<loc\s*>\s*([^<]{1,512})\s*</loc\s*>',xml,re.I)]
        for link in locs[:150]:
            if not safe_url(link,host) or not allowed_robots(policy,link):continue
            if CONTACT_RE.search(urlsplit(link).path) and link not in found:
                found.append(link)
                if len(found)>=8:return found
            elif (urlsplit(link).path.endswith('.xml') and
                  re.search(r'(?:page|post|sitemap)',urlsplit(link).path,re.I) and
                  link not in visited and link not in children):
                children.append(link)
        # Root with direct URLs is enough. Otherwise prefer two verified child
        # sitemap links; avoid downloading both root variants unnecessarily.
        if found or children:break
    for link in children[:2]:
        if link in visited:continue
        visited.add(link)
        code,data,final=request(link,host,max_bytes=90000)
        if code!=200 or not data or not allowed_robots(policy,final):continue
        for raw in re.findall(r'<loc\s*>\s*([^<]{1,512})\s*</loc\s*>',data.decode('utf-8','replace'),re.I):
            target=unescape(raw).strip()
            if (safe_url(target,host) and CONTACT_RE.search(urlsplit(target).path) and
                allowed_robots(policy,target) and target not in found):
                found.append(target)
                if len(found)>=8:return found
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
    deadline=time.monotonic()+22  # cap per-site research on shared public hosts
    policy=get_robots(host)
    if not allowed_robots(policy,site):
        return None
    code,body,url=request(site,host)
    if code!=200 or not body or not allowed_robots(policy,url):
        return None
    wanted=str(row.get('candidate_email','')).strip().lower()
    def outcome(page_url,page_html):
        emails=role_emails(page_html,host)
        if not emails:return None
        choice=wanted if wanted in emails else emails[0]
        result={k:row.get(k,'') for k in HEADER}
        result['email']=''   # Research claim only; WordPress independently rechecks.
        result['evidence_email']=choice
        result['evidence_url']=page_url
        return result
    html=body.decode('utf-8','replace')
    # Exit as soon as an official page displays the email; avoid downloading
    # three other contact pages just because the homepage contains their links.
    found=outcome(url,html)
    if found:return found
    # Visit all explicitly linked contact/about/team/location pages first,
    # then sitemap-advertised pages. No guessed URLs, no uncontrolled crawl.
    # The first three are broadly comparable with the old extractor; the
    # remaining pages measure added coverage. One bounded sitemap request.
    links=linked_contact_pages(html,url,host)
    if len(links)<3 and time.monotonic()<deadline:
        for link in sitemap_contact_pages(site,host,policy):
            if link not in links:links.append(link)
    for linked in links[:6]:
        if time.monotonic()>deadline:break
        if not allowed_robots(policy,linked):continue
        status,content,final_url=request(linked,host)
        if status==200 and content and allowed_robots(policy,final_url):
            found=outcome(final_url,content.decode('utf-8','replace'))
            if found:return found
    return None


def candidate_priority(manifest_path, seen_path, limit=100, now=None):
    """Prioritize source-listed role email candidates, retry transient failures.

    The pre-v2 'seen' receipt marked every attempt as permanently completed,
    including DNS/timeouts. V2 has a separate bounded retry ledger. Existing
    verified or duplicate evidence remains safe under immutable archive dedupe.
    """
    if limit<1:return [],set()
    if now is None:now=int(time.time())
    ledger_path=seen_path.with_name('contact_priority_retry_v8321.json')
    try:
        ledger=json.loads(ledger_path.read_text()) if ledger_path.exists() else {}
    except (ValueError,OSError):ledger={}
    if not isinstance(ledger,dict):ledger={}
    manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
    selected=[];fresh=set()
    # A source site already yielding published email evidence need not be
    # fetched again just because the old priority receipt was unreliable.
    evidenced=set()
    for old in manifest.get('batches',[])[-100:]:
        if not re.fullmatch(r'batch_[a-f0-9]{16}\.csv',old):continue
        with (manifest_path.parent/'batches'/old).open(newline='',encoding='utf-8') as handle:
            reader=csv.DictReader(handle)
            if 'evidence_email' not in (reader.fieldnames or []):continue
            for line in reader:
                if line.get('evidence_email'):
                    evidenced.add((line.get('source_url',''),line.get('website','')))
    from hashlib import sha256
    for name in reversed(manifest.get('batches',[])[-100:]):
        if not re.fullmatch(r'batch_[a-f0-9]{16}\.csv',name):continue
        p=manifest_path.parent/'batches'/name
        with p.open(newline='',encoding='utf-8') as f:
            reader=csv.DictReader(f)
            if 'evidence_email' in (reader.fieldnames or []):continue
            for row in reader:
                candidate=str(row.get('candidate_email','')).strip().lower()
                site=str(row.get('website','')).strip()
                if not candidate or not safe_url(site) or (row.get('source_url',''),site) in evidenced:continue
                key=sha256((row.get('source_url','')+'|'+site+'|'+candidate).encode()).hexdigest()
                state=ledger.get(key,{})
                if (key in fresh or state.get('result')=='confirmed' or
                    int(state.get('attempts',0))>=3 or int(state.get('retry_after',0))>now):continue
                selected.append(row);fresh.add(key)
                if len(selected)>=limit:return selected,fresh
    return selected,fresh


def update_priority_ledger(seen_path, rows, results, now=None):
    """Save priority outcomes only after evidence has been archived successfully."""
    if now is None:now=int(time.time())
    path=seen_path.with_name('contact_priority_retry_v8321.json')
    try:ledger=json.loads(path.read_text()) if path.exists() else {}
    except (ValueError,OSError):ledger={}
    if not isinstance(ledger,dict):ledger={}
    from hashlib import sha256
    for row,result in zip(rows,results):
        key=sha256((row.get('source_url','')+'|'+row.get('website','')+'|'+str(row.get('candidate_email','')).strip().lower()).encode()).hexdigest()
        old=ledger.get(key,{})
        attempts=min(3,int(old.get('attempts',0))+1)
        # Retry failures no sooner than 4h then 24h; 3 failures are exhausted.
        ledger[key]={'attempts':attempts,'result':'confirmed' if result else ('exhausted' if attempts>=3 else 'retry'),
                     'retry_after':0 if result or attempts>=3 else now+(14400 if attempts==1 else 86400)}
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(ledger,sort_keys=True)+'\n',encoding='utf-8')
    tmp.replace(path)


def process_archives(manifest_path,cursor_path,max_check=360,workers=6,
                     priority_seen_path=None,priority=100):
    doc=json.loads(manifest_path.read_text(encoding='utf-8'))
    if doc.get('version')!=1 or not isinstance(doc.get('batches'),list):
        raise ValueError('Invalid source manifest')
    state=json.loads(cursor_path.read_text()) if cursor_path.exists() else {'batch_index':0,'row_offset':0}
    if priority_seen_path is None:
        priority_seen_path=cursor_path.parent/'contact_candidate_priority_seen.txt'
    priority_rows,_=candidate_priority(manifest_path,priority_seen_path,min(max_check,priority))
    # Keep the normal cursor moving past contacts whose priority recheck is
    # explicitly cooling down; otherwise the sequential pass defeats the delay.
    retry_path=priority_seen_path.with_name('contact_priority_retry_v8321.json')
    try:retry_ledger=json.loads(retry_path.read_text()) if retry_path.exists() else {}
    except (ValueError,OSError):retry_ledger={}
    if not isinstance(retry_ledger,dict):retry_ledger={}
    from hashlib import sha256
    due_time=int(time.time())
    i=max(0,int(state.get('batch_index',0)))
    j=max(0,int(state.get('row_offset',0)))
    work=[];names=doc['batches']
    retry_path=cursor_path.with_name('transient_site_retry_queue_2085.json')
    try:
        retry_queue=json.loads(retry_path.read_text(encoding='utf-8')) if retry_path.exists() else {}
    except (OSError, ValueError):retry_queue={}
    if not isinstance(retry_queue,dict):retry_queue={}
    # Retry only previously inconclusive network/DNS/HTTP responses. A site
    # that simply publishes no on-domain role email must never be hammered.
    due_rows=[];retry_limit=min(120,max(0,max_check//5));retry_keys=set()
    for key,item in sorted(retry_queue.items(),key=lambda kv:kv[1].get('retry_after',0)):
        if len(due_rows)>=retry_limit:break
        if not isinstance(item,dict) or not isinstance(item.get('row'),dict):continue
        if int(item.get('retry_after',0))>due_time:continue
        if int(item.get('attempts',0))>=3:continue
        due_rows.append(item['row']);retry_keys.add(key)
    normal_limit=max(0,max_check-len(priority_rows)-len(due_rows))
    while i<len(names) and len(work)<normal_limit:
        name=names[i]
        if not re.fullmatch(r'batch_[a-f0-9]{16}\.csv',name):
            raise ValueError('Invalid archive filename')
        path=manifest_path.parent/'batches'/name
        with path.open(newline='',encoding='utf-8') as f:
            reader=csv.DictReader(f)
            if 'evidence_email' in (reader.fieldnames or []):
                i+=1;j=0;continue
            rows=list(reader)
        while j<len(rows) and len(work)<normal_limit:
            row=rows[j];j+=1
            candidate=str(row.get('candidate_email','')).strip().lower()
            if candidate:
                key=sha256((row.get('source_url','')+'|'+row.get('website','')+'|'+candidate).encode()).hexdigest()
                state=retry_ledger.get(key,{})
                if (state.get('result')=='confirmed' or int(state.get('attempts',0))>=3 or
                    int(state.get('retry_after',0))>due_time):
                    continue
            work.append(row)
        if j>=len(rows):i+=1;j=0
    from hashlib import sha256 as retry_sha256
    def retry_key(row):
        return retry_sha256((str(row.get('website','')).lower()+'|'+str(row.get('candidate_email','')).lower()+'|'+str(row.get('source_url',''))).encode()).hexdigest()
    chosen=set();scan_rows=[]
    for row in priority_rows+due_rows+work:
        key=retry_key(row)
        if key not in chosen:
            chosen.add(key);scan_rows.append(row)
    # The markers are process-scoped. Do not carry transient results across runs.
    with TRANSIENT_LOCK:TRANSIENT_HOSTS.clear()
    results=[]
    if scan_rows:
        with ThreadPoolExecutor(max_workers=min(8,max(1,workers))) as pool:
            results=list(pool.map(verify_one,scan_rows))
    # Persist retry metadata AFTER immutable evidence publication succeeds, and
    # BEFORE the sequential cursor advances. A crash is safe to retry.
    verified=[r for r in results if r]
    for pos in range(0,len(verified),400):
        part=verified[pos:pos+400]
        temp=manifest_path.parent/'evidence.new.csv'
        with temp.open('w',newline='',encoding='utf-8') as f:
            writer=csv.DictWriter(f,fieldnames=HEADER,extrasaction='ignore')
            writer.writeheader();writer.writerows(part)
        archive_feed(temp,manifest_path)
        temp.unlink()
    # Retry inconclusive website/network failures only, with exponential
    # cooldown. No role email is presumed valid and no send job is created.
    with TRANSIENT_LOCK:failed_domains=set(TRANSIENT_HOSTS)
    now=int(time.time())
    for row,result in zip(scan_rows,results):
        key=retry_key(row)
        if result:
            retry_queue.pop(key,None)
            continue
        host=(urlsplit(str(row.get('website',''))).hostname or '').lower().removeprefix('www.')
        if host not in failed_domains:
            retry_queue.pop(key,None)  # Definitive no email/no access: no retry
            continue
        previous=retry_queue.get(key,{})
        attempts=int(previous.get('attempts',0))+1 if isinstance(previous,dict) else 1
        if attempts>=3:
            retry_queue.pop(key,None)
        else:
            retry_queue[key]={'row':{k:row.get(k,'') for k in HEADER},
                              'attempts':attempts,'retry_after':now+min(86400,3600*(2**(attempts-1)))}
    # Bound public-repository retry state and avoid starving genuinely new
    # research. The original row is already saved in the immutable archive.
    retry_queue=dict(sorted(retry_queue.items(),key=lambda kv:kv[1].get('retry_after',0))[:500])
    retry_path.parent.mkdir(parents=True,exist_ok=True)
    retry_tmp=retry_path.with_suffix('.tmp')
    retry_tmp.write_text(json.dumps(retry_queue,sort_keys=True)+'\n',encoding='utf-8')
    retry_tmp.replace(retry_path)
    # An interrupted archive publish must not mark candidates exhausted.
    if priority_rows:
        result_by_key={retry_key(row):value for row,value in zip(scan_rows,results)}
        update_priority_ledger(priority_seen_path,priority_rows,
                               [result_by_key.get(retry_key(row)) for row in priority_rows])
    cursor_path.parent.mkdir(parents=True,exist_ok=True)
    tmp=cursor_path.with_suffix('.tmp')
    tmp.write_text(json.dumps({'batch_index':i,'row_offset':j})+'\n',encoding='utf-8')
    tmp.replace(cursor_path)
    return {'checked':len(scan_rows),'priority_checked':len(priority_rows),'verified':len(verified),
            'retry_sites_due':len(due_rows),'retry_sites_queued':len(retry_queue),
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
    print('NEXORA: source websites checked {checked} (priority candidates {priority_checked}, transient retries {retry_sites_due}), published on-domain role emails {verified}; retry queue {retry_sites_queued}; archive {manifest_batches} batches; next source cursor {cursor}. All evidence is research-only.'.format(**stats))

if __name__=='__main__':main()
