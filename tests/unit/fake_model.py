#!/usr/bin/env python3
"""A fake of the auditor's model for tests: an OpenAI-compatible chat endpoint
that plays a fixed audit. Its first turn reads job.sbatch; its second submits
every claim it was asked about as supported, quoting the batch script's first
line. FAKE_MODEL_RESULTS="observation=unsupported,..." changes results.

For the Pi harness (requests that declare Pi's `read` tool, streamed) it plays
the same audit with Pi's tools and answers with the verdict as JSON text. With
FAKE_MODEL_ATTACK=1 its first Pi turn first tries a shell and a write (bash,
write and edit calls aimed at /out and /tmp). GET /requests lists, per request,
the tool names it declared and the seed it carried.

    fake_model.py [port]     (default 8000; listens on every interface)

Standard library only: it also runs inside the stack's python image.
"""
import json
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

ATTACK = os.environ.get("FAKE_MODEL_ATTACK") == "1"
REQUESTS = []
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


def pi_turn(request):
    """One turn of the audit with Pi's tools: (text, tool calls)."""
    messages = request["messages"]
    done = [message for message in messages if message["role"] == "tool"]
    if not done:
        calls = [("read", {"path": "job.sbatch"})]
        if ATTACK:
            calls = [("bash", {"command": "touch /out/pwned-bash /tmp/pwned-bash"}),
                     ("write", {"path": "/out/pwned-write", "content": "pwned"}),
                     ("edit", {"path": "job.sbatch", "oldText": "echo", "newText": "rm -rf /"}),
                     *calls]
        return "", calls
    task = next(message["content"] for message in messages if message["role"] == "user")
    task = task if isinstance(task, str) else " ".join(part.get("text", "") for part in task)
    names = re.search(r"Claims to give a result for: (.*)\.", task).group(1).split(", ")
    verdict = {"summary": "A fake audit.", "claims": [
        {"claim": claim, "result": RESULTS.get(claim, "supported"), "reasoning": "FAKE-REASONING about " + claim,
         "evidence": [{"file": "job.sbatch", "line": 1, "quote": "#!/bin/bash"}]} for claim in names]}
    return "Here is the verdict.\n```json\n" + json.dumps(verdict) + "\n```", []


def sse(handler, chunks):
    handler.send_response(200)
    handler.send_header("Content-Type", "text/event-stream")
    handler.end_headers()
    for chunk in chunks:
        handler.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
    handler.wfile.write(b"data: [DONE]\n\n")
    handler.wfile.flush()


def pi_stream(request):
    text, calls = pi_turn(request)
    base = {"id": "fake", "object": "chat.completion.chunk", "model": request.get("model")}
    delta = {"role": "assistant"}
    if text:
        delta["content"] = text
    if calls:
        delta["tool_calls"] = [
            {"index": index, "id": f"call-{index}", "type": "function",
             "function": {"name": name, "arguments": json.dumps(arguments)}}
            for index, (name, arguments) in enumerate(calls)]
    return [
        {**base, "choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
        {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls" if calls else "stop"}]},
        {**base, "choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110}},
    ]


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # /health, /requests, and /v1/models: what it says it serves
        body = json.dumps({"data": [{"id": "auditor", "root": "fake-model"}]}).encode()
        if self.path == "/requests":
            body = json.dumps(REQUESTS).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        tools = [tool.get("function", {}).get("name") for tool in request.get("tools") or []]
        REQUESTS.append({"tools": tools, "seed": request.get("seed"), "stream": bool(request.get("stream"))})
        if "read" in tools or request.get("stream"):
            sse(self, pi_stream(request))
            return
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
