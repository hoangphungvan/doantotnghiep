"""
Huấn luyện mô hình chính (đồ thị mức yêu cầu) trên resume-job-description-fit.

Giao thức đánh giá: 5 fold CHIA THEO JD (JD ở tập kiểm tra chưa từng xuất hiện khi huấn luyện); truy vấn = JD xếp hạng các CV.
Mỗi fold: 15% JD của phần huấn luyện làm validation (dừng sớm, chọn ngưỡng 3 mức); tập kiểm tra chỉ chấm một lần. Nhiều seed.
--final: huấn luyện MỘT mô hình trên toàn bộ dữ liệu (15% JD validation), chọn 2 ngưỡng chia 3 mức trên validation,
         lưu models/req_model.pt để dùng khi chấm cặp mới (src/inference/req_predict.py).

Chạy: python src/modeling/train_req.py [--seeds 5] [--seed0 0] [--configs main] [--tag _x]
      python src/modeling/train_req.py --final
Ra:   report/results/rjf_req<tag>.csv            (cv_id, jd_id, config, seed, fold, score)   điểm trên tập kiểm tra
      report/results/rjf_req<tag>_val.csv        (cv_id, jd_id, config, seed, fold, score)   điểm trên validation (để chọn ngưỡng)
      report/results/rjf_maxsim.csv              MaxSim mức yêu cầu (baseline không học) trên cùng đồ thị
"""
import argparse
import os
import sys

import numpy as np
import pandas as pd
import torch
import torch.nn.functional as F
from torch_geometric.data import Batch

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
import config
from src.data_collection import rjf
from src.evaluation.metrics import ndcg_at_k
from src.evaluation.stats import RES
from src.modeling.req_model import ReqGNN
from src.representation.req_graph import DEFAULT_GRAPH, EMB_MODEL, M_TOP, Embedder, build_pair_graph

MODEL_FILE = os.path.join(config.MODEL_DIR, "req_model.pt")
# cấu hình: tên -> (hàm mất mát, tham số ReqGNN). "main" = mô hình chính: không truyền tin (0 lớp), đường tắt cosine,
# cấp độ/số năm nối vào vector nút. Các biến thể abl_* thay đúng MỘT thành phần để làm ablation.
MAIN = {"skip": True, "layers": 0, "spec_feat": True}
CONFIGS = {
    "main": ("pair", MAIN),
    "abl_nospec": ("pair", {**MAIN, "spec_feat": False, "spec": False}),   # bỏ hẳn cấp độ/số năm (đặc trưng + phạt)
    "abl_nopen": ("pair", {**MAIN, "spec": False}),                        # chỉ bỏ phần phạt đơn điệu
    "abl_noreq": ("pair", {**MAIN, "use_req": False}),                     # bỏ phân biệt bắt buộc/ưu tiên
    "abl_mean": ("pair", {**MAIN, "agg": "mean"}),                         # max -> mean
    "abl_noattn": ("pair", {**MAIN, "attn": False}),                       # attention -> trọng số đều
    "abl_bce": ("bce", MAIN),                                              # loss xếp hạng -> BCE theo nhãn
    "abl_noskip": ("pair", {**MAIN, "skip": False}),                       # bỏ đường tắt cosine
    "abl_L1": ("pair", {**MAIN, "layers": 1}),                             # thêm 1/2 lớp truyền tin GATv2 (GNN thật sự)
    "abl_L2": ("pair", {**MAIN, "layers": 2}),
}


def build_all(docs=None):
    """Đồ thị của mọi cặp trong rjf.pairs(). docs: dict tùy chọn, được điền {'cv': {id: trích xuất}, 'jd': {...}} để dựng lại / diễn giải."""
    ps, cv, jd = rjf.pairs()
    cvx, jdx = rjf.extracted(cv, jd)
    if docs is not None:
        docs.update(cv=cvx, jd=jdx)
    emb, gs = Embedder(), []
    emb.encode(sorted({x["text"] for e in (*cvx.values(), *jdx.values()) for x in e["items"]}))  # mã hóa một lần
    for p in ps:
        g = build_pair_graph(cvx[p.cv_id], jdx[p.jd_id], emb, p.grade)
        g.cv_id, g.jd_id, g.grade = p.cv_id, p.jd_id, p.grade
        gs.append(g)
    return gs


