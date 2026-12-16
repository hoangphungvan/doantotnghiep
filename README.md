# Xây dựng hệ thống tuyển dụng thông minh dựa trên mô hình lai Semantic Embedding và Graph Neural Networks — phần AI

Repo này là **phần AI** của đồ án tốt nghiệp: chấm mức phù hợp giữa một CV và một JD, kèm lời giải thích.
Backend và giao diện nằm ở repo riêng của nhóm. Backend gọi dịch vụ AI qua HTTP (`docs/api.md`).

- **Đầu vào:** một cặp (JD, CV), tệp PDF / DOCX / TXT.
- **Đầu ra:** **điểm** (số thực, càng cao càng phù hợp), **mức phù hợp** (0 Không phù hợp / 1 Có tiềm năng / 2 Phù hợp) và **lời giải thích** theo từng yêu cầu của JD (đã/chưa đáp ứng, mục nào trong CV là bằng chứng, thiếu cấp độ/số năm).
- Xếp hạng nhiều CV cho một JD = sắp xếp điểm của từng cặp; thêm CV mới chỉ cần chấm cặp mới.

## Cách hoạt động

```
tệp JD, CV ─► đọc văn bản ─► LLM Gemini trích xuất ─► BGE-M3 mã hóa ─► đồ thị mức yêu cầu ─► GNN ─► điểm ─► 2 ngưỡng ─► mức + lời giải thích
```

| Bước | Làm gì | Mã nguồn |
|---|---|---|
| Trích xuất | JD → danh sách yêu cầu (loại, bắt buộc/ưu tiên, số năm), cấp độ, tổng số năm; CV → các mục ứng viên có. Kết quả lưu cache, mỗi văn bản chỉ gọi LLM một lần | `src/extraction/requirement_extractor.py` |
| Biểu diễn | Mỗi yêu cầu/mục mã hóa bằng BGE-M3 (1024 chiều). Đồ thị dị thể: mỗi yêu cầu JD nối với 3 mục CV cùng loại gần nhất (cosine); 4 nút cấp độ/số năm | `src/representation/req_graph.py` |
| Mô hình | 1 lớp GATv2 có cổng → điểm cạnh → độ phủ của từng yêu cầu → trọng số attention → điểm cặp, trừ phạt khi CV thiếu cấp độ/số năm | `src/modeling/req_model.py` |
| Huấn luyện | RankNet theo JD + thành phần theo mức; 5 fold chia theo JD, dừng sớm trên validation | `src/modeling/train_req.py` |
| Phân mức, giải thích | 2 ngưỡng cố định chọn trên validation (tối đa macro-F1); lời giải thích lấy từ trọng số và điểm cạnh của chính mô hình | `src/evaluation/calibrate_thresholds.py`, `src/inference/req_predict.py` |
| Dịch vụ | FastAPI + PostgreSQL/pgvector; JD/CV đã xử lý được dùng lại, không gọi LLM lại | `src/service/app.py`, `src/service/db.py` |

## Kết quả (resume-job-description-fit, 143 JD đánh giá, 5 seed × 5 fold chia theo JD)

| Phương pháp | NDCG@10 |
|---|---|
| **Mô hình chính (đồ thị mức yêu cầu)** | **0,795 ± 0,006** |
| Phương pháp nền cũ: GCN 14 nút / Hybrid | 0,801 / 0,795 |
| BiLSTM siamese / ConFit | 0,779 / 0,767 |
| LLM chấm điểm (Gemini Flash-Lite) / SBERT BGE-M3 | 0,755 / 0,754 |
| BM25 / TF-IDF / MaxSim / Cross-encoder | 0,744 / 0,740 / 0,734 / 0,706 |

Mô hình chính hơn có ý nghĩa thống kê các phương pháp không học (MaxSim, SBERT, cross-encoder, LLM, BM25, TF-IDF; bootstrap ghép cặp, hiệu chỉnh Holm) và **tương đương** phương pháp nền cũ (khác biệt không có ý nghĩa), nhưng thêm được lời giải thích theo từng yêu cầu. Phân mức 3 mức: độ chính xác 0,492, QWK 0,305, macro-F1 0,434. Chi tiết: báo cáo, Chương 2; mã và kết quả chạy đầy đủ: https://www.kaggle.com/code/phngvnhong/notebook7a8ad0bff4. `models/req_model.pt` (phiên bản `476a8d0bdd0a`) được huấn luyện cùng cấu hình ở một lần chạy trước.

## Chạy

