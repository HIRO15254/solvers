"""Compact self-contained strategy_viewer.py page for large p2-class-profile snapshots."""
import argparse
from array import array
from itertools import chain
import base64
import gzip
import html
import json
from pathlib import Path
import sys
import tempfile

from compare import Document

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'p2-verify-2026-11' / 'fold-cards-m6-20261129' / 'scripts'))
import strategy_viewer as viewer  # noqa: E402


class Rows:
    """Keep full precision for the viewer without a list per class and a float per action."""

    def __init__(self, rows, width):
        if not width or len(rows) != 169 or any(len(row) != width for row in rows):
            raise ValueError('invalid class-profile dimensions')
        self.width = width
        self.values = array('d', chain.from_iterable(rows))

    def __iter__(self):
        data = memoryview(self.values)
        for i in range(0, len(data), self.width):
            yield data[i:i+self.width]


def compact(path):
    nodes = {}
    with Path(path).open(encoding='utf-8') as src:
        for n in Document(src).nodes():
            key = tuple(n.pop('path'))
            if key in nodes:
                raise ValueError('duplicate decision')
            n['probabilities'] = Rows(n['probabilities'], len(n['actions']))
            nodes[key] = n
    return nodes


def write_page(output, labels, paths, seats, bb):
    profiles = [(html.escape(label), compact(path)) for label, path in zip(labels, paths, strict=True)]
    if len(set(labels)) != len(labels):
        raise ValueError('duplicate labels')
    first = profiles[0][1]
    for _, nodes in profiles[1:]:
        if first.keys() != nodes.keys() or any(first[p]['actor'] != nodes[p]['actor'] for p in first):
            raise ValueError('different seat to act')
    data = {'labels': [name for name, _ in profiles], 'ref': None, 'bb': bb,
            'nodes': viewer.build(profiles, seats, {}, {}, {})}
    render_page(output, data)


def render_page(output, data, *, extra_script=''):
    # Keep the standard renderer and its rounding. Compress the inlined JSON rather
    # than asking the browser to compile millions of array literals as JavaScript.
    before, after = viewer.PAGE.split('const D=__DATA__;')
    before = before.replace('<title>Preflop strategy viewer</title>', '<title>' + ' / '.join(data['labels']) + '</title>')
    with tempfile.TemporaryFile() as tmp:
        with gzip.GzipFile(filename='', fileobj=tmp, mode='wb', compresslevel=1, mtime=0) as out:
            def emit(value):
                out.write(json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode())
            out.write(b'{')
            for i, (key, value) in enumerate(data.items()):
                if i:
                    out.write(b',')
                emit(key)
                out.write(b':')
                if key == 'nodes':
                    out.write(b'[')
                    count = 0
                    for node in value:
                        if count:
                            out.write(b',')
                        emit(node)
                        count += 1
                    out.write(b']')
                else:
                    emit(value)
            out.write(b'}')
        tmp.seek(0)
        decode = '''
document.getElementById('main').textContent='レンジを読み込み中…';
(async()=>{
function decode(text){
 if(Uint8Array.fromBase64)return Uint8Array.fromBase64(text);
 const raw=atob(text),bytes=new Uint8Array(raw.length);
 for(let i=0;i<raw.length;i++)bytes[i]=raw.charCodeAt(i);
 return bytes;
}
const bytes=decode("'''
        load = '''");
const stream=new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
const D=await new Response(stream).json();
'''
        end = "})().catch(e=>{document.getElementById('main').textContent='読み込みエラー: '+e.message});\n</script>"
        temporary = output.with_suffix('.part')
        with temporary.open('wb') as dest:
            dest.write((before + decode).encode())
            # Every non-final chunk must encode without '=' padding.
            while block := tmp.read(3 * 256 * 1024):
                dest.write(base64.b64encode(block))
            dest.write((load + after.replace('</script>', extra_script + end)).encode())
    temporary.replace(output)
    print(f'{output}: {count} decisions, {output.stat().st_size:,} bytes')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--seats', required=True)
    parser.add_argument('--bb-chips', type=int, required=True)
    parser.add_argument('profiles', nargs='+', metavar='LABEL=PROFILE')
    args = parser.parse_args()
    names, files = zip(*(p.split('=', 1) for p in args.profiles), strict=True)
    write_page(args.out, names, files, args.seats.split(','), args.bb_chips)
