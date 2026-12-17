"""
Test cho SC05_DanhSachTuVung.

Chạy: python manage.py test apps.vocabulary

Ghi chú: nhánh TÌM KIẾM (`?q=`) dùng TrigramSimilarity nên bắt buộc phải có
extension pg_trgm — test tìm kiếm ở lớp SearchTests sẽ tự bỏ qua nếu database
đang chạy không bật được extension đó.
"""
import io

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from apps.core.properties import label, message
from apps.learning.models import UserVocabularyProgress

from .kanji import clean_selection, is_kanji, kanji_counts, neighbours
from .models import Topic, Vocabulary, VocabularySynonym, VocabularyTopic
from .selectors import LIBRARY_DEFAULT_SESSION_LIMIT, SESSION_LIMIT_ALL, filter_vocabulary
from .views import DEFAULT_PER_PAGE, PAGE_SIZE

User = get_user_model()


def _pg_trgm_available():
    with connection.cursor() as cursor:
        cursor.execute("SELECT COUNT(*) FROM pg_extension WHERE extname = 'pg_trgm'")
        return cursor.fetchone()[0] > 0


class VocabularyTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_mastercode", verbosity=0)

    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(username="dat", password="MatKhauRatManh123")
        self.client.force_login(self.user)
        self.topic = Topic.objects.create(name="Nhà hàng", slug="nha-hang")

    def _word(self, word, reading, meaning, topic=True):
        vocab = Vocabulary.objects.create(
            word=word, reading=reading, meaning_vi=meaning,
        )
        if topic:
            VocabularyTopic.objects.create(vocabulary=vocab, topic=self.topic)
        return vocab

    def _filtered(self, url=None, **params):
        """GET màn danh sách ở trạng thái ĐÃ BẤM LỌC.

        Từ 18/09/2026 trang không tự nạp dữ liệu nữa: không có cờ `filtered`
        (và không có tham số lọc nào) thì view trả về trang trống. Test nào
        cần bảng kết quả phải đi qua helper này.
        """
        params.setdefault("filtered", "1")
        return self.client.get(url or reverse("vocabulary:index"), params)


