# Puntos en directo (se lanza a mano): lee en FutbolFantasy las fichas de los partidos ya empezados
# de la jornada en juego y deja los datos de cada jugador en directo.json (la web lo lee cada pocos minutos).
import json, os, re, sys, time, datetime, pathlib, urllib.request, urllib.error
from zoneinfo import ZoneInfo
import ff
from bs4 import BeautifulSoup

AQUI = pathlib.Path(__file__).parent
RAIZ = AQUI.parent
FF = 'https://www.futbolfantasy.com'
FS = 'https://firestore.googleapis.com/v1/projects/liga-inmortales/databases/(default)/documents/'
UA = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36'
MADRID = ZoneInfo('Europe/Madrid')

def get(url, intentos=3):
    for i in range(intentos):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': UA}), timeout=40) as r:
                return r.read().decode('utf-8', 'replace')
        except urllib.error.HTTPError as e:
            if e.code == 404: return None
            time.sleep(3 * (i + 1))
        except Exception:
            time.sleep(3 * (i + 1))
    return None

def valor(x):
    k, v = next(iter(x.items()))
    if k == 'mapValue': return {a: valor(b) for a, b in v.get('fields', {}).items()}
    if k == 'arrayValue': return [valor(b) for b in v.get('values', [])]
    if k == 'integerValue': return int(v)
    if k == 'doubleValue': return float(v)
    if k == 'nullValue': return None
    return v

def firestore(ruta):
    t = get(FS + ruta)
    if not t: return None
    d = json.loads(t)
    if 'documents' in d: return [{a: valor(b) for a, b in doc.get('fields', {}).items()} for doc in d['documents']]
    if 'fields' in d: return {a: valor(b) for a, b in d['fields'].items()}
    return None

def fecha_partido(f):
    m = re.search(r'(\d{1,2})/(\d{1,2})\s+(\d{1,2}):(\d{2})', f or '')
    if not m: return None
    dd, mm, hh, mi = map(int, m.groups())
    return datetime.datetime(2026 if mm >= 7 else 2027, mm, dd, hh, mi, tzinfo=MADRID)

def main():
    liga = json.loads((AQUI / 'liga.json').read_text())
    forzar = os.environ.get('FORZAR') == '1'
    ajustes = firestore('liga/ajustes') or {}
    ahora = datetime.datetime.now(MADRID)
    J = int(ajustes.get('jornadaAbierta') or liga['jornadaAbierta'])
    # Si ya ha empezado una jornada posterior a la abierta (según el calendario), esa es la que está en juego.
    empezadas = [m['j'] for m in liga['calendario'] if (fecha_partido(m['f']) or ahora + datetime.timedelta(days=1)) <= ahora]
    if empezadas: J = max(J, max(empezadas))
    if os.environ.get('JORNADA'): J = int(os.environ['JORNADA'])
    partidos = [m for m in liga['calendario'] if m['j'] == J]
    inicio = {}
    for m in partidos:
        fp = fecha_partido(m['f'])
        for c in (m['l'], m['v']): inicio[c] = fp
    # Sin partidos de la jornada empezados en las últimas 40 horas, no hay nada nuevo que leer.
    if not forzar and partidos and not any(fp and ahora - datetime.timedelta(hours=40) <= fp <= ahora for fp in inicio.values()):
        print(f'Jornada {J}: ningún partido reciente. Nada que hacer.'); sys.exit(3)
    # Fichas de los partidos de la jornada (FutbolFantasy): marcador, minutos, goles, picas... de cada jugador.
    cal = get(f'{FF}/laliga/calendario') or ''
    enlaces = {}
    for a in BeautifulSoup(cal, 'lxml').select('a.partido'):
        fa = a.select_one('.fase'); l = a.select_one('.local img'); v = a.select_one('.visitante img')
        if fa and fa.get_text(strip=True) == f'Jornada {J}' and l and v and a.get('href'):
            enlaces[(l.get('alt'), v.get('alt'))] = a['href']
    por_slug = {}
    for jid, (nombre, club) in liga['jugadores'].items(): por_slug.setdefault((liga['slugs'].get(jid, jid.split('.')[0]), club), jid)
    # FutbolFantasy a veces cambia el slug (p. ej. quita la letra acentuada inicial: «ngel-fortuno», «lex-baena»):
    # si no cuadra, se busca por nombre entre los jugadores de esos dos clubes.
    def por_nombre(slug, clubs):
        s = re.sub(r'-\d+$', '', slug).strip('-'); toks = set(s.split('-'))
        cand = [jid for jid, (nombre, club) in liga['jugadores'].items() if club in clubs and (
            ff.norm(nombre).replace(' ', '-') == s or ff.norm(nombre).replace(' ', '-').endswith(s) and len(ff.norm(nombre)) - len(s) <= 2
            or toks <= set(ff.norm(nombre).split()))]
        if len(cand) == 1: return cand[0]
        import difflib   # último recurso: el nombre más parecido (p. ej. «jeanul-belocian» = Jeanuël Belocian)
        mejor = max(((difflib.SequenceMatcher(None, s, ff.norm(n).replace(' ', '-')).ratio(), jid) for jid, (n, c) in liga['jugadores'].items() if c in clubs), default=(0, None))
        return mejor[1] if mejor[0] >= 0.85 else None
    stats, resultados, errores, provisionales = {}, {}, [], []
    for (l, v), url in enlaces.items():
        fp = inicio.get(l) or inicio.get(v)
        if fp and fp > ahora: continue                      # aún no ha empezado
        html = get(url)
        if not html: errores.append(f'{l}-{v}'); continue
        jugadores, (gl, gv) = ff.partido(html)
        if gl is None: continue
        resultados[f'{l}-{v}'] = f'{gl}-{gv}'
        if fp and ahora - fp < datetime.timedelta(hours=5): provisionales.append(f'{l}-{v}')   # picas aún pueden cambiar
        for slug, st in jugadores.items():
            jid = por_slug.get((slug, l)) or por_slug.get((slug, v)) or por_nombre(slug, (l, v))
            if jid: st.pop('eventos', None); stats[jid] = st
        time.sleep(1)
    salida_f = RAIZ / 'directo.json'
    previo = json.loads(salida_f.read_text()) if salida_f.exists() else {}
    if previo.get('jornada') == J and previo.get('stats') == stats and previo.get('resultados') == resultados and previo.get('provisionales') == provisionales:
        print(f'Jornada {J}: sin cambios ({len(resultados)} partidos).'); return
    salida = {'jornada': J, 'actualizado': ahora.isoformat(timespec='minutes'), 'fuente': 'FutbolFantasy (fichas de partido, Biwenger Picas)',
              'resultados': resultados, 'provisionales': provisionales, 'stats': stats, 'errores': errores}
    salida_f.write_text(json.dumps(salida, ensure_ascii=False, separators=(',', ':')))
    print(f'Jornada {J}: {len(resultados)} partidos {resultados}, {len(stats)} jugadores, errores {errores}')

if __name__ == '__main__':
    main()
