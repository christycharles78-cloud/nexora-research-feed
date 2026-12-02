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


# Additional approximate metropolitan research extents for the existing dental
# Places feed. These are SEARCH BOUNDS only, never verified practice addresses.
# A new market is always research-only and all records remain subject to
# official-site evidence, WordPress eligibility and recipient suppression.
US_EXPANSION_AREAS = {
    'el_paso': (-106.57, 31.65, -106.32, 31.90),
    'corpus_christi': (-97.56, 27.60, -97.27, 27.89),
    'plano': (-96.83, 32.98, -96.62, 33.13),
    'arlington_tx': (-97.25, 32.61, -97.02, 32.83),
    'tampa': (-82.63, 27.78, -82.33, 28.13),
    'orlando': (-81.54, 28.35, -81.21, 28.68),
    'jacksonville': (-81.85, 30.19, -81.46, 30.51),
    'fort_lauderdale': (-80.25, 26.04, -80.04, 26.24),
    'fort_myers': (-81.94, 26.53, -81.75, 26.73),
    'denver': (-105.13, 39.58, -104.74, 39.86),
    'colorado_springs': (-105.00, 38.73, -104.65, 39.00),
    'boulder': (-105.38, 39.93, -105.17, 40.13),
    'san_diego': (-117.30, 32.62, -117.02, 32.91),
    'san_francisco': (-122.55, 37.68, -122.35, 37.84),
    'sacramento': (-121.66, 38.45, -121.29, 38.70),
    'san_jose': (-122.02, 37.21, -121.73, 37.47),
    'fresno': (-119.99, 36.60, -119.58, 36.89),
}
discover.AREAS.update(US_EXPANSION_AREAS)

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
