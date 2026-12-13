import logging
import random

from django.contrib import messages as flash
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.core.properties import message
from apps.keigo.pdf import KeigoPdfFontError
from apps.keigo.views import _pagination_query, _pdf_response

from . import pdf as grammar_pdf
from . import services
from .models import GrammarCompareGroup, GrammarPattern, UserGrammarProgress, chapter_name_vi

PAGE_SIZE = 20
COMPARE_PAGE_SIZE = 12  # đo ở 1280x860 và 375px: 12 nhóm ~ một màn hình rưỡi trên điện thoại
logger = logging.getLogger(__name__)


def _session_key(category):
    return f"grammar_quiz:{category}"


def _seed_key(category):
    return f"grammar_quiz_seed:{category}"


def _chapter(category):
    patterns = list(GrammarPattern.objects.filter(category=category))
    if not patterns:
        raise Http404
    names = [c for c, _ in services.ordered_chapters()]
    return patterns, names.index(category) + 1


def _index(request, total):
    """?i= (1-based) kẹp vào [1, total]."""
    try:
        return min(max(int(request.GET.get("i", 1)), 1), total)
    except ValueError:
        return 1


@login_required
def index_view(request):
    """Lưới chương có tiến độ; có ?q= thì thành trang kết quả tìm trên cả 500 mẫu."""
    query = (request.GET.get("q") or "").strip()
    context = {"query": query, "total_count": GrammarPattern.objects.count(), "active_nav": "grammar",
               "compare_count": GrammarCompareGroup.objects.count()}
    if query:
        qs = GrammarPattern.objects.filter(
            Q(pattern__icontains=query) | Q(meaning_vi__icontains=query) | Q(example_jp__icontains=query)
        )
        paginator = Paginator(qs, PAGE_SIZE)
        context.update(
            page_obj=paginator.get_page(request.GET.get("page")),
            paginator=paginator,
            pagination_query=_pagination_query(request),
        )
    else:
        mastered = services.mastered_by_chapter(request.user)
        context["chapters"] = [
            {"no": i, "jp": c, "vi": chapter_name_vi(c), "count": n, "mastered": mastered.get(c, 0),
             "percent": round(100 * mastered.get(c, 0) / n)}
            for i, (c, n) in enumerate(services.ordered_chapters(), start=1)
        ]
        context["mastered_total"] = sum(mastered.values())
    return render(request, "grammar/index.html", context)


@login_required
def chapter_view(request, category):
    """Học từng mẫu: một mẫu một màn hình, ?i= chọn mẫu mở đầu. Cả chương render sẵn
    (mỗi mẫu một <section hidden>) để JS chuyển trước/sau không cần request — như flashcard."""
    patterns, no = _chapter(category)
    i = _index(request, len(patterns))
    mastered = services.mastered_ids(request.user, patterns)
    groups = services.compare_groups_in(patterns)
    slides = [
        {"n": n, "pattern": p, "is_mastered": p.id in mastered, "percent": round(100 * n / len(patterns)),
         "compare_groups": [(g, [it.pattern for it in g.items.all() if it.pattern_id != p.id])
                            for g in groups if any(it.pattern_id == p.id for it in g.items.all())]}
        for n, p in enumerate(patterns, start=1)
    ]
    context = {
        "slides": slides,
        "pattern": patterns[i - 1],
        "i": i,
        "total": len(patterns),
        "mastered_count": len(mastered),
        "no": no,
        "jp": category,
        "vi": chapter_name_vi(category),
        "active_nav": "grammar",
    }
    return render(request, "grammar/chapter.html", context)


@login_required
def compare_index_view(request):
    """Danh sách nhóm mẫu dễ nhầm, phân trang (trang không dài ra)."""
    groups = GrammarCompareGroup.objects.all()
    paginator = Paginator(groups, COMPARE_PAGE_SIZE)
    return render(request, "grammar/compare_index.html", {
        "page_obj": paginator.get_page(request.GET.get("page")), "paginator": paginator,
        "pagination_query": _pagination_query(request), "active_nav": "grammar",
    })


@login_required
def compare_detail_view(request, pk):
    """Một nhóm: mẹo nhớ + từng mẫu (dùng khi nào, câu đối chiếu, link về trang học mẫu đó)."""
    group = get_object_or_404(GrammarCompareGroup.objects.prefetch_related("items__pattern"), pk=pk)
    items = [(it, services.study_position(it.pattern)) for it in group.items.all()]
    return render(request, "grammar/compare_detail.html", {"group": group, "items": items, "active_nav": "grammar"})


@login_required
def chapter_pdf_view(request, category):
    """PDF cả chương (mẫu + bài tập + đáp án). Mặc định mở xem trong tab mới; ?download=1 tải về."""
    patterns, no = _chapter(category)
    try:
        data = grammar_pdf.build_chapter_pdf(category, no, chapter_name_vi(category), patterns)
    except KeigoPdfFontError:
        logger.exception("Thieu font khi sinh PDF ngu phap")
        flash.error(request, message("keigo.pdf.error.font_missing"))
        return redirect(reverse("grammar:chapter", args=[category]))
    return _pdf_response(request, data, grammar_pdf.chapter_pdf_filename(no))


