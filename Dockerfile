# Dịch vụ AI chấm cặp (JD, CV). Dựng: docker build -t ai-service .   Biến môi trường: LLM_API_KEY, DATABASE_URL
FROM python:3.12-slim
WORKDIR /app
COPY requirements-service.txt .
RUN pip install --no-cache-dir -r requirements-service.txt
# tải sẵn BGE-M3 (khoảng 2,3 GB) vào ảnh để lần chấm đầu không phải chờ
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-m3')"
COPY config.py .
COPY src src
COPY models models
RUN mkdir -p data/cache
EXPOSE 8000
CMD ["uvicorn", "src.service.app:app", "--host", "0.0.0.0", "--port", "8000"]
