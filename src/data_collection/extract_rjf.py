"""
Trích xuất bằng LLM (Gemini, cần khóa API trong .env) cho mọi CV và JD của resume-job-description-fit. Có cache, chạy lại chỉ làm phần còn thiếu.
  mặc định : trích xuất MỨC YÊU CẦU cho mô hình chính (schema JSON r1) -> data/cache/req_cache.json   (đã có sẵn trong repo)
  --old    : trích xuất 6 nhóm thực thể cho phương pháp nền cũ (GCN 14 nút) -> data/cache/entity_cache.json
Ghi cache sau mỗi 100 văn bản; văn bản lỗi được thử lại tối đa --passes lượt.
Chạy: python src/data_collection/extract_rjf.py [--old] [--workers 4] [--passes 4] [--limit N]
"""
import argparse
import os
import sys
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from src.data_collection.rjf import load, pairs
from src.extraction import entity_extractor as E
from src.extraction import requirement_extractor as R


def texts():
    df = pd.concat(load().values())
    return [(t, "CV") for t in sorted(df.resume_text.unique())] + [(t, "JD") for t in sorted(df.job_description_text.unique())]


def old_missing(todo):
    return [x for x in todo if not E.get_cached_entity(E.get_cache_key(x[0]))]


def old_one(x):
    """Trích xuất nhóm thực thể KHÔNG ghi cache trong luồng phụ (ghi ở luồng chính, tránh hai luồng cùng ghi file)."""
    return x, E.extract_entities(x[0], use_cache=False)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--old", action="store_true", help="trích xuất nhóm thực thể cho phương pháp nền cũ")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--passes", type=int, default=4)
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    if a.old:                                             # chỉ các văn bản mô hình chính dùng (cùng tập cặp), đỡ lượt gọi API
        _, cv, jd = pairs()
        todo = [(t, "CV") for t in sorted(set(cv.values()))] + [(t, "JD") for t in sorted(set(jd.values()))]
    else:
        todo = texts()
    todo = todo[: a.limit] if a.limit else todo
    print("tổng văn bản:", len(todo), flush=True)
    for p in range(a.passes):
        miss = old_missing(todo) if a.old else [x for x in todo if R._key(x[0], x[1]) not in R._load()]
        print(f"lượt {p}: còn {len(miss)} văn bản chưa có", flush=True)
        if not miss:
            break
        with ThreadPoolExecutor(a.workers) as ex:
            for i in range(0, len(miss), 100):
                if a.old:
                    for (t, _), ents in ex.map(old_one, miss[i:i + 100]):
                        if any(ents.values()):
                            E.set_cached_entity(E.get_cache_key(t), ents, save=False)
                    E.save_entire_cache()
                else:
                    list(ex.map(lambda x: R.extract_requirements(*x), miss[i:i + 100]))
                    R.save_cache()
                print(f"  đã xử lý {min(i + 100, len(miss))}/{len(miss)}", flush=True)
    left = len(old_missing(todo)) if a.old else sum(R._key(t, k) not in R._load() for t, k in todo)
    print("xong, còn thiếu:", left)
