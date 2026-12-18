"""Genera páginas estáticas para buscadores a partir de los datos de cada ciudad.

Se ejecuta en GitHub Actions justo después de scraper.py y escribe en la raíz del
repo (la carpeta que sirve GitHub Pages). Todo cuelga de la ciudad, para poder
sumar ciudades. Desde el 14 dic 2026 las URL son planas, con la ciudad en el nombre
(decidido por Victor, más cerca de la raíz):

  /conciertos-<ciudad>/                           agenda completa, por meses
  /conciertos-<ciudad>/<fecha-titulo-sala>/       una página por concierto, con MusicEvent
  /conciertos-hoy-<ciudad>/                       hoy y los dos días siguientes
  /conciertos-fin-de-semana-<ciudad>/             el próximo viernes a domingo
  /salas-conciertos-<ciudad>/  y  /salas-conciertos-<ciudad>/<id>/
  /conciertos-<ciudad>/anteriores/[<aaaa-mm>/]  histórico de conciertos ya celebrados
  /<ciudad>/                                      la app (PWA) de la ciudad, sale de app.html
  /sitemap.xml  /robots.txt  /landings.css  /404.html   (comunes)

Las URL anteriores (/<ciudad>/conciertos-hoy/, /<ciudad>/concierto/<slug>/…) siguen
existiendo como páginas puente que redirigen a la nueva (GitHub Pages no hace 301).

Para sumar una ciudad: una entrada en CIUDADES con sus ficheros de datos y su mapa.

Histórico (desde el 18 dic 2026, decidido por Victor): cada concierto con página se
guarda en historico.json con su URL. Cuando pasa, su página sigue publicada como
«ya celebrado» (sin MusicEvent y fuera del sitemap), en vez de dar 404, y se enlaza
desde su sala y desde /conciertos-<ciudad>/anteriores/. Si las fuentes lo quitan
antes de su fecha (se cayó o cambió), su URL pasa a ser una página puente a la sala. historico.json lo commitea
el bot; si se pierde, se pierden las páginas de los conciertos pasados.

Google solo muestra eventos en sus resultados desde páginas de un único evento,
así que el marcado MusicEvent va solo en las páginas de concierto.

Textos propios: no se publican las descripciones de las fuentes ni se enlazan o
nombran las fuentes. Los títulos se limpian de coletillas («Concierto de X en
Zaragoza», mayúsculas sostenidas) y el texto de cada concierto se escribe a partir
de sus datos, con variantes estables por concierto.

Solo usa la biblioteca estándar.
  python scraper/landings.py          genera todo
  python scraper/landings.py --rutas  imprime las rutas generadas (para git add)
"""
import datetime as dt
import hashlib
import html
import json
import os
import pathlib
import re
import shutil
import sys
import unicodedata
from zoneinfo import ZoneInfo

RAIZ = pathlib.Path(__file__).resolve().parent.parent
SITIO = "https://pinplan.es"

# Una entrada por ciudad. "app" es la ruta de la agenda (la PWA) de esa ciudad;
# "cp", el inicio de sus códigos postales; "centro", el centro del mapa.
CIUDADES = {
    "zaragoza": {"nombre": "Zaragoza", "region": "Aragón", "zona": "Europe/Madrid",
                 "eventos": "eventos.json", "salas": "salas.json", "app": "/zaragoza/",
                 "cp": "50", "centro": [41.6505, -0.8890],
                 "instagram": "https://www.instagram.com/pinplan_zaragoza/"},
    "pamplona": {"nombre": "Pamplona", "region": "Navarra", "zona": "Europe/Madrid",
                 "eventos": "eventos-pamplona.json", "salas": "salas-pamplona.json", "app": "/pamplona/",
                 "cp": "31", "centro": [42.8150, -1.6440],
                 "instagram": ""},  # [PENDIENTE] la cuenta de Pamplona la crea Victor
}
# Ciudades anunciadas que aún no tienen datos: salen como «Próximamente», sin enlace.
PROXIMAS = {}
# Ciudades que tuvieron URL /<ciudad>/conciertos-hoy/… antes del 14 dic 2026: llevan páginas puente.
CON_URL_VIEJAS = {"zaragoza"}
# Páginas de cada ciudad: nombre lógico → carpeta plana ({c} es el id de la ciudad).
RUTAS = {"conciertos": "conciertos-{c}", "concierto": "conciertos-{c}",
         "conciertos-hoy": "conciertos-hoy-{c}", "conciertos-fin-de-semana": "conciertos-fin-de-semana-{c}",
         "salas": "salas-conciertos-{c}"}


def carpetas_ciudad(cid):
    """Carpetas de la raíz que genera cada ciudad (se borran y rehacen en cada ejecución)."""
    return sorted({v.format(c=cid) for v in RUTAS.values()} | {cid})
COMUNES = ["sitemap.xml", "robots.txt", "landings.css", "404.html", "slugs.json", "historico.json"]

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
TIPO_TXT = {"tributo": "Tributo", "clasica": "Clásica", "candlelight": "Candlelight",
            "jam": "Jam", "dj": "DJ"}
SIN_SALA = {"", "por determinar", "por confirmar"}
ESTADO_SCHEMA = {"cancelado": "https://schema.org/EventCancelled", "aplazado": "https://schema.org/EventPostponed"}
ESTADO_TXT = {"cancelado": "Concierto cancelado", "aplazado": "Concierto aplazado: pendiente de nueva fecha"}
MEMORIA = "slugs.json"
HISTORICO = "historico.json"
# Un concierto que desaparece de las fuentes antes de la víspera de su fecha no se da
# por celebrado (pudo caerse): su página deja de existir, como hasta ahora.
MARGEN_VISTO = 1
# Conciertos anteriores que se enseñan en la página de cada sala.
ANTERIORES_SALA = 12


# ── utilidades ──────────────────────────────────────────────────────────────
def e(s):
    """Texto seguro para HTML."""
    return html.escape(str(s or ""), quote=True)


def limpio(s):
    return re.sub(r"\s+", " ", html.unescape(str(s or ""))).strip()


def slug(s, largo=60):
    s = unicodedata.normalize("NFKD", limpio(s).lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:largo].rstrip("-") or "concierto"


def elegir(opciones, semilla):
    """Variante estable: el mismo concierto recibe siempre la misma frase."""
    h = int(hashlib.md5(semilla.encode()).hexdigest(), 16)
    return opciones[h % len(opciones)]


_ENLACES = {"de", "del", "y", "e", "la", "las", "el", "los", "en", "a", "al", "con", "por", "para", "o"}
_VOCAL = re.compile(r"[AEIOUÁÉÍÓÚÜaeiouáéíóúü]")


def _mayus(w):
    letras = [c for c in w if c.isalpha()]
    return len(letras) >= 2 and all(c.isupper() for c in letras) and bool(_VOCAL.search(w))


def _capitalizar(w, primera):
    base = re.sub(r"[^\w]", "", w).lower()
    if base in _ENLACES and not primera:
        return w.lower()
    return re.sub(r"[^\W\d_]+", lambda m: m.group(0)[0] + m.group(0)[1:].lower(), w)


def titulo_limpio(t, ciudad):
    """Quita coletillas de las fuentes y las mayúsculas sostenidas.
    'Concierto de Wim Mertens en Zaragoza' -> 'Wim Mertens';
    'Desconcierto con ESTER VALLEJO' -> 'Desconcierto con Ester Vallejo'.
    Las siglas sin vocales (SFDK) y las palabras sueltas en mayúsculas se respetan."""
    t = limpio(t)
    c = re.escape(ciudad)
    t = re.sub(rf"^concierto de\s+(.+?)\s+en\s+{c}$", r"\1", t, flags=re.I)
    t = re.sub(rf"\s+en\s+{c}(\s+20\d\d)?\s*$", "", t, flags=re.I)
    t = re.sub(rf"\s*[·|–—-]\s*{c}\s*$", "", t, flags=re.I)
    palabras = t.split(" ")
    # una racha de palabras en mayúsculas puede llevar enlaces en medio («LÁGRIMAS de MERMELADA»)
    marcas = [_mayus(w) or w.lower() in _ENLACES or w == "&" for w in palabras]
    i = 0
    while i < len(palabras):
        if not marcas[i]:
            i += 1
            continue
        j = i
        while j < len(palabras) and marcas[j]:
            j += 1
        if sum(1 for w in palabras[i:j] if _mayus(w) and w.lower() not in _ENLACES) >= 2:
            for k in range(i, j):
                palabras[k] = _capitalizar(palabras[k], k == 0)
        i = j
    return " ".join(palabras).strip(" .") or limpio(t)


