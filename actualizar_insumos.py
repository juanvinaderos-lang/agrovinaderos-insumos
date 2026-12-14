"""Independent public index; no Firebase credentials, no modification of phytosanitary workflow."""
import datetime,json,re,time,urllib.request,urllib.parse, pathlib, sys
from bs4 import BeautifulSoup
ROOT=pathlib.Path(__file__).resolve().parent
TODAY=datetime.date.today().isoformat()
FERT='https://servicio.mapa.gob.es/regfertiwai/ListadoFertilizantes.aspx'

def soup(url):
    req=urllib.request.Request(url,headers={'User-Agent':'AGROVINADEROS public catalogue/6.2 (weekly index)','Accept':'text/html'})
    with urllib.request.urlopen(req,timeout=35) as r:
        data=r.read(8*1024*1024+1)
    if len(data)>8*1024*1024: raise ValueError('Respuesta demasiado grande')
    return BeautifulSoup(data,'html.parser')

def text(el): return ' '.join(el.stripped_strings)

def fert_page(html,url):
    result=[]
    page_text=text(html)
    m=re.search(r'Registros\s+del\s+(\d+)\s+al\s+(\d+)\s+de\s+los\s+([\d.,]+)\s+encontrados',page_text,re.I)
    if not m: raise ValueError('No consta paginación del registro')
    start,end,total=int(m[1]),int(m[2]),int(re.sub(r'[^0-9]','',m[3]))
    for tr in html.find_all('tr'):
        cells=tr.find_all('td',recursive=False)
        if len(cells)!=5: continue
        code,kind,name,company,regdate=map(text,cells)
        if not re.fullmatch(r'F\d+/\d{4}',code,re.I): continue
        a=cells[0].find('a',href=True) or cells[2].find('a',href=True)
        if not a or not name or not company: raise ValueError('Registro incompleto '+code)
        link=urllib.parse.urljoin(url,a['href'])
        if urllib.parse.urlparse(link).hostname!='servicio.mapa.gob.es' or 'DetalleFertilizante.aspx' not in link: raise ValueError('Enlace de registro inesperado')
        result.append(dict(category='Abonos y fertilizantes',name=name,manufacturer=company,registration=code,formulation=kind,sourceUrl=link,technicalRef=link,sourceDate=TODAY))
    if len(result)!=end-start+1 or not 1<=start<=end<=total<=10000: raise ValueError(f'Paginación/filas incompletas: {start}-{end}/{total}, {len(result)} filas')
    return result,start,end,total

def fertilizer_index():
    allrows=[];page=0;total=None
    while True:
        url=FERT+'?Page='+str(page)
        rows,start,end,t=fert_page(soup(url),url)
        if start!=len(allrows)+1 or total not in (None,t): raise ValueError('El listado cambió durante la descarga')
        total=t;allrows.extend(rows)
        if end==total: break
        page+=1
        if page>500: raise ValueError('Demasiadas páginas')
        time.sleep(.4)
    if len(allrows)!=total or total<100 or len({r['registration'] for r in allrows})!=total: raise ValueError('Registros incompletos/duplicados')
    return allrows

def parse_nutrients(html):
    # Only the Total (%) column of explicitly named nutrient rows, never derive from name.
    out={}; labels={'n':r'nitrogeno\s*\(n\)\s*total','p':r'anhidrido fosforico\s*\(p2o5\)','k':r'oxido de potasio\s*\(k2o\)','density':r'densidad\s*\(kg/litro\)'}
    import unicodedata
    def clean(x):return ''.join(c for c in unicodedata.normalize('NFD',x.lower()) if unicodedata.category(c)!='Mn')
    for tr in html.find_all('tr'):
        cells=tr.find_all(['td','th'],recursive=False)
        if len(cells)<2:continue
        label=clean(text(cells[0]));val=text(cells[1]).replace(',','.')
        for k,pat in labels.items():
            if re.fullmatch(pat,label) and re.fullmatch(r'\d+(?:\.\d+)?',val):
                n=float(val)
                if (k=='density' and 0<n<=5) or (k!='density' and 0<=n<=100):out[k]=n
    return out

