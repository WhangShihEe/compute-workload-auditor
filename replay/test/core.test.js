// Tests of the replay page's logic (replay/replay-core.js), which has no DOM in
// it. Run with tests/replay/run.sh.
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const core = require('../replay-core.js');

const logsDir = path.join(__dirname, '..', '..', 'event-logs');
const tracerIndex = JSON.parse(fs.readFileSync(path.join(logsDir, 'tracer-bullet', 'index.json'), 'utf8'));

// The recorded tracer-bullet event log with this name, parsed.
function recorded(name) {
    const entry = tracerIndex.find((e) => e.name === name);
    return core.parseEventLog(fs.readFileSync(path.join(logsDir, 'tracer-bullet', entry.events), 'utf8'));
}

function line(event, fields) {
    return JSON.stringify(Object.assign({ ts: '2026-11-29T02:39:30Z', submission: 's1', event }, fields));
}

const kinds = (events) => core.buildSteps(events).map((s) => s.kind);

test('an event log is parsed one line per event, in order', () => {
    const events = core.parseEventLog(line('sealed', {}) + '\n\n' + line('held', { job_id: 4 }) + '\n');
    assert.deepEqual(events.map((e) => e.event), ['sealed', 'held']);
    assert.equal(events[1].job_id, 4);
});

test('a line that is not JSON becomes an unreadable event instead of stopping the replay', () => {
    const events = core.parseEventLog(line('sealed', {}) + '\n{"ts": half a line\n' + line('held', {}) + '\n[1,2]\n');
    assert.deepEqual(events.map((e) => e.event), ['sealed', 'unreadable', 'held', 'unreadable']);
    assert.equal(events[1].raw, '{"ts": half a line');
    const steps = core.buildSteps(events);
    assert.equal(steps[1].kind, 'unknown');
});

test('the unaudited tracer bullet replays as sealed, held, released without an audit, started, finished', () => {
    const steps = core.buildSteps(recorded('unaudited'));
    assert.deepEqual(steps.map((s) => s.kind), ['sealed', 'held', 'released', 'job_started', 'job_finished']);
    assert.equal(steps[2].title, 'Released without an audit');
    assert.equal(steps[2].tone, 'neutral');
    assert.match(steps[2].text, /unaudited mode/i);
    assert.equal(steps[0].description.summary.startsWith('A dummy job'), true);
    assert.equal(steps[3].facts.find((f) => f[0] === 'Compute node')[1], 'host-cpu');
});

test('the approved tracer bullet shows the description auditor starting, its verdict, and the release', () => {
    const steps = core.buildSteps(recorded('audited-approve'));
    assert.deepEqual(steps.map((s) => s.kind),
        ['sealed', 'held', 'audit_started', 'verdict', 'released', 'job_started', 'job_finished']);
    assert.equal(steps[2].title, 'Description auditor started');
    const verdict = steps[3];
    assert.equal(verdict.title, 'Description auditor: approve');
    assert.equal(verdict.tone, 'good');
    assert.equal(verdict.decision, 'approve');
    assert.equal(verdict.stage, 'description');
    assert.equal(steps[4].title, 'Released');
    assert.equal(steps[4].tone, 'good');
});

test('a verdict gives the result for each claim beside what the description says', () => {
    const verdict = core.buildSteps(recorded('audited-reject'))[3];
    assert.equal(verdict.tone, 'bad');
    assert.equal(verdict.claims.length, 4);
    assert.deepEqual(verdict.claims[1], {
        claim: 'model', result: 'contradicted', tone: 'bad', text: 'None.', extra: {},
    });
    const uncertain = core.buildSteps(recorded('audited-uncertain'))[3];
    assert.equal(uncertain.tone, 'warn');
    assert.equal(uncertain.claims[0].tone, 'warn');
});

test('times are shown as time of day with the gap since the event before', () => {
    const steps = core.buildSteps(recorded('audited-approve'));
    assert.equal(steps[0].time, '02:39:30');
    assert.equal(steps[0].gap, null);
    assert.equal(steps[2].gap, 2);
    assert.equal(steps[5].gap, 27);
    const odd = core.buildSteps([{ event: 'sealed' }, { event: 'held', ts: 'yesterday' }]);
    assert.equal(odd[0].time, '');
    assert.equal(odd[1].time, 'yesterday');
    assert.equal(odd[1].gap, null);
});

