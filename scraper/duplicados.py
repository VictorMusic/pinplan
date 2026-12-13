"""Avisa por issue de los conciertos que parecen duplicados entre fuentes.

scraper.py ya fusiona las variantes del mismo concierto cuando coinciden día y
sala. Lo que se le escapa es el mismo concierto con la sala mal puesta por una
fuente (p. ej. «Fernandocosta» en Teatro de las Esquinas y «Concierto de
Fernandocosta en Zaragoza» en el Auditorio, el mismo día y a la misma hora).

Lo ejecuta GitHub Actions después del scraper, en cada pasada. Con la herramienta gh:
  - mantiene una única issue «Posibles conciertos duplicados» con la lista actual;
  - solo la edita si la lista cambia, y la cierra sola cuando ya no hay ninguno.
No fusiona nada: decidir qué ficha está mal es cosa de una persona.

Para descartar un falso positivo, añade una línea a scraper/duplicados_ignorar.txt
con la fecha y los dos títulos tal como salen en la issue, separados por « | ».
Nunca hace fallar el flujo.
"""
import itertools
import json
import pathlib
import subprocess
import sys
from datetime import date
from difflib import SequenceMatcher

sys.path.insert(0, str(pathlib.Path(__file__).parent))
_palabras = _titulo_clave = None  # se cargan en main(), dentro del try

TITULO = "Posibles conciertos duplicados"
RAIZ = pathlib.Path(__file__).resolve().parent.parent
IGNORAR = pathlib.Path(__file__).parent / "duplicados_ignorar.txt"


def parecidos(a, b):
    """Mismo día; misma hora (o alguna sin hora) y títulos que nombran lo mismo."""
    if a.get("hora") and b.get("hora") and a["hora"] != b["hora"]:
        return False
    ka, kb = _titulo_clave(a.get("titulo")), _titulo_clave(b.get("titulo"))
    if not ka or not kb:
        return False
    if ka == kb or ka in kb or kb in ka or SequenceMatcher(None, ka, kb).ratio() >= 0.85:
        return True
    A, B = _palabras(a.get("titulo")), _palabras(b.get("titulo"))
    return bool(A and B) and len(A & B) / min(len(A), len(B)) >= 0.75


def ignorados():
    if not IGNORAR.exists():
        return set()
    out = set()
    for linea in IGNORAR.read_text(encoding="utf-8").splitlines():
        partes = [p.strip() for p in linea.split("|")]
        if len(partes) == 3 and not linea.lstrip().startswith("#"):
            out.add((partes[0], *sorted(partes[1:])))
    return out


def buscar(eventos, hoy):
    ign = ignorados()
    por_dia = {}
    for ev in eventos:
        if ev.get("fecha", "") >= hoy:
            por_dia.setdefault(ev["fecha"], []).append(ev)
    pares = []
    for fecha, evs in sorted(por_dia.items()):
        for a, b in itertools.combinations(evs, 2):
            if (fecha, *sorted([a["titulo"], b["titulo"]])) in ign:
                continue
            if parecidos(a, b):
                pares.append((fecha, a, b))
    return pares


def fila(ev):
    return f"{ev.get('hora') or 'sin hora'} · {ev.get('sala')} · [{ev.get('titulo')}]({ev.get('url')})"


def cuerpo(pares):
    lineas = ["Conciertos del mismo día que parecen el mismo y no se han fusionado. "
              "Lo normal es que una fuente ponga mal la sala o el título.", ""]
    for fecha, a, b in pares:
        lineas += [f"- **{fecha}**", f"  - {fila(a)}", f"  - {fila(b)}",
                   f"  - Si no es duplicado, añadir a `scraper/duplicados_ignorar.txt`: "
                   f"`{fecha} | {a['titulo']} | {b['titulo']}`"]
    lineas += ["", "Esta issue se actualiza en cada pasada del bot y se cierra sola cuando no queda ninguno."]
    return "\n".join(lineas)


def gh(*args):
    r = subprocess.run(["gh", *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[:300])
    return r.stdout


def main():
    global _palabras, _titulo_clave
    from scraper import _palabras, _titulo_clave  # mismas reglas que la fusión del scraper
    datos = json.loads((RAIZ / "eventos.json").read_text(encoding="utf-8"))
    pares = buscar(datos.get("eventos", []), date.today().isoformat())
    print(f"Posibles duplicados: {len(pares)}")
    for fecha, a, b in pares:
        print(f"  {fecha}: {fila(a)}  <>  {fila(b)}")
    if "--sin-issue" in sys.argv:
        return
    abiertas = [i for i in json.loads(gh("issue", "list", "--state", "open", "--search", f'in:title "{TITULO}"',
                                          "--json", "number,title,body", "--limit", "20"))
                if i["title"] == TITULO]
    if pares:
        texto = cuerpo(pares)
        if not abiertas:
            gh("issue", "create", "--title", TITULO, "--body", texto)
            print("Abierta issue de duplicados")
        elif abiertas[0]["body"].strip() != texto.strip():
            gh("issue", "edit", str(abiertas[0]["number"]), "--body", texto)
            print("Actualizada issue de duplicados")
    elif abiertas:
        gh("issue", "close", str(abiertas[0]["number"]), "--comment", "Ya no queda ningún posible duplicado. Cerrada sola.")
        print("Cerrada issue de duplicados")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # el aviso nunca debe tumbar la actualización de eventos
        print(f"Revisión de duplicados no enviada: {e}", file=sys.stderr)
