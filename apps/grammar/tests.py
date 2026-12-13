"""
Test app grammar -- importer + trang danh sách.

Chay: python manage.py test apps.grammar
"""
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from . import importer
from . import pdf as grammar_pdf
from . import services
from .models import GrammarCompareGroup, GrammarExercise, GrammarPattern, UserGrammarProgress

User = get_user_model()
CSV = settings.BASE_DIR / "docs" / "data" / "grammar" / "grammar_pattern.csv"
EX_CSV = settings.BASE_DIR / "docs" / "data" / "grammar" / "grammar_exercise.csv"
CMP_CSV = settings.BASE_DIR / "docs" / "data" / "grammar" / "grammar_compare.csv"


class ImporterTests(TestCase):
    def test_real_csv_is_valid_and_reimport_is_idempotent(self):
        rows = importer.read_rows(CSV)
        self.assertEqual(len(rows), 500)
        self.assertEqual(importer.validate(rows), [])
        self.assertEqual(importer.apply_rows(rows), (500, 0, 0))
        self.assertEqual(importer.apply_rows(rows), (0, 0, 500))

    def test_changed_row_is_updated(self):
        rows = [{"pattern": "〜につけ", "meaning_vi": "mỗi khi", "level": "N2"}]
        importer.apply_rows(rows)
        rows[0]["meaning_vi"] = "cứ hễ"
        self.assertEqual(importer.apply_rows(rows), (0, 1, 0))
        self.assertEqual(GrammarPattern.objects.get().meaning_vi, "cứ hễ")

    def test_real_exercise_csv_is_valid_and_not_copied_from_examples(self):
        rows = importer.read_rows(CSV)
        importer.apply_rows(rows)
        examples = {r["pattern"]: r["example_jp"] for r in rows}
        ex_rows = importer.read_rows(EX_CSV)
        self.assertEqual(importer.validate_exercises(ex_rows, set(examples)), [])
        for r in ex_rows:
            self.assertNotEqual(r["sentence_jp"].replace(services.BLANK, r["answer"]), examples[r["pattern"]])
        n = len({r["pattern"] for r in ex_rows})
        self.assertEqual(importer.apply_exercises(ex_rows), (n, 0, 0))
        self.assertEqual(importer.apply_exercises(ex_rows), (0, 0, n))
        self.assertEqual(GrammarExercise.objects.count(), len(ex_rows))
        self.assertEqual({r["pattern"] for r in ex_rows}, set(examples))  # mẫu nào cũng có bài tập

    def test_exercise_edit_replaces_pattern_set(self):
        GrammarPattern.objects.create(pattern="〜につけ", meaning_vi="mỗi khi")
        row = {"pattern": "〜につけ", "sentence_jp": "見る（　　）思い出す。", "answer": "につけ",
               "wrong_1": "a", "wrong_2": "b", "wrong_3": "c"}
        importer.apply_exercises([row, {**row, "sentence_jp": "聞く（　　）思い出す。"}])
        self.assertEqual(importer.apply_exercises([row]), (0, 1, 0))
        self.assertEqual(GrammarExercise.objects.count(), 1)

    def test_validate_exercises_flags_bad_rows(self):
        ok = {"pattern": "A", "sentence_jp": "x（　　）y", "answer": "1", "wrong_1": "2", "wrong_2": "3", "wrong_3": "4"}
        rows = [ok, {**ok, "pattern": "Z"}, {**ok, "sentence_jp": "no blank"}, {**ok, "sentence_jp": "z（　　）", "wrong_3": "1"}, ok]
        self.assertEqual([line for line, _ in importer.validate_exercises(rows, {"A"})], [3, 4, 5, 6])

    def test_validate_flags_duplicate_and_missing(self):
        rows = [{"pattern": "A", "meaning_vi": "x"}, {"pattern": "A", "meaning_vi": "y"}, {"pattern": "", "meaning_vi": "z"}]
        self.assertEqual([line for line, _ in importer.validate(rows)], [3, 4])


class IndexViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="nguoihoc", password="MatKhauRatManh123")
        GrammarPattern.objects.create(pattern="〜につけ", meaning_vi="mỗi khi", level="N2", category="対象")
        GrammarPattern.objects.create(pattern="〜をよそに", meaning_vi="bất chấp", level="N1", category="無関係")

    def setUp(self):
        self.client.force_login(self.user)

    def test_requires_login(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse("grammar:index")).status_code, 302)

    def test_index_shows_chapters_in_book_order_not_patterns(self):
        resp = self.client.get(reverse("grammar:index"))
        self.assertEqual([c["jp"] for c in resp.context["chapters"]], ["対象", "無関係"])
        self.assertEqual(resp.context["chapters"][0]["vi"], "Đối tượng")
        self.assertNotContains(resp, "〜につけ")

    def test_chapter_page_shows_one_pattern_at_a_time(self):
        resp = self.client.get(reverse("grammar:chapter", args=["対象"]))
        self.assertEqual(resp.context["pattern"].pattern, "〜につけ")
        self.assertEqual((resp.context["i"], resp.context["total"]), (1, 1))
        self.assertNotContains(resp, "〜をよそに")

    def test_unknown_chapter_404(self):
        self.assertEqual(self.client.get(reverse("grammar:chapter", args=["xyz"])).status_code, 404)

    def test_search_spans_all_chapters(self):
        resp = self.client.get(reverse("grammar:index"), {"q": "bất chấp"})
        self.assertContains(resp, "〜をよそに")
        self.assertNotContains(resp, "〜につけ")


class QuizTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="nguoihoc", password="MatKhauRatManh123")
        cls.a = GrammarPattern.objects.create(pattern="〜につけ(て)", meaning_vi="mỗi khi", category="対象",
                                              example_jp="何かにつけて文句を言う。", display_order=1)
        cls.b = GrammarPattern.objects.create(pattern="〜について", meaning_vi="về việc", category="対象",
                                              example_jp="方針について話す。", display_order=2)
        cls.c = GrammarPattern.objects.create(pattern="〜ぬきで", meaning_vi="bỏ qua", category="対象",
                                              example_jp="仕事の話は抜きにして。", display_order=3)

    def setUp(self):
        self.client.force_login(self.user)
        self.url = reverse("grammar:quiz", args=["対象"])
        self.answer_url = reverse("grammar:quiz_answer", args=["対象"])

    def test_question_cloze_blanks_pattern_and_falls_back_to_meaning(self):
        chapter = [self.a, self.b, self.c]
        q = services.build_question(self.a, chapter)
        self.assertEqual((q["kind"], q["prompt"]), ("cloze", "何か（　　）て文句を言う。"))
        self.assertEqual(sorted(o["id"] for o in q["options"]), sorted(str(p.id) for p in chapter))
        self.assertEqual(services.build_question(self.c, chapter)["kind"], "meaning")
        self.assertEqual(q, services.build_question(self.a, chapter))  # tải lại không đổi thứ tự

    def _start(self):
        """Mở lượt làm bài mới; trả danh sách câu theo đúng thứ tự đã tráo của lượt đó."""
        self.client.get(self.url, {"moi": 1})
        seed = self.client.session["grammar_quiz_seed:対象"]
        return services.quiz_questions([self.a, self.b, self.c], seed)

    @staticmethod
    def _pos(questions, match):
        """Số câu (1-based) của câu đầu tiên thoả `match`."""
        return next(n for n, q in enumerate(questions, start=1) if match(q))

    def test_correct_answer_masters_wrong_answer_unmasters(self):
        qs = self._start()
        self.client.post(self.answer_url, {"i": self._pos(qs, lambda q: q["pattern"] == self.a), "option": self.a.id})
        self.client.post(self.answer_url, {"i": self._pos(qs, lambda q: q["pattern"] == self.b), "option": self.a.id})
        mastered = dict(UserGrammarProgress.objects.values_list("pattern_id", "is_mastered"))
        self.assertEqual(mastered, {self.a.id: True, self.b.id: False})

    def test_answer_twice_is_graded_once(self):
        qs = self._start()
        i = self._pos(qs, lambda q: q["pattern"] == self.a)
        self.client.post(self.answer_url, {"i": i, "option": self.a.id})
        self.client.post(self.answer_url, {"i": i, "option": self.b.id})
        p = UserGrammarProgress.objects.get(pattern=self.a)
        self.assertEqual((p.is_mastered, p.correct_count, p.wrong_count), (True, 1, 0))

    def test_result_lists_wrong_and_index_shows_progress(self):
        qs = self._start()
        self.client.post(self.answer_url, {"i": self._pos(qs, lambda q: q["pattern"] == self.a), "option": self.a.id})
        self.client.post(self.answer_url, {"i": self._pos(qs, lambda q: q["pattern"] == self.b), "option": self.c.id})
        resp = self.client.get(self.url, {"i": 4})
        self.assertEqual(resp.context["score"], 1)
        self.assertEqual([p.id for _, p in resp.context["wrong"]], [self.b.id, self.c.id])
        tile = self.client.get(reverse("grammar:index")).context["chapters"][0]
        self.assertEqual((tile["mastered"], tile["count"]), (1, 3))

    def test_bad_post_redirects_without_grading(self):
        resp = self.client.post(self.answer_url, {"i": 99, "option": "x"})
        self.assertEqual(resp.status_code, 302)
        self.assertFalse(UserGrammarProgress.objects.exists())

    def test_pattern_with_exercises_asks_them_instead_of_example(self):
        for n, sentence in enumerate(["見る（　　）思う。", "聞く（　　）思う。"], start=1):
            GrammarExercise.objects.create(pattern=self.a, sentence_jp=sentence, answer="につけ",
                                           wrong_1="について", wrong_2="ぬきで", wrong_3="に対して", display_order=n)
        questions = services.quiz_questions([self.a, self.b, self.c])
        self.assertEqual([q["prompt"] for q in questions[:2]], ["見る（　　）思う。", "聞く（　　）思う。"])
        self.assertEqual(len(questions), 4)  # 2 bài tập của a + 1 câu kiểu cũ cho b, c
        qs = self._start()
        self.assertEqual(self.client.get(self.url).context["total"], 4)

        # sai câu này, đúng câu kia -> mẫu a vẫn chưa thuộc
        self.client.post(self.answer_url, {"i": self._pos(qs, lambda q: q["prompt"] == "見る（　　）思う。"), "option": "について"})
        self.client.post(self.answer_url, {"i": self._pos(qs, lambda q: q["prompt"] == "聞く（　　）思う。"), "option": "につけ"})
        p = UserGrammarProgress.objects.get(pattern=self.a)
        self.assertEqual((p.is_mastered, p.correct_count, p.wrong_count), (False, 1, 1))
        resp = self.client.get(self.url, {"i": 5})
        self.assertEqual(resp.context["score"], 1)
        self.assertEqual([n for n, _ in resp.context["wrong"]], [1, 2, 3])

    def test_each_attempt_shuffles_and_keeps_same_pattern_apart(self):
        for n, sentence in enumerate(["見る（　　）思う。", "聞く（　　）思う。"], start=1):
            GrammarExercise.objects.create(pattern=self.a, sentence_jp=sentence, answer="につけ",
                                           wrong_1="について", wrong_2="ぬきで", wrong_3="に対して", display_order=n)
        chapter = [self.a, self.b, self.c]
        orders = set()
        for seed in range(30):
            keys = [q["key"] for q in services.quiz_questions(chapter, seed)]
            self.assertEqual(keys, [q["key"] for q in services.quiz_questions(chapter, seed)])  # cùng lượt = cùng thứ tự
            pats = [q["pattern"].id for q in services.quiz_questions(chapter, seed)]
            self.assertTrue(all(x != y for x, y in zip(pats, pats[1:])), pats)  # 2 câu của a không liền nhau
            orders.add(tuple(keys))
        self.assertGreater(len(orders), 1)  # lượt khác -> thứ tự khác

    def test_quiz_takes_at_most_two_exercises_per_pattern(self):
        for n, sentence in enumerate(["見る（　　）思う。", "聞く（　　）思う。", "読む（　　）思う。"], start=1):
            GrammarExercise.objects.create(pattern=self.a, sentence_jp=sentence, answer="につけ",
                                           wrong_1="について", wrong_2="ぬきで", wrong_3="に対して", display_order=n)
        chapter = [self.a, self.b, self.c]
        picked = set()
        for seed in range(20):
            keys = [q["key"] for q in services.quiz_questions(chapter, seed, 2) if q["pattern"] == self.a]
            self.assertEqual(len(keys), 2)
            self.assertEqual(keys, [q["key"] for q in services.quiz_questions(chapter, seed, 2) if q["pattern"] == self.a])
            picked.add(frozenset(keys))
        self.assertGreater(len(picked), 1)  # lượt khác -> bộ câu khác
        self.assertEqual(len(services.quiz_questions(chapter)), 3 + 1 + 1)  # PDF/đề trộn vẫn lấy đủ
        self.assertEqual(self.client.get(self.url, {"i": 1}).context["total"], 2 + 1 + 1)

    def test_answer_without_open_attempt_is_not_graded(self):
        self.client.post(self.answer_url, {"i": 1, "option": self.a.id})
        self.assertFalse(UserGrammarProgress.objects.exists())

    def test_chapter_pdf_inline_and_download(self):
        GrammarExercise.objects.create(pattern=self.a, sentence_jp="見る（　　）思う。", answer="につけ",
                                       wrong_1="について", wrong_2="ぬきで", wrong_3="に対して",
                                       translation_vi="Mỗi khi thấy", explanation_vi="vì sao")
        url = reverse("grammar:chapter_pdf", args=["対象"])
        resp = self.client.get(url)
        self.assertEqual((resp.status_code, resp["Content-Type"]), (200, "application/pdf"))
        self.assertTrue(resp.content.startswith(b"%PDF"))
        self.assertTrue(resp["Content-Disposition"].startswith("inline"))
        self.assertTrue(self.client.get(url, {"download": 1})["Content-Disposition"].startswith("attachment"))
        self.assertEqual(self.client.get(reverse("grammar:chapter_pdf", args=["xyz"])).status_code, 404)

    def test_chapter_pdf_takes_at_most_two_exercises_per_pattern(self):
        for n, sentence in enumerate(["見る（　　）思う。", "聞く（　　）思う。", "読む（　　）思う。"], start=1):
            GrammarExercise.objects.create(pattern=self.a, sentence_jp=sentence, answer="につけ",
                                           wrong_1="について", wrong_2="ぬきで", wrong_3="に対して", display_order=n)
        with mock.patch("apps.grammar.pdf._question_flowables", return_value=[]) as fl:
            grammar_pdf.build_chapter_pdf("対象", 1, "x", [self.a, self.b, self.c])
        self.assertEqual(sum(c.args[1]["pattern"] == self.a for c in fl.call_args_list), 2)

    def test_chapter_page_links_to_pdf(self):
        self.assertContains(self.client.get(reverse("grammar:chapter", args=["対象"])),
                            reverse("grammar:chapter_pdf", args=["対象"]))


