# SlytheRINs: residue interaction network comparison, web interface + command line.
#
# Image names are fully qualified (docker.io/...) so the same file builds with Docker
# and with Podman, which does not resolve short names by default.
#
#   docker build -t docker.io/evomol/slytherins2:2.0.0 .
#   docker run --rm -p 5070:5070 docker.io/evomol/slytherins2:2.0.0           # web interface
#   docker run --rm -v "$PWD":/data -w /data docker.io/evomol/slytherins2:2.0.0 \
#       python /opt/slytherins/slytherins.py rins/ --outdir results            # command line

ARG PYTHON_IMAGE=docker.io/library/python:3.12-slim

# ---------------------------------------------------------------- build stage
FROM ${PYTHON_IMAGE} AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
COPY requirements.txt /tmp/requirements.txt
RUN /opt/venv/bin/pip install -r /tmp/requirements.txt

# ---------------------------------------------------------------- runtime stage
FROM ${PYTHON_IMAGE}
LABEL org.opencontainers.image.title="SlytheRINs" \
      org.opencontainers.image.description="Compare residue interaction networks (RINs): web interface and command line" \
      org.opencontainers.image.source="https://github.com/evomol-lab/SlytheRINs" \
      org.opencontainers.image.vendor="EvoMol-Lab, BioME, UFRN"
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    SLYTHERINS_HOST=0.0.0.0 \
    SLYTHERINS_PORT=5070 \
    SLYTHERINS_JOBS_DIR=/opt/slytherins/slytherins_jobs
COPY --from=build /opt/venv /opt/venv
WORKDIR /opt/slytherins
COPY slytherins.py SlytheRINsGUI.py DOCUMENTATION.md readme.md ./
COPY templates/ templates/
COPY static/ static/
COPY example_data/ example_data/

# Results of the web interface; mount a host directory here to keep them.
RUN mkdir -p slytherins_jobs && chmod 777 slytherins_jobs
EXPOSE 5070
# Python running as PID 1 ignores SIGTERM; SIGINT stops the Flask server cleanly.
STOPSIGNAL SIGINT
# Absolute path: Apptainer images built from this one (docker://...) ignore WORKDIR.
CMD ["python", "/opt/slytherins/SlytheRINsGUI.py"]
