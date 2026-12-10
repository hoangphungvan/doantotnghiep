"""
Bảng kết quả chính trên resume-job-description-fit (5 fold chia theo JD; truy vấn = JD; "phù hợp" = Good Fit).
  Xếp hạng : NDCG@5, NDCG@10, MAP, MRR, Recall@5, Spearman, tính trên các JD có >= 2 cặp và >= 1 Good Fit.
             Phương pháp có huấn luyện: trung bình ± độ lệch chuẩn qua seed.
  Phân mức : (phương pháp có điểm validation) 2 ngưỡng chọn trên validation của từng (seed, fold), áp lên tập kiểm tra:
             khớp chính xác, QWK, macro-F1.
  Kiểm định: NDCG@10 mô hình chính − baseline, paired bootstrap trên JD (điểm = TB các seed); MaxSim là giả thuyết chính
             (p không hiệu chỉnh), các baseline còn lại hiệu chỉnh Holm.
Chạy: python experiments/eval_main.py   (đọc mọi file rjf_* có trong report/results/, phương pháp chưa chạy thì bỏ qua)
Ra:   report/results/b_eval.json
"""
import json
import os
import sys

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.evaluation.calibrate_thresholds import apply, fit_thresholds, level_metrics
from src.evaluation.metrics import evaluate_ranking
from src.evaluation.stats import PRIMARY, RES, holm, load_runs, paired_boot

S = pd.read_csv(os.path.join(RES, "rjf_static.csv")).merge(pd.read_csv(os.path.join(RES, "rjf_maxsim.csv")), on=["cv_id", "jd_id"])
ELIG = sorted(j for j, x in S.groupby("jd_id") if len(x) >= 2 and (x.grade >= 2).any())
LAB = S[["cv_id", "jd_id", "grade"]]
STATIC = {"maxsim_req": PRIMARY, "sbert|BGE-M3_items": "SBERT BGE-M3", "ce|bge-reranker-v2-m3": "Cross-encoder bge-reranker-v2-m3",
          "llm|gemini-3.5-flash-lite": "LLM chấm điểm (Gemini 3.5 Flash-Lite)", "bm25": "BM25", "tfidf": "TF-IDF"}
STATIC = {k: v for k, v in STATIC.items() if k in S.columns}
# phương pháp có huấn luyện: (tiền tố file, config hoặc None) -> tên
TRAINED = {("rjf_req", "main"): "Mô hình chính (đồ thị mức yêu cầu)", ("rjf_old", "old_hybrid"): "Phương pháp nền cũ: Hybrid",
           ("rjf_old", "old_gcn"): "Phương pháp nền cũ: GCN 14 nút", ("rjf_confit", None): "ConFit (bi-encoder học tương phản)",
           ("rjf_bilstm", None): "BiLSTM siamese"}


def groups(df, col="score"):
    return {q: list(zip(x.grade, x[col])) for q, x in df[df.jd_id.isin(ELIG)].groupby("jd_id")}


def ranking(df, col="score"):
    gr = groups(df, col)
    r = evaluate_ranking(gr, ks=[5, 10])
    ap, rho = [], []
    for x in gr.values():
        y, s = np.array([t[0] for t in x]), np.array([t[1] for t in x])
        rel = y[np.argsort(-s)] >= 2
        ap.append(float((np.cumsum(rel) / (np.arange(len(rel)) + 1))[rel].mean()))
        if len(set(y)) > 1 and len(set(s)) > 1:
            rho.append(spearmanr(s, y).correlation)
    return {"ndcg@5": r["ndcg@5"], "ndcg@10": r["ndcg@10"], "map": float(np.mean(ap)), "mrr": r["mrr"], "recall@5": r["recall@5"], "spearman": float(np.mean(rho))}


def levels(test, val):
    """Độ đo 3 mức, ngưỡng chọn trên validation của đúng (seed, fold) đó; trả về trung bình theo seed."""
    out = []
    for seed, t in test.groupby("seed"):
        pred, gold = [], []
        for f, tf in t.groupby("fold"):
            v = val[(val.seed == seed) & (val.fold == f)].merge(LAB, on=["cv_id", "jd_id"])
            th, _ = fit_thresholds(v.score.values, v.grade.values)
            tf = tf.merge(LAB, on=["cv_id", "jd_id"])
            pred += list(apply(tf.score.values, th))
            gold += list(tf.grade)
        out.append(level_metrics(np.array(gold), np.array(pred)))
    return pd.DataFrame(out).mean().to_dict()


K = ["ndcg@5", "ndcg@10", "map", "mrr", "recall@5", "spearman"]
rows, avg, out = [], {}, {"n_queries": len(ELIG), "n_pairs": len(S), "methods": {}}
for (pre, cfg), name in TRAINED.items():
    L = load_runs(pre)
    if L is None or (cfg and cfg not in set(L.get("config", []))):
        print("chưa có kết quả:", name)
        continue
    L = L[L.config == cfg] if cfg else L
    per = pd.DataFrame([ranking(x.merge(LAB, on=["cv_id", "jd_id"])) for _, x in L.groupby("seed")])
    V = load_runs(pre, val=True)
    lv = levels(L, V[V.config == cfg] if cfg else V) if V is not None and "score" in V else None
    rows.append((name, per.mean().to_dict(), per.std().to_dict(), L.seed.nunique(), lv))
    avg[name] = L.groupby(["cv_id", "jd_id"]).score.mean().rename("score").reset_index().merge(LAB, on=["cv_id", "jd_id"])
for col, name in STATIC.items():
    rows.append((name, ranking(S, col), None, 0, None))
    avg[name] = S[["cv_id", "jd_id", "grade", col]].rename(columns={col: "score"})

print(f"{len(ELIG)} JD đủ điều kiện đánh giá, {len(S)} cặp\n")
print(f"{'Phương pháp':<42}" + "".join(f"{k:>16}" for k in K) + "   seed")
for name, m, sd, ns, lv in rows:
    print(f"{name:<42}" + "".join(f"{m[k]:>9.3f}" + (f"±{sd[k]:.3f}" if sd else "      ") for k in K) + f"   {ns or '—'}")
    out["methods"][name] = {"mean": m, "std": sd, "seeds": ns, "levels": lv}
print("\nPhân mức 3 mức (ngưỡng chọn trên validation):")
for name, _, _, _, lv in rows:
    if lv:
        print(f"  {name:<42} khớp chính xác {lv['accuracy']:.3f}   QWK {lv['qwk']:.3f}   macro-F1 {lv['macro_f1']:.3f}")

main = TRAINED[("rjf_req", "main")]
if main in avg:
    gm = groups(avg[main])
    res = [[n, *paired_boot(gm, groups(avg[n]))] for n in avg if n != main]
    m_ = holm(res)
    print(f"\nNDCG@10: mô hình chính − baseline (paired bootstrap trên JD; MaxSim: p không hiệu chỉnh; Holm trên {m_} baseline còn lại)")
    for n, d, ci, p, ph in res:
        print(f"  {n:<42} Δ={d:+.3f}  CI95=[{ci[0]:+.3f},{ci[1]:+.3f}]  p={p:.3f}  p_Holm={ph:.3f}")
    out["tests"] = [{"vs": r[0], "diff": r[1], "ci": r[2], "p": r[3], "p_holm": r[4]} for r in res]
json.dump(out, open(os.path.join(RES, "b_eval.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
