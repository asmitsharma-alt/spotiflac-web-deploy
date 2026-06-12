FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV DATA_DIR=/data/spotiflac

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml README.md MANIFEST.in requirements.txt ./
COPY SpotiFLAC ./SpotiFLAC

RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -e .

RUN mkdir -p /data/spotiflac

EXPOSE 8000

CMD ["uvicorn", "SpotiFLAC.web.api:app", "--host", "0.0.0.0", "--port", "8000"]
