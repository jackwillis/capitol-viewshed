"""Check src/tree_views.py: its solid-tree result against the published score tiles, on random scored spots.

    python src/tree_views_check.py <tree_views out dir> <unzipped atlas bundle>
"""
import sys,time,numpy as np
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import poster as P, tree_views as T
from pyproj import Transformer
from multiprocessing import get_context
OUT,SITE=Path(sys.argv[1]),Path(sys.argv[2])
s=T.load_scene(OUT,'mid',.9)
a,ox,oy=P.mosaic(SITE,'landmark-score')
rng=np.random.default_rng(5); H,W=s['dem'].shape
ij=np.column_stack([rng.integers(0,H,400000),rng.integers(0,W,400000)])
x0,y1=s['origin']; f=Transformer.from_crs(6345,3857,always_xy=True)
mx,my=f.transform(x0+(ij[:,1]+.5)*.5,y1-(ij[:,0]+.5)*.5); k=256*2**18/(2*np.pi*P.R)
c=np.floor((mx+np.pi*P.R)*k).astype(int)-ox; r=np.floor((np.pi*P.R-my)*k).astype(int)-oy
ok=(c>=0)&(r>=0)&(c<a.shape[1])&(r<a.shape[0]); ij,c,r=ij[ok],c[ok],r[ok]; px=a[r,c]
cls=np.full(len(px),-1)
for n,rgb in enumerate([(59,28,46),(84,39,136),*P.SCORE_RGB]): cls[P.is_rgb(px,rgb)]=max(n-1,0)
ins=P.is_rgb(px,(1,102,94)); my_in=(s['solid']-s['dem'])[ij[:,0],ij[:,1]]>T.EYE
sc=(cls>=0)|ins
print('eye-inside agreement',(ins==my_in)[sc].mean())
m=(cls>=0)&~my_in&(s['mask'][ij[:,0],ij[:,1]]==0); ij,cls=ij[m][:60000],cls[m][:60000]; w=s['water'][ij[:,0],ij[:,1]]
t=time.time()
with get_context('fork').Pool(4) as p: v=np.concatenate(p.map(T._chunk,np.array_split(ij,64),chunksize=1))
dt=time.time()-t; ref,sol=v[:,0],v[:,1]
sh=np.where(ref>0,sol/np.maximum(ref,1e-9),0); score=100*(.6*sh+.4*(1-np.exp(-sol/5))); q=np.where(sh<.01,0,1+np.digitize(score,(25,50,75)))
print(len(ij),'observers',dt,'s',len(ij)/dt,'per s; NaN',np.isnan(ref).sum())
for n,mm in(('land',~w),('water',w)):
    print(n,mm.sum(),'seen: mine %.3f published %.3f, agree on seen %.3f, same band %.3f, within one band %.3f'%((q[mm]>0).mean(),(cls[mm]>0).mean(),((q>0)==(cls>0))[mm].mean(),(q==cls)[mm].mean(),(abs(q-cls)<=1)[mm].mean()))
    M=np.zeros((5,5),int); np.add.at(M,(cls[mm],q[mm]),1); print(M)
