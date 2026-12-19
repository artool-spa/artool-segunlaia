"""Pliegos de contacto etiquetados para verificacion visual humana/modelo."""
import sys,os,json,math
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from PIL import Image, ImageDraw, ImageFont
import yaml

import os as _os
# Raiz del repo y directorio de trabajo, derivados de la ubicacion del script
# para que el harvester corra en cualquier checkout. TRABAJO guarda los
# artefactos intermedios (html/, raw/, norm/, sheets/ y los .json de estado).
REPO = _os.environ.get("SEGUNLAIA_REPO") or _os.path.dirname(_os.path.dirname(
    _os.path.dirname(_os.path.abspath(__file__))))
TRABAJO = _os.environ.get("LOGOS_TRABAJO") or _os.path.join(REPO, ".pytest_cache", "logos-trabajo")
_os.makedirs(TRABAJO, exist_ok=True)

BR=yaml.safe_load(open(_os.path.join(REPO,'data/brands.alpha.yaml')))['brands']
BY={b['brand_id']:b for b in BR}
SH=os.path.join(TRABAJO,"sheets"); os.makedirs(SH,exist_ok=True)
FONT="/System/Library/Fonts/Supplemental/Arial Bold.ttf"
FONT2="/System/Library/Fonts/Supplemental/Arial.ttf"
def font(sz,bold=False):
    try: return ImageFont.truetype(FONT if bold else FONT2, sz)
    except Exception: return ImageFont.load_default()
COLS,ROWS=6,7
CW,CH=250,150
LOGO=(230,96)
def mean_lum(im):
    px=im.convert("RGBA").getdata(); tot=n=0
    for r,g,b,a in px:
        if a>40: tot+=0.299*r+0.587*g+0.114*b; n+=1
    return (tot/n) if n else 255
def build(items, idx):
    W,H=COLS*CW, ROWS*CH+46
    sheet=Image.new("RGB",(W,H),(245,245,247))
    d=ImageDraw.Draw(sheet)
    d.text((12,12), f"SEGUNLAIA — verificacion de logos — pliego {idx}", font=font(22,True), fill=(20,20,25))
    for k,it in enumerate(items):
        c,r=k%COLS,k//COLS
        x0,y0=c*CW, 46+r*CH
        try: im=Image.open(it["png"]).convert("RGBA")
        except Exception: continue
        lum=mean_lum(im)
        bg=(255,255,255) if lum<150 else (38,38,44)
        d.rectangle([x0+4,y0+4,x0+CW-6,y0+CH-26], fill=bg, outline=(200,200,208))
        im.thumbnail(LOGO, Image.LANCZOS)
        px=x0+(CW-im.width)//2
        py=y0+4+((CH-30)-im.height)//2
        sheet.paste(im,(px,py),im)
        lbl=it["brand_id"][:30]
        d.text((x0+7,y0+CH-22), lbl, font=font(13,True), fill=(15,15,20))
        nm=BY[it["brand_id"]]["name"][:32]
        d.text((x0+7,y0+CH-10), nm, font=font(11), fill=(90,90,100))
    p=os.path.join(SH,f"sheet_{idx:02d}.png"); sheet.save(p,"PNG"); return p
if __name__=="__main__":
    S=[s for s in json.load(open(os.path.join(TRABAJO, 'pick.json'))) if s.get("ok")]
    S.sort(key=lambda s:s["brand_id"])
    per=COLS*ROWS
    paths=[]
    for i in range(0,len(S),per):
        paths.append(build(S[i:i+per], i//per+1))
    print("\n".join(paths)); print("total pliegos:",len(paths),"logos:",len(S))
