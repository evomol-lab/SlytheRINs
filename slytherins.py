#!/usr/bin/env python3
"""SlytheRINs: compare residue interaction networks (RINs) across conformations.

Reads RIN edge lists written by RING (ring.biocomputingup.it) or Sauron, one
network per file or several networks in one file (``Model`` column), and
measures how every residue's connectivity, centrality and chemical
interactions change from one network to the next.

    python slytherins.py example_data/ --outdir results
    python slytherins.py rins.zip model_*.txt --name my_protein --outdir results

Results: tab-separated tables, summary.json (read by the web interface,
SlytheRINsGUI.py) and a zip archive with everything.

Developed by the EvoMol-Lab (github.com/evomol-lab), BioME, UFRN, Brazil.
"""
import argparse
import io
import json
import math
import os
import re
import sys
import time
import traceback
import zipfile
from concurrent.futures import ProcessPoolExecutor

import networkx as nx
import numpy as np
import pandas as pd
from scipy import stats

__version__ = '2.0.0'

EDGE_EXT = ('.txt', '.tsv', '.edges')
REQUIRED = ('NodeId1', 'NodeId2')
METRICS = ('degree', 'betweenness', 'clustering', 'triangles', 'eigenvector')
N_HUBS = 10
PARALLEL_FROM = 24          # networks; below this, worker start-up costs more than it saves
# Network type, same criterion as Sauron: a network is complex (small-world) when its
# average clustering is more than COMPLEX_RATIO times that of a random (Erdos-Renyi)
# graph with the same density, whose expected clustering coefficient is the density.
COMPLEX_RATIO = 2.0
MIN_BOOTSTRAP_NETWORKS = 5
ALPHA = 0.05                # false discovery rate for the bootstrap q-values
MIN_CONTACT_CHANGES = 1.0   # a residue "changes contacts" when it changes more than this many
COMPLEX_MIN_NODES = 10
COMPLEX_LABEL = 'Small-World (Complex)'
RANDOM_LABEL = 'Random (Non-Complex)'


class SlyError(Exception):
    """An input or parameter problem, reported to the user without a traceback."""


def progress(frac, msg):
    print(f'@@progress {frac:.2f} {msg}', flush=True)


def log(msg):
    print(msg, flush=True)


# ---------------------------------------------------------------------------- input

def natural_key(text):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r'(\d+)', text)]


def network_name(filename):
    base = os.path.basename(filename)
    for ext in ('.edges.txt', '_edges.txt', '.edges', '.txt', '.tsv'):
        if base.lower().endswith(ext):
            return base[:-len(ext)]
    return base


def read_table(handle, label):
    try:
        df = pd.read_csv(handle, sep='\t', dtype=str, keep_default_na=False)
    except (pd.errors.EmptyDataError, pd.errors.ParserError, UnicodeDecodeError) as exc:
        raise SlyError(f'{label}: not a tab-separated edge list ({exc}).')
    df.columns = [c.strip() for c in df.columns]
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise SlyError(f'{label}: missing column(s) {", ".join(missing)}. '
                       'Use the edge files written by RING or Sauron.')
    keep = [c for c in ('NodeId1', 'NodeId2', 'Interaction', 'Model') if c in df.columns]
    df = df[keep].apply(lambda s: s.str.strip())
    return df


def split_models(name, df):
    """One network per value of the Model column (RING and Sauron multi-model files)."""
    if 'Model' not in df.columns:
        return [(name, df)]
    models = [m for m in df['Model'].unique() if m != '']
    if len(models) <= 1:
        return [(name, df.drop(columns='Model'))]
    return [(f'{name}_model_{m}', g.drop(columns='Model'))
            for m, g in sorted(df.groupby('Model', sort=False), key=lambda kv: natural_key(kv[0]))
            if m != '']


def load_networks(paths):
    """[(network name, edge DataFrame)] from files, directories and zip archives."""
    sources = []
    for path in paths:
        if os.path.isdir(path):
            for f in sorted(os.listdir(path), key=natural_key):
                full = os.path.join(path, f)
                if os.path.isfile(full) and f.lower().endswith(EDGE_EXT) and not f.startswith('.'):
                    sources.append(('file', full, f))
        elif path.lower().endswith('.zip'):
            sources.append(('zip', path, os.path.basename(path)))
        elif os.path.isfile(path):
            sources.append(('file', path, os.path.basename(path)))
        else:
            raise SlyError(f'Input not found: {path}')

    networks = []
    for kind, path, label in sources:
        if kind == 'file':
            with open(path, 'rb') as fh:
                networks += split_models(network_name(path), read_table(fh, label))
            continue
        try:
            zf = zipfile.ZipFile(path)
        except zipfile.BadZipFile:
            raise SlyError(f'{label} is not a valid zip archive.')
        with zf:
            members = sorted((m for m in zf.namelist()
                              if m.lower().endswith(EDGE_EXT) and not m.endswith('/')
                              and not os.path.basename(m).startswith('.') and '__MACOSX' not in m),
                             key=natural_key)
            if not members:
                raise SlyError(f'{label} contains no .txt, .tsv or .edges files.')
            for m in members:
                with zf.open(m) as fh:
                    networks += split_models(network_name(m), read_table(io.BytesIO(fh.read()), f'{label}/{m}'))

    if not networks:
        raise SlyError('No edge files were found in the input.')
    names = [n for n, _ in networks]
    if len(set(names)) != len(names):       # same file name in two folders/archives
        seen = {}
        renamed = []
        for n, df in networks:
            seen[n] = seen.get(n, 0) + 1
            renamed.append((n if seen[n] == 1 else f'{n}_{seen[n]}', df))
        networks = renamed
    return networks


