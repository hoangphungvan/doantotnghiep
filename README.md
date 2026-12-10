# Đánh giá mức phù hợp CV – JD bằng đồ thị mức yêu cầu

Đầu vào: một cặp (JD, CV). Đầu ra: **điểm**, **mức phù hợp** (0 Không phù hợp / 1 Có tiềm năng / 2 Phù hợp, giống nhãn của bộ dữ liệu) và **lời giải thích** theo từng yêu cầu của JD. Xếp hạng nhiều CV cho một JD = sắp xếp điểm của từng cặp; thêm CV mới chỉ cần chấm cặp mới.

## Pipeline

1. **Trích xuất** (LLM Gemini, có cache): JD → danh sách yêu cầu (loại, bắt buộc/ưu tiên, số năm), cấp độ, tổng số năm; CV → danh sách mục ứng viên có. `src/extraction/requirement_extractor.py`
2. **Biểu diễn**: mỗi mục mã hóa bằng BGE-M3; đồ thị mỗi cặp nối yêu cầu JD với top-3 mục CV cùng loại. `src/representation/req_graph.py`
3. **Mô hình** (`src/modeling/req_model.py`): điểm cạnh (cosine + MLP) → max theo yêu cầu → trọng số attention → điểm cặp, trừ phạt khi cấp độ/số năm thấp hơn JD. Huấn luyện RankNet theo JD (`src/modeling/train_req.py`).
4. **Đầu ra** (`src/inference/req_predict.py`): điểm → mức phù hợp qua 2 ngưỡng cố định chọn trên validation; lời giải thích = yêu cầu đã/chưa đáp ứng, mục CV làm bằng chứng, khoảng thiếu cấp độ/số năm.

## Dữ liệu

| Bộ | Dùng để | Ở đâu |
|---|---|---|
| resume-job-description-fit (7.993 cặp, nhãn No/Potential/Good Fit) | Bộ chính: huấn luyện và đánh giá, 5 fold chia theo JD | HuggingFace `cnamuangtoun/resume-job-description-fit` → `data/raw/cnamuangtoun/` |
| Vanetik–Kogan (30 CV × 5 vị trí, 2 người xếp hạng) | Kiểm thử ngoài | GitHub `NataliaVanetik/vacancy-resume-matching-dataset` |
| Djinni (CV thật tiếng Anh), snehaanbhawal | Kiểm thử thiên kiến theo tên (thiết kế Wilson & Caliskan) | HuggingFace `lang-uk/...`, Kaggle |

Kết quả trích xuất LLM và LLM chấm điểm đã có trong `data/cache/` nên chạy thực nghiệm không cần khóa API.

## Chạy

Thực nghiệm đầy đủ chạy trên Kaggle: `notebooks/kaggle_rjf.ipynb` (một ô cho mỗi khối của pipeline). Trên máy:

```bash
pip install -r requirements.txt
python -X utf8 src/modeling/train_req.py --seeds 5          # mô hình chính, 5 seed × 5 fold -> report/results/rjf_req.csv
python -X utf8 src/modeling/train_req.py --final            # mô hình dùng để chấm cặp mới -> models/req_model.pt
python -X utf8 src/inference/req_predict.py examples/jd_example.txt examples/cv_example.txt
python -X utf8 experiments/eval_main.py                      # bảng kết quả và kiểm định (sau khi có điểm các baseline)
```

Gọi LLM (cần `.env` với `LLM_API_KEY=<khóa Gemini>`): `src/data_collection/extract_rjf.py` (trích xuất cho bộ chính; `--old` cho phương pháp nền cũ).

## Cấu trúc

```
config.py
src/data_collection/   rjf.py (nạp cặp và nhãn), extract_rjf.py (gọi LLM trích xuất)
src/extraction/        trích xuất mức yêu cầu (mới) và 6 nhóm thực thể (phương pháp nền cũ)
src/representation/    req_graph.py (đồ thị mức yêu cầu); embedding_generator.py, graph_builder.py (đồ thị 14 nút cũ)
src/modeling/          req_model.py, train_req.py (mô hình chính); train_old.py (GCN 14 nút + Hybrid);
                       train_confit.py, train_bilstm.py (baseline có huấn luyện); train_vk.py (Vanetik–Kogan)
src/evaluation/        metrics.py, calibrate_thresholds.py (2 ngưỡng 3 mức), static_baselines.py, stats.py (bootstrap, Holm)
src/inference/         req_predict.py (chấm một cặp: điểm, mức, lời giải thích)
experiments/           baseline cross-encoder / LLM, bảng kết quả, ablation, Vanetik–Kogan, thiên kiến, đánh giá trích xuất và giải thích
notebooks/             kaggle_rjf.ipynb
report/                mã dựng báo cáo và sơ đồ (không commit)
```
