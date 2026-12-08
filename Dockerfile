# --- Stage 1: build web UI ---
ARG REGISTRY=docker.io/library
FROM ${REGISTRY}/node:22.12.0-bookworm-slim AS webui
WORKDIR /build
COPY squillachat-webui/package.json squillachat-webui/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY squillachat-webui/ ./
RUN npm run build

# --- Stage 2: python runtime ---
FROM ${REGISTRY}/python:3.13-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SQUILLACHAT_DATA_DIR=/var/lib/squillachat \
    SQUILLACHAT_STATIC_DIR=/app/src/squillachat/gateway/static

ARG PIP_INDEX=https://pypi.org/simple
# Install trimmed Python dependencies (no --extra recommended, no Git LFS, no build tools)
COPY pyproject.toml /tmp/app/
COPY src/ /tmp/app/src/
RUN pip install --no-cache-dir --index-url ${PIP_INDEX} /tmp/app && rm -rf /tmp/app

# Copy Stage 1 static build output into the package static dir (path resolved at runtime)
RUN python -c "import squillachat, pathlib; p = pathlib.Path(squillachat.__file__).parent / 'gateway' / 'static' / 'dist'; p.mkdir(parents=True, exist_ok=True); print(p)"
COPY --from=webui /build/dist/ /app/static-dist/
RUN python - <<'EOF'
import squillachat, pathlib, shutil
target = pathlib.Path(squillachat.__file__).parent / "gateway" / "static" / "dist"
shutil.copytree("/app/static-dist", target, dirs_exist_ok=True)
print("static installed to", target)
EOF
RUN rm -rf /app/static-dist

RUN mkdir -p /var/lib/squillachat /etc/squillachat && chown -R 1000:1000 /var/lib/squillachat /etc/squillachat
USER 1000:1000
EXPOSE 18791
CMD ["squillachat-gateway", "--host", "0.0.0.0", "--port", "18791"]
