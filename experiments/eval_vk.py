"""
Đánh giá kiểm tra ngoài trên Vanetik–Kogan (30 CV x 5 vacancy, truy vấn = CV).
Ground truth = trung bình hạng của 2 người (như bài gốc). Độ đo theo từng CV rồi lấy trung bình:
  Spearman(điểm, −hạng)  [độ đo chính của bài gốc], NDCG@3 với mức liên quan = 5 − hạng TB, Top-1 (vacancy điểm cao nhất
  nằm trong nhóm hạng tốt nhất của người). Thêm độ đồng thuận giữa 2 người (Spearman theo CV) làm trần tham khảo.
Mô hình: cấu hình chính chọn bằng validation trên bộ huấn luyện (vk_val.csv); điểm = trung bình các seed để kiểm định.
Kiểm định: paired bootstrap trên 30 CV (hiệu Spearman), hiệu chỉnh Holm.
Chạy: python experiments/eval_vk.py   (sau src/modeling/train_vk.py)
"""
import json
import os
import sys

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.evaluation.stats import RES
from src.evaluation.metrics import ndcg_at_k

S = pd.read_csv(os.path.join(RES, "vk_scores.csv")).merge(pd.read_csv(os.path.join(RES, "vk_ranks.csv")), on=["cv_id", "jd_id"])
V = pd.read_csv(os.path.join(RES, "vk_val.csv"))
vs = V.groupby("config").val_ndcg10.agg(["mean", "std"])
main = "main"
print("Validation (resume-job-fit, mỗi CV xếp hạng JD) NDCG@10:\n", vs.round(4).to_string())
cfgs = sorted({c.split("|")[1] for c in S.columns if c.startswith("req|")})
for c in cfgs:
    S[f"req|{c}|mean"] = S[[x for x in S.columns if x.startswith(f"req|{c}|s")]].mean(axis=1)


def per_cv(col):
    rho, nd, top = [], [], []
    for _, x in S.groupby("cv_id"):
        s, r = x[col].to_numpy(), x.rank_avg.to_numpy()
        # hạng TB của người không đổi (2 người xếp ngược nhau) -> không có thứ tự để so: bỏ khỏi Spearman, như nhau cho mọi phương pháp
        rho.append(np.nan if len(set(r)) == 1 else (spearmanr(s, -r).correlation if len(set(s)) > 1 else 0.0))
        nd.append(ndcg_at_k(list(5 - r), list(s), 3))
        top.append(float(r[np.argmax(s)] == r.min()))
    return np.array(rho), np.array(nd), np.array(top)


BASE = {"maxsim_req": "MaxSim (mức yêu cầu)", "sbert|BGE-M3_items": "SBERT BGE-M3 (mục trích xuất)",
        "sbert|BGE-M3_raw": "SBERT BGE-M3 (văn bản gốc)", "bm25": "BM25", "tfidf": "TF-IDF"}
ia = [spearmanr(x.rank_a1, x.rank_a2).correlation for _, x in S.groupby("cv_id")]
print(f"\nCV dùng cho Spearman: {sum(x.rank_avg.nunique() > 1 for _, x in S.groupby('cv_id'))}/30 (còn lại: hạng TB của 2 người bằng nhau ở cả 5 vacancy)")
print(f"Đồng thuận 2 người gán (Spearman TB theo CV): {np.nanmean(ia):.3f}")
out = {"main": main, "val": vs.round(4).to_dict(), "inter_annotator_spearman": float(np.nanmean(ia)), "methods": {}}
print(f"\n{'Phương pháp':<36}{'Spearman':>18}{'NDCG@3':>18}{'Top-1':>18}")
for c in cfgs:
    seeds = [x for x in S.columns if x.startswith(f"req|{c}|s")]
    m = np.array([[np.nanmean(v) for v in per_cv(sc)] for sc in seeds])
    nme = "Mô hình chính"
    print(f"{nme:<36}" + "".join(f"{m[:, i].mean():>11.3f}±{m[:, i].std():.3f}" for i in range(3)))
    out["methods"][nme] = {"mean": m.mean(0).tolist(), "std": m.std(0).tolist()}
for k, nme in BASE.items():
    v = [np.nanmean(x) for x in per_cv(k)]
    print(f"{nme:<36}" + "".join(f"{x:>11.3f}      " for x in v))
    out["methods"][nme] = {"mean": v}

ref = per_cv(f"req|{main}|mean")[0]
rng = np.random.default_rng(0)
res = []
for k, nme in BASE.items():
    d = ref - per_cv(k)[0]
    d = d[~np.isnan(d)]
    bs = np.array([d[rng.integers(0, len(d), len(d))].mean() for _ in range(5000)])
    res.append([nme, float(d.mean()), [float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))], float(min(1.0, 2 * min((bs <= 0).mean(), (bs >= 0).mean())))])
mx = 0.0
for rank, i in enumerate(np.argsort([r[3] for r in res])):
    mx = max(mx, min(1.0, (len(res) - rank) * res[i][3]))
    res[i].append(mx)
print(f"\nSpearman: mô hình chính (TB các seed) - baseline, paired bootstrap trên 30 CV, Holm {len(res)} so sánh")
for nme, d, ci, p, ph in res:
    print(f"{nme:<36} diff={d:+.3f}  CI95=[{ci[0]:+.3f},{ci[1]:+.3f}]  p={p:.3f}  p_Holm={ph:.3f}")
out["tests"] = [{"vs": r[0], "diff": r[1], "ci": r[2], "p": r[3], "p_holm": r[4]} for r in res]
json.dump(out, open(os.path.join(RES, "b_eval_vk.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