class ListViewTests(VocabularyTestCase):
    def test_requires_login(self):
        self.client.logout()
        url = reverse("vocabulary:index")
        self.assertRedirects(self.client.get(url), reverse("accounts:login") + "?next=" + url)

    def test_index_lists_every_word(self):
        self._word("注文する", "ちゅうもんする", "gọi món")
        self._word("予約", "よやく", "đặt chỗ trước")
        self._word("孤児", "こじ", "từ không thuộc chủ đề nào", topic=False)

        response = self._filtered()
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "vocabulary/list.html")
        self.assertEqual(response.context["total_count"], 3)
        self.assertIsNone(response.context["topic"])
        self.assertContains(response, "ちゅうもんする")

    def test_topic_route_filters(self):
        self._word("注文する", "ちゅうもんする", "gọi món")
        other = Topic.objects.create(name="Gia đình", slug="gia-dinh")
        vocab = self._word("家族", "かぞく", "gia đình", topic=False)
        VocabularyTopic.objects.create(vocabulary=vocab, topic=other)

        response = self.client.get(reverse("vocabulary:list", args=["nha-hang"]))
        self.assertEqual(response.context["total_count"], 1)
        self.assertEqual(response.context["topic"], self.topic)
        self.assertNotContains(response, "かぞく")

    def test_unknown_topic_returns_404(self):
        self.assertEqual(
            self.client.get(reverse("vocabulary:list", args=["khong-ton-tai"])).status_code,
            404,
        )

    def test_topic_filter(self):
        """Chủ đề là cách phân loại DUY NHẤT sau khi bỏ cấp độ BJT."""
        self._word("注文する", "ちゅうもんする", "gọi món")           # chủ đề Nhà hàng
        khac = Topic.objects.create(name="Họp hành", slug="hop-hanh", name_ja="会議・打合せ")
        vocab = self._word("議事録", "ぎじろく", "biên bản họp", topic=False)
        VocabularyTopic.objects.create(vocabulary=vocab, topic=khac)

        response = self.client.get(reverse("vocabulary:list", args=["hop-hanh"]))
        self.assertEqual(response.context["total_count"], 1)
        self.assertEqual(response.context["topic"], khac)
        self.assertContains(response, "ぎじろく")
        self.assertNotContains(response, "ちゅうもんする")

    def test_multi_topic_filter_is_union(self):
        """Chọn nhiều chủ đề = HOẶC: từ chỉ cần thuộc MỘT trong số đó."""
        self._word("注文する", "ちゅうもんする", "gọi món")            # chủ đề Nhà hàng
        khac = Topic.objects.create(name="Họp hành", slug="hop-hanh")
        vocab = self._word("議事録", "ぎじろく", "biên bản họp", topic=False)
        VocabularyTopic.objects.create(vocabulary=vocab, topic=khac)
        self._word("孤児", "こじ", "từ mồ côi", topic=False)

        response = self._filtered(topic=["nha-hang", "hop-hanh"])
        self.assertEqual(response.context["total_count"], 2)
        self.assertEqual(
            [t.slug for t in response.context["selected_topics"]], ["nha-hang", "hop-hanh"]
        )
        # Nhiều chủ đề thì không chủ đề nào là "chủ đề của trang".
        self.assertIsNone(response.context["topic"])
        self.assertNotContains(response, "こじ")

    def test_word_in_two_selected_topics_is_not_duplicated(self):
        """Join M2M nhân bản dòng — .distinct() phải chặn việc đếm hai lần."""
        khac = Topic.objects.create(name="Họp hành", slug="hop-hanh")
        vocab = self._word("注文する", "ちゅうもんする", "gọi món")    # đã có Nhà hàng
        VocabularyTopic.objects.create(vocabulary=vocab, topic=khac)

        response = self._filtered(topic=["nha-hang", "hop-hanh"])
        self.assertEqual(response.context["total_count"], 1)

    def test_filter_link_toggles_topic_on_and_off(self):
        """Chưa chọn thì link THÊM chủ đề, đang chọn thì link BỎ chủ đề."""
        khac = Topic.objects.create(name="Họp hành", slug="hop-hanh")

        response = self._filtered(topic=["nha-hang"])
        links = {f["topic"].slug: f for f in response.context["topic_filters"]}
        self.assertTrue(links["nha-hang"]["is_selected"])
        self.assertNotIn("topic=", links["nha-hang"]["query"])          # bấm lần 2 -> bỏ lọc
        self.assertFalse(links[khac.slug]["is_selected"])
        self.assertIn("topic=nha-hang", links[khac.slug]["query"])      # cộng dồn, không thay thế
        self.assertIn("topic=hop-hanh", links[khac.slug]["query"])

    def test_filter_link_keeps_the_search_keyword(self):
        response = self._filtered(q="ちゅうもん", topic=["nha-hang"])
        for f in response.context["topic_filters"]:
            self.assertIn("q=", f["query"])
        self.assertIn("q=", response.context["clear_query"])

    def test_unknown_topic_in_query_is_ignored_not_404(self):
        """Slug rác trên query string chỉ bị lờ đi (khác slug rác trên route)."""
        self._word("注文する", "ちゅうもんする", "gọi món")

        response = self._filtered(topic="khong-ton-tai")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["selected_topics"], [])
        self.assertEqual(response.context["total_count"], 1)

    def test_route_topic_merges_with_query_topics(self):
        """Link cũ /topic/<slug>/ vẫn chạy và cộng thêm được chủ đề khác."""
        khac = Topic.objects.create(name="Họp hành", slug="hop-hanh")
        vocab = self._word("議事録", "ぎじろく", "biên bản họp", topic=False)
        VocabularyTopic.objects.create(vocabulary=vocab, topic=khac)
        self._word("注文する", "ちゅうもんする", "gọi món")

        response = self.client.get(
            reverse("vocabulary:list", args=["nha-hang"]), {"topic": "hop-hanh"}
        )
        self.assertEqual(response.context["total_count"], 2)

    def test_pagination_link_keeps_every_selected_topic(self):
        khac = Topic.objects.create(name="Họp hành", slug="hop-hanh")
        for i in range(PAGE_SIZE + 1):
            vocab = self._word(f"語{i}", f"ご{i}", f"từ {i}", topic=False)
            VocabularyTopic.objects.create(vocabulary=vocab, topic=khac)

        response = self._filtered(topic=["nha-hang", "hop-hanh"])
        self.assertIn("topic=nha-hang", response.context["pagination_query"])
        self.assertIn("topic=hop-hanh", response.context["pagination_query"])
        self.assertNotIn("&page=", response.context["pagination_query"])

    def test_search_form_keeps_selected_topics(self):
        """Ô tìm kiếm phải mang theo chủ đề đang lọc (hidden input)."""
        response = self._filtered(topic=["nha-hang"])
        self.assertContains(response, 'name="topic" value="nha-hang"')

    def test_topic_filter_is_a_searchable_dropdown(self):
        """Chủ đề nằm trong dropdown <details> có checkbox + ô tìm nhanh.

        Ô tìm chạy bằng JS nên test chỉ canh phần server phải dựng đúng: khung
        dropdown, ô tìm, và data-topic-search chứa cả tên Việt / tên Nhật /
        slug để gõ kiểu nào cũng ra.
        """
        Topic.objects.create(name="Họp hành", slug="hop-hanh", name_ja="会議・打合せ")

        response = self.client.get(reverse("vocabulary:index"))
        self.assertContains(response, 'id="topic-dropdown"')
        self.assertContains(response, 'id="topic-search"')
        self.assertContains(response, 'data-search="Họp hành 会議・打合せ hop-hanh"')
        self.assertContains(response, '<input type="checkbox" name="topic" value="hop-hanh">')

    def test_dropdown_search_box_is_not_submitted(self):
        """Ô tìm nhanh không có name -> không lẫn vào query string của form lọc."""
        response = self.client.get(reverse("vocabulary:index"))
        self.assertNotContains(response, 'id="topic-search" name=')
        self.assertNotContains(response, 'name="topic-search"')

    def test_topic_shows_both_names(self):
        """Tên Nhật và tên Việt để hai ô riêng, UI ghép lại khi hiển thị."""
        khac = Topic.objects.create(name="Họp hành", slug="hop-hanh", name_ja="会議・打合せ")
        self.assertEqual(khac.display_name, "会議・打合せ (Họp hành)")
        self.assertEqual(Topic(name="Chỉ Việt").display_name, "Chỉ Việt")

        response = self.client.get(reverse("vocabulary:list", args=["hop-hanh"]))
        self.assertContains(response, "会議・打合せ")
        self.assertContains(response, "Họp hành")

    def test_study_status_per_word(self):
        new = self._word("注文する", "ちゅうもんする", "gọi món")
        learning = self._word("予約", "よやく", "đặt chỗ")
        mastered = self._word("会計", "かいけい", "tính tiền")
        UserVocabularyProgress.objects.create(user=self.user, vocabulary=learning)
        UserVocabularyProgress.objects.create(
            user=self.user, vocabulary=mastered, is_mastered=True
        )

        response = self._filtered()
        status_by_id = {w.pk: w.study_status for w in response.context["page_obj"].object_list}
        self.assertEqual(status_by_id[new.pk], "new")
        self.assertEqual(status_by_id[learning.pk], "learning")
        self.assertEqual(status_by_id[mastered.pk], "mastered")
        self.assertContains(response, label("vocabulary.list.tag.status.mastered"))

    def test_status_is_per_user(self):
        vocab = self._word("注文する", "ちゅうもんする", "gọi món")
        other = User.objects.create_user(username="khac", password="x")
        UserVocabularyProgress.objects.create(user=other, vocabulary=vocab, is_mastered=True)

        response = self._filtered()
        self.assertEqual(response.context["page_obj"].object_list[0].study_status, "new")

    def test_orphan_word_has_no_review_link(self):
        self._word("孤児", "こじ", "từ mồ côi", topic=False)
        response = self._filtered()
        self.assertIsNone(response.context["page_obj"].object_list[0].primary_topic)

    def test_empty_state(self):
        """Đã lọc nhưng không khớp từ nào -> báo rỗng."""
        response = self._filtered(q="")
        self.assertContains(response, message("vocabulary.list.empty"))

    def test_page_is_blank_until_the_user_filters(self):
        """Vào trang trần: hiện khu bộ lọc, KHÔNG truy vấn bảng từ vựng."""
        self._word("注文する", "ちゅうもんする", "gọi món")

        with CaptureQueriesContext(connection) as captured:
            response = self.client.get(reverse("vocabulary:index"))

        self.assertFalse(response.context["is_filtered"])
        self.assertIsNone(response.context["page_obj"])
        self.assertContains(response, message("vocabulary.list.hint.not_filtered"))
        self.assertNotContains(response, "ちゅうもんする")
        # Điều kiện cốt lõi: không có câu SQL nào TẢI bảng từ vựng (FROM).
        # Câu đếm số từ mỗi chủ đề trong dropdown đi FROM bảng chủ đề và JOIN
        # sang bảng từ vựng chỉ để bỏ từ đã xoá mềm — không phải "tải bảng từ vựng".
        vocabulary_table = 'FROM "%s"' % Vocabulary._meta.db_table
        self.assertEqual(
            [q["sql"] for q in captured.captured_queries if vocabulary_table in q["sql"]],
            [],
        )

    def test_topic_route_loads_data_without_the_flag(self):
        """Link cũ /vocabulary/topic/<slug>/ tự nó đã là một bộ lọc."""
        self._word("注文する", "ちゅうもんする", "gọi món")
        response = self.client.get(reverse("vocabulary:list", args=["nha-hang"]))
        self.assertTrue(response.context["is_filtered"])
        self.assertContains(response, "ちゅうもんする")

    def test_status_filter_new_only(self):
        new = self._word("注文する", "ちゅうもんする", "gọi món")
        learning = self._word("予約", "よやく", "đặt chỗ")
        mastered = self._word("会計", "かいけい", "tính tiền")
        UserVocabularyProgress.objects.create(user=self.user, vocabulary=learning)
        UserVocabularyProgress.objects.create(
            user=self.user, vocabulary=mastered, is_mastered=True
        )

        response = self._filtered(status="new")
        self.assertEqual(
            [w.pk for w in response.context["page_obj"].object_list], [new.pk]
        )

    def test_status_filter_accepts_several_values(self):
        self._word("注文する", "ちゅうもんする", "gọi món")
        learning = self._word("予約", "よやく", "đặt chỗ")
        mastered = self._word("会計", "かいけい", "tính tiền")
        UserVocabularyProgress.objects.create(user=self.user, vocabulary=learning)
        UserVocabularyProgress.objects.create(
            user=self.user, vocabulary=mastered, is_mastered=True
        )

        response = self._filtered(status=["learning", "mastered"])
        self.assertEqual(
            sorted(w.pk for w in response.context["page_obj"].object_list),
            sorted([learning.pk, mastered.pk]),
        )

    def test_status_filter_is_per_user(self):
        """"Chưa học" phải xét tiến độ của CHÍNH người đang đăng nhập."""
        vocab = self._word("注文する", "ちゅうもんする", "gọi món")
        other = User.objects.create_user(username="khac", password="x")
        UserVocabularyProgress.objects.create(user=other, vocabulary=vocab)

        response = self._filtered(status="new")
        self.assertEqual(response.context["total_count"], 1)

    def test_unknown_status_is_ignored(self):
        self._word("注文する", "ちゅうもんする", "gọi món")
        response = self._filtered(status="rac")
        self.assertEqual(response.context["selected_statuses"], [])
        self.assertEqual(response.context["total_count"], 1)

    def test_session_limit_falls_back_to_default(self):
        response = self._filtered(limit="999")
        self.assertEqual(response.context["session_limit"], LIBRARY_DEFAULT_SESSION_LIMIT)
        response = self._filtered(limit="50")
        self.assertEqual(response.context["session_limit"], 50)

    def test_session_limit_defaults_to_all(self):
        """01/10/2026: mặc định học TẤT CẢ từ khớp bộ lọc, "Tất cả" đứng đầu và được chọn."""
        self.assertEqual(LIBRARY_DEFAULT_SESSION_LIMIT, SESSION_LIMIT_ALL)
        response = self.client.get(reverse("vocabulary:index"))
        self.assertEqual(response.context["session_limit"], SESSION_LIMIT_ALL)
        self.assertEqual(response.context["limit_choices"][0], SESSION_LIMIT_ALL)
        self.assertContains(response, '<option value="0" selected>', html=False)

    def test_search_box_is_gone(self):
        """01/10/2026: form chỉ lọc theo chủ đề, không còn ô tìm từ vựng."""
        response = self._filtered()
        self.assertNotContains(response, 'id="id_q"')
        self.assertNotContains(response, 'type="search" name="q"')

    def test_deep_link_keyword_shows_a_removable_chip(self):
        """`?q=` từ màn Kính ngữ vẫn chạy và hiện chip có link bỏ từ khoá."""
        response = self._filtered(q="ちゅうもん", topic="nha-hang")
        self.assertContains(response, message("vocabulary.list.hint.searching", query="ちゅうもん"))
        self.assertNotIn("q=", response.context["clear_search_query"])
        self.assertIn("topic=nha-hang", response.context["clear_search_query"])

    def test_table_shows_10_rows_per_page_by_default(self):
        self.assertEqual(PAGE_SIZE, DEFAULT_PER_PAGE)
        self.assertEqual(DEFAULT_PER_PAGE, 10)
        for index in range(DEFAULT_PER_PAGE + 2):
            self._word("語%03d" % index, "ご%03d" % index, "nghĩa %03d" % index)

        response = self._filtered()
        self.assertEqual(len(response.context["page_obj"].object_list), 10)
        self.assertEqual(response.context["paginator"].num_pages, 2)

    def test_per_page_can_be_chosen(self):
        for index in range(25):
            self._word("語%03d" % index, "ご%03d" % index, "nghĩa %03d" % index)

        response = self._filtered(per_page="5")
        self.assertEqual(len(response.context["page_obj"].object_list), 5)
        self.assertEqual(response.context["paginator"].num_pages, 5)
        self.assertIn("per_page=5", response.context["pagination_query"])

        response = self._filtered(per_page="50")
        self.assertEqual(len(response.context["page_obj"].object_list), 25)

        response = self._filtered(per_page="7")        # giá trị lạ -> mặc định
        self.assertEqual(response.context["per_page"], DEFAULT_PER_PAGE)

    def test_pagination_shows_page_numbers(self):
        for index in range(60):
            self._word("語%03d" % index, "ご%03d" % index, "nghĩa %03d" % index)

        response = self._filtered(page=3)               # 6 trang x 10 dòng
        page_range = response.context["page_range"]
        self.assertEqual(page_range[0], 1)
        self.assertEqual(page_range[-1], 6)
        self.assertIn(3, page_range)
        self.assertContains(response, 'aria-current="page">3<', html=False)

    def test_per_page_form_carries_the_filter(self):
        """Form chọn số dòng gửi lại bộ lọc ĐÃ chuẩn hoá, không kèm `page`."""
        self._word("注文する", "ちゅうもんする", "gọi món")
        response = self._filtered(topic="nha-hang", status="new", page="1")
        fields = response.context["filter_hidden_fields"]
        self.assertIn(("topic", "nha-hang"), fields)
        self.assertIn(("status", "new"), fields)
        self.assertNotIn("page", [name for name, _ in fields])
        self.assertNotIn("per_page", [name for name, _ in fields])

    def test_start_study_button_carries_the_filter(self):
        self._word("注文する", "ちゅうもんする", "gọi món")
        response = self._filtered(topic="nha-hang", status="new", limit="10")
        self.assertContains(response, reverse("learning:study_start"))
        self.assertContains(response, '<input type="hidden" name="topic" value="nha-hang">', html=False)
        self.assertContains(response, '<input type="hidden" name="status" value="new">', html=False)
        self.assertContains(response, '<input type="hidden" name="limit" value="10">', html=False)

    def test_pagination_keeps_filters(self):
        for index in range(PAGE_SIZE + 3):
            self._word("語%02d" % index, "ご%02d" % index, "nghĩa %02d" % index)

        first = self.client.get(reverse("vocabulary:list", args=["nha-hang"]), {"page": 1})
        self.assertEqual(len(first.context["page_obj"].object_list), PAGE_SIZE)
        self.assertNotIn("&page=", first.context["pagination_query"])

        second = self._filtered(page=2)
        self.assertEqual(len(second.context["page_obj"].object_list), 3)
        # `page` không được lặp lại trong querystring phân trang (chỉ có `per_page`).
        self.assertNotIn("&page=", second.context["pagination_query"])
        self.assertIn("per_page=10", second.context["pagination_query"])

    def test_autoplay_covers_every_page_and_skips_silent_words(self):
        from .models import ExampleSentence
        for index in range(PAGE_SIZE + 2):
            vocab = self._word("語%02d" % index, "ご%02d" % index, "nghĩa")
            Vocabulary.objects.filter(pk=vocab.pk).update(audio_url="https://a/%02d.mp3" % index)
        silent = self._word("無音", "むおん", "không tiếng")
        only_example = self._word("例", "れい", "ví dụ")
        ExampleSentence.objects.create(vocabulary=only_example, sentence_jp="例文", sentence_vi="câu",
                                       audio_url="https://a/ex.mp3")
        ExampleSentence.objects.create(vocabulary=only_example, sentence_jp="無", sentence_vi="câu")

        response = self._filtered(topic="nha-hang")
        items = response.context["autoplay_items"]
        self.assertEqual(len(items), PAGE_SIZE + 3)               # cả trang 2, bỏ từ không có audio
        self.assertNotIn(silent.pk, [i["id"] for i in items])
        self.assertEqual(next(i for i in items if i["id"] == only_example.pk)["clips"], ["https://a/ex.mp3"])
        self.assertEqual(next(i for i in items if i["word"] == "語00")["clips"], ["https://a/00.mp3"])
        words = [i["word"] for i in items]
        self.assertEqual(words, sorted(words))                     # đúng thứ tự bảng (order_by word)
        self.assertContains(response, 'id="autoplay-items"')

    def test_autoplay_plays_word_then_meaning_then_examples(self):
        from .models import ExampleSentence
        vocab = self._word("注文", "ちゅうもん", "đặt hàng")
        Vocabulary.objects.filter(pk=vocab.pk).update(audio_url="https://a/w.mp3", meaning_audio_url="https://a/m.mp3")
        ExampleSentence.objects.create(vocabulary=vocab, sentence_jp="例文", sentence_vi="câu",
                                       audio_url="https://a/e.mp3")
        items = self._filtered(topic="nha-hang").context["autoplay_items"]
        self.assertEqual(items[0]["clips"], ["https://a/w.mp3", "https://a/m.mp3", "https://a/e.mp3"])

    def test_autoplay_bar_hidden_without_audio(self):
        self._word("無音", "むおん", "không tiếng")
        response = self._filtered(topic="nha-hang")
        self.assertEqual(response.context["autoplay_items"], [])
        self.assertNotContains(response, "data-autoplay")


