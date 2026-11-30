
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import serializers

from .models import Author, MediaAsset


class AuthorSerializer(serializers.ModelSerializer):
    avatar_id = serializers.PrimaryKeyRelatedField(
        source="avatar",
        queryset=MediaAsset.objects.all(),
        required=False,
        allow_null=True,
    )
    avatar_url = serializers.SerializerMethodField()

    class Meta:
        model = Author
        fields = [
            "id",
            "name",
            "slug",
            "avatar_id",
            "avatar_url",
            "role",
            "bio",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    # def get_avatar_url(self, obj):
    #     if not obj.avatar or not obj.avatar.file:
    #         return None

    #     request = self.context.get("request")
    #     url = obj.avatar.file.url

    #     return request.build_absolute_uri(url) if request else url
    def get_avatar_url(self, obj):
        if not obj.avatar:
            return None

        request = self.context.get("request")

        if obj.avatar.file:
            url = obj.avatar.file.url
        elif obj.avatar.external_url:
            url = obj.avatar.external_url
        else:
            return None

        return request.build_absolute_uri(url) if request else url

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Author name cannot be empty.")
        return value

    def validate(self, attrs):
        instance = getattr(self, "instance", None)

        name = attrs.get("name", instance.name if instance else "")
        slug = attrs.get("slug", instance.slug if instance else "")

        if not name.strip():
            raise serializers.ValidationError(
                {"name": "Author name cannot be empty."}
            )

        if not slug.strip():
            raise serializers.ValidationError(
                {"slug": "Author slug cannot be empty."}
            )

        return attrs

    def _full_clean(self, instance):
        try:
            instance.full_clean()
        except DjangoValidationError as exc:
            if hasattr(exc, "message_dict"):
                raise serializers.ValidationError(exc.message_dict) from exc
            raise serializers.ValidationError(
                {"detail": exc.messages}
            ) from exc

    @transaction.atomic
    def create(self, validated_data):
        instance = Author(**validated_data)
        self._full_clean(instance)
        instance.save()
        return instance

    @transaction.atomic
    def update(self, instance, validated_data):
        for field, value in validated_data.items():
            setattr(instance, field, value)

        self._full_clean(instance)
        instance.save()
        return instance
