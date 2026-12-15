"""Despertador de las piezas de Instagram de PinPlan.

GitHub lanza las ejecuciones programadas con horas de retraso, así que este flujo no confía
en la hora a la que arranca: calcula cuánto falta para la próxima hora de publicación
(11:00 entre semana y 12:00 en fin de semana, hora de Madrid) y dice qué hacer.
Escribe dos líneas para $GITHUB_OUTPUT: accion (lanzar, repetir o nada) y segundos (lo que
hay que dormir antes). El publicador del repo privado espera él solo hasta la hora en punto
y publica solo las piezas cuya issue sigue abierta, así que lanzarlo de más no duplica nada.
"""
import datetime as dt
import sys
from zoneinfo import ZoneInfo

MADRID = ZoneInfo("Europe/Madrid")
ANTES = dt.timedelta(minutes=15)       # se lanza el publicador 15 min antes de la hora
TARDE = dt.timedelta(hours=4)          # el publicador aún publica hasta 4 h después
SUENO_MAX = dt.timedelta(minutes=330)  # un trabajo de GitHub no puede pasar de 6 h
ENCADENAR = dt.timedelta(hours=13)     # más lejos que esto, se espera a otra vuelta programada


def hora_publicacion(dia):
    return dt.time(12, 0) if dia.weekday() >= 5 else dt.time(11, 0)


def decidir(ahora):
    for dia in (ahora.date(), ahora.date() + dt.timedelta(days=1)):
        objetivo = dt.datetime.combine(dia, hora_publicacion(dia), MADRID)
        if ahora < objetivo + TARDE:
            break
    falta = objetivo - ANTES - ahora
    if falta <= dt.timedelta(0):
        return "lanzar", 0, objetivo
    if falta <= SUENO_MAX:
        return "lanzar", int(falta.total_seconds()), objetivo
    if falta <= ENCADENAR:
        return "repetir", int(SUENO_MAX.total_seconds()), objetivo
    return "nada", 0, objetivo


def main():
    ahora = dt.datetime.fromisoformat(sys.argv[1]).astimezone(MADRID) if len(sys.argv) > 1 else dt.datetime.now(MADRID)
    accion, segundos, objetivo = decidir(ahora)
    print(f"Ahora {ahora:%a %d %H:%M}; próxima publicación {objetivo:%a %d %H:%M}: {accion} tras {segundos // 60} min", file=sys.stderr)
    print(f"accion={accion}")
    print(f"segundos={segundos}")


if __name__ == "__main__":
    main()