def maxsim_req(g):
    """MaxSim mức yêu cầu: trung bình có trọng số (bắt buộc 1, ưu tiên 0.5) của max cosine tới mục CV cùng loại."""
    ei, cos = g["req", "match", "item"].edge_index, g["req", "match", "item"].edge_attr.squeeze(-1)
    n = g["req"].x.size(0)
    m = torch.zeros(n)
    for r in range(n):
        v = cos[ei[0] == r]
        m[r] = v.max() if len(v) else 0.0
    w = torch.where(g["req"].x[:, -2] > 0.5, 1.0, 0.5)
    return float((m * w).sum() / w.sum())


def pair_loss(score, b, key="jd_id"):
    """RankNet theo từng truy vấn (mặc định JD; key='cv_id' khi mỗi CV xếp hạng các JD): cặp (tốt hơn, kém hơn) cùng truy vấn,
    phạt softplus(-(s_i - s_j)), trọng số = chênh nhãn."""
    q = getattr(b, key)
    ids = {j: i for i, j in enumerate(sorted(set(q)))}
    jd = torch.tensor([ids[j] for j in q])
    diff = b.y[:, None] - b.y[None, :]
    mask = (jd[:, None] == jd[None, :]) & (diff > 0)
    if not mask.any():
        return score.sum() * 0
    return (F.softplus(-(score[:, None] - score[None, :]))[mask] * diff[mask]).sum() / diff[mask].sum()


def jd_batches(L, k, shuffle, rng=None, key="jd_id"):
    """Gom đồ thị theo truy vấn (key) rồi ghép k truy vấn một batch, để loss xếp hạng có đủ cặp cùng truy vấn."""
    by = {}
    for g in L:
        by.setdefault(getattr(g, key), []).append(g)
    js = list(by)
    if shuffle:
        rng.shuffle(js)
    return [Batch.from_data_list([g for j in js[i:i + k] for g in by[j]]) for i in range(0, len(js), k)]


def scores(m, L):
    """Điểm của mô hình cho danh sách đồ thị: [(cv_id, jd_id, điểm)]."""
    out = []
    with torch.no_grad():
        for b in jd_batches(L, 16, False):
            out += list(zip(b.cv_id, b.jd_id, m(b).tolist()))
    return out


def val_ndcg(m, vb, key="jd_id"):
    """NDCG@10 trung bình theo truy vấn trên validation (chỉ truy vấn có >= 2 cặp và >= 1 cặp phù hợp)."""
    by = {}
    with torch.no_grad():
        for b in vb:
            for j, gr, s in zip(getattr(b, key), b.grade.tolist(), m(b).tolist()):
                by.setdefault(j, []).append((gr, s))
    v = [ndcg_at_k([a for a, _ in x], [s for _, s in x], 10) for x in by.values() if len(x) >= 2 and any(a >= config.RELEVANT_GRADE for a, _ in x)]
    return float(np.mean(v)) if v else float("nan")


def run(train, val, name, seed, dims, key="jd_id"):
    """Huấn luyện một mô hình: AdamW, tối đa 80 epoch, dừng sớm khi loss validation 12 epoch không giảm, nạp lại trạng thái tốt nhất.
    Trả về (mô hình, NDCG@10 validation)."""
    loss_kind, kw = CONFIGS[name]
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    m = ReqGNN(dims, **kw)
    lossf = (lambda m_, b: pair_loss(m_(b), b, key)) if loss_kind == "pair" else (lambda m_, b: F.binary_cross_entropy_with_logits(m_(b), b.y))
    vb = jd_batches(val, 16, False, key=key)
    opt = torch.optim.AdamW(m.parameters(), lr=1e-3, weight_decay=1e-4)
    best, bad, state = 1e9, 0, None
    for _ in range(80):
        m.train()
        for b in jd_batches(train, 8, True, rng, key):
            opt.zero_grad()
            lossf(m, b).backward()
            opt.step()
        m.eval()
        with torch.no_grad():
            vloss = sum(lossf(m, b).item() for b in vb)
        if vloss < best - 1e-4:
            best, bad, state = vloss, 0, {k: v.clone() for k, v in m.state_dict().items()}
        else:
            bad += 1
            if bad >= 12:
                break
    m.load_state_dict(state)
    m.eval()
    return m, val_ndcg(m, vb, key)


