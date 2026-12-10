"""
Chuyển điểm liên tục của mô hình thành mức phù hợp 0..NUM_GRADES (resume-job-fit: 0 No Fit, 1 Potential Fit, 2 Good Fit)
bằng NUM_GRADES ngưỡng cố định t1 < t2 < ...: điểm < t1 -> 0, [t1, t2) -> 1, >= t2 -> 2.
Ngưỡng được chọn trên tập VALIDATION (không bao giờ trên tập kiểm tra). Vì ngưỡng cố định, mức của một CV chỉ phụ thuộc điểm
của chính nó: thêm CV mới vào cùng JD không làm đổi mức của các CV cũ.
"""
import numpy as np
from sklearn.metrics import balanced_accuracy_score, cohen_kappa_score, f1_score

import config


def apply(scores, th):
    return np.searchsorted(np.asarray(th), scores, side="right")


OBJECTIVES = {
    "qwk": lambda g, p: cohen_kappa_score(g, p, weights="quadratic"),
    "macro_f1": lambda g, p: f1_score(g, p, average="macro"),
    "balanced_acc": lambda g, p: balanced_accuracy_score(g, p),
}


def fit_thresholds(scores, grades, objective="macro_f1", iters=6):
    """Khởi tạo bằng cách khớp tỉ lệ từng mức, rồi dò từng ngưỡng (coordinate descent) tối đa hóa `objective`. Trả về (ngưỡng, giá trị)."""
    n = config.NUM_GRADES
    th = list(np.quantile(scores, np.cumsum([np.mean(grades == g) for g in range(n)])))
    grid = np.unique(np.quantile(scores, np.linspace(0.01, 0.99, 300)))
    obj = lambda t: OBJECTIVES[objective](grades, apply(scores, t))
    best = obj(th)
    for _ in range(iters):
        moved = False
        for i in range(n):
            lo = th[i - 1] if i else -np.inf
            hi = th[i + 1] if i < n - 1 else np.inf
            for c in grid[(grid > lo) & (grid < hi)]:
                cand = th.copy()
                cand[i] = c
                k = obj(cand)
                if k > best + 1e-9:
                    best, th, moved = k, cand, True
        if not moved:
            break
    return [float(x) for x in th], float(best)


def level_metrics(grades, pred):
    """Độ đo phân mức: khớp chính xác, QWK, macro-F1."""
    return {"accuracy": float(np.mean(pred == grades)), "qwk": float(cohen_kappa_score(grades, pred, weights="quadratic")),
            "macro_f1": float(f1_score(grades, pred, average="macro"))}


_s = np.array([0.1, 0.2, 0.3, 0.6, 0.7, 0.9])
_th, _v = fit_thresholds(_s, np.array([0, 0, 1, 1, 2, 2]))
assert len(_th) == config.NUM_GRADES and list(apply(_s, _th)) == [0, 0, 1, 1, 2, 2] and _v == 1.0
