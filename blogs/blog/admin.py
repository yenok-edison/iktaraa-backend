from django.contrib import admin
from django.db.models import Count

from .models import (
    Author,
    Category,
    Tag,
    MediaAsset,
    BlogPost,
    PostTag,
    PostSection,
    PostHighlight,
    PostSpecification,
    AudioSnippet,
    RelatedPost,
    MusicEvent,
    SocialMediaLink,
    SiteContactSettings,
    BlogReader,
    ReaderOTP,
    BlogComment,
    BlogBookmark,
    BlogPostStats,
    Highlight,
)


class PostTagInline(admin.TabularInline):
    model = PostTag
    extra = 1
    autocomplete_fields = ["tag"]


class PostHighlightInline(admin.TabularInline):
    model = PostHighlight
    extra = 1


class PostSpecificationInline(admin.TabularInline):
    model = PostSpecification
    extra = 1


class PostSectionInline(admin.StackedInline):
    model = PostSection
    extra = 0
    show_change_link = True


class AudioSnippetInline(admin.StackedInline):
    model = AudioSnippet
    extra = 0
    max_num = 1
    autocomplete_fields = ["media"]


@admin.register(BlogPost)
class BlogPostAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "category",
        "author",
        "status",
        "published_at",
        "is_highlight",
        "is_trending",
    )

    list_filter = (
        "status",
        "category",
        "is_highlight",
        "is_trending",
        "published_at",
    )

    search_fields = (
        "title",
        "slug",
        "short_description",
        "author__name",
        "category__name",
        "tags__name",
    )

    prepopulated_fields = {
        "slug": ("title",),
    }

    autocomplete_fields = [
        "author",
        "category",
        "featured_image",
    ]

    readonly_fields = (
        "created_at",
        "updated_at",
    )

    list_select_related = (
        "author",
        "category",
        "featured_image",
    )

    list_per_page = 30

    save_on_top = True

    inlines = [
        PostTagInline,
        PostHighlightInline,
        PostSectionInline,
        AudioSnippetInline,
    ]

    fieldsets = (
        (
            "Article Information",
            {
                "fields": (
                    "title",
                    "slug",
                    "category",
                    "author",
                    "short_description",
                    "status",
                    "published_at",
                ),
            },
        ),
        (
            "Article Content",
            {
                "fields": (
                    "introduction",
                    "conclusion",
                ),
            },
        ),
        (
            "Featured Media",
            {
                "fields": (
                    "featured_image",
                    "image_alt",
                ),
            },
        ),
        (
            "Editorial Controls",
            {
                "fields": (
                    "is_highlight",
                    "highlight_badge",
                    "is_trending",
                    "trending_rank",
                    "read_time_minutes",
                ),
            },
        ),
        (
            "SEO",
            {
                "fields": (
                    "meta_title",
                    "meta_description",
                ),
            },
        ),
        (
            "Audit Information",
            {
                "fields": (
                    "created_at",
                    "updated_at",
                ),
                "classes": ("collapse",),
            },
        ),
    )


@admin.register(Author)
class AuthorAdmin(admin.ModelAdmin):
    list_display = ("name", "role", "is_active")
    search_fields = ("name", "role", "bio")
    prepopulated_fields = {"slug": ("name",)}
    list_filter = ("is_active",)


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "post_count", "is_active")
    search_fields = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}
    list_filter = ("is_active",)
    ordering = ("sort_order", "name")

    @admin.display(description="Published posts")
    def post_count(self, obj):
        return obj.post_count

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            post_count=Count(
                "posts",
                filter=__import__(
                    "django.db.models",
                    fromlist=["Q"],
                ).Q(posts__status="published"),
            )
        )


@admin.register(Tag)
class TagAdmin(admin.ModelAdmin):
    list_display = ("name", "slug")
    search_fields = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(MediaAsset)
class MediaAssetAdmin(admin.ModelAdmin):
    list_display = ("title", "media_type", "external_url")
    list_filter = ("media_type",)
    search_fields = ("title", "external_url", "alt_text")


@admin.register(MusicEvent)
class MusicEventAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "city",
        "starts_at",
        "price_amount",
        "status",
    )

    list_filter = ("status", "city", "genre")
    search_fields = ("title", "city", "location")
    date_hierarchy = "starts_at"
    list_select_related = ()


