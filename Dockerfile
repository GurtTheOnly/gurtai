FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    wget \
    build-essential \
    cmake \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN CMAKE_ARGS="-DLLAMA_BLAS=OFF" \
    pip install --no-cache-dir llama-cpp-python --force-reinstall

COPY . .

RUN chmod +x download-model.sh

ENV GURTAI_MODEL_PATH=/app/gurtai.gguf
ENV GURTAI_HOST=0.0.0.0
ENV GURTAI_PORT=8080

EXPOSE 8080

CMD ["sh", "-c", "uvicorn server:app --host $GURTAI_HOST --port $GURTAI_PORT"]
