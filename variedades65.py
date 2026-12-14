"""Public variety sources, independent of plant protection registry. No credentials.
Live connectors are deliberately conservative: a failed/partial source never replaces
its last complete snapshot. No inference of certification or treatment from variety.
"""
import datetime, re, time, unicodedata, urllib.parse as U
from bs4 import BeautifulSoup, Tag, NavigableString
TODAY=datetime.date.today().isoformat()
NATIONAL='https://servicio.mapa.gob.es/germenwai/BusRegVar.aspx?id=es'
EU='https://ec.europa.eu/food/plant-variety-portal/index.xhtml'
FD='https://www.florimond-desprez.com/es/es/pk/produits'
HPM='https://hermanosplatero.es/variedades/'
AGRO='https://www.agroquimes.es/productos.html'
BATLLE='https://profesional.semillasbatlle.com/leguminosas/veza-sativa/prontivesa/'
# Species labels used in the public national search and official EU UPOV dropdown.
CROPS=[('Cebada','HORDE_VUL','Hordeum vulgare'),('Colza','BRASS_NAP_NUS','Brassica napus'),('Veza','VICIA_SAT','Vicia sativa'),('Trigo blando','TRITI_AES','Triticum aestivum'),('Trigo duro','TRITI_TUR_DUR','Triticum durum'),('Maíz','ZEAAA_MAY_GMA','Zea mays'),('Patata','SOLAN_TUB','Solanum tuberosum'),('Girasol','HLNTS_ANN','Helianthus annuus'),('Avena','AVENA_SAT','Avena sativa'),('Guisante','PISUM_SAT','Pisum sativum'),('Triticale','TRITL','Triticosecale'),('Remolacha azucarera','BETAA_VUL_GVS','Beta vulgaris Sugar Beet Group'),('Alfalfa','MEDIC_SAT','Medicago sativa'),('Garbanzo','CICER_ARI','Cicer arietinum')]

def txt(e):return ' '.join(e.stripped_strings)
def norm(s):return re.sub(r'[^a-z0-9]','', ''.join(c for c in unicodedata.normalize('NFD',str(s).lower()) if unicodedata.category(c)!='Mn'))
def safe_url(base,href,host):
    url=U.urljoin(base,href);u=U.urlparse(url)
    if u.scheme!='https' or u.hostname!=host or u.username or u.password:raise ValueError('Enlace externo inesperado')
    return url

def commercial(name,species,url,company,role='manufacturer',**kw):
    return dict(category='Semillas',name=name,variety=name,species=species,sourceUrl=url,technicalRef=url,sourceDate=TODAY,sourceKind65='commercial',**{role:company},**kw)

def parse_national(html,url):
    """The MAPA result table explicitly contains registration, name, C/P, state,
    species, applicant and maintainer. Check the actual detail link and row count."""
    m=re.search(r'Variedades\s+del\s+(\d+)\s+al\s+(\d+)\s+de\s+los\s+([\d.,]+)\s+encontrados',txt(html),re.I)
    if not m:raise ValueError('No se reconoce la paginación de variedades MAPA')
    start,end,total=int(m[1]),int(m[2]),int(re.sub(r'\D','',m[3]));out=[];count=0
    for tr in html.find_all('tr'):
        cells=tr.find_all('td',recursive=False)
        if len(cells)!=7:continue
        a=cells[0].find('a',href=True)
        if not a or 'detallevariedad.aspx' not in a['href'].lower():continue
        reg,name,kind,state,species,applicant,maintainer=map(txt,cells);count+=1
        link=safe_url(url,a['href'],'servicio.mapa.gob.es');q={k.lower():v[0] for k,v in U.parse_qs(U.urlparse(link).query).items()}
        if not reg or not name or not species or q.get('idvariedad')!=reg or q.get('tipov','').upper()!=kind.upper():raise ValueError('Fila MAPA incoherente')
        if kind!='C':continue  # P (protección) no equivale a registro comercial.
        out.append(dict(category='Semillas',name=name,variety=name,species=species,registration=reg,registryCountry65='ES',registryStatus65={'D':'Inscripción definitiva','V':'Inscripción provisional','W':'Petición de retirada','X':'Petición de reinscripción'}.get(state,state or 'Sin indicar'),registrySource65=link,registryDate65=TODAY,sourceUrl=link,sourceDate=TODAY,sourceKind65='official-es',applicant=applicant,maintainer=maintainer))
    if not 1<=start<=end<=total<=30000 or count!=end-start+1:raise ValueError(f'Listado MAPA incompleto {start}-{end}/{total}; {count} filas')
    return out,start,end,total

