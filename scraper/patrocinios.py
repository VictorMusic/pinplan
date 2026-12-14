"""Genera patrocinios.json a partir de las imagenes de la carpeta patrocinios/.

Para gestionar la publicidad basta con subir, cambiar o borrar imagenes ahi
(tambien desde la web de GitHub, «Add file > Upload files»):

  Anunciante: AAAA-MM-DD_AAAA-MM-DD_nombre.jpg   (desde y hasta, los dos incluidos)
              AAAA-MM-DD_AAAA-MM-DD_nombre.txt   1.a linea: enlace de destino
                                                 2.a linea (opcional): texto alternativo
  Cartel propio: generico-loquesea.png           sale los dias sin anunciante
  Publica tu concierto: publica-loquesea.png     sale los dias sin conciertos ni anunciante

Por ciudad: los anunciantes de la raiz de patrocinios/ son de Zaragoza; los de
patrocinios/<ciudad>/ (p. ej. patrocinios/pamplona/), de esa ciudad, y los de
patrocinios/global/ salen en todas. Los carteles propios valen para todas.

Imagenes de 1200x300 en JPG, PNG o WEBP. Si un anunciante no tiene .txt con
enlace, no sale (y se avisa en el registro). Solo biblioteca estandar.
"""
import hashlib
import json
import re
import sys
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
CARPETA = RAIZ / "patrocinios"
SALIDA = RAIZ / "patrocinios.json"
EXT = {".jpg", ".jpeg", ".png", ".webp"}
NOMBRE = re.compile(r"^(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})_(.+)$")


def version(f):
    """Huella corta del contenido: si se cambia la imagen con el mismo nombre, el navegador no tira de cache."""
    return hashlib.sha1(f.read_bytes()).hexdigest()[:8]


def leer():
    patrocinios, genericos, publica, avisos = [], [], [], []
    if not CARPETA.is_dir():
        return patrocinios, genericos, publica, avisos
    ficheros = [(f, "zaragoza") for f in sorted(CARPETA.iterdir()) if f.is_file()]
    for sub in sorted(d for d in CARPETA.iterdir() if d.is_dir()):
        ficheros += [(f, sub.name.lower()) for f in sorted(sub.iterdir()) if f.is_file()]
    for f, ciudad in ficheros:
        if f.suffix.lower() not in EXT:
            continue
        ruta = f"{f.relative_to(RAIZ).as_posix()}?v={version(f)}"
        if f.stem.lower().startswith("generico"):
            genericos.append({"id": f.stem, "imagen": ruta})
            continue
        if f.stem.lower().startswith("publica"):
            publica.append({"id": f.stem, "imagen": ruta})
            continue
        m = NOMBRE.match(f.stem)
        if not m:
            avisos.append(f"{f.name}: el nombre no sigue AAAA-MM-DD_AAAA-MM-DD_nombre ni empieza por «generico»")
            continue
        desde, hasta, nombre = m.groups()
        try:
            if date.fromisoformat(desde) > date.fromisoformat(hasta):
                avisos.append(f"{f.name}: la fecha de inicio es posterior a la de fin")
                continue
        except ValueError:
            avisos.append(f"{f.name}: fecha no valida")
            continue
        txt = f.with_suffix(".txt")
        lineas = [l.strip() for l in txt.read_text(encoding="utf-8").splitlines() if l.strip()] if txt.exists() else []
        if not lineas or not re.match(r"^https?://", lineas[0]):
            avisos.append(f"{f.name}: falta {txt.name} con el enlace (https://...) en la primera linea")
            continue
        patrocinios.append({"id": nombre, "ciudad": ciudad, "desde": desde, "hasta": hasta, "imagen": ruta,
                            "url": lineas[0], "alt": lineas[1] if len(lineas) > 1 else nombre.replace("-", " ")})
    return patrocinios, genericos, publica, avisos


def main():
    patrocinios, genericos, publica, avisos = leer()
    for a in avisos:
        print("AVISO:", a, file=sys.stderr)
    datos = {"patrocinios": patrocinios, "genericos": genericos, "publica": publica}
    SALIDA.write_text(json.dumps(datos, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"patrocinios.json: {len(patrocinios)} anunciantes, {len(genericos)} carteles propios, {len(publica)} de publicar")


if __name__ == "__main__":
    main()
