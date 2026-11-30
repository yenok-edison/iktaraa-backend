"""
Production-oriented Django models for the Iktaraa music blog and magazine.

Assumptions:
- Django 5.1+ (uses CheckConstraint(condition=...)).
- PostgreSQL recommended for production.
- Add this app to INSTALLED_APPS before creating migrations.
- Keep ORM queries out of module scope: perform them in views, services,
  admin methods, serializers, or management commands.
"""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Author(TimeStampedModel):
    name = models.CharField(max_length=150)
    slug = models.SlugField(max_length=180, unique=True)
    avatar = models.ForeignKey(
        "MediaAsset",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="author_avatars",
    )
    role = models.CharField(max_length=180, blank=True)
    bio = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "blog_authors"
        ordering = ["name", "id"]
        indexes = [
            models.Index(fields=["is_active", "name"], name="author_active_name_idx"),
        ]

    def __str__(self):
        return self.name


class Category(TimeStampedModel):
    name = models.CharField(max_length=100)
    slug = models.SlugField(max_length=120, unique=True)
    description = models.TextField(blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "blog_categories"
        ordering = ["sort_order", "name"]
        indexes = [
            models.Index(fields=["is_active", "sort_order"], name="cat_active_sort_idx"),
        ]

    def __str__(self):
        return self.name


class Tag(TimeStampedModel):
    name = models.CharField(max_length=80)
    slug = models.SlugField(max_length=100, unique=True)

    class Meta:
        db_table = "blog_tags"
        ordering = ["name"]
        indexes = [
            models.Index(fields=["name"], name="tag_name_idx"),
        ]

    def __str__(self):
        return self.name


class MediaAsset(TimeStampedModel):
    class MediaType(models.TextChoices):
        IMAGE = "image", "Image"
        AUDIO = "audio", "Audio"
        VIDEO = "video", "Video"
        FILE = "file", "File"

    title = models.CharField(max_length=200, blank=True)
    media_type = models.CharField(max_length=10, choices=MediaType.choices)
    file = models.FileField(upload_to="blog/media/%Y/%m/", blank=True)
    external_url = models.URLField(max_length=1000, blank=True)
    alt_text = models.CharField(max_length=250, blank=True)
    credit = models.CharField(max_length=250, blank=True)

    class Meta:
        db_table = "blog_media"
        indexes = [
            models.Index(fields=["media_type", "created_at"], name="media_type_created_idx"),
        ]

    def clean(self):
        super().clean()
        has_file = bool(self.file)
        has_url = bool(self.external_url)
        if has_file and has_url:
            raise ValidationError("Set either an uploaded file or an external URL, not both.")
        if not has_file and not has_url:
            raise ValidationError("Provide an uploaded file or an external URL.")

    def __str__(self):
        return self.title or self.external_url or (self.file.name if self.file else "Media asset")


class BlogPost(TimeStampedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        REVIEW = "review", "In Review"
        PUBLISHED = "published", "Published"
        ARCHIVED = "archived", "Archived"

    title = models.CharField(max_length=250)
    slug = models.SlugField(max_length=255, unique=True)
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="posts",
    )
    author = models.ForeignKey(
        Author,
        on_delete=models.PROTECT,
        related_name="posts",
    )
    short_description = models.CharField(max_length=350)
    introduction = models.TextField(blank=True)
    conclusion = models.TextField(blank=True)
    featured_image = models.ForeignKey(
        MediaAsset,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="featured_posts",
    )
    image_alt = models.CharField(max_length=250, blank=True)
    tags = models.ManyToManyField(
        Tag,
        through="PostTag",
        related_name="posts",
        blank=True,
    )
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.DRAFT,
    )
    published_at = models.DateTimeField(null=True, blank=True)
    read_time_minutes = models.PositiveSmallIntegerField(
        default=5,
        validators=[MinValueValidator(1)],
    )
    is_highlight = models.BooleanField(default=False)
    highlight_badge = models.CharField(max_length=100, blank=True)
    is_trending = models.BooleanField(default=False)
    trending_rank = models.PositiveSmallIntegerField(null=True, blank=True)
    meta_title = models.CharField(max_length=70, blank=True)
    meta_description = models.CharField(max_length=170, blank=True)

    class Meta:
        db_table = "blog_posts"
        ordering = ["-published_at", "-id"]
        indexes = [
            models.Index(
                fields=["status", "-published_at", "-id"],
                name="post_status_pub_idx",
            ),
            models.Index(
                fields=["category", "status", "-published_at"],
                name="post_cat_status_idx",
            ),
            models.Index(
                fields=["status", "is_highlight", "-published_at"],
                name="post_highlight_idx",
            ),
            models.Index(
                fields=["status", "is_trending", "trending_rank"],
                name="post_trending_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(trending_rank__isnull=True) | Q(trending_rank__gte=1),
                name="post_trend_rank_positive",
            ),
            models.CheckConstraint(
                condition=Q(read_time_minutes__gte=1),
                name="post_read_time_positive",
            ),
            models.CheckConstraint(
                condition=~Q(status="published") | Q(published_at__isnull=False),
                name="post_published_has_date",
            ),
        ]

    def clean(self):
        super().clean()
        if self.status == self.Status.PUBLISHED and self.published_at is None:
            # Keep editorial control: set publication time explicitly or use publish action.
            raise ValidationError(
                {"published_at": "Published posts must have a publication date/time."}
            )

    @property
    def is_publicly_visible(self):
        return (
            self.status == self.Status.PUBLISHED
            and self.published_at is not None
            and self.published_at <= timezone.now()
        )

    def __str__(self):
        return self.title


