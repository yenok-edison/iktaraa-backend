from rest_framework import serializers
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction

from django.contrib.auth import get_user_model

from .models import *
from django.contrib.auth import password_validation


class PostQuoteReadSerializer(serializers.ModelSerializer):
    class Meta:
        model = PostQuote
        fields = ["id", "quote", "quote_author", "position"]


class PostSpecificationReadSerializer(serializers.ModelSerializer):
    class Meta:
        model = PostSpecification
        fields = ["id", "label", "value", "position"]


class PostSectionReadSerializer(serializers.ModelSerializer):
    quotes = PostQuoteReadSerializer(many=True, read_only=True)
    specifications = PostSpecificationReadSerializer(
        many=True,
        read_only=True,
    )

    class Meta:
        model = PostSection
        fields = [
            "id",
            "heading",
            "body",
            "position",
            "pro_tip",
            "quotes",
            "specifications",
        ]


class PostHighlightReadSerializer(serializers.ModelSerializer):
    class Meta:
        model = PostHighlight
        fields = ["id", "text", "position"]


class MusicEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = MusicEvent
        fields = [
            "id",
            "title",
            "slug",
            "description",
            "starts_at",
            "ends_at",
            "timezone_name",
            "location",
            "city",
            "genre",
            "badge",
            "price_amount",
            "currency",
            "capacity",
            "spots_left",
            "registration_url",
            "status",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate(self, attrs):
        # Use incoming values for PATCH and existing values for omitted fields.
        instance = getattr(self, "instance", None)

        starts_at = attrs.get(
            "starts_at",
            getattr(instance, "starts_at", None),
        )
        ends_at = attrs.get(
            "ends_at",
            getattr(instance, "ends_at", None),
        )
        capacity = attrs.get(
            "capacity",
            getattr(instance, "capacity", None),
        )
        spots_left = attrs.get(
            "spots_left",
            getattr(instance, "spots_left", None),
        )

        errors = {}

        if starts_at and ends_at and ends_at <= starts_at:
            errors["ends_at"] = "End time must be after start time."

        if (
            capacity is not None
            and spots_left is not None
            and spots_left > capacity
        ):
            errors["spots_left"] = (
                "Spots left cannot exceed the event capacity."
            )

        if errors:
            raise serializers.ValidationError(errors)

        return attrs
    
    

    
    



class MediaAssetReadSerializer(serializers.ModelSerializer):
    url = serializers.SerializerMethodField()

    class Meta:
        model = MediaAsset
        fields = [
            "id",
            "title",
            "media_type",
            "url",
            "alt_text",
            "credit",
        ]

    def get_url(self, obj):
        if obj.file:
            url = obj.file.url
        elif obj.external_url:
            url = obj.external_url
        else:
            return None

        request = self.context.get("request")
        return request.build_absolute_uri(url) if request else url
    
    
class AudioSnippetReadSerializer(serializers.ModelSerializer):
    media = MediaAssetReadSerializer(read_only=True)

    class Meta:
        model = AudioSnippet
        fields = [
            "id",
            "title",
            "artist",
            "duration_seconds",
            "genre",
            "media",
        ]



class RelatedPostCardSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(
        source="category.name",
        read_only=True,
    )
    author_name = serializers.CharField(
        source="author.name",
        read_only=True,
    )
    featured_image = MediaAssetReadSerializer(read_only=True)

    class Meta:
        model = BlogPost
        fields = [
            "id",
            "title",
            "slug",
            "short_description",
            "category_name",
            "author_name",
            "featured_image",
            "image_alt",
            "published_at",
            "read_time_minutes",
        ]
    
    
class RelatedPostReadSerializer(serializers.ModelSerializer):
    related_post = RelatedPostCardSerializer(read_only=True)

    class Meta:
        model = RelatedPost
        fields = ["id", "position", "related_post"]


class TagReadSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tag
        fields = ["id", "name", "slug"]


class CategoryReadSerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ["id", "name", "slug", "description"]


class AuthorReadSerializer(serializers.ModelSerializer):
    avatar_url = serializers.SerializerMethodField()

    class Meta:
        model = Author
        fields = ["id", "name", "slug", "role", "bio", "avatar_url"]

    def get_avatar_url(self, obj):
        if not obj.avatar:
            return None

        if obj.avatar.file:
            url = obj.avatar.file.url
        elif obj.avatar.external_url:
            url = obj.avatar.external_url
        else:
            return None

        request = self.context.get("request")
        return request.build_absolute_uri(url) if request else url
    
    
class BlogPostStatsReadSerializer(serializers.ModelSerializer):
    class Meta:
        model = BlogPostStats
        fields = [
            "views",
            "likes",
        ]


class BlogPostSerializer(serializers.ModelSerializer):
    # Related IDs are accepted on writes and returned on reads.
    category_id = serializers.PrimaryKeyRelatedField(
        source="category",
        queryset=Category.objects.all(),
    )
    author_id = serializers.PrimaryKeyRelatedField(
        source="author",
        queryset=Author.objects.all(),
    )
    featured_image_id = serializers.PrimaryKeyRelatedField(
        source="featured_image",
        queryset=MediaAsset.objects.all(),
        required=False,
        allow_null=True,
    )
    tags = serializers.PrimaryKeyRelatedField(
        queryset=Tag.objects.all(),
        many=True,
        required=False,
    )
    category_name = serializers.StringRelatedField(
        source="category",
        read_only=True,
    )
    author_name = serializers.StringRelatedField(
        source="author",
        read_only=True,
    )
    featured_image_name = serializers.StringRelatedField(
        source="featured_image",
        read_only=True,
        allow_null=True,
    )
    tag_names = serializers.SerializerMethodField()
    
    category_details = CategoryReadSerializer(
        source="category",
        read_only=True,
    )

    author_details = AuthorReadSerializer(
        source="author",
        read_only=True,
    )

    featured_image = MediaAssetReadSerializer(
        read_only=True,
    )

    tag_details = TagReadSerializer(
        source="tags",
        many=True,
        read_only=True,
    )

    sections = PostSectionReadSerializer(
        many=True,
        read_only=True,
    )

    highlights = PostHighlightReadSerializer(
        many=True,
        read_only=True,
    )

    audio_snippet = serializers.SerializerMethodField()

    related_posts = RelatedPostReadSerializer(
        source="related_post_links",
        many=True,
        read_only=True,
    )
    
    stats = serializers.SerializerMethodField()
    comments_count = serializers.IntegerField(
        source="approved_comments_count",
        read_only=True,
    )

    class Meta:
        model = BlogPost
        fields = [
            "id",
            "title",
            "slug",
            "category_id",
            "category_name",
            "author_id",
            "author_name",
            "short_description",
            "introduction",
            "conclusion",
            "featured_image_id",
            "featured_image_name",
            "image_alt",
            "tags",
            "tag_names",
            "status",
            "published_at",
            "read_time_minutes",
            "is_highlight",
            "highlight_badge",
            "is_trending",
            "trending_rank",
            "meta_title",
            "meta_description",
            "category_details",
            "author_details",
            "featured_image",
            "tag_details",
            "sections",
            "highlights",
            "audio_snippet",
            "stats",
            "comments_count",
            "related_posts",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def get_tag_names(self, obj):
        # The view prefetches tags to avoid a query per post.
        return [str(tag) for tag in obj.tags.all()]
    
    def get_stats(self, obj):
        stats = getattr(obj, "stats", None)

        if not stats:
            return {
                "views": 0,
                "likes": 0,
            }

        return {
            "views": stats.views,
            "likes": stats.likes,
        }
        
    def get_audio_snippet(self, obj):
        snippet = getattr(obj, "audio_snippet", None)

        if not snippet:
            return None

        return AudioSnippetReadSerializer(
            snippet,
            context=self.context,
        ).data

    def validate(self, attrs):
        instance = getattr(self, "instance", None)

        status = attrs.get(
            "status",
            instance.status if instance else BlogPost.Status.DRAFT,
        )
        published_at = attrs.get(
            "published_at",
            instance.published_at if instance else None,
        )
        read_time = attrs.get(
            "read_time_minutes",
            instance.read_time_minutes if instance else 5,
        )
        trending_rank = attrs.get(
            "trending_rank",
            instance.trending_rank if instance else None,
        )

        errors = {}

        if status == BlogPost.Status.PUBLISHED and published_at is None:
            errors["published_at"] = (
                "A publication date/time is required for published posts."
            )

        if read_time < 1:
            errors["read_time_minutes"] = "Read time must be at least 1 minute."

        if trending_rank is not None and trending_rank < 1:
            errors["trending_rank"] = "Trending rank must be at least 1."

        if errors:
            raise serializers.ValidationError(errors)

        return attrs

    def _validate_model(self, instance):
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
        tags = validated_data.pop("tags", [])
        instance = BlogPost(**validated_data)
        self._validate_model(instance)
        instance.save()

        if tags:
            instance.tags.set(tags)

        return instance

    @transaction.atomic
    def update(self, instance, validated_data):
        tags = validated_data.pop("tags", None)

        for field, value in validated_data.items():
            setattr(instance, field, value)

        self._validate_model(instance)
        instance.save()

        # Omitted tags means leave existing tags unchanged.
        if tags is not None:
            instance.tags.set(tags)

        return instance
    
    

# ============================================================
# BLOG READER AUTHENTICATION SERIALIZERS
# ============================================================

User = get_user_model()



class ReaderRegistrationSerializer(serializers.Serializer):
    """
    Register a shared Iktaraa account.
    Creates Django User, IktaraaProfile and BlogReader.
    """

    full_name = serializers.CharField(
        max_length=150,
        trim_whitespace=True,
    )

    email = serializers.EmailField()

    mobile_number = serializers.CharField(
        max_length=20,
        trim_whitespace=True,
    )

    password = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
        style={"input_type": "password"},
    )

    password_confirm = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
        style={"input_type": "password"},
    )

    def validate_email(self, value):
        return value.strip().lower()

    def validate(self, attrs):
        if attrs["password"] != attrs["password_confirm"]:
            raise serializers.ValidationError({
                "password_confirm": "Passwords do not match."
            })

        try:
            password_validation.validate_password(
                attrs["password"]
            )
        except DjangoValidationError as exc:
            raise serializers.ValidationError({
                "password": list(exc.messages)
            })

        return attrs

    @transaction.atomic
    def create(self, validated_data):
        full_name = validated_data["full_name"].strip()
        email = validated_data["email"].lower()
        mobile_number = validated_data["mobile_number"].strip()
        password = validated_data["password"]

        existing_users = User.objects.filter(
            email__iexact=email
        )

        if existing_users.count() > 1:
            raise serializers.ValidationError({
                "email": (
                    "Multiple accounts use this email. "
                    "Please contact support."
                )
            })

        user = existing_users.first()

        if user:
            if user.is_staff or user.is_superuser:
                raise serializers.ValidationError({
                    "email": (
                        "This email cannot be registered "
                        "as a reader account."
                    )
                })

            profile = IktaraaProfile.objects.filter(
                user=user
            ).first()

            if profile and profile.is_email_verified:
                raise serializers.ValidationError({
                    "email": (
                        "This email is already registered. "
                        "Please log in."
                    )
                })

            # Do not overwrite an existing account that already
            # has a usable password.
            if user.has_usable_password():
                raise serializers.ValidationError({
                    "email": (
                        "An account already exists with this email. "
                        "Please log in or reset your password."
                    )
                })

            user.set_password(password)
            user.save(update_fields=["password"])

        else:
            username_field = User.USERNAME_FIELD

            user_data = {
                username_field: email,
            }

            if username_field != "email":
                user_data["email"] = email

            user = User._default_manager.create_user(
                **user_data
            )

            user.set_password(password)
            user.save(update_fields=["password"])

        profile, _ = IktaraaProfile.objects.get_or_create(
            user=user,
            defaults={
                "full_name": full_name,
                "mobile_number": mobile_number,
                "is_email_verified": False,
            },
        )

        profile.full_name = full_name
        profile.mobile_number = mobile_number
        profile.save(
            update_fields=[
                "full_name",
                "mobile_number",
                "updated_at",
            ]
        )

        # Preserve the existing blog-specific reader record.
        reader, _ = BlogReader.objects.get_or_create(
            user=user,
            defaults={
                "full_name": full_name,
                "is_email_verified": False,
            },
        )

        if not reader.is_email_verified:
            reader.full_name = full_name
            reader.save(
                update_fields=["full_name", "updated_at"]
            )

        return reader



