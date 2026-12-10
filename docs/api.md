# API dịch vụ AI chấm mức phù hợp CV – JD

Dịch vụ: `src/service/app.py` (FastAPI). Địa chỉ mặc định `http://localhost:8000`. Tài liệu tương tác tự sinh: `http://localhost:8000/docs`.

## Phân vai

- **Backend** cấp mã `jd_id`, `cv_id` (chuỗi bất kỳ, duy nhất trong hệ thống), lưu tin tuyển dụng, ứng viên, hồ sơ ứng tuyển và kết quả nhận về để hiển thị.
- **AI** tự kiểm tra JD/CV đã xử lý chưa: cùng mã + cùng nội dung tệp (băm SHA-256 của văn bản) + cùng phiên bản xử lý → đọc lại kết quả trích xuất và vector từ CSDL, không gọi LLM và không mã hóa lại. Cặp đã chấm với cùng phiên bản mô hình → trả lại điểm đã lưu.
- CSDL PostgreSQL + pgvector dùng chung, nhưng các bảng `doc`, `item`, `score` **chỉ AI ghi**; backend không đọc/ghi trực tiếp, chỉ gọi API.

## `POST /score` — chấm một cặp (JD, CV)

`multipart/form-data`:

| Trường | Bắt buộc | Mô tả |
|---|---|---|
| `jd_id` | có | mã JD do backend cấp |
| `cv_id` | có | mã CV do backend cấp |
| `jd_file` | không* | tệp JD gốc: `.pdf`, `.docx`, `.txt`, tối đa 10 MB |
| `cv_file` | không* | tệp CV gốc, như trên |

\* Gửi tệp ở lần đầu một JD/CV xuất hiện (hoặc khi nội dung đổi). Các lần sau có thể chỉ gửi mã; gửi lại tệp cũng được (AI so băm, không xử lý lại nếu nội dung không đổi).

Luồng điển hình:
1. JD mới, ứng viên đầu tiên: gửi `jd_id`, `jd_file`, `cv_id`, `cv_file`.
2. Ứng viên tiếp theo cho cùng JD: gửi `jd_id` (không cần `jd_file`), `cv_id`, `cv_file` mới.

Ví dụ:
```bash
curl -F jd_id=JD001 -F jd_file=@jd.pdf -F cv_id=CV001 -F cv_file=@cv.docx http://localhost:8000/score
curl -F jd_id=JD001 -F cv_id=CV002 -F cv_file=@cv2.pdf http://localhost:8000/score
```

Trả về `200`:
```json
{
  "jd_id": "JD001",
  "cv_id": "CV002",
  "score": 0.4213,
  "level": 2,
  "level_name": "Phù hợp (Good Fit)",
  "explanation": {
    "summary": "Đáp ứng 5/6 yêu cầu (3/3 yêu cầu bắt buộc). Chưa đáp ứng: Docker.",
    "requirements": [
      {"requirement": "Python", "type": "hard_skill", "required": true, "weight": 0.21,
       "coverage": 0.93, "met": true, "evidence": "Python (3 năm)"}
    ],
    "gaps": ["thiếu khoảng 1 năm kinh nghiệm"]
  },
  "model_version": "3f9a1c0b7d2e",
  "cached": false,
  "reused": {"jd": true, "cv": false}
}
```

- `score`: số thực, càng cao càng phù hợp; chỉ dùng để **so sánh các CV của cùng một JD** (xếp hạng). Không phải xác suất hay phần trăm.
- `level`: 0 Không phù hợp (No Fit), 1 Có tiềm năng (Potential Fit), 2 Phù hợp (Good Fit) — từ 2 ngưỡng cố định, nên thêm CV mới không làm đổi mức của CV cũ.
- `explanation.requirements`: mỗi yêu cầu của JD — `weight` (mức quan trọng mô hình gán), `coverage` (0–1), `met` (đã đáp ứng), `evidence` (mục CV khớp nhất, `null` nếu không có).
- `cached`: điểm lấy từ CSDL; `reused`: JD/CV dùng lại kết quả xử lý cũ.

Lỗi (`{"detail": "..."}`):

| Mã | Khi nào |
|---|---|
| 404 | chỉ gửi mã nhưng JD/CV chưa có trong CSDL → gửi kèm tệp |
| 413 | tệp > 10 MB |
| 415 | đuôi tệp không phải `.pdf`/`.docx`/`.txt` |
| 422 | không đọc được tệp, hoặc tệp gần như không có chữ (PDF dạng ảnh scan) |
| 502 | LLM trích xuất lỗi hoặc không trích được mục nào → thử lại sau |

Thời gian: lần đầu một JD/CV xuất hiện cần gọi LLM (khoảng 5–20 giây); dùng lại từ CSDL thì dưới 1 giây.

## `GET /jd/{jd_id}/ranking` — xếp hạng các CV đã chấm cho một JD

```json
{"jd_id": "JD001", "model_version": "3f9a1c0b7d2e",
 "ranking": [{"rank": 1, "cv_id": "CV002", "score": 0.4213, "level": 2, "level_name": "Phù hợp (Good Fit)", "summary": "Đáp ứng 5/6 yêu cầu ..."}]}
```

## `GET /health`

`{"status": "ok", "model_version": "...", "doc_version": "..."}`

## Chạy

```bash
docker compose up -d db                       # PostgreSQL + pgvector
pip install -r requirements.txt
# .env: LLM_API_KEY=<khóa Gemini>; tùy chọn DATABASE_URL, MODEL_PATH (mặc định models/req_model.pt)
uvicorn src.service.app:app --port 8000
```