@admin.register(SocialMediaLink)
class SocialMediaLinkAdmin(admin.ModelAdmin):
    list_display = ("name", "handle", "url", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "handle")


@admin.register(SiteContactSettings)
class SiteContactSettingsAdmin(admin.ModelAdmin):
    list_display = ("headline", "email", "phone")
    
    

# ============================================================
# BLOG READER ADMIN
# ============================================================

@admin.register(BlogReader)
class BlogReaderAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "full_name",
        "email",
        "is_email_verified",
        "created_at",
        "last_login_at",
    )

    list_filter = (
        "is_email_verified",
        "created_at",
    )

    search_fields = (
        "full_name",
        "user__email",
    )

    readonly_fields = (
        "user",
        "created_at",
        "updated_at",
        "last_login_at",
    )

    ordering = ("-created_at",)

    list_per_page = 30

    def email(self, obj):
        return obj.user.email

    email.short_description = "Email Address"

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


# ============================================================
# READER OTP ADMIN
# ============================================================

@admin.register(ReaderOTP)
class ReaderOTPAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "reader_email",
        "attempts",
        "is_used",
        "expires_at",
        "created_at",
    )

    list_filter = (
        "is_used",
        "created_at",
    )

    search_fields = (
        "user__email",
    )

    readonly_fields = (
        "user",
        "code_hash",
        "attempts",
        "is_used",
        "expires_at",
        "created_at",
        "updated_at",
    )

    ordering = ("-created_at",)

    list_per_page = 30

    def reader_email(self, obj):
        return obj.user.email

    reader_email.short_description = "Reader Email"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser



from django.utils import timezone


# ============================================================
# BLOG COMMENT ADMIN
# ============================================================

@admin.register(BlogComment)
class BlogCommentAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "reader_name",
        "reader_email",
        "post",
        "status",
        "created_at",
        "moderated_at",
    )

    list_filter = (
        "status",
        "created_at",
    )

    search_fields = (
        "reader__full_name",
        "reader__user__email",
        "post__title",
        "content",
    )

    readonly_fields = (
        "reader",
        "post",
        "created_at",
        "updated_at",
        "moderated_by",
        "moderated_at",
    )

    autocomplete_fields = (
        "reader",
        "post",
    )

    ordering = ("-created_at",)

    list_per_page = 30

    actions = (
        "approve_comments",
        "reject_comments",
    )

    @admin.display(description="Reader")
    def reader_name(self, obj):
        return obj.reader.full_name

    @admin.display(description="Email")
    def reader_email(self, obj):
        return obj.reader.user.email

    @admin.action(description="Approve selected comments")
    def approve_comments(self, request, queryset):
        now = timezone.now()

        for comment in queryset:
            comment.status = "approved"
            comment.moderated_by = request.user
            comment.moderated_at = now

            comment.save(
                update_fields=[
                    "status",
                    "moderated_by",
                    "moderated_at",
                    "updated_at",
                ]
            )

    @admin.action(description="Reject selected comments")
    def reject_comments(self, request, queryset):
        now = timezone.now()

        for comment in queryset:
            comment.status = "rejected"
            comment.moderated_by = request.user
            comment.moderated_at = now

            comment.save(
                update_fields=[
                    "status",
                    "moderated_by",
                    "moderated_at",
                    "updated_at",
                ]
            )


# ============================================================
# BLOG BOOKMARK ADMIN
# ============================================================

@admin.register(BlogBookmark)
class BlogBookmarkAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "reader_name",
        "reader_email",
        "post",
        "created_at",
    )

    search_fields = (
        "reader__full_name",
        "reader__user__email",
        "post__title",
    )

    list_filter = (
        "created_at",
    )

    readonly_fields = (
        "reader",
        "post",
        "created_at",
        "updated_at",
    )

    ordering = ("-created_at",)

    list_per_page = 30

    @admin.display(description="Reader")
    def reader_name(self, obj):
        return obj.reader.full_name

    @admin.display(description="Email")
    def reader_email(self, obj):
        return obj.reader.user.email

    def has_add_permission(self, request):
        return False


@admin.register(BlogPostStats)
class BlogPostStatsAdmin(admin.ModelAdmin):
    list_display = ("post", "views", "likes")
    search_fields = ("post__title", "post__slug")
    list_filter = ("views", "likes")
    
    
@admin.register(Highlight)
class HighlightAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "link")
    search_fields = ("title",)