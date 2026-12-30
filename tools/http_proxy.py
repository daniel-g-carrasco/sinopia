#!/usr/bin/env python3
"""Minimal HTTP forward proxy, to lend this computer's internet access to the tablet.

It listens on the loopback address only. The tablet reaches it through an SSH
reverse tunnel over the USB cable, so nothing is opened on the network:

    python3 tools/http_proxy.py                      # on the computer
    . ./sonda/usb-network.sh                        # in another terminal
    ssh -R 3128:127.0.0.1:3128 "root@$USB_ADDRESS"
    export http_proxy=http://127.0.0.1:3128 https_proxy=http://127.0.0.1:3128   # on the tablet

It handles CONNECT (used for https) and plain http requests with an absolute
URL. One connection per request: enough for a package manager.
"""
import argparse
import select
import socket
import socketserver
import sys
import urllib.parse

HOST = "127.0.0.1"
DEFAULT_PORT = 3128
HEAD_LIMIT = 65536
BUFFER = 65536
CONNECT_TIMEOUT_S = 20
IDLE_TIMEOUT_S = 120


def relay(a, b):
    """Copies bytes both ways until one side closes or nothing moves for a while."""
    sockets = [a, b]
    while True:
        readable, _, _ = select.select(sockets, [], [], IDLE_TIMEOUT_S)
        if not readable:
            return
        for source in readable:
            data = source.recv(BUFFER)
            if not data:
                return
            (b if source is a else a).sendall(data)


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        client = self.request
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = client.recv(BUFFER)
            if not chunk or len(head) > HEAD_LIMIT:
                return
            head += chunk
        head, _, rest = head.partition(b"\r\n\r\n")
        lines = head.split(b"\r\n")
        try:
            method, target, version = lines[0].decode("latin-1").split(" ", 2)
        except ValueError:
            return
        try:
            if method == "CONNECT":
                host, _, port = target.rpartition(":")
                upstream = socket.create_connection((host.strip("[]"), int(port)), CONNECT_TIMEOUT_S)
                client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            else:
                url = urllib.parse.urlsplit(target)
                if url.scheme != "http" or not url.hostname:
                    client.sendall(b"HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\n")
                    return
                upstream = socket.create_connection((url.hostname, url.port or 80), CONNECT_TIMEOUT_S)
                path = urllib.parse.urlunsplit(("", "", url.path or "/", url.query, ""))
                headers = [line for line in lines[1:]
                           if not line.lower().startswith((b"proxy-connection:", b"connection:"))]
                request = [f"{method} {path} {version}".encode("latin-1")] + headers + [b"Connection: close"]
                upstream.sendall(b"\r\n".join(request) + b"\r\n\r\n" + rest)
        except OSError as error:
            print(f"{target}: {error}", file=sys.stderr, flush=True)
            client.sendall(b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\n\r\n")
            return
        print(f"{method} {target}", flush=True)
        with upstream:
            upstream.settimeout(None)
            try:
                relay(client, upstream)
            except OSError:
                pass


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    arguments = parser.parse_args()
    with Server((HOST, arguments.port), Handler) as server:
        print(f"listening on {HOST}:{arguments.port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
