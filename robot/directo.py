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
    cerr_f = RAIZ / 'cerradas.json'
    cerradas = json.loads(cerr_f.read_text()) if cerr_f.exists() else {}
    # Jornada abierta: la mayor entre la de los ajustes, la de la web y la siguiente a la última cerrada por el robot.
    abierta = max(int(ajustes.get('jornadaAbierta') or 0), int(liga['jornadaAbierta']), *(int(k) + 1 for k in cerradas))
    # Jornadas partidas: partidos «sueltos» que se juegan más de 5 días antes (o después) que el grueso de su jornada.
    sueltos = set()
    for j in {m['j'] for m in liga['calendario']}:
        ps = sorted((fecha_partido(m['f']), i) for i, m in enumerate(liga['calendario']) if m['j'] == j and fecha_partido(m['f']))
        grupos = []
        for fp, i in ps:
            if grupos and fp - grupos[-1][-1][0] <= datetime.timedelta(days=5): grupos[-1].append((fp, i))
            else: grupos.append([(fp, i)])
        if len(grupos) > 1:
            principal = max(grupos, key=len)
            sueltos |= {i for g in grupos if g is not principal for _, i in g}
    J = abierta
    # Si ya ha empezado una jornada posterior a la abierta (según el calendario), esa es la que está en juego
    # (sin contar los partidos sueltos de una jornada partida, que van aparte en «otras»).
    empezadas = [m['j'] for i, m in enumerate(liga['calendario']) if i not in sueltos and (fecha_partido(m['f']) or ahora + datetime.timedelta(days=1)) <= ahora]
    if empezadas: J = max(J, max(empezadas))
    if os.environ.get('JORNADA'): J = int(os.environ['JORNADA'])
    otras = sorted({m['j'] for i, m in enumerate(liga['calendario']) if i in sueltos and m['j'] > J and fecha_partido(m['f']) <= ahora})
    inicio = {}
    for m in liga['calendario']:
        if m['j'] == J or m['j'] in otras:
            fp = fecha_partido(m['f'])
            for c in (m['l'], m['v']): inicio[(m['j'], c)] = fp
    # Sin partidos (de la jornada o de una jornada partida) empezados en las últimas 40 horas, no hay nada nuevo que leer.
    if not forzar and inicio and not any(fp and ahora - datetime.timedelta(hours=40) <= fp <= ahora for fp in inicio.values()):
        print(f'Jornada {J}: ningún partido reciente. Nada que hacer.'); sys.exit(3)
    # Fichas de los partidos de la jornada (FutbolFantasy): marcador, minutos, goles, picas... de cada jugador.
    cal = get(f'{FF}/laliga/calendario') or ''
    enlaces = {}
    for a in BeautifulSoup(cal, 'lxml').select('a.partido'):
        fa = a.select_one('.fase'); l = a.select_one('.local img'); v = a.select_one('.visitante img')
        mj = re.fullmatch(r'Jornada (\d+)', fa.get_text(strip=True)) if fa else None
        if mj and (int(mj.group(1)) == J or int(mj.group(1)) in otras) and l and v and a.get('href'):
            enlaces[(int(mj.group(1)), l.get('alt'), v.get('alt'))] = a['href']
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
    datos = {j: {'stats': {}, 'resultados': {}, 'errores': [], 'provisionales': []} for j in [J, *otras]}
    for (j, l, v), url in enlaces.items():
        fp = inicio.get((j, l)) or inicio.get((j, v))
        if not fp or fp > ahora: continue                   # aún no ha empezado
        d = datos[j]
        html = get(url)
        if not html: d['errores'].append(f'{l}-{v}'); continue
        jugadores, (gl, gv) = ff.partido(html)
        if gl is None: continue
        d['resultados'][f'{l}-{v}'] = f'{gl}-{gv}'
        if ahora - fp < datetime.timedelta(hours=5): d['provisionales'].append(f'{l}-{v}')   # picas aún pueden cambiar
        for slug, st in jugadores.items():
            jid = por_slug.get((slug, l)) or por_slug.get((slug, v)) or por_nombre(slug, (l, v))
            if jid: st.pop('eventos', None); d['stats'][jid] = st
        time.sleep(1)
    stats, resultados, errores, provisionales = (datos[J][k] for k in ('stats', 'resultados', 'errores', 'provisionales'))
    otras_d = {str(j): datos[j] for j in otras if datos[j]['resultados'] or datos[j]['errores']}
    # Cierre automático: 30 h después de empezar el último partido de la jornada (las picas ya no cambian),
    # la jornada pasa a cerradas.json y la web la suma a la clasificación (con los extras del podio).
    ultimo = max((fp for (j, _), fp in inicio.items() if j == J and fp), default=None)
    if ultimo and ahora - ultimo >= datetime.timedelta(hours=30) and str(J) not in cerradas and J >= int(liga['jornadaAbierta']) and resultados:
        cerradas[str(J)] = {'fuente': 'FutbolFantasy (fichas de partido, Biwenger Picas)', 'cerrada': ahora.isoformat(timespec='minutes'), 'resultados': resultados, 'stats': stats}
        cerr_f.write_text(json.dumps(cerradas, ensure_ascii=False, separators=(',', ':')))
        print(f'Jornada {J} cerrada: pasa a la clasificación.')
    salida_f = RAIZ / 'directo.json'
    previo = json.loads(salida_f.read_text()) if salida_f.exists() else {}
    # Si ya ha empezado la jornada siguiente antes de cerrar la anterior, se cierra con los últimos datos leídos.
    pj = previo.get('jornada')
    if pj and pj < J and str(pj) not in cerradas and pj >= int(liga['jornadaAbierta']) and previo.get('resultados'):
        cerradas[str(pj)] = {'fuente': previo.get('fuente'), 'cerrada': ahora.isoformat(timespec='minutes'), 'resultados': previo['resultados'], 'stats': previo['stats']}
        cerr_f.write_text(json.dumps(cerradas, ensure_ascii=False, separators=(',', ':')))
        print(f'Jornada {pj} cerrada (empezó la {J}): pasa a la clasificación.')
    # Datos de jornadas partidas leídos antes y que esta vez no se han releído (siguen valiendo hasta que se juegue la jornada).
    for k, v in (previo.get('otras') or {}).items():
        if int(k) > J and k not in otras_d: otras_d[k] = v
    if previo.get('jornada') == J and previo.get('stats') == stats and previo.get('resultados') == resultados and previo.get('provisionales') == provisionales and (previo.get('otras') or {}) == otras_d:
        print(f'Jornada {J}: sin cambios ({len(resultados)} partidos).'); return
    salida = {'jornada': J, 'actualizado': ahora.isoformat(timespec='minutes'), 'fuente': 'FutbolFantasy (fichas de partido, Biwenger Picas)',
              'resultados': resultados, 'provisionales': provisionales, 'stats': stats, 'errores': errores}
    if otras_d: salida['otras'] = otras_d
    salida_f.write_text(json.dumps(salida, ensure_ascii=False, separators=(',', ':')))
    print(f'Jornada {J}: {len(resultados)} partidos {resultados}, {len(stats)} jugadores, errores {errores}')
    for k, v in otras_d.items(): print(f'  Jornada partida {k}: {v["resultados"]}, {len(v["stats"])} jugadores, errores {v["errores"]}')

if __name__ == '__main__':
    main()
