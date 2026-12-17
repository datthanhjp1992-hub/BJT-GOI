"""
Core vocabulary content models.
All inherit AuditableModel -> created_by/created_at/updated_by/updated_at.
"""
import re

from django.contrib.postgres.indexes import GinIndex, OpClass
from django.contrib.postgres.search import TrigramSimilarity
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Greatest

from apps.core.constants import part_of_speech_choices
from apps.core.models import AuditableModel, SoftDeleteManager, SoftDeleteModel


class Topic(SoftDeleteModel):
    """1 chủ đề nghiệp vụ — đơn vị phân loại DUY NHẤT của từ vựng.

    Từ vựng KHÔNG còn cấp độ BJT (J5..J1+): xem ghi chú ở apps/core/constants.py.
    Tên để hai ô riêng thay vì nhét "会議・打合せ (Họp hành)" vào một chuỗi —
    có tách mới sắp xếp và tìm kiếm được theo từng thứ tiếng, và sau này đổi
    giao diện sang tiếng Nhật thì không phải sửa dữ liệu.
    """

    name = models.CharField(max_length=100, help_text="Tên tiếng Việt, vd 'Họp hành'.")
    name_ja = models.CharField(
        max_length=100, blank=True,
        help_text="Tên tiếng Nhật, vd '会議・打合せ'. Để trống thì UI chỉ hiện tên tiếng Việt.",
    )
    slug = models.SlugField()
    icon_emoji = models.CharField(max_length=8, blank=True)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            # Chỉ cấm trùng giữa các chủ đề CÒN dùng — xoá mềm rồi tạo lại cùng slug được.
            models.UniqueConstraint(
                fields=["slug"], condition=models.Q(is_deleted=False), name="uniq_topic_slug_active"
            ),
        ]

    @property
    def display_name(self):
        """Tên đầy đủ để hiện ở UI và ở Django admin."""
        return f"{self.name_ja} ({self.name})" if self.name_ja else self.name

    def __str__(self):
        return self.display_name


class VocabularyQuerySet(models.QuerySet):
    def search(self, query, limit=50, min_similarity=0.15):
        """Tìm gần đúng theo 表記 hoặc よみ.

        Dùng trigram similarity nên chấp nhận người học gõ thiếu/sai kana —
        "ちゅもんする" vẫn ra 注文する. Nhánh icontains giữ lại để chuỗi quá ngắn
        (1-2 ký tự, similarity luôn thấp) vẫn tìm được; cả hai nhánh đều ăn
        index GIN trigram khai ở Meta.indexes.
        """
        q = (query or "").strip()
        if not q:
            return self.none()
        return (
            self.annotate(
                score=Greatest(
                    TrigramSimilarity("word", q),
                    TrigramSimilarity("reading", q),
                )
            )
            .filter(Q(score__gte=min_similarity) | Q(word__icontains=q) | Q(reading__icontains=q))
            .order_by("-score", "word", "pk")[:limit]
        )


class Vocabulary(SoftDeleteModel):
    word =models.CharField(max_length=100, help_text="Kanji/kana form, e.g. 注文する")
    reading = models.CharField(max_length=150, help_text="Furigana reading, e.g. ちゅうもんする")
    meaning_vi = models.CharField(max_length=255)
    han_viet = models.CharField(
        max_length=100, blank=True,
        help_text="Âm Hán Việt VIẾT HOA của phần chữ Hán, vd 'CHÚ VĂN'. "
                  "Để trống khi từ không có chữ Hán hoặc có chữ không có âm Hán Việt.",
    )
    part_of_speech = models.CharField(
        max_length=10, blank=True, choices=part_of_speech_choices,
        help_text="Loại từ (MasterCode 24), vd 'adj-na'. Mã hiện ở góc phải thẻ flashcard.",
    )
    audio_url = models.URLField(blank=True)  # audio VOICEVOX trên Supabase — scripts/generate_vocab_audio.py
    meaning_audio_url = models.URLField(blank=True)  # audio nghĩa tiếng Việt (VieNeu) — chỉ phát trong "Nghe cả chủ đề"
    synonyms = models.ManyToManyField(
        "self", through="vocabulary.VocabularySynonym", symmetrical=True, blank=True,
    )
    synonyms_note = models.CharField(
        max_length=255, blank=True,
        help_text="Từ đồng nghĩa KHÔNG có trong hệ thống, ngăn bằng '、', vd '静寂、閑静'. "
                  "Hiện thành chip chữ ở mặt sau thẻ (docs/SPEC_TU_DONG_NGHIA.md ◆2).",
    )
    topics = models.ManyToManyField(
        Topic, related_name="vocabularies", blank=True,
        through="vocabulary.VocabularyTopic",
    )

    objects = SoftDeleteManager.from_queryset(VocabularyQuerySet)()
    all_objects = VocabularyQuerySet.as_manager()

    class Meta:
        verbose_name_plural = "vocabularies"
        indexes = [
            # GIN trigram: tìm gần đúng và ILIKE '%...%' trên 表記 / よみ mà
            # không phải quét toàn bảng. Cần extension pg_trgm — bật ở
            # migration 0002_trigram_search.
            GinIndex(
                OpClass(F("word"), name="gin_trgm_ops"),
                name="vocab_word_trgm",
            ),
            GinIndex(
                OpClass(F("reading"), name="gin_trgm_ops"),
                name="vocab_reading_trgm",
            ),
        ]
        constraints = [
            # Khoá tự nhiên là CẶP (word, reading), không phải riêng word:
            # 同形異音語 cùng mặt chữ khác cách đọc là hai từ khác hẳn nhau —
            # 目下「めした」cấp dưới vs 目下「もっか」hiện nay,
            # 大家「おおや」chủ nhà vs 大家「たいか」bậc thầy.
            # Ràng buộc này cho phép script import dùng update_or_create() và
            # chạy lại bao nhiêu lần cũng ra cùng kết quả.
            # Chỉ tính các từ chưa xoá mềm: xoá rồi nhập lại cùng từ vẫn được.
            models.UniqueConstraint(
                fields=["word", "reading"], condition=Q(is_deleted=False),
                name="uniq_vocab_word_reading_active",
            ),
        ]

    def synonym_chips(self):
        """[(chữ, có trong hệ thống?)] cho mặt sau thẻ: từ liên kết trước, rồi synonyms_note."""
        linked = [(s.word, True) for s in self.synonyms.all()]
        notes = [(w.strip(), False) for w in re.split(r"[、,，]", self.synonyms_note) if w.strip()]
        return linked + notes

    def synonym_text(self, limit=5):
        """Dòng đồng nghĩa trên mặt sau thẻ (chữ thường, không link) — tối đa `limit` từ."""
        return "、".join(text for text, _ in self.synonym_chips()[:limit])

    def __str__(self):
        return f"{self.word} ({self.reading})"


