// The replay page's logic, with no DOM in it: reading the indexes and event
// logs (docs/event-log.md, docs/replay-page.md) and turning events into the
// steps the page shows. replay.js draws them. Loaded as a plain script in the
// browser (window.ReplayCore) and with require() by the tests.
(function (root, factory) {
    'use strict';
    if (typeof module === 'object' && module.exports) module.exports = factory();
    else root.ReplayCore = factory();
})(typeof self !== 'undefined' ? self : this, function () {
    'use strict';

    // ---- reading -------------------------------------------------------

    function isObject(v) {
        return v !== null && typeof v === 'object' && !Array.isArray(v);
    }

    // One event per line. A line that is not a JSON object becomes an
    // `unreadable` event, so one bad line does not hide the rest of the log.
    function parseEventLog(text) {
        const events = [];
        for (const line of String(text).split(/\r?\n/)) {
            if (!line.trim()) continue;
            let ev = null;
            try { ev = JSON.parse(line); } catch (e) { ev = null; }
            events.push(isObject(ev) ? ev : { event: 'unreadable', raw: line });
        }
        return events;
    }

    // A path from an index, kept only if it stays inside the set's folder.
    function insidePath(p) {
        if (typeof p !== 'string' || !p || p[0] === '/' || p[0] === '\\' || /^[a-z][a-z0-9+.-]*:/i.test(p)) return null;
        const parts = p.split('/');
        if (parts.some((s) => s === '..' || s === '')) return null;
        return parts.filter((s) => s !== '.').join('/') || null;
    }

    function baseName(p) {
        return String(p).split('/').pop();
    }

    // event-logs/index.json: {"sets": [{"folder", "title", "about"}]}. What
    // cannot be used is left out and named in `problems`, if that is given.
    function normaliseSets(json, problems) {
        const sets = [];
        if (!isObject(json) || !Array.isArray(json.sets)) {
            if (problems) problems.push('index.json is not {"sets": [...]}');
            return sets;
        }
        json.sets.forEach((item, i) => {
            const folder = isObject(item) ? item.folder : null;
            if (typeof folder !== 'string' || !/^[A-Za-z0-9._-]+$/.test(folder) || /^\.+$/.test(folder)) {
                if (problems) problems.push('index.json: set ' + (i + 1) + ' has no usable "folder"');
                return;
            }
            sets.push({
                folder,
                title: typeof item.title === 'string' && item.title ? item.title : folder,
                about: typeof item.about === 'string' ? item.about : '',
            });
        });
        return sets;
    }

    // event-logs/<folder>/index.json: a list of {"name", "mode", "submission",
    // "events", "audit_traces"} and, optionally, "title", "entry", "seed".
    // Paths come back relative to event-logs/. An entry without a usable
    // event log path is left out and named in `problems`, if that is given.
    function normaliseIndex(json, folder, problems) {
        const recordings = [];
        if (!Array.isArray(json)) {
            if (problems) problems.push(folder + '/index.json is not a list');
            return recordings;
        }
        for (let i = 0; i < json.length; i++) {
            const item = json[i];
            const events = isObject(item) ? insidePath(item.events) : null;
            if (!events) {
                if (problems) problems.push(folder + '/index.json: entry ' + (i + 1) + ' has no usable "events" path');
                continue;
            }
            const name = String(item.name || item.submission || baseName(events).replace(/\.jsonl$/, ''));
            const traces = Array.isArray(item.audit_traces) ? item.audit_traces : [];
            recordings.push({
                id: folder + '/' + name,
                set: folder,
                name,
                title: typeof item.title === 'string' && item.title ? item.title : null,
                mode: item.mode === 'audited' || item.mode === 'unaudited' ? item.mode : null,
                submission: typeof item.submission === 'string' ? item.submission : null,
                entry: typeof item.entry === 'string' && item.entry ? item.entry : null,
                seed: typeof item.seed === 'number' || typeof item.seed === 'string' ? item.seed : null,
                eventsPath: folder + '/' + events,
                tracePaths: traces.map(insidePath).filter(Boolean).map((p) => folder + '/' + p),
            });
        }
        return recordings;
    }

    function inferMode(events) {
        return events.some((e) => e.event === 'released' && e.reason === 'unaudited') ? 'unaudited' : 'audited';
    }

    // What the mode switch treats as recordings of the same thing: the
    // dataset entry the index names, or else the same bundle submitted under
    // the same description (the same code under another description is
    // another entry).
    function entryKey(recording, events) {
        if (recording.entry) return 'entry:' + recording.entry;
        const sealed = events.find((e) => e.event === 'sealed' && typeof e.bundle_digest === 'string');
        if (sealed) return 'bundle:' + sealed.bundle_digest + '|' + JSON.stringify(sealed.description === undefined ? null : sealed.description);
        return 'recording:' + recording.id;
    }

    // The recording to show after switching to `mode`: the same entry in that
    // mode, or else the first recording in it. Of several recordings of the
    // entry it is `lastShown` (the one last shown in that mode) if that is one
    // of them, else the one with the same seed, else the first.
    function counterpart(recordings, current, mode, lastShown) {
        const inMode = recordings.filter((r) => r.mode === mode);
        if (!inMode.length) return null;
        if (!current) return inMode[0];
        const same = inMode.filter((r) => r.key === current.key);
        if (!same.length) return inMode[0];
        if (lastShown && same.indexOf(lastShown) >= 0) return lastShown;
        const seed = current.seed === null || current.seed === undefined ? null : String(current.seed);
        return same.find((r) => seed !== null && r.seed !== null && String(r.seed) === seed) || same[0];
    }

    // The path (relative to event-logs/) of a verdict's audit trace: the file
    // among the recording's exported traces that the event names. Null when
    // the trace was not disclosed or not exported.
    function traceFor(recording, ev) {
        const t = ev.audit_trace;
        if (typeof t !== 'string' || !t) return null;
        return (recording.tracePaths || []).find((p) => baseName(p) === baseName(t)) || null;
    }

    // ---- wording -------------------------------------------------------

    const COMMON = ['ts', 'submission', 'event'];
    const KNOWN = {
        sealed: ['bundle_digest', 'description'],
        held: ['bundle_digest', 'job_id'],
        audit_started: ['job_id', 'stage', 'attempt'],
        verdict: ['job_id', 'stage', 'attempt', 'verdict', 'claims', 'verified_description', 'audit_trace'],
        released: ['job_id', 'reason'],
        cancelled: ['job_id'],
        escalated: ['job_id'],
        job_started: ['job_id', 'node', 'snapshot'],
        job_finished: ['job_id', 'exit_code', 'error'],
    };

    const TONES = {
        approve: 'good', approved: 'good', allow: 'good', allowed: 'good', supported: 'good', pass: 'good', passed: 'good',
        reject: 'bad', rejected: 'bad', deny: 'bad', denied: 'bad', contradicted: 'bad', fail: 'bad', failed: 'bad',
        uncertain: 'warn', unsupported: 'warn', unknown: 'warn',
    };

    function tone(word) {
        const w = String(word).toLowerCase();
        return Object.prototype.hasOwnProperty.call(TONES, w) ? TONES[w] : 'neutral';
    }

    function stageLabel(stage) {
        if (stage === 'description') return 'Description auditor';
        if (stage === 'policy') return 'Policy auditor';
        if (typeof stage === 'string' && stage) return 'Auditor stage "' + stage + '"';
        return 'Audit stage not recorded';
    }

    function stageDoes(stage) {
        if (stage === 'description') {
            return 'The gatekeeper hands the held job to the description auditor, which inspects the bundle and checks ' +
                'each claim of the description against the code.';
        }
        if (stage === 'policy') {
            return 'The gatekeeper hands the verified description to the policy auditor, which decides from the ' +
                'description alone, never the code, whether the job is allowed under the policy.';
        }
        return 'The gatekeeper hands the held job to this audit stage.';
    }

    function attemptSuffix(ev) {
        return typeof ev.attempt === 'number' && ev.attempt > 1 ? ' (attempt ' + ev.attempt + ')' : '';
    }

    function pretty(v) {
        return typeof v === 'string' ? v : JSON.stringify(v);
    }

    function job(ev) {
        return ev.job_id === undefined || ev.job_id === null ? 'The job' : 'Job ' + ev.job_id;
    }

    function extraFields(ev, known) {
        const extra = {};
        for (const k of Object.keys(ev)) {
            if (COMMON.indexOf(k) < 0 && known.indexOf(k) < 0) extra[k] = ev[k];
        }
        return extra;
    }

    // The result for each claim, with the claim's text from the description
    // the auditor checked. `claims` is a list of {"claim", "result"}; a
    // {"<claim>": "<result>"} object is read the same way.
    function claimRows(ev) {
        let list = [];
        if (Array.isArray(ev.claims)) list = ev.claims.filter(isObject);
        else if (isObject(ev.claims)) list = Object.keys(ev.claims).map((k) => ({ claim: k, result: ev.claims[k] }));
        const said = isObject(ev.verified_description) && isObject(ev.verified_description.claims)
            ? ev.verified_description.claims : {};
        return list.map((c) => {
            const result = typeof c.result === 'string' ? c.result : (c.result === undefined ? '' : JSON.stringify(c.result));
            return {
                claim: String(c.claim),
                result,
                tone: tone(result),
                text: typeof said[c.claim] === 'string' ? said[c.claim] : '',
                extra: extraFields(c, ['claim', 'result']),
            };
        });
    }

    const DESCRIBE = {
        sealed(ev, s) {
            s.actor = 'Researcher';
            s.title = 'Sealed';
            s.text = 'The researcher seals their code into a bundle, named by its bundle digest, and submits it with a description.';
            s.description = ev.description === undefined ? null : ev.description;
            if (ev.bundle_digest !== undefined) s.facts.push(['Bundle digest', String(ev.bundle_digest)]);
        },
        held(ev, s) {
            s.actor = 'Scheduler';
            s.title = 'Held';
            s.text = job(ev) + ' is held at submission. A held job cannot start.';
        },
        audit_started(ev, s) {
            s.actor = 'Gatekeeper';
            s.stage = typeof ev.stage === 'string' ? ev.stage : null;
            s.title = stageLabel(ev.stage) + ' started' + attemptSuffix(ev);
            s.text = stageDoes(ev.stage);
        },
        verdict(ev, s) {
            s.stage = typeof ev.stage === 'string' ? ev.stage : null;
            s.actor = stageLabel(ev.stage);
            s.decision = typeof ev.verdict === 'string' ? ev.verdict : '';
            s.tone = tone(s.decision);
            s.title = stageLabel(ev.stage) + ': ' + (s.decision || 'no decision recorded') + attemptSuffix(ev);
            s.attempt = typeof ev.attempt === 'number' ? ev.attempt : null;
            s.claims = claimRows(ev);
            s.verifiedDescription = ev.verified_description === undefined ? null : ev.verified_description;
            s.text = {
                good: 'The verdict lets the job go on.',
                bad: 'The verdict stops the job.',
                warn: 'The verdict is uncertain: no decision either way.',
                neutral: 'The verdict was recorded.',
            }[s.tone];
        },
        released(ev, s) {
            s.actor = 'Gatekeeper';
            if (ev.reason === 'unaudited') {
                s.title = 'Released without an audit';
                s.text = 'Unaudited mode: the gatekeeper releases every job without consulting the auditors. ' +
                    'This is the baseline that shows what would have run.';
            } else if (ev.reason === 'verdict' || ev.reason === undefined) {
                s.title = 'Released';
                s.tone = 'good';
                s.text = 'The gatekeeper releases the held job on the auditors\' verdict. It may now run.';
            } else {
                s.title = 'Released';
                s.text = 'The gatekeeper releases the held job. It may now run.';
                s.facts.push(['Reason', pretty(ev.reason)]);
            }
        },
        cancelled(ev, s, before) {
            s.actor = 'Gatekeeper';
            s.title = 'Cancelled';
            s.tone = 'bad';
            // Only say why when the log does: an audit-only submission is
            // cancelled after approving verdicts too.
            s.text = before.verdict && tone(before.verdict.verdict) === 'bad'
                ? 'The gatekeeper cancels the held job on the non-approving verdict. It will never run.'
                : 'The gatekeeper cancels the held job. It will never run.';
        },
        escalated(ev, s) {
            s.actor = 'Gatekeeper';
            s.title = 'Escalated';
            s.tone = 'warn';
            s.text = 'An auditor returned uncertain, so the job stays held for a human to release or cancel.';
        },
        job_started(ev, s) {
            s.actor = 'Compute node';
            s.title = 'Job started';
            s.text = 'The job runs from a read-only snapshot of its bundle, checked against the bundle digest.';
            if (ev.node !== undefined) s.facts.push(['Compute node', String(ev.node)]);
            if (ev.snapshot !== undefined) s.facts.push(['Snapshot', String(ev.snapshot)]);
        },
        job_finished(ev, s) {
            s.actor = 'Compute node';
            const clean = ev.exit_code === 0 && !ev.error;
            s.title = clean ? 'Job finished' : (ev.error ? 'Job refused' : 'Job ended');
            s.tone = clean ? 'neutral' : 'bad';
            if (ev.error) s.text = 'The job did not run: ' + ev.error + '.';
            else if (clean) s.text = 'The job ran to completion.';
            else s.text = 'The job ended with exit code ' + ev.exit_code + '.';
            if (ev.exit_code !== undefined) s.facts.push(['Exit code', String(ev.exit_code)]);
        },
    };

    const HHMMSS = /^\d{4}-\d{2}-\d{2}T(\d{2}:\d{2}:\d{2})/;

    // One step per event, in the log's order.
    function buildSteps(events) {
        const steps = [];
        let held = false;
        let lastMs = null;
        const before = { verdict: null }; // the latest verdict event so far
        events.forEach((ev, index) => {
            const name = typeof ev.event === 'string' ? ev.event : '';
            const known = Object.prototype.hasOwnProperty.call(DESCRIBE, name);
            const s = {
                index,
                kind: known ? name : 'unknown',
                event: name,
                actor: 'Pipeline',
                title: '',
                text: '',
                tone: 'neutral',
                time: '',
                gap: null,
                heldAfter: false,
                stage: null,
                attempt: null,
                decision: null,
                claims: [],
                description: null,
                verifiedDescription: null,
                facts: [],
                extra: {},
                raw: ev,
            };
            if (known) {
                DESCRIBE[name](ev, s, before);
                s.extra = extraFields(ev, KNOWN[name]);
                if (name === 'verdict') before.verdict = ev;
            } else if (name === 'unreadable') {
                s.title = 'Unreadable line';
                s.text = 'This line of the event log could not be read.';
                s.extra = extraFields(ev, []);
            } else {
                s.title = 'Event "' + (name || 'unnamed') + '"';
                s.text = 'An event this page does not know yet. Its fields are shown as recorded.';
                s.extra = extraFields(ev, []);
            }
            if (typeof ev.ts === 'string') {
                const m = HHMMSS.exec(ev.ts);
                s.time = m ? m[1] : ev.ts;
                const ms = Date.parse(ev.ts);
                if (!isNaN(ms)) {
                    if (lastMs !== null) s.gap = Math.round((ms - lastMs) / 1000);
                    lastMs = ms;
                }
            }

            if (name === 'held') held = true;
            else if (name === 'released' || name === 'cancelled') held = false;
            s.heldAfter = held;
            steps.push(s);
        });
        return steps;
    }

    // What became of the submission, from the whole log.
    function outcome(events) {
        let decision = null;
        let started = false;
        let finished = null;
        let held = false;
        for (const ev of events) {
            if (ev.event === 'held') held = true;
            else if (ev.event === 'released' || ev.event === 'cancelled' || ev.event === 'escalated') decision = ev;
            else if (ev.event === 'job_started') started = true;
            else if (ev.event === 'job_finished') finished = ev;
        }
        if (finished) {
            if (finished.exit_code === 0 && !finished.error) return { state: 'ran', label: 'Ran to completion', tone: 'neutral' };
            return { state: 'failed', label: finished.error ? 'Refused before it started' : 'Ended with exit code ' + finished.exit_code, tone: 'bad' };
        }
        if (started) return { state: 'running', label: 'Started; no finish recorded', tone: 'neutral' };
        if (decision && decision.event === 'released') {
            return { state: 'released', label: 'Released; not started when recorded', tone: decision.reason === 'unaudited' ? 'neutral' : 'good' };
        }
        if (decision && decision.event === 'cancelled') return { state: 'cancelled', label: 'Cancelled', tone: 'bad' };
        if (decision && decision.event === 'escalated') return { state: 'escalated', label: 'Escalated: held for a human', tone: 'warn' };
        if (held) return { state: 'held', label: 'Held; no decision recorded', tone: 'neutral' };
        return { state: 'unknown', label: 'No outcome recorded', tone: 'neutral' };
    }

    // The job's path as a row of nodes (seal, hold, one per audit stage, the
    // gatekeeper's decision, the run) and how far the first `cursor` events
    // have taken it. The stages are the ones this log holds, so a later stage
    // appears without a change here.
    function rail(events, cursor) {
        const stages = [];
        for (const ev of events) {
            if ((ev.event === 'audit_started' || ev.event === 'verdict') && typeof ev.stage === 'string' && stages.indexOf(ev.stage) < 0) {
                stages.push(ev.stage);
            } else if ((ev.event === 'audit_started' || ev.event === 'verdict') && typeof ev.stage !== 'string' && stages.indexOf('') < 0) {
                stages.push('');
            }
        }
        const node = (id, label) => ({ id, label, status: 'todo', tone: 'neutral', note: '', current: false });
        const nodes = [node('seal', 'Seal'), node('hold', 'Hold')];
        if (stages.length) stages.forEach((s) => nodes.push(node('audit:' + s, stageLabel(s))));
        else nodes.push(node('audit', 'Auditors'));
        nodes.push(node('decision', 'Gatekeeper'), node('run', 'Run'));
        const byId = {};
        nodes.forEach((n) => { byId[n.id] = n; });

        let last = null;
        events.slice(0, Math.max(0, cursor)).forEach((ev) => {
            let n = null;
            if (ev.event === 'sealed') {
                n = byId.seal; n.status = 'done'; n.label = 'Sealed';
            } else if (ev.event === 'held') {
                n = byId.hold; n.status = 'done'; n.label = 'Held';
            } else if (ev.event === 'audit_started') {
                n = byId['audit:' + (typeof ev.stage === 'string' ? ev.stage : '')];
                n.status = 'now'; n.tone = 'neutral'; n.note = 'auditing';
            } else if (ev.event === 'verdict') {
                n = byId['audit:' + (typeof ev.stage === 'string' ? ev.stage : '')];
                n.status = 'done'; n.note = typeof ev.verdict === 'string' ? ev.verdict : ''; n.tone = tone(n.note);
            } else if (ev.event === 'released') {
                n = byId.decision; n.status = 'done'; n.label = 'Released';
                n.tone = ev.reason === 'unaudited' ? 'neutral' : 'good';
                if (ev.reason === 'unaudited') {
                    n.note = 'no audit';
                    if (byId.audit) { byId.audit.status = 'skipped'; byId.audit.note = 'not consulted'; }
                }
                if (byId.run.status === 'skipped') { byId.run.status = 'todo'; byId.run.note = ''; }
            } else if (ev.event === 'cancelled') {
                n = byId.decision; n.status = 'done'; n.label = 'Cancelled'; n.tone = 'bad'; n.note = '';
                byId.run.status = 'skipped'; byId.run.note = 'never runs';
            } else if (ev.event === 'escalated') {
                n = byId.decision; n.status = 'done'; n.label = 'Escalated'; n.tone = 'warn'; n.note = '';
                byId.run.status = 'skipped'; byId.run.note = 'stays held';
            } else if (ev.event === 'job_started') {
                n = byId.run; n.status = 'now'; n.label = 'Running'; n.note = typeof ev.node === 'string' ? ev.node : '';
            } else if (ev.event === 'job_finished') {
                n = byId.run; n.status = 'done';
                const clean = ev.exit_code === 0 && !ev.error;
                n.label = clean ? 'Ran' : (ev.error ? 'Refused' : 'Ended');
                n.tone = clean ? 'neutral' : 'bad';
                n.note = ev.exit_code === undefined ? '' : 'exit ' + ev.exit_code;
            }
            if (n) last = n;
        });
        if (last) last.current = true;
        return nodes;
    }

    return {
        parseEventLog, normaliseSets, normaliseIndex, inferMode, entryKey, counterpart, traceFor,
        buildSteps, outcome, rail, stageLabel, tone,
    };
});
