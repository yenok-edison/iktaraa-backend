from rest_framework import serializers
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction

from .models import Category


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = [
            "id",
            "name",
            "slug",
            "description",
            "sort_order",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Category name cannot be empty.")
        return value

    def validate_slug(self, value):
        value = value.strip().lower()
        if not value:
            raise serializers.ValidationError("Slug cannot be empty.")
        return value

    def validate(self, attrs):
        name = attrs.get(
            "name",
            self.instance.name if self.instance else "",
        )
        slug = attrs.get(
            "slug",
            self.instance.slug if self.instance else "",
        )

        if not name or not name.strip():
            raise serializers.ValidationError({
                "name": "Category name is required."
            })

        if not slug or not slug.strip():
            raise serializers.ValidationError({
                "slug": "Category slug is required."
            })

        return attrs

    def _run_model_validation(self, instance):
        try:
            instance.full_clean()
        except DjangoValidationError as exc:
            if hasattr(exc, "message_dict"):
                raise serializers.ValidationError(exc.message_dict)
            raise serializers.ValidationError(exc.messages)

    @transaction.atomic
    def create(self, validated_data):
        category = Category(**validated_data)
        self._run_model_validation(category)
        category.save()
        return category

    @transaction.atomic
    def update(self, instance, validated_data):
        for field, value in validated_data.items():
            setattr(instance, field, value)

        self._run_model_validation(instance)
        instance.save()
        return instance