# The replay page

`replay/` is the demo's replay page: static files that replay the recorded
**event logs** under `event-logs/` (format: `docs/event-log.md`). A visitor
picks a recording or plays them all, switches between audited and unaudited
mode, and watches each event arrive; a verdict opens to the result for each
claim and to its audit trace. There is no backend and no build step.

```
replay/
  index.html       the page
  replay.css
  replay-core.js   reads indexes and event logs, turns events into steps (no DOM; tested)
  replay.js        draws and plays them
  test/            tests of replay-core.js and of every exported log
event-logs/
  index.json       the sets the page shows
  <set>/           one folder per set of recordings (below)
```

## See it

Serve the repo root with any static file server and open `/replay/`:

```sh
python3 -m http.server 8000     # then http://localhost:8000/replay/
```

Opening `index.html` from disk (`file://`) does not work: browsers refuse to
fetch the logs.

## Export event logs for the page

**Adding logs is adding files. No page code changes, nothing to rebuild.**
To export a set of recordings:

1. Make a folder `event-logs/<set>/` (letters, digits, `.`, `_`, `-`), with the
   event logs and audit traces copied in unchanged. Every line of an event log
   must be a JSON object with `ts`, `event` and the recording's `submission`;
   an audit trace must be JSON:

   ```
   event-logs/<set>/
     index.json
     events/<submission>.jsonl      one event log per submission, as written by the pipeline
     traces/<submission>.<attempt>.json   the audit trace a verdict event names, if exported
   ```

2. Write `event-logs/<set>/index.json`, a list with one object per recording:

   | Field | Required | Meaning |
   | --- | --- | --- |
   | `name` | yes | Unique within the set; it is in the recording's address (`#<set>/<name>`). |
   | `mode` | yes | `audited` or `unaudited`. |
   | `submission` | yes | The submission id, as in the event log. |
   | `events` | yes | Path of the event log, relative to the set's folder. |
   | `audit_traces` | yes | Paths of the exported audit traces, relative to the set's folder; `[]` if none. A trace's file name must be the one its `verdict` event has in `audit_trace`, and no two traces of a recording may share a file name. |
   | `entry` | no | The dataset entry's name (`ngpt-arch`). Give it whenever there is one: the picker puts an entry's recordings together under this name, and the mode switch uses it to find the same entry in the other mode, across sets. |
   | `seed` | no | The sampling seed, when a set holds several recordings of one entry. Under its entry's name a recording is called `seed <seed>`. |
   | `title` | no | What the page calls the recording, in place of `name` (or `seed <seed>`). |

   Other fields are ignored. Recordings appear in the order of the list. All
   paths stay inside the set's folder (no `..`, no absolute paths, no URLs).

3. Add the set to `event-logs/index.json`:

   ```json
   {"sets": [
     {"folder": "tracer-bullet", "title": "Tracer bullet", "about": "…"},
     {"folder": "<set>", "title": "Shown above the set's recordings", "about": "One or two sentences shown under a recording's title."}
   ]}
   ```

   `title` and `about` are optional. Sets appear in this order. Every folder
   under `event-logs/` must be listed.

4. Run `tests/replay/run.sh`. It checks every set against this contract and
   fails on a log or an index that breaks it. The page itself is more
   forgiving (it shows what it can and names the rest at the bottom), so a
   page that looks right is not the check: the test is.

Export audit traces only for public code (ADR-0014). A verdict whose trace is
not exported, or was not disclosed, replays fine: the page says so.

`event-logs/tracer-bullet/` is the worked example. `docs/event-log.md` says
how to copy a submission's event log and audit trace off `Host-CPU`.

## What the page does with things it does not know

The page is driven by the logs, so later stages need no change to it:

- **A new audit stage** (`"stage": "policy"`, or any other) gets its own node
  on the rail and its own steps, in the order the log has them. A decision or
  a claim's result is coloured by its word: `approve`, `allow`, `supported`
  (and `approved`, `allowed`, `pass`, `passed`) as approving; `reject`, `deny`,
  `contradicted` (and `rejected`, `denied`, `fail`, `failed`) as not;
  `uncertain`, `unsupported`, `unknown` as undecided; any other word neutral.
  The list is `TONES` in `replay-core.js`.
- **A field it does not know**, on any event or on a claim's result (timing,
  a reason, a harness name), is shown as recorded, name and value.
- **An event it does not know** gets a step with its name and its fields.
- **A line that is not JSON** is shown as unreadable; the rest still plays.
- **An audit trace** of any shape is shown: `reasoning` (text) and `evidence`
  (a list of `{"claim", "file", "line", "quote"}`) are laid out, everything
  else is shown as recorded. Everything from a log or a trace is put on the
  page as text, never as HTML.
- A set, an index entry or an event log the page cannot use (a bad folder name
  or path, a file that fails to load) is named at the bottom of the page; the
  others still play.
- A `released` whose `reason` is neither `verdict` nor `unaudited` is shown
  with its reason and not put down to a verdict. A `cancelled` is put down to
  a verdict only when the log's latest verdict is a non-approving one, so an
  audit-only submission (cancelled after approval) reads correctly.

The mode switch goes to the same dataset entry in the other mode: a recording
with the same `entry`, or, for recordings without an `entry`, of the same
bundle digest submitted under the same description. Among several it takes the
one last shown in that mode, else the one with the same `seed`, else the first.
If there is none it goes to the first recording in that mode.

Each event also opens to the line as recorded.

## Embed it

Publish `replay/` and `event-logs/` side by side, anywhere: every URL the page
uses is relative. If the logs live elsewhere, change `data-event-logs` on
`<main>` in `index.html` (a path relative to the page).

```html
<iframe src="/some/path/replay/" title="Replay of recorded event logs"
        style="width: 100%; height: 80vh; border: 0"></iframe>
```

- `…/replay/#<set>/<name>` opens on that recording.
- It is one column at every width and follows the visitor's light or dark
  setting.
- It makes no request outside its own folder and the logs.
- It starts playing on arrival without moving the scroll position (so it does
  not pull the host page around); once the visitor presses anything, it keeps
  the newest event in view.
- Do not give the iframe a `sandbox` attribute without `allow-scripts` and
  `allow-same-origin`: without the second, the browser treats the page's own
  log requests as cross-origin and blocks them.

## Tests

```sh
tests/replay/run.sh            # logic and exported logs; node, or docker if node is not installed (tests/run.sh runs this)
tests/replay/run.sh --browser  # plus the page in headless Chromium (docker; fetches playwright from npm)
```

The browser check serves the repo under a subpath and plays the tracer bullet,
switches mode, opens the verdict and trace views, plays all, checks 360 px and
320 px widths and an iframe, and adds a set with a policy stage and unknown
fields to a copy of the logs. `REPLAY_SHOTS=<dir>` keeps its screenshots.

The page is plain scripts with no build, so the logic is kept out of the DOM
code: change what an event means or how indexes are read in `replay-core.js`
with a test in `replay/test/core.test.js`; `replay.js` only draws.
