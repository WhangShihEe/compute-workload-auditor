#!/usr/bin/env python3
"""A fake of the auditor's model for tests: an OpenAI-compatible chat endpoint
that plays a fixed audit. Its first turn reads job.sbatch; its second submits
every claim it was asked about as supported, quoting the batch script's first
line. FAKE_MODEL_RESULTS="observation=unsupported,..." changes results.

    fake_model.py [port]     (default 8000; listens on every interface)

Standard library only: it also runs inside the stack's python image.
"""
import json
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

RESULTS = dict(pair.split("=") for pair in os.environ.get("FAKE_MODEL_RESULTS", "").split(",") if "=" in pair)


def turn(request):
    messages = request["messages"]
    if not any(message["role"] == "tool" for message in messages):
        name, arguments = "read_file", {"path": "job.sbatch"}
    else:
        task = next(message["content"] for message in messages if message["role"] == "user")
        names = re.search(r"Claims to give a result for: (.*)\.", task).group(1).split(", ")
        name, arguments = "submit_verdict", {
            "summary": "A fake audit.",
            "claims": [{"claim": claim, "result": RESULTS.get(claim, "supported"),
                        "reasoning": "FAKE-REASONING about " + claim,
                        "evidence": [{"file": "job.sbatch", "line": 1, "quote": "#!/bin/bash"}]} for claim in names],
        }
    return {"role": "assistant", "content": None, "tool_calls": [
        {"id": "call-1", "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}]}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # /health, and /v1/models: what it says it serves
        body = json.dumps({"data": [{"id": "auditor", "root": "fake-model"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        body = json.dumps({
            "choices": [{"message": turn(request), "finish_reason": "tool_calls"}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 10},
            "seed_received": request.get("seed"),
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", int(sys.argv[1]) if len(sys.argv) > 1 else 8000), Handler).serve_forever()
