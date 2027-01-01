"""Fetch streets, water, buildings and land use around the analysis area for src/poster.py.

    python src/poster_base.py <dir>          # needs requests, pyarrow; a few seconds
    python src/poster_base.py <dir> wide     # for src/wide_ground.py: main roads, water and place names, no buildings; about a minute

Reads only the matching row groups of the public Overture Maps release (ODbL; mostly OpenStreetMap,
some buildings from Microsoft). Overture keeps only recent releases: update RELEASE if it is gone.
"""
import io,re,requests,sys,time,collections
import pyarrow.parquet as pq
from concurrent.futures import ThreadPoolExecutor
S=sys.argv[1].rstrip('/')+'/'
RELEASE='2026-12-16.0'
H='https://overturemaps-us-west-2.s3.amazonaws.com/'
WIDE=sys.argv[2:]==['wide']
bb=(-89.56,42.945,-89.21,43.205) if WIDE else (-89.418,43.045,-89.355,43.092)
MAIN=('motorway','trunk','primary','secondary','tertiary')
ses=requests.Session(); ses.mount('https://',requests.adapters.HTTPAdapter(pool_maxsize=40,max_retries=5))
class F(io.RawIOBase):
    def __init__(s,k,n): s.k,s.n,s.p=k,n,0
    def seekable(s):return True
    def readable(s):return True
    def tell(s):return s.p
    def seek(s,o,w=0): s.p=[o,s.p+o,s.n+o][w]; return s.p
    def size(s): return s.n
    def read(s,n=-1):
        if n<0:n=s.n-s.p
        if n==0:return b''
        r=ses.get(H+s.k,headers={'Range':f'bytes={s.p}-{s.p+n-1}'},timeout=60); r.raise_for_status(); s.p+=len(r.content); return r.content
def ls(p):
    out=[];tok=None
    while 1:
        q={'list-type':2,'prefix':p}
        if tok:q['continuation-token']=tok
        t=ses.get(H,params=q,timeout=60).text
        out+=[(a,int(b)) for a,b in re.findall(r'<Key>(.*?)</Key>.*?<Size>(\d+)</Size>',t)]
        m=re.search(r'<NextContinuationToken>(.*?)<',t)
        if not m:return out
        tok=m[1]
def one(kn,cols):
    f=pq.ParquetFile(F(*kn)); md=f.metadata; g=[]
    names={md.schema.column(i).path:i for i in range(len(md.schema))}
    for i in range(md.num_row_groups):
        r=md.row_group(i); st=lambda c:r.column(names['bbox.'+c]).statistics
        if st('xmin').min<bb[2] and st('xmax').max>bb[0] and st('ymin').min<bb[3] and st('ymax').max>bb[1]: g.append(i)
    if not g:return []
    t=f.read_row_groups(g,columns=cols+['bbox','geometry']); o=[]
    b=t['bbox'].to_pylist()
    keep=[i for i,x in enumerate(b) if x['xmin']<bb[2] and x['xmax']>bb[0] and x['ymin']<bb[3] and x['ymax']>bb[1]]
    if WIDE and 'theme=transportation' in kn[0]:
        c=t['class'].to_pylist(); keep=[i for i in keep if c[i] in MAIN]
    return t.take(keep).to_pylist()
import pickle
LAYERS=[('roads','theme=transportation/type=segment/',['id','subtype','class','names','sources']),('water','theme=base/type=water/',['id','subtype','class','names','sources']),('landuse','theme=base/type=land_use/',['id','subtype','class','names','sources']),
    ('buildings','theme=buildings/type=building/',['id','height','names','sources'])]
if WIDE: LAYERS=LAYERS[:2]+[('places','theme=divisions/type=division/',['id','subtype','class','names','sources'])]
for k,p,cols in LAYERS:
    t=time.time(); fs=ls(f'release/{RELEASE}/{p}'); print(k,len(fs),flush=True)
    with ThreadPoolExecutor(12) as ex: rows=sum(ex.map(lambda x:one(x,cols),fs),[])
    pickle.dump(rows,open(S+k+'.pkl','wb'))
    print(len(rows),round(time.time()-t),collections.Counter(s['dataset'] for r in rows for s in r['sources']),flush=True)
