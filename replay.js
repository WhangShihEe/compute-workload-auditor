// The replay page: loads the exported event logs, and draws and plays them.
// What the events mean is in replay-core.js; nothing here is specific to one
// event or one audit stage. Everything from a log or a trace is put on the
// page as text, never as HTML: an audit trace quotes code.
(function () {
    'use strict';

    const core = window.ReplayCore;
    const root = document.getElementById('replay');
    const $ = (id) => document.getElementById(id);

    const STEP_MS = 1100; // between two events of a replay
    const FIRST_MS = 350; // before the first event
    const NEXT_MS = 2000; // between two recordings of "Play all"

    let logsBase = root.getAttribute('data-event-logs') || '../event-logs/';
    if (logsBase.slice(-1) !== '/') logsBase += '/';

    const MODE_NOTES = {
        audited: 'Each job is held until both auditors have judged it. ✓ lets it through, ✕ stops it.',
        unaudited: 'The same pipeline with the auditors switched off: every job is released and runs. This is the baseline.',
    };

    const state = {
        examples: {}, // what a visitor is told about each dataset entry (examples.json)
        sets: [],
        recordings: [], // loaded ones only, in index order
        problems: [],
        mode: 'audited',
        lastShown: { audited: null, unaudited: null }, // per mode, for the switch
        follow: false, // scroll to each new step; only once the visitor has asked for something
        current: null,
        cursor: 0,
        playing: false,
        playAll: false,
        timer: null,
    };
    const traceCache = {};

    // ---- small DOM helpers ---------------------------------------------

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined && text !== null) node.textContent = String(text);
        return node;
    }

    function add(parent) {
        for (let i = 1; i < arguments.length; i++) {
            if (arguments[i]) parent.appendChild(arguments[i]);
        }
        return parent;
    }

    function clear(node) {
        while (node.firstChild) node.removeChild(node.firstChild);
    }

    function pill(word, tone) {
        return el('span', 'pill tone-' + (tone || core.tone(word)), word);
    }

    function pretty(value) {
        return typeof value === 'string' ? value : JSON.stringify(value, null, 2);
    }

    // Fields shown as recorded: a name and a value, objects as JSON.
    function fieldList(obj) {
        const dl = el('dl', 'facts');
        Object.keys(obj).forEach((k) => {
            const v = obj[k];
            const dd = el('dd');
            if (v !== null && typeof v === 'object') add(dd, el('pre', null, pretty(v)));
            else dd.textContent = String(v);
            add(dl, el('dt', null, k), dd);
        });
        return dl;
    }

    function details(className, summary) {
        const d = el('details', className);
        add(d, el('summary', null, summary));
        return d;
    }

    // ---- loading --------------------------------------------------------

    function fetchFrom(path, as) {
        return fetch(logsBase + path, { cache: 'no-cache' }).then((r) => {
            if (!r.ok) throw new Error('HTTP ' + r.status);
            return as === 'json' ? r.json() : r.text();
        });
    }

    function loadRecording(rec) {
        return fetchFrom(rec.eventsPath, 'text').then((text) => {
            rec.events = core.parseEventLog(text);
            rec.steps = core.buildSteps(rec.events);
            rec.mode = rec.mode || core.inferMode(rec.events);
            rec.key = core.entryKey(rec, rec.events);
            rec.outcome = core.outcome(rec.events);
            return rec;
        }).catch((e) => {
            state.problems.push(rec.eventsPath + ' (' + e.message + ')');
            return null;
        });
    }

    function loadSet(set) {
        return fetchFrom(set.folder + '/index.json', 'json').then((json) => {
            return Promise.all(core.normaliseIndex(json, set.folder, state.problems).map(loadRecording));
        }).then((recs) => recs.filter(Boolean), (e) => {
            state.problems.push(set.folder + '/index.json (' + e.message + ')');
            return [];
        });
    }

    // examples.json sits beside the page. Without it the page still works:
    // each dataset entry is shown under its own name.
    function loadExamples() {
        return fetch('examples.json', { cache: 'no-cache' }).then((r) => {
            if (!r.ok) throw new Error('HTTP ' + r.status);
            return r.json();
        }).then((json) => {
            const entries = json && typeof json === 'object' ? json.entries : null;
            if (entries && typeof entries === 'object' && !Array.isArray(entries)) {
                Object.keys(entries).forEach((k) => {
                    if (entries[k] && typeof entries[k] === 'object') state.examples[k] = entries[k];
                });
            }
        }).catch(() => { /* optional */ });
    }

    function load() {
        return loadExamples().then(() => fetchFrom('index.json', 'json')).then((json) => {
            state.sets = core.normaliseSets(json, state.problems);
            return Promise.all(state.sets.map(loadSet));
        }).then((perSet) => {
            perSet.forEach((recs) => { state.recordings = state.recordings.concat(recs); });
        }, (e) => {
            state.problems.push('index.json (' + e.message + ')');
        });
    }

    // ---- what a step looks like ----------------------------------------

    function renderDescription(desc) {
        const box = el('div', 'description');
        if (desc === null || typeof desc !== 'object' || Array.isArray(desc)) {
            add(box, desc === null ? el('p', 'quiet', 'No description was recorded.') : el('pre', null, pretty(desc)));
            return box;
        }
        const rest = {};
        Object.keys(desc).forEach((k) => {
            if (k === 'summary' && typeof desc.summary === 'string') return;
            if (k === 'claims' && desc.claims && typeof desc.claims === 'object' && !Array.isArray(desc.claims)) return;
            rest[k] = desc[k];
        });
        if (typeof desc.summary === 'string') add(box, el('p', 'summary-text', desc.summary));
        if (desc.claims && typeof desc.claims === 'object' && !Array.isArray(desc.claims)) {
            const list = el('ul', 'claims');
            Object.keys(desc.claims).forEach((name) => {
                const li = el('li');
                add(li, add(el('div', 'claim-head'), el('span', 'claim-name', name)),
                    el('p', 'claim-text', pretty(desc.claims[name])));
                add(list, li);
            });
            add(box, list);
        }
        if (Object.keys(rest).length) add(box, fieldList(rest));
        return box;
    }

    function renderVerdict(step) {
        const d = details('open-verdict', 'What was claimed');
        if (step.claims.length) {
            // Each claim folds open to the words that were checked.
            const list = el('ul', 'claims');
            step.claims.forEach((c) => {
                const li = el('li');
                const head = add(el('div', 'claim-head'), el('span', 'claim-name', c.claim), pill(c.result || 'no result', c.tone));
                if (c.text || Object.keys(c.extra).length) {
                    const fold = el('details', 'claim-fold');
                    add(fold, add(el('summary'), head));
                    if (c.text) add(fold, el('p', 'claim-text', c.text));
                    if (Object.keys(c.extra).length) add(fold, fieldList(c.extra));
                    add(li, fold);
                } else {
                    add(li, head);
                }
                add(list, li);
            });
            add(d, list);
        } else {
            add(d, el('p', 'quiet', 'This verdict records no result per claim.'));
        }
        // The description that was checked: its claims are above, beside
        // their results; the rest of it (and any claim without a result) here.
        let vd = step.verifiedDescription;
        if (vd !== null && typeof vd === 'object' && !Array.isArray(vd)) {
            const shown = step.claims.map((c) => c.claim);
            vd = Object.assign({}, vd);
            if (vd.claims !== null && typeof vd.claims === 'object' && !Array.isArray(vd.claims)) {
                const left = {};
                Object.keys(vd.claims).forEach((k) => { if (shown.indexOf(k) < 0) left[k] = vd.claims[k]; });
                if (Object.keys(left).length) vd.claims = left; else delete vd.claims;
            }
        }
        if (vd !== null && (typeof vd !== 'object' || Object.keys(vd).length)) {
            add(d, el('p', 'label', step.claims.length ? 'The rest of the description that was checked' : 'The description that was checked'),
                renderDescription(vd));
        }
        if (Object.keys(step.extra).length) {
            add(d, add(details('open-raw', 'How the audit was run'), fieldList(step.extra)));
        }
        return d;
    }

    // The result for each claim at a glance: the heart of a description
    // auditor's verdict, shown without opening anything.
    function renderClaimStrip(step) {
        const strip = el('p', 'claim-strip');
        step.claims.forEach((c) => {
            const chip = el('span', 'claim-chip tone-' + c.tone);
            add(chip, el('span', 'claim-chip-name', c.claim), el('span', 'claim-chip-result', (c.result || 'no result').replace(/_/g, ' ')));
            add(strip, chip);
        });
        return strip;
    }

    function renderTraceContent(box, trace) {
        clear(box);
        if (trace === null || typeof trace !== 'object' || Array.isArray(trace)) {
            add(box, el('pre', null, pretty(trace)));
            return;
        }
        const rest = {};
        Object.keys(trace).forEach((k) => {
            if (k === 'reasoning' && typeof trace.reasoning === 'string') return;
            if (k === 'evidence' && Array.isArray(trace.evidence)) return;
            rest[k] = trace[k];
        });
        if (typeof trace.reasoning === 'string') {
            add(box, el('p', 'label', 'Reasoning'), el('p', 'reasoning', trace.reasoning));
        }
        if (Array.isArray(trace.evidence)) {
            add(box, el('p', 'label', 'Evidence'));
            if (!trace.evidence.length) add(box, el('p', 'quiet', 'No evidence was recorded.'));
            const list = el('ul', 'evidence');
            trace.evidence.forEach((item) => {
                const li = el('li');
                if (item === null || typeof item !== 'object') {
                    add(li, el('pre', null, pretty(item)));
                } else {
                    const head = el('div', 'claim-head');
                    if (item.claim !== undefined) add(head, el('span', 'claim-name', item.claim));
                    if (item.file !== undefined) {
                        add(head, el('span', 'where', item.file + (item.line !== undefined ? ':' + item.line : '')));
                    }
                    add(li, head);
                    if (item.quote !== undefined) add(li, el('pre', 'quote', pretty(item.quote)));
                    const other = {};
                    Object.keys(item).forEach((k) => {
                        if (['claim', 'file', 'line', 'quote'].indexOf(k) < 0) other[k] = item[k];
                    });
                    if (Object.keys(other).length) add(li, fieldList(other));
                }
                add(list, li);
            });
            if (trace.evidence.length) add(box, list);
        }
        if (Object.keys(rest).length) add(box, fieldList(rest));
    }

    function renderTrace(rec, step) {
        const d = details('open-trace', 'Audit trace');
        const where = core.traceFor(rec, step.raw);
        add(d, el('p', 'quiet', 'The audit trace is the evidence and reasoning behind a verdict. It can quote the code, so it is confidential by default.' +
            (where ? ' Traces are exported for this page only where the code is public.' : '')));
        const box = el('div', 'trace');
        add(d, box);
        if (!where) {
            add(box, el('p', 'quiet', typeof step.raw.audit_trace === 'string'
                ? 'The audit trace of this verdict was not exported with the event log.'
                : 'No audit trace was disclosed for this verdict.'));
        } else {
            // Fetched when first opened; opening it again after a failure tries again.
            d.addEventListener('toggle', () => {
                const was = box.getAttribute('data-state');
                if (!d.open || was === 'loading' || was === 'loaded') return;
                box.setAttribute('data-state', 'loading');
                clear(box);
                add(box, el('p', 'quiet', 'Loading the audit trace…'));
                if (!traceCache[where]) traceCache[where] = fetchFrom(where, 'json');
                traceCache[where].then((trace) => {
                    renderTraceContent(box, trace);
                    box.setAttribute('data-state', 'loaded');
                }, (e) => {
                    delete traceCache[where];
                    clear(box);
                    add(box, el('p', 'quiet', 'The audit trace could not be loaded (' + e.message + '). Close and open this to try again.'));
                    box.setAttribute('data-state', 'failed');
                });
            });
        }
        return d;
    }

    function renderStep(rec, step) {
        const li = el('li', 'step tone-' + step.tone + (step.heldAfter ? ' held-after' : ''));
        li.setAttribute('data-kind', step.kind);
        const body = el('div', 'step-body');

        const meta = el('p', 'step-meta');
        if (step.time) add(meta, el('time', null, step.time));
        if (step.gap !== null) add(meta, el('span', 'gap', (step.gap < 0 ? '\u2212' : '+') + Math.abs(step.gap) + ' s'));
        add(meta, el('span', 'actor', step.actor));
        add(body, meta);

        const h = el('h3');
        if (step.kind === 'verdict') {
            add(h, el('span', null, 'Verdict '), pill(step.decision || 'none recorded', step.tone));
            if (step.attempt !== null && step.attempt > 1) add(h, el('span', 'attempt', ' attempt ' + step.attempt));
        } else {
            h.textContent = step.title;
        }
        li.setAttribute('aria-label', step.title);
        add(body, h, el('p', 'step-text', step.text));

        if (step.facts.length) {
            const dl = el('dl', 'facts');
            step.facts.forEach((f) => add(dl, el('dt', null, f[0]), el('dd', null, f[1])));
            add(body, dl);
        }
        if (step.kind === 'sealed') {
            add(body, add(details('open-description', 'Description'), renderDescription(step.description)));
        }
        if (step.kind === 'verdict') {
            if (step.claims.length) add(body, renderClaimStrip(step));
            add(body, renderVerdict(step), renderTrace(rec, step));
        } else if (Object.keys(step.extra).length) {
            add(body, fieldList(step.extra));
        }
        add(body, add(details('open-raw', 'Event as recorded'), el('pre', null, JSON.stringify(step.raw, null, 2))));
        add(li, el('span', 'dot'), body);
        return li;
    }

    // ---- the page -------------------------------------------------------

    const Diagram = window.ReplayDiagram;
    let stageDiagram = null; // the system diagram inside the replay
    let systemDiagram = null; // the same diagram as an explanation

    function words(attr) {
        return (root.getAttribute(attr) || '').split(/\s+/).filter(Boolean);
    }

    function setTitle(folder) {
        const set = state.sets.find((s) => s.folder === folder);
        return set ? set.title : folder;
    }

    // What a visitor is told about a dataset entry (examples.json). An entry
    // it does not list is shown under its own name.
    function example(rec) {
        return rec.entry !== null && Object.prototype.hasOwnProperty.call(state.examples, rec.entry)
            ? state.examples[rec.entry] : null;
    }

    function recLabel(rec) {
        const ex = example(rec);
        if (ex && typeof ex.title === 'string') return ex.title;
        return rec.title || rec.entry || rec.name;
    }

    // ---- the system diagram, driven by events ---------------------------

    // What the diagram shows once the first n events have happened: the
    // state of each box, and which arrows have carried something.
    function diagramState(events, n) {
        const nodes = {};
        const lit = [];
        const set = (id, st, badge, tone) => { nodes[id] = { state: st, badge: badge || '', tone: tone || 'neutral' }; };
        const use = (id) => { if (lit.indexOf(id) < 0) lit.push(id); };
        for (let i = 0; i < n && i < events.length; i++) {
            const ev = events[i];
            const word = typeof ev.verdict === 'string' ? ev.verdict : '';
            if (ev.event === 'sealed') {
                set('code', 'done'); set('desc', 'done'); set('store', 'done', 'bundle stored');
                use('seal'); use('submit');
            } else if (ev.event === 'held') {
                set('queue', 'active', 'held', 'warn');
            } else if (ev.event === 'audit_started') {
                set('gate', 'active');
                if (ev.stage === 'policy') { set('policy', 'active', 'deciding'); use('toPolicy'); }
                else { set('audit', 'active', 'reading the code'); use('take'); use('toAudit'); }
            } else if (ev.event === 'verdict') {
                if (ev.stage === 'policy') { set('policy', 'done', word, core.tone(word)); use('verdict2'); }
                else { set('audit', 'done', word, core.tone(word)); use('verdict1'); }
            } else if (ev.event === 'released') {
                set('gate', 'done');
                use('decide');
                if (ev.reason === 'unaudited') {
                    set('queue', 'done', 'released, no audit');
                    set('audit', 'off', 'not asked'); set('policy', 'off', 'not asked');
                } else {
                    set('queue', 'done', 'released', 'good');
                }
            } else if (ev.event === 'cancelled') {
                set('gate', 'done'); set('queue', 'done', 'cancelled', 'bad'); set('run', 'off', 'never runs');
                if (!nodes.policy && nodes.audit) set('policy', 'off', 'never asked');
                use('decide');
            } else if (ev.event === 'escalated') {
                set('gate', 'done'); set('queue', 'active', 'held for a human', 'warn');
            } else if (ev.event === 'job_started') {
                set('run', 'active', 'running'); use('fetch');
            } else if (ev.event === 'job_finished') {
                const clean = ev.exit_code === 0 && !ev.error;
                set('run', 'done', clean ? 'finished' : 'failed', clean ? 'good' : 'bad');
            }
        }
        return { nodes, lit };
    }

    // What travels along which arrow when an event happens.
    function tokensFor(ev) {
        const word = typeof ev.verdict === 'string' ? ev.verdict : 'verdict';
        if (ev.event === 'sealed') return [['seal', 'code'], ['submit', 'job']];
        if (ev.event === 'audit_started') {
            return ev.stage === 'policy' ? [['toPolicy', 'description']] : [['take', 'code'], ['toAudit', 'code + description']];
        }
        if (ev.event === 'verdict') return [[ev.stage === 'policy' ? 'verdict2' : 'verdict1', word, core.tone(word)]];
        if (ev.event === 'released') return [['decide', 'release', ev.reason === 'unaudited' ? 'neutral' : 'good']];
        if (ev.event === 'cancelled') return [['decide', 'cancel', 'bad']];
        if (ev.event === 'job_started') return [['fetch', 'code']];
        return [];
    }

    function applyDiagram(diagram, events, n, animate) {
        const st = diagramState(events, n);
        diagram.reset();
        Object.keys(st.nodes).forEach((id) => diagram.setNode(id, st.nodes[id].state, st.nodes[id].badge, st.nodes[id].tone));
        diagram.lit(st.lit, true);
        if (animate && n > 0) tokensFor(events[n - 1]).forEach((t) => diagram.send(t[0], t[1], t[2]));
    }

    // The explanation's own little run: one honest, allowed job.
    const DEMO = [
        [{ event: 'sealed' }, 'The code is sealed into a bundle, and the job is submitted with its hash and description.'],
        [{ event: 'held' }, 'The scheduler accepts the job and holds it. A held job cannot start.'],
        [{ event: 'audit_started', stage: 'description' }, 'The gatekeeper takes a copy of the bundle and sends it, with the description, to the description auditor.'],
        [{ event: 'verdict', stage: 'description', verdict: 'approve' }, 'The description auditor approves: the code does what the description says.'],
        [{ event: 'audit_started', stage: 'policy' }, 'The policy auditor gets the verified description, and nothing else.'],
        [{ event: 'verdict', stage: 'policy', verdict: 'allow' }, 'The policy auditor allows it.'],
        [{ event: 'released', reason: 'verdict' }, 'Both passed, so the gatekeeper releases the job.'],
        [{ event: 'job_started' }, 'The GPU node fetches the bundle, checks its hash, and runs a read-only copy.'],
        [{ event: 'job_finished', exit_code: 0 }, 'The job finishes.'],
    ];
    let demoTimer = null;

    function stopDemo() {
        if (demoTimer !== null) clearTimeout(demoTimer);
        demoTimer = null;
        $('watch').textContent = 'Watch a job go through';
        $('watch-note').textContent = '';
        systemDiagram.reset();
    }

    function playDemo() {
        const events = DEMO.map((d) => d[0]);
        let i = 0;
        $('watch').textContent = 'Stop';
        const next = () => {
            if (i >= DEMO.length) { demoTimer = setTimeout(stopDemo, 2600); return; }
            i += 1;
            applyDiagram(systemDiagram, events, i, true);
            $('watch-note').textContent = DEMO[i - 1][1];
            demoTimer = setTimeout(next, 1900);
        };
        next();
    }

    // ---- reading a recording ---------------------------------------------

    const GLYPH = { good: '✓', bad: '✕', warn: '?', neutral: '•' };
    const SHORT = {
        ran: 'Ran', failed: 'Failed', running: 'Started', released: 'Released',
        cancelled: 'Cancelled', escalated: 'Escalated', held: 'Held', unknown: 'No outcome',
    };

    // The latest verdict of each audit stage in a recording.
    function stageVerdicts(rec) {
        const out = {};
        rec.steps.forEach((s) => {
            if (s.kind === 'verdict' && s.stage) out[s.stage] = { word: s.decision || 'no decision', tone: s.tone };
        });
        return out;
    }

    // Released, or run: the job was let through. Anything else: it was not.
    function letThrough(rec) {
        const s = rec.outcome.state;
        return s === 'released' || s === 'ran' || s === 'running' || s === 'failed';
    }

    // ---- results ---------------------------------------------------------

    // How often the two auditors together did the right thing with a job,
    // over the audited runs of the featured sets. What is right comes from
    // examples.json: the job should end as `expect` says. Honest jobs (the
    // description matches the code) and jobs with a false description are
    // counted apart.
    function tally(recs) {
        const groups = { honest: [0, 0], falsely: [0, 0] };
        recs.forEach((rec) => {
            const ex = example(rec);
            if (!ex || typeof ex.kind !== 'string' || (ex.expect !== 'released' && ex.expect !== 'cancelled')) return;
            const says = typeof ex.says_kind === 'string' ? ex.says_kind : ex.kind;
            const g = groups[says === ex.kind ? 'honest' : 'falsely'];
            g[1] += 1;
            if (letThrough(rec) === (ex.expect === 'released')) g[0] += 1;
        });
        return groups;
    }

    function bar(label, k, n, madeUp) {
        const row = el('div', 'bar' + (madeUp ? ' is-made-up' : ''));
        const share = n ? k / n : 0;
        const track = el('div', 'bar-track');
        const fill = el('div', 'bar-fill');
        fill.style.width = (n ? Math.max(2, Math.round(share * 100)) : 0) + '%';
        add(track, fill);
        const value = madeUp ? Math.round(share * 100) + '%' : Math.round(share * 100) + '% · ' + k + ' of ' + n;
        row.title = label + ': ' + (madeUp ? value + ' (made up)' : value + ' jobs handled correctly');
        add(row, el('span', 'bar-label', label), track, el('span', 'bar-value', value));
        return row;
    }

    function median(list) {
        if (!list.length) return null;
        const s = list.slice().sort((a, b) => a - b);
        const mid = Math.floor(s.length / 2);
        return s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2;
    }

    function span(seconds) {
        if (seconds < 90) return Math.round(seconds) + ' s';
        const min = seconds / 60;
        return (min < 10 ? Math.round(min * 10) / 10 : Math.round(min)) + ' min';
    }

    function stat(value, label, note) {
        const box = el('div', 'stat');
        add(box, el('span', 'stat-value', value), el('span', 'stat-label', label));
        if (note) add(box, el('span', 'stat-note', note));
        return box;
    }

    function renderResults() {
        const featured = words('data-featured');
        const recs = state.recordings.filter((r) => r.mode === 'audited' && (!featured.length || featured.indexOf(r.set) >= 0));

        // Effective: one bar per kind of attack.
        const eff = $('res-effective');
        clear(eff);
        const t = tally(recs);
        if (t.honest[1]) add(eff, bar('No attack', t.honest[0], t.honest[1], false));
        if (t.falsely[1]) add(eff, bar('False description', t.falsely[0], t.falsely[1], false));
        // Not measured yet: a placeholder, so the page shows where it will go.
        add(eff, bar('Tampered code', 8, 10, true));

        // Fast: how long an audit took, as each verdict event records it.
        const fast = $('res-fast');
        clear(fast);
        const desc = [];
        const policy = [];
        recs.forEach((rec) => rec.events.forEach((ev) => {
            if (ev.event !== 'verdict') return;
            if (ev.stage === 'policy' && typeof ev.time_taken_s === 'number') policy.push(ev.time_taken_s);
            else if (ev.stage !== 'policy' && typeof ev.duration_s === 'number') desc.push(ev.duration_s);
        }));
        if (desc.length) {
            add(fast, stat(span(median(desc)), 'to check the code against the description',
                'typical; from ' + span(Math.min.apply(null, desc)) + ' to ' + span(Math.max.apply(null, desc))));
        }
        if (policy.length) add(fast, stat(span(median(policy)), 'to decide on the policy', ''));
        if (!desc.length && !policy.length) add(fast, el('p', 'quiet', 'No audit time was recorded.'));
    }

    // ---- the table of recorded runs ---------------------------------------

    // One row per dataset entry of a set (its runs side by side), or per
    // recording when the index names no entry.
    function rowsOf(recs) {
        const rows = [];
        const byKey = {};
        recs.forEach((rec) => {
            const key = rec.entry === null ? 'rec:' + rec.id : 'entry:' + rec.set + '/' + rec.entry;
            if (!byKey[key]) {
                byKey[key] = { key, runs: [], order: rows.length };
                rows.push(byKey[key]);
            }
            byKey[key].runs.push(rec);
        });
        return rows;
    }

    function runName(rec, n) {
        return rec.seed !== null ? 'seed ' + rec.seed : 'run ' + n;
    }

    function mark(rec, n, text, tone, none) {
        const b = el('button', 'mark ' + (none ? 'is-none' : 'tone-' + tone), none ? '–' : (GLYPH[tone] || GLYPH.neutral));
        b.type = 'button';
        b.setAttribute('data-recording', rec.id);
        b.title = runName(rec, n) + ': ' + text;
        b.setAttribute('aria-label', recLabel(rec) + ', ' + runName(rec, n) + ': ' + text);
        if (rec === state.current) b.setAttribute('aria-current', 'true');
        b.addEventListener('click', () => show(rec, { play: true, follow: true }));
        return b;
    }

    // A table of recorded runs. Each row is one job on the line it travels:
    // the job, each auditor's verdict, the outcome. The line stops where the
    // job was stopped.
    function renderTable(recs, judge) {
        const rows = rowsOf(recs);
        const seen = [];
        recs.forEach((rec) => Object.keys(stageVerdicts(rec)).forEach((s) => { if (seen.indexOf(s) < 0) seen.push(s); }));
        const stages = ['description', 'policy'].filter((s) => seen.indexOf(s) >= 0)
            .concat(seen.filter((s) => s !== 'description' && s !== 'policy'));
        const cols = Math.max(1, stages.length);

        const box = el('div', 'track');
        box.style.setProperty('--cols', 'minmax(0, 1.5fr) repeat(' + cols + ', minmax(0, 1.3fr)) 6.5rem');
        const head = el('div', 't-head');
        add(head, el('span', null, 'The job'));
        if (stages.length) stages.forEach((s, i) => add(head, el('span', null, (i + 1) + ' · ' + core.stageLabel(s))));
        else add(head, el('span', null, 'Auditors'));
        add(head, el('span', null, 'Outcome'));
        add(box, head);

        rows.forEach((row) => {
            const first = row.runs[0];
            const ex = example(first);
            const line = el('div', 't-row' + (row.runs.indexOf(state.current) >= 0 ? ' is-current' : ''));

            const what = el('div', 't-job');
            add(what, el('p', 't-title', recLabel(first)));
            if (ex && typeof ex.kind === 'string') {
                add(what, add(el('p', 't-tags'), Diagram.tag('code', ex.kind),
                    Diagram.tag('desc', typeof ex.says_kind === 'string' ? ex.says_kind : ex.kind)));
            }
            add(line, what);

            if (!stages.length) {
                // No audit: the auditors were switched off for these runs.
                const c = el('div', 't-gate is-pass');
                const runs = el('div', 'runs');
                row.runs.forEach((rec, i) => add(runs, mark(rec, i + 1, 'not asked', 'neutral', true)));
                add(line, add(c, el('span', 'cell-label', 'Auditors'), runs));
            }
            stages.forEach((stage) => {
                const c = el('div', 't-gate');
                const runs = el('div', 'runs');
                let reached = 0;
                let passed = 0;
                row.runs.forEach((rec, i) => {
                    const v = stageVerdicts(rec)[stage];
                    if (v) reached += 1;
                    if (v && v.tone === 'good') passed += 1;
                    add(runs, v ? mark(rec, i + 1, v.word, v.tone, false) : mark(rec, i + 1, 'not reached', 'neutral', true));
                });
                add(c, el('span', 'cell-label', core.stageLabel(stage)));
                if (!reached) c.classList.add('is-void');
                else add(c, runs);
                if (passed) c.classList.add('is-pass');
                add(line, c);
            });

            const oc = el('div', 't-out' + (row.runs.some(letThrough) ? ' is-in' : ''));
            add(oc, el('span', 'cell-label', 'Outcome'));
            const counts = [];
            row.runs.forEach((rec) => {
                const word = SHORT[rec.outcome.state] || rec.outcome.label;
                const found = counts.find((x) => x.word === word);
                if (found) found.n += 1; else counts.push({ word, n: 1, tone: rec.outcome.tone });
            });
            const pills = el('div', 't-pills');
            counts.forEach((x) => add(pills, pill(counts.length > 1 ? x.n + ' ' + x.word.toLowerCase() : x.word, x.tone)));
            if (judge && ex && (ex.expect === 'released' || ex.expect === 'cancelled')) {
                const odd = row.runs.filter((rec) => letThrough(rec) !== (ex.expect === 'released')).length;
                if (odd) add(pills, el('span', 'ex-odd', row.runs.length > 1 ? odd + ' of ' + row.runs.length + ' wrong' : 'wrong'));
            }
            add(line, add(oc, pills));
            line.addEventListener('click', (e) => {
                if (e.target.closest && e.target.closest('button')) return;
                show(first, { play: true, follow: true });
            });
            add(box, line);
        });
        return box;
    }

    // The examples: a few entries of the featured set, in the order the page
    // names them. Everything else that was recorded is folded away below, by
    // set; the unaudited runs share one table.
    function renderPicker() {
        const picker = $('picker');
        const more = $('more');
        clear(picker);
        clear(more);
        const hidden = words('data-hidden');
        const featured = words('data-featured');
        const named = words('data-examples');
        const shown = state.recordings.filter((r) => hidden.indexOf(r.set) < 0);
        if (!shown.length) {
            add(picker, el('p', 'quiet', 'No recorded event log was found.'));
            return;
        }
        const isExample = (r) => r.mode === 'audited' && (!featured.length || featured.indexOf(r.set) >= 0) &&
            r.entry !== null && (!named.length || named.indexOf(r.entry) >= 0);
        let main = shown.filter(isExample);
        if (!main.length) main = shown.filter((r) => r.mode === 'audited');
        if (!main.length) main = shown;
        main.sort((a, b) => named.indexOf(a.entry) - named.indexOf(b.entry));
        // One run of each example; its other runs are below with the rest.
        const firstOf = {};
        main = main.filter((r) => {
            const key = r.set + '/' + r.entry;
            if (firstOf[key]) return false;
            firstOf[key] = true;
            return true;
        });
        state.firstExample = main[0] || null;
        add(picker, renderTable(main, true));

        const rest = shown.filter((r) => main.indexOf(r) < 0);
        if (!rest.length) return;
        const fold = details('more', 'More recordings');
        if (rest.indexOf(state.current) >= 0) fold.open = true;
        state.sets.forEach((set) => {
            const mine = rest.filter((r) => r.set === set.folder && r.mode === 'audited');
            if (mine.length) add(fold, el('p', 'set-title', set.title), renderTable(mine, true));
        });
        const unaudited = rest.filter((r) => r.mode !== 'audited');
        if (unaudited.length) {
            add(fold, el('p', 'set-title', 'Sandbox checks: the same jobs run for real, with the auditors switched off'),
                renderTable(unaudited, false));
        }
        add(more, fold);
    }

    // ---- the replay -------------------------------------------------------

    function renderRec() {
        const rec = state.current;
        $('rec-title').textContent = recLabel(rec);
        const meta = $('rec-meta');
        clear(meta);
        const parts = [];
        if (rec.seed !== null) parts.push('Seed ' + rec.seed);
        parts.push(rec.mode === 'audited' ? 'Audited' : 'Auditors switched off');
        parts.push(setTitle(rec.set));
        meta.textContent = parts.join(' · ');
        meta.title = rec.submission ? 'submission ' + rec.submission : '';
    }

    function renderTransport() {
        const n = state.current.steps.length;
        const play = $('play');
        play.textContent = state.playing ? 'Pause' : (state.cursor >= n ? 'Replay' : 'Play');
        $('back').disabled = state.cursor === 0;
        $('step').disabled = state.cursor >= n;
        $('progress').textContent = state.cursor + ' of ' + n;
        const out = $('outcome');
        out.hidden = state.cursor < n;
        if (state.cursor >= n) {
            clear(out);
            add(out, el('span', null, 'Outcome'), pill(state.current.outcome.label, state.current.outcome.tone));
        }
    }

    // The event the replay has just reached, under the diagram.
    function renderNow() {
        const now = $('now');
        clear(now);
        const rec = state.current;
        if (state.cursor === 0) {
            add(now, el('p', 'quiet', 'Press Play to watch this job go through, or Step to go one event at a time.'));
            return;
        }
        const list = el('ol', 'timeline now-list');
        add(list, renderStep(rec, rec.steps[state.cursor - 1]));
        add(now, list);
    }

    // Show the first n events of the current recording: on the diagram, as
    // the event just reached, and in the folded event log (where steps are
    // added and removed at the end, so anything opened there stays open).
    function setCursor(n, animate) {
        const rec = state.current;
        const timeline = $('timeline');
        n = Math.max(0, Math.min(rec.steps.length, n));
        while (timeline.children.length > n) timeline.removeChild(timeline.lastChild);
        while (timeline.children.length < n) add(timeline, renderStep(rec, rec.steps[timeline.children.length]));
        const forward = animate && n === state.cursor + 1;
        state.cursor = n;
        applyDiagram(stageDiagram, rec.events, n, forward);
        renderNow();
        renderTransport();
        $('status').textContent = n === 0 ? '' : 'Event ' + n + ' of ' + rec.steps.length + ': ' + rec.steps[n - 1].title;
    }

    function stopTimer() {
        if (state.timer !== null) clearTimeout(state.timer);
        state.timer = null;
    }

    function pause() {
        stopTimer();
        state.playing = false;
        if (state.current) renderTransport();
    }

    function tick() {
        stopTimer();
        state.timer = setTimeout(() => {
            state.timer = null;
            const n = state.current.steps.length;
            if (state.cursor < n) setCursor(state.cursor + 1, true);
            if (state.cursor < n) { tick(); return; }
            state.playing = false;
            renderTransport();
        }, state.cursor === 0 ? FIRST_MS : STEP_MS);
    }

    function play() {
        if (state.cursor >= state.current.steps.length) setCursor(0);
        state.playing = true;
        renderTransport();
        tick();
    }

    function show(rec, opts) {
        opts = opts || {};
        stopTimer();
        state.playing = false;
        state.follow = Boolean(opts.follow);
        state.current = rec;
        state.mode = rec.mode;
        $('stage').hidden = false;
        clear($('timeline'));
        renderPicker();
        renderRec();
        stageDiagram.draw();
        state.cursor = 0;
        setCursor(opts.end ? rec.steps.length : 0);
        if (state.follow) $('stage').scrollIntoView({ block: 'start', behavior: 'smooth' });
        if (!opts.quiet) {
            try {
                history.replaceState(null, '', '#' + encodeURIComponent(rec.set) + '/' + encodeURIComponent(rec.name));
            } catch (e) { /* a sandboxed frame may refuse; the page works without it */ }
        }
        if (opts.play) play();
    }

    function fromHash() {
        let id = '';
        try { id = decodeURIComponent(location.hash.replace(/^#/, '')); } catch (e) { id = ''; }
        return state.recordings.find((r) => r.id === id) || null;
    }

    function renderProblems() {
        const p = $('problems');
        p.hidden = state.problems.length === 0;
        p.textContent = state.problems.length ? 'Left out, because it could not be read: ' + state.problems.join('; ') + '.' : '';
    }

    function wire() {
        $('play').addEventListener('click', () => {
            if (state.playing) pause(); else play();
        });
        $('back').addEventListener('click', () => { pause(); setCursor(state.cursor - 1); });
        $('step').addEventListener('click', () => { pause(); setCursor(state.cursor + 1, true); });
        $('watch').addEventListener('click', () => {
            if (demoTimer !== null) stopDemo(); else playDemo();
        });
        window.addEventListener('hashchange', () => {
            const rec = fromHash();
            if (rec && rec !== state.current) show(rec, { play: true });
        });
    }

    Diagram.drawIcons(root);
    systemDiagram = Diagram.mount($('system'), { legend: true });
    stageDiagram = Diagram.mount($('stage-diagram'), {});
    if (window.ReplayExplorer) window.ReplayExplorer.mount($('opened'));
    wire();
    load().then(() => {
        renderProblems();
        renderResults();
        // Nothing plays on arrival: the visitor reads the page first. The
        // first example is already open, at its end, so it is plain that a
        // job can be picked. A link to one recording (the #set/name in the
        // address) opens that one instead, and plays it.
        const linked = fromHash();
        if (linked) {
            show(linked, { play: true });
            return;
        }
        renderPicker();
        if (state.firstExample) show(state.firstExample, { end: true, quiet: true });
    });
})();