@login_required
def mixed_pdf_view(request):
    """Tab "Bài tập ngữ pháp" ở trang Luyện tập: ?chapter= (lặp được) -> một PDF trộn bài tập
    các chương đã chọn + đáp án; ?count= số câu bốc ngẫu nhiên (thiếu/sai -> 50).
    Mỗi lần xuất một bộ câu và thứ tự mới."""
    back = reverse("practice_sheets:create") + "#grammar"
    names = [c for c, _ in services.ordered_chapters()]
    chosen = [c for c in names if c in request.GET.getlist("chapter")]  # giữ thứ tự sách, bỏ chương lạ
    if not chosen:
        flash.error(request, message("grammar.mixed.error.no_chapter"))
        return redirect(back)
    try:
        limit = max(1, int(request.GET.get("count", "")))
    except ValueError:
        limit = services.MIXED_DEFAULT_COUNT
    questions = services.mixed_questions(chosen, random.randrange(2**31), limit)
    lines = [f"{names.index(c) + 1}. {chapter_name_vi(c) or c}" for c in chosen]
    try:
        data = grammar_pdf.build_mixed_exercises_pdf(lines, questions)
    except KeigoPdfFontError:
        logger.exception("Thieu font khi sinh PDF bai tap ngu phap")
        flash.error(request, message("keigo.pdf.error.font_missing"))
        return redirect(back)
    return _pdf_response(request, data, grammar_pdf.mixed_pdf_filename(len(chosen)))


@login_required
def quiz_view(request, category):
    """Kiểm tra cuối chương: ?i= là câu số mấy; câu đã trả lời thì hiện đúng/sai.
    ?moi=1 làm lại từ đầu; i > số câu thì hiện kết quả."""
    patterns, no = _chapter(category)
    key, seed_key = _session_key(category), _seed_key(category)
    if request.GET.get("moi") or key not in request.session or seed_key not in request.session:
        request.session[key] = {}
        request.session[seed_key] = random.randrange(2**31)  # lượt mới -> thứ tự câu mới
        if request.GET.get("moi"):
            return redirect(reverse("grammar:quiz", args=[category]))
    answers = request.session[key]
    questions = services.quiz_questions(patterns, request.session[seed_key], services.QUIZ_PER_PATTERN)
    score = sum(1 for q in questions if answers.get(q["key"]) == q["answer_id"])
    context = {"no": no, "jp": category, "vi": chapter_name_vi(category), "total": len(questions),
               "active_nav": "grammar", "score": score}

    try:
        i = int(request.GET.get("i", 1))
    except ValueError:
        i = 1
    if i > len(questions):
        wrong_ids = {q["pattern"].id for q in questions if answers.get(q["key"]) != q["answer_id"]}
        context.update(result=True, wrong=[(n, p) for n, p in enumerate(patterns, start=1) if p.id in wrong_ids])
        return render(request, "grammar/quiz.html", context)

    i = max(i, 1)
    question = questions[i - 1]
    chosen = answers.get(question["key"])
    is_correct = chosen == question["answer_id"]
    context.update(
        i=i,
        percent=round(100 * (i - 1) / len(questions)),
        question=question,
        chosen=chosen,
        answered=chosen is not None,
        is_correct=is_correct,
        pattern=question["pattern"],
        now_mastered=is_correct and UserGrammarProgress.objects.filter(
            user=request.user, pattern=question["pattern"], is_mastered=True).exists(),
    )
    return render(request, "grammar/quiz.html", context)


@login_required
@require_POST
def quiz_answer_view(request, category):
    """Chấm một câu rồi redirect về chính câu đó (PRG — F5 không chấm lại)."""
    patterns, _ = _chapter(category)
    seed = request.session.get(_seed_key(category))
    if seed is None:  # chưa mở lượt làm bài -> không biết câu số i là câu nào
        return redirect(reverse("grammar:quiz", args=[category]))
    questions = services.quiz_questions(patterns, seed, services.QUIZ_PER_PATTERN)
    try:
        i = int(request.POST["i"])
        chosen = request.POST["option"]
        question = questions[i - 1]
    except (KeyError, ValueError, IndexError):
        return redirect(reverse("grammar:quiz", args=[category]))
    answers = request.session.setdefault(_session_key(category), {})
    if question["key"] not in answers:
        answers[question["key"]] = chosen
        request.session.modified = True
        pattern = question["pattern"]
        sibling_wrong = any(
            answers.get(q["key"]) not in (None, q["answer_id"])
            for q in questions if q["pattern"].id == pattern.id and q["key"] != question["key"]
        )
        is_correct = chosen == question["answer_id"]
        services.record_answer(request.user, pattern, is_correct, mastered=is_correct and not sibling_wrong)
    return redirect(f"{reverse('grammar:quiz', args=[category])}?i={i}")
