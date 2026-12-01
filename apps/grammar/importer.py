"""Nhập docs/data/grammar/grammar_pattern.csv (idempotent theo `pattern`)
và grammar_exercise.csv (thay cả cụm bài tập của mỗi mẫu có trong file)."""
import csv

from .models import GrammarExercise, GrammarPattern
from .services import BLANK

FIELDS = ["meaning_vi", "connection_form", "example_jp", "example_vi", "level", "category", "note"]


def read_rows(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def validate(rows):
    """Danh sách (số dòng, lỗi). Dòng 1 là tiêu đề nên dữ liệu bắt đầu từ 2."""
    errors, seen = [], set()
    for i, r in enumerate(rows, start=2):
        p = (r.get("pattern") or "").strip()
        if not p or not (r.get("meaning_vi") or "").strip():
            errors.append((i, "thiếu pattern hoặc meaning_vi"))
        elif p in seen:
            errors.append((i, f"trùng pattern {p}"))
        seen.add(p)
    return errors


def apply_rows(rows):
    """Tạo mới / cập nhật theo pattern; thứ tự dòng trong file = display_order. Trả (new, updated, same)."""
    existing = {g.pattern: g for g in GrammarPattern.objects.all()}
    new = updated = same = 0
    for order, r in enumerate(rows, start=1):
        values = {k: (r.get(k) or "").strip() for k in FIELDS}
        values["display_order"] = order
        obj = existing.get(r["pattern"].strip())
        if obj is None:
            GrammarPattern.objects.create(pattern=r["pattern"].strip(), **values)
            new += 1
        elif any(getattr(obj, k) != v for k, v in values.items()):
            for k, v in values.items():
                setattr(obj, k, v)
            obj.save()
            updated += 1
        else:
            same += 1
    return new, updated, same


EX_FIELDS = ["sentence_jp", "answer", "wrong_1", "wrong_2", "wrong_3", "translation_vi", "explanation_vi"]


def _ex_values(r):
    return {k: (r.get(k) or "").strip() for k in EX_FIELDS}


def validate_exercises(rows, known_patterns):
    """Như `validate`, cho file bài tập. `known_patterns`: tên mẫu đã/sẽ có trong DB."""
    errors, seen = [], set()
    for i, r in enumerate(rows, start=2):
        p, v = (r.get("pattern") or "").strip(), _ex_values(r)
        options = [v["answer"], v["wrong_1"], v["wrong_2"], v["wrong_3"]]
        if p not in known_patterns:
            errors.append((i, f"không có mẫu {p!r}"))
        elif v["sentence_jp"].count(BLANK) != 1:
            errors.append((i, f"câu phải có đúng một {BLANK}"))
        elif not all(options) or len(set(options)) < 4:
            errors.append((i, "cần 4 lựa chọn khác nhau"))
        elif v["sentence_jp"] in seen:
            errors.append((i, "trùng câu"))
        seen.add(v["sentence_jp"])
    return errors


def apply_exercises(rows):
    """Mỗi mẫu có trong file: nếu cụm bài tập khác DB thì xoá và tạo lại theo file (sửa/xoá câu
    trong CSV là đủ, tiến độ học viên gắn với mẫu nên không mất). Trả (new, updated, same) tính theo mẫu."""
    by_pattern = {}
    for r in rows:
        by_pattern.setdefault(r["pattern"].strip(), []).append(_ex_values(r))
    patterns = {p.pattern: p for p in GrammarPattern.objects.filter(pattern__in=by_pattern)}
    new = updated = same = 0
    for name, items in by_pattern.items():
        p = patterns[name]
        old = list(p.exercises.order_by("display_order").values(*EX_FIELDS))
        if old == items:
            same += 1
            continue
        if old:
            updated += 1
        else:
            new += 1
        p.exercises.all().delete()
        for n, values in enumerate(items, start=1):
            GrammarExercise.objects.create(pattern=p, display_order=n, **values)
    return new, updated, same
