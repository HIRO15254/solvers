"""Read a compact v11 diagnostic slice. Never use this as a checkpoint validator.

Reads just a header and the tail of a known local file. The native probe must
also validate the returned table block and compare its counts with the log.
"""
import argparse
import mmap
import struct
import sys


def varint(x):
    result=bytearray()
    while x>=128:
        result.append((x&127)|128)
        x>>=7
    result.append(x)
    return bytes(result)


def table_prefix(buf, pos, end, leaves, residual):
    # postcard Vec<Option<ThreeTable>>. Skip leading absent tables; the
    # first populated entry has three active seats and 169 hand classes.
    for _ in range(leaves):
        if buf[pos]:
            if buf[pos]!=1:
                return False
            pos+=1
            if residual:
                if pos>=end or buf[pos]>1:
                    return False
                pos+=1
            return pos+3<=end and buf[pos:pos+3]==b'\x03\xa9\x01'
        pos+=1
    return pos==end


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('checkpoint')
    p.add_argument('--leaves',type=int,required=True)
    p.add_argument('--tail-mib',type=int,default=20)
    p.add_argument('--residual',action='store_true',help='experimental ThreeTable with an extra boolean')
    args=p.parse_args()
    if min(args.leaves,args.tail_mib)<1:
        p.error('expected a positive leaf count and tail size')
    with open(args.checkpoint,'rb')as f:
        magic,ver,size=struct.unpack('<8sHQ',f.read(18))
        if magic!=b'SLVRMWCP' or ver!=11 or size>256*1024**2:
            raise ValueError('not a v11 checkpoint')
        f.seek(50+size)
        name,version,iteration=struct.unpack('<8sI64xQ',f.read(84))
        if name!=b'P2L1STA1' or version not in (1,2):
            raise ValueError('bad state header')
        length=f.seek(0,2)
        # Large action-value trailers can be much bigger than the tables.
        # Map a suffix of this descriptor, never a second copy or a reopened
        # name: a subsequent solve can unlink the completed checkpoint.
        start=max(0,length-args.tail_mib*1024**2)
        offset=start-start%mmap.ALLOCATIONGRANULARITY
        with mmap.mmap(f.fileno(),length-offset,access=mmap.ACCESS_READ,offset=offset)as buf:
            token=varint(args.leaves)
            pos=max(8,start-offset)
            blocks=[]
            while True:
                pos=buf.find(token,pos)
                if pos<0:
                    break
                n=struct.unpack_from('<Q',buf,pos-8)[0]
                if len(token)+args.leaves<=n<=len(buf)-pos-40:
                    meta=struct.unpack_from('<Q',buf,pos+n)[0]
                    extra=len(buf)-pos-n-8-meta-32
                    footer=extra==0 if version==1 else extra>0 and extra%(169*4)==0
                    if meta>0 and footer and table_prefix(buf,pos+len(token),pos+n,args.leaves,args.residual):
                        blocks.append((pos,n))
                pos+=1
            if len(blocks)!=1:
                raise ValueError(f'expected one table block, found {len(blocks)}, version={version}, t={iteration}')
            pos,n=blocks[0]
            sys.stdout.buffer.write(struct.pack('<QQ',iteration,n))
            with memoryview(buf)[pos:pos+n]as data:
                sys.stdout.buffer.write(data)


if __name__=='__main__':
    main()