class SearchTests(VocabularyTestCase):
    def setUp(self):
        super().setUp()
        if not _pg_trgm_available():
            self.skipTest("database đang chạy không có extension pg_trgm")

    def test_search_matches_reading(self):
        self._word("注文する", "ちゅうもんする", "gọi món")
        self._word("会計", "かいけい", "tính tiền")

        response = self._filtered(q="ちゅうもん")
        self.assertEqual(response.context["total_count"], 1)
        self.assertContains(response, "注文する")
        self.assertEqual(response.context["autoplay_items"], [])   # queryset đã cắt vẫn dựng được

    def test_search_is_combined_with_topic_filter(self):
        self._word("注文する", "ちゅうもんする", "gọi món")            # chủ đề Nhà hàng
        khac = Topic.objects.create(name="Họp hành", slug="hop-hanh", name_ja="会議・打合せ")
        vocab = self._word("注文書", "ちゅうもんしょ", "đơn đặt hàng", topic=False)
        VocabularyTopic.objects.create(vocabulary=vocab, topic=khac)

        response = self.client.get(
            reverse("vocabulary:list", args=["hop-hanh"]), {"q": "ちゅうもん"}
        )
        self.assertEqual(response.context["total_count"], 1)
        self.assertContains(response, "注文書")


class SearchQuerySetTests(VocabularyTestCase):
    def test_search_sql_uses_trigram_similarity(self):
        """Không cần pg_trgm để kiểm tra: chỉ soi SQL mà ORM sinh ra.

        Cốt để phát hiện sớm nếu ai đó lỡ đổi .search() thành icontains thuần
        — lúc đó index GIN ở Meta.indexes thành vô dụng.
        """
        sql = str(Vocabulary.objects.search("ちゅうもん").query).lower()
        self.assertIn("similarity(", sql)
        self.assertIn("order by", sql)

    def test_empty_query_returns_nothing(self):
        self._word("注文する", "ちゅうもんする", "gọi món")
        self.assertEqual(Vocabulary.objects.search("   ").count(), 0)


