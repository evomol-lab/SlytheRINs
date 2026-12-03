# SlytheRINs: comparing protein residue interaction networks (RINs)

Laura Bradaschia Shimohara<sup>1</sup>, Matheus Epífane de Assunção<sup>2</sup>, Marília V. A. de Almeida<sup>1</sup>, Ândrea Kelly Ribeiro dos Santos<sup>2,3</sup>, Umberto Laino Fulco<sup>4</sup>, Ivanovitch Silva<sup>5</sup>, Gustavo Antônio de Souza<sup>1,6</sup>, Diego Marques Coelho<sup>6</sup>, Gilderlanio Santana de Araújo<sup>2,3</sup> and João Paulo M. S. Lima<sup>1,6</sup>.

<sup>1</sup>Programa de Pós-graduação em Bioinformática (PPg-Bioinfo), Instituto Metrópole Digital (IMD), Universidade Federal do Rio Grande do Norte (UFRN), Natal, RN, 59078-900, Brazil.
<sup>2</sup>Programa de Pós-graduação em Genética e Biologia Molecular (PPGBM), Instituto de Ciências Biológicas (ICB), Universidade Federal do Pará (UFPA). Laboratório de Genética Humana e Médica (LGHM), ICB, UFPA.
<sup>3</sup>Programa de Pós-graduação em Genética e Biologia Molecular (PPGBM), Instituto de Ciências Biológicas (ICB), Universidade Federal do Pará (UFPA). Laboratório de Bioinformática e Ciências de Dados (LBCD), ICB, UFPA.
<sup>4</sup>Departamento de Biofísica e Farmacologia, Universidade Federal do Rio Grande do Norte, 59072-970 Natal-RN, Brazil.
<sup>5</sup>Department of Computer Engineering and Automation. Federal University of Rio Grande do Norte (UFRN).
<sup>6</sup>Bioinformatics Multidisciplinary Environment (BioME), Digital Metropolis Institute (IMD), Universidade Federal do Rio Grande do Norte (UFRN), Natal, RN, 59078-900, Brazil.

