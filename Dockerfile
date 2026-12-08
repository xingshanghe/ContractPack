# ContractPack server image with optional full .doc conversion (LibreOffice).
# Default pip install of the library does NOT require LibreOffice.
FROM python:3.12-slim-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libreoffice-writer-nogui \
        fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY schemas ./schemas

RUN pip install --no-cache-dir .

# Example (mount local workspace):
#   docker build -t contractpack .
#   docker run --rm -v "$PWD/workspace:/data" contractpack \
#     contractpack run /data/input/合同.doc --out /data/output/job --no-model
ENTRYPOINT ["contractpack"]
