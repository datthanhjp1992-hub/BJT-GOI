"""Logic học/kiểm tra ngữ pháp — view chỉ lắp context (spec.md rule 6)."""
import random
import re

from django.db.models import Count
from django.utils import timezone

from .models import CHAPTERS, GrammarCompareGroup, GrammarExercise, GrammarPattern, UserGrammarProgress

BLANK = "（　　）"
_PARENS = re.compile(r"\(.*?\)|（.*?）")
_SEPS = re.compile(r"[・/／、…]")


def ordered_chapters():
    """[(tên chương, số mẫu)] theo thứ tự sách; chương lạ (không có trong CHAPTERS) xếp cuối."""
    counts = dict(GrammarPattern.objects.exclude(category="").values_list("category").annotate(n=Count("id")))
    order = {c: i for i, c in enumerate(CHAPTERS)}
    return sorted(counts.items(), key=lambda kv: (order.get(kv[0], len(CHAPTERS)), kv[0]))


def mastered_by_chapter(user):
    """{chương: số mẫu đã thuộc} của user."""
    return dict(
        UserGrammarProgress.objects.filter(user=user, is_mastered=True)
        .values_list("pattern__category").annotate(n=Count("id"))
    )


def mastered_ids(user, patterns):
    return set(
        UserGrammarProgress.objects.filter(user=user, is_mastered=True, pattern__in=patterns)
        .values_list("pattern_id", flat=True)
    )


def display_form(pattern):
    """'〜につけ(て)' -> 'につけ(て)' — chữ hiện trên nút lựa chọn."""
    return pattern.lstrip("〜～")


def _cores(pattern):
    """Các dạng có thể xuất hiện nguyên văn trong câu ví dụ, dài trước: '〜ぬきで／〜ぬきに(は)' -> [...]."""
    text = _PARENS.sub("", pattern)
    parts = [p.strip("〜～ ") for p in _SEPS.split(text)]
    return sorted({p for p in parts if p}, key=len, reverse=True)


def build_question(pattern, chapter_patterns):
    """Một câu hỏi 4 lựa chọn cho `pattern`, đáp án nhiễu lấy từ cùng chương.

    Kiểu 'cloze': che dạng mẫu trong câu ví dụ (khớp được 437/500 mẫu). Mẫu chia động từ
    không khớp chữ thì hỏi kiểu 'meaning': cho nghĩa, chọn mẫu.
    Seed theo pattern.id để tải lại trang không đổi thứ tự lựa chọn."""
    rng = random.Random(pattern.id)
    others = [p for p in chapter_patterns if p.id != pattern.id]
    options = rng.sample(others, min(3, len(others))) + [pattern]
    rng.shuffle(options)

    prompt, kind = pattern.meaning_vi, "meaning"
    for core in _cores(pattern.pattern):
        if core in pattern.example_jp:
            prompt, kind = pattern.example_jp.replace(core, BLANK, 1), "cloze"
            break
    return {
        "key": f"p{pattern.id}",
        "pattern": pattern,
        "kind": kind,
        "prompt": prompt,
        "options": [{"id": str(o.id), "text": display_form(o.pattern)} for o in options],
        "answer_id": str(pattern.id),
    }


def exercise_question(exercise, pattern):
    """Câu hỏi từ bài tập soạn tay; id lựa chọn chính là chữ của lựa chọn."""
    options = [exercise.answer, exercise.wrong_1, exercise.wrong_2, exercise.wrong_3]
    random.Random(exercise.id).shuffle(options)
    return {
        "key": f"e{exercise.id}",
        "pattern": pattern,
        "kind": "cloze",
        "prompt": exercise.sentence_jp,
        "options": [{"id": t, "text": t} for t in options],
        "answer_id": exercise.answer,
        "exercise": exercise,
    }


QUIZ_PER_PATTERN = 2  # bài kiểm tra chương (chấm điểm): tối đa ngần ấy câu mỗi mẫu