def national_pages(first,soup,deadline):
    out=[];previous=0;total=None;url=first
    while True:
        if time.monotonic()>deadline:raise TimeoutError('Límite de tiempo MAPA')
        rows,start,end,t=parse_national(soup(url),url)
        if start!=previous+1 or total not in (None,t):raise ValueError('Paginación MAPA cambió')
        out+=rows;previous=end;total=t
        if end==total:break
        u=U.urlparse(first);q=U.parse_qs(u.query);q['nPag']=[str((end//(end-start+1))+1)];url=U.urlunparse(u._replace(query=U.urlencode(q,doseq=True)))
        if end>1500:raise ValueError('Límite de páginas para una especie')
        time.sleep(.25)
    if not out or len({r['registration'] for r in out})!=len(out):raise ValueError('Variedades comerciales vacías o duplicadas')
    return out

def species_matches(label,crop):
    a,b=norm(label),norm(crop)
    return a==b or a in {'veza':('vezacomun','vezasativa','viciasativa','viciasatival'), 'colza':('colzanabina','colzaoleaginosa','brassicanapus','brassicanapusl'), 'cebada':('hordeumvulgare','hordeumvulgarel'), 'maiz':('zeamays','zeamaysl'), 'patata':('solanumtuberosum','solanumtuberosuml'), 'girasol':('helianthusannuus','helianthusannuusl')}.get(b,())

def find_national_link(page,crop):
    for a in page.locator('a[href*="ResBusVariedades.aspx"]').all():
        try:
            h=a.get_attribute('href');name=a.inner_text(timeout=1000).strip();u=U.urljoin(page.url,h or '');q=U.parse_qs(U.urlparse(u).query)
            if 'IDEspecie' in q and (species_matches(q.get('TxtEspecie',[''])[0],crop) or species_matches(name,crop)):
                return safe_url(NATIONAL,u,'servicio.mapa.gob.es')
        except Exception:continue
    return None

def discover_national(page,crop):
    """The MAPA diagnostic identified two input[type=button] elements in
    ConsultaEspecie. Use the one immediately following TxtEspecie, not a
    generic submit or a different form. The search leads to a species list."""
    latin=next((x[2] for x in CROPS if x[0]==crop),'')
    for query,field_name in [(crop,'TxtEspecie'),(latin,'TxtEspecieLatin')]:
        if not query:continue
        page.goto(NATIONAL,wait_until='domcontentloaded',timeout=12000)
        form=page.locator('form#ConsultaEspecie')
        field=form.locator(f'input[name="{field_name}"]')
        if field.count()!=1:raise ValueError('Campo MAPA no identificado: '+field_name)
        button=field.locator('xpath=following::input[@name="bt_matr1" and @type="button"][1]')
        if button.count()!=1:raise ValueError('Botón MAPA no identificado: '+field_name)
        field.fill(query)
        button.click(timeout=5000)
        try:page.wait_for_url('**/ResBus*.aspx**',timeout=10000)
        except Exception:pass
        page.wait_for_load_state('domcontentloaded',timeout=10000)
        # Never construct a guessed species identifier. Follow actual links.
        direct=find_national_link(page,crop)
        if direct:return direct
        if 'resbusvariedades.aspx' in page.url.lower():
            q=U.parse_qs(U.urlparse(page.url).query)
            if species_matches(q.get('TxtEspecie',[''])[0],crop):return safe_url(NATIONAL,page.url,'servicio.mapa.gob.es')
        print('MAPA búsqueda',crop,query,'resultado',page.url,'enlaces',page.locator('a[href*="ResBusVariedades.aspx"]').count(),flush=True)
    raise ValueError('No se encontró un enlace inequívoco de variedades MAPA para '+crop)

def parse_eu(html,species,code):
    """Parse the public EUPVP result table by its exact column labels. National
    ID belongs to the issuing country and is never a phytosanitary number."""
    for table in html.find_all('table'):
        heads=table.find_all('th');labels=[norm(txt(h)) for h in heads]
        def col(prefix):return next((i for i,x in enumerate(labels) if x.startswith(prefix)),None)
        idx=[col(x) for x in ('countryorg','denomination','nationalid','registersubtype','upovspeciescode','upovspeciesname','breedersref','varietystatus','uuid')]
        if any(i is None for i in idx):continue
        rows=[]
        for tr in table.find_all('tr'):
            td=tr.find_all('td',recursive=False)
            if len(td)<=max(idx):continue
            country,name,reg,sub,upov,latin,breederref,state,uuid=[txt(td[i]) for i in idx]
            if not name or not country or not uuid or upov.upper()!=code:raise ValueError('Fila UE no corresponde a especie seleccionada')
            r=dict(category='Semillas',name=name,variety=name,species=species,speciesLatin65=latin,registryCountry65='ES' if norm(country) in ('spain','espana','es') else country,registryStatus65=state,registrySource65=EU,registryDate65=TODAY,sourceUrl=EU,sourceDate=TODAY,sourceKind65='official-eu',euUuid65=uuid,breederReference65=breederref)
            if reg:r['registration']=reg
            rows.append(r)
        return rows
    raise ValueError('Tabla de resultados UE no reconocida')

def select_option(page,code):
    # PrimeFaces uses a collapsed multi-select list, not a visible select-one.
    links=page.locator('form#filterForm').get_by_text('UPOV species',exact=True)
    vis=[x for x in links.all() if x.is_visible()]
    if len(vis)!=1:raise ValueError('Enlace UPOV no identificado')
    if 'collapsed' in (vis[0].get_attribute('class') or ''):vis[0].click(timeout=5000)
    matches=page.locator('form#filterForm select').evaluate_all("""(els,code)=>els.flatMap((e,i)=>Array.from(e.options).filter(o=>o.textContent.trim().toUpperCase().startsWith(code+':')&&/\\(AGR\\)\\s*$/i.test(o.textContent)&&o.value).map(o=>[i,o.value,o.textContent.trim()]))""",code)
    if len(matches)!=1:raise ValueError('Especie UPOV agrícola no inequívoca: '+code)
    i,value,label=matches[0];sel=page.locator('form#filterForm select').nth(i)
    if sel.is_visible():sel.select_option(value,timeout=5000);return
    wrapper=sel.locator('xpath=ancestor::*[contains(concat(" ",normalize-space(@class)," ")," ui-selectmanymenu ") or contains(concat(" ",normalize-space(@class)," ")," ui-selectonemenu ")][1]')
    if wrapper.count()!=1:raise ValueError('Contenedor de especie UE no identificado')
    options=wrapper.locator('li.ui-selectlistbox-item,li.ui-selectonemenu-item').filter(has_text=label)
    exact=[o for o in options.all() if (o.inner_text() or '').strip()==label and o.is_visible()]
    if len(exact)!=1:raise ValueError('Opción UE no visible o no inequívoca: '+label)
    if 'ui-state-highlight' not in (exact[0].get_attribute('class') or ''):exact[0].click(timeout=5000)
    if value not in sel.evaluate('(e)=>Array.from(e.selectedOptions).map(o=>o.value)'):raise ValueError('La selección UPOV no quedó aplicada')

def eu_index(page,species,code,deadline):
    page.goto(EU,wait_until='domcontentloaded',timeout=15000);select_option(page,code)
    form=page.locator('form#filterForm');buttons=form.get_by_role('button',name='Search',exact=True).or_(form.get_by_role('link',name='Search',exact=True))
    visible=[b for b in buttons.all() if b.is_visible()]
    if len(visible)!=1:raise ValueError('Botón Search UE no identificado')
    visible[0].click(timeout=5000)
    page.wait_for_function("""() => /Results found:\\s*[1-9][0-9,. ]*/i.test(document.body.innerText)""",timeout=15000)
    # Increase rows per page where the public UI provides that option.
    for sel in page.locator('select.ui-paginator-rpp-options').all():
        if sel.is_visible():
            vals=[o.get_attribute('value') for o in sel.locator('option').all()];nums=[int(v) for v in vals if v and v.isdigit() and int(v)<=200]
            if nums:sel.select_option(str(max(nums)));page.wait_for_timeout(1200);break
    out=[];seen=set();total=None
    while True:
        if time.monotonic()>deadline:raise TimeoutError('Límite de tiempo UE')
        html=BeautifulSoup(page.content(),'html.parser');m=re.search(r'Results found:\s*([\d., ]+)',txt(html),re.I)
        if not m:raise ValueError('Total UE no identificado')
        count=int(re.sub(r'\D','',m[1]));total=count if total is None else total
        if count!=total or not 1<=total<=20000:raise ValueError('Total UE inesperado')
        rows=parse_eu(html,species,code)
        keys=[(r['euUuid65'],r['registryCountry65'],r.get('registration',''),r['name']) for r in rows]
        if not rows or any(k in seen for k in keys) or len(set(keys))!=len(rows):raise ValueError('Página UE repetida o vacía')
        out.extend(rows);seen.update(keys)
        if len(out)==total:return out
        if len(out)>total or len(out)>5000:raise ValueError('Límite de tamaño UE')
        nexts=[n for n in page.locator('.ui-paginator-next').all() if n.is_visible() and 'ui-state-disabled' not in (n.get_attribute('class') or '')]
        if not nexts:raise ValueError('Paginación UE incompleta')
        old=rows[0]['euUuid65'];nexts[0].click(timeout=5000)
        page.wait_for_function('(old) => !Array.from(document.querySelectorAll("table tbody tr")).some(tr=>tr.innerText.includes(old))',arg=old,timeout=10000)
        page.wait_for_timeout(300)

FD_CROPS=['Achicoria','Cebada','Trigo blando','Trigo duro','Remolacha forrajera','Avena','Patata','Guisante','Remolacha azucarera','Triticale','Alfalfa','Colza']
def parse_fd(html,url=FD):
    active=False;crop=None;out=[];markers={norm(x):x for x in FD_CROPS};seen=set()
    for el in html.descendants:
        if isinstance(el,Tag) and el.name=='h2' and crop:
            name=txt(el);k=norm(name)
            if k in ('ultimasnoticias','contactenos','noticias','newsletter'):break
            if k in markers or k in ('productos','variedades','masinformacion'):continue
            if not re.fullmatch(r"[\w À-ÿ’'®().+-]{2,65}",name) or len(name.split())>7:continue
            if (crop,k) in seen:continue
            seen.add((crop,k));link=url
            a=el.find('a',href=True)
            if a:
                u=U.urljoin(url,a['href']);p=U.urlparse(u)
                if p.scheme=='https' and p.hostname in ('www.florimond-desprez.com','florimond-desprez.com','www.germicopa.com','www.sesvanderhave.com'):link=u
            out.append(commercial(name,crop,link,'Florimond Desprez Ibérica','catalogCompany65'))
        if not isinstance(el,NavigableString) or el.parent.name in ('script','style','noscript') or type(el).__name__=='Comment':continue
        name=str(el).strip();k=norm(name)
        if 'descubranuestrasvariedadesde' in k:active=True;continue
        # Crop group is verified by its following variety table header; this also
        # works when the heading "Descubra" is split across multiple elements.
        if k in markers:
            if active:crop=markers[k]
            else:
                tail=' '.join(str(x).strip() for x in el.next_elements if isinstance(x,NavigableString) and str(x).strip())[:250]
                if norm(tail).startswith('variedades'):active=True;crop=markers[k]
    if len(out)<10 or not any(norm(r['name'])=='farandole' and r['species']=='Cebada' for r in out):raise ValueError('No se reconoce el catálogo FD')
    return out

HPM_CROPS={'trigo':'Trigo blando','guisante':'Guisante','cebada':'Cebada','triticale':'Triticale','vezas':'Veza','avena':'Avena','avenatipostrigosa':'Avena','avenatipodobleaptitud':'Avena','avenatiponegra':'Avena'}
def parse_hpm(html,url=HPM):
    crop=None;pending=False;out=[]
    ignore={norm(x) for x in ['raygrass','centeno híbrido KWS','alfalfa','yeros','praderas','colza','florimond desprez','limagrain','agrusa','otras variedades','invierno','primavera','ciclo largo','descargar','2 carreras','6 carreras','mocho','aristado']}
    for el in html.descendants:
        if isinstance(el,Tag) and el.name=='img':
            alt=norm(el.get('alt',''));pending=bool(crop and ('imgdecadaficha' in alt or 'iconofichahermanosplatero' in alt));continue
        if not isinstance(el,NavigableString) or el.parent.name in ('script','style','noscript') or type(el).__name__=='Comment':continue
        s=str(el).strip();k=norm(s)
        if not s:continue
        if k in HPM_CROPS:crop=HPM_CROPS[k];pending=False;continue
        if not pending:continue
        pending=False
        if k in ignore or not re.fullmatch(r'[\w À-ÿ.+-]{2,45}',s) or len(s.split())>4:continue
        name=s;sp=crop
        if k=='sativaprontivesa':name='PRONTIVESA';sp='Veza común (Vicia sativa L.)'
        elif k=='villosavillana':name='VILLANA';sp='Veza vellosa (Vicia villosa)'
        out.append(commercial(name,sp,url,'Hermanos Platero Maté','distributor'))
    if len(out)<10 or not any(norm(r['name'])=='prontivesa' for r in out):raise ValueError('No se reconoce el catálogo Platero Maté')
    return out