class PostSection(TimeStampedModel):
    post = models.ForeignKey(
        BlogPost,
        on_delete=models.CASCADE,
        related_name="sections",
    )
    heading = models.CharField(max_length=250)
    body = models.TextField()
    position = models.PositiveIntegerField(default=0)
    pro_tip = models.TextField(blank=True)

    class Meta:
        db_table = "blog_post_sections"
        ordering = ["position", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["post", "position"],
                name="post_section_position_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["post", "position"], name="section_post_pos_idx"),
        ]

    def __str__(self):
        return self.heading


class PostHighlight(models.Model):
    post = models.ForeignKey(
        BlogPost,
        on_delete=models.CASCADE,
        related_name="highlights",
    )
    text = models.CharField(max_length=500)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "blog_post_highlights"
        ordering = ["position", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["post", "position"],
                name="post_highlight_position_uniq",
            ),
        ]

    def __str__(self):
        return self.text[:80]


class PostQuote(models.Model):
    section = models.ForeignKey(
        PostSection,
        on_delete=models.CASCADE,
        related_name="quotes",
    )
    quote = models.TextField()
    quote_author = models.CharField(max_length=180, blank=True)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "blog_post_quotes"
        ordering = ["position", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["section", "position"],
                name="post_quote_position_uniq",
            ),
        ]

    def __str__(self):
        return self.quote[:80]


class PostSpecification(models.Model):
    section = models.ForeignKey(
        PostSection,
        on_delete=models.CASCADE,
        related_name="specifications",
    )
    label = models.CharField(max_length=120)
    value = models.CharField(max_length=500)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "blog_post_specs"
        ordering = ["position", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["section", "position"],
                name="post_spec_position_uniq",
            ),
        ]

    def __str__(self):
        return f"{self.label}: {self.value}"


class PostTag(models.Model):
    post = models.ForeignKey(BlogPost, on_delete=models.CASCADE)
    tag = models.ForeignKey(Tag, on_delete=models.CASCADE)

    class Meta:
        db_table = "blog_post_tags"
        constraints = [
            models.UniqueConstraint(
                fields=["post", "tag"],
                name="post_tag_unique",
            ),
        ]
        indexes = [
            models.Index(fields=["tag", "post"], name="tag_post_idx"),
        ]

    def __str__(self):
        return f"{self.post_id}:{self.tag_id}"


class RelatedPost(models.Model):
    post = models.ForeignKey(
        BlogPost,
        on_delete=models.CASCADE,
        related_name="related_post_links",
    )
    related_post = models.ForeignKey(
        BlogPost,
        on_delete=models.CASCADE,
        related_name="related_to_links",
    )
    position = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "blog_post_relations"
        ordering = ["position", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["post", "related_post"],
                name="related_post_pair_uniq",
            ),
            models.CheckConstraint(
                condition=~Q(post=F("related_post")),
                name="related_post_not_self",
            ),
        ]
        indexes = [
            models.Index(fields=["post", "position"], name="related_post_order_idx"),
        ]

    def __str__(self):
        return f"{self.post_id} -> {self.related_post_id}"


class AudioSnippet(TimeStampedModel):
    post = models.OneToOneField(
        BlogPost,
        on_delete=models.CASCADE,
        related_name="audio_snippet",
    )
    title = models.CharField(max_length=250)
    artist = models.CharField(max_length=180)
    duration_seconds = models.PositiveIntegerField(
        validators=[MinValueValidator(1)],
    )
    genre = models.CharField(max_length=100, blank=True)
    media = models.ForeignKey(
        MediaAsset,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audio_snippets",
    )

    class Meta:
        db_table = "blog_audio_snippets"
        constraints = [
            models.CheckConstraint(
                condition=Q(duration_seconds__gte=1),
                name="audio_duration_positive",
            ),
        ]

    def __str__(self):
        return self.title


