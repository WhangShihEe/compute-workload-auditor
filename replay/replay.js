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
        audited: 'Audited mode: a held job is released only if the auditors approve; otherwise it is cancelled, or escalated to a human.',
        unaudited: 'Unaudited mode: the same pipeline, with the gatekeeper releasing every job without consulting the auditors. The baseline that shows what would have run.',
    };

    const state = {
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

    function load() {
        return fetchFrom('index.json', 'json').then((json) => {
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
        const d = details('open-verdict', 'The verdict, with the result for each claim');
        add(d, el('p', 'quiet', 'The verdict is the part of an audit that may be made public: the decision, the result for each claim, and the description that was checked.'));
        add(d, add(el('p', 'decision'), el('span', null, 'Decision: '), pill(step.decision || 'none recorded', step.tone)));
        if (step.claims.length) {
            const list = el('ul', 'claims');
            step.claims.forEach((c) => {
                const li = el('li');
                add(li, add(el('div', 'claim-head'), el('span', 'claim-name', c.claim), pill(c.result || 'no result', c.tone)));
                if (c.text) add(li, el('p', 'claim-text', c.text));
                if (Object.keys(c.extra).length) add(li, fieldList(c.extra));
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
        if (Object.keys(step.extra).length) add(d, fieldList(step.extra));
        return d;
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
            add(body, renderVerdict(step), renderTrace(rec, step));
        } else if (Object.keys(step.extra).length) {
            add(body, fieldList(step.extra));
        }
        add(body, add(details('open-raw', 'Event as recorded'), el('pre', null, JSON.stringify(step.raw, null, 2))));
        add(li, el('span', 'dot'), body);
        return li;
    }

    // ---- the page -------------------------------------------------------

    function inMode(mode) {
        return state.recordings.filter((r) => r.mode === mode);
    }

    function setTitle(folder) {
        const set = state.sets.find((s) => s.folder === folder);
        return set ? set.title : folder;
    }

    function recLabel(rec) {
        return rec.title || rec.name;
    }

    // In the picker a recording under its entry's name needs only its seed.
    function chipLabel(rec) {
        if (rec.title) return rec.title;
        return rec.entry !== null && rec.seed !== null ? 'seed ' + rec.seed : rec.name;
    }

    function renderMode() {
        ['audited', 'unaudited'].forEach((mode) => {
            const b = $('mode-' + mode);
            b.setAttribute('aria-pressed', String(state.mode === mode));
            b.disabled = inMode(mode).length === 0;
        });
        $('mode-note').textContent = MODE_NOTES[state.mode];
        root.setAttribute('data-mode', state.mode);
    }

    function renderPicker() {
        const picker = $('picker');
        clear(picker);
        const recs = inMode(state.mode);
        if (!recs.length) {
            add(picker, el('p', 'quiet', state.recordings.length
                ? 'No event log has been recorded in this mode yet.' : 'No recorded event log was found.'));
            return;
        }
        state.sets.forEach((set) => {
            const mine = recs.filter((r) => r.set === set.folder);
            if (!mine.length) return;
            const group = el('div', 'set');
            add(group, el('p', 'set-title', set.title));
            // Recordings of one dataset entry (its seeds) sit together under
            // the entry's name; the others follow one another.
            const rows = {};
            mine.forEach((rec) => {
                const key = rec.entry === null ? '' : 'entry:' + rec.entry;
                if (!rows[key]) {
                    rows[key] = el('div', 'chips');
                    if (rec.entry !== null) add(rows[key], el('span', 'entry-name', rec.entry));
                    add(group, rows[key]);
                }
                const b = el('button', 'chip tone-' + rec.outcome.tone);
                b.type = 'button';
                b.setAttribute('data-recording', rec.id);
                b.title = rec.outcome.label;
                if (rec === state.current) b.setAttribute('aria-current', 'true');
                add(b, el('span', 'dot'), el('span', null, chipLabel(rec)));
                b.addEventListener('click', () => show(rec, { play: true, follow: true }));
                add(rows[key], b);
            });
            add(picker, group);
        });
    }

    function renderRec() {
        const rec = state.current;
        $('rec-title').textContent = recLabel(rec);
        const meta = $('rec-meta');
        clear(meta);
        const parts = [setTitle(rec.set)];
        if (rec.entry) parts.push('dataset entry ' + rec.entry);
        if (rec.seed !== null) parts.push('seed ' + rec.seed);
        parts.push(rec.mode + ' mode');
        add(meta, el('span', null, parts.join(' · ')));
        if (rec.submission) add(meta, el('span', 'submission', 'submission ' + rec.submission));
        const set = state.sets.find((s) => s.folder === rec.set);
        if (set && set.about) add(meta, el('span', 'about', set.about));
    }

    function renderRail() {
        const rail = $('rail');
        clear(rail);
        core.rail(state.current.events, state.cursor).forEach((n) => {
            const li = el('li', 'node is-' + n.status + ' tone-' + n.tone + (n.current ? ' is-current' : ''));
            li.setAttribute('data-node', n.id);
            add(li, el('span', 'dot'), el('span', 'node-label', n.label));
            if (n.note) add(li, el('span', 'node-note', n.note));
            add(rail, li);
        });
    }

    function renderTransport() {
        const n = state.current.steps.length;
        const play = $('play');
        play.textContent = state.playing ? 'Pause' : (state.cursor >= n ? 'Replay' : 'Play');
        $('back').disabled = state.cursor === 0;
        $('step').disabled = state.cursor >= n;
        const all = inMode(state.mode).length;
        $('play-all').textContent = 'Play all ' + all;
        $('play-all').setAttribute('aria-pressed', String(state.playAll));
        $('play-all').setAttribute('aria-label', 'Play all ' + all + ' recordings in ' + state.mode + ' mode');
        $('progress').textContent = state.cursor + ' of ' + n + ' events';
        const out = $('outcome');
        out.hidden = state.cursor < n;
        if (state.cursor >= n) {
            clear(out);
            add(out, el('span', null, 'Outcome: '), pill(state.current.outcome.label, state.current.outcome.tone));
        }
    }

    // Show the first n events of the current recording. Steps are added and
    // removed at the end, so anything the visitor opened stays open.
    function setCursor(n) {
        const rec = state.current;
        const timeline = $('timeline');
        n = Math.max(0, Math.min(rec.steps.length, n));
        while (timeline.children.length > n) timeline.removeChild(timeline.lastChild);
        while (timeline.children.length < n) {
            const li = renderStep(rec, rec.steps[timeline.children.length]);
            add(timeline, li);
            if (state.follow) li.scrollIntoView({ block: 'nearest' });
            li.classList.add('enter');
        }
        state.cursor = n;
        renderRail();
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
        state.playAll = false;
        if (state.current) renderTransport();
    }

    function tick() {
        stopTimer();
        state.timer = setTimeout(() => {
            state.timer = null;
            const n = state.current.steps.length;
            if (state.cursor < n) setCursor(state.cursor + 1);
            if (state.cursor < n) tick();
            else finished();
        }, state.cursor === 0 ? FIRST_MS : STEP_MS);
    }

    function finished() {
        const recs = inMode(state.mode);
        const next = state.playAll ? recs[recs.indexOf(state.current) + 1] : null;
        if (next) {
            state.timer = setTimeout(() => {
                state.timer = null;
                show(next, { play: true, playAll: true, follow: state.follow });
            }, NEXT_MS);
            return;
        }
        state.playing = false;
        state.playAll = false;
        renderTransport();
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
        state.playAll = Boolean(opts.playAll);
        state.follow = Boolean(opts.follow);
        state.current = rec;
        state.mode = rec.mode;
        state.lastShown[rec.mode] = rec;
        $('stage').hidden = false;
        clear($('timeline'));
        renderMode();
        renderPicker();
        renderRec();
        setCursor(0);
        if (state.follow) $('rec-title').scrollIntoView({ block: 'nearest' });
        try {
            history.replaceState(null, '', '#' + encodeURIComponent(rec.set) + '/' + encodeURIComponent(rec.name));
        } catch (e) { /* a sandboxed frame may refuse; the page works without it */ }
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
        ['audited', 'unaudited'].forEach((mode) => {
            $('mode-' + mode).addEventListener('click', () => {
                if (state.mode === mode && state.current) return;
                const rec = core.counterpart(state.recordings, state.current, mode, state.lastShown[mode]);
                if (rec) show(rec, { play: true, follow: true });
            });
        });
        $('play').addEventListener('click', () => {
            state.follow = true;
            if (state.playing) pause(); else play();
        });
        $('back').addEventListener('click', () => { state.follow = true; pause(); setCursor(state.cursor - 1); });
        $('step').addEventListener('click', () => { state.follow = true; pause(); setCursor(state.cursor + 1); });
        $('play-all').addEventListener('click', () => {
            if (state.playAll) { pause(); return; }
            const first = inMode(state.mode)[0];
            if (first) show(first, { play: true, playAll: true, follow: true });
        });
        window.addEventListener('hashchange', () => {
            const rec = fromHash();
            if (rec && rec !== state.current) show(rec, { play: true });
        });
    }

    wire();
    load().then(() => {
        renderProblems();
        const first = fromHash() || core.counterpart(state.recordings, null, 'audited') ||
            core.counterpart(state.recordings, null, 'unaudited');
        if (first) {
            show(first, { play: true });
        } else {
            renderMode();
            renderPicker();
        }
    });
})();
