"""
Lưu trữ của AI trong PostgreSQL + pgvector. Chỉ dịch vụ AI ghi các bảng này; backend chỉ gọi API (src/service/app.py).
  doc   : mỗi JD/CV đã xử lý — mã do backend cấp, băm nội dung, phiên bản xử lý, kết quả trích xuất (JSON)
  item  : mỗi yêu cầu (JD) / mục (CV) — văn bản, loại, bắt buộc, số năm, vector BGE-M3 (pgvector)
  score : điểm của cặp (JD, CV) theo phiên bản mô hình — mức phù hợp, lời giải thích (JSON)
Kết nối: biến môi trường DATABASE_URL (mặc định postgresql://cjm:cjm@localhost:5432/cjm, khớp docker-compose.yml).
"""
import os

import numpy as np
import psycopg
from pgvector.psycopg import register_vector
from psycopg.types.json import Jsonb

URL = os.getenv("DATABASE_URL", "postgresql://cjm:cjm@localhost:5432/cjm")
DIM = 1024                                                 # BGE-M3

SCHEMA = f"""
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS doc (
    kind       TEXT NOT NULL CHECK (kind IN ('JD', 'CV')),
    ext_id     TEXT NOT NULL,                -- mã do backend cấp
    sha256     TEXT NOT NULL,                -- băm văn bản đọc từ tệp: đổi nội dung thì xử lý lại
    version    TEXT NOT NULL,                -- phiên bản prompt trích xuất + mô hình embedding
    file_name  TEXT,
    extracted  JSONB NOT NULL,               -- {{level, total_years, items}}
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (kind, ext_id)
);
CREATE TABLE IF NOT EXISTS item (
    kind     TEXT NOT NULL,
    ext_id   TEXT NOT NULL,
    idx      INT  NOT NULL,
    text     TEXT NOT NULL,
    type     TEXT NOT NULL,
    required BOOLEAN NOT NULL,
    years    REAL,
    emb      vector({DIM}) NOT NULL,
    PRIMARY KEY (kind, ext_id, idx),
    FOREIGN KEY (kind, ext_id) REFERENCES doc ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS score (
    jd_id         TEXT NOT NULL,
    cv_id         TEXT NOT NULL,
    model_version TEXT NOT NULL,
    score         REAL NOT NULL,
    level         SMALLINT NOT NULL,
    explanation   JSONB NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (jd_id, cv_id, model_version)
);
"""


def connect():
    c = psycopg.connect(URL, autocommit=True)
    c.execute("CREATE EXTENSION IF NOT EXISTS vector")
    register_vector(c)
    c.execute(SCHEMA)
    return c


def get_doc(c, kind, ext_id):
    """-> (sha256, version, extracted, {văn bản mục: vector}) hoặc None."""
    r = c.execute("SELECT sha256, version, extracted FROM doc WHERE kind=%s AND ext_id=%s", (kind, ext_id)).fetchone()
    if r is None:
        return None
    vec = {t: e.to_numpy().astype(np.float32) for t, e in c.execute("SELECT text, emb FROM item WHERE kind=%s AND ext_id=%s", (kind, ext_id))}
    return r[0], r[1], r[2], vec


def put_doc(c, kind, ext_id, sha, version, file_name, ex, vecs):
    """Ghi (thay) một JD/CV và các mục của nó; xóa điểm cũ của nó vì nội dung đã đổi."""
    with c.transaction():
        c.execute("DELETE FROM doc WHERE kind=%s AND ext_id=%s", (kind, ext_id))       # CASCADE xóa item
        c.execute("DELETE FROM score WHERE " + ("jd_id" if kind == "JD" else "cv_id") + "=%s", (ext_id,))
        c.execute("INSERT INTO doc (kind, ext_id, sha256, version, file_name, extracted) VALUES (%s,%s,%s,%s,%s,%s)",
                  (kind, ext_id, sha, version, file_name, Jsonb(ex)))
        with c.cursor() as cur:
            cur.executemany("INSERT INTO item VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                            [(kind, ext_id, i, x["text"], x["type"], bool(x["required"]), x["years"], v) for i, (x, v) in enumerate(zip(ex["items"], vecs))])


def get_score(c, jd_id, cv_id, mv):
    return c.execute("SELECT score, level, explanation FROM score WHERE jd_id=%s AND cv_id=%s AND model_version=%s", (jd_id, cv_id, mv)).fetchone()


def put_score(c, jd_id, cv_id, mv, score, level, explanation):
    c.execute("INSERT INTO score (jd_id, cv_id, model_version, score, level, explanation) VALUES (%s,%s,%s,%s,%s,%s) "
              "ON CONFLICT (jd_id, cv_id, model_version) DO UPDATE SET score=EXCLUDED.score, level=EXCLUDED.level, "
              "explanation=EXCLUDED.explanation, created_at=now()", (jd_id, cv_id, mv, score, level, Jsonb(explanation)))


def ranking(c, jd_id, mv):
    return c.execute("SELECT cv_id, score, level, explanation->>'summary' FROM score WHERE jd_id=%s AND model_version=%s ORDER BY score DESC",
                     (jd_id, mv)).fetchall()
