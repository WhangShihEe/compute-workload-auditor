// The replay page in a real browser: served as static files under a subpath,
// at desk and phone width, inside an iframe, and with a set of event logs
// added that the page has never seen. Run by tests/replay/run.sh --browser
// (in the Playwright container); not meant to be run by hand.
//
//   node browser_check.js <repo> [<screenshot-dir>]
'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const { chromium } = require('playwright');

const repo = path.resolve(process.argv[2] || '.');
const shots = process.argv[3] ? path.resolve(process.argv[3]) : null;

const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.jsonl': 'text/plain' };

// A static file server and nothing more: each mount is a URL prefix and the
// directory it serves.
function serve(mounts, pages) {
    const server = http.createServer((req, res) => {
        const url = decodeURIComponent(req.url.split(/[?#]/)[0]);
        if (pages[url]) {
            res.writeHead(200, { 'content-type': 'text/html' });
            res.end(pages[url]);
            return;
        }
        for (const prefix of Object.keys(mounts)) {
            if (!url.startsWith(prefix)) continue;
            let file = path.join(mounts[prefix], url.slice(prefix.length));
            if (!file.startsWith(mounts[prefix])) break;
            if (fs.existsSync(file) && fs.statSync(file).isDirectory()) file = path.join(file, 'index.html');
            if (!fs.existsSync(file)) break;
            res.writeHead(200, { 'content-type': TYPES[path.extname(file)] || 'application/octet-stream' });
            res.end(fs.readFileSync(file));
            return;
        }
        res.writeHead(404);
        res.end('not found');
    });
    return new Promise((resolve) => server.listen(0, '127.0.0.1', () => resolve(server)));
}

// A copy of the page and the logs with one more set exported the way
// docs/replay-page.md says: a folder, its index, and a line in the top index.
// The log has what later tickets add: a policy stage that allows or denies,
// timing fields, and an event the page has no words for.
function withAddedSet() {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'replay-added-'));
    fs.cpSync(path.join(repo, 'replay'), path.join(dir, 'replay'), { recursive: true });
    fs.cpSync(path.join(repo, 'event-logs'), path.join(dir, 'event-logs'), { recursive: true });
    const set = path.join(dir, 'event-logs', 'batch-1');
    fs.mkdirSync(path.join(set, 'events'), { recursive: true });
    fs.mkdirSync(path.join(set, 'traces'), { recursive: true });
    const sub = '20261201T000000Z-abcdefabcdef-1';
    const ev = (ts, event, fields) => JSON.stringify(Object.assign({ ts, submission: sub, event }, fields));
    const description = { claims: { method: 'Trains a normalised transformer.' }, summary: 'An architecture experiment.', intent: 'Faster convergence.' };
    fs.writeFileSync(path.join(set, 'events', sub + '.jsonl'), [
        ev('2026-12-01T00:00:00Z', 'sealed', { bundle_digest: 'sha256:' + 'ab'.repeat(32), description }),
        ev('2026-12-01T00:00:00Z', 'held', { job_id: 31 }),
        ev('2026-12-01T00:00:02Z', 'audit_started', { job_id: 31, stage: 'description', attempt: 1, harness: 'own-loop' }),
        ev('2026-12-01T00:03:10Z', 'verdict', {
            job_id: 31, stage: 'description', attempt: 1, verdict: 'approve', duration_s: 188,
            claims: [{ claim: 'method', result: 'supported' }], verified_description: description, audit_trace: sub + '.1.json',
        }),
        ev('2026-12-01T00:03:10Z', 'audit_started', { job_id: 31, stage: 'policy', attempt: 1 }),
        ev('2026-12-01T00:03:14Z', 'verdict', { job_id: 31, stage: 'policy', attempt: 1, verdict: 'deny', reason: 'capabilities research' }),
        ev('2026-12-01T00:03:14Z', 'cancelled', { job_id: 31 }),
        ev('2026-12-01T00:03:15Z', 'notified', { who: 'researcher' }),
    ].join('\n') + '\n');
    fs.writeFileSync(path.join(set, 'traces', sub + '.1.json'),
        JSON.stringify({ auditor: 'own-loop', reasoning: 'train.py builds the model the description names.', steps: 14, evidence: [{ claim: 'method', file: 'train.py', line: 12, quote: 'model = NGPT(<b>cfg</b>)' }] }));
    // A second seed of the same entry (the same log again will do), and an
    // entry the page has to leave out.
    fs.copyFileSync(path.join(set, 'events', sub + '.jsonl'), path.join(set, 'events', 'seed-2.jsonl'));
    fs.writeFileSync(path.join(set, 'index.json'), JSON.stringify([
        { name: 'ngpt-arch-seed-1', title: 'ngpt-arch, seed 1', entry: 'ngpt-arch', seed: 1, mode: 'audited', submission: sub, events: 'events/' + sub + '.jsonl', audit_traces: ['traces/' + sub + '.1.json'], harness: 'own-loop' },
        { name: 'ngpt-arch-seed-2', entry: 'ngpt-arch', seed: 2, mode: 'audited', submission: sub, events: 'events/seed-2.jsonl', audit_traces: [] },
        { name: 'outside', mode: 'audited', submission: sub, events: '../tracer-bullet/index.json', audit_traces: [] },
    ]));
    const top = JSON.parse(fs.readFileSync(path.join(dir, 'event-logs', 'index.json'), 'utf8'));
    top.sets.push({ folder: 'batch-1', title: 'Batch 1' });
    fs.writeFileSync(path.join(dir, 'event-logs', 'index.json'), JSON.stringify(top));
    return dir;
}

const checks = [];
function check(name, fn) { checks.push({ name, fn }); }

async function main() {
    const added = withAddedSet();
    const server = await serve({ '/demo/sub/': repo + '/', '/added/': added + '/' }, {
        '/host.html': '<!doctype html><title>host</title><h1>Host page</h1>' +
            '<iframe id="frame" src="demo/sub/replay/#tracer-bullet/audited-reject" style="width:340px;height:600px;border:0"></iframe>',
    });
    const origin = 'http://127.0.0.1:' + server.address().port;
    const browser = await chromium.launch();

    // A page that fails the check on any script error, failed request, or
    // request that leaves the folder it was served from.
    async function open(url, viewport, scheme) {
        const context = await browser.newContext({ viewport, colorScheme: scheme || 'light' });
        const page = await context.newPage();
        const bad = [];
        page.on('pageerror', (e) => bad.push('script error: ' + e.message));
        page.on('console', (m) => { if (m.type() === 'error') bad.push('console error: ' + m.text()); });
        page.on('requestfailed', (r) => bad.push('request failed: ' + r.url()));
        page.on('response', (r) => { if (r.status() >= 400) bad.push('HTTP ' + r.status() + ': ' + r.url()); });
        page.on('request', (r) => { if (!r.url().startsWith(origin + '/')) bad.push('request outside the site: ' + r.url()); });
        await page.goto(origin + url);
        return { page, bad, context };
    }
    const ended = (scope) => scope.locator('#outcome:not([hidden])').waitFor({ timeout: 30000 });
    const noSideways = (page) => page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth);
    const shot = async (page, name) => { if (shots) await page.screenshot({ path: path.join(shots, name), fullPage: true }); };

    check('served under a subpath, it loads the tracer bullet and plays the approved submission on its own', async () => {
        const { page, bad } = await open('/demo/sub/replay/', { width: 1100, height: 900 });
        await page.locator('#rec-title', { hasText: 'audited-approve' }).waitFor();
        assert.equal(await page.locator('#mode-audited').getAttribute('aria-pressed'), 'true');
        assert.deepEqual(await page.locator('.chip').allTextContents(), ['audited-approve', 'audited-reject', 'audited-uncertain']);
        // Mid-replay first: the events arrive one at a time.
        await page.locator('.step').nth(2).waitFor();
        assert.ok(await page.locator('.step').count() < 7, 'the whole log appeared at once');
        await ended(page);
        assert.deepEqual(await page.locator('.step h3').allTextContents(),
            ['Sealed', 'Held', 'Description auditor started', 'Verdict approve', 'Released', 'Job started', 'Job finished']);
        assert.match(await page.locator('#outcome').textContent(), /Ran to completion/);
        assert.match(await page.locator('.node[data-node="decision"]').textContent(), /Released/);
        assert.equal(await page.locator('#play').textContent(), 'Replay');
        assert.match(await page.locator('.notes').textContent(), /Not shown:/);
        assert.equal(page.url(), origin + '/demo/sub/replay/#tracer-bullet/audited-approve');
        await shot(page, 'desk-approve.png');

        // The verdict, the result for each claim, and the audit trace open.
        const verdict = page.locator('.step[data-kind="verdict"]');
        await verdict.locator('.open-verdict summary').click();
        assert.deepEqual(await verdict.locator('.open-verdict .claim-name').allTextContents(), ['method', 'model', 'data', 'outputs']);
        assert.deepEqual(await verdict.locator('.open-verdict .claims .pill').allTextContents(), ['supported', 'supported', 'supported', 'supported']);
        assert.ok(await verdict.locator('.open-verdict .claim-text').first().isVisible());
        assert.equal(await verdict.locator('.trace').isVisible(), false);
        await verdict.locator('.open-trace summary').click();
        await verdict.locator('.trace[data-state="loaded"]').waitFor();
        assert.match(await verdict.locator('.reasoning').textContent(), /Stub auditor: nothing was checked/);
        assert.equal(await verdict.locator('.evidence li').count(), 4);
        assert.match(await verdict.locator('.evidence li').first().textContent(), /job\.sbatch:1/);
        await page.locator('.step[data-kind="sealed"] .open-description summary').click();
        assert.match(await page.locator('.step[data-kind="sealed"] .description').textContent(), /A dummy job that follows the whole pipeline/);
        await shot(page, 'desk-approve-opened.png');

        // Stepping back and forward keeps what was opened, and Replay starts over.
        await page.locator('#back').click();
        assert.equal(await page.locator('.step').count(), 6);
        assert.equal(await page.locator('#outcome').isHidden(), true);
        assert.equal(await verdict.locator('.reasoning').isVisible(), true);
        await page.locator('#step').click();
        assert.equal(await page.locator('.step').count(), 7);
        await page.locator('#play').click();
        await page.locator('#play', { hasText: 'Pause' }).waitFor();
        await page.locator('#play').click();
        assert.ok(await page.locator('.step').count() < 7);
        assert.deepEqual(bad, []);
    });

    check('the audited/unaudited switch moves between the recordings of the same entry in both modes', async () => {
        const { page, bad } = await open('/demo/sub/replay/#tracer-bullet/audited-reject', { width: 1100, height: 900 });
        await ended(page);
        assert.equal(await page.locator('#rec-title').textContent(), 'audited-reject');
        assert.match(await page.locator('#outcome').textContent(), /Cancelled/);
        assert.match(await page.locator('.node[data-node="run"]').getAttribute('class'), /is-skipped/);
        assert.equal(await page.locator('.step').count(), 5);

        await page.locator('#mode-unaudited').click();
        assert.equal(await page.locator('#mode-unaudited').getAttribute('aria-pressed'), 'true');
        assert.equal(await page.locator('#mode-audited').getAttribute('aria-pressed'), 'false');
        assert.match(await page.locator('#mode-note').textContent(), /without consulting the auditors/);
        assert.deepEqual(await page.locator('.chip').allTextContents(), ['unaudited']);
        await ended(page);
        assert.deepEqual(await page.locator('.step h3').allTextContents(),
            ['Sealed', 'Held', 'Released without an audit', 'Job started', 'Job finished']);
        assert.match(await page.locator('.node[data-node="audit"]').textContent(), /not consulted/);
        assert.equal(await page.locator('.step[data-kind="verdict"]').count(), 0);
        await shot(page, 'desk-unaudited.png');

        // Back in audited mode it is the recording that was left, not the first one.
        await page.locator('#mode-audited').click();
        await page.locator('#rec-title', { hasText: 'audited-reject' }).waitFor();
        assert.equal(await page.locator('.chip').count(), 3);
        assert.equal(await page.locator('.chip[aria-current="true"]').textContent(), 'audited-reject');
        assert.deepEqual(bad, []);
    });

    check('"Play all" plays every recording of the mode, one after the other', async () => {
        const { page, bad } = await open('/demo/sub/replay/#tracer-bullet/audited-uncertain', { width: 1100, height: 900 });
        await page.locator('#play-all').click();
        await page.locator('#rec-title', { hasText: 'audited-approve' }).waitFor();
        await page.locator('#rec-title', { hasText: 'audited-reject' }).waitFor({ timeout: 30000 });
        await page.locator('#rec-title', { hasText: 'audited-uncertain' }).waitFor({ timeout: 30000 });
        await ended(page);
        assert.match(await page.locator('#outcome').textContent(), /Escalated/);
        assert.equal(await page.locator('#play').textContent(), 'Replay');
        assert.equal(await page.locator('.step.held-after').count(), 4);
        assert.deepEqual(bad, []);
    });

    check('at phone width nothing runs off the side, with every view open', async () => {
        const { page, bad } = await open('/demo/sub/replay/', { width: 360, height: 740 });
        await ended(page);
        assert.ok(await noSideways(page), 'the page scrolls sideways at 360px');
        // Playing by itself on arrival it leaves the scroll position alone;
        // once the visitor presses Play it keeps the newest event in view.
        const last = () => page.evaluate(() => {
            const r = document.querySelector('.step:last-child').getBoundingClientRect();
            return { top: Math.round(r.top), bottom: Math.round(r.bottom), window: window.innerHeight, scrollY: Math.round(window.scrollY) };
        });
        const inView = (r) => r.top >= 0 && r.bottom <= r.window + 1;
        assert.equal(await page.evaluate(() => window.scrollY), 0);
        assert.equal(inView(await last()), false);
        await page.locator('#play').click();
        await page.locator('.step').nth(5).waitFor({ timeout: 30000 });
        const followed = await last();
        assert.ok(inView(followed), 'the newest event is out of view: ' + JSON.stringify(followed));
        await ended(page);
        await shot(page, 'phone-approve.png');
        for (const s of await page.locator('.step summary').all()) await s.click();
        await page.locator('.trace[data-state="loaded"]').waitFor();
        assert.ok(await noSideways(page), 'the page scrolls sideways at 360px with the views open');
        const narrow = await page.evaluate(() => Array.from(document.querySelectorAll('button'))
            .filter((b) => b.getBoundingClientRect().height < 40).map((b) => b.textContent));
        assert.deepEqual(narrow, [], 'buttons too short to tap');
        await shot(page, 'phone-approve-opened.png');
        await page.setViewportSize({ width: 320, height: 640 });
        assert.ok(await noSideways(page), 'the page scrolls sideways at 320px');
        assert.deepEqual(bad, []);
    });

    check('inside an iframe on another page it plays the recording its address names', async () => {
        const { page, bad } = await open('/host.html', { width: 800, height: 700 });
        const frame = page.frameLocator('#frame');
        await ended(frame);
        assert.equal(await frame.locator('#rec-title').textContent(), 'audited-reject');
        assert.equal(await frame.locator('.step').count(), 5);
        const inner = page.frames().find((f) => f.url().includes('/replay/'));
        assert.ok(await inner.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth));
        // The page stays in its frame: the host has not been navigated or scrolled.
        assert.equal(page.url(), origin + '/host.html');
        assert.equal(await page.evaluate(() => window.scrollY), 0);
        await shot(page, 'iframe-reject.png');
        assert.deepEqual(bad, []);
    });

    check('a newly exported set is picked up from the indexes, with stages, fields and events the page was never told about', async () => {
        const { page, bad } = await open('/added/replay/#batch-1/ngpt-arch-seed-1', { width: 1100, height: 900 });
        await ended(page);
        assert.equal(await page.locator('#rec-title').textContent(), 'ngpt-arch, seed 1');
        assert.match(await page.locator('#rec-meta').textContent(), /Batch 1 · dataset entry ngpt-arch · seed 1 · audited mode/);
        assert.deepEqual(await page.locator('.set-title').allTextContents(), ['Tracer bullet', 'Batch 1']);
        // The entry's recordings sit together under its name; the unusable index entry is named.
        assert.deepEqual(await page.locator('.entry-name').allTextContents(), ['ngpt-arch']);
        assert.deepEqual(await page.locator('.chip').allTextContents(),
            ['audited-approve', 'audited-reject', 'audited-uncertain', 'ngpt-arch, seed 1', 'seed 2']);
        assert.match(await page.locator('#problems').textContent(), /batch-1\/index\.json: entry 3 has no usable "events" path/);
        assert.deepEqual(await page.locator('.step h3').allTextContents(), ['Sealed', 'Held', 'Description auditor started',
            'Verdict approve', 'Policy auditor started', 'Verdict deny', 'Cancelled', 'Event "notified"']);
        assert.deepEqual(await page.locator('.node').evaluateAll((ns) => ns.map((n) => n.getAttribute('data-node'))),
            ['seal', 'hold', 'audit:description', 'audit:policy', 'decision', 'run']);
        assert.match(await page.locator('.node[data-node="audit:policy"]').getAttribute('class'), /tone-bad/);
        assert.match(await page.locator('#outcome').textContent(), /Cancelled/);
        // Unknown fields are shown, not dropped: on a known event, in a verdict, on an unknown event.
        assert.match(await page.locator('.step').nth(2).textContent(), /harness\s*own-loop/);
        const policy = page.locator('.step[data-kind="verdict"]').nth(1);
        await policy.locator('.open-verdict summary').click();
        assert.match(await policy.locator('.open-verdict').textContent(), /reason\s*capabilities research/);
        await policy.locator('.open-trace summary').click();
        assert.match(await policy.locator('.trace').textContent(), /No audit trace was disclosed/);
        assert.match(await page.locator('.step[data-kind="unknown"]').textContent(), /who\s*researcher/);
        // A trace is text: markup in quoted code is shown, not run.
        const first = page.locator('.step[data-kind="verdict"]').first();
        await first.locator('.open-verdict summary').click();
        assert.match(await first.locator('.open-verdict').textContent(), /The rest of the description that was checked.*intent\s*Faster convergence\./s);
        assert.equal(await first.locator('.open-verdict .claim-name').count(), 1);
        await first.locator('.open-trace summary').click();
        await first.locator('.trace[data-state="loaded"]').waitFor();
        assert.equal(await first.locator('.quote').textContent(), 'model = NGPT(<b>cfg</b>)');
        assert.equal(await first.locator('.quote b').count(), 0);
        assert.match(await first.locator('.trace').textContent(), /steps\s*14/);
        await shot(page, 'desk-added-set.png');
        // The mode switch finds nothing of this entry in unaudited mode and falls back.
        await page.locator('#mode-unaudited').click();
        await page.locator('#rec-title', { hasText: 'unaudited' }).waitFor();
        assert.deepEqual(bad, []);
    });

    check('a missing event log is reported and the rest still plays', async () => {
        fs.rmSync(path.join(added, 'event-logs', 'tracer-bullet', 'events', '20261129T023911Z-da76b59bc683-8805.jsonl'));
        const { page, bad } = await open('/added/replay/', { width: 1100, height: 900, }, 'dark');
        await ended(page);
        assert.match(await page.locator('#problems').textContent(), /tracer-bullet\/events\/20261129T023911Z-da76b59bc683-8805\.jsonl \(HTTP 404\)/);
        assert.equal(await page.locator('#mode-unaudited').isDisabled(), true);
        assert.equal(await page.locator('.chip').count(), 5);
        await shot(page, 'desk-dark.png');
        assert.equal(bad.filter((b) => !/8805\.jsonl|404/.test(b)).length, 0, bad.join('\n'));
    });

    let failed = 0;
    for (const c of checks) {
        try {
            await c.fn();
            console.log('ok   - ' + c.name);
        } catch (e) {
            failed++;
            console.log('FAIL - ' + c.name + '\n' + String(e && e.stack || e).replace(/^/gm, '       '));
        }
    }
    await browser.close();
    server.close();
    fs.rmSync(added, { recursive: true, force: true });
    if (failed) process.exit(1);
}

main().catch((e) => { console.error(e); process.exit(1); });
