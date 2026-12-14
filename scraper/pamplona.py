"""Agenda de Pamplona y su comarca: escribe eventos-pamplona.json.

Reutiliza todo scraper.py (limpieza, duplicados, fichas, rescate de pasadas
anteriores) cambiando la ciudad con usar_ciudad(). Fuentes evaluadas el 14 dic 2026
(informe en la carpeta del proyecto, ciudades/pamplona/fuentes.md):

  La Ganzúa y conciertos.club   agregadores, las mismas funciones que en Zaragoza
  Sala Totem (Villava)          API de WordPress, la fecha va en el título
  Zentral                       HTML de Drupal, fecha sin año
  Navarra Arena                 HTML de Drupal, solo la categoría Música
  Baluarte                      HTML, sin categoría de música: filtro por palabras

  cd scraper && python pamplona.py
"""
import re
from datetime import date
from urllib.parse import urljoin

from bs4 import BeautifulSoup

import scraper as S

LOCALIDADES = ["Pamplona", "Iruña", "Pamplona/Iruña", "Pamplona-Iruña", "Villava", "Atarrabia",
               "Barañáin", "Barañain", "Burlada", "Burlata", "Ansoáin", "Antsoain", "Zizur Mayor",
               "Zizur Nagusia", "Berriozar", "Huarte", "Uharte", "Mutilva", "Aranguren", "Egüés"]

MESES_CORTOS = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6, "jul": 7, "ago": 8,
                "sep": 9, "set": 9, "oct": 10, "nov": 11, "dic": 12}
MESES_LARGOS = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7,
                "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12}


def _fecha_sin_anio(dia, mes, hoy=None):
    """Día y mes sin año: si ya pasó este año (con un margen de un mes), es del siguiente."""
    hoy = hoy or date.today()
    try:
        d = date(hoy.year, mes, dia)
    except ValueError:
        return ""
    if (hoy - d).days > 31:
        d = date(hoy.year + 1, mes, dia)
    return d.isoformat()


def _hora(txt):
    m = re.search(r"(\d{1,2})[:.h](\d{2})", txt or "")
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else ""


# ── agregadores ─────────────────────────────────────────────────────────────
def scrape_laganzua_navarra():
    evs = S.scrape_jsonld("https://www.laganzua.net/conciertos/navarra", "la ganzua")
    evs += S.scrape_jsonld("https://www.laganzua.net/conciertos/navarra-pagina-2", "la ganzua (2)")
    return evs


def scrape_conciertos_club_pamplona():
    return S.scrape_conciertos_club("navarra-pamplona-iruna", sin_candlelight=True)


# ── Sala Totem (Villava) ────────────────────────────────────────────────────
def scrape_totem():
    """API de WordPress. Título: «2027 – 8 DE ENERO // LOS ZIGARROS (SALA MAGNA)».
    Solo la categoría 4 (castellano); la 11 es la misma agenda en euskera."""
    r = S.get("https://www.salatotem.com/wp-json/wp/v2/posts?categories=4&per_page=100&_embed=wp:featuredmedia")
    if not r:
        print("  totem: sin respuesta")
        return []
    evs = []
    for p in r.json():
        bruto = S._html.unescape(p.get("title", {}).get("rendered", ""))
        m = re.match(r"\s*(\d{4})\s*[–-]\s*(\d{1,2})\s+DE\s+([A-ZÁÉÍÓÚa-záéíóú]+)\s*//\s*(.+)$", bruto)
        if not m:
            continue
        mes = MESES_LARGOS.get(S._sin_tildes(m.group(3).lower()))
        if not mes:
            continue
        try:
            fecha = date(int(m.group(1)), mes, int(m.group(2))).isoformat()
        except ValueError:
            continue
        titulo = m.group(4).strip()
        estado = "agotado" if re.search(r"sold\s*out|agotad", titulo, re.I) else ""
        if re.search(r"cancelad", titulo, re.I): estado = "cancelado"
        if re.search(r"aplazad", titulo, re.I): estado = "aplazado"
        magna = bool(re.search(r"\(\s*sala magna\s*\)", titulo, re.I))
        titulo = re.sub(r"\(\s*(sala magna|sold out|agotad[oa]s?|cancelad[oa]|aplazad[oa])\s*\)|\bsold\s*out\b", "", titulo, flags=re.I)
        titulo = S._titulo_sin_gritos(S.normalize(titulo).strip(" -–"))
        texto = S._html.unescape(re.sub(r"<[^>]+>", " ", p.get("content", {}).get("rendered", "")))
        hora = ""
        mc = re.search(r"CONCIERTO\s*:?\s*(\d{1,2}[:.]\d{2})", texto, re.I)
        mp = re.search(r"PUERTAS\s*:?\s*(\d{1,2}[:.]\d{2})", texto, re.I)
        hora = _hora((mc or mp).group(1)) if (mc or mp) else ""
        precio = None
        mpre = re.search(r"Precio\s*:?\s*(\d+(?:[,.]\d{1,2})?)\s*€", texto, re.I)
        if mpre: precio = float(mpre.group(1).replace(",", "."))
        imagen = ""
        try:
            imagen = p["_embedded"]["wp:featuredmedia"][0]["source_url"]
        except (KeyError, IndexError, TypeError):
            pass
        desc = S._recortar(texto, 300) if texto.strip() else ""
        evs.append(S.make_event(titulo, fecha, hora, "Sala Totem", p.get("link", ""), imagen,
                                ("Sala Magna. " if magna else "") + desc, precio=precio, estado=estado))
    print(f"  totem: {len(evs)} ({sum(1 for e in evs if e['hora'])} con hora)")
    return evs


