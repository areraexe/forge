from django.contrib import admin

from .models import Artefact


@admin.register(Artefact)
class ArtefactAdmin(admin.ModelAdmin):
    list_display = ("title", "kind", "link_status", "added_by", "created_at")
    list_filter = ("kind", "link_status")
    search_fields = ("title", "url", "description")
    readonly_fields = ("file_size", "original_filename", "link_status",
                       "link_status_detail", "link_http_status", "link_checked_at")
    autocomplete_fields = ("added_by",)
