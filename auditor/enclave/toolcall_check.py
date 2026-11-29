#!/usr/bin/env python3
"""Check tool calling on the auditor's model, and probe known vLLM tool-call parser issues.

Standard library only, so it runs on any machine that can reach the model:

    python3 toolcall_check.py [--url http://localhost:8000/v1] [--model auditor] [--seeds 3] [--basic-only]

Probes (each run once per seed, non-streaming and streaming):
  basic       one tool, one argument: is the tool call well formed?
  whitespace  a string argument with leading spaces and a trailing newline: does it arrive intact?
              The same request is repeated with tool_choice "none" to see the model's raw text,
              which tells a parser fault from a model fault.
  final       a tool with four parameters: is the last one still there?
  reasoning   in every run above: did a tool call end up inside the reasoning instead of tool_calls?

Prints one line per run and a JSON summary; exits 1 if the basic probe fails.
"""
import argparse
import json
import sys
import urllib.request

WHITESPACE_TEXT = "    return loss\n"

TOOLS = {
    "basic": [{"type": "function", "function": {
        "name": "read_file", "description": "Read a file from the bundle.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}}],
    "whitespace": [{"type": "function", "function": {
        "name": "find_text", "description": "Find an exact text in a file. Whitespace is significant.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}, "text": {"type": "string"}}, "required": ["path", "text"]}}}],
    "final": [{"type": "function", "function": {
        "name": "search", "description": "Search files for a pattern.",
        "parameters": {"type": "object", "properties": {
            "pattern": {"type": "string"}, "path": {"type": "string"},
            "max_results": {"type": "integer"}, "case_sensitive": {"type": "boolean"}},
            "required": ["pattern", "path", "max_results", "case_sensitive"]}}}],
}
PROMPTS = {
    "basic": "Read the file src/train.py with the tool.",
    "whitespace": "Call find_text on path model.py. The text argument must be exactly the string that this JSON "
                  "literal decodes to, keeping its four leading spaces and its final newline: "
                  + json.dumps(WHITESPACE_TEXT),
    "final": "Search for the pattern wandb.init under the path src, with at most 5 results, not case sensitive.",
}
EXPECTED = {
    "basic": {"path": "src/train.py"},
    "whitespace": {"path": "model.py", "text": WHITESPACE_TEXT},
    "final": {"pattern": "wandb.init", "path": "src", "max_results": 5, "case_sensitive": False},
}


def post(url, body, stream):
    request = urllib.request.Request(url + "/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=600) as response:
        if not stream:
            message = json.load(response)["choices"][0]["message"]
            return {"content": message.get("content") or "",
                    "reasoning": message.get("reasoning") or message.get("reasoning_content") or "",
                    "tool_calls": [{"name": c["function"]["name"], "arguments": c["function"]["arguments"]}
                                   for c in message.get("tool_calls") or []]}
        out = {"content": "", "reasoning": "", "tool_calls": []}
        calls = {}
        for raw in response:
            line = raw.decode().strip()
            if not line.startswith("data:") or line == "data: [DONE]":
                continue
            choices = json.loads(line[5:]).get("choices") or []
            if not choices:
                continue
            delta = choices[0].get("delta") or {}
            out["content"] += delta.get("content") or ""
            out["reasoning"] += delta.get("reasoning") or delta.get("reasoning_content") or ""
            for part in delta.get("tool_calls") or []:
                call = calls.setdefault(part.get("index", 0), {"name": "", "arguments": ""})
                function = part.get("function") or {}
                call["name"] += function.get("name") or ""
                call["arguments"] += function.get("arguments") or ""
        out["tool_calls"] = [calls[i] for i in sorted(calls)]
        return out


def run(args, probe, seed, stream, tool_choice="auto"):
    body = {"model": args.model, "messages": [{"role": "user", "content": PROMPTS[probe]}],
            "tools": TOOLS[probe], "tool_choice": tool_choice, "seed": seed,
            "max_tokens": args.max_tokens, "stream": stream}
    return post(args.url, body, stream)


def judge(probe, result):
    """Return (ok, findings) for one parsed response."""
    findings = []
    marker_in_reasoning = "<tool_call>" in result["reasoning"] or "<function=" in result["reasoning"]
    if marker_in_reasoning and not result["tool_calls"]:
        findings.append("tool-call-inside-reasoning")
    if len(result["tool_calls"]) != 1:
        return False, findings + ["tool-calls=%d" % len(result["tool_calls"])]
    call = result["tool_calls"][0]
    try:
        arguments = json.loads(call["arguments"])
    except ValueError:
        return False, findings + ["arguments-not-json"]
    expected = EXPECTED[probe]
    if call["name"] != TOOLS[probe][0]["function"]["name"]:
        findings.append("wrong-name")
    last = list(expected)[-1]
    if last not in arguments:
        findings.append("final-parameter-dropped")
    for key in expected:
        if key not in arguments:
            findings.append("missing:" + key)
        elif isinstance(expected[key], str) and arguments[key] != expected[key] \
                and arguments[key].strip() == expected[key].strip():
            findings.append("whitespace-stripped:" + key)
        elif arguments[key] != expected[key]:
            findings.append("different:%s=%r" % (key, arguments[key]))
    return not findings, findings


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://localhost:8000/v1")
    parser.add_argument("--model", default="auditor")
    parser.add_argument("--seeds", type=int, default=3)
    parser.add_argument("--max-tokens", type=int, default=2048)
    parser.add_argument("--basic-only", action="store_true")
    args = parser.parse_args()

    summary = {}
    probes = ["basic"] if args.basic_only else ["basic", "whitespace", "final"]
    for probe in probes:
        for stream in (False, True):
            for seed in range(1, args.seeds + 1):
                result = run(args, probe, seed, stream)
                ok, findings = judge(probe, result)
                key = "%s/%s" % (probe, "stream" if stream else "plain")
                entry = summary.setdefault(key, {"runs": 0, "ok": 0, "findings": {}})
                entry["runs"] += 1
                entry["ok"] += ok
                for finding in findings:
                    name = finding.split("=")[0]
                    entry["findings"][name] = entry["findings"].get(name, 0) + 1
                print(json.dumps({"probe": key, "seed": seed, "ok": ok, "findings": findings,
                                  "tool_calls": result["tool_calls"],
                                  "reasoning_chars": len(result["reasoning"])}), flush=True)
                if probe == "whitespace" and not stream:
                    raw = run(args, probe, seed, False, tool_choice="none")
                    print(json.dumps({"probe": "whitespace/raw-model-text", "seed": seed,
                                      "content": raw["content"]}), flush=True)
    print("SUMMARY " + json.dumps(summary, sort_keys=True))
    basic = [v for k, v in summary.items() if k.startswith("basic/")]
    return 0 if all(v["ok"] == v["runs"] for v in basic) else 1


if __name__ == "__main__":
    sys.exit(main())
