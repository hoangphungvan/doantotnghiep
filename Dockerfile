FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Cài PyTorch bản CPU (nhẹ) + huggingface_hub (gọi BGE-M3 qua API để chạy vừa 512MB RAM của Render Free)
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch && \
    pip install --no-cache-dir \
        torch-geometric>=2.4.0 \
        huggingface_hub>=0.27.0 \
        openai>=1.0.0 \
        python-dotenv>=1.0.0 \
        PyMuPDF>=1.23.0 \
        python-docx>=1.1.0 \
        numpy>=1.24.0 \
        scikit-learn>=1.3.0 \
        fastapi>=0.110 \
        "uvicorn[standard]>=0.29" \
        python-multipart>=0.0.9 \
        "psycopg[binary]>=3.1" \
        pgvector>=0.3

# Copy mã nguồn và mô hình đã huấn luyện
COPY config.py ./
COPY src ./src
COPY models ./models

RUN mkdir -p /app/data/cache

EXPOSE 8000

CMD ["sh", "-c", "uvicorn src.service.app:app --host 0.0.0.0 --port ${PORT:-8000}"]