class AdminTopicAssignmentTests(TestCase):
    """Gán chủ đề cho từ vựng phải làm được ngay trong Django admin.

    Bẫy đã gặp thật: `Vocabulary.topics` là M2M đi qua through model, mà Django
    loại mọi M2M kiểu đó khỏi ModelForm — màn "Thêm vocabulary" im lặng mất phần
    chủ đề, không báo lỗi gì. Phải có inline của VocabularyTopic thay thế.
    """

    @classmethod
    def setUpTestData(cls):
        call_command("seed_mastercode", verbosity=0)

    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_superuser(
            username="sieuquantri", password="MatKhauRatManh123", email="a@b.c",
        )
        self.client.force_login(self.admin)

    def test_add_form_offers_the_topic_inline(self):
        response = self.client.get("/admin/vocabulary/vocabulary/add/")
        self.assertEqual(response.status_code, 200)
        # `topic_links` là related_name của VocabularyTopic -> tiền tố của formset.
        self.assertContains(response, "topic_links-TOTAL_FORMS")

    def test_saving_through_the_inline_fills_audit_columns(self):
        """Inline đi qua save() nên có created_by — khác `topics.add()`."""
        topic = Topic.objects.create(name="Họp hành", slug="hop-hanh", name_ja="会議・打合せ")
        response = self.client.post(
            "/admin/vocabulary/vocabulary/add/",
            {
                "word": "議事録", "reading": "ぎじろく", "meaning_vi": "biên bản họp",
                "audio_url": "",
                "topic_links-TOTAL_FORMS": "1", "topic_links-INITIAL_FORMS": "0",
                "topic_links-MIN_NUM_FORMS": "0", "topic_links-MAX_NUM_FORMS": "1000",
                "topic_links-0-topic": str(topic.pk),
                "synonym_links-TOTAL_FORMS": "0", "synonym_links-INITIAL_FORMS": "0",
                "examples-TOTAL_FORMS": "0", "examples-INITIAL_FORMS": "0",
                "examples-MIN_NUM_FORMS": "0", "examples-MAX_NUM_FORMS": "1000",
            },
        )
        self.assertEqual(response.status_code, 302, getattr(response, "context", None))
        vocab = Vocabulary.objects.get(word="議事録")
        self.assertEqual([t.slug for t in vocab.topics.all()], ["hop-hanh"])
        self.assertEqual(VocabularyTopic.objects.get().created_by, self.admin)

    def test_topic_admin_lists_word_count(self):
        Topic.objects.create(name="Họp hành", slug="hop-hanh")
        response = self.client.get("/admin/vocabulary/topic/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Họp hành")