def splits(gs):
    """5 fold chia theo JD: [(fold, phần huấn luyện, tập kiểm tra)]. Cùng cách chia cho mọi phương pháp (seed 42)."""
    jds = sorted({g.jd_id for g in gs})
    fold = {j: i for i, p in enumerate(np.array_split(np.random.default_rng(42).permutation(np.array(jds)), 5)) for j in p}
    return [(f, [g for g in gs if fold[g.jd_id] != f], [g for g in gs if fold[g.jd_id] == f]) for f in range(5)]


def val_split(pool, seed, key="jd_id"):
    """Tách 15% truy vấn (mặc định JD) của phần huấn luyện làm validation: (train, val)."""
    qs = sorted({getattr(g, key) for g in pool})
    v = set(np.random.default_rng(seed).choice(qs, size=max(1, int(0.15 * len(qs))), replace=False))
    return [g for g in pool if getattr(g, key) not in v], [g for g in pool if getattr(g, key) in v]


def dims_of(gs):
    return {k: gs[0][k].x.size(1) for k in ("req", "item", "spec")}


def final(gs, name="main", seed=0):
    """Mô hình dùng để chấm cặp mới: huấn luyện trên mọi cặp, chọn 2 ngưỡng (3 mức) trên validation, lưu models/req_model.pt."""
    from src.evaluation.calibrate_thresholds import fit_thresholds
    tr, va = val_split(gs, seed)
    m, vn = run(tr, va, name, seed, dims_of(gs))
    s = {(c, j): x for c, j, x in scores(m, va)}
    th, f1 = fit_thresholds(np.array([s[(g.cv_id, g.jd_id)] for g in va]), np.array([g.grade for g in va]))
    os.makedirs(config.MODEL_DIR, exist_ok=True)
    torch.save({"state": m.state_dict(), "kw": CONFIGS[name][1], "dims": dims_of(gs), "thresholds": th,
                "emb_model": EMB_MODEL, "m_top": M_TOP, "val_ndcg10": vn, "val_macro_f1": f1}, MODEL_FILE)
    print(f"đã lưu {MODEL_FILE}: val NDCG@10 {vn:.3f}, ngưỡng {[round(t, 3) for t in th]}, macro-F1 validation {f1:.3f}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--seed0", type=int, default=0, help="seed đầu tiên (để chạy song song nhiều tiến trình, mỗi tiến trình một seed)")
    ap.add_argument("--configs", default="main")
    ap.add_argument("--tag", default="")
    ap.add_argument("--final", action="store_true", help="chỉ huấn luyện và lưu mô hình dùng để chấm cặp mới")
    a = ap.parse_args()
    gs = build_all()
    print(f"{len(gs)} cặp, {len({g.cv_id for g in gs})} CV, {len({g.jd_id for g in gs})} JD", flush=True)
    if a.final:
        sys.exit(final(gs))
    os.makedirs(RES, exist_ok=True)
    if DEFAULT_GRAPH and a.seed0 == 0:                     # một tiến trình ghi là đủ (các mảnh chạy song song dùng chung đồ thị)
        pd.DataFrame([(g.cv_id, g.jd_id, maxsim_req(g)) for g in gs], columns=["cv_id", "jd_id", "maxsim_req"]).to_csv(
            os.path.join(RES, "rjf_maxsim.csv"), index=False)
    cols = ["cv_id", "jd_id", "config", "seed", "fold", "score"]
    rows, vrows = [], []
    for name in a.configs.split(","):
        for seed in range(a.seed0, a.seed0 + a.seeds):
            for f, pool, test in splits(gs):
                tr, va = val_split(pool, seed)
                m, vn = run(tr, va, name, seed, dims_of(gs))
                rows += [(c, j, name, seed, f, s) for c, j, s in scores(m, test)]
                vrows += [(c, j, name, seed, f, s) for c, j, s in scores(m, va)]
                print(f"  {name} seed {seed} fold {f}: val NDCG@10 {vn:.3f}", flush=True)
            pd.DataFrame(rows, columns=cols).to_csv(os.path.join(RES, f"rjf_req{a.tag}.csv"), index=False)       # ghi sau mỗi seed
            pd.DataFrame(vrows, columns=cols).to_csv(os.path.join(RES, f"rjf_req{a.tag}_val.csv"), index=False)
    print("đã lưu")
