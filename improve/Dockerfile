FROM python:3.11.18-slim-bookworm@sha256:868a6a1e674d0095a1d8b8c1521a647d7fe811ce10f30a25cad6ab056e921411 AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/opt/af
WORKDIR /opt/af

FROM base AS compiler
RUN apt-get update && apt-get install -y --no-install-recommends g++=4:12.2.0-3 && rm -rf /var/lib/apt/lists/*
COPY TMalign.cpp .
RUN echo "c68bb4ddc4f6162b2aa53fafb53ed8007eb3f24c21e62ced18a93604742fb013  TMalign.cpp" | sha256sum -c - \
    && g++ -O3 -static -o /TMalign TMalign.cpp && head -n 13 TMalign.cpp > /NOTICE

FROM base AS data
COPY evaluator/__init__.py evaluator/cases.py ./evaluator/
COPY install_dev.py dev.tar.gz ./
RUN python install_dev.py /data/dev

FROM base AS development
RUN apt-get update && apt-get install -y --no-install-recommends tmux=3.3a-3 asciinema=2.2.0-1 \
    && rm -rf /var/lib/apt/lists/* && useradd -m -u 10001 contestant
COPY runner/requirements.txt .
RUN python -m pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.txt
COPY --from=compiler /TMalign /usr/local/bin/TMalign
COPY --from=compiler /NOTICE /usr/local/share/TMalign-NOTICE
COPY --from=data /data/dev /data/dev
COPY evaluator/ ./evaluator/
COPY feedback.py finish.py improve_contract.py rules.py base.json LICENSE.md ATTRIBUTION.md ./
COPY history.py history.json /opt/af/
COPY base/ /opt/base/
WORKDIR /app
RUN cp -a /opt/base /app/repo && mkdir -p /app/repo/tests /app/proposal \
    && chown -R contestant:contestant /app/repo /app/proposal
