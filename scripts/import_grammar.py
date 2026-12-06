"""
Đẩy 500 mẫu ngữ pháp (docs/data/grammar/grammar_pattern.csv) và bài tập
(docs/data/grammar/grammar_exercise.csv) lên Supabase.

    # 1. chạy thử — kiểm file + so với DB, KHÔNG ghi gì (mặc định)
    python scripts/import_grammar.py

    # 2. ghi thật, người tạo là tài khoản dat
    python scripts/import_grammar.py --apply --as-user dat

CSV xuất một lần từ bảng grammar_pattern của bjt.db (BJT-WEB). Logic ở apps/grammar/importer.py:
idempotent theo pattern. Một transaction; lỗi ở đâu rollback hết.
"""
import argparse
import sys

from _vocab_common import BASE_DIR, DIM, GREEN, RED, RESET, YELLOW, DryRun, act_as, say, setup_django

DEFAULT_CSV = BASE_DIR / "docs" / "data" / "grammar" / "grammar_pattern.csv"
DEFAULT_EX_CSV = BASE_DIR / "docs" / "data" / "grammar" / "grammar_exercise.csv"
DEFAULT_CMP_CSV = BASE_DIR / "docs" / "data" / "grammar" / "grammar_compare.csv"


def main():
    ap = argparse.ArgumentParser(description="Nhập mẫu ngữ pháp lên Supabase.")
    ap.add_argument("--csv", default=str(DEFAULT_CSV), help="File CSV (mặc định docs/data/grammar/grammar_pattern.csv).")
    ap.add_argument("--exercise-csv", default=str(DEFAULT_EX_CSV), help="File bài tập.")
    ap.add_argument("--compare-csv", default=str(DEFAULT_CMP_CSV), help="File nhóm so sánh mẫu dễ nhầm.")
    ap.add_argument("--apply", action="store_true", help="Ghi thật. Không có cờ này thì chỉ chạy thử.")
    ap.add_argument("--as-user", metavar="USERNAME", help="Ghi created_by/updated_by là user này.")
    ap.add_argument("--settings", default="config.settings.supabase", help="DJANGO_SETTINGS_MODULE.")
    args = ap.parse_args()

    setup_django(args.settings)
    from django.db import transaction

    from apps.core import middleware
    from apps.grammar import importer

    say(YELLOW if args.apply else GREEN, "MODE", "GHI THẬT" if args.apply else "CHẠY THỬ (không ghi gì)")
    rows = importer.read_rows(args.csv)
    say(DIM, "FILE", f"{args.csv} — {len(rows)} mẫu")

    ex_rows = importer.read_rows(args.exercise_csv)
    say(DIM, "FILE", f"{args.exercise_csv} — {len(ex_rows)} câu bài tập")
    from apps.grammar.models import GrammarPattern
    known = {r["pattern"].strip() for r in rows} | set(GrammarPattern.objects.values_list("pattern", flat=True))

    cmp_rows = importer.read_rows(args.compare_csv)
    say(DIM, "FILE", f"{args.compare_csv} — {len(cmp_rows)} nhóm so sánh")
    errors = (importer.validate(rows)
              + [(f"bt {n}", m) for n, m in importer.validate_exercises(ex_rows, known)]
              + [(f"ss {n}", m) for n, m in importer.validate_compare(cmp_rows, known)])
    if errors:
        for line, msg in errors:
            say(RED, f"  dòng {line!s:>6}", msg)
        say(RED, "DỪNG", f"{len(errors)} lỗi trong file — sửa rồi chạy lại.")
        sys.exit(1)

    act_as(args.as_user)
    try:
        with transaction.atomic():
            new, updated, same = importer.apply_rows(rows)
            ex = importer.apply_exercises(ex_rows)
            cmp = importer.apply_compare(cmp_rows)
            if not args.apply:
                raise DryRun
    except DryRun:
        say(GREEN, "ROLLBACK", "Chạy thử xong — đã huỷ mọi thay đổi.")
    finally:
        middleware._thread_locals.user = None

    print(f"\n  Tạo mới    : {new}\n  Cập nhật   : {updated}\n  Giữ nguyên : {same}")
    print(f"  Bài tập (tính theo mẫu) — mới {ex[0]}, cập nhật {ex[1]}, giữ nguyên {ex[2]}")
    print(f"  Nhóm so sánh — mới {cmp[0]}, cập nhật {cmp[1]}, giữ nguyên {cmp[2]}, xoá {cmp[3]}")
    if not args.apply:
        print(f"\nChạy lại với {YELLOW}--apply{RESET} để ghi thật.")


if __name__ == "__main__":
    main()