class SoftDeleteTests(VocabularyTestCase):
    """Xoá mềm Vocabulary/Topic: mọi chỗ đọc qua manager mặc định đều không thấy."""

    def test_soft_deleted_word_is_hidden_but_restorable(self):
        vocab = self._word("注文", "ちゅうもん", "đặt hàng")
        UserVocabularyProgress.objects.create(user=self.user, vocabulary=vocab)
        vocab.soft_delete()

        self.assertFalse(Vocabulary.objects.filter(pk=vocab.pk).exists())
        self.assertTrue(Vocabulary.all_objects.filter(pk=vocab.pk, is_deleted=True).exists())
        self.assertFalse(UserVocabularyProgress.objects.filter(user=self.user).exists())
        self.assertEqual(self.topic.vocabularies.count(), 0)

        vocab.restore()
        self.assertTrue(UserVocabularyProgress.objects.filter(user=self.user, vocabulary=vocab).exists())
        self.assertEqual(self.topic.vocabularies.count(), 1)

    def test_same_word_can_be_added_again_after_soft_delete(self):
        self._word("注文", "ちゅうもん", "đặt hàng").soft_delete()
        self._word("注文", "ちゅうもん", "đặt hàng (mới)")
        self.assertEqual(Vocabulary.all_objects.filter(word="注文").count(), 2)

    def test_topic_word_counts_skip_soft_deleted_words(self):
        from apps.learning.services import get_startable_topics

        self._word("注文", "ちゅうもん", "đặt hàng")
        self._word("納品", "のうひん", "giao hàng").soft_delete()
        topic = next(t for t in get_startable_topics() if t.pk == self.topic.pk)
        self.assertEqual(topic.word_count, 1)

    def test_admin_lists_deleted_rows_and_restores_them(self):
        self.user.is_staff = self.user.is_superuser = True
        self.user.save()
        vocab = self._word("注文", "ちゅうもん", "đặt hàng")
        vocab.soft_delete()
        url = "/admin/vocabulary/vocabulary/"
        self.assertContains(self.client.get(url), "注文")
        self.client.post(url, {"action": "restore_selected", "_selected_action": [vocab.pk]})
        vocab.refresh_from_db()
        self.assertFalse(vocab.is_deleted)


