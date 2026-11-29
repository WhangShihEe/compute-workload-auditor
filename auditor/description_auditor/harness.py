"""The harness boundary (ADR-0015): bundle in, findings out.

A harness is one function:

    run(audit, model) -> findings

`audit` is what to check:

    {"bundle": <path of the unpacked bundle>,
     "description": <the submitted description>,
     "claims": [<the audit plan's claims to check against the code: {"name", "asks", ...}>],
     "context_claims": [<the plan's other claims: shown, not checked>],
     "seed": <int>, "effort_budget": {"steps": <int>, "seconds": <int>}}

`model` is the ChatModel to use (model.py); a harness that brings its own
client reads the same endpoint from model.url and model.name.

`findings` is what the harness established:

    {"harness": <its name>,
     "claims": {<claim name>: {"result": supported | contradicted | unsupported | undetermined,
                               "reasoning": <text>,
                               "evidence": [{"file", "line", "quote", "found"}]}},
     "summary": <text>,
     "finished": <bool: the harness reached a verdict of its own>,
     "stopped_by": verdict | effort-budget | model-error,
     "note": <text: why it stopped, if not by a verdict>,
     "steps": <int>, "seconds": <float>, "usage": {...},
     "trace": {<whatever the harness recorded, for the audit trace>}}

It must return a result for every claim it was given (undetermined for what it
could not settle), stay inside the effort budget, and never execute or write
anything. The verdict and the audit trace are assembled from the findings in
audit.py, so every harness produces the same verdict format.

To add a harness: write the function, add it to HARNESSES. The HARNESS setting
picks one per audit.
"""
from . import own_loop

DEFAULT = own_loop.NAME
HARNESSES = {own_loop.NAME: own_loop.run}