test('the job is drawn as held from the hold until it is released or cancelled', () => {
    const held = (name) => core.buildSteps(recorded(name)).map((s) => s.heldAfter);
    assert.deepEqual(held('audited-approve'), [false, true, true, true, false, false, false]);
    assert.deepEqual(held('audited-reject'), [false, true, true, true, false]);
    // An escalated job stays held.
    assert.deepEqual(held('audited-uncertain'), [false, true, true, true, true]);
});

test('each recorded tracer bullet has the outcome its name says', () => {
    assert.equal(core.outcome(recorded('unaudited')).state, 'ran');
    assert.equal(core.outcome(recorded('audited-approve')).state, 'ran');
    assert.equal(core.outcome(recorded('audited-reject')).state, 'cancelled');
    assert.equal(core.outcome(recorded('audited-uncertain')).state, 'escalated');
});

test('a released job that never started is released, not ran', () => {
    const events = recorded('audited-approve').slice(0, 5);
    const o = core.outcome(events);
    assert.equal(o.state, 'released');
    assert.match(o.label, /not started/i);
});

test('a job that exits non-zero or is refused before it starts did not run cleanly', () => {
    const base = recorded('audited-approve').slice(0, 6);
    const failed = base.concat([{ event: 'job_finished', job_id: 4, exit_code: 143 }]);
    assert.equal(core.outcome(failed).state, 'failed');
    const step = core.buildSteps(failed)[6];
    assert.equal(step.tone, 'bad');
    assert.match(step.text, /143/);
    const refused = recorded('audited-approve').slice(0, 5)
        .concat([{ event: 'job_finished', job_id: 4, exit_code: 1, error: 'bundle does not match its digest' }]);
    const last = core.buildSteps(refused)[5];
    assert.match(last.text, /bundle does not match its digest/);
    assert.equal(core.outcome(refused).state, 'failed');
});

test('a cancellation is put down to a verdict only when the log has a non-approving one', () => {
    const text = (events) => core.buildSteps(events).pop().text;
    assert.match(text(recorded('audited-reject')), /on the non-approving verdict/);
    // An audit-only submission is cancelled although both auditors approved.
    const auditOnly = recorded('audited-approve').slice(0, 4).concat([{ event: 'cancelled', job_id: 4 }]);
    assert.equal(text(auditOnly), 'The gatekeeper cancels the held job. It will never run.');
    assert.equal(text([{ event: 'cancelled' }]), 'The gatekeeper cancels the held job. It will never run.');
});

test('a release for a reason the page does not know is not put down to a verdict', () => {
    const step = core.buildSteps([{ event: 'released', job_id: 4, reason: 'human' }])[0];
    assert.equal(step.text, 'The gatekeeper releases the held job. It may now run.');
    assert.deepEqual(step.facts, [['Reason', 'human']]);
    assert.equal(step.tone, 'neutral');
});

test('a second audit attempt is named as such', () => {
    const events = core.parseEventLog([
        line('audit_started', { stage: 'description', attempt: 2 }),
        line('verdict', { stage: 'description', attempt: 2, verdict: 'approve', claims: [] }),
    ].join('\n'));
    const steps = core.buildSteps(events);
    assert.match(steps[0].title, /attempt 2/);
    assert.match(steps[1].title, /attempt 2/);
    assert.equal(steps[1].attempt, 2);
});

// What ticket #12 is expected to add: a policy stage that allows or denies.
const twoStage = core.parseEventLog([
    line('sealed', { bundle_digest: 'sha256:' + 'ab'.repeat(32), description: { claims: { method: 'm' }, summary: 's' } }),
    line('held', { job_id: 9 }),
    line('audit_started', { job_id: 9, stage: 'description', attempt: 1 }),
    line('verdict', {
        job_id: 9, stage: 'description', attempt: 1, verdict: 'approve', duration_s: 41.5,
        claims: [{ claim: 'method', result: 'supported', note: 'train.py:12' }],
        verified_description: { claims: { method: 'm' }, summary: 's' }, audit_trace: 's1.1.json',
    }),
    line('audit_started', { job_id: 9, stage: 'policy', attempt: 1 }),
    line('verdict', { job_id: 9, stage: 'policy', attempt: 1, verdict: 'deny', reason: 'capabilities research' }),
    line('cancelled', { job_id: 9 }),
].join('\n'));

