"""Study234. Local-only signer and archive; never ship AWS credentials to a guest."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
import secrets
import sys
from botocore.exceptions import ClientError
import host as h
import storage

ORIGINAL=h.VAULT
OUT=ORIGINAL.parent/'study234'
PUBLIC=h.PUBLIC/'switch'
BASE=ORIGINAL/'part7500-run'
PROOF=h.load(ORIGINAL/'local-verified.json')
PREFIX='study232/feedback/'
CHUNK=128*1024**2
LIMIT=54 # 6.75 GiB per checkpoint
HOURS=4
BID=.35
CAP=75.
# One 48 GiB gp3 + system disk and IPv4; S3 7-day lifecycle including rounding.
# 3 final checkpoints at <=6.75 GiB plus <=1.5 GB telemetry; no free egress assumed.
ALLOWANCES=dict(spot_ebs_ipv4=HOURS*(BID+.045),s3=0.75,transfer=2.50,contingency=.16)


def init():
    prior=h.load(ORIGINAL/'m8a-plan.json'); assert prior['phase']=='finished'
    assert __debug__ and sum(ALLOWANCES.values())<=5
    ceiling=prior['total_upper']+sum(ALLOWANCES.values()); assert ceiling<=CAP
    OUT.mkdir(exist_ok=True); PUBLIC.mkdir(exist_ok=True,parents=True)
    path=OUT/'budget.json'
    if not path.exists():
        h.save(path,dict(name='six-'+secrets.token_hex(7),prior=prior['total_upper'],cap=CAP,allowances=ALLOWANCES,ceiling=ceiling))
    b=h.load(path); assert b['ceiling']==ceiling and b['allowances']==ALLOWANCES
    h.save(PUBLIC/'budget.json',{k:v for k,v in b.items() if k!='name'})
    return b


def key(name,suffix):return PREFIX+name+'/'+suffix


def upload():
    b=init(); c,bucket=storage.storage(); src=BASE/'checkpoint.mwckpt.zst'
    assert PROOF['t']==7500 and PROOF['resume']==8000 and src.stat().st_size==PROOF['size'] and h.sha(src)==PROOF['compressed']
    assert h.sha(BASE/'checkpoint.mwckpt')==PROOF['sha256']
    def part(i):
        with src.open('rb') as f:f.seek(i*CHUNK); data=f.read(CHUNK)
        k=key(b['name'],f'base/{i}'); etag=hashlib.md5(data).hexdigest()
        try:c.put_object(Bucket=bucket,Key=k,Body=data,IfNoneMatch='*')
        except ClientError as e:
            if e.response['ResponseMetadata']['HTTPStatusCode']!=412:raise
        meta=c.head_object(Bucket=bucket,Key=k)
        assert meta['ETag'].strip('"')==etag and meta['ContentLength']==len(data) and meta.get('Expiration') and meta.get('ServerSideEncryption')
        print('BASE verified',i,len(data),flush=True)
        return dict(key=k,size=len(data),sha256=hashlib.sha256(data).hexdigest(),expiry=meta['Expiration'])
    with ThreadPoolExecutor(max_workers=4) as pool:parts=list(pool.map(part,range((PROOF['size']+CHUNK-1)//CHUNK)))
    assert sum(p['size'] for p in parts)==PROOF['size']
    h.save(OUT/'base.json',dict(parts=parts,proof=PROOF)); print('BASE READY',parts[0]['expiry'],flush=True)


def signed(name):
    c,bucket=storage.storage(); base=h.load(OUT/'base.json')
    assert base['proof']==PROOF and name==init()['name']
    def link(op,k,**opts):return c.generate_presigned_url(op,Params=dict(Bucket=bucket,Key=k,**opts),ExpiresIn=5*3600)
    def put(suffix):
        k=key(name,suffix)
        return dict(key=k,put=link('put_object',k,IfNoneMatch='*'),head=link('head_object',k))
    return dict(chunk=CHUNK,proof=PROOF,base=[dict(p,url=link('get_object',p['key'])) for p in base['parts']],
        traces={a:{t:put(f'{a}/trace/{t}') for t in range(7525,8001,25)} for a in 'ABC'},
        checkpoints={a:{t:[put(f'{a}/{t}/{i}') for i in range(LIMIT)] for t in (7750,8000)} for a in 'ABC'})


if __name__=='__main__':
    if sys.argv[1:]!=['upload'] or not __debug__:raise SystemExit('expected upload')
    upload()
