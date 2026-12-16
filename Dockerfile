FROM python:3.12-slim
ARG GARLIC_REV=a29b27a979acc48f63553a73314a83e26f38cbbf
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/* \
    && git init /opt/GarlicTransfer \
    && git -C /opt/GarlicTransfer remote add origin https://github.com/earthonion/GarlicTransfer.git \
    && git -C /opt/GarlicTransfer fetch --depth=1 origin "$GARLIC_REV" \
    && git -C /opt/GarlicTransfer checkout --detach FETCH_HEAD \
    && test "$(git -C /opt/GarlicTransfer rev-parse HEAD)" = "$GARLIC_REV" \
    && pip install --no-cache-dir -r /opt/GarlicTransfer/requirements.txt
WORKDIR /app
COPY app.py savemgr.py garlic_backend.py ./
ENV DATA_DIR=/data GARLIC_ROOT=/opt/GarlicTransfer PYTHONDONTWRITEBYTECODE=1
RUN python -m py_compile app.py savemgr.py garlic_backend.py && mkdir /data && chown -R 10001:10001 /app /data
USER 10001:10001
EXPOSE 8085
CMD ["python", "app.py"]
