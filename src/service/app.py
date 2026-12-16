"""
Dịch vụ AI cho backend (FastAPI). Hợp đồng API: docs/api.md.
  POST /score               chấm một cặp (JD, CV) từ tệp gốc PDF/DOCX/TXT -> điểm, mức phù hợp, lời giải thích
  GET  /jd/{jd_id}/ranking  xếp hạng mọi CV đã chấm cho một JD
  GET  /health
JD/CV đã xử lý (cùng mã, cùng nội dung, cùng phiên bản) được đọc lại từ CSDL: không gọi LLM, không mã hóa lại.
Chạy: docker compose up -d db   rồi   uvicorn src.service.app:app --port 8000
"""
import hashlib
import io
import os
import sys
import threading

import psycopg
from fastapi import FastAPI, File, Form, HTTPException, UploadFile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import config
from src.extraction import requirement_extractor as R
from src.inference.req_predict import Scorer
from src.representation.req_graph import EMB_MODEL
from src.service import db

MODEL = os.getenv("MODEL_PATH", os.path.join("models", "req_model.pt"))
DOC_VERSION = f"{R.PROMPT_VERSION}|{config.LLM_MODEL}|{EMB_MODEL}"
MAX_BYTES = 10 * 1024 * 1024

app = FastAPI(title="CV–JD matching AI")
_state = {}
_lock = threading.Lock()                                   # một kết nối CSDL dùng chung cho các luồng của FastAPI
_init = threading.Lock()


def state():
    with _init:
        if not _state:
            _init_state()
    return _state


def _init_state():
    c = db.connect()                                       # nối CSDL trước: lỗi thì _state còn rỗng, lần gọi sau thử lại từ đầu
    sc = Scorer(MODEL)
    _state.update(scorer=sc, mv=hashlib.sha256(open(MODEL, "rb").read()).hexdigest()[:12], emb=sc.emb, db=c)


def conn():
    """Kết nối CSDL còn sống; nối lại nếu CSDL vừa khởi động lại hoặc đã ngắt kết nối nhàn rỗi. Gọi khi đang giữ _lock."""
    try:
        _state["db"].execute("SELECT 1")
    except psycopg.OperationalError:
        _state["db"] = db.connect()
    return _state["db"]


def read_file(name, data):
    """Tệp gốc -> văn bản. PDF dạng ảnh (không có lớp chữ) bị từ chối."""
    ext = os.path.splitext(name or "")[1].lower()
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "tệp lớn hơn 10 MB")
    try:
        if ext == ".pdf":
            import fitz
            with fitz.open(stream=data, filetype="pdf") as d:
                text = "\n".join(p.get_text() for p in d)
        elif ext == ".docx":
            import docx
            from docx.oxml.ns import qn
            body = docx.Document(io.BytesIO(data)).element.body
            text = "\n".join(x for x in ("".join(t.text or "" for t in p.iter(qn("w:t"))) for p in body.iter(qn("w:p"))) if x.strip())
        elif ext == ".txt":
            text = data.decode("utf-8-sig", errors="replace")
        else:
            raise HTTPException(415, f"chỉ nhận .pdf, .docx, .txt (nhận được '{ext or 'không có đuôi'}')")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(422, f"không đọc được tệp {name}: {e}")
    if len(text.strip()) < 50:
        raise HTTPException(422, f"tệp {name} gần như không có chữ (PDF scan?)")
    return text.strip()


def load(kind, ext_id, f: UploadFile | None):
    """-> (extracted, {văn bản mục: vector}, xử_lý_mới). Dùng lại bản trong CSDL nếu cùng nội dung và phiên bản."""
    s = state()
    with _lock:
        old = db.get_doc(conn(), kind, ext_id)
    if f is None:
        if old is None or old[1] != DOC_VERSION:
            raise HTTPException(404, f"{kind} '{ext_id}' chưa có trong CSDL (hoặc đã đổi phiên bản xử lý): cần gửi kèm tệp")
        return old[2], old[3], False
    text = read_file(f.filename, f.file.read())
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if old and old[0] == sha and old[1] == DOC_VERSION:
        return old[2], old[3], False
    ex = R.extract_requirements(text, kind)
    if not ex["items"]:
        raise HTTPException(502, f"không trích xuất được {kind} '{ext_id}' (LLM lỗi hoặc văn bản không có nội dung tuyển dụng/ứng viên)")
    vecs = s["emb"].encode([x["text"] for x in ex["items"]])
    with _lock:
        db.put_doc(conn(), kind, ext_id, sha, DOC_VERSION, f.filename, ex, vecs)
    return ex, dict(zip((x["text"] for x in ex["items"]), vecs)), True


class _DictEmb:
    """Embedder chỉ đọc vector đã có (từ CSDL) cho build_pair_graph."""
    def __init__(self, vec):
        self.vec = vec

    def encode(self, texts):
        import numpy as np
        return np.stack([self.vec[t] for t in texts])


@app.get("/health")
def health():
    s = state()
    return {"status": "ok", "model_version": s["mv"], "doc_version": DOC_VERSION}


@app.post("/score")
def score(jd_id: str = Form(...), cv_id: str = Form(...), jd_file: UploadFile | None = File(None), cv_file: UploadFile | None = File(None)):
    s = state()
    jd, jv, new_jd = load("JD", jd_id, jd_file)
    cv, cvv, new_cv = load("CV", cv_id, cv_file)
    with _lock:
        hit = None if (new_jd or new_cv) else db.get_score(conn(), jd_id, cv_id, s["mv"])
    if hit:
        sc, lv, ex = hit
    else:
        r = s["scorer"].predict(jd, cv, emb=_DictEmb(jv | cvv))
        sc, lv, ex = r["score"], r["level"], r["explanation"]
        with _lock:
            db.put_score(conn(), jd_id, cv_id, s["mv"], sc, lv, ex)
    return {"jd_id": jd_id, "cv_id": cv_id, "score": round(float(sc), 4), "level": int(lv), "level_name": config.GRADE_LABELS[int(lv)],
            "explanation": ex, "model_version": s["mv"], "cached": hit is not None,
            "reused": {"jd": not new_jd, "cv": not new_cv}}


@app.get("/jd/{jd_id}/ranking")
def jd_ranking(jd_id: str):
    s = state()
    with _lock:
        rows = db.ranking(conn(), jd_id, s["mv"])
    return {"jd_id": jd_id, "model_version": s["mv"],
            "ranking": [{"rank": i + 1, "cv_id": c, "score": round(float(sc), 4), "level": int(lv), "level_name": config.GRADE_LABELS[int(lv)], "summary": sm}
                        for i, (c, sc, lv, sm) in enumerate(rows)]}
