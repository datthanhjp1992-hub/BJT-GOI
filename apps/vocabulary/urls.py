from django.urls import path

from . import views

app_name = "vocabulary"

urlpatterns = [
    # Thư viện toàn bộ từ vựng (mục "Từ vựng" trên topbar trỏ vào đây).
    path("", views.vocabulary_list_view, name="index"),
    # Cùng một view, lọc sẵn theo chủ đề.
    path("topic/<slug:topic_slug>/", views.vocabulary_list_view, name="list"),
    # Mục Kanji: lưới chữ, rồi trang một chữ (?ghep=会議 chọn cặp đang xem).
    path("kanji/", views.kanji_index_view, name="kanji_index"),
    path("kanji/<str:char>/", views.kanji_detail_view, name="kanji_detail"),
]
