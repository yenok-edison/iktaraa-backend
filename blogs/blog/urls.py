
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    MusicEventViewSet,
    BlogPostViewSet,
    AuthorViewSet,
    CategoryViewSet,
    ReaderRegisterView,
    ReaderLoginOTPView,
    ReaderVerifyOTPView,
    ReaderMeView,
    ReaderLogoutView,
    BlogPostCommentsView,
    BlogBookmarkListCreateView,
    BlogBookmarkDeleteView,
    BlogPostViewCountView,
    BlogPostLikeView,
    ReaderPasswordResetRequestView,
    ReaderPasswordResetVerifyView,
    ReaderPasswordResetConfirmView,
    ReaderResendOTPView,
    HighlightListView,
)

router = DefaultRouter()

router.register("events", MusicEventViewSet, basename="music-event")
router.register("posts", BlogPostViewSet, basename="blog-post")
router.register("authors", AuthorViewSet, basename="author")
router.register("categories", CategoryViewSet, basename="category")

urlpatterns = [
    path("", include(router.urls)),

    # Blog Reader Authentication
    path(
        "readers/register/",
        ReaderRegisterView.as_view(),
        name="reader-register",
    ),
    path(
        "highlights/",
        HighlightListView.as_view(),
        name="highlight-list",
    ),
    path(
        "readers/resend-otp/",
        ReaderResendOTPView.as_view(),
        name="reader-resend-otp",
    ),
    path(
        "readers/login/",
        ReaderLoginOTPView.as_view(),
        name="reader-login",
    ),
    path(
        "readers/verify-otp/",
        ReaderVerifyOTPView.as_view(),
        name="reader-verify-otp",
    ),
    path(
        "readers/me/",
        ReaderMeView.as_view(),
        name="reader-me",
    ),
    path(
        "readers/logout/",
        ReaderLogoutView.as_view(),
        name="reader-logout",
    ),
    
        # Password Reset
    path(
        "readers/password-reset/request/",
        ReaderPasswordResetRequestView.as_view(),
        name="reader-password-reset-request",
    ),
    path(
        "readers/password-reset/verify/",
        ReaderPasswordResetVerifyView.as_view(),
        name="reader-password-reset-verify",
    ),
    path(
        "readers/password-reset/confirm/",
        ReaderPasswordResetConfirmView.as_view(),
        name="reader-password-reset-confirm",
    ),
    
    path(
        "posts/<slug:slug>/comments/",
        BlogPostCommentsView.as_view(),
        name="blog-post-comments",
    ),

    path(
        "bookmarks/",
        BlogBookmarkListCreateView.as_view(),
        name="blog-bookmarks",
    ),

    path(
        "bookmarks/<int:pk>/",
        BlogBookmarkDeleteView.as_view(),
        name="blog-bookmark-delete",
    ),
    
    path(
        "posts/<slug:slug>/view/",
        BlogPostViewCountView.as_view(),
        name="blog-post-view-count",
    ),
    
    path(
        "posts/<slug:slug>/likes/",
        BlogPostLikeView.as_view(),
        name="blog-post-likes",
    ),
]
