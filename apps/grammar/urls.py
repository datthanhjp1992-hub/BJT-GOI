from django.urls import path

from . import views

app_name = "grammar"

urlpatterns = [
    path("", views.index_view, name="index"),
    path("so-sanh/", views.compare_index_view, name="compare_index"),
    path("so-sanh/<int:pk>/", views.compare_detail_view, name="compare_detail"),
    path("bai-tap-tron/pdf/", views.mixed_pdf_view, name="mixed_pdf"),
    path("chuong/<str:category>/", views.chapter_view, name="chapter"),
    path("chuong/<str:category>/pdf/", views.chapter_pdf_view, name="chapter_pdf"),
    path("chuong/<str:category>/kiem-tra/", views.quiz_view, name="quiz"),
    path("chuong/<str:category>/kiem-tra/tra-loi/", views.quiz_answer_view, name="quiz_answer"),
]