class ReaderOTPVerificationSerializer(serializers.Serializer):
    """
    Validate the reader's email and six-digit OTP format.
    Actual OTP verification happens in the API view.
    """

    email = serializers.EmailField()

    otp = serializers.RegexField(
        regex=r"^\d{6}$",
        error_messages={
            "invalid": "Enter a valid six-digit OTP."
        },
    )
    
    platform = serializers.ChoiceField(
        choices=["blog", "events"],
        required=False,
        default="blog",
    )

    def validate_email(self, value):
        return value.strip().lower()


class BlogReaderSerializer(serializers.ModelSerializer):
    """
    Return reader profile information to the frontend.
    """

    email = serializers.EmailField(
        source="user.email",
        read_only=True,
    )

    class Meta:
        model = BlogReader
        fields = [
            "id",
            "full_name",
            "email",
            "is_email_verified",
            "created_at",
        ]
        read_only_fields = fields



class IktaraaProfileSerializer(serializers.ModelSerializer):
    
    user_id = serializers.IntegerField(
        source="user.id",
        read_only=True,
    )
    email = serializers.EmailField(
        source="user.email",
        read_only=True,
    )

    class Meta:
        model = IktaraaProfile
        fields = [
            "id",
            "user_id",
            "full_name",
            "mobile_number",
            "email",
            "is_email_verified",
            "last_login_at",
            "last_login_platform",
            "created_at",
        ]
        read_only_fields = fields