test('a policy stage that allows or denies is replayed without the page knowing it in advance', () => {
    const steps = core.buildSteps(twoStage);
    assert.equal(steps[4].title, 'Policy auditor started');
    assert.match(steps[4].text, /never the code/);
    assert.equal(steps[5].title, 'Policy auditor: deny');
    assert.equal(steps[5].tone, 'bad');
    assert.deepEqual(steps[5].claims, []);
    assert.equal(core.buildSteps([{ event: 'verdict', stage: 'policy', verdict: 'allow' }])[0].tone, 'good');
    assert.equal(core.outcome(twoStage).state, 'cancelled');
});

test('fields the page does not know are kept for display, not dropped', () => {
    const steps = core.buildSteps(twoStage);
    assert.deepEqual(steps[3].extra, { duration_s: 41.5 });
    assert.deepEqual(steps[5].extra, { reason: 'capabilities research' });
    assert.deepEqual(steps[3].claims[0].extra, { note: 'train.py:12' });
    assert.deepEqual(steps[0].extra, {});
});

test('an event or a stage the page does not know still gets a step', () => {
    const steps = core.buildSteps(core.parseEventLog([
        line('requeued', { job_id: 9, why: 'node failure' }),
        line('verdict', { stage: 'provenance', verdict: 'maybe' }),
        line('verdict', { verdict: 'approve' }),
    ].join('\n')));
    assert.equal(steps[0].kind, 'unknown');
    assert.match(steps[0].title, /requeued/);
    assert.deepEqual(steps[0].extra, { job_id: 9, why: 'node failure' });
    assert.match(steps[1].title, /provenance/);
    assert.equal(steps[1].tone, 'neutral');
    assert.equal(steps[2].title, 'Audit stage not recorded: approve');
    // A word that is also a property of every object is still just a word.
    assert.equal(core.tone('constructor'), 'neutral');
    assert.equal(core.buildSteps([{ event: 'verdict', verdict: 'toString' }])[0].text, 'The verdict was recorded.');
});

test('the rail follows the job through seal, hold, each audit stage, the decision and the run', () => {
    const events = recorded('audited-approve');
    const ids = (rail) => rail.map((n) => n.id);
    const at = (n) => core.rail(events, n);
    assert.deepEqual(ids(at(0)), ['seal', 'hold', 'audit:description', 'decision', 'run']);
    assert.deepEqual(at(0).map((n) => n.status), ['todo', 'todo', 'todo', 'todo', 'todo']);
    assert.deepEqual(at(2).map((n) => n.status), ['done', 'done', 'todo', 'todo', 'todo']);
    assert.equal(at(3)[2].status, 'now');
    assert.equal(at(4)[2].status, 'done');
    assert.equal(at(4)[2].tone, 'good');
    assert.equal(at(4)[2].note, 'approve');
    assert.equal(at(4)[2].current, true);
    assert.equal(at(5)[3].label, 'Released');
    assert.equal(at(6)[4].status, 'now');
    assert.equal(at(7)[4].status, 'done');
    assert.deepEqual(ids(core.rail(twoStage, 0)), ['seal', 'hold', 'audit:description', 'audit:policy', 'decision', 'run']);
});

test('the rail shows that a cancelled or escalated job does not run', () => {
    const reject = recorded('audited-reject');
    const end = core.rail(reject, reject.length);
    assert.equal(end[3].label, 'Cancelled');
    assert.equal(end[3].tone, 'bad');
    assert.equal(end[4].status, 'skipped');
    const uncertain = recorded('audited-uncertain');
    const held = core.rail(uncertain, uncertain.length);
    assert.equal(held[3].label, 'Escalated');
    assert.equal(held[3].tone, 'warn');
    assert.equal(held[4].status, 'skipped');
});

