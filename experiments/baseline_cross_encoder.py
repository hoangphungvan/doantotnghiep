"""
Baseline cross-encoder (nhận xét của cô): BAAI/bge-reranker-v2-m3 (đa ngữ) chấm trực tiếp từng cặp (JD, CV) trên văn bản gốc, không huấn luyện.
Chỉ chấm cặp thuộc JD đủ điều kiện đánh giá (>= 2 cặp, >= 1 Good Fit), còn lại để trống. Nên chạy trên GPU.
Chạy: python experiments/baseline_cross_encoder.py   (sau src/evaluation/static_baselines.py)
Ra:   thêm cột 'ce|bge-reranker-v2-m3' vào report/results/rjf_static.csv
"""
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding="utf-8")
from src.data_collection import rjf
from src.evaluation.static_baselines import OUT as out
COL, MID = "ce|bge-reranker-v2-m3", "BAAI/bge-reranker-v2-m3"

if __name__ == "__main__":
    _, cvt, jdt = rjf.pairs()
    S = pd.read_csv(out)
    from sentence_transformers import CrossEncoder
    m = CrossEncoder(MID, max_length=1024)              # JD + CV cắt còn 1024 token
    ok = [j for j, x in S.groupby("jd_id") if len(x) >= 2 and (x.grade >= 2).any()]
    todo = S.index[S.jd_id.isin(ok)]
    pairs = list(zip(S.jd_id[todo], S.cv_id[todo]))
    sc = []
    for i in range(0, len(pairs), 64):                  # in tiến độ, vì chạy CPU lâu
        sc += m.predict([(jdt[j], cvt[c]) for j, c in pairs[i:i + 64]], batch_size=8, show_progress_bar=False).tolist()
        if i % 1280 == 0:
            print(f"{min(i + 64, len(pairs))}/{len(pairs)}", flush=True)
    S[COL] = np.nan
    S.loc[todo, COL] = sc
    S.to_csv(out, index=False)
    print("đã lưu", out)
