"""
Chấm MỘT cặp (JD, CV) bằng mô hình đã huấn luyện (models/req_model.pt, sinh bởi train_req.py --final):
  điểm (số thực, càng cao càng phù hợp) -> mức phù hợp 0/1/2 (2 ngưỡng cố định) -> lời giải thích theo từng yêu cầu của JD.
Đầu vào là kết quả trích xuất (requirement_extractor.extract_requirements) của JD và CV; đây là phần lõi mà dịch vụ cho backend gọi.

Thử nhanh: python src/inference/req_predict.py <tệp JD .txt> <tệp CV .txt>
"""
import os
import sys

import torch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import config
from src.evaluation.calibrate_thresholds import apply
from src.modeling.req_model import ReqGNN
from src.representation.req_graph import YEAR_SCALE, Embedder, build_pair_graph


class Scorer:
    def __init__(self, path=None):
        ck = torch.load(path or os.path.join(config.MODEL_DIR, "req_model.pt"), weights_only=False)
        self.m = ReqGNN(ck["dims"], **ck["kw"])
        self.m.load_state_dict(ck["state"])
        self.m.eval()
        self.th, self.emb = ck["thresholds"], Embedder()

    def predict(self, jd, cv, emb=None):
        """jd, cv: dict trích xuất {'level', 'total_years', 'items': [...]}; emb: nguồn vector (mặc định cache npz / BGE-M3).
        Trả về dict điểm, mức, lời giải thích."""
        if not jd["items"] or not cv["items"]:
            raise ValueError("JD và CV đều cần ít nhất một mục trích xuất được")
        g = build_pair_graph(cv, jd, emb or self.emb)
        from torch_geometric.data import Batch
        with torch.no_grad():
            score = float(self.m(Batch.from_data_list([g])))
        w, c, s = self.m.last
        level = int(apply([score], self.th)[0])
        return {"score": score, "level": level, "level_name": config.GRADE_LABELS[level], "explanation": explain(g, jd, cv, w, c, s)}


def explain(g, jd, cv, w, c, s):
    """Mỗi yêu cầu: trọng số (attention), độ phủ σ(c), đã đáp ứng (σ >= 0,5) hay chưa, mục CV làm bằng chứng (cạnh điểm cao nhất).
    Thêm khoảng thiếu về cấp độ / số năm nếu CV thấp hơn JD, và một câu tóm tắt."""
    ei = g["req", "match", "item"].edge_index
    reqs = []
    for r, x in enumerate(jd["items"]):
        es = (ei[0] == r).nonzero().flatten().tolist()
        best = max(es, key=lambda k: float(s[k])) if es else None
        cov = float(torch.sigmoid(c[r]))
        reqs.append({"requirement": x["text"], "type": x["type"], "required": bool(x["required"]), "weight": round(float(w[r]), 3),
                     "coverage": round(cov, 3), "met": cov >= 0.5,
                     "evidence": cv["items"][int(ei[1, best])]["text"] if best is not None else None})
    gap = g["spec", "cmp", "spec"].edge_attr[:, 1].tolist()
    gaps = []
    if gap[0] > 0:
        gaps.append(f"cấp độ thấp hơn yêu cầu ({cv['level']} < {jd['level']})")
    if gap[1] > 0:
        gaps.append(f"thiếu khoảng {gap[1] * YEAR_SCALE:.0f} năm kinh nghiệm")
    met = [x for x in reqs if x["met"]]
    must = [x for x in reqs if x["required"]]
    miss = [x["requirement"] for x in sorted(reqs, key=lambda x: (not x["required"], -x["weight"])) if not x["met"]][:3]   # bắt buộc trước
    summary = (f"Đáp ứng {len(met)}/{len(reqs)} yêu cầu ({sum(x['met'] for x in must)}/{len(must)} yêu cầu bắt buộc)."
               + (f" Chưa đáp ứng: {', '.join(miss)}." if miss else "") + (f" Ngoài ra {'; '.join(gaps)}." if gaps else ""))
    return {"summary": summary, "requirements": reqs, "gaps": gaps}


if __name__ == "__main__":
    import json
    from src.extraction.requirement_extractor import extract_requirements, save_cache
    jd, cv = (extract_requirements(open(p, encoding="utf-8").read(), k) for p, k in ((sys.argv[1], "JD"), (sys.argv[2], "CV")))
    save_cache()
    print(json.dumps(Scorer().predict(jd, cv), ensure_ascii=False, indent=1))
