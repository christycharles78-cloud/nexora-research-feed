#!/usr/bin/env python3
"""NEXORA statewide Texas dental discovery from public Overture Places GeoParquet.

New candidates are BUSINESS RESEARCH ONLY: output has email='' and optional
source candidate_email. Uses existing immutable <=500 row archive and seen IDs.
This script does not crawl Google/LinkedIn, approve outreach, or send mail.

Default data release pinned to official November 2026 Overture Places release;
set OVERTURE_RELEASE after reviewing schema when a new release is published.
GitHub Action installs duckdb separately; --input-jsonl enables offline testing.
"""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import tempfile

import discover
import discover_multi

RELEASE_RE = re.compile(r'^20\d\d-\d\d-\d\d\.\d+$')
DENTAL_RE = re.compile(r'(?:^|[_\s-])(?:dent(?:ist|al|ure|urist|istry)?|orthodont\w*|periodont\w*|endodont\w*|prosthodont\w*|pedodont\w*|oral[_-]?surg\w*|maxillofacial\w*|implant[_-]?dent\w*|dental[_-]?hygien\w*)(?:$|[_\s-])', re.I)
QUERY_TEMPLATE = """
SELECT id,
  names.primary AS business_name,
  addresses[1].freeform AS street,
  addresses[1].locality AS city,
  addresses[1].region AS region,
  addresses[1].country AS country,
  basic_category,
  taxonomy.primary AS category,
  taxonomy.hierarchy AS hierarchy,
  taxonomy.alternates AS alternates,
  websites, emails
FROM read_parquet('{path}', hive_partitioning=1)
WHERE addresses[1].country = 'US'
  AND UPPER(REPLACE(addresses[1].region,'US-','')) = 'TX'
  AND websites IS NOT NULL AND length(websites)>0
  AND (operating_status IS NULL OR operating_status <> 'permanently_closed')
  AND (
    regexp_matches(lower(COALESCE(basic_category,'')), '{pattern}')
    OR regexp_matches(lower(COALESCE(taxonomy.primary,'')), '{pattern}')
    OR regexp_matches(lower(CAST(taxonomy.hierarchy AS VARCHAR)), '{pattern}')
    OR regexp_matches(lower(CAST(taxonomy.alternates AS VARCHAR)), '{pattern}')
  )
LIMIT {max_candidates}
"""
# Restrict SQL to simple regex literals we own. All user arguments are validated.
SQL_DENTAL = r'(dentist|dental|orthodont|periodont|endodont|prosthodont|pedodont|oral_surg|oral\s+surg|maxillofacial|denturist|denture|dental_hygien|dental_implant)'


def texas_record(values):
    """Map Overture result to existing discover.process GeoJSON-properties form."""
    (ident,name,street,city,region,country,basic,category,hierarchy,alternates,websites,emails) = values
    if not ident or not name or not city or country!='US' or str(region).upper().removeprefix('US-')!='TX':
        return None
    categories=[str(v or '') for v in [basic,category]+list(hierarchy or [])+list(alternates or [])]
    if not any(DENTAL_RE.search(v.replace('_',' ')) for v in categories):
        return None
    if not isinstance(websites,(list,tuple)) or not websites:
        return None
    row={'id':str(ident),'names':{'primary':str(name)},'taxonomy':{'primary':category or basic or 'dentist',
           'hierarchy':hierarchy or [],'alternates':alternates or []},
         'addresses':[{'freeform':str(street or ''), 'locality':str(city),'region':str(region),'country':str(country)}],
         'websites':[str(v) for v in websites],'emails':[str(v) for v in (emails or [])]}
    # The existing discover converter understands only direct dental categories.
    # Broader taxonomy paths (e.g. oral-surgery specialties) are normalized for
    # research-classification, NOT represented as the original Overture label.
    if not discover.relevant(row,'dental'):
        row['taxonomy']['primary']='dentist'
    return row


def build_sql(release='2026-11-18.0',max_candidates=60000):
    if not RELEASE_RE.fullmatch(release):
        raise ValueError('Invalid Overture release version')
    if not 1<=max_candidates<=120000:
        raise ValueError('Safety cap must be 1..120000')
    path=f's3://overturemaps-us-west-2/release/{release}/theme=places/type=place/*'
    return QUERY_TEMPLATE.format(path=path,pattern=SQL_DENTAL,max_candidates=max_candidates)


def query_records(out,release,max_candidates):
    try:
        import duckdb
    except ImportError as exc:
        raise RuntimeError('Install free public-source reader: pip install duckdb') from exc
    conn=duckdb.connect()
    conn.execute("SET memory_limit='2GB'")
    conn.execute('SET threads=2')
    conn.execute('INSTALL httpfs')
    conn.execute('LOAD httpfs')
    conn.execute("SET s3_region='us-west-2'")
    sql=build_sql(release,max_candidates)
    cur=conn.execute(sql)
    n=0
    with open(out,'w',encoding='utf-8') as f:
        while True:
            rows=cur.fetchmany(500)
            if not rows:break
            for vals in rows:
                obj=texas_record(vals)
                if obj:
                    f.write(json.dumps(obj,ensure_ascii=False)+'\n')
                    n+=1
    conn.close()
    return n


def configure_conversion():
    """Preserve existing source role-email hints but never mark emails verified."""
    if 'candidate_email' not in discover.COLUMNS:
        discover.COLUMNS.append('candidate_email')
    discover.convert=discover_multi.verified_candidate_hint


def archive_new(input_jsonl,seen_path,output,max_batches=4):
    if not Path(input_jsonl).exists():
        raise FileNotFoundError(input_jsonl)
    configure_conversion()
    total=0
    for index in range(max_batches):
        count,_=discover.process([Path(input_jsonl)],Path(seen_path),Path(output),500,'dental')
        total+=count
        print(f'Texas statewide archive batch {index+1}: {count} fresh research businesses')
        if count==0:break
    return total


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--release',default=os.environ.get('OVERTURE_RELEASE','2026-11-18.0'))
    p.add_argument('--max-candidates',type=int,default=60000)
    p.add_argument('--max-batches',type=int,default=4)
    p.add_argument('--seen',type=Path,default=Path('state/overture_seen_ids.txt'))
    p.add_argument('--output',type=Path,default=Path('docs/nexora_dental_research.csv'))
    p.add_argument('--input-jsonl',type=Path,help='Offline fixtures / pre-exported public dataset')
    args=p.parse_args(argv)
    if not 1<=args.max_batches<=8:p.error('--max-batches must be 1..8')
    build_sql(args.release,args.max_candidates)  # validate CLI before network
    if args.input_jsonl:
        count=archive_new(args.input_jsonl,args.seen,args.output,args.max_batches)
    else:
        with tempfile.TemporaryDirectory(prefix='nexora_tx_') as folder:
            path=Path(folder)/'texas.jsonl'
            n=query_records(path,args.release,args.max_candidates)
            print(f'Texas Overture raw candidates matching dental taxonomy and website: {n} (bounded by {args.max_candidates})')
            count=archive_new(path,args.seen,args.output,args.max_batches)
    print(f'NEXORA TEXAS STATEWIDE: new research businesses {count}; 0 emails auto-approved, 0 sent')
    return count

if __name__=='__main__':main()