# ── Zentral (Pamplona) ──────────────────────────────────────────────────────
def scrape_zentral():
    """Solo la categoría Concierto (1). «Jueves 17 Dic. 20:00h. / Sala Principal»."""
    base = "https://www.zentralpamplona.com"
    evs = []
    for pagina in range(4):
        url = f"{base}/es/agenda?field_categoria_target_id=1" + (f"&page={pagina}" if pagina else "")
        r = S.get(url)
        if not r:
            break
        soup = BeautifulSoup(r.text, "lxml")
        tarjetas = [a.find_parent("div", class_="col") for a in soup.select(".views-field-title h2 a")]
        nuevas = 0
        for t in tarjetas:
            if t is None:
                continue
            a = t.select_one(".views-field-title h2 a")
            cuando = S.normalize(t.select_one(".views-field-field-fecha-evento-1 .field-content").get_text(" ")
                                 if t.select_one(".views-field-field-fecha-evento-1 .field-content") else "")
            m = re.search(r"(\d{1,2})\s+([A-Za-zé]{3})", cuando)
            if not m or m.group(2).lower()[:3] not in MESES_CORTOS:
                continue
            fecha = _fecha_sin_anio(int(m.group(1)), MESES_CORTOS[m.group(2).lower()[:3]])
            img = t.select_one(".views-field-field-imagen img")
            ent = t.select_one(".views-field-field-tickets")
            estado = "agotado" if (t.select_one(".sold-out") or (ent and re.search(r"agotad", ent.get_text(), re.I))) else ""
            sub = t.select_one(".views-field-field-sub")
            titulo = S._titulo_sin_gritos(S.normalize(a.get_text()))
            evs.append(S.make_event(titulo, fecha, _hora(cuando), "Zentral", urljoin(base, a.get("href", "")),
                                    urljoin(base, img.get("src")) if img and img.get("src") else "",
                                    S.normalize(sub.get_text()) if sub else "", estado=estado))
            nuevas += 1
        if not nuevas or not soup.select_one(f'a[href*="page={pagina + 1}"]'):
            break
    print(f"  zentral: {len(evs)}")
    return evs


# ── Navarra Arena ───────────────────────────────────────────────────────────
NO_CONCIERTO = re.compile(r"bertsolari|bertso|txapelketa|congreso|feria|exposici|gala de premios|campeonato", re.I)


def scrape_navarra_arena():
    base = "https://www.navarrarena.com"
    r = S.get(base + "/es/agenda")
    if not r:
        print("  navarra arena: sin respuesta")
        return []
    soup = BeautifulSoup(r.text, "lxml")
    evs = []
    for t in soup.select("div.titular"):
        if "Música" not in (t.get("class") or []):
            continue
        tit = t.select_one("div.titulo div.titulo")
        enlace = t.select_one("div.titulo a")
        if not tit:
            continue
        titulo = S.normalize(tit.get_text())
        if NO_CONCIERTO.search(titulo):
            continue
        f = S.normalize(t.select_one("span.fecha").get_text()) if t.select_one("span.fecha") else ""
        m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})\s*$", f)  # en un rango «14-17.01.2027» vale el último día
        mi = re.match(r"(\d{1,2})-(\d{1,2})\.(\d{1,2})\.(\d{4})", f)
        if mi:  # rango de días: se publica el primero
            fecha = f"{mi.group(4)}-{int(mi.group(3)):02d}-{int(mi.group(1)):02d}"
        elif m:
            fecha = f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
        else:
            continue
        hora = _hora(t.select_one("span.hora").get_text()) if t.select_one("span.hora") else ""
        tarjeta = t.find_parent("div", class_="col")
        img = tarjeta.select_one(".views-field-field-img-agenda img") if tarjeta else None
        sub = t.select_one("div.subtitulo")
        evs.append(S.make_event(titulo, fecha, hora, "Navarra Arena",
                                urljoin(base, enlace.get("href", "")) if enlace else base + "/es/agenda",
                                urljoin(base, img.get("src")) if img and img.get("src") else "",
                                S.normalize(sub.get_text()) if sub else ""))
    print(f"  navarra arena: {len(evs)}")
    return evs


