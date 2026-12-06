"""Diagnóstico de la conexión con Finnhub. Solo lee: no guarda nada ni envía a Telegram.

Uso:  python diag_finnhub.py

Comprueba, paso a paso, dónde se pierde la conexión: DNS, conexión TCP a cada dirección
(IPv4/IPv6), proxy del sistema y HTTPS. La clave se lee de .env y NUNCA se imprime:
solo se muestra el código HTTP que devuelve Finnhub.
"""
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

from twn.config import load_env
from twn.ingest import finnhub as fh

HOST = "finnhub.io"
PRUEBA = f"https://{HOST}/api/v1/quote?symbol=AAPL"


def _ms(t0):
    return f"{(time.monotonic() - t0) * 1000:.0f} ms"


def dns():
    print("1) DNS")
    try:
        infos = socket.getaddrinfo(HOST, 443, type=socket.SOCK_STREAM)
    except OSError as e:
        print(f"   FALLO: {e}")
        return []
    addrs = []
    for fam, _, _, _, sa in infos:
        if (fam, sa) not in addrs:
            addrs.append((fam, sa))
            print(f"   {'IPv6' if fam == socket.AF_INET6 else 'IPv4'}  {sa[0]}")
    return addrs


def tcp(addrs, titulo="2) Conexión TCP al puerto 443 (5 s por dirección)"):
    print(titulo)
    for fam, sa in addrs:
        t0 = time.monotonic()
        s = socket.socket(fam, socket.SOCK_STREAM)
        s.settimeout(5)
        try:
            s.connect(sa)
            print(f"   OK      {sa[0]}  {_ms(t0)}")
        except OSError as e:
            print(f"   FALLO   {sa[0]}  {type(e).__name__}: {e}  ({_ms(t0)})")
        finally:
            s.close()


def proxy():
    print("3) Proxy del sistema (urllib lo usa si existe)")
    px = urllib.request.getproxies()
    if not px:
        print("   ninguno")
    for k, v in px.items():
        if k not in ("http", "https"):                  # "no" es la lista de exclusiones
            continue
        try:
            p = urllib.parse.urlsplit(v if "://" in v else f"http://{v}")
            print(f"   {k}: {p.hostname}:{p.port}")    # sin usuario ni contraseña
        except ValueError:
            print(f"   {k}: (formato no reconocido)")
    print(f"   ¿{HOST} excluido del proxy?: {bool(urllib.request.proxy_bypass(HOST))}")


def https(nombre, req, key=""):
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            print(f"   {nombre}: HTTP {r.status}  ({_ms(t0)})")
    except urllib.error.HTTPError as e:
        print(f"   {nombre}: HTTP {e.code}  ({_ms(t0)})")
    except Exception as e:
        print(f"   {nombre}: {fh.redact(f'{type(e).__name__}: {e}', key)}  ({_ms(t0)})")


def main():
    addrs = dns()
    if addrs:
        tcp(addrs)
    proxy()
    print("4) HTTPS (sin clave se espera HTTP 401 rápido: eso ya prueba que hay conexión)")
    https("urllib por defecto, sin clave", PRUEBA)
    https("cabeceras del bot, sin clave", fh.build_request(PRUEBA))
    key = load_env().get("FINNHUB_API_KEY")
    if key:
        https("cabeceras del bot, con tu clave", fh.build_request(f"{PRUEBA}&token={key}"), key)
    else:
        print("   (no hay FINNHUB_API_KEY en .env: se omite la prueba con clave)")
    try:
        sec = socket.getaddrinfo("www.sec.gov", 443, type=socket.SOCK_STREAM)[:2]
        tcp([(f, sa) for f, _, _, _, sa in sec], "5) Referencia: conexión TCP a la SEC (a ti te funciona)")
    except OSError as e:
        print(f"5) Referencia SEC: fallo DNS ({e})")


if __name__ == "__main__":
    main()
