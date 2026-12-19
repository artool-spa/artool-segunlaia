import sys, os, json, re, subprocess, unicodedata, concurrent.futures as cf
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import yaml
from bs4 import BeautifulSoup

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
UA=("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
EXTRA={
 "prolam":["vml.com"],"evercrisp":["evercrisp.cl","pepsico.cl"],
 "byd-chile":["byd.com","bydauto.com","bydchile.cl"],"kaufmann":["kaufmann.cl"],
 "cerveza-cristal":["cristal.cl"],"kunstmann":["cerveza-kunstmann.cl"],
 "pf-alimentos":["pfalimentos.cl","cecinaspf.cl","pf.cl"],"winter":["winter.cl","cecinaswinter.cl"],
 "super-pollo":["superpollo.cl"],"easton-outlet":["eastonoutletmall.cl","eastonoutlet.cl"],
 "greenland-school":["greenlandschool.cl","greenland.cl"],
 "claro-vicuna-valenzuela":["clarovicunavalenzuela.cl","cvv.cl"],
 "amazon-chile":["amazon.com"],"temu":["temu.com"],"inacap":["inacap.cl"],
 "bofill-escobar":["bofillescobar.cl","bofillescobarsilva.cl"],
 "bice-inversiones":["bice.cl","biceinversiones.cl"],
 "energy-fitness":["energyfitness.cl","energy.cl"],"o2fit":["o2fit.cl","o2.cl"],
 "pacific-fitness":["pacificfitness.cl","pacific.cl"],
 "aconcagua":["inmobiliariaaconcagua.cl","aconcagua.cl"],
 "manquehue":["inmobiliariamanquehue.cl","manquehue.cl"],
 "isapre-vida-tres":["vidatres.cl"],"loncoleche":["loncoleche.cl"],"enami":["enami.cl"],
 "csav":["csav.com"],"aguas-andinas":["aguasandinas.cl"],"alvi":["alvi.cl"],
 "ekono":["ekono.cl"],"toc-biometrics":["tocbiometrics.com"],"condor-bus":["condorbus.cl"],
 "montes":["monteswines.com","montes.cl"],"afp-modelo":["afpmodelo.cl"],
 "nestle-chile":["nestle.cl"],"becker":["cervezabecker.cl","becker.cl"],
 "corona-cerveza":["cervezacorona.cl"],"caja-la-araucana":["laaraucana.cl"],
 "agrosuper":["agrosuper.com"],"vidaintegra":["vidaintegra.cl"],"copec":["copec.cl"],
 "decathlon-chile":["decathlon.cl"],"sartor":["sartorfinance.cl","sartor.cl"],
 "ag-cajas":["cajasdecompensacion.cl","agcajas.cl"],"imperial":["imperial.cl"],
 "mts":["mts.cl"],"ex-ante":["ex-ante.cl"],"the-clinic":["theclinic.cl"],
 "errazuriz":["errazuriz.com"],"ddb-chile":["ddb.cl","ddb.com"],"foster":["foster.cl"],
 "marina-del-sol":["marinadelsol.cl"],"correos-de-chile":["correos.cl"],
}
def norm(s):
    return re.sub(r'[^a-z0-9]+',' ',unicodedata.normalize('NFKD',(s or '')).encode('ascii','ignore').decode().lower()).strip()
def flat(s): return re.sub(r'[^a-z0-9]','',norm(s))
def curl(url, extra=()):
    p=subprocess.run(["curl","-sSL","--compressed","--max-time","35","-A",UA,
      "-H","Accept-Language: es-CL,es;q=0.9","--http1.1",*extra,
      "-w","\n<<<META>>>%{http_code}|%{url_effective}","--",url],
      capture_output=True,text=True,errors="ignore")
    b=p.stdout; code=eff=""
    if "<<<META>>>" in b:
        b,m=b.rsplit("<<<META>>>",1); parts=m.split("|"); code,eff=(parts+["",""])[:2]
    return b,code,eff.strip()
def analyze(bid,d):
    for url in (f"https://{d}",f"https://www.{d}"):
        body,code,eff=curl(url)
        if len(body.strip())<300: continue
        soup=BeautifulSoup(body,"lxml")
        title=(soup.title.get_text().strip()[:200] if soup.title else "")
        b=BY[bid]; names=[b['name']]+(b.get('aliases') or [])
        rawflat=flat(body[:400000])
        hits=[n for n in names if flat(n) and len(flat(n))>=4 and flat(n) in rawflat]
        p=os.path.join(TRABAJO,"html",d.replace('/','_')+".html")
        os.makedirs(os.path.dirname(p),exist_ok=True); open(p,"w",errors="ignore").write(body)
        return {"domain":d,"status":code,"final_url":eff,"title":title,
                "raw_hits":hits,"len":len(body),"html_path":p}
    return {"domain":d,"status":"fail"}
def run(bid):
    outs=[]
    for d in EXTRA.get(bid,[]):
        r=analyze(bid,d); outs.append(r)
        if r.get("raw_hits"): break
    return {"brand_id":bid,"name":BY[bid]['name'],"tries":outs}
if __name__=="__main__":
    ids=list(EXTRA)
    res=[]
    with cf.ThreadPoolExecutor(max_workers=10) as ex:
        for i,r in enumerate(ex.map(run,ids),1):
            res.append(r)
            if i%15==0: print(f"  ...{i}/{len(ids)}",file=sys.stderr)
    json.dump(res,open(os.path.join(TRABAJO, 'round3.json'),"w"),ensure_ascii=False,indent=1)
    for r in sorted(res,key=lambda x:x['brand_id']):
        t=[x for x in r['tries'] if x.get('raw_hits')]
        if t: print(f"OK   {r['brand_id']:26} {t[0]['domain']:26} hits={t[0]['raw_hits'][:2]} T={t[0]['title'][:40]!r}")
        else:
            x=r['tries'][0] if r['tries'] else {}
            print(f"--   {r['brand_id']:26} {x.get('domain','-'):26} st={x.get('status')} T={(x.get('title') or '')[:40]!r}")
