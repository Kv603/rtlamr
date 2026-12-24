"""Small rtl_tcp simulator. Supply dongle metadata and neutral I/Q, no RF or meter."""
import socket
import socketserver
import struct
import time


class Stream(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            self.request.sendall(struct.pack(">4sII", b"RTL0", 5, 29))
            self.request.settimeout(2)
            while True:
                self.request.sendall(b"\x7f" * 32768)
                time.sleep(.01)
        except (OSError, socket.timeout):
            pass


class Radio(socketserver.TCPServer):
    allow_reuse_address = True


if __name__ == "__main__":
    with Radio(("0.0.0.0", 1234), Stream) as service:
        service.serve_forever()
