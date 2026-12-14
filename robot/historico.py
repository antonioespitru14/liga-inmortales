# Temporal: lee las fichas de partido de FutbolFantasy de las jornadas indicadas y guarda historico.json {J: {resultados, stats}}.
import json, os, re, sys, time, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import ff, directo
from bs4 import BeautifulSoup
AQUI = pathlib.Path(__file__).parent
liga = json.loads((AQUI / 'liga.json').read_text())
js = [int(x) for x in os.environ.get('JORNADAS', '1-12').split('-')]
js = list(range(js[0], js[-1] + 1))
cal = directo.get(f'{directo.FF}/laliga/calendario') or ''
enl = {}
for a in BeautifulSoup(cal, 'lxml').select('a.partido'):
    fa = a.select_one('.fase'); l = a.select_one('.local img'); v = a.select_one('.visitante img')
    m = re.fullmatch(r'Jornada (\d+)', fa.get_text(strip=True)) if fa else None
    if m and int(m.group(1)) in js and l and v: enl[(int(m.group(1)), l.get('alt'), v.get('alt'))] = a['href']
por_slug, por_slug_sola = {}, {}
for jid, (n, c) in liga['jugadores'].items():
    s = liga['slugs'].get(jid, jid.split('.')[0]); por_slug.setdefault((s, c), jid); por_slug_sola.setdefault(s, []).append(jid)
out = {}
for (j, l, v), url in sorted(enl.items()):
    html = directo.get(url)
    d = out.setdefault(str(j), {'resultados': {}, 'stats': {}, 'sinId': [], 'errores': []})
    if not html: d['errores'].append(f'{l}-{v}'); continue
    jugs, (gl, gv) = ff.partido(html)
    if gl is None: d['errores'].append(f'{l}-{v} sin marcador'); continue
    d['resultados'][f'{l}-{v}'] = f'{gl}-{gv}'
    d.setdefault('crudo', {})[f'{l}-{v}'] = {k: {**x, 'eventos': None} for k, x in jugs.items()}
    for slug, st in jugs.items():
        jid = por_slug.get((slug, l)) or por_slug.get((slug, v)) or (por_slug_sola[slug][0] if len(por_slug_sola.get(slug, [])) == 1 else None)
        if not jid: d['sinId'].append(f'{slug}@{l}-{v}'); continue
        st.pop('eventos', None); d['stats'][jid] = st
    time.sleep(1)
    print(j, l, v, gl, gv, len(jugs))
pathlib.Path('historico.json').write_text(json.dumps(out, ensure_ascii=False))
