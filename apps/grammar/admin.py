from django.contrib import admin

from .models import GrammarCompareGroup, GrammarCompareItem, GrammarExercise, GrammarPattern


class GrammarExerciseInline(admin.StackedInline):
    model = GrammarExercise
    extra = 0


@admin.register(GrammarPattern)
class GrammarPatternAdmin(admin.ModelAdmin):
    list_display = ("pattern", "meaning_vi", "level", "category", "display_order")
    list_filter = ("level", "category")
    search_fields = ("pattern", "meaning_vi", "example_jp")
    inlines = [GrammarExerciseInline]


class GrammarCompareItemInline(admin.TabularInline):
    model = GrammarCompareItem
    extra = 0
    autocomplete_fields = ["pattern"]


@admin.register(GrammarCompareGroup)
class GrammarCompareGroupAdmin(admin.ModelAdmin):
    list_display = ("title_vi", "display_order")
    search_fields = ("title_vi", "items__pattern__pattern")
    inlines = [GrammarCompareItemInline]
