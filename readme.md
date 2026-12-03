![SlytheRINs-logo](SlytheRINs-logo.svg)

# SlytheRINs: A tool for analyzing and comparing protein Residue Interaction Networks (RINs)
[https://doi.org/10.64898/2026.02.26.708270](https://doi.org/10.64898/2026.02.26.708270)

Laura Bradaschia Shimohara<sup>1</sup>, Matheus Epífane de Assunção<sup>2</sup>, Marília V. A. de Almeida<sup>1</sup>, Ândrea Kelly Ribeiro dos Santos<sup>2,3</sup>, Umberto Laino Fulco<sup>4</sup>, Ivanovitch Silva<sup>5</sup>, Gustavo Antônio de Souza<sup>1,6</sup>, Diego Marques Coelho<sup>6</sup>, Gilderlanio Santana de Araújo<sup>2,3</sup> and João Paulo M. S. Lima<sup>1,6</sup>.

<sup>1</sup>Programa de Pós-graduação em Bioinformática (PPg-Bioinfo), Instituto Metrópole Digital (IMD), Universidade Federal do Rio Grande do Norte (UFRN), Natal, RN, 59078-900, Brazil.
<sup>2</sup>Programa de Pós-graduação em Genética e Biologia Molecular (PPGBM), Instituto de Ciências Biológicas (ICB), Universidade Federal do Pará (UFPA). Laboratório de Genética Humana e Médica (LGHM), ICB, UFPA.
<sup>3</sup>Programa de Pós-graduação em Genética e Biologia Molecular (PPGBM), Instituto de Ciências Biológicas (ICB), Universidade Federal do Pará (UFPA). Laboratório de Bioinformática e Ciências de Dados (LBCD), ICB, UFPA.
<sup>4</sup>Departamento de Biofísica e Farmacologia, Universidade Federal do Rio Grande do Norte, 59072-970 Natal-RN, Brazil.
<sup>5</sup>Department of Computer Engineering and Automation. Federal University of Rio Grande do Norte (UFRN).
<sup>6</sup>Bioinformatics Multidisciplinary Environment (BioME), Digital Metropolis Institute (IMD), Universidade Federal do Rio Grande do Norte (UFRN), Natal, RN, 59078-900, Brazil.

## Overview

SlytheRINs compares residue interaction networks (RINs) of the same protein, such as the models of an NMR ensemble,
the frames of a molecular dynamics trajectory or normal-mode conformations, and shows how each residue's
connectivity, centrality and chemical interactions change from one network to the next. It reads the edge files
written by [RING](https://ring.biocomputingup.it/) and by [Sauron](https://github.com/jpmslima/sauron), the
EvoMol-Lab RIN calculator (still under benchmark testing).

Version 2 has a web interface shared with The Room of Conformations and Sauron, and a command-line program.

## Quick start

```bash
pip install -r requirements.txt
python SlytheRINsGUI.py                      # web interface: http://127.0.0.1:5070
python slytherins.py rins/ --outdir results  # command line
```

Container:

```bash
docker build -t docker.io/evomol/slytherins2:2.0.0 .
docker run --rm -p 5070:5070 docker.io/evomol/slytherins2:2.0.0
```

The web interface includes example data: 500 RING networks of conformations of one protein.

## Documentation

See [DOCUMENTATION.md](DOCUMENTATION.md) (also in the **Documentation** tab of the web interface): input formats,
every chart and statistical test, output files, and what changed in version 2.

## Citation

If you use SlytheRINs in your research, please cite the preprint above. Developed by the
[EvoMol-Lab](https://github.com/evomol-lab), BioME, UFRN, Brazil.
