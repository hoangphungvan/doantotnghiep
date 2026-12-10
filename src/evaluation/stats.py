"""Kiểm định thống kê dùng chung: paired bootstrap trên truy vấn và hiệu chỉnh Holm. RES = thư mục kết quả."""
import os

import numpy as np

from src.evaluation.metrics import ndcg_at_k

RES = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "report", "results")
PRIMARY = "MaxSim (mức yêu cầu)"   # giả thuyết chính do giảng viên đặt trước: kiểm định riêng, không đưa vào họ Holm


def paired_boot(ga, gb, n=2000, seed=0):
    """Hiệu NDCG@10 (a − b) theo từng truy vấn, bootstrap ghép cặp trên truy vấn: trả (hiệu, CI95, p hai phía)."""
    qs = list(ga)
    nd = lambda g: ndcg_at_k([r for r, _ in g], [x for _, x in g], 10)
    da = np.array([nd(ga[q]) - nd(gb[q]) for q in qs])
    rng = np.random.default_rng(seed)
    bs = np.array([da[rng.integers(0, len(da), len(da))].mean() for _ in range(n)])
    p = 2 * min((bs <= 0).mean(), (bs >= 0).mean())
    return float(da.mean()), [float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))], float(min(p, 1.0))


def holm(res):
    """res: list [tên, hiệu, CI, p]; nối thêm p hiệu chỉnh. Holm chỉ trên các baseline phụ; giả thuyết chính giữ nguyên p."""
    sec = sorted((r for r in res if r[0] != PRIMARY), key=lambda r: r[3])
    mx = 0.0
    for k, r in enumerate(sec):
        mx = max(mx, min(1.0, (len(sec) - k) * r[3]))
        r.append(mx)
    for r in res:
        if r[0] == PRIMARY:
            r.append(r[3])
    return len(sec)


_r = [["a", 0, 0, 0.01], ["b", 0, 0, 0.04], [PRIMARY, 0, 0, 0.03]]
holm(_r)
assert [r[4] for r in _r] == [0.02, 0.04, 0.03]


def load_runs(prefix, val=False):
    """Đọc kết quả của một phương pháp có huấn luyện: report/results/<prefix>.csv và các mảnh chạy song song <prefix>_s<seed>.csv
    (hoặc bản _val). Trả về DataFrame gộp, hoặc None nếu chưa chạy."""
    import glob
    import pandas as pd
    suf = "_val.csv" if val else ".csv"
    fs = [f for f in glob.glob(os.path.join(RES, prefix + suf)) + glob.glob(os.path.join(RES, f"{prefix}_s[0-9]*{suf}"))
          if val or not f.endswith("_val.csv")]
    return pd.concat([pd.read_csv(f) for f in fs]).drop_duplicates() if fs else None
