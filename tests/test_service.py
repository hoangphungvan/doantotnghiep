"""
Kiểm thử dịch vụ AI (src/service) với PostgreSQL thật: cơ sở dữ liệu riêng cjm_test (tạo mới mỗi lần chạy).
LLM được thay bằng kết quả trích xuất có sẵn của resume-job-fit (không gọi API); mô hình là ReqGNN khởi tạo ngẫu nhiên.
Cần: docker compose up -d db
Chạy: python -X utf8 tests/test_service.py
"""
import os
import sys
import tempfile

import psycopg
import torch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
ADMIN = os.getenv("DATABASE_URL", "postgresql://cjm:cjm@localhost:5432/cjm")
with psycopg.connect(ADMIN, autocommit=True) as c:
    c.execute("DROP DATABASE IF EXISTS cjm_test WITH (FORCE)")
    c.execute("CREATE DATABASE cjm_test")
os.environ["DATABASE_URL"] = ADMIN.rsplit("/", 1)[0] + "/cjm_test"

from src.data_collection import rjf
from src.modeling.req_model import ReqGNN
from src.modeling.train_req import CONFIGS
from src.representation.req_graph import Embedder, build_pair_graph

ps, cvt, jdt = rjf.pairs()
cvx, jdx = rjf.extracted(cvt, jdt)
p = ps[0]
jd_text, cv1, cv2 = jdt[p.jd_id], cvt[p.cv_id], cvt[next(q.cv_id for q in ps if q.jd_id == p.jd_id and q.cv_id != p.cv_id)]
by_text = {jdt[p.jd_id]: jdx[p.jd_id]} | {cvt[k]: cvx[k] for k in cvt}

g = build_pair_graph(cvx[p.cv_id], jdx[p.jd_id], Embedder())
dims = {t: g[t].x.size(1) for t in ("req", "item", "spec")}
kw = CONFIGS["main"][1]
ck = os.path.join(tempfile.mkdtemp(), "m.pt")
torch.save({"state": ReqGNN(dims, **kw).state_dict(), "kw": kw, "dims": dims, "thresholds": [-0.1, 0.1]}, ck)
os.environ["MODEL_PATH"] = ck

from fastapi.testclient import TestClient
from src.extraction import requirement_extractor as R
import src.service.app as A

calls = []
R.extract_requirements = lambda text, kind: calls.append(kind) or by_text[text.strip()]
A.R = R
cl = TestClient(A.app)
f = lambda name, text: (name, text.encode("utf-8"), "text/plain")

r = cl.post("/score", data={"jd_id": "J1", "cv_id": "C1"}, files={"jd_file": f("jd.txt", jd_text), "cv_file": f("cv.txt", cv1)})
assert r.status_code == 200, r.text
a = r.json()
assert a["level"] in (0, 1, 2) and a["explanation"]["requirements"] and a["reused"] == {"jd": False, "cv": False} and not a["cached"]
assert calls == ["JD", "CV"]

r = cl.post("/score", data={"jd_id": "J1", "cv_id": "C2"}, files={"cv_file": f("cv2.txt", cv2)})      # CV mới, JD cũ: chỉ mã
assert r.status_code == 200 and r.json()["reused"] == {"jd": True, "cv": False}, r.text
assert calls == ["JD", "CV", "CV"]                                                                     # JD không trích xuất lại

r = cl.post("/score", data={"jd_id": "J1", "cv_id": "C1"}, files={"jd_file": f("jd.txt", jd_text)})   # gửi lại cùng tệp JD
b = r.json()
assert b["cached"] and b["score"] == a["score"] and len(calls) == 3, r.text                           # không gọi LLM, điểm như cũ

rk = cl.get("/jd/J1/ranking").json()["ranking"]
assert [x["rank"] for x in rk] == [1, 2] and rk[0]["score"] >= rk[1]["score"]

r = cl.post("/score", data={"jd_id": "J1", "cv_id": "C1"}, files={"cv_file": f("cv.txt", cv2)})       # nội dung CV đổi: xử lý lại, chấm lại
assert r.status_code == 200 and r.json()["reused"]["cv"] is False and not r.json()["cached"] and len(calls) == 4

assert cl.post("/score", data={"jd_id": "J9", "cv_id": "C1"}).status_code == 404
assert cl.post("/score", data={"jd_id": "J1", "cv_id": "C3"}, files={"cv_file": ("cv.png", b"x" * 100, "image/png")}).status_code == 415
assert cl.post("/score", data={"jd_id": "J1", "cv_id": "C3"}, files={"cv_file": f("cv.txt", "ngắn")}).status_code == 422
assert cl.get("/health").json()["status"] == "ok"
with psycopg.connect(ADMIN, autocommit=True) as c:                                                     # CSDL ngắt kết nối: dịch vụ tự nối lại
    c.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'cjm_test'")
assert len(cl.get("/jd/J1/ranking").json()["ranking"]) == 2
old, A.db.connect = A.db.connect, lambda: (_ for _ in ()).throw(psycopg.OperationalError("CSDL chưa sẵn sàng"))
A._state.clear()
assert TestClient(A.app, raise_server_exceptions=False).get("/health").status_code == 500               # chưa có CSDL: lỗi
A.db.connect = old
assert cl.get("/health").json()["status"] == "ok"                                                      # có CSDL lại: chạy bình thường
print("test_service: OK")
