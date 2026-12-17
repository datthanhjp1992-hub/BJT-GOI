"""
Chữ kanji đứng trước / đứng sau trong các từ của kho (mục "Kanji").

Tính thẳng từ `Vocabulary.word` mỗi lần mở trang, không lưu bảng riêng — nên
từ mới hay từ vừa sửa luôn hiện đúng. Thiết kế:
docs/superpowers/specs/2026-12-17-hoc-kanji-design.md
"""
import re
from collections import Counter
from typing import NamedTuple
from urllib.parse import urlencode

from django.urls import reverse

KANJI_PARAM = "kanji"
PAIR_PARAM = "ghep"

_KANJI = "[㐀-鿿豈-﫿]"
# 々 ghép được với chữ bên cạnh (少々) nhưng tự nó không phải một chữ để học.
_PART = "[㐀-鿿豈-﫿々]"
_KANJI_RE = re.compile(_KANJI)
# Lookahead để các cặp gối nhau: 会議室 -> 会議, 議室.
_PAIR_RE = re.compile(f"(?=({_PART}{_PART}))")


class Tile(NamedTuple):
    char: str
    pair: str
    count: int


class Neighbours(NamedTuple):
    before: list
    after: list
    others: list


def is_kanji(text):
    """Đúng MỘT chữ kanji."""
    return bool(_KANJI_RE.fullmatch(text or ""))


def _ranked(counter):
    return sorted(counter.items(), key=lambda item: (-item[1], item[0]))


def kanji_counts(words):
    """[(chữ, số từ chứa chữ đó)], nhiều từ trước."""
    return _ranked(Counter(char for word in words for char in set(_KANJI_RE.findall(word))))


def neighbours(char, words):
    """Các chữ SÁT BÊN `char`; `others` là từ có `char` mà không có chữ nào sát bên."""
    before, after, others = Counter(), Counter(), []
    for word in words:
        pairs = {pair for pair in _PAIR_RE.findall(word) if char in pair}
        before.update(pair for pair in pairs if pair[1] == char)
        after.update(pair for pair in pairs if pair[0] == char)
        if not pairs and char in word:
            others.append(word)
    return Neighbours(
        [Tile(pair[0], pair, count) for pair, count in _ranked(before)],
        [Tile(pair[1], pair, count) for pair, count in _ranked(after)],
        others,
    )


def clean_selection(kanji, pair):
    """(chữ, chuỗi mà từ phải chứa) từ tham số người dùng gửi lên.

    Chữ sai -> ("", ""); cặp sai -> lờ cặp đi, lấy mọi từ có chữ đó.
    """
    if not is_kanji(kanji):
        return "", ""
    if re.fullmatch(_PART * 2, pair or "") and kanji in pair:
        return kanji, pair
    return kanji, kanji


def detail_url(kanji, contains):
    """Trang của `kanji`, mở sẵn cặp `contains` nếu đang chọn một cặp."""
    url = reverse("vocabulary:kanji_detail", args=[kanji])
    return url if contains == kanji else f"{url}?{urlencode({PAIR_PARAM: contains})}"
