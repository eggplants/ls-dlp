FROM python:3.14-slim@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0 AS builder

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

FROM al3xos/python-distroless:3.14-debian13@sha256:32d8e05f2dc213414db01682cbcfe323c7fc921b8ceb4af42bb4fcc008d519c5
COPY --from=builder /opt/venv /opt/venv
COPY --from=ffmpeg /ffmpeg /ffprobe /usr/local/bin/
ENV PYTHONPATH="/opt/venv/lib/python3.14/site-packages" \
    PATH="/opt/venv/bin:/usr/local/bin:/usr/bin:/bin"

ENTRYPOINT ["python", "/opt/venv/bin/ls-dlp"]
