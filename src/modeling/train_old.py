"""
Phương pháp nền cũ (mốc "trước – sau"), chạy lại trên resume-job-fit với CÙNG tập cặp, fold, validation và seed như mô hình chính:
  GCN  : đồ thị 14 nút mỗi cặp (2 nút chính + 6 nhóm thực thể mỗi bên, embedding MiniLM), GCN + BCE theo nhãn mềm (src/modeling/train.py).
  Hybrid: α · điểm GCN + (1 − α) · cosine SBERT (min-max theo validation); α chọn trên validation, tối đa NDCG@10 theo từng JD.
Cần chạy trước (gọi LLM): python src/data_collection/extract_rjf.py --old   (6 nhóm thực thể -> data/cache/entity_cache.json)

Chạy: python src/modeling/train_old.py [--seeds 5] [--seed0 0] [--tag _x]
Ra:   report/results/rjf_old<tag>.csv, rjf_old<tag>_val.csv  (cv_id, jd_id, config ∈ {old_gcn, old_hybrid}, seed, fold, score)
"""
import argparse
import os
import sys

# Chạy trên CPU: trên GPU, từ fold thứ hai đồ thị bị trộn CPU/GPU khi gộp batch (lỗi trên Kaggle); mô hình nhỏ nên CPU đủ nhanh
os.environ["CUDA_VISIBLE_DEVICES"] = ""

import numpy as np
import pandas as pd
import torch

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
import config
from src.data_collection import rjf
from src.evaluation.hybrid import _minmax_fit, compute_graph_scores, compute_semantic_scores
from src.evaluation.metrics import evaluate_ranking
from src.evaluation.stats import RES
from src.extraction import entity_extractor as E
from src.modeling.train import train
from src.modeling.train_req import splits, val_split
from src.representation.embedding_generator import EmbeddingGenerator
from src.representation.graph_builder import build_graph


def build_old():
    """Đồ thị 14 nút cho mọi cặp của rjf.pairs(); dừng nếu còn văn bản chưa trích xuất nhóm thực thể."""
    ps, cv, jd = rjf.pairs()
    ent = {("C", k): E.get_cached_entity(E.get_cache_key(t)) for k, t in cv.items()} | {("J", k): E.get_cached_entity(E.get_cache_key(t)) for k, t in jd.items()}
    miss = [k for k, v in ent.items() if not v]
    if miss:
        sys.exit(f"{len(miss)} văn bản chưa trích xuất nhóm thực thể: chạy python src/data_collection/extract_rjf.py --old")
    gen = EmbeddingGenerator()
    feat = {k: gen.build_node_features(v) for k, v in ent.items()}
    gs = []
    for p in ps:
        g = build_graph(*feat[("C", p.cv_id)], *feat[("J", p.jd_id)], label=float(p.grade))
        g.cv_source, g.jd_source, g.cv_id, g.jd_id, g.grade = p.cv_id, p.jd_id, p.cv_id, p.jd_id, p.grade
        gs.append(g)
    return gs


def tune_alpha_jd(va, gs, ss):
    """α ∈ {0; 0,05; …; 1} tối đa NDCG@10 trung bình theo từng JD trên validation."""
    best, best_a = -1.0, 0.5
    for a in np.linspace(0, 1, 21):
        groups = {}
        for g, s in zip(va, a * gs + (1 - a) * ss):
            groups.setdefault(g.jd_id, []).append((g.grade, float(s)))
        v = evaluate_ranking(groups, ks=[10]).get("ndcg@10")
        if v is not None and v > best:
            best, best_a = v, float(a)
    return best_a


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--seed0", type=int, default=0)
    ap.add_argument("--tag", default="")
    a = ap.parse_args()
    gs = build_old()
    sb = dict(zip([(g.cv_id, g.jd_id) for g in gs], compute_semantic_scores(gs)))     # cosine SBERT của 2 nút chính
    tmp = os.path.join(config.MODEL_DIR, f"old_tmp{a.tag}.pt")
    os.makedirs(RES, exist_ok=True)
    cols = ["cv_id", "jd_id", "config", "seed", "fold", "score"]
    rows, vrows = [], []
    for seed in range(a.seed0, a.seed0 + a.seeds):
        for f, pool, test in splits(gs):
            tr, va = val_split(pool, seed)
            torch.manual_seed(seed)
            model, _ = train(tr + va, gs[0].x.shape[1], num_epochs=config.NUM_EPOCHS, batch_size=config.BATCH_SIZE, lr=config.LEARNING_RATE,
                             patience=20, train_data=tr, val_data=va, save_path=tmp)
            g_va, g_te = compute_graph_scores(model, va), compute_graph_scores(model, test)
            s_va, s_te = (np.array([sb[(g.cv_id, g.jd_id)] for g in L]) for L in (va, test))
            norm = _minmax_fit(s_va)
            al = tune_alpha_jd(va, g_va, norm(s_va))
            for L, gsc, ssc, out in ((test, g_te, s_te, rows), (va, g_va, s_va, vrows)):
                out += [(g.cv_id, g.jd_id, "old_gcn", seed, f, float(x)) for g, x in zip(L, gsc)]
                out += [(g.cv_id, g.jd_id, "old_hybrid", seed, f, float(x)) for g, x in zip(L, al * gsc + (1 - al) * norm(ssc))]
            print(f"  seed {seed} fold {f}: α = {al:.2f}", flush=True)
        pd.DataFrame(rows, columns=cols).to_csv(os.path.join(RES, f"rjf_old{a.tag}.csv"), index=False)
        pd.DataFrame(vrows, columns=cols).to_csv(os.path.join(RES, f"rjf_old{a.tag}_val.csv"), index=False)
    if os.path.exists(tmp):
        os.remove(tmp)
    print("đã lưu")