class MusicEvent(TimeStampedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"
        CANCELLED = "cancelled", "Cancelled"

    title = models.CharField(max_length=250)
    slug = models.SlugField(max_length=255, unique=True)
    description = models.TextField(blank=True)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    timezone_name = models.CharField(max_length=64, default="Asia/Kolkata")
    location = models.CharField(max_length=250)
    city = models.CharField(max_length=100)
    genre = models.CharField(max_length=120, blank=True)
    badge = models.CharField(max_length=100, blank=True)
    price_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    currency = models.CharField(
        max_length=3,
        default="INR",
        validators=[
            RegexValidator(
                regex=r"^[A-Z]{3}$",
                message="Use a three-letter uppercase currency code, e.g. INR.",
            )
        ],
    )
    capacity = models.PositiveIntegerField(null=True, blank=True)
    spots_left = models.PositiveIntegerField(null=True, blank=True)
    registration_url = models.URLField(
        max_length=1000,
        blank=True,
        null=True,
        help_text="External registration page URL for this event."
    )
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.DRAFT,
    )

    class Meta:
        db_table = "music_events"
        ordering = ["starts_at", "id"]
        indexes = [
            models.Index(fields=["status", "starts_at"], name="event_status_date_idx"),
            models.Index(fields=["city", "starts_at"], name="event_city_date_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(ends_at__gt=F("starts_at")),
                name="event_end_after_start",
            ),
            models.CheckConstraint(
                condition=Q(price_amount__gte=0),
                name="event_price_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(capacity__isnull=True) | Q(spots_left__isnull=True) |
                          Q(spots_left__lte=F("capacity")),
                name="event_spots_within_capacity",
            ),
        ]

    def clean(self):
        super().clean()
        if self.ends_at and self.starts_at and self.ends_at <= self.starts_at:
            raise ValidationError({"ends_at": "End time must be after start time."})
        if (
            self.capacity is not None
            and self.spots_left is not None
            and self.spots_left > self.capacity
        ):
            raise ValidationError({"spots_left": "Spots left cannot exceed capacity."})

    def __str__(self):
        return self.title


class SocialMediaLink(TimeStampedModel):
    name = models.CharField(max_length=100)
    handle = models.CharField(max_length=180, blank=True)
    url = models.URLField(max_length=1000)
    followers_display = models.CharField(max_length=100, blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "social_media_links"
        ordering = ["sort_order", "id"]
        indexes = [
            models.Index(fields=["is_active", "sort_order"], name="social_active_sort_idx"),
        ]

    def __str__(self):
        return self.name


class SiteContactSettings(TimeStampedModel):
    # Unique constant ensures at most one settings row in the database.
    singleton_key = models.PositiveSmallIntegerField(default=1, unique=True, editable=False)
    headline = models.CharField(max_length=250)
    subtext = models.TextField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    editorial_email = models.EmailField(blank=True)
    store_hours = models.CharField(max_length=250, blank=True)
    location = models.CharField(max_length=300, blank=True)

    class Meta:
        db_table = "site_contact_settings"
        verbose_name = "Site Contact Settings"
        verbose_name_plural = "Site Contact Settings"
        constraints = [
            models.CheckConstraint(
                condition=Q(singleton_key=1),
                name="site_contact_singleton_only",
            ),
        ]

    def save(self, *args, **kwargs):
        self.singleton_key = 1
        super().save(*args, **kwargs)

    def __str__(self):
        return "Site Contact Settings"


class BlogPostStats(models.Model):
    # Keep counters separate from BlogPost to avoid updating a wide content row.
    # High-traffic view tracking should be aggregated asynchronously rather than
    # writing to this row on every single page request.
    post = models.OneToOneField(
        BlogPost,
        on_delete=models.CASCADE,
        related_name="stats",
    )
    views = models.PositiveBigIntegerField(default=0)
    likes = models.PositiveBigIntegerField(default=0)

    class Meta:
        db_table = "blog_post_stats"
        constraints = [
            models.CheckConstraint(condition=Q(views__gte=0), name="post_views_nonnegative"),
            models.CheckConstraint(condition=Q(likes__gte=0), name="post_likes_nonnegative"),
        ]

    def __str__(self):
        return f"Stats for post {self.post_id}"
    
    

class IktaraaProfile(TimeStampedModel):
    """
    Common profile shared by Iktaraa Blog and Events.
    Authentication is handled by Django's built-in User model.
    """

    PLATFORM_CHOICES = [
        ("blog", "Blog"),
        ("events", "Events"),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="iktaraa_profile",
    )

    full_name = models.CharField(max_length=150)

    mobile_number = models.CharField(
        max_length=20,
        blank=True,
    )

    is_email_verified = models.BooleanField(default=False)

    last_login_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    last_login_platform = models.CharField(
        max_length=20,
        choices=PLATFORM_CHOICES,
        blank=True,
    )

    class Meta:
        db_table = "iktaraa_profiles"
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["is_email_verified", "created_at"],
                name="iktaraa_verified_created_idx",
            ),
        ]

    def __str__(self):
        return self.full_name or self.user.email