class CompareTests(TestCase):
    """Nhóm mẫu dễ nhầm: importer + trang danh sách/chi tiết + dòng "Dễ nhầm với" ở trang học."""

    ROW = {"title_vi": "AとB", "tip_vi": "mẹo", "patterns": "〜につけ|〜について",
           "uses_vi": "mỗi khi|về việc", "examples_jp": "見るにつけ|方針について", "examples_vi": "x|y"}

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="nguoihoc", password="MatKhauRatManh123")
        cls.a = GrammarPattern.objects.create(pattern="〜につけ", meaning_vi="mỗi khi", category="対象", display_order=1)
        cls.b = GrammarPattern.objects.create(pattern="〜について", meaning_vi="về việc", category="対象", display_order=2)

    def setUp(self):
        self.client.force_login(self.user)

    def test_real_compare_csv_is_valid_and_reimport_is_idempotent(self):
        importer.apply_rows(importer.read_rows(CSV))
        known = set(GrammarPattern.objects.values_list("pattern", flat=True))
        rows = importer.read_rows(CMP_CSV)
        self.assertEqual(importer.validate_compare(rows, known), [])
        self.assertEqual(importer.apply_compare(rows)[0], len(rows))
        self.assertEqual(importer.apply_compare(rows), (0, 0, len(rows), 0))

    def test_validate_compare_flags_bad_rows(self):
        known = {"〜につけ", "〜について"}
        rows = [self.ROW, {**self.ROW, "title_vi": "x", "patterns": "〜につけ|〜không có"},
                {**self.ROW, "title_vi": "y", "uses_vi": "chỉ một"}, {**self.ROW, "title_vi": "z", "patterns": "〜につけ|〜につけ"},
                self.ROW]
        self.assertEqual([line for line, _ in importer.validate_compare(rows, known)], [3, 4, 5, 6])

    def test_edit_updates_and_missing_group_is_removed(self):
        importer.apply_compare([self.ROW])
        self.assertEqual(importer.apply_compare([{**self.ROW, "tip_vi": "mẹo mới"}]), (0, 1, 0, 0))
        self.assertEqual(GrammarCompareGroup.objects.get().tip_vi, "mẹo mới")
        self.assertEqual(importer.apply_compare([]), (0, 0, 0, 1))
        self.assertFalse(GrammarCompareGroup.objects.exists())

    def test_pages_show_group_and_chapter_links_to_it(self):
        importer.apply_compare([self.ROW])
        g = GrammarCompareGroup.objects.get()
        self.assertContains(self.client.get(reverse("grammar:compare_index")), g.title_vi)
        detail = self.client.get(reverse("grammar:compare_detail", args=[g.pk]))
        self.assertContains(detail, "方針について")
        self.assertContains(detail, reverse("grammar:chapter", args=["対象"]) + "?i=2")  # link học đúng mẫu b
        chapter = self.client.get(reverse("grammar:chapter", args=["対象"]))  # đang ở mẫu a
        self.assertContains(chapter, reverse("grammar:compare_detail", args=[g.pk]))
        self.assertContains(chapter, "〜について")
        # cả chương nhúng sẵn (JS chuyển mẫu không request); chỉ mẫu ?i= đang hiện
        self.assertContains(chapter, '<section data-slide="1"', count=1)
        self.assertContains(chapter, 'data-slide="2" data-title="〜について', count=1)
        self.assertContains(chapter, " hidden>", count=1)
        self.assertContains(self.client.get(reverse("grammar:index")), reverse("grammar:compare_index"))
        self.assertEqual(self.client.get(reverse("grammar:compare_detail", args=[999])).status_code, 404)

    def test_chapter_pdf_includes_groups_of_its_patterns(self):
        importer.apply_compare([self.ROW])
        other = GrammarPattern.objects.create(pattern="〜をよそに", meaning_vi="mặc kệ", category="無関係")
        self.assertEqual([g.title_vi for g in services.compare_groups_in([self.a, self.b])], ["AとB"])
        self.assertEqual(services.compare_groups_in([other]), [])
        resp = self.client.get(reverse("grammar:chapter_pdf", args=["対象"]))
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.content.startswith(b"%PDF"))


