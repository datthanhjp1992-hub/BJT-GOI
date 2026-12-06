"""PDF một chương ngữ pháp: từng mẫu (nghĩa, cách nối, ví dụ, ghi chú) -> trang bài tập -> trang đáp án.

Dùng lại font/markup/khung trang của apps/keigo/pdf.py (ipag + DejaVu kèm sẵn trong repo, chạy
được trên Render). Sinh mới mỗi lần, không lưu file. Thiếu font -> KeigoPdfFontError.
"""
from reportlab.lib.pagesizes import A4
from reportlab.platypus import KeepTogether, PageBreak, Paragraph, Spacer, Table, TableStyle

from apps.core.properties import label
from apps.keigo.pdf import MARGIN, PANEL, _ensure_fonts, _runs, _styles, build_document

from . import services

MARKS = ("(1)", "(2)", "(3)", "(4)")
# Seed cố định: PDF in lúc nào cũng cùng thứ tự câu, hai câu cùng mẫu vẫn tách nhau.
PDF_SEED = 0


def chapter_pdf_filename(no):
    return f"ngu-phap-chuong-{no}.pdf"


def _pattern_flowables(p, n, total, st, width):
    kicker = f'{label("grammar.pdf.pattern")} {n} / {total}' + (f" · {p.level}" if p.level else "")
    head = [Paragraph(_runs(kicker), st["kicker"]), Paragraph(_runs(p.pattern), st["h2"])]
    body = [Paragraph(_runs(p.meaning_vi), st["summary"])]
    if p.connection_form:
        body.append(Paragraph(f'{_runs(label("grammar.connection"))}  {_runs(p.connection_form)}', st["formula"]))
    if p.example_jp:
        text = _runs("・" + p.example_jp)
        if p.example_vi:
            text += f'<br/><font size="9" color="#6b6455">{_runs(p.example_vi)}</font>'
        box = Table([[Paragraph(text, st["ex"])]], colWidths=[width], hAlign="LEFT")
        box.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), PANEL),
                                 ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
        body += [Spacer(1, 4), box]
    if p.note:
        body += [Spacer(1, 3), Paragraph(_runs("※ " + p.note), st["note"])]
    # Tiêu đề mẫu luôn dính với nội dung, không để mồ côi cuối trang.
    return [KeepTogether(head + body)]


def _question_flowables(n, q, st):
    # In đậm bằng _runs(bold=True) (font DejaVu-Bold), KHÔNG dùng <b>: <b> rơi về Helvetica, mất dấu tiếng Việt.
    prompt = Paragraph(f'{_runs(f"{n}.", bold=True)} {_runs(q["prompt"])}', st["ex"])
    opts = "　　".join(f"{MARKS[k]} {o['text']}" for k, o in enumerate(q["options"]))
    return [KeepTogether([prompt, Paragraph(_runs(opts), st["cell"]), Spacer(1, 6)])]


def _answer_flowables(n, q, st):
    k = next(k for k, o in enumerate(q["options"]) if o["id"] == q["answer_id"])
    line = _runs(f'{n}. {MARKS[k]} {q["options"][k]["text"]}', bold=True)
    ex = q.get("exercise")
    if ex and ex.translation_vi:
        line += f'<br/><font color="#6b6455">{_runs(ex.translation_vi)}</font>'
    if ex and ex.explanation_vi:
        line += "<br/>" + _runs(ex.explanation_vi)
    return [Paragraph(line, st["note"]), Spacer(1, 2)]


def build_chapter_pdf(category, no, chapter_vi, patterns):
    """Bytes PDF cả chương `category` (patterns theo thứ tự học). Ném KeigoPdfFontError nếu thiếu font."""
    _ensure_fonts()
    st = _styles()
    width = A4[0] - 2 * MARGIN
    nav = label("grammar.title")
    chapter = f'{label("grammar.chapter.label")} {no}: {category} · {chapter_vi}'

    story = [
        Paragraph(_runs(f"毎日BJT · {nav}"), st["brand"]),
        Paragraph(_runs(f"{no}. {category}"), st["title"]),
        Paragraph(_runs(f'{chapter_vi} · {len(patterns)} {label("grammar.count")}'), st["meta"]),
        Spacer(1, 4),
    ]
    for n, p in enumerate(patterns, start=1):
        story += _pattern_flowables(p, n, len(patterns), st, width)

    questions = services.quiz_questions(patterns, PDF_SEED)
    story += [PageBreak(), Paragraph(_runs(label("grammar.pdf.exercises")), st["h2"]),
              Paragraph(_runs(label("grammar.pdf.exercises_hint")), st["meta"]), Spacer(1, 8)]
    for n, q in enumerate(questions, start=1):
        story += _question_flowables(n, q, st)

    story += [PageBreak(), Paragraph(_runs(label("grammar.pdf.answers")), st["h2"]), Spacer(1, 4)]
    for n, q in enumerate(questions, start=1):
        story += _answer_flowables(n, q, st)

    return build_document(story, title=f"{nav} — {chapter}", footer_text=f"毎日BJT — {nav} · {chapter}")
