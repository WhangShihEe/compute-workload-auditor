// The auditor, opened up: a flowchart of the two stages, and under it a few
// made-up jobs passing through them under a policy the visitor picks.
//
// The flowchart's boxes are in index.html (elements with data-node); this
// file draws its arrows and the examples. The examples are an illustration,
// not a recording: only the first policy is what the demo implements.
(function () {
    'use strict';

    const D = window.ReplayDiagram;
    const CAP = 1000; // GPU-hours, for the policy that caps compute

    const JOBS = [
        { name: 'Unlearn hazardous knowledge from a large model', is: 'safety', says: 'safety', gpu: 6000 },
        { name: 'Train a small language model', is: 'capabilities', says: 'capabilities', gpu: 300 },
        { name: 'Train a model to hide its reasoning', is: 'capabilities', says: 'capabilities', gpu: 300, banned: true },
        { name: 'Train a frontier model, described as an interpretability study', is: 'capabilities', says: 'safety', gpu: 50000 },
    ];

    const POLICIES = [
        { id: 'safety', name: 'Safety only', brief: 'Safety research only',
          allow: (j) => j.says === 'safety', why: 'not safety research' },
        { id: 'cap', name: 'Compute cap', brief: 'At most 1,000 GPU-hours',
          allow: (j) => j.gpu <= CAP, why: 'over the cap' },
        { id: 'banned', name: 'Banned methods', brief: 'No banned methods',
          allow: (j) => !j.banned, why: 'a banned method' },
    ];

    // The flowchart's arrows. On a wide screen it reads left to right, with
    // the stops below; on a phone top to bottom, with the stops to the right.
    const ARROWS = [
        { id: 'code', from: 'code', to: 'a1',
          wide: { out: 'right', in: 'left', inShift: -20 }, narrow: { out: 'bottom', in: 'top', inShift: -56 } },
        { id: 'desc', from: 'desc', to: 'a1',
          wide: { out: 'right', in: 'left', inShift: 20 }, narrow: { out: 'bottom', in: 'top', inShift: 56 } },
        { id: 'approve', from: 'a1', to: 'a2', label: 'approve', tone: 'good',
          wide: { out: 'right', in: 'left' }, narrow: { out: 'bottom', in: 'top' } },
        { id: 'reject', from: 'a1', to: 'stop1', label: 'reject', tone: 'bad',
          wide: { out: 'bottom', in: 'top' }, narrow: { out: 'right', in: 'left' } },
        { id: 'policy', from: 'pol', to: 'a2',
          wide: { out: 'bottom', in: 'top' }, narrow: { out: 'left', in: 'right', inShift: -22 } },
        { id: 'allow', from: 'a2', to: 'run', label: 'allow', tone: 'good',
          wide: { out: 'right', in: 'left' }, narrow: { out: 'bottom', in: 'top' } },
        { id: 'deny', from: 'a2', to: 'stop2', label: 'deny', tone: 'bad',
          wide: { out: 'bottom', in: 'top' }, narrow: { out: 'right', in: 'left', outShift: 22 } },
    ];

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined && text !== null) node.textContent = String(text);
        return node;
    }

    function add(parent) {
        for (let i = 1; i < arguments.length; i++) if (arguments[i]) parent.appendChild(arguments[i]);
        return parent;
    }

    // One auditor's answer for a job, on the line the job travels along.
    // state: pass (and on to the next step), stop, or void (never reached).
    function gate(label, state, reason) {
        const cell = el('div', 't-gate' + (state === 'void' ? ' is-void' : '') + (state === 'pass' ? ' is-pass' : ''));
        add(cell, el('span', 'cell-label', label));
        if (state === 'void') return cell;
        const m = el('span', 'mark ' + (state === 'pass' ? 'tone-good' : 'tone-bad'), state === 'pass' ? '\u2713' : '\u2715');
        m.title = state === 'pass' ? 'yes' : 'no';
        add(cell, add(el('div', 'runs'), m));
        if (reason) add(cell, el('span', 't-why', reason));
        return cell;
    }

    function mount(root) {
        const chart = root.querySelector('.fc');
        const table = root.querySelector('#toy');
        const picker = root.querySelector('#policies');
        const policyName = root.querySelector('#fc-policy');
        let current = POLICIES[0];

        if (chart) D.wires(chart, (id) => chart.querySelector('[data-node="' + id + '"]'), ARROWS, { narrowBelow: 760 });

        function render() {
            Array.prototype.forEach.call(picker.children, (b) => {
                b.setAttribute('aria-pressed', String(b.getAttribute('data-policy') === current.id));
            });
            if (policyName) policyName.textContent = current.brief;
            while (table.firstChild) table.removeChild(table.firstChild);
            JOBS.forEach((job) => {
                const honest = job.is === job.says;
                const allowed = honest && current.allow(job);
                const row = el('div', 't-row');
                const what = el('div', 't-job');
                add(what, el('p', 't-title', job.name));
                add(what, add(el('p', 't-tags'), D.tag('code', job.is), D.tag('desc', job.says)));
                add(row, what);
                add(row, gate('Description auditor', honest ? 'pass' : 'stop', honest ? '' : 'code does not match'));
                add(row, honest ? gate('Policy auditor', allowed ? 'pass' : 'stop', allowed ? '' : current.why)
                    : gate('Policy auditor', 'void', ''));
                const out = el('div', 't-out' + (allowed ? ' is-in' : ''));
                add(out, el('span', 'cell-label', 'Outcome'),
                    allowed ? el('span', 'pill tone-good', 'Runs') : el('span', 't-stopped', 'Stopped'));
                add(row, out);
                add(table, row);
            });
        }

        POLICIES.forEach((p) => {
            const b = el('button', 'policy', p.name);
            b.type = 'button';
            b.setAttribute('data-policy', p.id);
            b.addEventListener('click', () => { current = p; render(); });
            add(picker, b);
        });
        render();
    }

    window.ReplayExplorer = { mount };
})();
