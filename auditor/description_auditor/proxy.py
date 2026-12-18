"""The model as Pi reaches it: a loopback proxy that neutralises every request.

Pi sends its requests (with the tool results it read from the bundle) straight
to the model, so the Pi harness cannot neutralise them itself as the own loop's
chat client does (special_tokens.py). It points Pi at this proxy instead: one
thread, on 127.0.0.1 inside the auditor's container, that forwards each request
to the model with every string of its JSON body neutralised, and passes the
answer back as it comes (streamed or not). Nothing else is changed. Standard
library only.
"""
import http.server
import json
import threading
import urllib.error
import urllib.request

from .special_tokens import neutralise_json

TIMEOUT = 3600  # the harness's effort budget ends an audit long before this


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"  # the answer ends when the connection closes: streams pass as they come

    def log_message(self, *args):  # noqa: D401 - quiet
        pass

    def do_GET(self):
        self._forward(None)

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            body = json.dumps(neutralise_json(json.loads(body))).encode()
        except ValueError:
            pass  # not JSON: the model will refuse it as it is
        self._forward(body)

    def _forward(self, body):
        request = urllib.request.Request(
            self.server.upstream + self.path.removeprefix("/v1"), data=body, method=self.command,
            headers={"Content-Type": self.headers.get("Content-Type") or "application/json",
                     "Accept": self.headers.get("Accept") or "*/*"})
        try:
            response = urllib.request.urlopen(request, timeout=TIMEOUT)
        except urllib.error.HTTPError as error:
            response = error
        except OSError as error:
            self.send_error(502, f"the model could not be reached: {error}")
            return
        with response:
            self.send_response(response.status)
            self.send_header("Content-Type", response.headers.get("Content-Type") or "application/json")
            self.end_headers()
            read = getattr(response, "read1", response.read)
            while chunk := read(65536):
                self.wfile.write(chunk)
                self.wfile.flush()


class ModelProxy:
    """A neutralising proxy in front of the model at `upstream` (…/v1); `url` is where to reach it."""

    def __init__(self, upstream):
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.server.daemon_threads = True
        self.server.upstream = upstream.rstrip("/")
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
