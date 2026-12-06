"""
Mẫu ngữ pháp N3–N1 (文型) — 500 mẫu lấy từ bảng grammar_pattern của bjt.db (BJT-WEB),
khung chương theo 日本語表現文型500; câu ví dụ/giải thích là tự soạn, không chép sách.

Bảng phẳng, một dòng một mẫu: không đưa vào `Vocabulary` vì sẽ kéo vào hàng đợi SRS.
Nguồn nhập: docs/data/grammar/grammar_pattern.csv qua scripts/import_grammar.py.
"""
from django.conf import settings
from django.db import models

from apps.core.models import AuditableModel
from apps.core.properties import label

# Thứ tự chương theo mục lục 日本語表現文型500 (ghi trong source_file của bjt.db).
# shortcut: 5 chương cuối (話題…判断・推量) chưa xác nhận được số chương, xếp tạm.
# Tên tiếng Việt ở label.properties: grammar.chapter.<tên chương>.
CHAPTERS = [
    "対象", "目的手段", "起点終点", "時点", "時間的前後", "相関", "付帯・非付帯", "限定",
    "非限定・付加", "比較・対比", "判断の視点", "基準", "関連・対応", "無関係・例外", "例示",
    "強調", "仮定条件", "逆接仮定条件", "難易", "傾向", "経過・結末", "否定", "伝聞・推量",
    "心情強調", "勧め禁止", "主張・断定", "話題", "原因・理由", "逆接", "程度", "判断・推量",
]


def chapter_name_vi(category):
    return label(f"grammar.chapter.{category}", default="")


class GrammarPattern(AuditableModel):
    pattern = models.CharField(max_length=60, unique=True, help_text="vd 〜につけ(て) — khoá nhập lại")
    meaning_vi = models.CharField(max_length=200)
    connection_form = models.CharField(max_length=150, blank=True)
    example_jp = models.TextField(blank=True)
    example_vi = models.TextField(blank=True)
    level = models.CharField(max_length=10, blank=True, db_index=True, help_text="N1 / N2 / N3/N2")
    category = models.CharField(max_length=30, blank=True, db_index=True, help_text="Chương, vd 逆接")
    note = models.TextField(blank=True)
    display_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["display_order", "pattern"]
        verbose_name = "Mẫu ngữ pháp"
        verbose_name_plural = "Mẫu ngữ pháp"

    def __str__(self):
        return self.pattern


class UserGrammarProgress(AuditableModel):
    """Tiến độ một học viên với một mẫu. `is_mastered` chỉ do bài kiểm tra chương đặt:
    trả lời đúng -> True, sai -> False (phải học lại)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="grammar_progress")
    pattern = models.ForeignKey(GrammarPattern, on_delete=models.CASCADE, related_name="progress")
    is_mastered = models.BooleanField(default=False)
    correct_count = models.PositiveIntegerField(default=0)
    wrong_count = models.PositiveIntegerField(default=0)
    last_answered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "pattern"], name="uniq_grammar_progress_user_pattern")]
        verbose_name = "Tiến độ ngữ pháp"
        verbose_name_plural = "Tiến độ ngữ pháp"


class GrammarExercise(AuditableModel):
    """Câu bài tập điền chỗ trống, cố ý KHÁC câu ví dụ — kiểm tra áp dụng chứ không phải nhớ ví dụ.
    4 lựa chọn soạn tay (nhiễu là mẫu dễ nhầm thật) + giải thích vì sao sai.
    Nguồn: docs/data/grammar/grammar_exercise.csv qua scripts/import_grammar.py."""

    pattern = models.ForeignKey(GrammarPattern, on_delete=models.CASCADE, related_name="exercises")
    sentence_jp = models.TextField(help_text="Có đúng một chỗ trống （　　）")
    answer = models.CharField(max_length=60, help_text="Dạng điền thẳng vào chỗ trống")
    wrong_1 = models.CharField(max_length=60)
    wrong_2 = models.CharField(max_length=60)
    wrong_3 = models.CharField(max_length=60)
    translation_vi = models.TextField(blank=True)
    explanation_vi = models.TextField(blank=True, help_text="Vì sao đáp án đúng, các lựa chọn kia sai ở đâu")
    display_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["pattern_id", "display_order"]
        verbose_name = "Bài tập ngữ pháp"
        verbose_name_plural = "Bài tập ngữ pháp"

    def __str__(self):
        return self.sentence_jp


class GrammarCompareGroup(AuditableModel):
    """Nhóm mẫu na ná nhau (2–4 mẫu, có thể khác chương) + mẹo phân biệt.
    Nguồn: docs/data/grammar/grammar_compare.csv qua scripts/import_grammar.py."""

    title_vi = models.CharField(max_length=200, unique=True, help_text="Khoá nhập lại")
    tip_vi = models.TextField(blank=True, help_text="Mẹo nhớ một dòng")
    display_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["display_order"]
        verbose_name = "Nhóm so sánh ngữ pháp"
        verbose_name_plural = "Nhóm so sánh ngữ pháp"

    def __str__(self):
        return self.title_vi


class GrammarCompareItem(AuditableModel):
    """Một mẫu trong nhóm: dùng khi nào + một câu đối chiếu (cùng ngữ cảnh với các mẫu kia)."""

    group = models.ForeignKey(GrammarCompareGroup, on_delete=models.CASCADE, related_name="items")
    pattern = models.ForeignKey(GrammarPattern, on_delete=models.CASCADE, related_name="compare_items")
    use_vi = models.TextField()
    example_jp = models.TextField(blank=True)
    example_vi = models.TextField(blank=True)
    display_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["group_id", "display_order"]
        verbose_name = "Mẫu trong nhóm so sánh"
        verbose_name_plural = "Mẫu trong nhóm so sánh"