class BlogReader(TimeStampedModel):
    """
    Reader profile for the Iktaraa Blog.
    Authentication is handled by Django's built-in User model.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="blog_reader",
    )

    full_name = models.CharField(max_length=150)

    is_email_verified = models.BooleanField(default=False)

    last_login_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "blog_readers"
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["is_email_verified", "created_at"],
                name="reader_verified_created_idx",
            ),
        ]

    def __str__(self):
        return self.full_name or self.user.email


class ReaderOTP(TimeStampedModel):
    """
    Temporary email OTP records.
    Store only the hashed OTP, never the original code.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="blog_reader_otps",
    )

    code_hash = models.CharField(max_length=128)
    
    
    purpose = models.CharField(
        max_length=30,
        choices=[
            ("email_verification", "Email Verification"),
            ("password_reset", "Password Reset"),
        ],
        default="email_verification",
    )


    expires_at = models.DateTimeField()

    attempts = models.PositiveSmallIntegerField(default=0)

    is_used = models.BooleanField(default=False)

    class Meta:
        db_table = "blog_reader_otps"
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["user", "is_used", "expires_at"],
                name="reader_otp_lookup_idx",
            ),
        ]

    def __str__(self):
        return f"OTP for {self.user.email}"



# ============================================================
# BLOG COMMENTS
# ============================================================

class BlogComment(TimeStampedModel):

    STATUS_CHOICES = [
        ("pending", "Pending Review"),
        ("approved", "Approved"),
        ("rejected", "Rejected"),
    ]

    reader = models.ForeignKey(
        BlogReader,
        on_delete=models.CASCADE,
        related_name="comments",
    )

    post = models.ForeignKey(
        BlogPost,
        on_delete=models.CASCADE,
        related_name="comments",
    )

    content = models.TextField(max_length=3000)

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="pending",
    )

    moderated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="moderated_blog_comments",
    )

    moderated_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    class Meta:
        db_table = "blog_comments"
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["post", "status", "created_at"],
                name="blog_comment_post_status_idx",
            ),
            models.Index(
                fields=["reader", "created_at"],
                name="blog_comment_reader_idx",
            ),
        ]

    def __str__(self):
        return f"Comment by {self.reader.full_name} on {self.post.title}"


# ============================================================
# BLOG BOOKMARKS
# ============================================================

class BlogBookmark(TimeStampedModel):

    reader = models.ForeignKey(
        BlogReader,
        on_delete=models.CASCADE,
        related_name="bookmarks",
    )

    post = models.ForeignKey(
        BlogPost,
        on_delete=models.CASCADE,
        related_name="bookmarks",
    )

    class Meta:
        db_table = "blog_bookmarks"
        ordering = ["-created_at"]

        constraints = [
            models.UniqueConstraint(
                fields=["reader", "post"],
                name="unique_reader_post_bookmark",
            ),
        ]

        indexes = [
            models.Index(
                fields=["reader", "created_at"],
                name="blog_bookmark_reader_idx",
            ),
        ]

    def __str__(self):
        return f"{self.reader.full_name} - {self.post.title}"


class BlogPostLike(models.Model):
    reader = models.ForeignKey(
        "BlogReader",
        on_delete=models.CASCADE,
        related_name="post_likes",
    )
    post = models.ForeignKey(
        BlogPost,
        on_delete=models.CASCADE,
        related_name="reader_likes",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "blog_post_likes"
        constraints = [
            models.UniqueConstraint(
                fields=["reader", "post"],
                name="unique_reader_post_like",
            )
        ]
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.reader} liked {self.post}"
    
    
class Highlight(models.Model):
    
    title = models.CharField(max_length=255)

    link = models.URLField(max_length=1000)

    image = models.ImageField(
        upload_to="highlights/"
    )

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return self.title