# ============================================================
# BLOG COMMENT SERIALIZER
# ============================================================

class BlogCommentSerializer(serializers.ModelSerializer):

    reader_name = serializers.CharField(
        source="reader.full_name",
        read_only=True,
    )

    reader_email = serializers.EmailField(
        source="reader.user.email",
        read_only=True,
    )

    class Meta:
        model = BlogComment

        fields = [
            "id",
            "post",
            "reader_name",
            "reader_email",
            "content",
            "status",
            "created_at",
        ]

        read_only_fields = [
            "id",
            "reader_name",
            "reader_email",
            "status",
            "created_at",
        ]

    def validate_content(self, value):
        value = value.strip()

        if len(value) < 2:
            raise serializers.ValidationError(
                "Your comment must contain at least 2 characters."
            )

        if len(value) > 3000:
            raise serializers.ValidationError(
                "Your comment cannot exceed 3000 characters."
            )

        return value

    def validate_post(self, value):
        if value.status != "published":
            raise serializers.ValidationError(
                "Comments can only be added to published articles."
            )

        return value
    
    
    

class ReaderLoginSerializer(serializers.Serializer):
    """
    Validate shared Iktaraa email/password login credentials.
    """

    email = serializers.EmailField()

    password = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
        style={"input_type": "password"},
    )

    platform = serializers.ChoiceField(
        choices=["blog", "events"],
        required=False,
        default="blog",
    )

    def validate_email(self, value):
        return value.strip().lower()



class ReaderPasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()

    def validate_email(self, value):
        return value.strip().lower()



class ReaderPasswordResetVerifySerializer(serializers.Serializer):
    email = serializers.EmailField()
    otp = serializers.RegexField(
        regex=r"^\d{6}$",
        error_messages={
            "invalid": "Enter a valid six-digit OTP."
        },
    )

    def validate_email(self, value):
        return value.strip().lower()



class ReaderPasswordResetConfirmSerializer(serializers.Serializer):
    email = serializers.EmailField()
    otp = serializers.RegexField(
        regex=r"^\d{6}$",
        error_messages={
            "invalid": "Enter a valid six-digit OTP."
        },
    )
    password = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
        style={"input_type": "password"},
    )
    password_confirm = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
        style={"input_type": "password"},
    )

    def validate_email(self, value):
        return value.strip().lower()

    def validate(self, attrs):
        if attrs["password"] != attrs["password_confirm"]:
            raise serializers.ValidationError({
                "password_confirm": "Passwords do not match."
            })

        from django.contrib.auth.password_validation import validate_password

        validate_password(attrs["password"])

        return attrs


# ============================================================
# BLOG BOOKMARK SERIALIZER
# ============================================================

class BlogBookmarkSerializer(serializers.ModelSerializer):

    post_title = serializers.CharField(
        source="post.title",
        read_only=True,
    )

    post_slug = serializers.CharField(
        source="post.slug",
        read_only=True,
    )

    class Meta:
        model = BlogBookmark

        fields = [
            "id",
            "post",
            "post_title",
            "post_slug",
            "created_at",
        ]

        read_only_fields = [
            "id",
            "post_title",
            "post_slug",
            "created_at",
        ]

    def validate_post(self, value):
        if value.status != "published":
            raise serializers.ValidationError(
                "Only published articles can be bookmarked."
            )

        return value


class HighlightSerializer(serializers.ModelSerializer):
    class Meta:
        model = Highlight
        fields = ["title", "link", "image"]