class AudioTextTests(SimpleTestCase):
    """apps/vocabulary/audio.py — chuẩn bị chữ cho VOICEVOX (scripts/generate_vocab_audio.py)."""

    def test_phonetic_matches_engine_kana(self):
        from apps.vocabulary.audio import phonetic

        # audio_query ghi theo âm: こう→こお, けい→けえ, ー→nguyên âm, を→お
        for reading, engine in [("こうりょ", "コオリョ"), ("けいゆ", "ケエユ"), ("シナジー", "シナジイ"),
                                ("つねにくじょうをいうひと", "ツネニクジョオオイウヒト"), ("うらづけ", "ウラズケ")]:
            self.assertEqual(phonetic(reading), phonetic(engine))
        self.assertNotEqual(phonetic("めした"), phonetic("もっか"))

    def test_base_form_and_candidates(self):
        from apps.vocabulary.audio import base_form, word_candidates

        self.assertEqual(base_form("売り出し（売出し）"), "売り出し")
        self.assertEqual(base_form("協働（する）"), "協働")
        self.assertEqual(base_form("～切れ"), "切れ")
        self.assertEqual(base_form("みょうごにち/あさって"), "みょうごにち")
        self.assertEqual(word_candidates("デフレ略（デフレーション）"), ["デフレ略", "デフレ"])
        self.assertEqual(word_candidates("拝見敬"), ["拝見敬", "拝見"])
        self.assertEqual(word_candidates("尊敬"), ["尊敬"])

    def test_speak_text_strips_spaces(self):
        from apps.vocabulary.audio import speak_text

        self.assertEqual(speak_text("今年は約 50 人 いる。"), "今年は約50人いる。")

    def test_query_kana(self):
        from apps.vocabulary.audio import query_kana

        q = {"accent_phrases": [{"moras": [{"text": "ア"}, {"text": "メ"}], "pause_mora": {"text": "、"}},
                                {"moras": [{"text": "ダ"}]}]}
        self.assertEqual(query_kana(q), "あめ、だ")

    def test_is_dirty(self):
        from apps.vocabulary.audio import is_dirty

        self.assertTrue(is_dirty("そろそろ決断しなくてはならない。 117"))
        self.assertTrue(is_dirty("ご覧ください。Xin cảm ơn anh/chị đã liên hệ."))
        self.assertFalse(is_dirty("今年は、早期退職希望者が約 50 人いるそうだ。"))
        self.assertFalse(is_dirty("A 社さんとは、長年のお取引をいただいております。"))

    def test_audio_upload_helpers(self):
        from apps.vocabulary.audio import parse_audio_name, public_audio_url

        self.assertEqual(parse_audio_name("w12.mp3"), ("w", 12))
        self.assertEqual(parse_audio_name("e7.mp3"), ("e", 7))
        self.assertEqual(parse_audio_name("n3.mp3"), ("n", 3))  # NewsSegment (apps.news)
        self.assertIsNone(parse_audio_name("manifest.json"))
        self.assertIsNone(parse_audio_name("x1.mp3"))
        self.assertEqual(public_audio_url("https://abc.supabase.co/", "w12.mp3", "0123456789abcdef"),
                         "https://abc.supabase.co/storage/v1/object/public/vocab-audio/w12.mp3?v=01234567")


