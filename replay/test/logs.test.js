// Every set of event logs exported for the replay page, checked against the
// export contract in docs/replay-page.md. Run with tests/replay/run.sh after
// exporting logs: a failure here is a log or an index the page could not show.
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const core = require('../replay-core.js');

const logsDir = path.join(__dirname, '..', '..', 'event-logs');
const readJSON = (p) => JSON.parse(fs.readFileSync(p, 'utf8'));

const topIndex = readJSON(path.join(logsDir, 'index.json'));
const topProblems = [];
const sets = core.normaliseSets(topIndex, topProblems);

test('event-logs/index.json lists every set folder, and only folders that exist', () => {
    assert.deepEqual(topProblems, []);
    const listed = sets.map((s) => s.folder).sort();
    assert.equal(new Set(listed).size, listed.length, 'a folder is listed twice');
    const onDisk = fs.readdirSync(logsDir, { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => d.name).sort();
    assert.deepEqual(listed, onDisk, 'the folders under event-logs/ and the sets in index.json differ');
});

test('the tracer bullet is exported in both modes', () => {
    const recs = core.normaliseIndex(readJSON(path.join(logsDir, 'tracer-bullet', 'index.json')), 'tracer-bullet');
    assert.deepEqual(recs.map((r) => r.mode).sort(), ['audited', 'audited', 'audited', 'unaudited']);
});

for (const set of sets) {
    const index = readJSON(path.join(logsDir, set.folder, 'index.json'));
    const problems = [];
    const recs = core.normaliseIndex(index, set.folder, problems);

    test(set.folder + ': every index entry is a recording the page can use', () => {
        assert.deepEqual(problems, []);
        const names = recs.map((r) => r.name);
        assert.equal(new Set(names).size, names.length, 'two entries share a name');
        index.forEach((item, i) => {
            assert.equal(typeof item.name, 'string', 'entry ' + i + ' has no name');
            assert.ok(item.mode === 'audited' || item.mode === 'unaudited', item.name + ': mode must be audited or unaudited');
            assert.equal(typeof item.submission, 'string', item.name + ' has no submission');
            assert.ok(Array.isArray(item.audit_traces), item.name + ': audit_traces must be a list');
            assert.equal(recs[i].tracePaths.length, item.audit_traces.length, item.name + ': an audit trace path is unusable');
            const files = recs[i].tracePaths.map((p) => path.basename(p));
            assert.equal(new Set(files).size, files.length, item.name + ': two audit traces share a file name');
        });
    });

    for (const rec of recs) {
        test(set.folder + '/' + rec.name + ': the event log and its audit traces are readable', () => {
            const events = core.parseEventLog(fs.readFileSync(path.join(logsDir, rec.eventsPath), 'utf8'));
            assert.ok(events.length > 0, 'the event log is empty');
            events.forEach((ev, i) => {
                assert.notEqual(ev.event, 'unreadable', 'line ' + (i + 1) + ' is not a JSON object');
                assert.equal(typeof ev.event, 'string', 'line ' + (i + 1) + ' has no event');
                assert.equal(typeof ev.ts, 'string', 'line ' + (i + 1) + ' has no ts');
                assert.equal(ev.submission, rec.submission, 'line ' + (i + 1) + ' is of another submission');
            });
            assert.equal(core.buildSteps(events).length, events.length);
            for (const p of rec.tracePaths) {
                assert.doesNotThrow(() => readJSON(path.join(logsDir, p)), p + ' is not JSON');
                const named = events.some((ev) => ev.event === 'verdict' && typeof ev.audit_trace === 'string' &&
                    path.basename(ev.audit_trace) === path.basename(p));
                assert.ok(named, p + ' is not named by any verdict event, so the page cannot show it');
            }
        });
    }
}
