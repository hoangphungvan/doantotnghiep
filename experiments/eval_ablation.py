"""
Ablation quanh mô hình chính trên resume-job-fit: mỗi biến thể thay đúng MỘT thành phần, cùng fold/validation/seed.
So với mô hình chính bằng paired bootstrap trên JD (điểm = TB các seed), Holm.
Đầu vào: rjf_req.csv (mô hình chính), rjf_req_abl*.csv (các cấu hình abl_* của train_req.py),
         rjf_req_m1.csv / rjf_req_m5.csv (đồ thị top-m = 1 / 5: chạy train_req.py với REQ_M_TOP=1 hoặc 5, --tag _m1 / _m5).
Chạy: python experiments/eval_ablation.py
Ra:   report/results/b_ablation.json
"""
import glob
import json
import os
import sys

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.data_collection import rjf
from src.evaluation.metrics import ndcg_at_k
from src.evaluation.stats import RES, load_runs, paired_boot

NAME = {"abl_L0": "Bỏ truyền tin (0 lớp GATv2)", "abl_nogate": "Bỏ cổng (truyền tin trực tiếp)", "abl_L2": "2 lớp GATv2", "abl_uniform": "attention → trọng số đều",
        "abl_noord": "Bỏ loss theo mức (chỉ RankNet)", "abl_bce": "loss → BCE theo nhãn",
        "abl_nospec": "Bỏ cấp độ/số năm (đặc trưng + phạt)", "abl_nopen": "Bỏ phạt đơn điệu cấp độ/số năm",
        "abl_noreq": "Bỏ phân biệt bắt buộc/ưu tiên", "abl_mean": "max → mean", "abl_noskip": "Bỏ đường tắt cosine",
        "m1": "top-m = 1", "m5": "top-m = 5"}

parts = [load_runs("rjf_req")]
parts += [pd.read_csv(f) for f in glob.glob(os.path.join(RES, "rjf_req_abl*.csv")) if not f.endswith("_val.csv")]
for v in ("m1", "m5"):
    x = load_runs(f"rjf_req_{v}")
    if x is not None:
        parts.append(x.assign(config=v))
L = pd.concat([p for p in parts if p is not None])
lab = pd.DataFrame([(p.cv_id, p.jd_id, p.grade) for p in rjf.pairs()[0]], columns=["cv_id", "jd_id", "grade"])
L = L.merge(lab, on=["cv_id", "jd_id"])
el = {j for j, x in lab.groupby("jd_id") if len(x) >= 2 and (x.grade >= 2).any()}


def grp(df):
    return {q: list(zip(x.grade, x.score)) for q, x in df[df.jd_id.isin(el)].groupby("jd_id")}


cfgs = ["main"] + [c for c in NAME if c in set(L.config)]
per = {c: [np.mean([ndcg_at_k([g for g, _ in x], [s for _, s in x], 10) for x in grp(y).values()]) for _, y in L[L.config == c].groupby("seed")] for c in cfgs}
avg = {c: grp(L[L.config == c].groupby(["cv_id", "jd_id", "grade"]).score.mean().reset_index()) for c in cfgs}
res = [[c, *paired_boot(avg[c], avg["main"])] for c in cfgs[1:]]
mx = 0.0
for rank, i in enumerate(np.argsort([r[3] for r in res])):
    mx = max(mx, min(1.0, (len(res) - rank) * res[i][3]))
    res[i].append(mx)
print(f"{len(el)} JD; Holm {len(res)} so sánh")
print(f"{'Biến thể':<40}{'NDCG@10':>16}{'Δ so với chính':>16}   CI95              p_Holm")
print(f"{'Mô hình chính':<40}{np.mean(per['main']):>9.3f}±{np.std(per['main']):.3f}")
out = {"n_queries": len(el), "main": {"mean": float(np.mean(per["main"])), "std": float(np.std(per["main"]))}, "ablations": []}
for c, d, ci, p, ph in res:
    print(f"{NAME[c]:<40}{np.mean(per[c]):>9.3f}±{np.std(per[c]):.3f}{d:>+13.3f}   [{ci[0]:+.3f},{ci[1]:+.3f}]   {ph:.3f}")
    out["ablations"].append({"config": c, "name": NAME[c], "mean": float(np.mean(per[c])), "std": float(np.std(per[c])),
                             "seeds": len(per[c]), "diff": d, "ci": ci, "p": p, "p_holm": ph})
json.dump(out, open(os.path.join(RES, "b_ablation.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