# ---------------------------------------------------------------------------- residues

NODE_RE = re.compile(r'^([^:]*):(-?\d+):([^:]*):([^:]+)$')


def parse_node(node):
    """RING/Sauron node id 'chain:position:insertion:residue' -> sort key and parts."""
    m = NODE_RE.match(node)
    if not m:
        return None
    chain, pos, ins, res = m.groups()
    return chain, int(pos), '' if ins in ('_', '') else ins, res


def residue_table(nodes):
    parsed = {n: parse_node(n) for n in nodes}
    order = sorted(parsed, key=lambda n: (parsed[n][0], parsed[n][1], parsed[n][2]))
    chains = sorted({parsed[n][0] for n in order})
    multi = len(chains) > 1
    rows = []
    for n in order:
        chain, pos, ins, res = parsed[n]
        label = f'{pos}{ins}:{res}'
        hub = f'{res}{pos}{ins}'
        if multi:
            label, hub = f'{chain}:{label}', f'{chain}:{hub}'
        rows.append({'Residue': n, 'Label': label, 'Chain': chain, 'Position': pos,
                     'Insertion': ins, 'ResName': res, 'HubLabel': hub})
    return pd.DataFrame(rows), chains


# ---------------------------------------------------------------------------- per network

def classify_network(n, density, avg_clustering):
    """(C / C_random, network type). C_random = density (Erdos-Renyi graph of the
    same size and density); complex when C > 2 C_random, as in Sauron."""
    ratio = avg_clustering / density if density and density > 0 else float('nan')
    complex_ = n > COMPLEX_MIN_NODES and avg_clustering > COMPLEX_RATIO * density
    return ratio, COMPLEX_LABEL if complex_ else RANDOM_LABEL


def network_metrics(pairs):
    """Graph metrics of one network; runs in a worker process."""
    G = nx.Graph()
    G.add_edges_from(pairs)
    n, m = G.number_of_nodes(), G.number_of_edges()
    out = {'degree': dict(G.degree()),
           'betweenness': nx.betweenness_centrality(G),
           'clustering': nx.clustering(G),
           'triangles': nx.triangles(G)}
    components = list(nx.connected_components(G))
    lcc = G.subgraph(max(components, key=len)) if components else G
    # Eigenvector centrality is only defined on a connected graph: computed on the
    # largest connected component, 0 elsewhere (as in SlytheRINs 1.x).
    eig = {}
    if lcc.number_of_nodes() > 1:
        try:
            eig = nx.eigenvector_centrality_numpy(lcc)
        except (nx.NetworkXException, ArithmeticError, ValueError):
            eig = {}
    out['eigenvector'] = eig
    try:
        with np.errstate(all='ignore'):
            assort = nx.degree_assortativity_coefficient(G)
    except (nx.NetworkXException, ValueError, ZeroDivisionError):
        assort = float('nan')
    path = (nx.average_shortest_path_length(lcc)
            if lcc.number_of_nodes() > 1 else float('nan'))
    density = nx.density(G) if n > 1 else float('nan')
    avg_clustering = nx.average_clustering(G) if n else float('nan')
    ratio, label = classify_network(n, density, avg_clustering)
    out['stats'] = {
        'nodes': n, 'edges': m,
        'density': density,
        'avg_clustering': avg_clustering,
        'clustering_ratio': ratio,
        'network_type': label,
        'components': len(components),
        'lcc_nodes': lcc.number_of_nodes(),
        'avg_shortest_path': path,
        'assortativity': float(assort) if assort is not None else float('nan'),
    }
    return out


