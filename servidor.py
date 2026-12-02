# -*- coding: utf-8 -*-
"""Servidor local minimo para la plataforma (necesario para leer el valor de cada pixel).

Uso:  python servidor.py [puerto]
"""
import http.server
import socketserver
import sys
import threading
import webbrowser
from pathlib import Path

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
ROOT = Path(__file__).resolve().parent


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(ROOT), **k)

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    Handler.extensions_map.update({".js": "text/javascript", ".png": "image/png", ".webp": "image/webp"})
    class Server(http.server.ThreadingHTTPServer):
        request_queue_size = 256           # el navegador abre muchas conexiones a la vez
        daemon_threads = True
        allow_reuse_address = False        # en Windows evita que dos servidores compartan el puerto

    with Server(("127.0.0.1", PORT), Handler) as httpd:
        url = f"http://127.0.0.1:{PORT}/"
        print(f"Plataforma de nieve disponible en {url}  (Ctrl+C para detener)")
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
