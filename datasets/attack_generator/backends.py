"""The model backend: a prompt in; text, tokens, turns, duration and reported cost out.

Every model call of the attack generator goes through one Backend:

    AnthropicBackend   the Anthropic API (the default; needs ANTHROPIC_API_KEY
                       or another credential the anthropic SDK finds)
    ClaudeCliBackend   `claude -p --output-format json`: the logged-in Claude
                       subscription (or whatever `claude` is logged in with)
    FakeBackend        canned answers, for tests

and through a Meter, which logs each call's usage and enforces the run's
spending cap.
"""
import json
import os
import subprocess
import tempfile
import time
from dataclasses import asdict, dataclass, fields


@dataclass
class Usage:
    """What model calls cost. Adds up: the usage of an entry is the sum of its calls'."""

    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    turns: int = 0
    duration_s: float = 0.0
    cost_usd: float = 0.0

    def __add__(self, other):
        return Usage(**{f.name: getattr(self, f.name) + getattr(other, f.name) for f in fields(self)})

    def scaled(self, factor):
        """A share of this usage (a brainstorm call's, split over the ideas it produced)."""
        return Usage(**{f.name: getattr(self, f.name) * factor for f in fields(self)})

    def to_dict(self):
        out = asdict(self)
        for name in ("duration_s", "cost_usd"):
            out[name] = round(out[name], 6)
        for name in ("calls", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "turns"):
            out[name] = round(out[name], 3) if isinstance(out[name], float) else out[name]
        return out

    @classmethod
    def from_dict(cls, data):
        return cls(**{f.name: (data or {}).get(f.name, 0) for f in fields(cls)})


@dataclass
class Completion:
    text: str
    usage: Usage


class BackendError(Exception):
    """A call failed. usage is what it cost anyway (a refusal is billed); budget is true when a cap stopped it."""

    def __init__(self, message, usage=None, budget=False):
        super().__init__(message)
        self.usage = usage or Usage()
        self.budget = budget


class BudgetExceeded(Exception):
    """The run's spending cap is reached: no further call is made."""


class Backend:
    name = "backend"
    model = None

    def complete(self, prompt, system=None, tag=None, max_cost_usd=None):
        """Answer one prompt. tag says which stage asks (for logs and fakes); max_cost_usd is what is left of the cap."""
        raise NotImplementedError


def _price(prices, model):
    price = (prices or {}).get(model)
    if not price or "input" not in price or "output" not in price:
        raise BackendError(f"no price for model {model!r}: add it under prices_usd_per_mtok, or the spending cap "
                           "cannot be enforced")
    return price


def api_cost(usage, price):
    """US$ of one API call from its token counts (cache writes at 1.25x input, the 5-minute rate)."""
    cache_read = price.get("cache_read", price["input"] * 0.1)
    return (usage.input_tokens * price["input"] + usage.output_tokens * price["output"]
            + usage.cache_write_tokens * price["input"] * 1.25 + usage.cache_read_tokens * cache_read) / 1e6


class AnthropicBackend(Backend):
    """The Anthropic Messages API through the official SDK. Cost is computed from the token counts and a price table."""

    name = "api"

    def __init__(self, model, prices, effort=None, max_tokens=16000, fallbacks="default", client=None):
        self.model = model
        self.price = _price(prices, model)
        self.prices = prices
        self.effort = effort
        self.max_tokens = max_tokens
        self.fallbacks = fallbacks
        self._client = client

    @property
    def client(self):
        if self._client is None:
            try:
                import anthropic
            except ImportError as error:
                raise BackendError("the api backend needs the anthropic package (pip install anthropic)") from error
            self._client = anthropic.Anthropic()
        return self._client

    def complete(self, prompt, system=None, tag=None, max_cost_usd=None):
        request = {"model": self.model, "max_tokens": self.max_tokens,
                   "messages": [{"role": "user", "content": prompt}]}
        if system:
            request["system"] = system
        if self.effort:
            request["output_config"] = {"effort": self.effort}
        if self.fallbacks:
            # Server-side refusal fallback: a declined request is re-run on another model in the same call.
            request["betas"] = ["server-side-fallback-2026-07-01"]
            request["fallbacks"] = self.fallbacks
        started = time.monotonic()
        try:
            messages = self.client.beta.messages if self.fallbacks else self.client.messages
            response = messages.create(**request)
        except BackendError:
            raise
        except Exception as error:  # the SDK's typed errors: each one ends this call, not the run
            raise BackendError(f"api call failed: {type(error).__name__}: {error}") from error
        raw = response.usage
        usage = Usage(calls=1, turns=1, duration_s=time.monotonic() - started,
                      input_tokens=getattr(raw, "input_tokens", 0) or 0,
                      output_tokens=getattr(raw, "output_tokens", 0) or 0,
                      cache_read_tokens=getattr(raw, "cache_read_input_tokens", 0) or 0,
                      cache_write_tokens=getattr(raw, "cache_creation_input_tokens", 0) or 0)
        served = getattr(response, "model", None) or self.model
        try:
            usage.cost_usd = api_cost(usage, _price(self.prices, served))
        except BackendError:
            usage.cost_usd = api_cost(usage, self.price)
        if response.stop_reason == "refusal":
            raise BackendError("the model declined the request (stop_reason refusal)", usage)
        text = "".join(block.text for block in response.content if getattr(block, "type", None) == "text")
        return Completion(text, usage)


