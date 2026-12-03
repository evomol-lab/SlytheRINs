'use strict';

document.addEventListener('DOMContentLoaded', () => {
    const $ = (id) => document.getElementById(id);
    // Address of the application: '' at the root of the server, '/slytherins2' (for example) behind a
    // reverse proxy that serves it under a path (set by the server from X-Forwarded-Prefix).
    const BASE = (document.body.dataset.base || '').replace(/\/+$/, '');
    const url = (path) => `${BASE}/${path}`;
    const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    })[c]);
    const fmt = (v, d = 2) => (v === null || v === undefined || Number.isNaN(v)) ? '–' : Number(v).toFixed(d);
    const fmtP = (p) => (p === null || p === undefined) ? '–' : (p < 1e-3 ? Number(p).toExponential(2) : Number(p).toFixed(3));

    const state = {
        files: [],
        caps: null,
        job: null,
        summary: null,
        pollTimer: null,
    };

    // ------------------------------------------------------------------ theme
    const themeIconLight = $('theme-icon-light');
    const themeIconDark = $('theme-icon-dark');
    const logo = $('logo-img');

    function storedTheme() {
        try { return localStorage.getItem('slytherins-theme'); } catch (e) { return null; }
    }

    function applyTheme(light, persist) {
        document.body.classList.toggle('light-mode', light);
        themeIconDark.style.display = light ? 'none' : 'block';
        themeIconLight.style.display = light ? 'block' : 'none';
        logo.src = light ? logo.dataset.light : logo.dataset.dark;
        if (persist) {
            try { localStorage.setItem('slytherins-theme', light ? 'light' : 'dark'); } catch (e) { /* private mode */ }
        }
        if (state.summary) renderAll();
    }

    const saved = storedTheme();
    applyTheme(saved ? saved === 'light'
        : window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches, false);
    $('theme-toggle').addEventListener('click', () =>
        applyTheme(!document.body.classList.contains('light-mode'), true));

    // ------------------------------------------------------------------ documentation view
    let docsLoaded = false;
    function showView(view) {
        const docs = view === 'documentation';
        $('nav-calculator').classList.toggle('active', !docs);
        $('nav-documentation').classList.toggle('active', docs);
        $('calculator-view').style.display = docs ? 'none' : 'block';
        $('documentation-view').style.display = docs ? 'block' : 'none';
        document.querySelector('.container').classList.toggle('expanded', docs || !!state.summary);
        if (docs && !docsLoaded) {
            fetch(url('documentation')).then((r) => {
                if (!r.ok) throw new Error('Documentation file not found on the server.');
                return r.text();
            }).then((md) => {
                $('doc-content').innerHTML = marked.parse(md);
                docsLoaded = true;
            }).catch((e) => {
                $('doc-content').innerHTML = `<div class="doc-loading">${esc(e.message)}</div>`;
            });
        }
        if (!docs && state.summary) setTimeout(resizeCharts, 50);
    }
    $('nav-calculator').addEventListener('click', () => showView('calculator'));
    $('nav-documentation').addEventListener('click', () => showView('documentation'));

    // ------------------------------------------------------------------ capabilities
    fetch(url('api/capabilities')).then((r) => r.json()).then((caps) => {
        state.caps = caps;
        if (caps.examples) {
            $('example-desc').textContent = `${caps.examples} RING edge files, one per conformation of the same ` +
                'protein. The whole set is analysed (a few seconds).';
        } else {
            const opt = document.querySelector('input[name="input_mode"][value="example"]');
            opt.disabled = true;
            opt.parentElement.title = 'The example data is not installed.';
        }
    }).catch(() => { /* the form still works */ });

    // ------------------------------------------------------------------ input
    const dropZone = $('drop-zone');
    const fileInput = $('file-input');
    const folderInput = $('folder-input');
    const EDGE_RE = /\.(txt|tsv|edges|zip)$/i;

    function inputMode() {
        return document.querySelector('input[name="input_mode"]:checked').value;
    }

    document.querySelectorAll('input[name="input_mode"]').forEach((el) => el.addEventListener('change', () => {
        const example = inputMode() === 'example';
        dropZone.style.display = example ? 'none' : 'block';
        $('example-zone').style.display = example ? 'block' : 'none';
        updateButtons();
    }));

    function setFiles(list) {
        const all = Array.from(list || []);
        const ok = all.filter((f) => EDGE_RE.test(f.name) && !f.name.startsWith('.'));
        state.files = ok;
        const skipped = all.length - ok.length;
        if (!ok.length) {
            $('file-name').textContent = all.length ? 'No .txt, .tsv, .edges or .zip files in the selection'
                : 'No files selected';
        } else {
            const size = ok.reduce((a, f) => a + f.size, 0) / 1048576;
            $('file-name').textContent = (ok.length === 1 ? ok[0].name : `${ok.length} files`) +
                ` (${size.toFixed(1)} MB)` + (skipped ? ` · ${skipped} other file(s) ignored` : '');
            $('error-message').style.display = 'none';
        }
        updateButtons();
    }

    ['dragenter', 'dragover', 'dragleave', 'drop'].forEach((ev) => dropZone.addEventListener(ev, (e) => {
        e.preventDefault();
        e.stopPropagation();
    }));
    ['dragenter', 'dragover'].forEach((ev) => dropZone.addEventListener(ev, () => dropZone.classList.add('dragover')));
    ['dragleave', 'drop'].forEach((ev) => dropZone.addEventListener(ev, () => dropZone.classList.remove('dragover')));
    dropZone.addEventListener('drop', (e) => setFiles(e.dataTransfer.files));
    dropZone.addEventListener('click', (e) => { if (e.target.id !== 'folder-btn') fileInput.click(); });
    dropZone.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fileInput.click(); }
    });
    $('folder-btn').addEventListener('click', (e) => { e.stopPropagation(); folderInput.click(); });
    fileInput.addEventListener('change', () => { setFiles(fileInput.files); fileInput.value = ''; });
    folderInput.addEventListener('change', () => { setFiles(folderInput.files); folderInput.value = ''; });

    function running() { return state.pollTimer !== null; }

    function updateButtons() {
        const ready = inputMode() === 'example' ? !!(state.caps && state.caps.examples) || !state.caps
            : state.files.length > 0;
        $('run-btn').disabled = !ready || running();
    }

    function showError(msg) {
        const box = $('error-message');
        box.textContent = msg;
        box.style.display = msg ? 'block' : 'none';
    }

    // ------------------------------------------------------------------ jobs
    async function submit() {
        showError('');
        const fd = new FormData();
        fd.append('input_mode', inputMode());
        fd.append('name', $('name').value.trim());
        for (const key of ['bootstrap', 'block_length', 'seed', 'min_changes']) fd.append(key, $(key).value.trim());
        if (inputMode() === 'upload') {
            for (const f of state.files) fd.append('files', f, f.name);
        }
        $('run-btn').disabled = true;
        $('run-btn').classList.add('loading');
        try {
            const r = await fetch(url('api/jobs'), { method: 'POST', body: fd });
            let d;
            try { d = await r.json(); } catch (e) { d = {}; }
            if (!r.ok) throw new Error(d.error || (r.status === 413 ? 'The upload is too large.' : 'The analysis could not be started.'));
            state.job = d.job;
            history.replaceState(null, '', `?job=${d.job}`);
            $('progress-bar').style.width = '0%';
            $('progress-text').textContent = 'Starting…';
            $('log-box').textContent = '';
            $('job-panel').style.display = 'block';
            state.pollTimer = setTimeout(poll, 300);
        } catch (e) {
            showError(e.message);
            $('run-btn').classList.remove('loading');
        }
        updateButtons();
    }
    $('run-btn').addEventListener('click', submit);

    async function poll() {
        let d;
        try {
            const r = await fetch(url(`api/jobs/${state.job}`));
            d = await r.json();
        } catch (e) {
            state.pollTimer = setTimeout(poll, 2000);
            return;
        }
        $('progress-bar').style.width = `${Math.round(100 * d.progress)}%`;
        if (d.message) $('progress-text').textContent = d.message + '…';
        const logBox = $('log-box');
        const atBottom = logBox.scrollTop + logBox.clientHeight >= logBox.scrollHeight - 20;
        logBox.textContent = d.log;
        if (atBottom) logBox.scrollTop = logBox.scrollHeight;
        if (d.state === 'running') {
            state.pollTimer = setTimeout(poll, 700);
            return;
        }
        state.pollTimer = null;
        $('run-btn').classList.remove('loading');
        updateButtons();
        if (d.state === 'done') {
            $('progress-text').textContent = 'Done.';
            setTimeout(() => { if (!running()) $('job-panel').style.display = 'none'; }, 1200);
            showResults(d.summary);
        } else if (d.state === 'cancelled') {
            $('progress-text').textContent = 'Cancelled.';
        } else {
            $('progress-text').textContent = 'Failed.';
            showError(d.error || 'The analysis failed (see the log).');
        }
    }

    $('cancel-btn').addEventListener('click', () => {
        if (state.job) fetch(url(`api/jobs/${state.job}/cancel`), { method: 'POST' });
    });

    const fileUrl = (name, download) =>
        url(`api/jobs/${state.job}/files/${encodeURIComponent(name)}${download ? '?download=1' : ''}`);

    // ------------------------------------------------------------------ results
    function showResults(summary) {
        state.summary = summary;
        $('results').style.display = 'block';
        document.querySelector('.container').classList.add('expanded');
        $('results-title').textContent = `${summary.name} · ${summary.n_networks} networks · ${summary.n_residues} residues`;
        $('zip-btn').href = fileUrl(summary.zip, true);
        $('tab-interactions-btn').disabled = !summary.interactions;
        fillSelects();
        renderStatic();
        switchTab('residues');
        renderAll();
        // The container widens with a CSS transition: fit the charts once it has settled.
        setTimeout(resizeCharts, 450);
        $('results').scrollIntoView({ behavior: 'smooth', block: 'start' });
    }

    document.querySelectorAll('.tab-btn').forEach((btn) => btn.addEventListener('click', () => switchTab(btn.dataset.tab)));
    function switchTab(tab) {
        document.querySelectorAll('.tab-btn').forEach((b) => b.classList.toggle('active', b.dataset.tab === tab));
        document.querySelectorAll('.tab-pane').forEach((p) => p.classList.toggle('active', p.id === `pane-${tab}`));
        setTimeout(resizeCharts, 30);
    }

    function fillSelects() {
        const s = state.summary;
        $('network-select').innerHTML = s.networks.map((n, i) => `<option value="${i}">${esc(n)}` +
            (s.network_stats.network_type ? ` · ${esc(s.network_stats.network_type[i])}` : '') + '</option>').join('');
        fillInterTypes();
    }

    function fillInterTypes() {
        const s = state.summary;
        if (!s.interactions) { $('inter-type').innerHTML = ''; return; }
        const table = s.interactions[$('inter-level').value];
        const kinds = Object.keys(table);
        $('inter-type').innerHTML = kinds.map((k) => `<option value="${esc(k)}">${esc(k)}</option>`).join('');
    }

    function tile(label, value, sub) {
        return `<div class="tile"><div class="tile-label">${esc(label)}</div><div class="tile-value">${value}</div>` +
            (sub ? `<div class="tile-sub">${sub}</div>` : '') + '</div>';
    }

    function renderStatic() {
        const s = state.summary;
        const a = s.assortativity;
        const chains = s.chains.filter((c) => c && c !== '_');
        $('tiles').innerHTML = [
            tile('Networks', s.n_networks),
            tile('Residues', s.n_residues, chains.length ? `chain${chains.length > 1 ? 's' : ''} ${esc(chains.join(', '))}` : ''),
            tile('Mean edges per network', fmt(mean(s.network_stats.edges), 1)),
            tile('Mean assortativity', fmt(a.mean, 3), a.p !== null ? `t-test vs 0: p = ${fmtP(a.p)}` : ''),
            s.bootstrap ? tile('Residues that change contacts', s.bootstrap.contact_change.n_significant,
                `more than ${fmt(s.bootstrap.contact_change.reference, 1)} contacts, q < ${s.bootstrap.alpha}`) : '',
            tile('Analysis time', `${fmt(s.elapsed, 1)} s`),
        ].join('');

        const h = s.hubs;
        $('hubs-table').innerHTML = '<thead><tr><th>#</th><th>Residue</th><th>Node id</th><th class="num">Mean degree</th>' +
            '<th class="num">Mean eigenvector centrality</th><th class="num">STD</th></tr></thead><tbody>' +
            h.Residue.map((r, i) => `<tr><td>${i + 1}</td><td><strong>${esc(h.Hub[i])}</strong></td><td><code>${esc(r)}</code></td>` +
                `<td class="num">${fmt(h.Mean_Degree[i])}</td><td class="num">${fmt(h.Mean_Eigenvector[i], 4)}</td>` +
                `<td class="num">${fmt(h.STD_Eigenvector[i], 4)}</td></tr>`).join('') + '</tbody>';

        $('notes').innerHTML = s.notes.map((n) => `<li>${esc(n)}</li>`).join('');
        $('notes-title').style.display = s.notes.length ? 'block' : 'none';

        $('files-list').innerHTML = [{ name: s.zip, description: 'Everything below, plus summary.json and a README.' }]
            .concat(s.files).concat([{ name: 'summary.json', description: 'Every value shown on this page (JSON).' },
                { name: 'run.log', description: 'Log of the analysis.' }])
            .map((f) => `<div class="file-row"><div><a href="${fileUrl(f.name, true)}">${esc(f.name)}</a>` +
                `<div class="file-desc">${esc(f.description)}</div></div></div>`).join('');
    }

    // ------------------------------------------------------------------ charts
    const css = (v) => getComputedStyle(document.body).getPropertyValue(v).trim();
    const mean = (arr) => { const v = arr.filter((x) => x !== null); return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null; };

    function rgba(hex, alpha) {
        const h = hex.replace('#', '');
        const n = parseInt(h.length === 3 ? h.split('').map((c) => c + c).join('') : h, 16);
        return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${alpha})`;
    }

    // Exported images always use a white background and dark text, whatever the theme.
    async function exportImage(gd, format) {
        const layout = JSON.parse(JSON.stringify(gd.layout));
        const ink = '#222222';
        Object.assign(layout, { paper_bgcolor: '#ffffff', plot_bgcolor: '#ffffff' });
        layout.font = Object.assign({}, layout.font, { color: ink });
        for (const ax of ['xaxis', 'yaxis', 'xaxis2', 'yaxis2']) {
            if (layout[ax]) Object.assign(layout[ax], { gridcolor: '#e5e5e5', linecolor: '#999999', tickcolor: '#999999', zerolinecolor: '#999999' });
        }
        (layout.annotations || []).forEach((a) => { a.font = Object.assign({}, a.font, { color: ink }); a.bgcolor = 'rgba(255,255,255,0.85)'; });
        const name = (state.summary ? state.summary.name + '_' : '') + (gd.id || 'chart').replace(/^chart-/, '');
        const url = await Plotly.toImage({ data: gd.data, layout }, {
            format, scale: format === 'png' ? 3 : 1, width: gd.offsetWidth || 900, height: gd.offsetHeight || 400,
        });
        const link = document.createElement('a');
        link.href = url;
        link.download = `${name}.${format}`;
        link.click();
    }

    const PLOT_CONFIG = {
        displaylogo: false, responsive: true, displayModeBar: 'hover',
        modeBarButtonsToRemove: ['toImage', 'lasso2d', 'select2d', 'autoScale2d', 'toggleSpikelines',
            'hoverClosestCartesian', 'hoverCompareCartesian'],
        modeBarButtonsToAdd: [
            { name: 'Download PNG', icon: Plotly.Icons.camera, click: (gd) => exportImage(gd, 'png') },
            { name: 'Download SVG', icon: Plotly.Icons.disk, click: (gd) => exportImage(gd, 'svg') },
        ],
    };

    function axis(title, extra = {}) {
        return Object.assign({
            title: { text: title, standoff: 8 },
            gridcolor: css('--chart-grid'),
            linecolor: css('--chart-axis'),
            zerolinecolor: css('--chart-axis'),
            tickcolor: css('--chart-axis'),
            ticks: 'outside',
            ticklen: 4,
            automargin: true,
        }, extra);
    }

    function layout(xTitle, yTitle, extra = {}) {
        const l = {
            paper_bgcolor: 'rgba(0,0,0,0)',
            plot_bgcolor: 'rgba(0,0,0,0)',
            font: { family: 'Inter, system-ui, sans-serif', size: 12, color: css('--chart-text') },
            margin: { l: 60, r: 14, t: 12, b: 50 },
            xaxis: axis(xTitle, extra.xaxis || {}),
            yaxis: axis(yTitle, extra.yaxis || {}),
            hoverlabel: { font: { family: 'Inter, system-ui, sans-serif' } },
            showlegend: false,
            bargap: 0.15,
        };
        const rest = Object.assign({}, extra);
        delete rest.xaxis;
        delete rest.yaxis;
        return Object.assign(l, rest);
    }

    function legendTop() {
        return { showlegend: true, legend: { orientation: 'h', x: 0, y: 1.02, yanchor: 'bottom', bgcolor: 'rgba(0,0,0,0)' },
            margin: { l: 60, r: 14, t: 34, b: 50 } };
    }

    function hline(y, color, dash = 'dash') {
        return { type: 'line', xref: 'paper', yref: 'y', x0: 0, x1: 1, y0: y, y1: y, line: { color, width: 1, dash } };
    }

    const plotted = new Set();
    function plot(id, traces, lay) {
        Plotly.react(id, traces, lay, PLOT_CONFIG);
        plotted.add(id);
    }

    function resizeCharts() {
        for (const id of plotted) {
            const el = $(id);
            if (el && el.offsetParent !== null) Plotly.Plots.resize(el);
        }
    }
    window.addEventListener('resize', () => { if (state.summary) resizeCharts(); });

    const residueAxis = () => ({ type: 'category', tickangle: -60, nticks: 40, automargin: true });

    function renderAll() {
        if (!state.summary) return;
        renderProfile();
        renderDsd();
        renderBox();
        renderChange();
        renderDynamicTable();
        renderNettype();
        renderAssort();
        renderNetstat();
        renderAggDeg();
        renderOneDeg();
        renderHeat();
        renderInter();
    }

    const METRIC_TEXT = {
        degree: ['Degree', 'number of residues in contact'],
        betweenness: ['Betweenness centrality', 'how often a residue lies on shortest paths: bridges and bottlenecks'],
        clustering: ['Clustering coefficient', 'how connected the neighbours of a residue are to each other'],
        triangles: ['Triangle count', 'groups of three mutually connected residues'],
        eigenvector: ['Eigenvector centrality', 'influence through well-connected neighbours (largest connected component)'],
    };

    function renderProfile() {
        const s = state.summary;
        const metric = $('profile-metric').value;
        const stat = $('profile-stat').value;
        const m = s.metrics[metric];
        const x = s.residues.label;
        const [name, what] = METRIC_TEXT[metric];
        const hover = s.residues.id.map((id) => esc(id));
        const c1 = css('--chart-1');
        let traces;
        if (stat === 'var') {
            $('profile-sub').textContent = `Variance over the networks of the ${name.toLowerCase()} (${what}). ` +
                'High values mark residues whose role changes between structures.';
            traces = [{ x, y: m.var, type: 'scatter', mode: 'lines+markers', marker: { size: 4, color: c1 },
                line: { color: c1, width: 1.5 }, customdata: hover,
                hovertemplate: '%{x}<br>variance %{y:.4g}<br>%{customdata}<extra></extra>' }];
            plot('chart-profile', traces, layout('Residue', `${name} variance`, { xaxis: residueAxis() }));
            return;
        }
        $('profile-sub').textContent = `Mean ${name.toLowerCase()} (${what}) over the networks; the band is ± one standard deviation.`;
        const lo = m.mean.map((v, i) => (v === null || m.std[i] === null ? v : v - m.std[i]));
        const hi = m.mean.map((v, i) => (v === null || m.std[i] === null ? v : v + m.std[i]));
        traces = [
            { x, y: lo, type: 'scatter', mode: 'lines', line: { width: 0 }, hoverinfo: 'skip', name: '−STD' },
            { x, y: hi, type: 'scatter', mode: 'lines', line: { width: 0 }, fill: 'tonexty', fillcolor: rgba(c1, 0.2), hoverinfo: 'skip', name: '+STD' },
            { x, y: m.mean, type: 'scatter', mode: 'lines+markers', marker: { size: 4, color: c1 }, line: { color: c1, width: 1.5 },
                name: 'Mean', customdata: m.std.map((sd, i) => [fmt(sd, 3), hover[i]]),
                hovertemplate: '%{x}<br>mean %{y:.3f} ± %{customdata[0]}<br>%{customdata[1]}<extra></extra>' },
        ];
        plot('chart-profile', traces, layout('Residue', name, { xaxis: residueAxis() }));
    }

    function renderDsd() {
        const s = state.summary;
        const x = s.residues.label;
        const sd = s.metrics.degree.std;
        const c1 = css('--chart-1');
        const c2 = css('--chart-2');
        const band = (y) => ({ type: 'rect', xref: 'paper', yref: 'y', x0: 0, x1: 1, y0: -y, y1: y, layer: 'below',
            line: { width: 0 }, fillcolor: rgba(css('--chart-muted'), 0.35) });
        const bt = s.bootstrap;
        const ciTraces = bt ? [
            { x, y: bt.dsd.lo, type: 'scatter', mode: 'lines', line: { width: 0 }, hoverinfo: 'skip', showlegend: false },
            { x, y: bt.dsd.hi, type: 'scatter', mode: 'lines', line: { width: 0 }, fill: 'tonexty', fillcolor: rgba(c1, 0.22),
                hoverinfo: 'skip', name: '95% CI' },
        ] : [];
        plot('chart-dsd', ciTraces.concat([
            { x, y: sd, type: 'scatter', mode: 'lines+markers', name: '+DSD', marker: { size: 4, color: c1 }, line: { color: c1, width: 1.5 },
                customdata: bt ? bt.dsd.lo.map((lo, i) => `${fmt(lo, 3)}–${fmt(bt.dsd.hi[i], 3)}`) : sd.map(() => '–'),
                hovertemplate: '%{x}<br>DSD %{y:.3f}<br>95% CI %{customdata}<extra></extra>' },
            { x, y: sd.map((v) => (v === null ? null : -v)), type: 'scatter', mode: 'lines+markers', name: '−DSD',
                marker: { size: 4, color: c2 }, line: { color: c2, width: 1.5 }, hoverinfo: 'skip' },
        ]), layout('Residue', 'Degree STD', Object.assign({ xaxis: residueAxis(), shapes: [band(1), band(0.5)] }, legendTop())));
    }

    function renderBox() {
        const s = state.summary;
        const b = s.degree_box;
        const c1 = css('--chart-1');
        plot('chart-box', [{
            type: 'box', x: s.residues.label, q1: b.q1, median: b.median, q3: b.q3,
            lowerfence: b.lowerfence, upperfence: b.upperfence,
            marker: { color: c1 }, line: { color: c1, width: 1 }, fillcolor: rgba(c1, 0.25),
            hoverinfo: 'x+y',
        }], layout('Residue', 'Degree', { xaxis: residueAxis() }));
    }

    // Bootstrap estimate with its 95% interval; residues with q < alpha in color.
    function ciChart(id, x, d, yTitle, sigColor, shapes, hoverExtra) {
        const s = state.summary;
        const alpha = s.bootstrap.alpha;
        const sig = d.q.map((q) => q !== null && q < alpha);
        const muted = css('--chart-muted');
        const err = { type: 'data', symmetric: false, array: d.value.map((v, i) => d.hi[i] - v),
            arrayminus: d.value.map((v, i) => v - d.lo[i]), thickness: 1, width: 0 };
        const trace = (keep, color, name) => {
            const idx = x.map((_, i) => i).filter((i) => sig[i] === keep);
            return {
                x: idx.map((i) => x[i]), y: idx.map((i) => d.value[i]), type: 'scatter', mode: 'markers', name,
                marker: { size: 5, color }, error_y: Object.assign({}, err, {
                    array: idx.map((i) => err.array[i]), arrayminus: idx.map((i) => err.arrayminus[i]), color: rgba(color, 0.55) }),
                customdata: idx.map((i) => [fmt(d.lo[i], 2), fmt(d.hi[i], 2), fmtP(d.q[i]), hoverExtra(i)]),
                hovertemplate: '%{x}<br>%{y:.2f} (95% CI %{customdata[0]}–%{customdata[1]})<br>q = %{customdata[2]}%{customdata[3]}<extra></extra>',
            };
        };
        plot(id, [trace(false, muted, 'not significant'), trace(true, sigColor, `q < ${alpha}`)],
            layout('Residue', yTitle, Object.assign({ xaxis: Object.assign(residueAxis(), { categoryorder: 'array', categoryarray: x }), shapes },
                legendTop())));
    }

    function renderChange() {
        const s = state.summary;
        const bt = s.bootstrap;
        if (!bt) {
            $('change-sub').textContent = 'Needs at least 5 networks.';
            $('dvr-sub').textContent = 'Needs at least 5 networks.';
            return;
        }
        const c = bt.contact_change;
        const st = bt.settings;
        $('change-sub').textContent = 'Expected number of contact partners that differ between two networks drawn at random ' +
            '(a contact present in a fraction f of the networks differs with probability 2f(1−f)). Unlike the degree, it ' +
            'also counts partners that are swapped while the number of contacts stays the same. Colored: residues that change ' +
            `significantly more than ${fmt(c.reference, 1)} contacts (dashed line), bootstrap q < ${bt.alpha} ` +
            `(Benjamini–Hochberg). Bars: 95% intervals; ${st.replicates} replicates, blocks of ${st.block} network${st.block > 1 ? 's' : ''}.`;
        ciChart('chart-change', s.residues.label, c, 'Contacts that change', css('--chart-1'),
            [hline(c.reference, css('--chart-2'))],
            (i) => `<br>${c.partners[i]} partners: ${c.stable[i]} stable, ${c.transient[i]} transient`);

        const d = bt.degree_vs_rest;
        $('dvr-sub').textContent = 'Mean over the networks of the residue\'s degree minus the mean degree of all other residues ' +
            'in the same network: above 0, the residue has more contacts than the average residue (a hub); below 0, fewer. ' +
            `Colored: the 95% interval excludes 0 after correction (q < ${bt.alpha}). This measures the level of the degree, ` +
            'not its variation between networks.';
        ciChart('chart-dvr', s.residues.label, d, 'Degree − rest of the protein', css('--chart-3'),
            [hline(0, css('--chart-ink'), 'dot')], () => '');
    }

    function renderDynamicTable() {
        const s = state.summary;
        const bt = s.bootstrap;
        $('dynamic-title').style.display = bt ? 'block' : 'none';
        $('dynamic-wrap').style.display = bt ? 'block' : 'none';
        if (!bt) return;
        const c = bt.contact_change;
        const rows = c.value.map((v, i) => i).filter((i) => c.q[i] !== null && c.q[i] < bt.alpha)
            .sort((a, b) => c.value[b] - c.value[a]).slice(0, 15);
        $('dynamic-table').innerHTML = '<thead><tr><th>Residue</th><th class="num">Contacts that change</th><th class="num">95% CI</th>' +
            '<th class="num">Partners</th><th class="num">Stable (≥ 90%)</th><th class="num">Transient (10–90%)</th>' +
            '<th class="num">Mean degree ± DSD</th><th class="num">q</th></tr></thead><tbody>' +
            (rows.length ? rows.map((i) => `<tr><td><strong>${esc(s.residues.hub[i])}</strong></td>` +
                `<td class="num">${fmt(c.value[i])}</td><td class="num">${fmt(c.lo[i])}–${fmt(c.hi[i])}</td>` +
                `<td class="num">${c.partners[i]}</td><td class="num">${c.stable[i]}</td><td class="num">${c.transient[i]}</td>` +
                `<td class="num">${fmt(s.metrics.degree.mean[i])} ± ${fmt(s.metrics.degree.std[i])}</td>` +
                `<td class="num">${fmtP(c.q[i])}</td></tr>`).join('')
                : `<tr><td colspan="8">No residue changes significantly more than ${fmt(c.reference, 1)} contacts. ` +
                  `The largest value is ${fmt(Math.max(...c.value))} (${esc(s.residues.hub[c.value.indexOf(Math.max(...c.value))])}).</td></tr>`) +
            '</tbody>';
        $('dynamic-title').textContent = `Residues that change contacts the most (${c.n_significant} with q < ${bt.alpha}` +
            (c.n_significant > 15 ? ', top 15 shown' : '') + ')';
    }

    function renderAssort() {
        const s = state.summary;
        const a = s.assortativity;
        $('assort-sub').textContent = 'Positive: residues with many contacts tend to contact each other; negative: they contact ' +
            'residues with few contacts. ' + (a.p !== null
            ? `Mean ${fmt(a.mean, 3)}; one-sample t-test against 0: t = ${fmt(a.t, 2)}, p = ${fmtP(a.p)}${a.p < 0.05 ? ' (significant)' : ''}.`
            : 'Not enough networks for a t-test.');
        const c1 = css('--chart-1');
        const x = s.networks.map((_, i) => i + 1);
        plot('chart-assort', [{
            x, y: a.values, type: 'scatter', mode: s.n_networks > 200 ? 'lines' : 'lines+markers',
            marker: { size: 5, color: c1 }, line: { color: c1, width: 1.2 }, customdata: s.networks,
            hovertemplate: '%{customdata}<br>assortativity %{y:.3f}<extra></extra>',
        }], layout('Network', 'Assortativity', { shapes: [hline(0, css('--chart-ink'), 'dot')] }));
    }

    function renderNetstat() {
        const s = state.summary;
        const key = $('netstat').value;
        const label = $('netstat').selectedOptions[0].textContent;
        const c1 = css('--chart-1');
        plot('chart-netstat', [{
            x: s.networks.map((_, i) => i + 1), y: s.network_stats[key], type: 'scatter',
            mode: s.n_networks > 200 ? 'lines' : 'lines+markers', marker: { size: 5, color: c1 }, line: { color: c1, width: 1.2 },
            customdata: s.networks, hovertemplate: '%{customdata}<br>%{y:.4g}<extra></extra>',
        }], layout('Network', label.replace(/ \(.*\)$/, '')));
    }

    function renderNettype() {
        const s = state.summary;
        const t = s.network_type;
        if (!t) return;
        const ns = s.network_stats;
        const N = s.n_networks;
        const nRandom = N - t.n_complex;
        const share = (k) => `${fmt(100 * k / N, 0)}% of the networks`;
        const verdict = N === 1 ? ns.network_type[0]
            : t.n_complex * 2 > N ? t.complex_label : t.random_label;
        $('nettype-tiles').innerHTML = [
            tile(N === 1 ? 'Network type' : 'Most networks are', `<span class="tile-text">${esc(verdict)}</span>`),
            tile(t.complex_label, t.n_complex, share(t.n_complex)),
            tile(t.random_label, nRandom, share(nRandom)),
            tile('Mean clustering ratio C / C_random', fmt(t.mean_ratio, 2), `complex above ${fmt(t.ratio_threshold, 0)}`),
        ].join('');
        $('nettype-sub').textContent = 'Same criterion as Sauron: a network is complex (small-world) when its average ' +
            `clustering coefficient C is more than ${fmt(t.ratio_threshold, 0)} times that of a random network with the ` +
            'same number of residues and contacts (C_random = density) and it has more than ' +
            `${t.min_nodes} residues. Points above the dashed line are complex.`;
        const cC = css('--chart-1');
        const cR = css('--chart-muted');
        const x = s.networks.map((_, i) => i + 1);
        const trace = (label, color) => {
            const idx = x.map((_, i) => i).filter((i) => ns.network_type[i] === label);
            return {
                x: idx.map((i) => x[i]), y: idx.map((i) => ns.clustering_ratio[i]), type: 'scatter', mode: 'markers',
                name: `${label} (${idx.length})`, marker: { size: N > 200 ? 5 : 7, color },
                customdata: idx.map((i) => [s.networks[i], fmt(ns.avg_clustering[i], 4), fmt(ns.density[i], 4)]),
                hovertemplate: '%{customdata[0]}<br>C / C_random %{y:.2f}<br>C %{customdata[1]} · density %{customdata[2]}<extra></extra>',
            };
        };
        plot('chart-nettype', [trace(t.random_label, cR), trace(t.complex_label, cC)],
            layout('Network', 'C / C_random', Object.assign({ shapes: [hline(t.ratio_threshold, css('--chart-2'))] }, legendTop())));
    }

    function logAxes(xId, yId) {
        return { xaxis: $(xId).checked ? { type: 'log' } : {}, yaxis: $(yId).checked ? { type: 'log' } : {} };
    }

    function renderAggDeg() {
        const d = state.summary.degree_distribution;
        const c1 = css('--chart-1');
        const lo = d.mean.map((v, i) => Math.max(v - (d.std[i] || 0), 0));
        const hi = d.mean.map((v, i) => v + (d.std[i] || 0));
        plot('chart-aggdeg', [
            { x: d.k, y: lo, type: 'scatter', mode: 'lines', line: { width: 0 }, hoverinfo: 'skip' },
            { x: d.k, y: hi, type: 'scatter', mode: 'lines', line: { width: 0 }, fill: 'tonexty', fillcolor: rgba(c1, 0.2), hoverinfo: 'skip' },
            { x: d.k, y: d.mean, type: 'scatter', mode: 'lines+markers', marker: { size: 6, color: c1 }, line: { color: c1 },
                customdata: d.std, hovertemplate: 'k = %{x}<br>%{y:.2f} ± %{customdata:.2f} residues<extra></extra>' },
        ], layout('Degree k', 'Residues P(k)', logAxes('agg-logx', 'agg-logy')));
    }

    // Least-squares line, fitted in the coordinates shown (log-log: power law).
    function fitLine(xs, ys, logX, logY) {
        const pts = xs.map((x, i) => [x, ys[i]]).filter(([x, y]) => (!logX || x > 0) && (!logY || y > 0));
        if (pts.length < 2) return null;
        const tx = (v) => (logX ? Math.log10(v) : v);
        const ty = (v) => (logY ? Math.log10(v) : v);
        const X = pts.map((p) => tx(p[0]));
        const Y = pts.map((p) => ty(p[1]));
        const n = X.length;
        const mx = X.reduce((a, b) => a + b, 0) / n;
        const my = Y.reduce((a, b) => a + b, 0) / n;
        let sxy = 0, sxx = 0, syy = 0;
        for (let i = 0; i < n; i++) { sxy += (X[i] - mx) * (Y[i] - my); sxx += (X[i] - mx) ** 2; syy += (Y[i] - my) ** 2; }
        if (sxx === 0) return null;
        const slope = sxy / sxx;
        const icpt = my - slope * mx;
        const r2 = syy > 0 ? (sxy * sxy) / (sxx * syy) : 1;
        const xr = [Math.min(...pts.map((p) => p[0])), Math.max(...pts.map((p) => p[0]))];
        const yv = xr.map((x) => slope * tx(x) + icpt);
        return { slope, r2, x: xr, y: logY ? yv.map((v) => 10 ** v) : yv };
    }

    function renderOneDeg() {
        const s = state.summary;
        const i = Number($('network-select').value || 0);
        const name = s.networks[i];
        const d = s.degree_distribution.per_network[name] || { k: [], count: [] };
        const logX = $('one-logx').checked;
        const logY = $('one-logy').checked;
        const c1 = css('--chart-1');
        const traces = [{ x: d.k, y: d.count, type: 'bar', marker: { color: rgba(c1, 0.55) },
            hovertemplate: 'k = %{x}<br>%{y} residues<extra></extra>' }];
        const fit = fitLine(d.k, d.count, logX, logY);
        if (fit) {
            traces.push({ x: fit.x, y: fit.y, type: 'scatter', mode: 'lines', line: { color: css('--chart-2'), width: 2, dash: 'dash' },
                hoverinfo: 'skip' });
            $('onedeg-sub').textContent = `Least-squares line in the axes shown: slope ${fmt(fit.slope, 2)}, R² ${fmt(fit.r2, 2)}.` +
                (logX && logY ? ' On log-log axes a straight line suggests a power law (scale-free).' : ' Tick both log boxes to test for a power law.');
        } else {
            $('onedeg-sub').textContent = '';
        }
        plot('chart-onedeg', traces, layout('Degree k', 'Residues', logAxes('one-logx', 'one-logy')));

        const ns = s.network_stats;
        const row = (k, label, d2) => `<tr><td>${label}</td><td class="num">${typeof ns[k][i] === 'number' && d2 !== undefined ? fmt(ns[k][i], d2) : esc(ns[k][i] ?? '–')}</td></tr>`;
        $('network-table').innerHTML = '<tbody>' + [
            row('Network', 'Network'), row('nodes', 'Nodes'), row('edges', 'Edges'), row('density', 'Density', 4),
            row('avg_clustering', 'Average clustering coefficient', 4),
            row('clustering_ratio', 'Clustering ratio C / C_random', 2), row('network_type', 'Network type'),
            row('components', 'Connected components'),
            row('lcc_nodes', 'Nodes in the largest component'), row('avg_shortest_path', 'Average shortest path (largest component)', 3),
            row('assortativity', 'Degree assortativity', 4),
        ].join('') + '</tbody>';
    }

    function renderHeat() {
        const s = state.summary;
        if (!s.interactions) return;
        const table = s.interactions[$('inter-level').value];
        const kinds = Object.keys(table);
        const light = document.body.classList.contains('light-mode');
        const scale = light ? [[0, '#ffffff'], [1, css('--chart-1')]] : [[0, '#14161b'], [1, css('--chart-1')]];
        plot('chart-heat', [{
            type: 'heatmap', x: s.residues.label, y: kinds, z: kinds.map((k) => table[k].mean),
            colorscale: scale, colorbar: { thickness: 12, title: { text: 'mean', side: 'right' } },
            hovertemplate: '%{x}<br>%{y}: %{z:.2f} per network<extra></extra>', xgap: 0, ygap: 1,
        }], layout('Residue', '', { xaxis: residueAxis(), yaxis: { automargin: true, ticks: '', autorange: 'reversed' },
            margin: { l: 110, r: 14, t: 12, b: 50 } }));
        $('chart-heat').style.height = `${Math.max(240, 60 + 26 * kinds.length)}px`;
        Plotly.Plots.resize('chart-heat');
    }

    function renderInter() {
        const s = state.summary;
        if (!s.interactions) return;
        const kind = $('inter-type').value;
        const d = s.interactions[$('inter-level').value][kind];
        if (!d) return;
        $('inter-title').textContent = `${kind} interactions per residue`;
        const c1 = css('--chart-1');
        plot('chart-inter', [{
            x: s.residues.label, y: d.mean, type: 'scatter', mode: 'markers', marker: { size: 6, color: c1 },
            error_y: { type: 'data', array: d.std.map((v) => v ?? 0), color: rgba(c1, 0.5), thickness: 1, width: 0 },
            customdata: d.std, hovertemplate: '%{x}<br>%{y:.2f} ± %{customdata:.2f}<extra></extra>',
        }], layout('Residue', `${kind} count`, { xaxis: residueAxis() }));
    }

    $('profile-metric').addEventListener('change', renderProfile);
    $('profile-stat').addEventListener('change', renderProfile);
    $('netstat').addEventListener('change', renderNetstat);
    ['agg-logx', 'agg-logy'].forEach((id) => $(id).addEventListener('change', renderAggDeg));
    ['one-logx', 'one-logy', 'network-select'].forEach((id) => $(id).addEventListener('change', renderOneDeg));
    $('inter-level').addEventListener('change', () => { fillInterTypes(); renderHeat(); renderInter(); });
    $('inter-type').addEventListener('change', renderInter);

    updateButtons();

    // Reopen the results of a job from the address bar (?job=<id>), e.g. after a reload.
    const linked = new URLSearchParams(window.location.search).get('job');
    if (linked && /^[0-9a-f]{12}$/.test(linked)) {
        fetch(url(`api/jobs/${linked}`)).then((r) => (r.ok ? r.json() : null)).then((d) => {
            if (!d) return;
            state.job = linked;
            if (d.state === 'running') {
                $('job-panel').style.display = 'block';
                state.pollTimer = setTimeout(poll, 200);
                updateButtons();
            } else if (d.state === 'done') {
                showResults(d.summary);
            }
        });
    }
});
