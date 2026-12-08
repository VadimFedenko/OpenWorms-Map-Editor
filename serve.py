"""Run the map editor and its native conversion engine on localhost."""

import argparse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import re
import socket
import sys
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener
import webbrowser

from build import ROOT, build

sys.path.insert(0, str(ROOT / "core"))
from browser import dispatch
from local_installation import installation_request


WMDB = "https://www.wmdb.org"
LOOPBACK = "127.0.0.1"
MAX_REQUEST = 140 * 1024 * 1024


class WMDBRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        destination = urlparse(newurl)
        if destination.scheme != "https" or destination.hostname not in ("www.wmdb.org", "wmdb.org"):
            raise URLError("WMDB redirected outside its catalog")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class EditorServer(ThreadingHTTPServer):
    allow_reuse_address = not hasattr(socket, "SO_EXCLUSIVEADDRUSE")

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class EditorHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=self.server_directory, **kwargs)

    def send_data(self, data, kind, status=200):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        try:
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def send_json(self, data, status=200):
        self.send_data(json.dumps(data, separators=(",", ":")).encode("utf-8"), "application/json", status)

    def local_request(self):
        port = self.server.server_port
        host = self.headers.get("Host")
        origin = self.headers.get("Origin")
        return (host in (f"{LOOPBACK}:{port}", f"localhost:{port}") and
                (origin is None or origin == f"http://{host}"))

    def do_GET(self):
        if not self.local_request():
            self.send_error(403)
            return
        if self.path == "/__editor":
            self.send_json({"native": True, "localFolders": True, "installationPath": self.suggested_path})
            return
        if self.path.startswith("/__wmdb/"):
            self.wmdb()
            return
        super().do_GET()

    def do_POST(self):
        if not self.local_request():
            self.send_error(403)
            return
        if self.path != "/__editor":
            self.send_error(404)
            return
        if self.headers.get("Content-Type") != "application/json":
            self.send_error(415)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_error(400)
            return
        if not 0 < length <= MAX_REQUEST:
            self.send_error(413)
            return
        try:
            request = json.loads(self.rfile.read(length))
            result = installation_request(request) if request["action"].startswith("local_") else dispatch(request)
            self.send_json({"result": result})
        except Exception as error:
            self.send_json({"error": str(error) or type(error).__name__})

    def wmdb(self):
        page = re.fullmatch(r"/__wmdb/list/([1-9][0-9]{0,3})", self.path)
        item = re.fullmatch(r"/__wmdb/map/([1-9][0-9]{0,7})", self.path)
        if page:
            path = f"/maps/?page={page[1]}"
            limit, kind = 2 * 1024 * 1024, "text/plain; charset=UTF-8"
        elif item:
            path = f"/maps/{item[1]}-download"
            limit, kind = 32 * 1024 * 1024, "application/octet-stream"
        else:
            self.send_error(404)
            return
        try:
            request = Request(WMDB + path, headers={"User-Agent": "OpenWorms Map Editor/1.0"})
            with build_opener(WMDBRedirect()).open(request, timeout=15) as response:
                body = response.read(limit + 1)
            if len(body) > limit:
                raise ValueError("WMDB response exceeds the map size limit")
            if item and not body.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError("WMDB did not return a PNG download")
        except (URLError, OSError, ValueError) as error:
            self.send_data(str(error).encode("utf-8"), "text/plain; charset=UTF-8", 502)
            return
        self.send_data(body, kind)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="open the editor in your default browser")
    args = parser.parse_args()
    EditorHandler.server_directory = str(build())
    candidate = ROOT.parent
    EditorHandler.suggested_path = str(candidate) if (candidate / "DATA" / "Level").is_dir() else ""
    with EditorServer((LOOPBACK, args.port), EditorHandler) as server:
        url = f"http://{LOOPBACK}:{server.server_port}/"
        print(f"OpenWorms Map Editor  {url}", flush=True)
        if args.open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
