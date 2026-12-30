"""Run with /usr/bin/python3 -B. Cairo draws a static, directly labelled matrix."""
import cairo,csv,os
from pathlib import Path
out=Path(__file__).resolve().parent
os.environ['XDG_CACHE_HOME']=str(out)
rows={(x['group'],x['arm']):x for x in csv.DictReader((out/'burr_groups.csv').open())}
cats=['basic','attributes','complex','hierarchy','nm_tables','normalized','one_to_n','one_to_one','micro']
W,H=1676,872
surf=cairo.ImageSurface(cairo.FORMAT_ARGB32,W,H)
ctx=cairo.Context(surf)
def rgb(c):return [int(c[o:o+2],16)/255 for o in (0,2,4)]
def box(x,y,w,h,color):
    ctx.set_source_rgb(*(rgb(color) if isinstance(color,str) else color))
    ctx.rectangle(x,y,w,h)
    ctx.fill()
def label(x,y,s,sz=18,c='152f48',bold=False,center=True):
    ctx.select_font_face('DejaVu Sans',cairo.FONT_SLANT_NORMAL,cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(sz)
    ctx.set_source_rgb(*rgb(c))
    xb,yb,w,h,_,_=ctx.text_extents(str(s))
    if center:x-=w/2+xb
    ctx.move_to(x,y-h/2-yb)
    ctx.show_text(str(s))
def col(v):
    return [a*(1-v)+b*v for a,b in zip(rgb('edf3f7'),rgb('005751'))]
box(0,0,W,H,'ffffff')
label(32,40,'Burr  /  54 micro scenarios',32,bold=True,center=False)
label(33,83,'Mapping-based scores by pattern   •   scenario means, invalid predictions included as zero',20,'3d5062',center=False)
for n in range(101):
    box(1320+2.6*n,44,3,16,col(n/100))
label(1300,52,'0',18)
label(1610,52,'1',18)
label(32,175,'Category',19,bold=True,center=False)
label(207,175,'n',18,bold=True)
for ia,method in enumerate(['C   Coding Agent','O   OGDA','E   EvoOntology']):
    x0=240+ia*474
    label(x0+230,125,method,21,bold=True)
    for idx,t in enumerate(['Class','Relation','Attribute']):
        x=x0+idx*154
        label(x+75,163,t,18,bold=True)
        for j,pr in enumerate(['P','R']):
            label(x+37+j*75,198,pr,16,'35586c')
for i,cat in enumerate(cats):
    y=221+i*63+int(i==8)*9
    if i==8:box(30,y-7,W-60,2,'a2b7c1')
    label(32,y+29,cat if i!=8 else 'All micro',19,bold=i==8,center=False)
    label(207,y+29,rows[cat,'O']['n'],18,bold=True)
    for ia,a in enumerate('COE'):
        for j,k in enumerate(['cls','rel','attr']):
            for l,kind in enumerate(['precision','recall']):
                v=float(rows[cat,a][k+'_'+kind])
                x=240+ia*474+j*154+l*75
                box(x,y,73,59,col(v))
                label(x+36.5,y+29.5,f'{v:.3f}',18,'ffffff' if v>=.61 else '102338',bold=i==8)
label(32,835,'P = precision     R = recall     Both sets empty score 1 in valid cases. 17 of 54 scenarios have no reference relation.',19,'3d5062',center=False)
surf.write_to_png(str(out/'burr_pr.png'))