Preprint: [https://doi.org/10.64898/2026.02.26.708270](https://doi.org/10.64898/2026.02.26.708270)

## Contents

1. [Introduction](#introduction)
2. [Input files](#input-files)
3. [Running SlytheRINs](#running-slytherins)
4. [Results: residues](#results-residues)
5. [Results: networks](#results-networks)
6. [Results: chemical interactions](#results-chemical-interactions)
7. [Output files](#output-files)
8. [What changed in version 2](#what-changed-in-version-2)
9. [Citation, contact and disclosure](#citation-contact-and-disclosure)

## Introduction

A residue interaction network (RIN) represents a protein structure as a graph: residues are the nodes and their
non-covalent (and disulfide) interactions are the edges. SlytheRINs compares many RINs of the same protein, for
example the models of an NMR ensemble, the frames of a molecular dynamics trajectory, normal-mode conformations
from The Room of Conformations, or structures of different complexes, and shows how each residue's connectivity,
centrality and chemical interactions change from one network to the next.

SlytheRINs reads the edge files written by [RING](https://ring.biocomputingup.it/)
([Del Conte et al. 2024](https://academic.oup.com/nar/article/52/W1/W306/7660079)) and by
[Sauron](https://github.com/jpmslima/sauron), the EvoMol-Lab RIN calculator (still under benchmark testing).

It was developed by the [EvoMol-Lab](https://github.com/evomol-lab) team at the Bioinformatics Multidisciplinary
Environment ([BioME](https://bioinfo.imd.ufrn.br)), Federal University of Rio Grande do Norte (UFRN), Brazil.

## Input files

Tab-separated edge lists with at least the columns `NodeId1` and `NodeId2`; the `Interaction` column is needed for
the chemical interaction analysis. Nodes are written as `chain:position:insertion:residue`, e.g. `A:42:_:ARG`.

| Input | How SlytheRINs reads it |
| ----- | ----------------------- |
| One file per structure (`.txt`, `.tsv`, `.edges`) | one network per file |
| A file with several values in its `Model` column (RING output for an NMR ensemble or a trajectory, Sauron multi-model output) | split into one network per model: no pre-processing needed |
| A `.zip` archive or a folder of edge files | every edge file inside it |

Networks are ordered by file name in natural order (`model_2` before `model_10`). Edges whose node ids do not follow
the format above, and edges from a residue to itself, are ignored and reported in the notes. A residue missing from a
network (no contacts) counts as degree 0 there.

With more than one chain, residues are labelled `chain:position:residue`; otherwise `position:residue`.

## Running SlytheRINs

### Web interface

```bash
pip install -r requirements.txt
python SlytheRINsGUI.py            # then open http://127.0.0.1:5070
```

Drop the edge files (or a folder, or a `.zip`) on the upload area, or choose **Example data** (500 RING networks of
conformations of one protein), and click **Analyze networks**. Each analysis runs as a job: its progress and log are
shown, it can be cancelled, and the address bar (`?job=…`) reopens its results later. Jobs are stored in
`slytherins_jobs/` (environment variable `SLYTHERINS_JOBS_DIR`; `SLYTHERINS_JOB_RETENTION_DAYS` deletes old jobs at
start-up). `SLYTHERINS_HOST` and `SLYTHERINS_PORT` set the address (default `127.0.0.1:5070`).

### Container

```bash
docker run --rm -p 5070:5070 docker.io/evomol/slytherins2:2.0.0
```

### Behind a reverse proxy (e.g. `http://server/slytherins2/`)

SlytheRINs can be served under a path by a reverse proxy that removes the path and sends it in the
`X-Forwarded-Prefix` header. With nginx, for a container published on port 5090:

```nginx
location = /slytherins2 { return 301 /slytherins2/; }
location /slytherins2/ {
    proxy_pass http://127.0.0.1:5090/;            # the trailing slash removes /slytherins2
    proxy_set_header X-Forwarded-Prefix /slytherins2;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    client_max_body_size 500m;                    # uploads of many edge files
    proxy_read_timeout 300s;
}
```

### Command line

```bash
python slytherins.py rins/ --outdir results
python slytherins.py ensemble.txt --name my_protein --outdir results   # multi-model file
python slytherins.py rins/ --bootstrap 5000 --block-length 0 --seed 1  # bootstrap settings (0 = automatic block)
python slytherins.py --help
```

The command line writes the same files as the web interface. The metrics of the individual networks are computed in
parallel (`--workers`, default: number of CPUs, at most 8).

## Results: residues

**Residue profile across the networks.** For every residue, the mean ± standard deviation (band) or the variance over
the networks of:

- **Degree**: number of residues in contact.
- **Betweenness centrality**: fraction of shortest paths that pass through the residue; high values mark bridges and
  bottlenecks of communication in the structure.
- **Clustering coefficient**: how connected the residue's neighbours are to each other.
- **Triangle count**: groups of three mutually connected residues the residue belongs to.
- **Eigenvector centrality**: influence through well-connected neighbours. Eigenvector centrality is only defined on a
  connected graph, so it is computed on each network's largest connected component; residues outside it get 0.

High variance marks residues whose role in the network changes between structures.

**Degree standard deviation (DSD).** A SlytheRINs metric (inherited from [CoRINs](https://github.com/evomol-lab/CoRINs)):
the standard deviation of each residue's degree, drawn as ±DSD. Shaded bands mark |DSD| ≤ 0.5 and ≤ 1: residues inside
them keep their contacts; residues above them behave dynamically.

**Degree distribution per residue.** Box plot of each residue's degree over the networks (median, quartiles, whiskers at
1.5 × IQR).

### Bootstrap statistics

The questions below do not need the networks to be grouped into states (apo/holo, clusters…). Their uncertainty is
estimated with a bootstrap over the networks: each replicate draws as many networks as the input, with replacement,
and recomputes every statistic (2000 replicates by default). Frames of a trajectory or conformations of an ensemble are
correlated, so the networks are drawn in blocks of consecutive networks (moving-block bootstrap). The block length is
the integrated autocorrelation time of the residues' degree along the input order (median over residues, Sokal's
automatic window): it is 1 for independent structures and grows with the correlation between neighbouring frames. It
can also be set by hand, and the random seed is recorded so the intervals can be reproduced.

Intervals are 95% percentile intervals. p-values are bootstrap p-values (the smallest possible is
1 / (replicates + 1)) and are corrected for the number of residues tested with the Benjamini–Hochberg false discovery
rate: residues with q < 0.05 are highlighted. Because neighbouring frames carry little new information, the block
bootstrap gives wider intervals and larger p-values than tests that treat every network as independent.

**Residues that change contacts.** For each pair of residues, SlytheRINs counts the fraction f of the networks in which
they are in contact. Two networks drawn at random differ on that contact with probability 2f(1 − f) (0 for a contact
that is always or never present, 0.5 for one present in half of the networks). Summed over the residue's partners, this
gives the **expected number of contacts that change between two conformations**. Unlike the degree and the DSD, it
also counts partners that are swapped while the number of contacts stays the same: a residue that loses one partner
and gains another keeps its degree but changes two contacts. A residue is marked as changing contacts when this number
is significantly larger than **1 contact** (one-sided bootstrap test, H0: contact changes ≤ 1). The threshold is
absolute, so the result does not depend on how dynamic the rest of the protein is; it can be changed in the form
(*Minimum contact changes*) or with `--min-changes`. In sparse networks (one or two contacts per residue) few or no
residues reach the threshold. The table lists the residues with the largest values, with their number of partners, stable
contacts (present in at least 90% of the networks) and transient contacts (10–90%).

**Degree compared with the rest of the protein.** The mean over the networks of the residue's degree minus the mean
degree of all other residues in the same network, with its 95% interval and a two-sided bootstrap test against 0.
Positive values mark residues with more contacts than the average residue (hubs). This measures the level of the
degree, not its variation between networks: with many networks almost every residue differs from the average, so
read the size of the difference, not only the q-value.

**DSD** is shown with its bootstrap 95% interval.

**Top hubs.** The ten residues with the highest mean eigenvector centrality, with their mean degree.

## Results: networks

- **Network type: complex or random**, with the same criterion as Sauron. A random (Erdős–Rényi) network with the
  same number of residues and contacts has an expected clustering coefficient equal to its density
  (C_random = density). A network is classified as **Small-World (Complex)** when its average clustering coefficient C
  is more than twice that value (C / C_random > 2) and it has more than 10 residues; otherwise it is
  **Random (Non-Complex)**. The chart shows C / C_random for every network, and the tiles count how many networks
  fall in each class. This is a clustering-only heuristic: it does not compare path lengths with random graphs, so read
  it as an indication, not a test. Very sparse networks (few contacts per residue, few triangles) tend to be classified
  as random.
- **Degree assortativity of each network**: positive when residues with many contacts tend to contact each other,
  negative when they contact residues with few contacts. A one-sample t-test compares the values with 0.
- **Network properties** of each network: nodes, edges, density, average clustering coefficient, connected
  components, size of the largest component and average shortest path length (largest component).
- **Mean degree distribution**: number of residues with degree k, mean ± STD over all networks (a network without
  residues of degree k counts as 0).
- **Degree distribution of one network**, with a least-squares line fitted in the axes shown. With both axes in log
  scale, a straight line suggests a power law (scale-free network); RINs are usually not scale-free, because the
  number of contacts of a residue is limited by its size and packing.

## Results: chemical interactions

For each interaction type, the mean and standard deviation over the networks of the number of interactions each residue
takes part in. Each interaction is counted for **both** residues of the edge.

- **By interaction type** groups the families: HBOND, VDW, IONIC, SSBOND, PIPISTACK, PICATION, PIHBOND, METAL_ION,
  HALOGEN, IAC (RING) and WATERBRIDGE (Sauron).
- **By type and atom groups** keeps the atom groups given by RING and Sauron (MC: main chain, SC: side chain), written
  from the residue's side: `HBOND:SC_MC` is a hydrogen bond between the residue's side chain and the partner's main chain.

The overview heat map shows every type at once; the chart below it shows one type with its standard deviation.
SlytheRINs uses the interactions as defined by RING or Sauron; to change their criteria, recompute the networks.

## Output files

Every file can be downloaded from the **Files** tab or as one zip archive.

| File | Content |
| ---- | ------- |
| `residue_metrics.tsv` | per residue: mean, STD and variance of degree, betweenness, clustering, triangles and eigenvector centrality; DSD interval; partners, stable and transient contacts, contact changes and degree vs. the rest of the protein, with 95% intervals, p- and q-values |
| `contact_persistence.tsv` | every pair of residues in contact in at least one network: number and fraction of networks with the contact, probability that it differs between two networks |
| `residue_metrics_per_network.tsv` | every metric of every residue in every network (long format) |
| `network_metrics.tsv` | per network: nodes, edges, density, average clustering, C / C_random and network type, components, largest component, average shortest path, assortativity |
| `top_hubs.tsv` | the ten residues with the highest mean eigenvector centrality |
| `degree_distribution.tsv` | mean and STD of the number of residues with each degree |
| `degree_distribution_per_network.tsv` | the degree distribution of every network |
| `interaction_counts.tsv` | per residue and interaction type (family and subtype): mean, STD and total count |
| `summary.json` | every value shown in the web interface |
| `run.log` | log of the analysis |

Charts can be saved as PNG or SVG from their toolbar (top right of each chart, on hover); images are always exported
with a white background.

## What changed in version 2

- The Streamlit dashboard was replaced by a web interface shared with The Room of Conformations and Sauron (Flask
  back end, analysis in a separate job) and by a command-line program, `slytherins.py`.
- The AlphaMissense integration was removed.
- Multi-model edge files are split automatically (the `pre-processing.py` script is no longer needed); `.zip` archives
  and folders are accepted.
- Faster: the metrics of the networks are computed in parallel and the statistical tests are vectorised. The 500
  example networks are analysed in about 3 seconds.
- Plots are drawn in the browser, so PNG export no longer needs Kaleido or Chromium. The PDF report was replaced by
  the tables and the zip archive.
- Corrections (results can differ from version 1.x):
  - **Interaction counts** now count each interaction for both residues of the edge (1.x counted only `NodeId1`) and
    average over all networks, counting 0 where a residue has no interaction of that type (1.x averaged only over the
    networks where it had one).
  - **Mean degree distribution**: networks without residues of degree k count as 0 (1.x averaged only over the
    networks that had degree k).
  - **Multiple chains**: residues are ordered by chain and position and labelled with their chain (1.x sorted by
    position only, so residues with the same number in different chains were mixed up in the plots).
- **New significance analysis.** The paired t-test against the other residues and the chi-square test of the degree
  variation against a Poisson process were replaced by bootstrap statistics (see
  [Bootstrap statistics](#bootstrap-statistics)), because:
  - both tests treated every network as an independent sample, but frames of a trajectory or an ensemble are
    correlated, which produced p-values as small as 10⁻²⁵⁰;
  - their p-values were not corrected for testing hundreds of residues;
  - the Poisson test was two-sided and, since the number of contacts of a residue is limited by packing, it mostly
    flagged residues whose degree varies *less* than a Poisson process (in the example data, 295 of the 296 residues
    with p < 0.05), the opposite of dynamic residues;
  - the paired t-test measures whether a residue has more contacts than average, not whether its contacts change.
- Unchanged: the per-residue metrics, variances, DSD, assortativity and the top hubs give the same values as
  version 1.x.

## Citation, contact and disclosure

If you use SlytheRINs in your research, please cite the preprint above. For issues, suggestions or contributions,
visit the [EvoMol-Lab GitHub](https://github.com/evomol-lab) page.

**Disclosure.** The developer team used generative AI tools for code revision and optimisation, to write parts of
the code (web interface, downloads) and to structure the documentation.
