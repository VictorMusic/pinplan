"""Avisa por issue cuando una fuente del scraper lleva dos dias sin traer conciertos.

Lo ejecuta el flujo de GitHub Actions despues del scraper. Lee el bloque "fuentes"
de eventos.json (lo escribe scraper.py) y, con la herramienta gh:
  - abre una issue por fuente vacia desde hace 2 dias o mas (una sola, sin duplicar);
  - la cierra con un comentario cuando la fuente vuelve a traer conciertos.
Nunca hace fallar el flujo: si gh no responde, lo dice y termina.
"""
import json, pathlib, subprocess, sys
from datetime import date, timedelta

DIAS = 2
PREFIJO = "Fuente sin conciertos: "


def gh(*args):
    r = subprocess.run(["gh", *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[:300])
    return r.stdout


def main():
    datos = json.loads((pathlib.Path(__file__).parent.parent / "eventos.json").read_text(encoding="utf-8"))
    fuentes = datos.get("fuentes") or {}
    if not fuentes:
        print("Sin datos de fuentes: nada que avisar"); return
    limite = (date.today() - timedelta(days=DIAS)).isoformat()
    abiertas = {i["title"][len(PREFIJO):]: i["number"]
                for i in json.loads(gh("issue", "list", "--state", "open", "--search", f'in:title "{PREFIJO.strip()}"',
                                       "--json", "number,title", "--limit", "100"))
                if i["title"].startswith(PREFIJO)}
    for nombre, f in sorted(fuentes.items()):
        vacia = f.get("vacia_desde") or ""
        if vacia and vacia <= limite and nombre not in abiertas:
            cuerpo = (f"La fuente **{nombre}** no trae ningún concierto desde el {vacia} "
                      f"(último día con conciertos: {f.get('ultimo_ok') or 'sin registro'}).\n\n"
                      f"Último error: {f.get('error') or 'ninguno: la web responde, pero no se encuentra ningún evento'}.\n\n"
                      "Lo normal es que la web haya cambiado de diseño y haya que ajustar su lector en `scraper/scraper.py`. "
                      "Esta issue se cierra sola cuando la fuente vuelva a traer conciertos.")
            gh("issue", "create", "--title", PREFIJO + nombre, "--body", cuerpo)
            print(f"Abierta issue: {nombre}")
        elif not vacia and nombre in abiertas:
            gh("issue", "close", str(abiertas[nombre]), "--comment",
               f"La fuente vuelve a traer conciertos ({f.get('n')} en la última pasada). Cerrada sola.")
            print(f"Cerrada issue: {nombre}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # el aviso nunca debe tumbar la actualizacion de eventos
        print(f"Avisos no enviados: {e}", file=sys.stderr)