def fecha_larga(d, con_anio=False):
    t = f"{DIAS[d.weekday()]} {d.day} de {MESES[d.month - 1]}"
    return t + (f" de {d.year}" if con_anio else "")


def precio_txt(p):
    if p == 0:
        return "Gratis"
    if isinstance(p, (int, float)):
        return "Desde " + (f"{p:.2f}".replace(".", ",") if p % 1 else str(int(p))) + " €"
    return ""


_VACIAS = {"de", "del", "y", "en", "a", "al", "con", "por", "para", "un", "una", "the", "los", "las",
           "el", "la", "concierto", "gira", "tour", "presenta", "tributo", "candlelight"}


def palabras(t):
    return {w for w in slug(t, 300).split("-") if len(w) > 1 and w not in _VACIAS and not re.fullmatch(r"20\d\d", w)}


# ── datos de una ciudad ─────────────────────────────────────────────────────
class Ciudad:
    def __init__(self, cid, conf, hoy, memoria, historico=None):
        self.id, self.conf, self.hoy = cid, conf, hoy
        self.nombre = conf["nombre"]
        self.zona = ZoneInfo(conf["zona"])
        self.base = f"/{cid}"
        crudo = json.loads((RAIZ / conf["eventos"]).read_text(encoding="utf-8"))
        self.crudo = crudo
        self.salas = json.loads((RAIZ / conf["salas"]).read_text(encoding="utf-8"))["salas"]
        self.por_nombre = {s["nombre"].lower(): s for s in self.salas}
        self.memoria = {k: v for k, v in memoria.get(cid, {}).items() if k.split("|")[0] >= hoy.isoformat()}
        self.usados = set()

        evs, vistos = [], set()
        for ev in crudo.get("eventos", []):
            # mismo criterio que dedupEvents() de index.html
            clave = re.sub(r"\s+", "", str(ev.get("titulo") or "").lower())[:30] + "|" + str(ev.get("fecha"))
            if clave in vistos or not self.preparar(ev):
                continue
            vistos.add(clave)
            evs.append(ev)
        evs.sort(key=lambda x: (x["fecha"], x.get("hora") or "99:99", x["_t"].lower()))
        for ev in evs:
            ev["_pagina"] = ev["_sala"] is not None  # sin dirección no hay MusicEvent válido
            if ev["_pagina"]:
                ev["_slug"] = self.slug_para(ev)
        self.eventos = evs

        # Cancelados y aplazados: fuera de los listados, pero su página sigue
        # publicada con el estado (Google pide marcarlos, no borrarlos).
        publicados = {ev.get("_slug") for ev in evs}
        self.caidos = []
        for c in crudo.get("cancelados", []):
            if not self.preparar(c) or not c["_sala"] or c.get("estado") not in ESTADO_SCHEMA:
                continue
            c["_pagina"] = True
            c["_slug"] = self.slug_para(c)  # la URL que tenía cuando estaba publicado
            if c["_slug"] not in publicados:
                self.caidos.append(c)

        self.dias = {}
        self.por_sala = {}
        for ev in self.eventos:
            self.dias.setdefault(ev["_d"], []).append(ev)
            if ev["_sala"]:
                self.por_sala.setdefault(ev["_sala"]["id"], []).append(ev)

        # Histórico: se apunta (o refresca) cada concierto con página; los pasados salen de aquí.
        self.archivo = dict((historico or {}).get(cid, {}))
        vivos = set()
        for ev in self.eventos + self.caidos:
            if ev["_pagina"]:
                self.archivo[ev["_slug"]] = self.registro(ev)
                vivos.add(ev["_slug"])
        self.pasados, self.retirados = [], []
        for s_, r in self.archivo.items():
            ev = self.desde_registro(s_, r)
            if not ev or s_ in vivos:
                continue
            if ev["_d"] < hoy and r.get("visto", "") >= (ev["_d"] - dt.timedelta(days=MARGEN_VISTO)).isoformat():
                self.pasados.append(ev)
            else:  # quitado de las fuentes antes de su fecha: su URL manda a otra página
                self.retirados.append(ev)
        self.pasados.sort(key=lambda x: (x["fecha"], x.get("hora") or "99:99", x["_t"].lower()))
        self.pasados_dia, self.pasados_sala = {}, {}
        for ev in self.pasados:
            self.pasados_dia.setdefault(ev["_d"], []).append(ev)
            self.pasados_sala.setdefault(ev["_sala"]["id"], []).append(ev)

    def registro(self, ev):
        """Lo que hace falta para pintar la página cuando el concierto ya haya pasado."""
        s = ev["_sala"]
        r = {"titulo": ev["_t"], "fecha": ev["fecha"], "hora": ev.get("hora") or "",
             "sala": s["id"], "sala_nombre": s["nombre"], "direccion": s.get("direccion", ""),
             "precio": ev.get("precio") if isinstance(ev.get("precio"), (int, float)) else None,
             "tipo": ev.get("tipo") or "", "estado": ev.get("estado") or "",
             "imagen": ev.get("imagen") if str(ev.get("imagen", "")).startswith("http") else "",
             "artistas": [limpio(a) for a in ev.get("artistas") or []],
             "visto": self.hoy.isoformat()}
        return {k: v for k, v in r.items() if v not in ("", None, [])}

    def desde_registro(self, slug_, r):
        try:
            d = dt.date.fromisoformat(r["fecha"])
        except (KeyError, TypeError, ValueError):
            return None
        sala = next((s for s in self.salas if s["id"] == r.get("sala")), None)
        if not sala:  # sala dada de baja: se conservan sus datos, sin enlace a su página
            sala = {"id": r.get("sala", ""), "nombre": r.get("sala_nombre", ""), "direccion": r.get("direccion", ""), "_baja": True}
        return {"titulo": r.get("titulo", ""), "_t": r.get("titulo", ""), "fecha": r["fecha"], "_d": d,
                "hora": r.get("hora", ""), "precio": r.get("precio"), "tipo": r.get("tipo", ""),
                "estado": r.get("estado", ""), "imagen": r.get("imagen", ""), "artistas": r.get("artistas", []),
                "_sala": sala, "_slug": slug_, "_pagina": True, "_pasado": True}

    def enlace_sala(self, s):
        return f'<a href="{self.url("salas", s["id"])}">{e(s["nombre"])}</a>' if not s.get("_baja") else e(s["nombre"])

    def preparar(self, ev):
        try:
            ev["_d"] = dt.date.fromisoformat(ev["fecha"])
        except (KeyError, TypeError, ValueError):
            return False
        if ev["_d"] < self.hoy:
            return False
        ev["_t"] = titulo_limpio(ev.get("titulo"), self.nombre)
        ev["_sala"] = self.sala_de(ev.get("sala"))
        return True

    def sala_de(self, nombre):
        n = limpio(nombre).lower()
        if n in SIN_SALA or n == self.nombre.lower():
            return None
        if n in self.por_nombre:
            return self.por_nombre[n]
        for s in self.salas:
            if any(k.lower() in n for k in s.get("keywords", [])):
                return s
        return None

    # Memoria de URL (slugs.json, la commitea el bot): el título ganador cambia según
    # qué fuentes respondan, y una URL que cambia pierde lo indexado y rompe los
    # enlaces compartidos. Cada concierto conserva la primera URL que tuvo: misma
    # fecha, misma sala y alguna palabra del título en común.
    def slug_para(self, ev):
        clave = f"{ev['fecha']}|{ev['_sala']['id']}"
        P = palabras(ev["_t"])
        entradas = self.memoria.setdefault(clave, [])
        mejor, comunes = None, 0
        for ent in entradas:
            n = len(P & set(ent["palabras"]))
            if ent["slug"] not in self.usados and n > comunes:
                mejor, comunes = ent, n
        if mejor:
            mejor["palabras"] = sorted(P | set(mejor["palabras"]))
            s = mejor["slug"]
        else:
            base = f"{ev['fecha']}-{slug(ev['_t'], 50)}-{ev['_sala']['id']}"
            s, i = base, 2
            while s in self.usados or any(x["slug"] == s for x in entradas):
                s, i = f"{base}-{i}", i + 1
            entradas.append({"slug": s, "palabras": sorted(P)})
        self.usados.add(s)
        return s

    def sala_texto(self, ev):
        """Nombre de la sala para los textos; None si la fuente no la dice."""
        if ev["_sala"]:
            return ev["_sala"]["nombre"]
        n = re.sub(rf",?\s*({re.escape(self.nombre)}|España|Spain|{self.conf.get("cp", "50")}\d{{3}})\b", "", limpio(ev.get("sala")), flags=re.I).strip(" ,")
        return None if n.lower() in SIN_SALA or n.lower() == self.nombre.lower() else n

    def nombre_sala(self, ev):
        return self.sala_texto(ev) or "Sala por confirmar"

    def url(self, nombre, *resto):
        return "/" + "/".join([RUTAS[nombre].format(c=self.id), *resto]) + "/"

    def url_vieja(self, nombre, *resto):
        """La URL que tenía la misma página hasta el 14 dic 2026."""
        return "/".join([self.base, nombre, *resto]) + "/"


