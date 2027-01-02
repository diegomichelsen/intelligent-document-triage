FROM python:3.12-slim

# OCR: Tesseract com o idioma português.
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-por \
 && rm -rf /var/lib/apt/lists/*

ENV OMP_THREAD_LIMIT=1
WORKDIR /app

# Dependências primeiro: se só o código mudar, o Docker reaproveita esta camada.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ ./src/

# A entrada larga o root antes de subir a API (veja o arquivo).
COPY scripts/entrada_docker.py ./scripts/entrada_docker.py

EXPOSE 8000
ENTRYPOINT ["python", "scripts/entrada_docker.py"]
CMD ["uvicorn", "src.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
