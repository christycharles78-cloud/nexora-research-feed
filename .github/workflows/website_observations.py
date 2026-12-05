#!/usr/bin/env python3
"""NEXORA — bounded research-only website observations.

Run from the existing GitHub research repository root. Reuses the project's
HTTPS, public-DNS, same-site redirects, robots and size-limit protections.
NEVER approves contacts, sends messages, modifies CRM data or invents findings.

Observations describe the exact inspected page; an absent feature on a page is
NOT proof the whole site lacks the feature.
"""
import argparse
import csv
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from enrich_verified import safe_url, request, get_robots, allowed_robots, same_site_hosts

FIELDS = [
    'business_name', 'website', 'page_url', 'observation', 'result',
    'evidence', 'observed_utc', 'interpretation'
]
YEAR_RE = re.compile(r'(?<!\d)(?:19\d\d|20\d\d)(?!\d)')
COPYRIGHT_RE = re.compile(r'(?:©|copyright|all rights reserved)', re.I)
BOOKING_RE = re.compile(r'\b(?:book(?:ing)?|appointment(?:s)?|schedul(?:e|ing)|request\s+(?:a\s+)?visit)\b', re.I)
CONTACT_LINK_RE = re.compile(r'(?:contact|appointments?|schedul|book(?:ing)?)', re.I)


