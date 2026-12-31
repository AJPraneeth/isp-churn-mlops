FROM ghcr.io/astral-sh/uv:0.9.8 AS uv

FROM python:3.13.14-slim AS base
WORKDIR /opt/program
COPY pyproject.toml uv.lock ./
# uv and the optional CA bundle (PROJECT_CA_BUNDLE in the scripts) are mounted for this step only,
# so neither is in the final image.
RUN --mount=from=uv,source=/uv,target=/bin/uv --mount=type=secret,id=ca \
    if [ -f /run/secrets/ca ]; then export SSL_CERT_FILE=/run/secrets/ca; fi; \
    UV_PROJECT_ENVIRONMENT=/opt/venv uv sync --locked --no-dev --no-cache --compile-bytecode \
    --no-python-downloads --python /usr/local/bin/python3
ENV PATH="/opt/venv/bin:$PATH"
ENV PYTHONUNBUFFERED=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1

FROM base AS training
COPY ml/features.py ml/dataset.py ml/train.py ml/evaluate.py ./
ENV PROJECT_DATA_DIR=/opt/ml/input/data/train PROJECT_MODEL_DIR=/opt/ml/model
ENTRYPOINT ["python", "train.py"]

FROM base AS serving
COPY ml/features.py ml/serve.py ./
EXPOSE 8080
ENTRYPOINT ["python", "serve.py"]
CMD ["serve"]