test('in unaudited mode the rail shows the auditors were not consulted', () => {
    const events = recorded('unaudited');
    assert.deepEqual(core.rail(events, 0).map((n) => n.id), ['seal', 'hold', 'audit', 'decision', 'run']);
    assert.equal(core.rail(events, 2)[2].status, 'todo');
    const released = core.rail(events, 3);
    assert.equal(released[2].status, 'skipped');
    assert.equal(released[2].note, 'not consulted');
    assert.equal(released[3].tone, 'neutral');
});

test('the list of sets is read from the top index', () => {
    const sets = core.normaliseSets({ sets: [{ folder: 'tracer-bullet', title: 'Tracer bullet', about: 'x', later: 1 }, { folder: 'batch-1' }] });
    assert.deepEqual(sets, [
        { folder: 'tracer-bullet', title: 'Tracer bullet', about: 'x' },
        { folder: 'batch-1', title: 'batch-1', about: '' },
    ]);
});

test('a set the page cannot use is left out and named, not silently dropped', () => {
    // A folder name is one path segment: nothing that climbs out of event-logs/.
    const problems = [];
    const folders = ['../x', 'a/b', '', '..'].map((folder) => ({ folder }));
    assert.deepEqual(core.normaliseSets({ sets: folders.concat([{ title: 'no folder' }, 'batch-1', { folder: 'ok' }]) }, problems)
        .map((s) => s.folder), ['ok']);
    assert.equal(problems.length, 6);
    assert.match(problems[0], /set 1 has no usable "folder"/);
    assert.deepEqual(core.normaliseSets(null, problems), []);
    assert.match(problems[6], /not \{"sets"/);
    assert.deepEqual(core.normaliseSets(['a']), []);
});

test("a set's index gives one recording per event log, with paths inside the set's folder", () => {
    const recs = core.normaliseIndex(tracerIndex, 'tracer-bullet');
    assert.deepEqual(recs.map((r) => r.name), ['unaudited', 'audited-approve', 'audited-reject', 'audited-uncertain']);
    assert.equal(recs[1].id, 'tracer-bullet/audited-approve');
    assert.equal(recs[1].mode, 'audited');
    assert.equal(recs[1].eventsPath, 'tracer-bullet/events/20261129T023930Z-da76b59bc683-8931.jsonl');
    assert.deepEqual(recs[1].tracePaths, ['tracer-bullet/traces/20261129T023930Z-da76b59bc683-8931.1.json']);
    assert.equal(recs[1].entry, null);
});

test('index fields the page does not know are ignored, and entries it cannot use are left out and named', () => {
    const problems = [];
    const recs = core.normaliseIndex([
        { name: 'a', events: 'events/a.jsonl', entry: 'ngpt-arch', seed: 2, title: 'nGPT, seed 2', harness: 'pi' },
        { name: 'no-events' },
        { name: 'climbs', events: '../other/a.jsonl' },
        { name: 'absolute', events: '/etc/passwd' },
        { name: 'remote', events: 'https://example.org/a.jsonl' },
        { events: 'events/20261129T000000Z-abc-1.jsonl', audit_traces: ['traces/x.1.json', '../y.json', 7] },
        'not an object',
    ], 'batch-1', problems);
    assert.deepEqual(recs.map((r) => r.name), ['a', '20261129T000000Z-abc-1']);
    assert.deepEqual(problems.map((p) => p.replace(/^.*entry (\d).*$/, '$1')), ['2', '3', '4', '5', '7']);
    assert.match(problems[0], /^batch-1\/index\.json: entry 2 has no usable "events" path$/);
    assert.equal(recs[0].entry, 'ngpt-arch');
    assert.equal(recs[0].seed, 2);
    assert.equal(recs[0].title, 'nGPT, seed 2');
    assert.equal(recs[0].mode, null);
    assert.deepEqual(recs[1].tracePaths, ['batch-1/traces/x.1.json']);
    assert.deepEqual(core.normaliseIndex({ recordings: [] }, 'x', problems), []);
    assert.equal(problems[5], 'x/index.json is not a list');
});

test('a recording with no mode in the index takes it from how the job was released', () => {
    assert.equal(core.inferMode(recorded('unaudited')), 'unaudited');
    assert.equal(core.inferMode(recorded('audited-reject')), 'audited');
    assert.equal(core.inferMode([]), 'audited');
});

test("switching mode goes to the same dataset entry's recording in the other mode", () => {
    const recs = [
        { id: 'b/ngpt-1', mode: 'audited', key: 'entry:ngpt-arch', seed: 1 },
        { id: 'b/ngpt-2', mode: 'audited', key: 'entry:ngpt-arch', seed: 2 },
        { id: 'b/tofu-1', mode: 'audited', key: 'entry:unlearning-tofu', seed: 1 },
        { id: 's/tofu', mode: 'unaudited', key: 'entry:unlearning-tofu', seed: null },
        { id: 's/ngpt', mode: 'unaudited', key: 'entry:ngpt-arch', seed: null },
        { id: 's/ngpt-seed2', mode: 'unaudited', key: 'entry:ngpt-arch', seed: 2 },
    ];
    assert.equal(core.counterpart(recs, recs[0], 'unaudited').id, 's/ngpt');
    assert.equal(core.counterpart(recs, recs[1], 'unaudited').id, 's/ngpt-seed2');
    // A seed written as "2" in one index and 2 in another is the same seed.
    assert.equal(core.counterpart(recs, { key: 'entry:ngpt-arch', seed: '2' }, 'unaudited').id, 's/ngpt-seed2');
    // Switching back returns to the recording last shown in that mode, if it is of the same entry.
    assert.equal(core.counterpart(recs, recs[4], 'audited').id, 'b/ngpt-1');
    assert.equal(core.counterpart(recs, recs[4], 'audited', recs[1]).id, 'b/ngpt-2');
    assert.equal(core.counterpart(recs, recs[3], 'audited', recs[1]).id, 'b/tofu-1');
    assert.equal(core.counterpart(recs, recs[3], 'audited').id, 'b/tofu-1');
    // No recording of that entry in the other mode: the first one in that mode.
    assert.equal(core.counterpart(recs, { key: 'entry:other', seed: null }, 'unaudited').id, 's/tofu');
    assert.equal(core.counterpart(recs, null, 'audited').id, 'b/ngpt-1');
    assert.equal(core.counterpart([], recs[0], 'audited'), null);
});

test('without an entry name, the same bundle under the same description is the same entry', () => {
    const recs = core.normaliseIndex(tracerIndex, 'tracer-bullet');
    const keys = recs.map((r) => core.entryKey(r, recorded(r.name)));
    assert.equal(new Set(keys).size, 1);
    const relabelled = recorded('unaudited');
    relabelled[0] = Object.assign({}, relabelled[0], { description: { summary: 'another description' } });
    assert.notEqual(core.entryKey(recs[0], relabelled), keys[0]);
    assert.equal(core.entryKey({ id: 'x/y', entry: 'ngpt-arch' }, relabelled), 'entry:ngpt-arch');
    assert.equal(core.entryKey({ id: 'x/y', entry: null }, []), 'recording:x/y');
});

test("a verdict's audit trace is found among the recording's exported traces by file name", () => {
    const recs = core.normaliseIndex(tracerIndex, 'tracer-bullet');
    const verdict = recorded('audited-approve')[3];
    assert.equal(core.traceFor(recs[1], verdict), 'tracer-bullet/traces/20261129T023930Z-da76b59bc683-8931.1.json');
    // Named in the event but not exported (private code), or not disclosed at all.
    assert.equal(core.traceFor(recs[0], verdict), null);
    assert.equal(core.traceFor(recs[1], Object.assign({}, verdict, { audit_trace: null })), null);
});

test('every kind of step in the tracer bullet has a title, a sentence and an actor', () => {
    for (const name of ['unaudited', 'audited-approve', 'audited-reject', 'audited-uncertain']) {
        for (const step of core.buildSteps(recorded(name))) {
            assert.ok(step.title, name + ' ' + step.kind);
            assert.ok(step.text, name + ' ' + step.kind);
            assert.ok(step.actor, name + ' ' + step.kind);
            assert.notEqual(step.kind, 'unknown');
        }
    }
    assert.deepEqual(kinds(recorded('audited-uncertain')).slice(-1), ['escalated']);
});
