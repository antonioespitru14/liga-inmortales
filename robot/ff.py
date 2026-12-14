# Lectura de fichas de FutbolFantasy (modo Biwenger Picas). La usa el robot de puntos en directo.
import re
from bs4 import BeautifulSoup

def _num(row, c):
    e = row.select_one('.stat-' + c)
    try: return int(float(e.get_text(strip=True))) if e else 0
    except ValueError: return 0

def fila_jornada(html, J):
    """Datos del jugador en la jornada J, o None si aún no hay fila (no ha jugado su equipo)."""
    soup = BeautifulSoup(html, 'lxml')
    row = None
    for r in soup.select('table.tablestats tr.plegable'):
        jt = r.select_one('.jorn-td')
        if jt and jt.get_text(strip=True) == str(J): row = r; break
    if row is None: return None
    sc = row.select_one('strong.score'); score = sc.get_text(strip=True) if sc else ''
    local = row.get('data-local') == '1'
    try: a, b = [int(x) for x in score.split('-')]
    except ValueError: a = b = None
    gf, ge = (a, b) if local else (b, a)
    cls = (sc.get('class') or []) if sc else []
    if 'won' in cls: res = 'G'
    elif 'lost' in cls: res = 'P'
    elif 'draw' in cls or 'tied' in cls: res = 'E'
    elif gf is None: res = None
    else: res = 'G' if gf > ge else 'P' if gf < ge else 'E'
    des = row.find_next_sibling('tr')
    t = re.sub(r'\s+', ' ', des.get_text(' ')) if des is not None and 'desglose' in (des.get('class') or []) else ''
    mm = re.search(r'(\d+)\s*Minutos jugados', t); enc = re.search(r'Goles encajados \((\d+)\)', t)
    td = row.select_one('td.picas'); n = len(td.select('img.pica')) if td else 0
    tp = td.get_text(strip=True) if td else ''
    goles, gp = _num(row, 'goles'), _num(row, 'goles-penalti')
    minutos, aprox = (int(mm.group(1)) if mm else 0), False
    if not mm:
        # Recién jugado el partido FutbolFantasy aún no pone los minutos: se estiman con el cambio o con sus estadísticas.
        cam = row.select_one('.cambio'); ct = re.sub(r'\s+', ' ', cam.get_text(' ')) if cam else ''
        alts = ' '.join(i.get('alt', '') for i in cam.select('img')) if cam else ''
        mc = re.search(r"(\d+)'", ct)
        if mc and 'Salida' in alts: minutos, aprox = int(mc.group(1)), True
        elif mc and 'Entrada' in alts: minutos, aprox = max(1, 90 - int(mc.group(1))), True
        elif re.search(r'Precisión pases|Despejes|Tiros|Paradas|Balones|Posesiones|Faltas|Regates', t): minutos, aprox = 90, True
    return {'min': minutos, 'minAprox': aprox, 'g': max(0, goles - gp), 'gp': gp, 'pf': _num(row, 'penaltis-fallados'),
            'a': _num(row, 'asistencias'), 'tr': _num(row, 'tarjeta-roja'), 'res': res, 'ge': ge if ge is not None else 0,
            'gec': int(enc.group(1)) if enc else 0, 'picas': n if n else (tp or '-'), 'score': score}

def buscar_slug(html_equipo, nombre):
    """En la página de un equipo, el slug de la ficha del jugador con ese nombre (o None)."""
    soup = BeautifulSoup(html_equipo, 'lxml'); textos = {}
    for a in soup.select('a[href*="/jugadores/"]'):
        m = re.search(r'/jugadores/([^/"?#]+)', a['href'])
        if m: textos.setdefault(m.group(1), set()).add(norm(a.get_text(' ', strip=True)))
    n = norm(nombre); toks = n.split()
    for slug, ts in textos.items():
        if n in ts: return slug
    for slug, ts in textos.items():
        if any(t and len(t) < 40 and all(x in t.split() for x in toks) for t in ts): return slug
    return None

def norm(s):
    import unicodedata
    return re.sub(r'[^a-z0-9]+', ' ', unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower()).strip()

def partido(html):
    """Ficha de un partido: {slug: stats} de todos los jugadores que jugaron o estaban convocados, y el marcador."""
    soup = BeautifulSoup(html, 'lxml')
    res = soup.select_one('.resultado'); txt = re.sub(r'\s+', ' ', res.get_text(' ')).strip() if res else ''
    m = re.search(r'(\d+)\s+(\d+)', txt)
    gl, gv = (int(m.group(1)), int(m.group(2))) if m else (None, None)
    tablas = [t for t in soup.select('table.tablestats') if t.select('tr.plegable td.picas')][:2]
    out = {}
    for lado, tabla in enumerate(tablas):
        gf, ge = (gl, gv) if lado == 0 else (gv, gl)
        for row in tabla.select('tr.plegable'):
            td = row.select_one('td.picas')
            if not td: continue
            des = row.find_next_sibling('tr')
            if des is None or 'desglose' not in (des.get('class') or []): continue
            a = des.select_one('a[href*="/jugadores/"]')
            if not a: continue
            slug = re.search(r'/jugadores/([^/"?#]+)', a['href']).group(1)
            lf = des.select_one('.desg.laliga-fantasy'); t = re.sub(r'\s+', ' ', lf.get_text(' ')) if lf else ''
            mm = re.search(r'(\d+)\s*Minutos jugados', t)
            todo = re.sub(r'\s+', ' ', des.get_text(' '))
            enc = re.search(r'(\d+)\s*Goles encajados', todo) or re.search(r'(\d+)\s*Goles en contra', t)
            ev = [i.get('alt', '') for i in row.select('td.events img')]
            gp = sum(1 for e in ev if re.search(r'penalti', e, re.I) and re.search(r'gol', e, re.I))
            n = len(td.select('img.pica')); tp = td.get_text(strip=True)
            mins = int(mm.group(1)) if mm else 0
            if not mins:
                # A veces la ficha no trae «Minutos jugados» (sobre todo en los que salen del banquillo):
                # se sacan del cambio que aparece junto al nombre (Entrada N' -> 90-N; Salida/Lesionado N' -> N).
                nm = row.select_one('td.name'); alts = [i.get('alt') or '' for i in nm.select('img')] if nm else []
                mi = re.search(r"(\d+)\s*'", nm.get_text(' ') if nm else '')
                if mi and 'Entrada' in alts: mins = max(1, 90 - int(mi.group(1)))
                elif mi and ('Salida' in alts or 'Lesionado' in alts): mins = int(mi.group(1))
                elif not mi and (td.select('img.pica') or td.get_text(strip=True) == 'SC'): mins = 90   # titular sin cambios y con valoración
            out[slug] = {'min': mins, 'g': sum(1 for e in ev if e == 'Gol'), 'gp': gp,
                         'pf': sum(1 for e in ev if re.search(r'penalti fallado', e, re.I)), 'a': sum(1 for e in ev if e == 'Asistencia'), 'pp': sum(1 for e in ev if re.search(r'propia', e, re.I)),
                         'tr': sum(1 for e in ev if re.search(r'roja|expuls|doble amarilla', e, re.I)),
                         'res': None if gf is None else ('G' if gf > ge else 'P' if gf < ge else 'E'), 'ge': ge or 0,
                         'gec': int(enc.group(1)) if enc else 0, 'picas': n if n else (tp or '-'), 'eventos': ev}
    return out, (gl, gv)