class Features(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.viewport = []
        self.description = []
        self.links = []
        self._anchor = None
        self._hidden = 0
        self.visible = []

    def handle_starttag(self, tag, attrs):
        pairs = dict(attrs)
        if tag in ('script','style','noscript','svg'):
            self._hidden += 1
        if tag == 'meta':
            key = (pairs.get('name') or '').strip().lower()
            if key == 'viewport':
                self.viewport.append((pairs.get('content') or '').strip())
            if key == 'description':
                self.description.append((pairs.get('content') or '').strip())
        elif tag == 'a':
            self._anchor = {'href': (pairs.get('href') or '').strip(), 'text': []}

    def handle_endtag(self, tag):
        if tag in ('script','style','noscript','svg'):
            self._hidden = max(0, self._hidden - 1)
        if tag == 'a' and self._anchor is not None:
            self.links.append((self._anchor['href'], ' '.join(self._anchor['text']).strip()))
            self._anchor = None

    def handle_data(self, data):
        if self._hidden:
            return
        words = ' '.join(data.split())
        if words:
            self.visible.append(words)
            if self._anchor is not None:
                self._anchor['text'].append(words)


def canonical_site(url):
    if not safe_url(url):
        return None
    p = urlsplit(url)
    # Source-listed path is allowed, never a guessed contact path.
    return url, p.hostname.lower().rstrip('.')


def observations_for_page(business, website, url, html, when):
    doc = Features()
    doc.feed(html)
    text = ' '.join(doc.visible)
    result = []

    def add(name, status, evidence='', interpretation=''):
        result.append(dict(business_name=business, website=website, page_url=url,
                           observation=name, result=status,
                           evidence=str(evidence)[:300], observed_utc=when,
                           interpretation=interpretation))

    add('https_html_fetched','observed','HTTPS page content fetched',
        'An accessible page, not proof all pages are accessible')
    vp = next((x for x in doc.viewport if x), '')
    add('viewport_meta','observed' if vp else 'not_observed',vp,
        'Presence does not prove responsive design; absence on one page does not prove poor mobile usability')
    meta = next((x for x in doc.description if x), '')
    add('meta_description','observed' if meta else 'not_observed',meta,
        'Not observed means no nonempty meta description on this inspected HTML page')
    booking = []
    host = urlsplit(url).hostname
    for href, anchor_text in doc.links:
        # Text-only, external hrefs and javascript: never count as an onsite booking link.
        absolute = urljoin(url, href)
        if not safe_url(absolute, host):
            continue
        if BOOKING_RE.search(anchor_text) or BOOKING_RE.search(urlsplit(absolute).path.replace('-',' ')):
            booking.append(absolute)
    add('onsite_booking_link','observed' if booking else 'not_observed',
        ' | '.join(dict.fromkeys(booking))[:300],
        'An observed link is not proof the booking flow works; a nonmatch is not proof no booking exists')
    keyword = BOOKING_RE.search(text)
    snippet = text[max(0,keyword.start()-65):keyword.end()+70] if keyword else ''
    add('booking_keyword','observed' if keyword else 'not_observed',snippet,
        'Keyword observation only; a mention is not a functioning booking system')
    if COPYRIGHT_RE.search(text):
        # Only report years occurring near a copyright signal to avoid dates in articles.
        spans = [m.span() for m in COPYRIGHT_RE.finditer(text)]
        copyrighted = set()
        for start,end in spans:
            for y in YEAR_RE.findall(text[max(0,start-80):min(len(text),end+100)]):
                copyrighted.add(int(y))
        add('copyright_year','observed' if copyrighted else 'not_observed',
            ', '.join(map(str,sorted(copyrighted))),
            'Observed year near copyright text; do not infer this site is outdated')
    else:
        add('copyright_year','not_observed','',
            'Copyright statement/year not observed in extracted text; this is not a quality judgment')
    return result,doc.links


def inspect(row, now=None):
    business=(row.get('business_name') or '').strip()
    site=(row.get('website') or '').strip()
    parsed=canonical_site(site)
    if not parsed:
        return [dict(business_name=business,website=site,page_url='',observation='inspection',
                     result='unknown',evidence='Invalid or non-HTTPS source-listed website',
                     observed_utc=now or '',interpretation='No site claim made; no network request')]
    url, host=parsed
    policy=get_robots(host)
    when=now or datetime.now(timezone.utc).isoformat(timespec='seconds')
    if not allowed_robots(policy,url):
        return [dict(business_name=business,website=site,page_url=url,observation='inspection',
                     result='unknown',evidence='Robots policy disallowed or unavailable',
                     observed_utc=when,interpretation='No claim made')]
    status,content,actual=request(url,host,max_bytes=130000)
    if status != 200 or not content or not safe_url(actual,host):
        return [dict(business_name=business,website=site,page_url=url,observation='inspection',
                     result='unknown',evidence=f'No inspectable HTML (HTTP {status})',
                     observed_utc=when,interpretation='Not a missing-feature finding')]
    try:
        html=content.decode('utf-8','replace')
        if not re.search(r'(?is)<(?:!doctype|html|head|body|meta)\b',html[:4096]):
            return [dict(business_name=business,website=site,page_url=actual,
                         observation='inspection',result='unknown',
                         evidence='Fetched text was not recognizable HTML',
                         observed_utc=when,interpretation='No feature claim made')]
        observations,_=observations_for_page(business,site,actual,html,when)
        return observations
    except Exception:
        return [dict(business_name=business,website=site,page_url=actual,observation='inspection',
                     result='unknown',evidence='HTML parser unable to interpret page',
                     observed_utc=when,interpretation='No claim made')]


def run(input_file,output_file,limit):
    if limit < 1 or limit > 500:
        raise ValueError('--limit must be between 1 and 500')
    results=[]
    with input_file.open('r',newline='',encoding='utf-8-sig') as f:
        rows=csv.DictReader(f)
        if not rows.fieldnames or not {'website','business_name'}.issubset(rows.fieldnames):
            raise ValueError('Input needs website and business_name columns')
        seen=set()
        for row in rows:
            site=(row.get('website') or '').strip()
            if not site or site in seen:
                continue
            seen.add(site)
            results.extend(inspect(row))
            if len(seen)>=limit:
                break
    output_file.parent.mkdir(parents=True,exist_ok=True)
    with output_file.open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=FIELDS)
        w.writeheader(); w.writerows(results)
    print(f'Inspected {len(seen)} source-listed sites; output rows {len(results)}; no sends/approvals')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',type=Path,default=Path('docs/nexora_dental_research.csv'))
    parser.add_argument('--output',type=Path,default=Path('docs/website_observation_audit.csv'))
    parser.add_argument('--limit',type=int,default=50)
    a=parser.parse_args()
    run(a.input,a.output,a.limit)
