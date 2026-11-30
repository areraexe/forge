"""Serializers for evidence."""

from __future__ import annotations

from rest_framework import serializers

from forge.accounts.serializers import PublicUserSerializer

from .models import ALLOWED_UPLOAD_EXTENSIONS, MAX_UPLOAD_BYTES, Artefact


class ArtefactSerializer(serializers.ModelSerializer):
    added_by = PublicUserSerializer(read_only=True)
    kind_display = serializers.CharField(source="get_kind_display", read_only=True)
    link_status_display = serializers.CharField(source="get_link_status_display",
                                                read_only=True)
    needs_attention = serializers.BooleanField(read_only=True)
    is_link = serializers.BooleanField(read_only=True)
    file_url = serializers.SerializerMethodField()

    class Meta:
        model = Artefact
        fields = [
            "id", "kind", "kind_display", "title", "description",
            "url", "file_url", "original_filename", "file_size", "is_link",
            "link_status", "link_status_display", "link_status_detail",
            "link_checked_at", "needs_attention",
            "added_by", "created_at",
        ]
        read_only_fields = fields

    def get_file_url(self, obj) -> str | None:
        if not obj.file:
            return None
        request = self.context.get("request")
        url = obj.file.url
        return request.build_absolute_uri(url) if request else url


class ArtefactWriteSerializer(serializers.Serializer):
    """
    Creating one. Not a ModelSerializer: the owner is taken from the URL, and
    the link-or-file rule is a model invariant rather than a field rule.
    """

    kind = serializers.ChoiceField(choices=Artefact.Kind.choices,
                                   default=Artefact.Kind.OTHER)
    title = serializers.CharField(max_length=160)
    description = serializers.CharField(max_length=1000, required=False,
                                        allow_blank=True)
    url = serializers.URLField(max_length=500, required=False, allow_blank=True)
    file = serializers.FileField(required=False, allow_null=True)

    def validate(self, attrs):
        has_url = bool((attrs.get("url") or "").strip())
        has_file = attrs.get("file") is not None
        if has_url and has_file:
            raise serializers.ValidationError(
                "Give a link or upload a file, not both."
            )
        if not has_url and not has_file:
            raise serializers.ValidationError(
                "Add a link or upload a file. A title on its own is not evidence."
            )
        if has_file:
            upload = attrs["file"]
            extension = (upload.name.rsplit(".", 1)[-1] if "." in upload.name
                         else "").lower()
            if extension not in ALLOWED_UPLOAD_EXTENSIONS:
                raise serializers.ValidationError({
                    "file": f"'.{extension}' files cannot be uploaded. Accepted: "
                            f"{', '.join(ALLOWED_UPLOAD_EXTENSIONS)}. Code belongs "
                            f"in a repository link, which keeps its history."
                })
            if upload.size > MAX_UPLOAD_BYTES:
                megabytes = MAX_UPLOAD_BYTES // (1024 * 1024)
                raise serializers.ValidationError({
                    "file": f"That file is {upload.size / 1024 / 1024:.1f} MB, over "
                            f"the {megabytes} MB limit. For a long recording, put "
                            f"it on YouTube or Drive and add the link instead."
                })
        return attrs