def lg_index():
    # Manufacturer variety indexes: no assumption about bag size or certification.
    out=[]
    for path,species in [('colza','Colza'),('maiz-grano','Maíz'),('girasol','Girasol')]:
        url=f'https://www.lgseeds.es/cultivos/{path}/';page=soup(url);seen=set()
        for a in page.find_all('a',href=True):
            link=urllib.parse.urljoin(url,a['href']);u=urllib.parse.urlparse(link)
            if u.hostname not in ['www.lgseeds.es','lgseeds.es'] or u.scheme!='https' or not re.fullmatch(r'/(?:products/|cultivos/)?'+path+r'/[^/]+/?',u.path):continue
            name=text(a)
            # Select product links whose visible text gives a short, identifiable variety name.
            if not name or len(name)>65 or '\n' in name or not re.fullmatch(r'[\w .+®-]{2,65}',name) or name.lower() in ['ver más','más información','ficha técnica','ver ficha','descargar','ver variedad','más variedades']:continue
            if not re.search(r'\bLG\b',name,re.I):continue
            if link in seen:continue
            seen.add(link);out.append(dict(category='Semillas',name=name,variety=name,species=species,manufacturer='Semillas LG',sourceUrl=link,technicalRef=link,sourceDate=TODAY))
        if len(seen)<3: raise ValueError('No se ha podido identificar índice LG '+species)
        time.sleep(.4)
    return out

def main():
    base=json.loads((ROOT/'base.json').read_text(encoding='utf-8'))['rows'];old=json.loads((ROOT/'insumos.json').read_text(encoding='utf-8')) if (ROOT/'insumos.json').exists() else {'rows':[]}; prior=old['rows'];
    oldfert={r['registration']:r for r in prior if r.get('registration') and r.get('sourceUrl','').startswith('https://servicio.mapa.gob.es/regfertiwai/')}; status={};
    try:
        fert=fertilizer_index();status['fertilizers']='ok'
        # Bounded enrichment; retained only for an identical official identity, refreshed progressively.
        for r in fert:
            prev=oldfert.get(r['registration'],{})
            if all(prev.get(k)==r.get(k) for k in ('name','manufacturer','formulation','sourceUrl')):
                for k in ('n','p','k','density','nutrientDate'):
                    if k in prev:r[k]=prev[k]
        for r in sorted(fert,key=lambda r:r.get('nutrientDate',''))[:30]:
            try:
                detail=parse_nutrients(soup(r['sourceUrl']));r.update(detail);r['nutrientDate']=TODAY
            except Exception as e: print('Ficha pendiente:',r['registration'],str(e),file=sys.stderr)
            time.sleep(.4)
    except Exception as e:
        print('Registro abonos no actualizado:',e,file=sys.stderr);fert=[r for r in prior if r.get('registration') in oldfert];status['fertilizers']='previous'
    try: seeds=lg_index();status['seeds']='ok'
    except Exception as e:
        print('Índice LG no actualizado:',e,file=sys.stderr);seeds=[r for r in prior if r.get('category')=='Semillas'];status['seeds']='previous'
    if all(v=='previous' for v in status.values()):raise SystemExit('No se pudo actualizar ninguna fuente; se conserva el último catálogo.')
    merged={}
    for r in base+fert+seeds:
        key=(r['category'],r['name'].casefold(),r.get('registration',''),r.get('manufacturer','').casefold());merged[key]={**merged.get(key,{}),**r}
    data={'schema':1,'version':TODAY,'coverage':'partial','status':status,'rows':list(merged.values())}
    tmp=ROOT/'insumos.tmp';tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8');tmp.replace(ROOT/'insumos.json');print('Registros publicados:',len(merged),status)
if __name__=='__main__':main()
