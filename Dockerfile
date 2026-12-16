FROM python:3.12-slim
WORKDIR /app
COPY app.py savemgr.py ./
ENV DATA_DIR=/data PYTHONDONTWRITEBYTECODE=1
RUN mkdir /data && chown -R 10001:10001 /app /data
USER 10001:10001
EXPOSE 8080
CMD ["python", "app.py"]
