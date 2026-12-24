# Small runtime image: Alpine + pip wheels only. No LibreOffice.
# Legacy .doc still parses via the built-in OLE text fallback.
# DaoCloud mirror avoids Docker Hub 403s on the 165 host.
FROM docker.m.daocloud.io/library/python:3.12-alpine AS builder

WORKDIR /src
ARG PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple
ENV PIP_INDEX_URL=${PIP_INDEX_URL} \
    PIP_TRUSTED_HOST=mirrors.aliyun.com
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY schemas ./schemas

RUN pip install --no-cache-dir --prefix=/install .


FROM docker.m.daocloud.io/library/python:3.12-alpine

RUN apk add --no-cache ca-certificates tzdata

ENV TZ=Asia/Shanghai \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

COPY --from=builder /install /usr/local
COPY deploy/configs /app

WORKDIR /app
EXPOSE 8765 8766
ENTRYPOINT ["contractpack"]
CMD ["--config", "/app/contractpack.toml", "observe", "ui", "--out", "/data/output", "--host", "0.0.0.0", "--port", "8766", "--api-port", "8765", "--no-open"]
