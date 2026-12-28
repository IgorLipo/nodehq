"""Container entrypoint that keeps NodeHQ on loopback inside Docker.

Docker delivers published-port traffic from the bridge gateway, not from
127.0.0.1, and NodeHQ only trusts loopback peers (Tailscale Serve forwarding and
the no-auth Demo preview both require one). So NodeHQ keeps its normal loopback
bind on an internal port, and a small TCP forwarder listens on 0.0.0.0:8840 and
connects to NodeHQ from 127.0.0.1. Compose publishes 8840 only on the host's
loopback address.

Set NODEHQ_DOCKER_FORWARD=0 to skip the forwarder and run NodeHQ directly.
Other commands (for example `nodehq init` or `--help`) run unchanged.
"""

import os
import signal
import socket
import subprocess
import sys
import threading

PUBLIC_PORT = 8840
INTERNAL_PORT = 18840


def _pipe(src: socket.socket, dst: socket.socket) -> None:
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
    except OSError:
        pass
    finally:
        for sock, how in ((dst, socket.SHUT_WR), (src, socket.SHUT_RD)):
            try:
                sock.shutdown(how)
            except OSError:
                pass


def _handle(client: socket.socket) -> None:
    try:
        upstream = socket.create_connection(("127.0.0.1", INTERNAL_PORT), timeout=5)
    except OSError:
        client.close()
        return
    client.settimeout(None)
    upstream.settimeout(None)
    threading.Thread(target=_pipe, args=(client, upstream), daemon=True).start()
    _pipe(upstream, client)
    client.close()
    upstream.close()


def _forward() -> None:
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("0.0.0.0", PUBLIC_PORT))
    server.listen(128)
    while True:
        client, _ = server.accept()
        threading.Thread(target=_handle, args=(client,), daemon=True).start()


def main() -> None:
    args = sys.argv[1:] or ["nodehq"]
    passthrough = (
        args[0] != "nodehq"
        or len(args) > 1
        or os.environ.get("NODEHQ_DOCKER_FORWARD", "1") == "0"
    )
    if passthrough:
        os.execvp(args[0], args)

    env = dict(os.environ)
    env["NODEHQ_HOST"] = "127.0.0.1"
    env["NODEHQ_PORT"] = str(INTERNAL_PORT)
    child = subprocess.Popen(["nodehq"], env=env)

    def stop(signum, _frame):
        child.send_signal(signum)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    threading.Thread(target=_forward, daemon=True).start()
    sys.exit(child.wait())


if __name__ == "__main__":
    main()