def compute_networks(edge_lists, workers):
    total = len(edge_lists)
    if workers is None:
        workers = min(os.cpu_count() or 1, 8)
    results = []
    if workers > 1 and total >= PARALLEL_FROM:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            for i, res in enumerate(pool.map(network_metrics, edge_lists, chunksize=max(1, total // (workers * 8)))):
                results.append(res)
                if (i + 1) % max(1, total // 20) == 0 or i + 1 == total:
                    progress(0.1 + 0.6 * (i + 1) / total, f'Network metrics: {i + 1}/{total}')
    else:
        for i, pairs in enumerate(edge_lists):
            results.append(network_metrics(pairs))
            progress(0.1 + 0.6 * (i + 1) / total, f'Network metrics: {i + 1}/{total}')
    return results


# ---------------------------------------------------------------------------- statistics

def matrix(results, key, residues):
    """networks x residues; a residue absent from a network has value 0."""
    index = {r: j for j, r in enumerate(residues)}
    M = np.zeros((len(results), len(residues)))
    for i, res in enumerate(results):
        for node, v in res[key].items():
            M[i, index[node]] = v
    return M


def describe(M):
    n = M.shape[0]
    mean = M.mean(axis=0)
    if n > 1:
        std = M.std(axis=0, ddof=1)
        var = M.var(axis=0, ddof=1)
    else:
        std = var = np.full(M.shape[1], np.nan)
    return {'mean': mean, 'std': std, 'var': var}


# ---------------------------------------------------------------------------- bootstrap
#
# The networks are resampled with a moving-block bootstrap: blocks of L consecutive
# networks keep the correlation between neighbouring frames of a trajectory or
# ensemble. L comes from the integrated autocorrelation time of the residues' degree
# series (L = 1 for independent structures). Every statistic is computed for all
# residues and all replicates at once with matrix products.

def autocorrelation_time(X):
    """Median integrated autocorrelation time of the columns of X (networks x series),
    with Sokal's automatic window (smallest M with M >= 5 tau(M))."""
    n = X.shape[0]
    X = X - X.mean(axis=0)
    X = X[:, (X ** 2).sum(axis=0) > 0]
    if n < 4 or X.shape[1] == 0:
        return 1.0
    f = np.fft.rfft(X, n=2 * n, axis=0)
    acf = np.fft.irfft(f * np.conj(f), axis=0)[:n]
    acf /= acf[0]
    taus = 1 + 2 * np.cumsum(acf[1:], axis=0)               # tau(M), M = 1 .. n-1
    window = np.arange(1, n)[:, None] >= 5 * taus
    first = np.where(window.any(axis=0), window.argmax(axis=0), n - 2)
    tau = taus[first, np.arange(taus.shape[1])]
    return float(np.median(np.maximum(tau, 1.0)))


def bootstrap_weights(n, replicates, block, rng):
    """networks x replicates: how many times each network is drawn in each replicate."""
    k = -(-n // block)
    starts = rng.integers(0, n - block + 1, size=(replicates, k))
    idx = (starts[:, :, None] + np.arange(block)).reshape(replicates, -1)[:, :n]
    W = np.zeros((n, replicates), dtype=np.float64)
    np.add.at(W, (idx, np.arange(replicates)[:, None]), 1.0)
    return W


def edge_presence(networks, index):
    """Unique residue pairs, their presence matrix (pairs x networks, sparse) and the
    residue x pair incidence matrix."""
    from scipy import sparse
    R = len(index)
    codes, nets = [], []
    for i, (_, df) in enumerate(networks):
        a = df['NodeId1'].map(index).to_numpy(dtype=np.int64)
        b = df['NodeId2'].map(index).to_numpy(dtype=np.int64)
        c = np.unique(np.minimum(a, b) * R + np.maximum(a, b))
        codes.append(c)
        nets.append(np.full(len(c), i))
    codes = np.concatenate(codes)
    nets = np.concatenate(nets)
    pairs, row = np.unique(codes, return_inverse=True)
    E, N = len(pairs), len(networks)
    P = sparse.csr_matrix((np.ones(len(row)), (row, nets)), shape=(E, N))
    r1, r2 = pairs // R, pairs % R
    inc = sparse.csr_matrix((np.ones(2 * E), (np.concatenate([r1, r2]), np.tile(np.arange(E), 2))),
                            shape=(R, E))
    return r1, r2, P, inc


def pair_change(k, n):
    """Probability that a contact present in k of n networks differs between two
    different networks drawn at random: 2 k (n - k) / (n (n - 1))."""
    return 2.0 * k * (n - k) / (n * (n - 1))


def bh(p):
    p = np.asarray(p, dtype=float)
    q = np.full_like(p, np.nan)
    ok = np.isfinite(p)
    if ok.any():
        q[ok] = stats.false_discovery_control(p[ok], method='bh')
    return q


def ci(B, level=0.95):
    a = (1 - level) / 2
    return np.percentile(B, 100 * a, axis=1), np.percentile(B, 100 * (1 - a), axis=1)


def bootstrap_residues(networks, residues, D, replicates, block, seed, min_changes=MIN_CONTACT_CHANGES):
    """Contact changes, degree vs. the rest of the protein and DSD, with bootstrap
    confidence intervals and Benjamini-Hochberg q-values."""
    N, R = D.shape
    index = {r: j for j, r in enumerate(residues)}
    r1, r2, P, inc = edge_presence(networks, index)
    k = np.asarray(P.sum(axis=1)).ravel()

    tau = autocorrelation_time(D)
    if block is None or block <= 0:
        block = int(np.clip(round(tau), 1, max(1, N // 10)))
    block = int(min(block, N))
    rng = np.random.default_rng(seed)
    W = bootstrap_weights(N, replicates, block, rng)

    # Contact changes: expected number of partners that differ between two conformations.
    change = inc @ pair_change(k, N)
    Kb = P @ W                                               # pairs x replicates
    change_b = inc @ pair_change(Kb, N)                      # residues x replicates
    # One-sided test of H0: contact changes <= min_changes.
    ref = float(min_changes)
    p_change = (1 + (change_b <= ref).sum(axis=1)) / (replicates + 1)

    # Degree relative to the mean degree of the other residues in the same network.
    others = (D.sum(axis=1, keepdims=True) - D) / max(R - 1, 1)
    X = D - others
    delta = X.mean(axis=0)
    delta_b = X.T @ W / N
    lo_tail = (1 + (delta_b <= 0).sum(axis=1)) / (replicates + 1)
    hi_tail = (1 + (delta_b >= 0).sum(axis=1)) / (replicates + 1)
    p_delta = np.minimum(1.0, 2 * np.minimum(lo_tail, hi_tail))
    p_delta = np.where(X.std(axis=0) + np.abs(delta) == 0, np.nan, p_delta)

    # Degree STD (DSD).
    m1 = D.T @ W / N
    m2 = (D ** 2).T @ W / N
    sd_b = np.sqrt(np.maximum(m2 - m1 ** 2, 0) * N / (N - 1))

    partners = np.asarray((inc > 0).sum(axis=1)).ravel()
    frac = k / N
    stable = np.asarray(inc @ (frac >= 0.9).astype(float)).ravel()
    transient = np.asarray(inc @ ((frac > 0.1) & (frac < 0.9)).astype(float)).ravel()
    q_change = bh(p_change)
    out = {
        'contact_change': {'value': change, 'ci': ci(change_b), 'reference': ref, 'p': p_change, 'q': q_change,
                           'partners': partners, 'stable': stable, 'transient': transient},
        'degree_vs_rest': {'value': delta, 'ci': ci(delta_b), 'p': p_delta, 'q': bh(p_delta)},
        'dsd_ci': ci(sd_b),
        'settings': {'replicates': replicates, 'block': block, 'tau': tau, 'seed': seed, 'min_changes': ref},
        'edges': pd.DataFrame({'Residue1': [residues[i] for i in r1], 'Residue2': [residues[i] for i in r2],
                               'Networks': k.astype(int), 'Fraction': frac, 'Change_Probability': pair_change(k, N)}),
    }
    return out


def box_stats(D):
    """Tukey box-plot statistics for each column."""
    q1, med, q3 = np.percentile(D, [25, 50, 75], axis=0)
    iqr = q3 - q1
    lo_lim, hi_lim = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    masked_lo = np.where(D >= lo_lim, D, np.inf).min(axis=0)
    masked_hi = np.where(D <= hi_lim, D, -np.inf).max(axis=0)
    return {'q1': q1, 'median': med, 'q3': q3, 'lowerfence': masked_lo, 'upperfence': masked_hi,
            'min': D.min(axis=0), 'max': D.max(axis=0)}


def degree_distribution(results, names):
    rows = []
    for name, res in zip(names, results):
        counts = pd.Series(list(res['degree'].values())).value_counts()
        for k, c in counts.items():
            rows.append({'Network': name, 'Degree': int(k), 'Count': int(c)})
    long = pd.DataFrame(rows, columns=['Network', 'Degree', 'Count'])
    wide = (long.pivot_table(index='Network', columns='Degree', values='Count', fill_value=0)
            .reindex(names, fill_value=0))
    # Networks without nodes of degree k count as 0 (SlytheRINs 1.x averaged only
    # over the networks that had degree k, which inflated the tail of P(k)).
    agg = pd.DataFrame({'Degree': wide.columns.astype(int),
                        'Mean_Count': wide.mean(axis=0).values,
                        'STD_Count': wide.std(axis=0, ddof=1).values if len(names) > 1 else np.nan})
    return long, agg


def interaction_counts(networks, residues):
    """Mean and STD over the networks of the number of interactions of each type
    that every residue takes part in (as either node of the edge)."""
    frames = []
    for i, (_, df) in enumerate(networks):
        if 'Interaction' not in df.columns or df.empty:
            continue
        inter = df['Interaction'].where(df['Interaction'] != '', 'UNKNOWN')
        family = inter.str.split(':', n=1).str[0]
        groups = inter.str.split(':', n=1).str[1].fillna('')
        own1 = groups.str.split('_', n=1).str[0]
        own2 = groups.str.split('_', n=1).str[1].fillna('')
        swap = np.where(groups.str.contains('_'), own2 + '_' + own1, groups)
        # The atom-group suffix (MC_SC: main chain of NodeId1, side chain of NodeId2)
        # is rewritten from each residue's point of view.
        sub1 = np.where(groups != '', family + ':' + groups, family)
        sub2 = np.where(groups != '', family + ':' + swap, family)
        frames.append(pd.DataFrame({'net': i, 'Residue': df['NodeId1'].values,
                                    'Family': family.values, 'Subtype': sub1}))
        frames.append(pd.DataFrame({'net': i, 'Residue': df['NodeId2'].values,
                                    'Family': family.values, 'Subtype': sub2}))
    if not frames:
        return None
    allc = pd.concat(frames, ignore_index=True)
    allc = allc[allc['Residue'].isin(set(residues))]
    n = len(networks)
    out = {}
    for level in ('Family', 'Subtype'):
        counts = allc.groupby([level, 'Residue', 'net']).size()
        table = {}
        for kind in sorted(counts.index.get_level_values(0).unique(), key=natural_key):
            wide = (counts.loc[kind].unstack('net', fill_value=0)
                    .reindex(index=residues, columns=range(n), fill_value=0).values.T)
            table[kind] = describe(wide.astype(float))
            table[kind]['total'] = wide.sum(axis=0)
        out[level.lower()] = table
    return out


# ---------------------------------------------------------------------------- output

def clean(v):
    """JSON-safe numbers (NaN/inf -> null), rounded to 6 significant digits."""
    if isinstance(v, dict):
        return {k: clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, np.ndarray, pd.Series)):
        return [clean(x) for x in (v.tolist() if hasattr(v, 'tolist') else v)]
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        v = float(v)
        if not math.isfinite(v):
            return None
        return float(f'{v:.6g}')
    return v


def write_tsv(df, outdir, name, files, description):
    df.to_csv(os.path.join(outdir, name), sep='\t', index=False, float_format='%.6g', na_rep='NA')
    files.append({'name': name, 'description': description})


def analyze(params):
    t0 = time.time()
    outdir = params.outdir
    os.makedirs(outdir, exist_ok=True)
    log(f'SlytheRINs {__version__}  |  NetworkX {nx.__version__}  |  pandas {pd.__version__}')
    progress(0.02, 'Reading edge files')
    networks = load_networks(params.inputs)
    notes = []

    # Validate node ids; keep only well-formed residue-residue edges.
    clean_nets = []
    bad_total = loops_total = 0
    for name, df in networks:
        ok1 = df['NodeId1'].str.match(NODE_RE)
        ok2 = df['NodeId2'].str.match(NODE_RE)
        bad = ~(ok1 & ok2)
        loops = df['NodeId1'] == df['NodeId2']
        bad_total += int(bad.sum())
        loops_total += int((loops & ~bad).sum())
        clean_nets.append((name, df[~bad & ~loops].reset_index(drop=True)))
    networks = clean_nets
    if bad_total:
        notes.append(f'{bad_total} edge(s) with node ids not in the chain:position:insertion:residue '
                     'format were ignored.')
    if loops_total:
        notes.append(f'{loops_total} edge(s) from a residue to itself were ignored.')
    empty = [n for n, df in networks if df.empty]
    if empty:
        raise SlyError(f'No valid edges in: {", ".join(empty[:5])}{" ..." if len(empty) > 5 else ""}')
    names = [n for n, _ in networks]
    N = len(networks)
    log(f'{N} network(s) read.')
    if N < 2:
        notes.append('Only one network: variances, standard deviations and significance tests need '
                     'at least two networks.')

    progress(0.08, f'Computing metrics of {N} networks')
    edge_lists = [list(zip(df['NodeId1'], df['NodeId2'])) for _, df in networks]
    results = compute_networks(edge_lists, params.workers)

    progress(0.72, 'Comparing residues across networks')
    nodes = set()
    for res in results:
        nodes.update(res['degree'])
    residues_df, chains = residue_table(nodes)
    residues = residues_df['Residue'].tolist()
    R = len(residues)
    log(f'{R} residues, {len(chains)} chain(s): {", ".join(c or "-" for c in chains)}')

    M = {k: matrix(results, k, residues) for k in METRICS}
    desc = {k: describe(M[k]) for k in METRICS}
    box = box_stats(M['degree'])

    boot = None
    if N >= MIN_BOOTSTRAP_NETWORKS:
        progress(0.74, f'Bootstrap ({params.bootstrap} replicates)')
        boot = bootstrap_residues(networks, residues, M['degree'], params.bootstrap, params.block_length, params.seed,
                                  params.min_changes)
        st_ = boot['settings']
        log(f"Bootstrap: {st_['replicates']} replicates, block length {st_['block']} networks "
            f"(autocorrelation time {st_['tau']:.1f}), seed {st_['seed']}")
        if N < 20:
            notes.append(f'Only {N} networks: bootstrap intervals and q-values are rough.')
        if st_['block'] > 1:
            notes.append(f"Consecutive networks are correlated (autocorrelation time {st_['tau']:.1f} networks): "
                         f"the bootstrap resamples blocks of {st_['block']} consecutive networks.")
    elif N > 1:
        notes.append(f'Fewer than {MIN_BOOTSTRAP_NETWORKS} networks: no bootstrap statistics.')

    net_stats = pd.DataFrame([dict(Network=n, **r['stats']) for n, r in zip(names, results)])
    assort = net_stats['assortativity'].to_numpy(dtype=float)
    valid = assort[np.isfinite(assort)]
    assort_test = {'mean': float(valid.mean()) if len(valid) else None, 't': None, 'p': None, 'n': int(len(valid))}
    if len(valid) > 1 and np.std(valid) > 0:
        t = stats.ttest_1samp(valid, popmean=0)
        assort_test.update(t=float(t.statistic), p=float(t.pvalue))
    elif len(valid) > 1:
        notes.append('Assortativity is identical in every network: no t-test.')

    order = np.argsort(-desc['eigenvector']['mean'], kind='stable')[:min(N_HUBS, R)]
    hubs = pd.DataFrame({'Residue': [residues[j] for j in order],
                         'Hub': residues_df['HubLabel'].values[order],
                         'Mean_Degree': desc['degree']['mean'][order],
                         'Mean_Eigenvector': desc['eigenvector']['mean'][order],
                         'STD_Eigenvector': desc['eigenvector']['std'][order]})

    dd_long, dd_agg = degree_distribution(results, names)

    progress(0.82, 'Counting chemical interactions')
    inter = interaction_counts(networks, residues)
    if inter is None:
        notes.append('The edge files have no Interaction column: the chemical interaction analysis is skipped.')

    # ------------------------------------------------------------------ tables
    progress(0.88, 'Writing results')
    files = []
    base = residues_df[['Residue', 'Label', 'Chain', 'Position', 'ResName']]
    per_res = base.copy()
    for k in METRICS:
        title = k.capitalize()
        per_res[f'Mean_{title}'] = desc[k]['mean']
        per_res[f'STD_{title}'] = desc[k]['std']
        per_res[f'Variance_{title}'] = desc[k]['var']
    if boot:
        cc, dv = boot['contact_change'], boot['degree_vs_rest']
        per_res['DSD_CI_low'], per_res['DSD_CI_high'] = boot['dsd_ci']
        per_res['Partners'] = cc['partners']
        per_res['Stable_Contacts'] = cc['stable']
        per_res['Transient_Contacts'] = cc['transient']
        per_res['Contact_Changes'] = cc['value']
        per_res['Contact_Changes_CI_low'], per_res['Contact_Changes_CI_high'] = cc['ci']
        per_res['Contact_Changes_p'] = cc['p']
        per_res['Contact_Changes_q'] = cc['q']
        per_res['Degree_vs_Rest'] = dv['value']
        per_res['Degree_vs_Rest_CI_low'], per_res['Degree_vs_Rest_CI_high'] = dv['ci']
        per_res['Degree_vs_Rest_p'] = dv['p']
        per_res['Degree_vs_Rest_q'] = dv['q']
    write_tsv(per_res, outdir, 'residue_metrics.tsv', files,
              'Per residue: mean, STD and variance over the networks of degree, betweenness, clustering, '
              'triangles and eigenvector centrality; bootstrap statistics: DSD confidence interval, contact '
              'changes (expected number of partners that differ between two networks) and degree vs. the rest '
              'of the protein, with 95% intervals, p- and q-values (Benjamini-Hochberg).')
    if boot:
        write_tsv(boot['edges'].assign(Label1=lambda d: d['Residue1'].map(dict(zip(residues, residues_df['Label']))),
                                       Label2=lambda d: d['Residue2'].map(dict(zip(residues, residues_df['Label'])))),
                  outdir, 'contact_persistence.tsv', files,
                  'Every residue pair in contact in at least one network: number and fraction of networks with '
                  'the contact, and the probability that it differs between two networks.')
    write_tsv(net_stats.rename(columns={
        'nodes': 'Nodes', 'edges': 'Edges', 'density': 'Density', 'avg_clustering': 'Avg_Clustering',
        'clustering_ratio': 'Clustering_Ratio_C_over_Crandom', 'network_type': 'Network_Type',
        'components': 'Components', 'lcc_nodes': 'LCC_Nodes', 'avg_shortest_path': 'Avg_Shortest_Path_LCC',
        'assortativity': 'Assortativity'}), outdir, 'network_metrics.tsv', files,
        'Per network: size, density, average clustering, clustering ratio C/C_random and network type '
        '(complex when C/C_random > 2, as in Sauron), connected components, average shortest path '
        '(largest component) and degree assortativity.')
    write_tsv(hubs, outdir, 'top_hubs.tsv', files, f'The {len(hubs)} residues with the highest mean eigenvector centrality.')
    write_tsv(dd_agg, outdir, 'degree_distribution.tsv', files,
              'Mean and STD over the networks of the number of residues with each degree.')
    write_tsv(dd_long, outdir, 'degree_distribution_per_network.tsv', files,
              'Number of residues with each degree, in every network.')
    long = pd.DataFrame({'Network': np.repeat(names, R), 'Residue': np.tile(residues, N)})
    for k in METRICS:
        long[k.capitalize()] = M[k].ravel()
    write_tsv(long, outdir, 'residue_metrics_per_network.tsv', files,
              'Every metric of every residue in every network (long format).')
    if inter:
        rows = []
        for level, table in inter.items():
            for kind, d in table.items():
                rows.append(pd.DataFrame({'Level': level, 'Interaction': kind, 'Residue': residues,
                                          'Label': residues_df['Label'], 'Mean_Count': d['mean'],
                                          'STD_Count': d['std'], 'Total_Count': d['total']}))
        write_tsv(pd.concat(rows, ignore_index=True), outdir, 'interaction_counts.tsv', files,
                  'Per residue and interaction type (family, e.g. HBOND, and subtype with atom groups seen '
                  'from the residue, e.g. HBOND:SC_MC): mean and STD of the count per network.')

    summary = clean({
        'version': __version__,
        'name': params.name or (names[0] if N == 1 else os.path.commonprefix(names).rstrip('_-.') or 'SlytheRINs'),
        'n_networks': N, 'n_residues': R, 'chains': chains,
        'networks': names,
        'residues': {'id': residues, 'label': residues_df['Label'].tolist(),
                     'hub': residues_df['HubLabel'].tolist()},
        'metrics': {k: {s: desc[k][s] for s in ('mean', 'std', 'var')} for k in METRICS},
        'degree_box': box,
        'bootstrap': ({
            'settings': boot['settings'], 'alpha': ALPHA,
            'contact_change': {'value': boot['contact_change']['value'], 'lo': boot['contact_change']['ci'][0],
                               'hi': boot['contact_change']['ci'][1], 'reference': boot['contact_change']['reference'],
                               'p': boot['contact_change']['p'], 'q': boot['contact_change']['q'],
                               'partners': boot['contact_change']['partners'],
                               'stable': boot['contact_change']['stable'],
                               'transient': boot['contact_change']['transient'],
                               'n_significant': int((boot['contact_change']['q'] < ALPHA).sum())},
            'degree_vs_rest': {'value': boot['degree_vs_rest']['value'], 'lo': boot['degree_vs_rest']['ci'][0],
                               'hi': boot['degree_vs_rest']['ci'][1], 'p': boot['degree_vs_rest']['p'],
                               'q': boot['degree_vs_rest']['q'],
                               'n_significant': int(np.nansum(boot['degree_vs_rest']['q'] < ALPHA))},
            'dsd': {'lo': boot['dsd_ci'][0], 'hi': boot['dsd_ci'][1]},
        } if boot else None),
        'assortativity': {'values': assort, **assort_test},
        'network_stats': net_stats.to_dict(orient='list'),
        'network_type': {
            'ratio_threshold': COMPLEX_RATIO, 'min_nodes': COMPLEX_MIN_NODES,
            'complex_label': COMPLEX_LABEL, 'random_label': RANDOM_LABEL,
            'n_complex': int((net_stats['network_type'] == COMPLEX_LABEL).sum()),
            'mean_ratio': float(np.nanmean(net_stats['clustering_ratio'])) if net_stats['clustering_ratio'].notna().any() else None,
        },
        'hubs': hubs.to_dict(orient='list'),
        'degree_distribution': {
            'k': dd_agg['Degree'], 'mean': dd_agg['Mean_Count'], 'std': dd_agg['STD_Count'],
            'per_network': {n: {'k': g['Degree'], 'count': g['Count']}
                            for n, g in dd_long.groupby('Network', sort=False)}},
        'interactions': ({lvl: {kind: {'mean': d['mean'], 'std': d['std']} for kind, d in table.items()}
                          for lvl, table in inter.items()} if inter else None),
        'notes': notes,
        'files': files,
        'elapsed': round(time.time() - t0, 2),
    })
    zip_name = re.sub(r'[^\w.-]+', '_', summary['name']) + '_SlytheRINs.zip'
    summary['zip'] = zip_name
    with open(os.path.join(outdir, 'summary.json'), 'w') as fh:
        json.dump(summary, fh, separators=(',', ':'))

    if not params.no_zip:
        progress(0.95, 'Packing the zip archive')
        with zipfile.ZipFile(os.path.join(outdir, zip_name), 'w', zipfile.ZIP_DEFLATED) as z:
            for f in files:
                z.write(os.path.join(outdir, f['name']), f['name'])
            z.write(os.path.join(outdir, 'summary.json'), 'summary.json')
            z.writestr('README.txt', readme(summary))
    progress(1.0, 'Done')
    for n in notes:
        log(f'Note: {n}')
    log(f'Finished in {time.time() - t0:.1f} s. Results in {os.path.abspath(outdir)}')
    return summary


def readme(summary):
    lines = [f'SlytheRINs {summary["version"]} results: {summary["name"]}',
             f'Generated {time.strftime("%Y-%m-%d %H:%M:%S")}',
             f'{summary["n_networks"]} networks, {summary["n_residues"]} residues', '', 'Files:']
    lines += [f'  {f["name"]}: {f["description"]}' for f in summary['files']]
    lines += ['  summary.json: every value shown in the web interface (open it again there or read it in Python).']
    if summary['notes']:
        lines += ['', 'Notes:'] + [f'  - {n}' for n in summary['notes']]
    lines += ['', 'SlytheRINs: github.com/evomol-lab/SlytheRINs (EvoMol-Lab, BioME, UFRN)']
    return '\n'.join(lines) + '\n'


def parse_args(argv):
    p = argparse.ArgumentParser(
        prog='slytherins.py',
        description='Compare residue interaction networks (RING or Sauron edge files) across conformations.',
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    p.add_argument('inputs', nargs='+',
                   help='edge files (.txt, .tsv, .edges), directories containing them, or .zip archives; '
                        'a file with several values in its Model column is split into one network per model')
    p.add_argument('--outdir', default='slytherins_results', help='output directory')
    p.add_argument('--name', help='name of the analysis (default: derived from the file names)')
    p.add_argument('--workers', type=int, default=None,
                   help='worker processes for the network metrics (default: CPU count, at most 8)')
    p.add_argument('--bootstrap', type=int, default=2000,
                   help='bootstrap replicates (networks resampled with replacement)')
    p.add_argument('--block-length', type=int, default=0,
                   help='bootstrap block length in networks; 0 = automatic, from the autocorrelation between '
                        'consecutive networks (1 for independent structures)')
    p.add_argument('--seed', type=int, default=1, help='random seed of the bootstrap (recorded in the results)')
    p.add_argument('--min-changes', type=float, default=MIN_CONTACT_CHANGES,
                   help='a residue is reported as changing contacts when the expected number of contacts that differ '
                        'between two networks is significantly larger than this')
    p.add_argument('--no-zip', action='store_true', help='do not write the zip archive')
    p.add_argument('--version', action='version', version=f'SlytheRINs {__version__}')
    args = p.parse_args(argv)
    if not 100 <= args.bootstrap <= 100000:
        p.error('--bootstrap must be between 100 and 100000')
    if not 0 <= args.min_changes <= 50:
        p.error('--min-changes must be between 0 and 50')
    if args.block_length < 0:
        p.error('--block-length must be 0 (automatic) or positive')
    return args


def main(argv=None):
    params = parse_args(sys.argv[1:] if argv is None else argv)
    status = os.path.join(params.outdir, 'status.json')
    os.makedirs(params.outdir, exist_ok=True)
    try:
        analyze(params)
    except SlyError as exc:
        log(f'Error: {exc}')
        with open(status, 'w') as fh:
            json.dump({'state': 'failed', 'error': str(exc)}, fh)
        return 1
    except Exception as exc:                              # noqa: BLE001 - reported to the GUI
        traceback.print_exc()
        with open(status, 'w') as fh:
            json.dump({'state': 'failed', 'error': f'Unexpected error: {exc}'}, fh)
        return 2
    with open(status, 'w') as fh:
        json.dump({'state': 'done'}, fh)
    return 0


if __name__ == '__main__':
    sys.exit(main())
