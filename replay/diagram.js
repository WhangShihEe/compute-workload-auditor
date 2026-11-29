// Diagrams drawn from the page's own boxes.
//
// `wires` draws arrows between HTML elements: the boxes are laid out by CSS,
// so a diagram reflows on a phone, and the arrows are an SVG overlay routed
// from where the boxes ended up and redrawn whenever the diagram changes size.
//
// `mount` builds the system diagram with it: the machines, what runs on each,
// and what moves between them. One description of the system (ZONES, EDGES)
// is drawn twice on the page: as an explanation, with every arrow numbered,
// and inside the replay, where a recorded event log lights it up.
(function () {
    'use strict';

    const NS = 'http://www.w3.org/2000/svg';

    // Dot-matrix icons, 7 by 7.
    const ICONS = {
        seal: ['.#####.', '#.....#', '#.###.#', '#.#.#.#', '#.###.#', '#.....#', '.#####.'],
        hold: ['.......', '.##.##.', '.##.##.', '.##.##.', '.##.##.', '.##.##.', '.......'],
        audit: ['...#...', '..#.#..', '.#.#.#.', '#.#.#.#', '.#.#.#.', '..#.#..', '...#...'],
        decide: ['...#...', '...#...', '...#...', '...#...', '..#.#..', '.#...#.', '#.....#'],
        run: ['#......', '###....', '#####..', '#######', '#####..', '###....', '#......'],
        read: ['#######', '.......', '#####..', '.......', '#######', '.......', '###....'],
        policy: ['.......', '......#', '.....#.', '#...#..', '.#.#...', '..#....', '.......'],
        code: ['###....', '#######', '#.....#', '#.#.#.#', '#.....#', '#######', '.......'],
        rules: ['#.#####', '.......', '#.#####', '.......', '#.#####', '.......', '#.#####'],
        stop: ['#.....#', '.#...#.', '..#.#..', '...#...', '..#.#..', '.#...#.', '#.....#'],
    };

    function icon(name) {
        const rows = ICONS[name] || ICONS.audit;
        const svg = document.createElementNS(NS, 'svg');
        svg.setAttribute('viewBox', '0 0 42 42');
        svg.setAttribute('aria-hidden', 'true');
        rows.forEach((row, y) => {
            for (let x = 0; x < row.length; x++) {
                if (row[x] !== '#') continue;
                const r = document.createElementNS(NS, 'rect');
                r.setAttribute('x', x * 6 + 1);
                r.setAttribute('y', y * 6 + 1);
                r.setAttribute('width', 4);
                r.setAttribute('height', 4);
                r.setAttribute('fill', 'currentColor');
                svg.appendChild(r);
            }
        });
        return svg;
    }

    function drawIcons(root) {
        root.querySelectorAll('[data-icon]').forEach((span) => {
            if (!span.firstChild) span.appendChild(icon(span.getAttribute('data-icon')));
        });
    }

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined && text !== null) node.textContent = String(text);
        return node;
    }

    // A job is two things, and each has its own mark: the code (what the job
    // really is) and the description (what it says it is).
    function tag(which, value) {
        const v = String(value).toLowerCase() === 'safety' ? 'safety' : 'capabilities';
        const b = el('span', 'kind kind-' + v + (which === 'desc' ? ' is-claim' : ''));
        const ic = el('span', 'kind-icon');
        ic.appendChild(icon(which === 'desc' ? 'read' : 'code'));
        b.appendChild(ic);
        b.appendChild(el('span', null, v === 'safety' ? 'Safety' : 'Capabilities'));
        b.title = which === 'desc' ? 'What the description says the job is' : 'What the code really does';
        b.setAttribute('aria-label', (which === 'desc' ? 'The description says: ' : 'The code really is: ') + v);
        return b;
    }

    function svgEl(tagName, attrs) {
        const node = document.createElementNS(NS, tagName);
        Object.keys(attrs || {}).forEach((k) => node.setAttribute(k, attrs[k]));
        return node;
    }

    // Points to a path with gently rounded corners.
    function pathOf(points) {
        const R = 10;
        let d = 'M' + points[0][0] + ' ' + points[0][1];
        for (let i = 1; i < points.length; i++) {
            const p = points[i];
            const next = points[i + 1];
            if (!next) { d += ' L' + p[0] + ' ' + p[1]; break; }
            const prev = points[i - 1];
            const inLen = Math.hypot(p[0] - prev[0], p[1] - prev[1]);
            const outLen = Math.hypot(next[0] - p[0], next[1] - p[1]);
            const r = Math.min(R, inLen / 2, outLen / 2);
            if (r < 1) { d += ' L' + p[0] + ' ' + p[1]; continue; }
            const a = [p[0] - (p[0] - prev[0]) / inLen * r, p[1] - (p[1] - prev[1]) / inLen * r];
            const b = [p[0] + (next[0] - p[0]) / outLen * r, p[1] + (next[1] - p[1]) / outLen * r];
            d += ' L' + a[0] + ' ' + a[1] + ' Q' + p[0] + ' ' + p[1] + ' ' + b[0] + ' ' + b[1];
        }
        return d;
    }

    function sidePoint(R, side, shift) {
        if (side === 'right') return [R.right, R.cy + shift];
        if (side === 'left') return [R.left, R.cy + shift];
        if (side === 'top') return [R.cx + shift, R.top];
        return [R.cx + shift, R.bottom];
    }

    // An arrow told which sides to leave and enter by.
    function connect(S, T, spec) {
        const a = sidePoint(S, spec.out, spec.outShift || 0);
        const b = sidePoint(T, spec.in, spec.inShift || 0);
        const hOut = spec.out === 'left' || spec.out === 'right';
        const hIn = spec.in === 'left' || spec.in === 'right';
        if (hOut && hIn) {
            const mx = (a[0] + b[0]) / 2 + (spec.bend || 0);
            return [a, [mx, a[1]], [mx, b[1]], b];
        }
        if (!hOut && !hIn) {
            const my = (a[1] + b[1]) / 2 + (spec.bend || 0);
            return [a, [a[0], my], [b[0], my], b];
        }
        return hOut ? [a, [b[0], a[1]], b] : [a, [a[0], b[1]], b];
    }

    // An arrow that finds its own way: `pair` nudges two arrows that share an
    // end apart; `side` and `lane` say where it runs when boxes lie between
    // its ends in one column (a phone).
    function auto(S, T, e) {
        const shift = (e.pair || 0) * 9;
        // Side by side: out of one side, across, into the facing side. Of two
        // arrows sharing the gap, the one that ends lower turns first, so
        // they never cross.
        if (T.left >= S.right + 14 || T.right <= S.left - 14) {
            const right = T.left >= S.right + 14;
            const L = right ? S : T;
            const R = right ? T : S;
            const turn = Math.sign(R.cy - L.cy) * (e.pair || 0) * 8;
            const mx = (L.right + R.left) / 2 - turn;
            return right
                ? [[S.right, S.cy + shift], [mx, S.cy + shift], [mx, T.cy + shift], [T.left, T.cy + shift]]
                : [[S.left, S.cy + shift], [mx, S.cy + shift], [mx, T.cy + shift], [T.right, T.cy + shift]];
        }
        const down = T.top >= S.bottom;
        const gap = down ? T.top - S.bottom : S.top - T.bottom;
        if (gap < 96 || !e.side) {
            const x = (Math.max(S.left, T.left) + Math.min(S.right, T.right)) / 2 + shift * 1.6;
            return [[x, down ? S.bottom : S.top], [x, down ? T.top : T.bottom]];
        }
        const left = e.side === 'left';
        const lane = 12 + (e.lane || 0) * 9;
        const gx = left ? Math.min(S.left, T.left) - lane : Math.max(S.right, T.right) + lane;
        return [[left ? S.left : S.right, S.cy + shift], [gx, S.cy + shift], [gx, T.cy + shift], [left ? T.left : T.right, T.cy + shift]];
    }

    let serial = 0;

    // Arrows between the elements `nodeOf(id)` returns, over `container`.
    // Each edge: { id, from, to, n (a number badge), label, tone, quiet,
    // wide: {out, in, ...}, narrow: {out, in, ...}, pair, side, lane }.
    function wires(container, nodeOf, edgeSpecs, opts) {
        opts = opts || {};
        const uid = 'dg-arrow-' + (serial += 1);
        const edges = {};
        const svg = svgEl('svg', { class: 'dg-wires', 'aria-hidden': 'true' });
        const defs = svgEl('defs');
        const marker = svgEl('marker', { id: uid, viewBox: '0 0 10 10', refX: '8.5', refY: '5', markerWidth: '7', markerHeight: '7', orient: 'auto-start-reverse' });
        marker.appendChild(svgEl('path', { d: 'M0 0 L10 5 L0 10 z', fill: 'context-stroke' }));
        defs.appendChild(marker);
        svg.appendChild(defs);
        const lines = svgEl('g');
        const marks = svgEl('g');
        const tokens = svgEl('g');
        svg.appendChild(lines);
        svg.appendChild(marks);
        svg.appendChild(tokens);
        container.appendChild(svg);

        edgeSpecs.forEach((e) => {
            const path = svgEl('path', { class: 'dg-wire' + (e.quiet ? ' is-quiet' : '') + (e.tone ? ' tone-' + e.tone : ''), fill: 'none' });
            if (!e.quiet) path.setAttribute('marker-end', 'url(#' + uid + ')');
            lines.appendChild(path);
            let badge = null;
            if (e.n) {
                badge = svgEl('g', { class: 'dg-num' });
                badge.appendChild(svgEl('circle', { r: '10' }));
                const t = svgEl('text', { 'text-anchor': 'middle', dy: '0.35em' });
                t.textContent = String(e.n);
                badge.appendChild(t);
                marks.appendChild(badge);
            } else if (e.label) {
                badge = svgEl('g', { class: 'dg-label' + (e.tone ? ' tone-' + e.tone : '') });
                const t = svgEl('text', { 'text-anchor': 'middle', dy: '0.35em' });
                t.textContent = e.label;
                badge.appendChild(t);
                marks.appendChild(badge);
            }
            edges[e.id] = { spec: e, path, badge };
        });

        function rectOf(id) {
            const base = container.getBoundingClientRect();
            const r = nodeOf(id).getBoundingClientRect();
            return {
                left: r.left - base.left, right: r.right - base.left,
                top: r.top - base.top, bottom: r.bottom - base.top,
                cx: (r.left + r.right) / 2 - base.left, cy: (r.top + r.bottom) / 2 - base.top,
            };
        }

        function draw() {
            const w = Math.ceil(container.clientWidth);
            const h = Math.ceil(container.scrollHeight);
            if (!w || !h) return;
            const narrow = w < (opts.narrowBelow || 700);
            svg.setAttribute('viewBox', '0 0 ' + w + ' ' + h);
            svg.style.width = w + 'px';
            svg.style.height = h + 'px';
            Object.keys(edges).forEach((id) => {
                const edge = edges[id];
                const e = edge.spec;
                const told = narrow ? e.narrow : e.wide;
                const S = rectOf(e.from);
                const T = rectOf(e.to);
                const pts = told ? connect(S, T, told) : auto(S, T, e);
                edge.path.setAttribute('d', pathOf(pts));
                if (edge.badge) {
                    // The mark sits in the middle of the longest stretch.
                    let best = -1;
                    let at = pts[0];
                    for (let i = 1; i < pts.length; i++) {
                        const len = Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
                        if (len > best) { best = len; at = [(pts[i][0] + pts[i - 1][0]) / 2, (pts[i][1] + pts[i - 1][1]) / 2]; }
                    }
                    edge.badge.setAttribute('transform', 'translate(' + at[0] + ' ' + at[1] + ')');
                }
            });
        }

        // Which arrows have carried something so far; the others can fade.
        function lit(ids, dimOthers) {
            Object.keys(edges).forEach((id) => {
                const on = ids.indexOf(id) >= 0;
                edges[id].path.classList.toggle('is-lit', on);
                edges[id].path.classList.toggle('is-dim', Boolean(dimOthers) && !on);
                if (edges[id].badge) edges[id].badge.classList.toggle('is-dim', Boolean(dimOthers) && !on);
            });
        }

        function clearTokens() {
            while (tokens.firstChild) tokens.removeChild(tokens.firstChild);
        }

        // Send something along an arrow: a labelled token travels its length.
        function send(id, label, tone) {
            const edge = edges[id];
            if (!edge) return Promise.resolve();
            const reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
            const total = edge.path.getTotalLength();
            const g = svgEl('g', { class: 'dg-token tone-' + (tone || 'neutral') });
            const text = svgEl('text', { 'text-anchor': 'middle', dy: '0.35em' });
            text.textContent = label;
            const pill = svgEl('rect', { rx: '11', ry: '11', height: '22', y: '-11' });
            g.appendChild(pill);
            g.appendChild(text);
            tokens.appendChild(g);
            const width = Math.max(28, text.getComputedTextLength() + 18);
            pill.setAttribute('width', width);
            pill.setAttribute('x', -width / 2);
            const w = container.clientWidth;
            const place = (t) => {
                const p = edge.path.getPointAtLength(total * t);
                // Keep the label inside the diagram at its edges.
                const x = Math.max(width / 2 + 2, Math.min(w - width / 2 - 2, p.x));
                g.setAttribute('transform', 'translate(' + x + ' ' + p.y + ')');
            };
            edge.path.classList.add('is-live');
            return new Promise((resolve) => {
                const done = () => {
                    edge.path.classList.remove('is-live');
                    g.classList.add('is-leaving');
                    setTimeout(() => { if (g.parentNode) g.parentNode.removeChild(g); }, 350);
                    resolve();
                };
                if (reduce || !total) { place(0.5); setTimeout(done, 700); return; }
                const DURATION = 950;
                let start = null;
                const frame = (now) => {
                    if (start === null) start = now;
                    const t = Math.min(1, (now - start) / DURATION);
                    place(t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2);
                    if (t < 1) requestAnimationFrame(frame); else done();
                };
                place(0);
                requestAnimationFrame(frame);
            });
        }

        draw();
        if (typeof ResizeObserver === 'function') new ResizeObserver(draw).observe(container);
        else window.addEventListener('resize', draw);
        if (document.fonts && document.fonts.ready) document.fonts.ready.then(draw);

        return { draw, lit, send, clearTokens };
    }

    // ---- the system ------------------------------------------------------

    // The machines, and what runs on each.
    const ZONES = [
        { id: 'res', title: 'Researcher', sub: 'logged in to the submit host', nodes: [
            { id: 'desc', icon: 'read', name: 'Description', note: 'what the job claims to do' },
            { id: 'code', icon: 'code', name: 'Code', note: 'a folder of training code' },
        ] },
        { id: 'sch', title: 'Scheduler machine', sub: 'the job scheduler and the gatekeeper', nodes: [
            { id: 'queue', icon: 'hold', name: 'Job queue', note: 'every job arrives held' },
            { id: 'gate', icon: 'decide', name: 'Gatekeeper', note: 'releases or cancels' },
            { id: 'store', icon: 'seal', name: 'Bundle store', note: 'sealed code, named by its hash' },
        ] },
        { id: 'enc', title: 'Auditor enclave', sub: 'a separate machine, running the model', nodes: [
            { id: 'audit', icon: 'audit', name: 'Description auditor', note: 'sealed in with the code: no network', key: true, sealed: true },
            { id: 'policy', icon: 'policy', name: 'Policy auditor', note: 'sees the description only', key: true },
        ] },
        { id: 'gpu', title: 'GPU node', sub: 'where jobs run', nodes: [
            { id: 'run', icon: 'run', name: 'The job', note: 'runs from a read-only copy' },
        ] },
    ];

    // What moves, from where to where.
    const EDGES = [
        { id: 'seal', n: 1, from: 'code', to: 'store', pair: -1, side: 'left', lane: 0,
          carries: 'The code, sealed into a bundle and named by its hash.' },
        { id: 'submit', n: 2, from: 'desc', to: 'queue', side: 'right', lane: 0,
          carries: 'The job: the bundle’s hash and the description. The scheduler holds it.' },
        { id: 'take', n: 3, from: 'store', to: 'gate', wide: { out: 'right', in: 'bottom', inShift: -34 },
          carries: 'The gatekeeper takes a copy of the bundle for the held job.' },
        { id: 'toAudit', n: 4, from: 'gate', to: 'audit', pair: -1, side: 'right', lane: 1,
          carries: 'The bundle and the description go to the description auditor.' },
        { id: 'verdict1', n: 5, from: 'audit', to: 'gate', pair: 1, side: 'right', lane: 2,
          carries: 'Approve or reject, with the description it verified. Nothing else leaves the sealed box.' },
        { id: 'toPolicy', n: 6, from: 'gate', to: 'policy', wide: { out: 'bottom', in: 'left', outShift: 26, inShift: -9 }, pair: -1, side: 'left', lane: 1,
          carries: 'The verified description only goes to the policy auditor. Never the code.' },
        { id: 'verdict2', n: 7, from: 'policy', to: 'gate', wide: { out: 'left', in: 'bottom', outShift: 9, inShift: 4 }, pair: 1, side: 'left', lane: 2,
          carries: 'Allow or deny.' },
        { id: 'decide', n: 8, from: 'gate', to: 'queue',
          carries: 'The gatekeeper releases the job, or cancels it.' },
        { id: 'fetch', n: 9, from: 'store', to: 'run', pair: 1, side: 'left', lane: 0,
          carries: 'On release, the GPU node fetches the bundle, checks its hash and runs a read-only copy.' },
    ];

    function mount(container, opts) {
        opts = opts || {};
        container.classList.add('dg');
        const nodes = {};
        const grid = el('div', 'dg-grid');
        ZONES.forEach((zone) => {
            const z = el('section', 'dg-zone dg-zone-' + zone.id);
            const head = el('header', 'dg-zone-head');
            head.appendChild(el('span', 'dg-zone-title', zone.title));
            head.appendChild(el('span', 'dg-zone-sub', zone.sub));
            z.appendChild(head);
            const inner = el('div', 'dg-nodes');
            zone.nodes.forEach((n) => {
                const card = el('div', 'dg-node dg-node-' + n.id + (n.key ? ' is-key' : ''));
                card.setAttribute('data-state', 'idle');
                const ic = el('span', 'dg-icon');
                ic.appendChild(icon(n.icon));
                const text = el('div', 'dg-text');
                text.appendChild(el('span', 'dg-name', n.name));
                text.appendChild(el('span', 'dg-note', n.note));
                const badge = el('span', 'dg-badge');
                badge.hidden = true;
                card.appendChild(ic);
                card.appendChild(text);
                card.appendChild(badge);
                nodes[n.id] = { card, badge };
                if (n.sealed) {
                    const seal = el('div', 'dg-seal');
                    seal.appendChild(el('span', 'dg-seal-label', 'Sealed'));
                    seal.appendChild(card);
                    inner.appendChild(seal);
                } else {
                    inner.appendChild(card);
                }
            });
            z.appendChild(inner);
            grid.appendChild(z);
        });
        const frame = el('div', 'dg-frame');
        frame.appendChild(grid);
        container.appendChild(frame);

        const w = wires(frame, (id) => nodes[id].card, EDGES, { narrowBelow: 700 });

        const legendItems = {};
        if (opts.legend) {
            const list = el('ol', 'dg-legend');
            EDGES.filter((e) => e.n).forEach((e) => {
                const li = el('li');
                li.appendChild(el('span', 'dg-legend-n', e.n));
                li.appendChild(el('span', null, e.carries));
                legendItems[e.id] = li;
                list.appendChild(li);
            });
            container.appendChild(list);
        }

        function setNode(id, state, badgeText, tone) {
            const n = nodes[id];
            if (!n) return;
            n.card.setAttribute('data-state', state || 'idle');
            n.badge.hidden = !badgeText;
            n.badge.textContent = badgeText || '';
            n.badge.className = 'dg-badge tone-' + (tone || 'neutral');
        }

        function lit(ids, dimOthers) {
            w.lit(ids, dimOthers);
            Object.keys(legendItems).forEach((id) => legendItems[id].classList.toggle('is-lit', ids.indexOf(id) >= 0));
        }

        function reset() {
            Object.keys(nodes).forEach((id) => setNode(id, 'idle'));
            lit([]);
            w.clearTokens();
        }

        return { draw: w.draw, reset, setNode, lit, send: w.send };
    }

    window.ReplayDiagram = { mount, wires, icon, drawIcons, tag };
})();
