#!/usr/bin/env python3
"""NEXORA drop-in wrapper for existing discover.py.

Retains Overture candidate role emails for verification without presenting
those claims as approved contacts or allowing them into sendable email fields.
The existing immutable manifest, dedup, and 500-row bounds are unchanged.
"""
import re
import sys
from urllib.parse import urlsplit
import discover

ROLE = {'info','contact','office','frontdesk','front-desk','reception','receptionist','hello',
        'admin','appointments','appointment','inquiries','enquiries','general','support',
        'team','mail','booking','bookings','schedule','scheduling','patientcare','customerservice'}


def source_candidate(obj,site):
    domain = (urlsplit(site).hostname or '').lower().removeprefix('www.')
    if not domain: return ''
    raw = obj.get('emails') or obj.get('email') or []
    if isinstance(raw,(str,dict)): raw = [raw]
    possible=[]
    for value in raw:
        if isinstance(value,dict):
            value=value.get('email') or value.get('value') or ''
        if not isinstance(value,str): continue
        email=value.strip().lower()
        if not re.fullmatch(r'[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}',email):continue
        local,_,host=email.partition('@')
        if host==domain and local in ROLE:
            possible.append(email)
    return sorted(set(possible))[0] if possible else ''


_original=discover.convert

def verified_candidate_hint(obj,vertical='dental'):
    row=_original(obj,vertical)
    if row is None: return None
    row['candidate_email']=source_candidate(obj,row['website'])
    # A candidate is not independently verified. Preserve the empty approved email.
    row['email']=''
    return row


def main():
    if 'candidate_email' not in discover.COLUMNS:
        discover.COLUMNS.append('candidate_email')
    discover.convert=verified_candidate_hint
    discover.main()

if __name__=='__main__': main()