class MixedPdfTests(TestCase):
    """Tab "Bài tập ngữ pháp" ở trang Luyện tập: trộn bài tập nhiều chương vào một PDF."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="nguoihoc", password="MatKhauRatManh123")
        cls.a = GrammarPattern.objects.create(pattern="〜につけ", meaning_vi="mỗi khi", category="対象",
                                              example_jp="見るにつけ思い出す。")
        cls.b = GrammarPattern.objects.create(pattern="〜について", meaning_vi="về việc", category="対象")
        cls.c = GrammarPattern.objects.create(pattern="〜をよそに", meaning_vi="mặc kệ", category="無関係")
        GrammarExercise.objects.create(pattern=cls.a, sentence_jp="x（　　）", answer="につけ",
                                       wrong_1="1", wrong_2="2", wrong_3="3")

    def setUp(self):
        self.client.force_login(self.user)

    def test_mixed_questions_cover_all_chosen_chapters_and_shuffle_by_seed(self):
        qs = services.mixed_questions(["対象", "無関係"], 1)
        self.assertEqual(sorted(q["key"] for q in qs), sorted([f"e{GrammarExercise.objects.get().id}",
                                                              f"p{self.b.id}", f"p{self.c.id}"]))
        self.assertEqual([q["key"] for q in qs], [q["key"] for q in services.mixed_questions(["対象", "無関係"], 1)])
        self.assertEqual(len(services.mixed_questions(["無関係"], 1)), 1)

    def test_mixed_questions_limit_spreads_over_patterns(self):
        for i in range(3):  # câu thứ 2, 3 của mẫu a
            GrammarExercise.objects.create(pattern=self.a, sentence_jp=f"y{i}（　　）", answer="につけ",
                                           wrong_1="1", wrong_2="2", wrong_3="3")
        for seed in range(5):
            qs = services.mixed_questions(["対象", "無関係"], seed, 3)
            self.assertEqual(sorted(q["pattern"].id for q in qs), sorted([self.a.id, self.b.id, self.c.id]))
            self.assertEqual(len(services.mixed_questions(["対象", "無関係"], seed, 4)), 4)
        self.assertEqual(len(services.mixed_questions(["対象", "無関係"], 1, 99)), 6)  # thiếu thì lấy hết

    def test_pdf_count_param(self):
        url = reverse("grammar:mixed_pdf")
        for count in ("1", "abc", "-5", ""):
            resp = self.client.get(url, {"chapter": "対象", "count": count})
            self.assertEqual(resp.status_code, 200, count)

    def test_pdf_and_empty_selection(self):
        url = reverse("grammar:mixed_pdf")
        resp = self.client.get(url, {"chapter": ["対象", "無関係", "lạ"]})
        self.assertEqual((resp.status_code, resp["Content-Type"]), (200, "application/pdf"))
        self.assertIn("bai-tap-ngu-phap-2-chuong.pdf", resp["Content-Disposition"])
        self.assertRedirects(self.client.get(url, {"chapter": "lạ"}),
                             reverse("practice_sheets:create") + "#grammar", fetch_redirect_response=False)

    def test_practice_page_lists_chapters(self):
        resp = self.client.get(reverse("practice_sheets:create"))
        self.assertContains(resp, reverse("grammar:mixed_pdf"))
        self.assertContains(resp, 'name="chapter" value="無関係"')
        self.assertContains(resp, 'name="count" value="50"')
