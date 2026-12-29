"""Stands in for the servers the monitoring agents report to, so nothing leaves this machine.

GET /stats returns the number of bytes received since the last call.
"""

import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

lock = threading.Lock()
received = 0


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def reply(self, body=b'{}', status=200):
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        global received
        if self.path == '/stats':
            with lock:
                body, received = str(received).encode(), 0
            self.reply(body)
        elif self.path == '/info':  # Datadog asks which formats the agent takes
            self.reply(b'{"endpoints":["/v0.4/traces","/v0.5/traces"],"client_drop_p0s":false}')
        else:
            self.reply()

    def read_body(self):
        if 'chunked' not in self.headers.get('Transfer-Encoding', ''):
            return len(self.rfile.read(int(self.headers.get('Content-Length') or 0)))
        total = 0
        while size := int(self.rfile.readline().strip() or b'0', 16):
            total += len(self.rfile.read(size))
            self.rfile.readline()
        self.rfile.readline()
        return total

    def do_POST(self):
        global received
        size = self.read_body()
        with lock:
            received += size
        self.reply(status=202 if 'intake' in self.path else 200)  # Elastic expects a 202

    do_PUT = do_POST


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 256


Server(('127.0.0.1', int(sys.argv[1])), Handler).serve_forever()
