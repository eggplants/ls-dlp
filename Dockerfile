FROM python:3.14-slim@sha256:930e1abba7c4e8f96ed93e8012c35d174d7732752731bbd5e8e757d7ec6f3966 AS builder

ARG VERSION
ENV VERSION=${VERSION:-master}

RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*
RUN python -m venv /opt/venv
RUN /opt/venv/bin/pip install --no-cache-dir \
    "git+https://github.com/eggplants/ls-dlp@${VERSION}" \
    deno

FROM mwader/static-ffmpeg:9.1-1@sha256:52d9dd0ea1d6521e6205634f27bb187860b1c5a4bb8f7f1279aded27184ae138 AS ffmpeg

FROM al3xos/python-distroless:3.14-debian13@sha256:50cd18df84d641ef78a2ad67d3aa0744ba726ff3c8e401f7b8d5bf8a4587e606
COPY --from=builder /opt/venv /opt/venv
COPY --from=ffmpeg /ffmpeg /ffprobe /usr/local/bin/
ENV PYTHONPATH="/opt/venv/lib/python3.14/site-packages" \
    PATH="/opt/venv/bin:/usr/local/bin:/usr/bin:/bin"

ENTRYPOINT ["python", "/opt/venv/bin/ls-dlp"]
