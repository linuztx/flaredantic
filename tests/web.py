"""
A local web server to expose, and ways to visit it
"""
import http.server
import socket
import ssl
import threading
import uuid


class Site:
    """
    A web server whose page is a secret that only it knows. /events sends it as an event,
    and leaves the connection open like event streams do.
    """
    def __init__(self, address="127.0.0.1", certificate=None):
        self.secret = secret = uuid.uuid4().hex
        self._closing = closing = threading.Event()

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                if self.path == "/events":
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    self.wfile.write(f"data: {secret}\n\n".encode())
                    closing.wait(30)
                    return
                self.send_header("Content-Length", str(len(secret)))
                self.end_headers()
                self.wfile.write(secret.encode())

            def log_message(self, *args):
                pass

        class Server(http.server.ThreadingHTTPServer):
            address_family = socket.AF_INET6 if ":" in address else socket.AF_INET

        self._server = Server((address, 0), Handler)
        if certificate:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(certificate)
            self._server.socket = context.wrap_socket(self._server.socket, server_side=True)
        self.port = self._server.server_port
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self._closing.set()
        self._server.shutdown()
        self._server.server_close()


def visit_address(address, context=None):
    """
    Get the page at a host:port. With an SSL context, also get the server's certificate.
    """
    host, port = address.split(":")
    connection = socket.create_connection((host, int(port)), timeout=20)
    if context:
        connection = context.wrap_socket(connection, server_hostname=host)
    with connection:
        certificate = connection.getpeercert(binary_form=True) if context else None
        connection.sendall(f"GET / HTTP/1.0\r\nHost: {host}\r\n\r\n".encode())
        answer = b"".join(iter(lambda: connection.recv(4096), b"")).decode()
    return (answer, certificate) if context else answer


def is_open(port):
    try:
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
        return True
    except OSError:
        return False
