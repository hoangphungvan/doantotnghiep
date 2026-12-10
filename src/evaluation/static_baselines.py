"""
Baseline không huấn luyện trên resume-job-fit, cho mọi cặp của rjf.pairs():
  TF-IDF và BM25 trên văn bản các mục đã trích xuất; SBERT BGE-M3 (cosine) trên văn bản các mục đã trích xuất.
(Cross-encoder: experiments/baseline_cross_encoder.py; LLM chấm điểm: experiments/baseline_llm.py; MaxSim mức yêu cầu: train_req.py. Các script đó thêm cột vào cùng file.)

Chạy: python src/evaluation/static_baselines.py
Ra:   report/results/rjf_static.csv (cv_id, jd_id, grade, tfidf, bm25, sbert|BGE-M3_items)
"""
import os
import re
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from src.data_collection import rjf
from src.evaluation.stats import RES

OUT = os.path.join(RES, "rjf_static.csv")


def static_scores():
    from rank_bm25 import BM25Okapi
    from sentence_transformers import SentenceTransformer
    from sklearn.feature_extraction.text import TfidfVectorizer
    ps, cv, jd = rjf.pairs()
    cvx, jdx = rjf.extracted(cv, jd)
    df = pd.DataFrame([(p.cv_id, p.jd_id, p.grade) for p in ps], columns=["cv_id", "jd_id", "grade"])
    items = lambda e: " ".join(x["text"] for x in e["items"])
    cvt, jdt = {k: items(e) for k, e in cvx.items()}, {k: items(e) for k, e in jdx.items()}
    tok = lambda s: re.findall(r"\w+", s.lower())
    vec = TfidfVectorizer().fit(list(cvt.values()) + list(jdt.values()))
    X = {("c", k): vec.transform([t]) for k, t in cvt.items()} | {("j", k): vec.transform([t]) for k, t in jdt.items()}
    df["tfidf"] = [float(X[("c", c)].multiply(X[("j", j)]).sum()) for c, j in zip(df.cv_id, df.jd_id)]
    bm = BM25Okapi([tok(t) for t in cvt.values()])                       # truy vấn = JD, tài liệu = CV
    ci = {k: i for i, k in enumerate(cvt)}
    jb = {j: bm.get_scores(tok(t)) for j, t in jdt.items()}
    df["bm25"] = [float(jb[j][ci[c]]) for c, j in zip(df.cv_id, df.jd_id)]
    m = SentenceTransformer("BAAI/bge-m3")
    m.max_seq_length = 512
    enc = lambda dct: dict(zip(dct, m.encode(list(dct.values()), normalize_embeddings=True, batch_size=16, show_progress_bar=False)))
    ce, je = enc(cvt), enc(jdt)
    df["sbert|BGE-M3_items"] = [float(ce[c] @ je[j]) for c, j in zip(df.cv_id, df.jd_id)]
    return df


if __name__ == "__main__":
    os.makedirs(RES, exist_ok=True)
    static_scores().to_csv(OUT, index=False)
    print("đã lưu", OUT)