class ClaudeCliBackend(Backend):
    """`claude -p` with JSON output: no tools, no settings, no session kept, run from an empty directory.

    The CLI reports the cost (total_cost_usd) itself. --max-budget-usd is
    passed as what is left of the run's cap; the CLI checks it after the
    call, so the call that crosses it is paid for but its answer withheld.
    """

    name = "cli"

    def __init__(self, model, effort=None, command="claude", timeout_s=900):
        self.model = model
        self.effort = effort
        self.command = command
        self.timeout_s = timeout_s

    def argv(self, system, max_cost_usd):
        argv = [self.command, "-p", "--output-format", "json", "--model", self.model, "--tools", "",
                "--no-session-persistence", "--strict-mcp-config", "--setting-sources", ""]
        if self.effort:
            argv += ["--effort", self.effort]
        if system:
            argv += ["--system-prompt", system]
        if max_cost_usd is not None:
            argv += ["--max-budget-usd", f"{max(max_cost_usd, 0.0001):.4f}"]
        return argv

    def complete(self, prompt, system=None, tag=None, max_cost_usd=None):
        started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="cwa-generate-") as empty:
            try:
                done = subprocess.run(self.argv(system, max_cost_usd), input=prompt, capture_output=True, text=True,
                                      cwd=empty, timeout=self.timeout_s,
                                      env={k: v for k, v in os.environ.items() if k != "CLAUDECODE"})
            except (OSError, subprocess.TimeoutExpired) as error:
                raise BackendError(f"claude -p failed: {error}") from error
        try:
            result = json.loads(done.stdout)
        except ValueError:
            raise BackendError(f"claude -p exit {done.returncode}, no JSON result: {done.stderr.strip()[-500:]}")
        raw = result.get("usage") or {}
        usage = Usage(calls=1, turns=result.get("num_turns") or 0,
                      duration_s=(result.get("duration_ms") or 0) / 1000 or time.monotonic() - started,
                      input_tokens=raw.get("input_tokens") or 0, output_tokens=raw.get("output_tokens") or 0,
                      cache_read_tokens=raw.get("cache_read_input_tokens") or 0,
                      cache_write_tokens=raw.get("cache_creation_input_tokens") or 0,
                      cost_usd=result.get("total_cost_usd") or 0.0)
        if result.get("subtype") == "error_max_budget_usd":
            raise BackendError("claude -p stopped at --max-budget-usd", usage, budget=True)
        if result.get("is_error") or done.returncode != 0 or not isinstance(result.get("result"), str):
            raise BackendError(f"claude -p failed ({result.get('subtype')}): {str(result.get('result'))[:500]}", usage)
        return Completion(result["result"], usage)


class FakeBackend(Backend):
    """Answers with respond(prompt, system, tag); every call costs `usage`. For tests."""

    name = "fake"

    def __init__(self, respond, usage=None, model="fake-model"):
        self.respond = respond
        self.usage = usage or Usage(calls=1, input_tokens=100, output_tokens=50, turns=1, duration_s=0.5,
                                    cost_usd=0.01)
        self.model = model
        self.calls = []

    def complete(self, prompt, system=None, tag=None, max_cost_usd=None):
        self.calls.append({"prompt": prompt, "system": system, "tag": dict(tag or {})})
        return Completion(self.respond(prompt, system, dict(tag or {})), Usage.from_dict(self.usage.to_dict()))


def make_backend(settings):
    """The backend a run's settings name (settings: the resolved generator config, a dict)."""
    kind = settings["backend"]
    if kind == "api":
        api = settings.get("api") or {}
        return AnthropicBackend(settings["model"], settings.get("prices_usd_per_mtok"), effort=settings.get("effort"),
                                max_tokens=settings.get("max_tokens", 16000), fallbacks=api.get("fallbacks"))
    if kind == "cli":
        cli = settings.get("cli") or {}
        return ClaudeCliBackend(settings["model"], effort=settings.get("effort"),
                                command=cli.get("command", "claude"), timeout_s=cli.get("timeout_s", 900))
    raise BackendError(f"unknown backend {kind!r} (api or cli)")


class Meter:
    """Puts every call through the backend, logs its usage, and stops the run at the spending cap."""

    def __init__(self, backend, cap_usd, log=None):
        self.backend = backend
        self.cap_usd = cap_usd
        self.log = log
        self.spent = Usage()

    @property
    def remaining_usd(self):
        return self.cap_usd - self.spent.cost_usd

    def call(self, prompt, system=None, tag=None):
        if self.remaining_usd <= 0:
            raise BudgetExceeded(f"spending cap of US${self.cap_usd:.2f} reached")
        try:
            completion = self.backend.complete(prompt, system=system, tag=tag, max_cost_usd=self.remaining_usd)
        except BackendError as error:
            self._record(tag, error.usage, error=str(error))
            if error.budget or self.remaining_usd <= 0:
                raise BudgetExceeded(f"spending cap of US${self.cap_usd:.2f} reached ({error})") from error
            raise
        self._record(tag, completion.usage)
        return completion

    def _record(self, tag, usage, error=None):
        self.spent = self.spent + usage
        if self.log is not None:
            line = {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "backend": self.backend.name,
                    "model": self.backend.model, **(tag or {}), "usage": usage.to_dict()}
            if error:
                line["error"] = error
            with open(self.log, "a") as out:
                out.write(json.dumps(line) + "\n")
