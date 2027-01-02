"""Draw the northwest slice from results/ (needs matplotlib): python src/wide_map.py <out.png>"""
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent))
import results as R, poster as P, tree_views as T, matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt; from matplotlib.patches import Patch; import matplotlib.patheffects as pe
from pyproj import Transformer; import shapely
B=R.HOME/'base-madison-1'; z=R.load(R.HOME/'northwest-trees-1'); H=43500; ax0,ay0=T.AXIS_7599; P.X0,P.X1,P.Y0,P.Y1=ax0-H,ax0+H,ay0-H,ay0+H
f=Transformer.from_crs(7599,6345,always_xy=True); tu=lambda g:shapely.transform(g,lambda c:np.column_stack(f.transform(c[:,0],c[:,1])))
h=z['hole']; n=lambda k:np.nan_to_num(z[k]); k=np.zeros(h.shape,int); k[n('kindest')>=.01]=1; k[n('objects_solid')>=.05]=2; k[n('harshest')>=.2]=3
C=['#ffffff','#d9bfdc','#fe9929','#993404']; im=np.array([[int(c[i:i+2],16) for i in(1,3,5)]+[255] for c in C],np.uint8)[k]; w=(z['water']>0)&(k==0); im[w]=(220,232,240,255); im[h]=(0,0,0,0)
l,t=z['origin']; s=z['step']; e=(l,l+h.shape[1]*s,t-h.shape[0]*s,t); fig,a=plt.subplots(figsize=(11,11.6)); a.set_facecolor('#eeece8')
for r in P.load(B,'water'):
    if r['class'] in('lake','lagoon','river','reservoir'):
        for p in P.polys(r['g']): a.fill(*np.array(tu(p).exterior.coords)[:,:2].T,color='#dce8f0',zorder=1)
a.imshow(im,extent=e,zorder=2,interpolation='nearest')
for r in P.load(B,'roads'):
    lw={'motorway':1.6,'trunk':1.6,'primary':1.2,'secondary':.8,'tertiary':.5}.get(r['class'])
    if lw:
        g=tu(r['g'])
        for q in getattr(g,'geoms',[g]): a.plot(*np.array(q.coords)[:,:2].T,color='#555',lw=lw,alpha=.6,zorder=3)
ox,oy=f.transform(ax0,ay0); th=np.radians(np.linspace(296,339,80))
for m in(2,4,6,8):
    R_=m*1609.344; a.plot(ox+R_*np.sin(th),oy+R_*np.cos(th),':',color='#333',lw=.9,zorder=4); a.text(ox+R_*np.sin(th[-1]),oy+R_*np.cos(th[-1]),f' {m} miles',fontsize=11,zorder=5)
a.plot(ox,oy,'k*',ms=14,zorder=6); a.text(ox-150,oy-450,'State Capitol',ha='right',fontsize=12,weight='bold')
E0=(e[0]-500,ox+900,oy-900,e[3]+500)
for r in P.load(B,'places'):
    c=tu(r['g']).centroid
    nm=(r.get('names') or {}).get('primary') if 'names' in r else r.get('name')
    if nm and E0[0]<c.x<E0[1] and E0[2]<c.y<E0[3] and nm in('Waunakee','Middleton','Shorewood Hills','Maple Bluff','Springfield Corners','Ashton','Westport'): a.text(c.x,c.y,nm,fontsize=12,weight='bold',ha='center',zorder=6,path_effects=[pe.withStroke(linewidth=3,foreground='w')])
a.set_xlim(E0[:2]); a.set_ylim(E0[2:]); a.set_aspect('equal'); a.set_xticks([]); a.set_yticks([])
a.set_title('Northwest slice: where the dome shows past trees and buildings',fontsize=16,weight='bold',loc='left')
a.legend(handles=[Patch(fc=C[3],ec='#888',label='Seen, even with the harshest assumptions'),Patch(fc=C[2],ec='#888',label='Seen, with the usual trees'),Patch(fc=C[1],ec='#888',label='Only with the kindest assumptions'),Patch(fc=C[0],ec='#888',label='Not seen'),Patch(fc='#eeece8',ec='#888',label='Not tested')],loc='lower left',fontsize=11,framealpha=1)
fig.text(.13,.085,'Model from an April 2024 laser survey, leaves mostly off. Not checked on the ground. Much of this land is private. Crops and haze are left out.\nElevation: USGS 3DEP. Map: © OpenStreetMap contributors, Overture Maps Foundation (ODbL).',fontsize=9)
fig.savefig(sys.argv[1],dpi=170,bbox_inches='tight')