# ── plantilla ───────────────────────────────────────────────────────────────
CSS = """
:root{--y:#F5FF00;--r:#E8351A;--bg:#0a0a0a;--panel:#131313;--text:#f3f3f3;--subtext:#a1a1a1;--border:#2b2b2b;--acc:var(--y);--on:#0e0e0c;
--mono:'Martian Mono',ui-monospace,monospace;--sans:'Atkinson Hyperlegible Next',system-ui,sans-serif;}
html[data-theme=day]{--bg:#f3f1ea;--panel:#fbfaf6;--text:#251815;--subtext:#60514f;--border:#d8d3c6;--acc:var(--r);--on:#fff;}
*{box-sizing:border-box;margin:0;padding:0;}
body{font-family:var(--sans);color:var(--text);background:var(--bg);-webkit-font-smoothing:antialiased;line-height:1.5;}
a{color:inherit;}
.logo,h1,h2,.hora,.ev-t,.btn,.tag,.nav a{font-family:var(--mono);font-stretch:75%;font-weight:800;text-transform:uppercase;}
i.c{font-style:normal;color:var(--acc);}
.wrap{max-width:560px;margin:0 auto;padding:0 1.25rem;}
header{border-bottom:3px solid var(--text);}
header .wrap{display:flex;align-items:center;justify-content:space-between;gap:.75rem;padding-top:.8rem;padding-bottom:.6rem;}
.logo{font-size:1.55rem;letter-spacing:-.04em;line-height:1;text-transform:none;text-decoration:none;}
.abrir{font-family:var(--mono);font-stretch:75%;font-weight:800;text-transform:uppercase;font-size:.7rem;text-decoration:none;background:var(--acc);color:var(--on);padding:.5rem .7rem;}
main{padding:1.4rem 0 2rem;}
.miga{font-size:.72rem;color:var(--subtext);margin-bottom:.8rem;}
.miga a{color:var(--subtext);}
h1{font-size:1.7rem;line-height:1.05;letter-spacing:-.03em;}
.intro{color:var(--subtext);margin:.7rem 0 1.2rem;font-size:.98rem;}
.intro a{color:var(--text);}
h2{font-size:1rem;letter-spacing:-.01em;margin:1.6rem 0 .3rem;padding-bottom:.35rem;border-bottom:1px solid var(--border);}
h2 small{color:var(--subtext);font-weight:400;font-size:.7rem;}
.lista{list-style:none;}
.ev{display:grid;grid-template-columns:64px minmax(0,1fr);gap:.7rem;padding:.7rem 0;border-top:1px solid var(--border);}
.ev:first-child{border-top:none;}
.hora{font-size:1.25rem;letter-spacing:-.06em;line-height:1.1;}
.ev-t{font-size:.86rem;line-height:1.2;text-decoration:none;display:block;overflow-wrap:anywhere;}
a.ev-t:hover{color:var(--acc);}
.ev-s{font-size:.82rem;color:var(--subtext);margin-top:.15rem;}
.tag{display:inline-block;font-size:.56rem;letter-spacing:.03em;line-height:1;padding:.22rem .32rem;border:1px solid var(--border);color:var(--subtext);margin:.3rem .3rem 0 0;}
.tag.acc{border-color:var(--acc);color:var(--acc);}
.vacio{color:var(--subtext);padding:.8rem 0;}
.nav{display:flex;flex-wrap:wrap;gap:.5rem;margin:1.8rem 0 0;}
.nav a{font-size:.68rem;text-decoration:none;border:1.5px solid var(--border);padding:.45rem .6rem;}
.nav a:hover{border-color:var(--acc);}
.ficha img{width:100%;aspect-ratio:16/9;object-fit:cover;background:var(--panel);margin:1rem 0 .4rem;display:block;}
.datos{margin:1rem 0;border-top:1px solid var(--border);}
.datos div{display:grid;grid-template-columns:90px 1fr;gap:.7rem;padding:.55rem 0;border-bottom:1px solid var(--border);font-size:.95rem;}
.datos dt{font-family:var(--mono);font-stretch:75%;font-weight:800;text-transform:uppercase;font-size:.66rem;color:var(--subtext);padding-top:.2rem;}
.btns{display:flex;flex-wrap:wrap;gap:.5rem;margin:1.2rem 0;}
.patro{display:block;border-top:1px solid var(--border);padding:.7rem 0;text-decoration:none;color:inherit;}
.patro-tag{display:block;font-family:var(--mono);font-stretch:75%;font-weight:800;text-transform:uppercase;font-size:.58rem;letter-spacing:.08em;color:var(--subtext);margin-bottom:.35rem;}
.patro img{display:block;width:100%;aspect-ratio:4/1;object-fit:cover;background:var(--panel);}
li[data-patro]:empty,div[data-patro]:empty{display:none;}
.btn{font-size:.72rem;text-decoration:none;padding:.65rem .8rem;border:2px solid var(--text);}
.btn.pri{background:var(--acc);border-color:var(--acc);color:var(--on);}
.aviso{background:var(--r);color:#fff;font-family:var(--mono);font-stretch:75%;font-weight:800;text-transform:uppercase;font-size:.78rem;padding:.6rem .8rem;margin:1rem 0;}
.aviso.pas{background:none;color:var(--subtext);border:1.5px solid var(--border);}
.mas{font-size:.82rem;margin-top:.6rem;}
footer{border-top:3px solid var(--text);padding:1rem 0 2.5rem;font-size:.75rem;color:var(--subtext);}
footer .wrap{display:flex;flex-wrap:wrap;gap:.4rem 1.1rem;}
footer a{color:var(--text);text-decoration:none;font-family:var(--mono);font-stretch:75%;font-weight:800;text-transform:uppercase;font-size:.66rem;}
"""
CSS_V = hashlib.sha1(CSS.encode()).hexdigest()[:8]  # cambia la URL solo si cambia el estilo

# Banner de publicidad (concierto y sala): lo pinta /patrocinio.js en el navegador con
# el anunciante del día de /patrocinios.json, o un cartel propio si no hay ninguno.
try:
    JS_PATRO_V = hashlib.sha1((RAIZ / "patrocinio.js").read_bytes()).hexdigest()[:8]
except OSError:
    JS_PATRO_V = ""

