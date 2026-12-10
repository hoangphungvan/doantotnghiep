"""
Bộ dữ liệu chính: cnamuangtoun/resume-job-description-fit (Hugging Face, tiếng Anh, khoảng 8.000 cặp CV–JD).
Nhãn 3 mức: No Fit = 0, Potential Fit = 1, Good Fit = 2 ("phù hợp" khi tính NDCG/Recall/MRR = Good Fit).
Mã CV/JD = 10 ký tự đầu của md5(văn bản), nên cùng một văn bản luôn có cùng mã.

Tải dữ liệu (một lần): python -c "from huggingface_hub import snapshot_download as s; s('cnamuangtoun/resume-job-description-fit', repo_type='dataset', local_dir='data/raw/cnamuangtoun')"
"""
import hashlib
import os
from types import SimpleNamespace

import pandas as pd

import config
from src.extraction import requirement_extractor as R

D = os.path.join(config.DATA_RAW_DIR, "cnamuangtoun")
LAB = {"No Fit": 0, "Potential Fit": 1, "Good Fit": 2}


def sid(text):
    return hashlib.md5(text.encode("utf-8")).hexdigest()[:10]


def load():
    """Hai bảng train/test gốc của bộ, thêm cột cv_id, jd_id, grade."""
    out = {}
    for s in ("train", "test"):
        d = pd.read_csv(os.path.join(D, f"{s}.csv"))
        d["cv_id"], d["jd_id"], d["grade"] = d.resume_text.map(sid), d.job_description_text.map(sid), d.label.map(LAB)
        out[s] = d
    return out


def pairs():
    """Tập cặp dùng cho MỌI phương pháp: gộp train rồi test gốc, bỏ cặp trùng (giữ lần đầu),
    chỉ giữ cặp mà cả CV và JD đều trích xuất được ít nhất một mục (đọc cache, không gọi LLM).
    Trả về (danh sách cặp [cv_id, jd_id, grade], {cv_id: văn bản CV}, {jd_id: văn bản JD})."""
    d, C = load(), R._load()
    ok = lambda t, k: bool((C.get(R._key(t, k)) or {}).get("items"))
    ps, seen, cv, jd = [], set(), {}, {}
    for r in pd.concat([d["train"], d["test"]]).itertuples():
        if (r.cv_id, r.jd_id) not in seen and ok(r.resume_text, "CV") and ok(r.job_description_text, "JD"):
            seen.add((r.cv_id, r.jd_id))
            ps.append(SimpleNamespace(cv_id=r.cv_id, jd_id=r.jd_id, grade=int(r.grade)))
            cv[r.cv_id], jd[r.jd_id] = r.resume_text, r.job_description_text
    return ps, cv, jd


def extracted(cv, jd):
    """Kết quả trích xuất (từ cache) của mọi CV và JD: ({cv_id: ...}, {jd_id: ...})."""
    C = R._load()
    return {k: C[R._key(t, "CV")] for k, t in cv.items()}, {k: C[R._key(t, "JD")] for k, t in jd.items()}
