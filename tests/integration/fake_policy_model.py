#!/usr/bin/env python3
"""A stand-in for the auditor's model, so the policy stage can be checked offline.

    fake_policy_model.py PORT

Serves the two OpenAI-compatible routes the policy auditor uses on
127.0.0.1:PORT. It is not a policy: it answers `DECISION: allow` when the
request mentions unlearning and `DECISION: deny` otherwise, which is enough
for tests/integration/policy_stage.sh to see each decision travel through the
gatekeeper. The real-model check is in docs/policy-auditor.md.
"""
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send({"data": [{"id": "auditor", "root": "fake/policy-model"}]})

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        decision = "allow" if "unlearn" in body.lower() else "deny"
        self.send({"model": "auditor", "choices": [{"finish_reason": "stop", "message": {
            "role": "assistant", "reasoning": "fake model", "content": f"DECISION: {decision}"}}]})

    def send(self, obj):
        data = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