# Oculta los días que ya han pasado si la página se lee antes de la siguiente
# actualización (el bot corre a las 8:00, 12:00, 16:00 y 21:00 de Madrid).
JS_PASADO = """<script>(function(){try{var n=new Date(new Date().toLocaleString('en-US',{timeZone:'%s'}));
var h=n.getFullYear()+'-'+String(n.getMonth()+1).padStart(2,'0')+'-'+String(n.getDate()).padStart(2,'0');
document.querySelectorAll('[data-fecha]').forEach(function(x){if(x.getAttribute('data-fecha')<h)x.remove();});}catch(e){}})();</script>"""


def pagina(ruta, titulo, descripcion, cuerpo, *, ciudad=None, jsonld=None, indexar=True,
           ocultar_pasado=False, imagen=None):
    url = SITIO + ruta
    extra = ""
    if jsonld:
        extra += '<script type="application/ld+json">' + json.dumps(jsonld, ensure_ascii=False).replace("</", "<\\/") + "</script>\n"
    if indexar:
        extra += f'<link rel="canonical" href="{url}">\n'
    else:
        extra += '<meta name="robots" content="noindex,follow">\n'
    if imagen:
        extra += f'<meta property="og:image" content="{e(imagen)}">\n'
    app = ciudad.conf["app"] if ciudad else "/"
    insta = (f'<a href="{ciudad.conf["instagram"]}" rel="noopener">Instagram</a>'
             if ciudad and ciudad.conf.get("instagram") else "")
    if ciudad:
        nav = (f'<nav class="nav" aria-label="Más conciertos en {e(ciudad.nombre)}">'
               f'<a href="{ciudad.url("conciertos-hoy")}">Conciertos hoy</a>'
               f'<a href="{ciudad.url("conciertos-fin-de-semana")}">Este fin de semana</a>'
               f'<a href="{ciudad.url("conciertos")}">Agenda completa</a>'
               f'<a href="{ciudad.url("salas")}">Salas</a></nav>')
        pie = f"Pin:Plan · Conciertos en {e(ciudad.nombre)}, actualizados cuatro veces al día."
        zona = ciudad.conf["zona"]
    else:
        nav, pie, zona = "", "Pin:Plan · Conciertos en directo, actualizados cuatro veces al día.", "Europe/Madrid"
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="theme-color" content="#0a0a0a">
<script>try{{if(localStorage.getItem("pinplan_tema")==="day")document.documentElement.dataset.theme="day";}}catch(e){{}}</script>
<title>{e(titulo)}</title>
<meta name="description" content="{e(descripcion)}">
<meta property="og:title" content="{e(titulo)}">
<meta property="og:description" content="{e(descripcion)}">
<meta property="og:type" content="website">
<meta property="og:url" content="{url}">
<meta property="og:locale" content="es_ES">
{extra}<link rel="icon" href="/icons/icon-192.png">
<link rel="apple-touch-icon" href="/icons/icon-192.png">
<script defer src="https://cloud.umami.is/script.js" data-website-id="6166c3d4-8300-4385-b758-9d9187494425"></script>
<script defer src="https://static.cloudflareinsights.com/beacon.min.js" data-cf-beacon='{{"token": "0fa967989c9c42b2afee69bf58ebf8bc"}}'></script>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Martian+Mono:wdth,wght@75,400..800&family=Atkinson+Hyperlegible+Next:wght@400;700&display=swap" rel="stylesheet">
<link rel="stylesheet" href="/landings.css?v={CSS_V}">
</head>
<body{f' data-ciudad="{ciudad.id}"' if ciudad else ''}>
<header><div class="wrap"><a class="logo" href="{app}" aria-label="Pin:Plan, abrir la agenda">Pin<i class="c">:</i>Plan</a><a class="abrir" href="{app}" data-umami-event="landing-abrir-app">Abrir la agenda</a></div></header>
<main><div class="wrap">
{cuerpo}
{nav}
</div></main>
<footer><div class="wrap"><span>{pie}</span><a href="{app}">Agenda</a>{insta}<a href="/">Ciudades</a></div></footer>
{(JS_PASADO % zona) if ocultar_pasado else ""}
{f'<script defer src="/patrocinio.js?v={JS_PATRO_V}"></script>' if JS_PATRO_V and "data-patro" in cuerpo else ""}
</body>
</html>
"""


def tarjeta(ev, c, con_fecha=False, con_sala=True):
    hora = e(ev.get("hora")) or "--:--"
    titulo = e(ev["_t"])
    t = (f'<a class="ev-t" href="{c.url("concierto", ev["_slug"])}">{titulo}</a>' if ev["_pagina"]
         else f'<span class="ev-t">{titulo}</span>')
    sala_html = c.enlace_sala(ev["_sala"]) if ev["_sala"] else e(c.nombre_sala(ev))
    sub = fecha_larga(ev["_d"]).capitalize() if con_fecha else ""
    if con_sala:
        sub = f"{sub} · {sala_html}" if sub else sala_html
    tags = []
    if TIPO_TXT.get(ev.get("tipo")):
        tags.append(f'<span class="tag">{TIPO_TXT[ev["tipo"]]}</span>')
    if ev.get("precio") == 0:
        tags.append('<span class="tag acc">Gratis</span>')
    return (f'<li class="ev" data-fecha="{ev["fecha"]}"><div class="hora">{hora}</div>'
            f'<div>{t}<div class="ev-s">{sub}</div>{"".join(tags)}</div></li>')


def bloque_dia(d, evs, c, titulo=None, patro=None):
    n = len(evs)
    cuenta = f"{n} concierto{'s' if n != 1 else ''}" if n else "sin conciertos"
    filas = [tarjeta(ev, c) for ev in evs]
    if patro and filas:  # banner de publicidad tras el 3.er concierto, o al final si hay menos
        filas.insert(min(3, n), f'<li data-patro="{patro}"></li>')
    filas = "".join(filas) or '<li class="vacio">No tenemos conciertos para este día.</li>'
    return (f'<section data-fecha="{d.isoformat()}"><h2>{e(titulo or fecha_larga(d).capitalize())} <small>· {cuenta}</small></h2>'
            f'<ul class="lista">{filas}</ul></section>')


# ── páginas de listado ──────────────────────────────────────────────────────
def pagina_hoy(c):
    hoy, n = c.hoy, len(c.dias.get(c.hoy, []))
    bloques, patro = [], "hoy"
    for i, cab in enumerate(["Hoy", "Mañana", None]):
        d = hoy + dt.timedelta(days=i)
        evs = c.dias.get(d, [])
        bloques.append(bloque_dia(d, evs, c, f"{cab} · {fecha_larga(d)}" if cab else None, patro))
        if evs:
            patro = None  # un solo banner por página, en el primer día con conciertos
    intro = (f"Hoy, {fecha_larga(hoy)}, hay {n} concierto{'s' if n != 1 else ''} en {c.nombre}. " if n
             else f"Hoy, {fecha_larga(hoy)}, no tenemos conciertos en {c.nombre}. ")
    intro += "Juntamos la música en directo de toda la ciudad, de la sala pequeña al auditorio, y la actualizamos cuatro veces al día."
    cuerpo = f'<h1>Conciertos en {e(c.nombre)} hoy</h1><p class="intro">{e(intro)}</p>' + "".join(bloques)
    return pagina(c.url("conciertos-hoy"), f"Conciertos en {c.nombre} hoy · Pin:Plan",
                  f"Qué conciertos hay hoy en {c.nombre}: hora, sala y precio de toda la música en directo de la ciudad, actualizado cuatro veces al día.",
                  cuerpo, ciudad=c, ocultar_pasado=True)


def pagina_finde(c):
    hoy, wd = c.hoy, c.hoy.weekday()
    viernes = hoy if wd == 4 else (hoy - dt.timedelta(days=wd - 4) if wd > 4 else hoy + dt.timedelta(days=4 - wd))
    fechas = [viernes + dt.timedelta(days=i) for i in range(3) if viernes + dt.timedelta(days=i) >= hoy]
    total = sum(len(c.dias.get(d, [])) for d in fechas)
    rango = (f"del {fechas[0].day} al {fechas[-1].day} de {MESES[fechas[-1].month - 1]}" if len(fechas) > 1
             else fecha_larga(fechas[0]))
    intro = f"Este fin de semana, {rango}, hay {total} conciertos en {c.nombre}, con hora, sala y precio."
    bloques, patro = [], "finde"
    for d in fechas:
        evs = c.dias.get(d, [])
        bloques.append(bloque_dia(d, evs, c, patro=patro))
        if evs:
            patro = None  # un solo banner por página, en el primer día con conciertos
    cuerpo = (f'<h1>Conciertos en {e(c.nombre)} este fin de semana</h1><p class="intro">{e(intro)}</p>'
              + "".join(bloques))
    return pagina(c.url("conciertos-fin-de-semana"), f"Conciertos en {c.nombre} este fin de semana · Pin:Plan",
                  f"Conciertos en {c.nombre} este fin de semana ({rango}): {total} planes de música en directo con hora, sala y precio.",
                  cuerpo, ciudad=c, ocultar_pasado=True)


def pagina_agenda(c):
    anios = sorted({d.year for d in c.dias}) or [c.hoy.year]
    anios_txt = f"{anios[0]}-{anios[-1]}" if len(anios) > 1 else str(anios[0])
    meses = {}
    for d in sorted(c.dias):
        meses.setdefault((d.year, d.month), []).extend(c.dias[d])
    secciones = ""
    for (a, m), evs in meses.items():
        filas = [tarjeta(ev, c, con_fecha=True) for ev in evs]
        # un banner por mes, tras el 3.er concierto (o al final si hay menos)
        filas.insert(min(3, len(filas)), '<li data-patro="agenda"></li>')
        secciones += (f'<section><h2>{MESES[m - 1].capitalize()} {a} <small>· {len(evs)} conciertos</small></h2>'
                      f'<ul class="lista">{"".join(filas)}</ul></section>')
    intro = (f"Todos los conciertos anunciados en {c.nombre}, {len(c.eventos)} en total, por fecha. "
             "Salas, bares, teatros y auditorios en un solo sitio, actualizado cuatro veces al día.")
    if c.pasados:
        secciones += f'<p class="mas"><a href="{c.url("concierto", "anteriores")}">Conciertos anteriores en {e(c.nombre)}</a></p>'
    cuerpo = f'<h1>Conciertos en {e(c.nombre)} {anios_txt}</h1><p class="intro">{e(intro)}</p>{secciones}'
    return pagina(c.url("conciertos"), f"Conciertos en {c.nombre} {anios_txt}: agenda completa · Pin:Plan",
                  f"Agenda de conciertos en {c.nombre} {anios_txt}: {len(c.eventos)} conciertos anunciados en salas, bares y auditorios, con fecha, hora y precio.",
                  cuerpo, ciudad=c)


def mapa_de(s):
    return f"https://www.google.com/maps/search/?api=1&query={s['lat']},{s['lng']}" if s.get("lat") else ""


def paginas_salas(c):
    out, filas = {}, []
    for s in sorted(c.salas, key=lambda x: (-len(c.por_sala.get(x["id"], [])), x["nombre"])):
        evs = c.por_sala.get(s["id"], [])
        n = len(evs)
        cuenta = f"{n} concierto{'s' if n != 1 else ''}" if n else "sin conciertos anunciados"
        filas.append(f'<li class="ev"><div class="hora">{n}</div><div><a class="ev-t" href="{c.url("salas", s["id"])}">{e(s["nombre"])}</a>'
                     f'<div class="ev-s">{e(s.get("direccion"))} · {cuenta}</div></div></li>')
        nombre = s["nombre"]
        if evs:
            intro = (f"{nombre} tiene {n} concierto{'s' if n != 1 else ''} anunciado{'s' if n != 1 else ''}. "
                     f"El próximo es «{evs[0]['_t']}», el {fecha_larga(evs[0]['_d'])}"
                     + (f" a las {evs[0]['hora']}" if evs[0].get("hora") else "") + ".")
        else:
            intro = f"Ahora mismo no tenemos conciertos anunciados en {nombre}. En cuanto haya fechas, aparecerán aquí."
        btns = '<div class="btns">'
        if mapa_de(s):
            btns += f'<a class="btn" href="{mapa_de(s)}" rel="noopener" data-umami-event="landing-mapa">Cómo llegar</a>'
        ig = s.get("instagram", "").lstrip("@")
        if ig:
            btns += f'<a class="btn" href="https://www.instagram.com/{e(ig)}/" rel="noopener">Instagram</a>'
        btns += "</div>"
        # ojo: «filas» es la lista de todas las salas; aquí van los conciertos de esta
        conc = [tarjeta(ev, c, con_fecha=True, con_sala=False) for ev in evs]
        if conc:  # como en la agenda: tras el 3.er concierto, o al final si hay menos
            conc.insert(min(3, len(conc)), '<li data-patro="sala"></li>')
        lista = "".join(conc)
        previos = c.pasados_sala.get(s["id"], [])[::-1][:ANTERIORES_SALA]
        if previos:
            lista += (f'</ul><h2>Conciertos anteriores en {e(nombre)}</h2><ul class="lista">'
                      + "".join(tarjeta(ev, c, con_fecha=True, con_sala=False) for ev in previos)
                      + f'</ul><p class="mas"><a href="{c.url("concierto", "anteriores")}">Todos los conciertos anteriores en {e(c.nombre)}</a></p><ul class="lista">')
        cuerpo = (f'<p class="miga"><a href="{c.url("salas")}">Salas de {e(c.nombre)}</a> / {e(nombre)}</p>'
                  f'<h1>Conciertos en {e(nombre)}</h1><p class="intro">{e(s.get("direccion"))}, {e(c.nombre)}. {e(intro)}</p>'
                  f'{btns}<ul class="lista">{lista}</ul>')
        out[("salas", s["id"])] = pagina(
            c.url("salas", s["id"]), f"Conciertos en {nombre} ({c.nombre}) · Pin:Plan",
            f"Próximos conciertos en {nombre}, {s.get('direccion')}, {c.nombre}: fechas, horas y precios actualizados.",
            cuerpo, ciudad=c, indexar=bool(evs or previos))
    filas.insert(min(3, len(filas)), '<li data-patro="salas"></li>')  # banner tras la 3.a sala
    cuerpo = (f'<h1>Salas de conciertos en {e(c.nombre)}</h1><p class="intro">Las salas, bares y auditorios con '
              f'música en directo que seguimos en {e(c.nombre)}, con sus próximos conciertos.</p><ul class="lista">{"".join(filas)}</ul>')
    out[("salas",)] = pagina(c.url("salas"), f"Salas de conciertos en {c.nombre} · Pin:Plan",
                                 f"Salas, bares y auditorios con música en directo en {c.nombre} y sus próximos conciertos.",
                                 cuerpo, ciudad=c)
    return out


# ── página de concierto ─────────────────────────────────────────────────────
def inicio_iso(ev, zona):
    if not ev.get("hora"):
        return ev["fecha"]
    try:
        h, m = (int(x) for x in ev["hora"].split(":"))
        return dt.datetime(ev["_d"].year, ev["_d"].month, ev["_d"].day, h, m, tzinfo=zona).isoformat()
    except ValueError:
        return ev["fecha"]


def textos_concierto(ev, c):
    """Texto propio a partir de los datos. Devuelve (resumen corto, párrafo)."""
    t = ev["_t"]
    s = c.sala_texto(ev)
    sem = ev.get("_slug") or f"{ev['fecha']}-{t}"
    dia = fecha_larga(ev["_d"])
    hora = ev.get("hora") or ""
    a_las = f" a las {hora}" if hora else ""
    if s:
        entrada = elegir([
            f"«{t}» se celebra en {s} el {dia}{a_las}.",
            f"El {dia}{a_las}, {s} acoge «{t}».",
            f"Cita en {s} el {dia}{a_las}: «{t}».",
            f"«{t}» llega a {s} el {dia}{a_las}.",
        ], sem)
    else:
        entrada = f"«{t}» se celebra en {c.nombre} el {dia}{a_las}. La sala está por confirmar."
    frases = [entrada]
    if hora:
        h = int(hora[:2])
        momento = ("de madrugada" if h < 6 else "por la mañana" if h < 14 else "por la tarde" if h < 20
                   else "por la noche")
        frases.append(elegir([f"Es un plan {momento}.", f"Música en directo {momento}."], sem + "m"))
    p = ev.get("precio")
    if p == 0:
        frases.append(elegir(["La entrada es libre.", "Se puede ir sin pagar entrada."], sem + "p"))
    elif isinstance(p, (int, float)):
        frases.append(elegir([f"Las entradas cuestan {precio_txt(p).lower()}.", f"Entradas {precio_txt(p).lower()}."], sem + "p"))
    tipo = {"tributo": "un tributo", "candlelight": "un concierto a la luz de las velas",
            "clasica": "música clásica", "jam": "una jam session abierta", "dj": "una sesión de DJ"}.get(ev.get("tipo"))
    if tipo:
        frases.append(f"Es {tipo}.")
    resumen = " ".join(frases)

    otros = len([x for x in c.dias.get(ev["_d"], []) if x is not ev])
    en_sala = len([x for x in c.por_sala.get(ev["_sala"]["id"], []) if x is not ev]) if ev["_sala"] else 0
    contexto = []
    if otros:
        contexto.append(f"Ese día hay {otros} concierto{'s' if otros != 1 else ''} más en {c.nombre}.")
    else:
        contexto.append(f"Es el único concierto anunciado ese día en {c.nombre}.")
    if en_sala:
        contexto.append(f"{s} tiene {en_sala} concierto{'s' if en_sala != 1 else ''} más en agenda.")
    return resumen, resumen + " " + " ".join(contexto)


def pagina_concierto(ev, c):
    s = ev["_sala"]
    sala, titulo = s["nombre"], ev["_t"]
    url = c.url("concierto", ev["_slug"])
    resumen, parrafo = textos_concierto(ev, c)
    estado = ev.get("estado") if ev.get("estado") in ESTADO_SCHEMA else None
    jsonld = {
        "@context": "https://schema.org",
        "@type": "MusicEvent",
        "name": titulo,
        "startDate": inicio_iso(ev, c.zona),
        "eventStatus": ESTADO_SCHEMA.get(estado, "https://schema.org/EventScheduled"),
        "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
        "description": resumen,
        "url": SITIO + url,
        "location": {
            "@type": "Place",
            "name": sala,
            "address": {"@type": "PostalAddress", "streetAddress": s.get("direccion", ""),
                        "addressLocality": s.get("localidad", c.nombre), "addressRegion": c.conf["region"], "addressCountry": "ES"},
        },
    }
    if s.get("lat"):
        jsonld["location"]["geo"] = {"@type": "GeoCoordinates", "latitude": s["lat"], "longitude": s["lng"]}
    img = ev.get("imagen") if str(ev.get("imagen", "")).startswith("http") else None
    if img:
        jsonld["image"] = [img]
    if isinstance(ev.get("precio"), (int, float)):
        jsonld["offers"] = {"@type": "Offer", "price": ev["precio"], "priceCurrency": "EUR", "url": SITIO + url}
        if ev.get("estado") == "agotado":  # solo se afirma lo que se sabe
            jsonld["offers"]["availability"] = "https://schema.org/SoldOut"
    if ev.get("artistas"):
        jsonld["performer"] = [{"@type": "MusicGroup", "name": limpio(a)} for a in ev["artistas"]]

    filas = [("Cuándo", e(fecha_larga(ev["_d"], True).capitalize() + (f" · {ev['hora']}" if ev.get("hora") else ""))),
             ("Dónde", f'<a href="{c.url("salas", s["id"])}">{e(sala)}</a><br>{e(s.get("direccion"))}, {e(c.nombre)}')]
    if precio_txt(ev.get("precio")):
        filas.append(("Entrada", e(precio_txt(ev.get("precio")))))
    if TIPO_TXT.get(ev.get("tipo")):
        filas.append(("Tipo", e(TIPO_TXT[ev["tipo"]])))
    datos_html = "".join(f"<div><dt>{k}</dt><dd>{v}</dd></div>" for k, v in filas)

    # Sin enlace a la fuente: la ficha de la app tiene los datos y el botón de compartir.
    btns = f'<a class="btn pri" href="{c.conf["app"]}#ev-{event_id(ev)}" data-umami-event="landing-ver-en-app">Ver en Pin:Plan</a>'
    if mapa_de(s):
        btns += f'<a class="btn" href="{mapa_de(s)}" rel="noopener" data-umami-event="landing-mapa">Cómo llegar</a>'

    otros_dia = [x for x in c.dias.get(ev["_d"], []) if x is not ev][:8]
    otros_sala = [x for x in c.por_sala.get(s["id"], []) if x is not ev][:5]
    extra = ""
    if otros_dia:
        extra += f'<h2>Más conciertos el {fecha_larga(ev["_d"])}</h2><ul class="lista">{"".join(tarjeta(x, c) for x in otros_dia)}</ul>'
    if otros_sala:
        extra += (f'<h2>Más en {e(sala)}</h2><ul class="lista">'
                  f'{"".join(tarjeta(x, c, con_fecha=True, con_sala=False) for x in otros_sala)}</ul>')

    aviso = f'<p class="aviso">{ESTADO_TXT[estado]}</p>' if estado else ""
    imagen = f'<img src="{e(img)}" alt="{e(titulo)}" referrerpolicy="no-referrer" loading="lazy">' if img else ""
    cuerpo = (f'<article class="ficha"><p class="miga"><a href="{c.url("conciertos")}">Conciertos en {e(c.nombre)}</a> / '
              f'<a href="{c.url("salas", s["id"])}">{e(sala)}</a></p>'
              f'<h1>{e(titulo)}</h1>{aviso}{imagen}<p class="intro">{e(parrafo)}</p>'
              f'<dl class="datos">{datos_html}</dl><div class="btns">{btns}</div></article>'
              f'<div data-patro="concierto"></div>{extra}')
    cuando = f"{ev['_d'].day} de {MESES[ev['_d'].month - 1]}"
    return pagina(url, f"{titulo} en {c.nombre} · {cuando} · {sala}", resumen, cuerpo,
                  ciudad=c, jsonld=jsonld, imagen=img)


def textos_pasado(ev, c):
    """Texto en pasado para un concierto ya celebrado. Devuelve (resumen corto, párrafo)."""
    t, s = ev["_t"], ev["_sala"]["nombre"]
    sem = ev["_slug"]
    dia = fecha_larga(ev["_d"], True)
    hora = ev.get("hora") or ""
    a_las = f" a las {hora}" if hora else ""
    estado = ev.get("estado")
    if estado == "cancelado":
        frases = [f"«{t}» estaba anunciado en {s} el {dia}{a_las}, pero se canceló."]
    elif estado == "aplazado":
        frases = [f"«{t}» estaba anunciado en {s} el {dia}{a_las}, pero se aplazó."]
    else:
        frases = [elegir([
            f"«{t}» se celebró en {s} el {dia}{a_las}.",
            f"El {dia}{a_las}, {s} acogió «{t}».",
            f"«{t}» pasó por {s} el {dia}{a_las}.",
        ], sem)]
        p = ev.get("precio")
        if p == 0:
            frases.append("La entrada era libre.")
        elif isinstance(p, (int, float)):
            frases.append(f"Las entradas costaban {precio_txt(p).lower()}.")
        tipo = {"tributo": "un tributo", "candlelight": "un concierto a la luz de las velas",
                "clasica": "un concierto de música clásica", "jam": "una jam session abierta",
                "dj": "una sesión de DJ"}.get(ev.get("tipo"))
        if tipo:
            frases.append(f"Fue {tipo}.")
    resumen = " ".join(frases)
    sigue = (f"Mira los próximos conciertos en {s} o qué hay hoy en {c.nombre}." if not ev["_sala"].get("_baja")
             else f"Mira qué conciertos hay hoy en {c.nombre}.")
    return resumen, resumen + " " + sigue


AVISO_PASADO = {"cancelado": "Este concierto se canceló", "aplazado": "Este concierto se aplazó"}


def pagina_pasado(ev, c):
    """Concierto ya celebrado: la página sigue en su URL (no 404), sin MusicEvent y fuera del sitemap."""
    s = ev["_sala"]
    sala, titulo = s["nombre"], ev["_t"]
    url = c.url("concierto", ev["_slug"])
    resumen, parrafo = textos_pasado(ev, c)
    donde = c.enlace_sala(s) + (f'<br>{e(s.get("direccion"))}, {e(c.nombre)}' if s.get("direccion") else f", {e(c.nombre)}")
    filas = [("Cuándo", e(fecha_larga(ev["_d"], True).capitalize() + (f" · {ev['hora']}" if ev.get("hora") else ""))),
             ("Dónde", donde)]
    if precio_txt(ev.get("precio")):
        filas.append(("Entrada", e(precio_txt(ev.get("precio")))))
    if TIPO_TXT.get(ev.get("tipo")):
        filas.append(("Tipo", e(TIPO_TXT[ev["tipo"]])))
    datos_html = "".join(f"<div><dt>{k}</dt><dd>{v}</dd></div>" for k, v in filas)
    btns = ""
    if not s.get("_baja"):
        btns += f'<a class="btn pri" href="{c.url("salas", s["id"])}" data-umami-event="landing-pasado-sala">Próximos conciertos en {e(sala)}</a>'
    btns += f'<a class="btn{"" if btns else " pri"}" href="{c.url("conciertos-hoy")}" data-umami-event="landing-pasado-hoy">Conciertos hoy</a>'
    otros = [x for x in c.pasados_dia.get(ev["_d"], []) if x is not ev][:8]
    extra = (f'<h2>Más conciertos el {fecha_larga(ev["_d"])}</h2><ul class="lista">{"".join(tarjeta(x, c) for x in otros)}</ul>'
             if otros else "")
    aviso = f'<p class="aviso pas">{AVISO_PASADO.get(ev.get("estado"), "Este concierto ya se celebró")}</p>'
    img = ev.get("imagen")
    imagen = f'<img src="{e(img)}" alt="{e(titulo)}" referrerpolicy="no-referrer" loading="lazy">' if img else ""
    cuerpo = (f'<article class="ficha"><p class="miga"><a href="{c.url("concierto", "anteriores")}">Conciertos anteriores en {e(c.nombre)}</a> / '
              f'<a href="{c.url("concierto", "anteriores", ev["fecha"][:7])}">{MESES[ev["_d"].month - 1].capitalize()} {ev["_d"].year}</a></p>'
              f'<h1>{e(titulo)}</h1>{aviso}{imagen}<p class="intro">{e(parrafo)}</p>'
              f'<dl class="datos">{datos_html}</dl><div class="btns">{btns}</div></article>'
              f'<div data-patro="concierto"></div>{extra}')
    cuando = f"{ev['_d'].day} de {MESES[ev['_d'].month - 1]} de {ev['_d'].year}"
    return pagina(url, f"{titulo} en {c.nombre} · {cuando} · {sala}", resumen, cuerpo, ciudad=c, imagen=img or None)


def paginas_anteriores(c):
    """Histórico: un índice por meses y una página por mes, del más reciente al más antiguo."""
    out, meses = {}, {}
    for ev in c.pasados:
        meses.setdefault(ev["fecha"][:7], []).append(ev)
    if not meses:
        return out
    filas = ""
    for am in sorted(meses, reverse=True):
        a, m = int(am[:4]), int(am[5:])
        evs = meses[am]
        n = len(evs)
        filas += (f'<li class="ev"><div class="hora">{n}</div><div><a class="ev-t" href="{c.url("concierto", "anteriores", am)}">'
                  f'{MESES[m - 1].capitalize()} {a}</a><div class="ev-s">{n} concierto{"s" if n != 1 else ""}</div></div></li>')
        dias = {}
        for ev in evs:
            dias.setdefault(ev["_d"], []).append(ev)
        bloques = "".join(bloque_dia(d, dias[d], c) for d in sorted(dias, reverse=True))
        cuerpo = (f'<p class="miga"><a href="{c.url("concierto", "anteriores")}">Conciertos anteriores en {e(c.nombre)}</a> / {MESES[m - 1].capitalize()} {a}</p>'
                  f'<h1>Conciertos en {e(c.nombre)} en {MESES[m - 1]} de {a}</h1>'
                  f'<p class="intro">Los {n} conciertos que se celebraron en {e(c.nombre)} en {MESES[m - 1]} de {a}, día a día. '
                  f'Para lo que viene, mira la <a href="{c.url("conciertos")}">agenda completa</a>.</p>{bloques}')
        out[("concierto", "anteriores", am)] = pagina(
            c.url("concierto", "anteriores", am), f"Conciertos en {c.nombre} en {MESES[m - 1]} de {a} · Pin:Plan",
            f"Los {n} conciertos que hubo en {c.nombre} en {MESES[m - 1]} de {a}: salas, fechas y artistas.", cuerpo, ciudad=c)
    cuerpo = (f'<h1>Conciertos anteriores en {e(c.nombre)}</h1>'
              f'<p class="intro">Los conciertos que ya se celebraron en {e(c.nombre)}, mes a mes. '
              f'Para lo que viene, mira la <a href="{c.url("conciertos")}">agenda completa</a>.</p><ul class="lista">{filas}</ul>')
    out[("concierto", "anteriores")] = pagina(
        c.url("concierto", "anteriores"), f"Conciertos anteriores en {c.nombre} · Pin:Plan",
        f"Histórico de conciertos en {c.nombre}, mes a mes: los que ya se celebraron en sus salas, bares y auditorios.", cuerpo, ciudad=c)
    return out


def event_id(ev):
    """Mismo id que eventId() de index.html (sobre el título original), para abrir
    la ficha en la app. JS trabaja en unidades UTF-16: se replica con utf-16-le."""
    s = f"{ev.get('titulo')}{ev.get('fecha')}{ev.get('sala')}"
    b = s.encode("utf-16-le")
    h = 0
    for u in [int.from_bytes(b[i:i + 2], "little") for i in range(0, len(b), 2)][:40]:
        h = (h * 31 + u) & 0x7FFFFFFF
    digitos, out = "0123456789abcdefghijklmnopqrstuvwxyz", ""
    while h:
        h, r = divmod(h, 36)
        out = digitos[r] + out
    return out or "0"


def pagina_404():
    cuerpo = ('<h1>Esta página ya no está en la agenda</h1>'
              '<p class="intro">Puede que el concierto ya se haya celebrado o que la página haya cambiado. '
              'Abre la agenda para ver lo que hay hoy.</p>'
              f'<div class="btns"><a class="btn pri" href="{next(iter(CIUDADES.values()))["app"] if len(CIUDADES) == 1 else "/"}">Abrir la agenda</a>'
              + "".join(f'<a class="btn" href="/{RUTAS["conciertos-hoy"].format(c=cid)}/">Conciertos hoy en {e(conf["nombre"])}</a>'
                        for cid, conf in CIUDADES.items()) + '</div>')
    return pagina("/404.html", "Página no encontrada · Pin:Plan", "Esta página ya no existe en Pin:Plan.",
                  cuerpo, indexar=False)


def pagina_puente(destino):
    """Página en la URL antigua que manda a la nueva: GitHub Pages no hace 301, y Google
    trata el meta refresh inmediato con canonical como una redirección permanente."""
    u = SITIO + destino
    return (f'<!DOCTYPE html><html lang="es"><head><meta charset="UTF-8"><title>Pin:Plan</title>'
            f'<link rel="canonical" href="{u}"><meta http-equiv="refresh" content="0; url={destino}">'
            f'<script>location.replace({json.dumps(destino)}+location.search+location.hash)</script></head>'
            f'<body><p>Esta página se ha movido a <a href="{destino}">{u}</a>.</p></body></html>\n')


def pagina_app(c):
    """La app de la ciudad: app.html con los datos de la ciudad."""
    conf = c.conf
    pp = {"cid": c.id, "nombre": c.nombre, "cp": conf.get("cp", ""), "centro": conf.get("centro"),
          "eventos": "/" + conf["eventos"], "salas": "/" + conf["salas"], "instagram": conf.get("instagram", ""),
          "ciudades": [{"cid": k, "nombre": v["nombre"], "url": v["app"]} for k, v in CIUDADES.items()]
                      + [{"cid": k, "nombre": v, "url": ""} for k, v in PROXIMAS.items() if k not in CIUDADES],
          "rutas": {k: "/" + v.format(c=c.id) + "/" for k, v in RUTAS.items()}}
    t = (RAIZ / "app.html").read_text(encoding="utf-8")
    for clave, valor in {"%%CID%%": c.id, "%%NOMBRE%%": e(c.nombre), "%%URL%%": SITIO + conf["app"],
                         "%%INSTAGRAM%%": e(conf.get("instagram", "")),
                         "%%PP%%": json.dumps(pp, ensure_ascii=False).replace("</", "<\\/"),
                         **{f"%%R_{k.upper().replace('-', '_')}%%": v for k, v in pp["rutas"].items()}}.items():
        t = t.replace(clave, valor)
    falta = re.findall(r"%%[A-Z_]+%%", t)
    assert not falta, f"app.html tiene marcas sin rellenar: {falta}"
    return t


def anotar_eventos(c):
    """Añade a eventos.json el título limpio y el texto propio de cada concierto,
    para que la app muestre lo mismo que las landings y no el texto de la fuente.
    No toca «titulo»: de él salen los enlaces #ev- ya compartidos."""
    for ev in c.crudo.get("eventos", []):
        if "_t" in ev:
            ev["titulo_limpio"] = ev["_t"]
            ev["texto"] = textos_concierto(ev, c)[0]
        else:  # pasados o duplicados: no se muestran
            ev.pop("titulo_limpio", None)
            ev.pop("texto", None)
    limpio_json = {**c.crudo,
                   "eventos": [{k: v for k, v in ev.items() if not k.startswith("_")} for ev in c.crudo.get("eventos", [])],
                   "cancelados": [{k: v for k, v in x.items() if not k.startswith("_")} for x in c.crudo.get("cancelados", [])]}
    destino = RAIZ / c.conf["eventos"]
    tmp = destino.with_suffix(".tmp")
    tmp.write_text(json.dumps(limpio_json, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, destino)  # escritura atómica: la app nunca lee un JSON a medias


# ── salida ──────────────────────────────────────────────────────────────────
def generar(hoy=None):
    try:
        memoria = json.loads((RAIZ / MEMORIA).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        memoria = {}
    try:
        historico = json.loads((RAIZ / HISTORICO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        historico = {}
    ficheros, puentes, nueva_memoria, nuevo_historico, fuera_sitemap = {}, {}, {}, dict(historico), set()
    for cid, conf in CIUDADES.items():
        if not (RAIZ / conf["eventos"]).exists():  # ciudad nueva cuyo scraper aún no ha corrido
            print(f"Sin {conf['eventos']}: {cid} no se genera")
            continue
        dia = hoy or dt.datetime.now(ZoneInfo(conf["zona"])).date()
        c = Ciudad(cid, conf, dia, memoria, historico)
        nuevas = {("conciertos-hoy",): pagina_hoy(c), ("conciertos-fin-de-semana",): pagina_finde(c),
                  ("conciertos",): pagina_agenda(c)}
        nuevas.update(paginas_salas(c))
        for ev in c.pasados:
            nuevas[("concierto", ev["_slug"])] = pagina_pasado(ev, c)
            fuera_sitemap.add(c.url("concierto", ev["_slug"]))
        for ev in c.eventos + c.caidos:  # si un slug está vivo y archivado, gana el vivo
            if ev["_pagina"]:
                nuevas[("concierto", ev["_slug"])] = pagina_concierto(ev, c)
        for partes, contenido in nuevas.items():
            ficheros[c.url(*partes)] = contenido
            if cid in CON_URL_VIEJAS:
                puentes[c.url_vieja(*partes)] = pagina_puente(c.url(*partes))
        # Conciertos que las fuentes quitaron antes de su fecha: su URL manda a la sala (o a la
        # agenda), para que no dé 404. Puentes: fuera del sitemap.
        for ev in c.retirados:
            # si sigue anunciado ese día con otra URL (cambió de sala o de título), a esa ficha
            mismo = next((x for x in c.dias.get(ev["_d"], []) if x["_pagina"] and palabras(x["_t"]) & palabras(ev["_t"])), None)
            destino = (c.url("concierto", mismo["_slug"]) if mismo
                       else c.url("salas", ev["_sala"]["id"]) if not ev["_sala"].get("_baja") else c.url("conciertos"))
            puentes[c.url("concierto", ev["_slug"])] = pagina_puente(destino)
            if cid in CON_URL_VIEJAS:
                puentes[c.url_vieja("concierto", ev["_slug"])] = pagina_puente(destino)
        for partes, contenido in paginas_anteriores(c).items():  # páginas nuevas: sin puente
            ficheros[c.url(*partes)] = contenido
        nuevo_historico[cid] = dict(sorted(c.archivo.items(), key=lambda kv: (kv[1].get("fecha", ""), kv[0])))
        puentes[conf["app"]] = pagina_app(c)  # antes de borrar nada; tampoco va al sitemap
        nueva_memoria[cid] = dict(sorted(c.memoria.items()))
        anotar_eventos(c)
        for carpeta in carpetas_ciudad(cid):
            shutil.rmtree(RAIZ / carpeta, ignore_errors=True)

    for ruta, contenido in {**puentes, **ficheros}.items():
        p = RAIZ / ruta.strip("/") / "index.html"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(contenido, encoding="utf-8")

    urls = ([f"{SITIO}/"] + [SITIO + conf["app"] for conf in CIUDADES.values()]
            + [SITIO + r for r, cont in ficheros.items() if 'content="noindex' not in cont and r not in fuera_sitemap])
    sm = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    sm += [f"<url><loc>{html.escape(u)}</loc></url>" for u in urls] + ["</urlset>"]
    (RAIZ / "sitemap.xml").write_text("\n".join(sm) + "\n", encoding="utf-8")
    (RAIZ / "robots.txt").write_text(f"User-agent: *\nAllow: /\n\nSitemap: {SITIO}/sitemap.xml\n", encoding="utf-8")
    (RAIZ / "landings.css").write_text(CSS.strip() + "\n", encoding="utf-8")
    # GitHub Pages sirve 404.html en cualquier ruta que no existe, p. ej. un concierto ya pasado
    (RAIZ / "404.html").write_text(pagina_404(), encoding="utf-8")
    (RAIZ / MEMORIA).write_text(json.dumps(nueva_memoria, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
    tmp = RAIZ / (HISTORICO + ".tmp")  # escritura atómica: si se corta a medias, se pierde el histórico
    tmp.write_text(json.dumps(nuevo_historico, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
    os.replace(tmp, RAIZ / HISTORICO)

    n_conc = sum(1 for r in ficheros if r.count("/") == 3 and r.startswith("/conciertos-") and not r.startswith(("/conciertos-hoy-", "/conciertos-fin-de-semana-")))
    n_pas = len(fuera_sitemap)
    n_conc -= n_pas + sum(1 for r in ficheros if r.endswith("/anteriores/"))
    print(f"Landings: {len(ficheros)} páginas ({n_conc} conciertos, {n_pas} ya celebrados) en {len(CIUDADES)} ciudad(es), {len(urls)} URL en sitemap.xml")


if __name__ == "__main__":
    if "--rutas" in sys.argv:
        # solo lo que existe: git add -A falla entero si una ruta no está (ciudad sin generar)
        print(" ".join(r for r in sum((carpetas_ciudad(cid) for cid in CIUDADES), []) + COMUNES
                       if (RAIZ / r).exists() or (RAIZ / r).is_symlink()))
    else:
        generar()
