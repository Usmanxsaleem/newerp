"""Print an available loopback port for this local ERP instance."""
import socket
import sys

for port in range(8000, 8031):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", port))
    except OSError:
        sock.close()
        continue
    else:
        sock.close()
        print(port)
        raise SystemExit(0)
print("", end="")
raise SystemExit("No free local port found in range 8000-8030")
