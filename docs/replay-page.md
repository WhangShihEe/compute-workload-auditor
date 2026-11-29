# The replay page

`replay/` is the demo's replay page: static files that explain the demo in two
diagrams (how a job flows; the two auditors) and then replay the recorded
**event logs** under `event-logs/` (format: `docs/event-log.md`). A visitor
picks a run from the examples table or plays them all, switches between
audited and unaudited mode, and watches each event arrive; a verdict shows the
result for each claim and opens to its audit trace. Nothing plays on arrival.
There is no backend and no build step.

```
replay/
  index.html       the page, in this order: hero; how a job flows, with the audit
                   step opened into the two auditors; a policy toy; the system
                   diagram; the recorded runs and their replay
  replay.css       styled after aisafety.sg (navy hero, serif display type, hairline cards)
  fonts/           Newsreader and Figtree (SIL Open Font License), so nothing is fetched from outside
  examples.json    what a visitor is told about each dataset entry (below)
  replay-core.js   reads indexes and event logs, turns events into steps (no DOM; tested)
  diagram.js       the system diagram: machines, what runs on each, what moves between
                   them. Drawn twice: as an explanation, and inside the replay,
                   where the recorded events light it up
  explorer.js      the flowchart of the two auditors, and made-up jobs under a policy the visitor picks
  replay.js        the results, the table of recorded runs, and playing one on the diagram
  publish.sh       builds the site onto the gh-pages branch (below)
  test/            tests of replay-core.js and of every exported log
event-logs/
  index.json       the sets the page shows
  <set>/           one folder per set of recordings (below)
```

## What is on the page

1. **How a job flows.** Four cards in a line (submit, hold, decide, run), with
   the auditor hanging below the gatekeeper, off the line. A cone opens the
   auditor card into a flowchart: two objects (code, description) go into the
   description auditor; "approve" carries only the description on to the
   policy auditor, which also takes a policy; "reject" and "deny" end in
   "Stopped", "allow" in "Runs". The flowchart's boxes are in `index.html`
   (elements with `data-node`); `explorer.js` draws its arrows.
2. **Examples under the flowchart** (`explorer.js`): four made-up jobs and
   three policies to pick from. An illustration, not a recording: only the
   first policy (safety allowed, capabilities denied) is what the demo
   implements. The job whose description is false is stopped by the
   description auditor under every policy.
3. **Where the information goes** (`diagram.js`): the researcher on the submit
   host, the scheduler machine (job queue, gatekeeper, bundle store), the
   auditor enclave (the sealed description auditor, and the policy auditor),
   and the GPU node. Nine numbered arrows say what moves. `ZONES` and `EDGES`
   in the file are the whole description; change them when the pipeline
   changes. The list under it, "Open to attack today", is written by hand in
   `index.html` from ADR-0013 and the tickets.

   **The diagram is ahead of the code in one place.** It draws the policy
   auditor on the enclave, which is the intended design. Today
   `cwa-policy-auditor` runs on the scheduler machine and only its model query
   goes to the enclave (`docs/policy-auditor.md`). Issue #20 tracks closing
   the gap.
4. **Results**: three cards. *Effective*: one bar per kind of attack, each the
   share of jobs the two auditors together handled correctly, computed by the
   page from the audited runs of the featured set and from `examples.json`
   (below): "No attack" (honest descriptions) and "False description". A third
   bar, "Tampered code", is a placeholder with a made-up number, drawn hatched;
   a notice above the cards says hatched bars are made up (issue #22). *Fast*:
   the median time of a description audit and of a policy audit, read from the
   `duration_s` and `time_taken_s` of the verdict events. *Secure*: "TBC"
   for now; fill it in by hand in `index.html`, with only what a test shows.
5. **Three examples** and their replay: one run of each. A row reads as a
   line: the job, each auditor's verdict (✓ or ✕), the outcome; the line stops
   where the job was stopped. A job carries two marks: a folder icon for what
   the code really is and a document icon for what the description says.
   Clicking a mark replays that run on the system diagram: `diagramState` and
   `tokensFor` in `replay.js` map each event to box states and to what travels
   along which arrow. The event just reached is shown under the diagram; the
   whole event log is folded away beneath it. Nothing plays on arrival; the
   first example is already open, at its end, so it is plain that a job can
   be picked.

The flowchart and the rows of jobs under it share one grid (`--cols` and
`--gap` in `replay.css`), so a row's answers sit under the auditor that gave
them.

The boxes of both diagrams are HTML laid out by CSS, and the arrows are routed
from where the boxes end up (`wires` in `diagram.js`), so on a phone each
diagram becomes one column with its arrows down the sides.

## Which recordings are shown where

Attributes on `<main>` in `index.html`:

- `data-featured`: the set(s) the results are computed from and the examples
  are taken from.
- `data-examples`: the dataset entries shown as examples, in that order, one
  run each.
- `data-hidden`: sets not shown at all (the tracer bullet).

Every other recording is listed under "More recordings", folded away: audited
runs by set, and all unaudited runs in one table. A newly exported set
therefore shows up there without a page change.

`replay/examples.json` maps an entry id to `title`, `kind` (what the code
really is: "Safety" or "Capabilities"), `says_kind` (what the description
says), `expect` (`released` or `cancelled`: what should happen to it in
audited mode) and `order`. The results charts and the "1 of 3 wrong" flag are
computed against it. An entry it does not list is shown under its own id, is
not flagged and does not count in the charts. This file states, for visitors,
what the hidden reference judgements say; it is read by the page only, never
by an auditor.

## See it

Serve the repo root with any static file server and open `/replay/`:

```sh
python3 -m http.server 8000     # then http://localhost:8000/replay/
```

Opening `index.html` from disk (`file://`) does not work: browsers refuse to
fetch the logs.

## Publish it

`replay/publish.sh --push` builds the site and pushes it to the `gh-pages`
branch: the page at the root (`index.html` and its files, pointed at
`event-logs/`) with the exported event logs beside it, and nothing else of
the repository. GitHub Pages serves that branch as it is: in the repository's
Settings, Pages, choose "Deploy from a branch", branch `gh-pages`, folder
`/ (root)`. The site then lives at `<the account's Pages domain>/compute-workload-auditor/`.

Publish again after changing the page or exporting new logs; each publish is
one commit on top of the branch, pushed normally.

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

**The browser check is out of date.** It was written for the page's first
layout (a chip per recording, a replay that starts on arrival) and has not
been updated for the redesign (examples table, nothing playing on arrival), so
`--browser` fails today. The default run, which `tests/run.sh` uses, is
unaffected. Update `tests/replay/browser_check.js` once the design settles.

The page is plain scripts with no build, so the logic is kept out of the DOM
code: change what an event means or how indexes are read in `replay-core.js`
with a test in `replay/test/core.test.js`; `replay.js` only draws.