def quiz_questions(patterns, seed=None, per_pattern=None):
    """Câu hỏi của bài kiểm tra chương: mẫu có bài tập soạn tay thì hỏi hết các câu đó; chưa có
    thì một câu kiểu cũ (che mẫu trong câu ví dụ). Có `seed` (mỗi lượt làm bài một seed) thì tráo
    thứ tự, cố để hai câu cùng mẫu không đứng liền nhau; cùng seed luôn ra cùng thứ tự.
    `per_pattern` (cần `seed`): mỗi mẫu chỉ bốc ngẫu nhiên tối đa chừng ấy câu, cùng seed cùng bộ câu."""
    exercises = {}
    for e in GrammarExercise.objects.filter(pattern__in=patterns):
        exercises.setdefault(e.pattern_id, []).append(e)
    questions = []
    for p in patterns:
        if p.id in exercises:
            chosen = exercises[p.id]
            if per_pattern is not None and seed is not None and len(chosen) > per_pattern:
                chosen = sorted(chosen, key=lambda e: (e.display_order, e.id))  # thứ tự cố định trước khi bốc
                chosen = random.Random(f"{seed}:{p.id}").sample(chosen, per_pattern)
            questions += [exercise_question(e, p) for e in chosen]
        else:
            questions.append(build_question(p, patterns))
    if seed is not None:
        _shuffle(questions, seed)
    return questions


def _shuffle(questions, seed):
    rng = random.Random(seed)
    for _ in range(200):  # chương chỉ 1 mẫu thì không tránh được, giữ lần tráo cuối
        rng.shuffle(questions)
        if all(a["pattern"].id != b["pattern"].id for a, b in zip(questions, questions[1:])):
            break


MIXED_DEFAULT_COUNT = 50  # số câu mặc định của đề trộn nhiều chương (tab Luyện tập)


def mixed_questions(categories, seed, limit=None):
    """Bài tập của nhiều chương trộn chung một đề. Câu dựng theo từng chương (đáp án nhiễu vẫn
    cùng chương như bài kiểm tra chương) rồi mới tráo cả đề. Có `limit` thì bốc ngẫu nhiên chừng
    ấy câu, rải đều: mỗi mẫu một câu trước, đủ vòng rồi mới tới câu thứ hai của mẫu."""
    questions = []
    for category in categories:
        questions += quiz_questions(list(GrammarPattern.objects.filter(category=category)))
    rng = random.Random(seed)
    if limit is not None and len(questions) > limit:
        pools = {}
        for q in questions:
            pools.setdefault(q["pattern"].id, []).append(q)
        ranked = []
        for pool in pools.values():
            rng.shuffle(pool)
            ranked += [(i, rng.random(), q) for i, q in enumerate(pool)]
        ranked.sort(key=lambda t: t[:2])
        questions = [q for _, _, q in ranked[:limit]]
    _shuffle(questions, rng.random())
    return questions


def record_answer(user, pattern, is_correct, mastered=None):
    """Đúng -> đã thuộc; sai -> bỏ đánh dấu đã thuộc (phải học lại mẫu đó).
    `mastered` ghi đè khi mẫu có nhiều câu: đúng câu này nhưng đã sai câu khác thì vẫn chưa thuộc."""
    progress, _ = UserGrammarProgress.objects.get_or_create(user=user, pattern=pattern)
    progress.is_mastered = is_correct if mastered is None else mastered
    if is_correct:
        progress.correct_count += 1
    else:
        progress.wrong_count += 1
    progress.last_answered_at = timezone.now()
    progress.save()
    return progress


def compare_groups_in(patterns):
    """Các nhóm so sánh có ít nhất một mẫu trong `patterns` (một chương), theo thứ tự nhóm — cho trang học + PDF chương."""
    return list(GrammarCompareGroup.objects.filter(items__pattern__in=patterns).distinct()
                .prefetch_related("items__pattern"))


def study_position(pattern):
    """Số thứ tự (?i=) của mẫu trong trang học chương của nó."""
    ids = list(GrammarPattern.objects.filter(category=pattern.category).values_list("id", flat=True))
    return ids.index(pattern.id) + 1