# ── Baluarte ────────────────────────────────────────────────────────────────
BAL_SI = re.compile(r"concierto|orquesta|orkestra|\bosn\b|sinf[oó]nic|filarm|recital|coro\b|gospel|\btour\b|\bgira\b|"
                    r"jazz|m[uú]sica|cuarteto|quinteto|tr[ií]o\b|piano|banda\b|tributo|zarzuela|[oó]pera|flamenco|cantante", re.I)
BAL_NO = re.compile(r"congreso|jornada|exposici|bel[eé]n|hackathon|asamblea|simposio|feria|conferencia|charla|"
                    r"premios|graduaci|teatro\b|monólogo|mon[oó]logo|humor|danza|ballet|magia|circo|cine\b|tarjeta regalo|"
                    r"lago de los cisnes|cascanueces|bella durmiente", re.I)


def scrape_baluarte():
    base = "https://www.baluarte.com"
    r = S.get(base + "/es/agenda")
    if not r:
        print("  baluarte: sin respuesta")
        return []
    soup = BeautifulSoup(r.text, "lxml")
    evs, fuera, anio = [], 0, date.today().year
    for el in soup.select("div.year-divider, a.bal__eventcard--evento"):
        if "year-divider" in (el.get("class") or []):
            ma = re.search(r"(20\d\d)", el.get_text())
            if ma: anio = int(ma.group(1))
            continue
        if "bal__eventcard--nicdo" in (el.get("class") or []):
            continue
        tit = el.select_one("h2.bal__eventcard-title")
        if not tit:
            continue
        titulo = S.normalize(tit.get_text())
        ciclo = S.normalize(el.select_one(".bal__eventcard-ciclo").get_text()) if el.select_one(".bal__eventcard-ciclo") else ""
        texto = f"{titulo} {ciclo}"
        if BAL_NO.search(texto) or not BAL_SI.search(texto):
            fuera += 1
            continue
        mes_txt = S.normalize(el.select_one(".bal__eventcard-month").get_text()).lower() if el.select_one(".bal__eventcard-month") else ""
        dia_txt = S.normalize(el.select_one(".bal__eventcard-day").get_text()) if el.select_one(".bal__eventcard-day") else ""
        mes = MESES_CORTOS.get(S._sin_tildes(mes_txt)[:3]) or MESES_LARGOS.get(S._sin_tildes(mes_txt))
        md = re.search(r"\d{1,2}", dia_txt)
        if not mes or not md:
            continue
        try:
            fecha = date(anio, mes, int(md.group(0))).isoformat()
        except ValueError:
            continue
        mas = S.normalize(el.select_one(".bal__eventcard-more").get_text(" ")) if el.select_one(".bal__eventcard-more") else ""
        todo = el.get_text(" ")
        estado = ("cancelado" if re.search(r"cancelad", todo, re.I) else
                  "agotado" if re.search(r"entradas agotadas|agotad", todo, re.I) else "")
        img = el.select_one(".bal__eventcard-img img")
        evs.append(S.make_event(titulo, fecha, _hora(mas), "Baluarte", urljoin(base, el.get("href", "")),
                                urljoin(base, img.get("src")) if img and img.get("src") else "",
                                " · ".join(x for x in (ciclo, mas.split("|")[0].strip()) if x), estado=estado))
    print(f"  baluarte: {len(evs)} conciertos ({fuera} tarjetas que no son música)")
    return evs


SCRAPERS = [
    ("La Ganzua Navarra", scrape_laganzua_navarra),
    ("Conciertos.club Pamplona", scrape_conciertos_club_pamplona),
    ("Sala Totem", scrape_totem),
    ("Zentral", scrape_zentral),
    ("Navarra Arena", scrape_navarra_arena),
    ("Baluarte", scrape_baluarte),
]

if __name__ == "__main__":
    S.usar_ciudad("Pamplona", "salas-pamplona.json", LOCALIDADES)
    S.main(SCRAPERS, salida="eventos-pamplona.json")
