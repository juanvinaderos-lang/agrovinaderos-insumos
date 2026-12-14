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
        result.append(dict(category='Abonos y fertilizantes',name=name,manufacturer=company,registration=code,formulation=kind,sourceUrl=link,technicalRef=link,sourceDate=TODAY,registrationDate65=regdate))
    if len(result)!=end-start+1 or not 1<=start<=end<=total<=10000: raise ValueError(f'Paginación/filas incompletas: {start}-{end}/{total}, {len(result)} filas')
    return result,start,end,total

def fertilizer_index():
    allrows=[];page=0;total=None;deadline=time.monotonic()+300
    while True:
        if time.monotonic()>deadline:raise TimeoutError('Límite de tiempo fertilizantes')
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
    # Use explicit Total (%) column; density only from a named kg/L row.
    import unicodedata
    def clean(x):return ''.join(c for c in unicodedata.normalize('NFD',x.lower()) if unicodedata.category(c)!='Mn')
    labels={'n':r'nitrogeno\s*\(n\)\s*total','p':r'anhidrido fosforico\s*\(p2o5\)','k':r'oxido de potasio\s*\(k2o\)','density':r'densidad\s*\(kg/litro\)'};out={}
    for table in html.find_all('table'):
        totalcol=None
        for tr in table.find_all('tr'):
            if tr.find_parent('table') is not table:continue
            cells=tr.find_all(['td','th'],recursive=False)
            if len(cells)<2:continue
            vals=[clean(text(c)) for c in cells]
            for i,v in enumerate(vals):
                if re.fullmatch(r'total\s*\(\s*%\s*\)',v):totalcol=i
            for k,pat in labels.items():
                if not re.fullmatch(pat,vals[0]):continue
                col=1 if k=='density' and len(cells)==2 else totalcol
                if col is None or col>=len(cells) or col==0:continue
                val=text(cells[col]).replace(',','.')
                if not re.fullmatch(r'\d+(?:\.\d+)?',val):continue
                n=float(val)
                if (k=='density' and 0<n<=5) or (k!='density' and 0<=n<=100):out[k]=n
    return out

def lg_index(path,species,html=None):
    # The live diagnostic confirms the colza index presents varieties as headings,
    # not necessarily as linked names or links with a fixed path.
    url=f'https://www.lgseeds.es/cultivos/{path}/';page=html if html is not None else soup(url);seen=set();out=[]
    for h in page.find_all(['h2','h3','h4']):
        name=re.sub(r'\s*[–—-]\s*Novedad\s*$','',text(h),flags=re.I).strip()
        if not re.fullmatch(r'LG\s+[\w .+®-]{2,50}',name,re.I):continue
        key=norm(name)
        if key in seen:continue
        seen.add(key);link=url
        a=h.find('a',href=True) or h.find_parent('a',href=True)
        if a:
            u=urllib.parse.urljoin(url,a['href']);parsed=urllib.parse.urlparse(u)
            if parsed.scheme=='https' and parsed.hostname in ('www.lgseeds.es','lgseeds.es','semillasonline.lgseeds.es'):link=u
        out.append(dict(category='Semillas',name=name,variety=name,species=species,manufacturer='Semillas LG',sourceUrl=link,technicalRef=link,sourceDate=TODAY))
    if len(out)<3:raise ValueError('No se ha podido identificar índice LG '+species)
    return out

def commercial_fetch(url,parser):
    try:return parser(soup(url))
    except Exception as first:
        print('HTML directo no reconocido:',url,str(first)[:150],flush=True)
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True)
            try:
                page=browser.new_page();page.goto(url,wait_until='domcontentloaded',timeout=20000);page.wait_for_timeout(1200)
                html=BeautifulSoup(page.content(),'html.parser')
                try:return parser(html)
                except Exception:
                    print('Cabeceras',url,[text(h)[:60] for h in html.select('h1,h2,h3,h4')][:24],flush=True)
                    raise
            finally:browser.close()

from variedades65 import (NATIONAL,EU,FD,HPM,AGRO,CROPS,parse_fd,parse_hpm,discover_national,national_pages,eu_index,species_matches,norm)

