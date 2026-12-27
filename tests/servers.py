"""
Local servers: a web server to expose, with ways to visit it, and a name server
"""
import http.server
import socket
import ssl
import struct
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


class NameServer:
    """
    Answers like the name server that is in charge of trycloudflare.com. Every name exists,
    unless a test changes that.
    """
    def __init__(self):
        self.asked = []
        self.exists = lambda name: True
        self.in_charge = True
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._socket.bind(("127.0.0.1", 0))
        self.port = self._socket.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self._socket.sendto(b"", ("127.0.0.1", self.port))
        self._thread.join()
        self._socket.close()

    def _serve(self):
        while True:
            try:
                query, client = self._socket.recvfrom(512)
            except ConnectionResetError:
                continue  # Windows: the client of the last answer is gone
            if not query:
                return
            question, labels = query[12:], []
            while question[0]:
                labels.append(question[1:question[0] + 1].decode())
                question = question[question[0] + 1:]
            name = ".".join(labels)
            self.asked.append(name)
            exists = self.exists(name)
            flags = 0x8000 | (0x0400 if self.in_charge else 0x0080) | (0 if exists else 3)
            answer = query[:2] + struct.pack(">5H", flags, 1, int(exists), 0, 0) + query[12:]
            if exists:
                answer += struct.pack(">3HIH4B", 0xC00C, 1, 1, 60, 4, 192, 0, 2, 1)
            self._socket.sendto(answer, client)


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