class ExampleSentence(AuditableModel):
    vocabulary = models.ForeignKey(Vocabulary, related_name="examples", on_delete=models.CASCADE)
    sentence_jp = models.CharField(max_length=255)
    sentence_vi = models.CharField(max_length=255)
    audio_url = models.URLField(blank=True)  # audio VOICEVOX trên Supabase — scripts/generate_vocab_audio.py

    def __str__(self):
        return self.sentence_jp


class VocabularyTopic(AuditableModel):
    """Bảng nối Vocabulary <-> Topic.

    Khai tường minh (thay vì để Django tự sinh bảng ẩn) để bảng nối cũng có đủ
    4 cột audit created_at/created_by/updated_at/updated_by như mọi bảng khác.

    LƯU Ý: `vocab.topics.add(topic)` đi qua bulk_create nên KHÔNG gọi save() —
    created_by/updated_by sẽ để trống. Muốn có actor thì tạo thẳng:
    `VocabularyTopic.objects.create(vocabulary=v, topic=t)`.
    """

    vocabulary = models.ForeignKey(Vocabulary, related_name="topic_links", on_delete=models.CASCADE)
    topic = models.ForeignKey(Topic, related_name="vocabulary_links", on_delete=models.CASCADE)

    class Meta:
        unique_together = ("vocabulary", "topic")
        verbose_name = "Vocabulary-Topic link"

    def __str__(self):
        return f"{self.vocabulary_id} - {self.topic_id}"


class VocabularySynonym(AuditableModel):
    """Bảng nối Vocabulary <-> Vocabulary (đồng nghĩa, hai chiều — spec ◆1).

    `word.synonyms.add(other)` tự tạo cả hai dòng. Đường admin inline / dataio
    tạo từng dòng bằng save() nên save() tự bù dòng chiều ngược, delete() xoá theo.
    """

    vocabulary = models.ForeignKey(Vocabulary, related_name="synonym_links", on_delete=models.CASCADE)
    synonym = models.ForeignKey(Vocabulary, related_name="+", on_delete=models.CASCADE)

    class Meta:
        unique_together = ("vocabulary", "synonym")
        verbose_name = "Vocabulary synonym"
        constraints = [
            models.CheckConstraint(condition=~Q(vocabulary=F("synonym")), name="synonym_not_self"),
        ]

    def save(self, *args, **kwargs):
        # shortcut: sửa `synonym` của dòng có sẵn thì dòng ngược cũ còn lại; check_vocab_data (T3) báo cặp lệch.
        super().save(*args, **kwargs)
        reverse = type(self).objects.filter(vocabulary_id=self.synonym_id, synonym_id=self.vocabulary_id)
        if not reverse.exists():
            type(self)(vocabulary_id=self.synonym_id, synonym_id=self.vocabulary_id).save()

    def delete(self, *args, **kwargs):
        type(self).objects.filter(vocabulary_id=self.synonym_id, synonym_id=self.vocabulary_id).delete()
        return super().delete(*args, **kwargs)

    def __str__(self):
        return f"{self.vocabulary_id} = {self.synonym_id}"