def source_id(r):
    if r.get('sourceId65'):return r['sourceId65']
    u=r.get('sourceUrl','')
    if r.get('registration') and 'servicio.mapa.gob.es/regfertiwai/' in u:return 'fertilizers'
    if 'www.lgseeds.es/cultivos/' in u:return 'lg'
    return 'initial'

def merge_rows(rows):
    merged={}
    for r in rows:
        k=tuple(norm(r.get(x,'')) for x in ('category','name','species','registration','registryCountry65','manufacturer','catalogCompany65','distributor','producer','sourceKind65'))
        merged[k]={**merged.get(k,{}),**r}
    return list(merged.values())

def crop_order(prefix,previous,week):
    if prefix=='es':
        missing=[r for r in CROPS if not previous.get(prefix+'-'+r[1])]
        # Maize timed out in revision 1: do not let it block other missing crops.
        missing.sort(key=lambda r:r[0]=='Maíz')
        known=[r for r in CROPS if r not in missing]
        if known:
            shift=week%len(known);known=known[shift:]+known[:shift]
        return missing+known
    shift=week%len(CROPS)
    return CROPS[shift:]+CROPS[:shift]

def run_sources(base,old):
    prior=old.get('rows',[]);previous={};results=[];status=[];success=0
    for r in prior:previous.setdefault(source_id(r),[]).append(r)
    def source(id,label,url,fn,kind):
        nonlocal success
        try:
            rows=fn()
            if not rows:raise ValueError('Fuente sin filas verificables')
            if kind=='commercial' and len(previous.get(id,[]))>=10 and len(rows)<len(previous[id])*.6:raise ValueError('Índice comercial reducido inesperadamente; se conserva anterior')
            rows=[{**r,'sourceId65':id,'sourceKind65':kind} for r in rows];state='ok';success+=1;err=''
        except Exception as e:
            rows=[{**r,'sourceId65':id,'sourceKind65':kind} for r in previous.get(id,[])];state='previous' if rows else 'unavailable';err=str(e)[:250];print(f'::warning::{label}: {err}',file=sys.stderr)
        results.extend(rows);status.append(dict(id=id,name=label,url=url,status=state,count=len(rows),lastDate=max((r.get('sourceDate','') for r in rows),default=''),detail=err));return rows
    def fert():
        rows=fertilizer_index();before={r.get('registration'):r for r in previous.get('fertilizers',[])}
        for r in rows:
            p=before.get(r['registration'],{})
            if all(p.get(k)==r.get(k) for k in ('name','manufacturer','formulation','sourceUrl')):
                for k in ('n','p','k','density','nutrientDate'):
                    if k in p:r[k]=p[k]
        until=time.monotonic()+70
        for r in sorted(rows,key=lambda x:x.get('nutrientDate',''))[:30]:
            if time.monotonic()>until:break
            try:
                d=parse_nutrients(soup(r['sourceUrl']))
                if d:
                    for k in ('n','p','k','density'):r.pop(k,None)
                    r.update(d);r['nutrientDate']=TODAY
            except Exception as e: print('Ficha pendiente:',r['registration'],str(e),file=sys.stderr)
            time.sleep(.25)
        return rows
    source('fertilizers','Registro MAPA de fertilizantes',FERT,fert,'official-fertilizer')
    # Independent LG sources: one failed crop no longer discards successful colza.
    for path,species in [('colza','Colza'),('maiz-grano','Maíz'),('girasol','Girasol')]:
        sid='lg-'+path;url=f'https://www.lgseeds.es/cultivos/{path}/'
        if sid not in previous:previous[sid]=[r for r in previous.get('lg',[]) if norm(r.get('species',''))==norm(species)]
        source(sid,'Semillas LG · '+species,url,lambda:commercial_fetch(url,lambda html:lg_index(path,species,html)),'commercial')
    # Retain legacy LG rows not belonging to one of these snapshots.
    results.extend(r for r in previous.get('lg',[]) if norm(r.get('species','')) not in ('colza','maiz','girasol'))
    source('fd','Florimond Desprez',FD,lambda:commercial_fetch(FD,parse_fd),'commercial')
    source('platero','Hermanos Platero Maté',HPM,lambda:commercial_fetch(HPM,parse_hpm),'commercial')
    status.append(dict(id='agroquimes',name='Agroquimes',url=AGRO,status='no_individual_public_sheets',count=0,detail='Fabricación a medida: no se dispone de fichas individuales verificadas.'))
    # Each crop is an independent snapshot. Fetch missing national crops before
    # refreshing successful ones, rather than always spending the budget on those.
    week=datetime.date.today().isocalendar().week
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True);page=browser.new_page();page.set_default_timeout(5000)
            for prefix,label,url,kind in [('es','MAPA variedades',NATIONAL,'official-es'),('eu','Catálogo UE',EU,'official-eu')]:
                until=time.monotonic()+(420 if prefix=='es' else 240)
                order=crop_order(prefix,previous,week)
                for crop,code,latin in order:
                    sid=prefix+'-'+code
                    if time.monotonic()>until:
                        rows=previous.get(sid,[]);results.extend(rows);status.append(dict(id=sid,name=label+' · '+crop,url=url,status='previous' if rows else 'pending',count=len(rows),lastDate=max((r.get('sourceDate','') for r in rows),default='')));continue
                    def getcrop():
                        limit=min(until,time.monotonic()+(110 if prefix=='es' else 65))
                        if prefix=='eu':return eu_index(page,crop,code,limit)
                        first=discover_national(page,crop);rows=national_pages(first,soup,limit)
                        if any(not species_matches(r['species'],crop) for r in rows):raise ValueError('Especie MAPA no coincide con la solicitada')
                        return rows
                    source(sid,label+' · '+crop,url,getcrop,kind)
            browser.close()
    except Exception as e:
        print('::warning::Navegador de registros no disponible: '+str(e)[:200],file=sys.stderr)
        done={s['id'] for s in status}
        for prefix,label,url in [('es','MAPA variedades',NATIONAL),('eu','Catálogo UE',EU)]:
            for crop,code,_ in CROPS:
                sid=prefix+'-'+code
                if sid in done:continue
                rows=previous.get(sid,[]);results.extend(rows);status.append(dict(id=sid,name=label+' · '+crop,url=url,status='previous' if rows else 'unavailable',count=len(rows),lastDate=max((r.get('sourceDate','') for r in rows),default='')))
    # Preserve unidentified legacy public entries; never erase last good source on errors.
    initial=merge_rows(previous.get('initial',[])+base['rows'])
    rows=merge_rows(initial+results)
    if not success:raise RuntimeError('No se actualizó ninguna fuente; no se sustituye el catálogo anterior')
    if not rows or len(rows)>100000:raise ValueError('Tamaño del índice no válido')
    return dict(schema=1,version=TODAY,coverage='partial',sources65=status,rows=rows)

def main():
    base=json.loads((ROOT/'base65.json').read_text(encoding='utf-8'));old=json.loads((ROOT/'insumos.json').read_text(encoding='utf-8')) if (ROOT/'insumos.json').exists() else {'rows':[]}
    data=run_sources(base,old)
    categories={'semillas.json':lambda r:r.get('sourceKind65') in ('official-es','official-eu'),'fertilizantes.json':lambda r:r.get('sourceKind65')=='official-fertilizer','fabricantes.json':lambda r:r.get('sourceKind65') not in ('official-es','official-eu','official-fertilizer')}
    files={'insumos.json':data,'estado.json':{k:v for k,v in data.items() if k!='rows'}}
    for name,pred in categories.items():files[name]={**data,'rows':[r for r in data['rows'] if pred(r)]}
    for name,obj in files.items():(ROOT/(name+'.tmp')).write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8')
    for name in files:(ROOT/(name+'.tmp')).replace(ROOT/name)
    print('Registros publicados:',len(data['rows']));print(json.dumps(data['sources65'],ensure_ascii=False))
if __name__=='__main__':main()
