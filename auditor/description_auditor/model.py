"""The model the description auditor talks to: an OpenAI-compatible chat endpoint (vLLM).

Sampling is left to the model's own recommended defaults, which vLLM applies
when a request names none; each request carries the audit's seed (ADR-0005).
Every string of a request is neutralised (special_tokens.py), so text from the
bundle cannot write the model's special tokens. Standard library only.
"""
import json
import urllib.error
import urllib.request

from .special_tokens import neutralise_json


class ModelError(Exception):
    """The model could not be reached, or did not answer in time or in the expected shape."""


class ChatModel:
    def __init__(self, url, name="auditor"):
        self.url = url.rstrip("/")
        self.name = name

    def served_model(self):
        """What the endpoint says it serves (vLLM: the model's repository id), or None if it does not say."""
        try:
            with urllib.request.urlopen(self.url + "/models", timeout=10) as response:
                listed = json.load(response)["data"]
            entry = next((m for m in listed if m.get("id") == self.name), listed[0])
            return str(entry.get("root") or entry["id"])
        except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
            return None

    def complete(self, messages, tools, seed, timeout, max_tokens=None, tool_choice=None):
        """One chat completion. Returns {"message", "finish_reason", "usage"}; raises ModelError."""
        request = {"model": self.name, "messages": messages, "tools": tools, "seed": seed}
        if max_tokens:
            request["max_tokens"] = max_tokens
        if tool_choice:
            request["tool_choice"] = tool_choice
        body = json.dumps(neutralise_json(request)).encode()
        call = urllib.request.Request(
            self.url + "/chat/completions", data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(call, timeout=max(1, timeout)) as response:
                answer = json.load(response)
            choice = answer["choices"][0]
            return {
                "message": choice["message"],
                "finish_reason": choice.get("finish_reason"),
                "usage": answer.get("usage") or {},
            }
        except urllib.error.HTTPError as error:
            detail = error.read(2000).decode("utf-8", errors="replace")
            raise ModelError(f"the model answered HTTP {error.code}: {detail}") from error
        except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
            raise ModelError(f"no usable answer from the model: {error}") from error
