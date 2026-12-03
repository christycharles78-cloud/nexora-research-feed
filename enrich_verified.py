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
