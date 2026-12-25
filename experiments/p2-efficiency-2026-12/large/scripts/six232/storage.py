"""Local signer. No AWS credentials are installed on an EC2 guest."""
import json
import subprocess
from functools import lru_cache

from botocore.config import Config
import host as h


@lru_cache
def storage():
    info=h.load(h.VAULT/'s3.json')
    if info['region']!='eu-north-1' or info['prefix']!='study232/' or info['days']!=7:
        raise ValueError('unexpected storage destination')
    client=h.SESSION.client('s3',region_name=h.REGION,config=Config(signature_version='s3v4',s3={'addressing_style':'virtual'}))
    return client,info['bucket']


def key(end):return f'study232/feedback/{end:04d}.f64.zst'


def links(name):
    s,bucket=storage()
    args=dict(Bucket=bucket,Key=name)
    return dict(key=name,put=s.generate_presigned_url('put_object',Params=dict(args,IfNoneMatch='*'),ExpiresIn=30*3600),
                head=s.generate_presigned_url('head_object',Params=args,ExpiresIn=30*3600))


def authorize(vm,path):
    if not vm['zone'].startswith(h.REGION):raise ValueError('storage must be local to the solver')
    docs={n:links(key(n)) for n in range(25,7501,25)}
    subprocess.run(h.ssh(vm,f'umask 077; cat > {path}.new && mv {path}.new {path}'),
                   input=json.dumps(docs).encode(),check=True,timeout=90)


def confirm(folder,end):
    s,bucket=storage()
    record=h.load(folder/f'trace-{end}.json')
    if (record['key'],record['tree'],record['start'],record['end'])!=(key(end),h.sha(folder/'tree.json'),end-24,end):
        raise ValueError('unexpected trace identity')
    head=s.head_object(Bucket=bucket,Key=key(end))
    if head['ETag'].strip('"')!=record['md5'] or head['ContentLength']!=record['size'] or not head.get('Expiration'):
        raise ValueError('S3 trace integrity or retention mismatch')
    return head['Expiration']