class SynonymTests(TestCase):
    """docs/SPEC_TU_DONG_NGHIA.md T1: đồng nghĩa hai chiều, không tự trỏ, không trùng."""

    def setUp(self):
        self.a = Vocabulary.objects.create(word="静か", reading="しずか", meaning_vi="Yên tĩnh")
        self.b = Vocabulary.objects.create(word="穏やか", reading="おだやか", meaning_vi="Êm đềm")

    def test_add_is_symmetric(self):
        self.a.synonyms.add(self.b)
        self.assertEqual(list(self.b.synonyms.all()), [self.a])

    def test_single_save_creates_reverse_and_delete_removes_it(self):
        link = VocabularySynonym.objects.create(vocabulary=self.a, synonym=self.b)
        self.assertEqual(list(self.b.synonyms.all()), [self.a])
        link.delete()
        self.assertFalse(VocabularySynonym.objects.exists())

    def test_audit_columns_filled_on_reverse_row(self):
        VocabularySynonym.objects.create(vocabulary=self.a, synonym=self.b)
        self.assertEqual(VocabularySynonym.objects.filter(created_at__isnull=False).count(), 2)

    def test_not_self_and_not_duplicate(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                VocabularySynonym.objects.create(vocabulary=self.a, synonym=self.a)
        VocabularySynonym.objects.create(vocabulary=self.a, synonym=self.b)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                VocabularySynonym.objects.bulk_create([VocabularySynonym(vocabulary=self.a, synonym=self.b)])

    def test_soft_deleted_synonym_hidden(self):
        self.a.synonyms.add(self.b)
        self.b.soft_delete()
        self.assertEqual(list(self.a.synonyms.all()), [])

    def test_synonym_chips_linked_first_then_note(self):
        self.a.synonyms.add(self.b)
        self.a.synonyms_note = "静寂、 閑静,"
        self.assertEqual(self.a.synonym_chips(), [("穏やか", True), ("静寂", False), ("閑静", False)])
        self.assertEqual(self.a.synonym_text(limit=2), "穏やか、静寂")


class CheckVocabDataTests(TestCase):
    """T3 — check_vocab_data bắt được dữ liệu lệch, không chỉ in "đạt"."""

    def setUp(self):
        self.a = Vocabulary.objects.create(word="運送", reading="うんそう", meaning_vi="Vận chuyển")
        self.b = Vocabulary.objects.create(word="輸送", reading="ゆそう", meaning_vi="Vận chuyển")

    def _run(self):
        out = io.StringIO()
        try:
            call_command("check_vocab_data", stdout=out)
        except SystemExit as e:
            return e.code, out.getvalue()
        return 0, out.getvalue()

    def test_clean_data_passes(self):
        self.a.synonyms.add(self.b)
        code, _ = self._run()
        self.assertEqual(code, 0)

    def test_one_sided_pair_fails(self):
        VocabularySynonym.objects.bulk_create([VocabularySynonym(vocabulary=self.a, synonym=self.b)])
        code, out = self._run()
        self.assertEqual(code, 1)
        self.assertIn("運送 → 輸送", out)

    def test_note_repeating_linked_word_fails(self):
        self.a.synonyms.add(self.b)
        Vocabulary.objects.filter(pk=self.a.pk).update(synonyms_note="輸送、運搬")
        code, out = self._run()
        self.assertEqual(code, 1)
        self.assertIn("「輸送」", out)

    def test_soft_deleted_link_is_reported_not_failed(self):
        self.a.synonyms.add(self.b)
        self.b.soft_delete()
        code, out = self._run()
        self.assertEqual(code, 0)
        self.assertIn("運送 → 輸送", out)


class KanjiLogicTests(SimpleTestCase):
    """Chữ đứng trước / đứng sau (apps/vocabulary/kanji.py)."""

    WORDS = ["会議", "会議室", "定例会議", "面会", "飲み会", "立ち会わせる"]

    def test_neighbours(self):
        n = neighbours("会", self.WORDS)
        self.assertEqual([tuple(t) for t in n.before], [("例", "例会", 1), ("面", "面会", 1)])
        self.assertEqual([tuple(t) for t in n.after], [("議", "会議", 3)])
        self.assertEqual(n.others, ["飲み会", "立ち会わせる"])

    def test_repeated_kanji_counts_word_once(self):
        self.assertEqual([tuple(t) for t in neighbours("一", ["一人一人"]).after], [("人", "一人", 1)])
        self.assertEqual(dict(kanji_counts(["一人一人"])), {"一": 1, "人": 1})

    def test_iteration_mark_is_a_tile_but_not_a_kanji(self):
        self.assertEqual([t.char for t in neighbours("少", ["少々"]).after], ["々"])
        self.assertEqual(kanji_counts(["少々"]), [("少", 1)])
        self.assertFalse(is_kanji("々"))

    def test_clean_selection(self):
        self.assertEqual(clean_selection("会", "会議"), ("会", "会議"))
        self.assertEqual(clean_selection("会", "議題"), ("会", "会"))
        self.assertEqual(clean_selection("会", "会わ"), ("会", "会"))
        self.assertEqual(clean_selection("/", ""), ("", ""))
        self.assertEqual(clean_selection("会議", ""), ("", ""))


class KanjiViewTests(VocabularyTestCase):
    """Mục Kanji: danh sách chữ + trang một chữ."""

    def setUp(self):
        super().setUp()
        for word, reading in (("会議", "かいぎ"), ("会議室", "かいぎしつ"), ("面会", "めんかい"), ("飲み会", "のみかい")):
            self._word(word, reading, "x")

    def _index(self, **params):
        return self.client.get(reverse("vocabulary:kanji_index"), params)

    def _detail(self, char="会", **params):
        return self.client.get(reverse("vocabulary:kanji_detail", args=[char]), params)

    def test_requires_login(self):
        self.client.logout()
        self.assertEqual(self._index().status_code, 302)
        self.assertEqual(self._detail().status_code, 302)

    def test_index_lists_kanji_most_used_first(self):
        self.assertEqual(self._index().context["page_obj"].object_list[0], ("会", 4))

    def test_index_search_accepts_a_word(self):
        r = self._index(q="会議")
        self.assertEqual({c for c, _ in r.context["page_obj"].object_list}, {"会", "議"})

    def test_index_search_without_match_shows_empty_state(self):
        self.assertContains(self._index(q="abc"), message("vocabulary.kanji.empty"))

    def test_detail_without_pair_lists_every_word(self):
        r = self._detail()
        self.assertEqual(r.context["page_obj"].paginator.count, 4)
        self.assertEqual(r.context["neighbours"].others, ["飲み会"])

    def test_detail_pair_narrows_words(self):
        r = self._detail(ghep="会議")
        self.assertEqual({w.word for w in r.context["page_obj"].object_list}, {"会議", "会議室"})
        self.assertContains(r, reverse("vocabulary:kanji_detail", args=["議"]))

    def test_homographs_have_a_stable_order_across_pages(self):
        self.assertEqual(filter_vocabulary(self.user, contains="会").query.order_by, ("word", "pk"))

    def test_heading_language_and_speaker_names(self):
        self.assertContains(self._detail(), '<h2 class="serif">')
        self.assertContains(self._detail(ghep="会議"), '<h2 class="serif" lang="ja">')
        Vocabulary.objects.filter(word="会議").update(audio_url="https://example.com/a.mp3")
        self.assertContains(self._detail(), f'aria-label="{label("learning.flashcard.button.speak")}: 会議"')

    def test_bad_pair_is_ignored(self):
        for pair in ("xx", "会犬", "議題"):
            self.assertEqual(self._detail(ghep=pair).context["page_obj"].paginator.count, 4, pair)

    def test_unknown_char_is_404(self):
        for char in ("あ", "会議", "犬", "々"):
            self.assertEqual(self._detail(char).status_code, 404, char)

    def test_soft_deleted_word_disappears(self):
        Vocabulary.objects.get(word="面会").delete()
        self.assertEqual(self._detail().context["neighbours"].before, [])

    def test_selected_tile_in_folded_part_opens_it(self):
        for i, char in enumerate("社場員計費食館則合見長所"):
            self._word("会" + char, f"a{i}", "x")
            self._word("会" + char, f"b{i}", "x")
        self._word("会期", "かいき", "x")
        self.assertContains(self._detail(ghep="会期"), '<details class="kj-more" open>')
        self.assertNotContains(self._detail(), '<details class="kj-more" open>')
