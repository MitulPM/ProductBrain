"""A stdio MCP client carrying only a bounded exact reference to the CI broker."""
import json
import socket
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from engine.python.mcp_stdio import serve


def main():
    socket_path=sys.argv[1]

    def read(reference):
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as sock:
            sock.settimeout(2)
            sock.connect(socket_path)
            sock.sendall(json.dumps({"reference":reference}).encode("ascii")+b"\n")
            with sock.makefile("rb") as stream:
                line=stream.readline(80 * 1024 + 1)
            if not line.endswith(b"\n") or len(line)>80 * 1024:
                return {}
            return json.loads(line)

    serve(sys.stdin.buffer,sys.stdout,read)


if __name__=="__main__":
    main()