### Trên Kaggle (khuyên dùng)
`notebooks/kaggle_rjf.ipynb`: toàn bộ thực nghiệm (mô hình chính, baseline, ablation, kiểm thử ngoài), mỗi khối một ô; tự tải dữ liệu từ Hugging Face. Bật Internet; khóa Gemini (nếu cần gọi LLM) đặt trong *Add-ons → Secrets* với tên `LLM_API_KEY`.

### Trên máy
```bash
pip install -r requirements.txt
# dữ liệu: tải https://huggingface.co/datasets/cnamuangtoun/resume-job-description-fit vào data/raw/cnamuangtoun/
python -X utf8 src/modeling/train_req.py --seeds 5     # 5 seed × 5 fold -> report/results/rjf_req.csv
python -X utf8 src/modeling/train_req.py --final       # mô hình chấm cặp mới -> models/req_model.pt
python -X utf8 src/inference/req_predict.py examples/jd_example.txt examples/cv_example.txt
python -X utf8 experiments/eval_main.py                 # bảng kết quả và kiểm định (cần điểm các baseline)
```
- Kết quả trích xuất LLM của bộ dữ liệu đã có trong `data/cache/req_cache.json`, nên huấn luyện và đánh giá **không cần khóa API**. Vector BGE-M3 tự tính lại ở lần chạy đầu (vài phút trên GPU) rồi lưu vào `data/cache/`.
- `models/req_model.pt` (mô hình dịch vụ AI đang dùng) đã có trong repo; lệnh `--final` ở trên sẽ huấn luyện lại và ghi đè tệp này.
- Gọi LLM cho văn bản mới cần tệp `.env`: `LLM_API_KEY=<khóa Gemini>` (không commit tệp này).

### Dịch vụ AI cho backend
```bash
docker compose up -d db                                  # PostgreSQL 17 + pgvector
uvicorn src.service.app:app --port 8000                  # cần models/req_model.pt và .env
```
Trên máy chủ, chạy cả dịch vụ AI và CSDL bằng Docker (khoảng 4 GB RAM; ảnh đã gồm BGE-M3; tự bật lại khi máy khởi động lại). Tạo `.env` có dòng `LLM_API_KEY=<khóa Gemini>`, rồi:
```bash
docker compose up -d --build
```
API chưa có xác thực: chỉ mở cổng 8000 cho địa chỉ IP của backend.
API: `POST /score` (chấm một cặp từ tệp gốc), `GET /jd/{jd_id}/ranking` (xếp hạng CV đã chấm của một JD), `GET /health`. Mô tả đầy đủ và ví dụ: `docs/api.md`; tài liệu tương tác: `http://localhost:8000/docs`.

## Dữ liệu

| Bộ | Dùng để | Nguồn |
|---|---|---|
| resume-job-description-fit (7.993 cặp, nhãn No / Potential / Good Fit) | Bộ chính: huấn luyện và đánh giá | Hugging Face `cnamuangtoun/resume-job-description-fit` |
| Vanetik–Kogan (30 CV × 5 vị trí, 2 người xếp hạng) | Kiểm thử ngoài | GitHub `NataliaVanetik/vacancy-resume-matching-dataset` |
| Djinni, snehaanbhawal | Kiểm thử thiên kiến theo tên ứng viên | Hugging Face `lang-uk/...`, Kaggle |

## Cấu trúc

```
config.py              cấu hình chung (mô hình LLM, nhãn 3 mức, thư mục)
src/data_collection/   rjf.py (nạp cặp và nhãn), extract_rjf.py (gọi LLM trích xuất hàng loạt)
src/extraction/        requirement_extractor.py (mô hình chính); entity_extractor.py (gọi LLM; 6 nhóm thực thể của phương pháp nền cũ)
src/representation/    req_graph.py (đồ thị mức yêu cầu); embedding_generator.py, graph_builder.py (đồ thị 14 nút cũ)
src/modeling/          req_model.py, train_req.py (mô hình chính); train_old.py (GCN 14 nút, Hybrid);
                       train_confit.py, train_bilstm.py (baseline có huấn luyện); train_vk.py (Vanetik–Kogan)
src/evaluation/        metrics.py, calibrate_thresholds.py, static_baselines.py, stats.py (bootstrap, Holm)
src/inference/         req_predict.py (chấm một cặp: điểm, mức, lời giải thích)
src/service/           app.py (FastAPI), db.py (PostgreSQL + pgvector)
experiments/           baseline cross-encoder / LLM, bảng kết quả, ablation, Vanetik–Kogan, thiên kiến, đánh giá trích xuất và giải thích
tests/                 kiểm thử (pytest)
docs/api.md            hợp đồng API với backend
notebooks/             kaggle_rjf.ipynb
```
