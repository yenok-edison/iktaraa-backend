from django.db import transaction
from django.db.models import Q
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, viewsets, status, serializers
from rest_framework.pagination import PageNumberPagination
from django.core.exceptions import ValidationError as DjangoValidationError

from rest_framework.permissions import BasePermission
from rest_framework.generics import ListCreateAPIView, ListAPIView
from rest_framework.exceptions import PermissionDenied

from .models import BlogComment, BlogBookmark, BlogPostLike, IktaraaProfile, Highlight
from .serializers import (
    BlogCommentSerializer,
    BlogBookmarkSerializer,
    HighlightSerializer,
)

from django.db.models import F
from django.shortcuts import get_object_or_404


import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model, authenticate
from django.contrib.auth.hashers import make_password, check_password
from django.core.mail import send_mail

from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.authentication import TokenAuthentication
from rest_framework.authtoken.models import Token

from .models import BlogReader, ReaderOTP
from .serializers import (
    ReaderRegistrationSerializer,
    ReaderOTPVerificationSerializer,
    BlogReaderSerializer,
    IktaraaProfileSerializer,
    ReaderLoginSerializer,
    ReaderPasswordResetRequestSerializer,
    ReaderPasswordResetVerifySerializer,
    ReaderPasswordResetConfirmSerializer,
)


from .filters import MusicEventFilter
from .serializers import MusicEventSerializer

from django.utils import timezone

from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from .filters import BlogPostFilter
from .models import BlogPost, Author, Category, MusicEvent, BlogPostStats
from .pagination import BlogPostPagination
from .permissions import BlogPostPermission
from .serializers import BlogPostSerializer

from django.db.models import (
    Prefetch,
    OuterRef,
    Subquery,
    Count,
    IntegerField,
    Value,
)
from django.db.models.functions import Coalesce

from .author_serializers import AuthorSerializer
from .author_filters import AuthorFilter

from django.db.models.deletion import ProtectedError
from rest_framework.filters import SearchFilter, OrderingFilter
from rest_framework.permissions import AllowAny, IsAdminUser

from .category_serializers import CategorySerializer


class MusicEventPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100


class MusicEventViewSet(viewsets.ModelViewSet):
    serializer_class = MusicEventSerializer
    pagination_class = MusicEventPagination

    # Public read and write access is shown for local development only.
    # Restrict write operations before deploying to production.
    def get_permissions(self):
        if self.action in ["list", "retrieve"]:
            return [AllowAny()]

        return [IsAdminUser()]
    # permission_classes = [AllowAny]

    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]

    filterset_class = MusicEventFilter

    search_fields = [
        "title",
        "description",
        "location",
        "city",
        "genre",
    ]

    ordering_fields = [
        "starts_at",
        "ends_at",
        "price_amount",
        "created_at",
        "title",
    ]

    ordering = ["starts_at", "id"]

    def get_queryset(self):
        queryset = MusicEvent.objects.all()

        # Restrict selected fields only if the API contract permits it.
        # all() already avoids loading related objects unnecessarily.
        if self.action == "list":
            queryset = queryset.only(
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
            )

        return queryset

    @transaction.atomic
    def perform_create(self, serializer):
        serializer.save()

    @transaction.atomic
    def perform_update(self, serializer):
        serializer.save()
        


class BlogPostViewSet(viewsets.ModelViewSet):
    serializer_class = BlogPostSerializer
    permission_classes = [BlogPostPermission]
    pagination_class = BlogPostPagination

    lookup_field = "slug"
    lookup_value_regex = r"[-a-zA-Z0-9_]+"

    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]

    filterset_class = BlogPostFilter

    search_fields = [
        "title",
        "short_description",
        "introduction",
        "conclusion",
        "meta_title",
        "meta_description",
    ]

    ordering_fields = [
        "title",
        "published_at",
        "created_at",
        "updated_at",
        "read_time_minutes",
        "is_highlight",
        "is_trending",
        "trending_rank",
    ]

    ordering = ["-published_at", "-id"]

    def get_queryset(self):
        approved_comments = (
        BlogComment.objects
        .filter(
            post=OuterRef("pk"),
            status="approved",
        )
        .order_by()
        .values("post")
        .annotate(total=Count("id"))
        .values("total")[:1]
    )

        queryset = BlogPost.objects.annotate(
            approved_comments_count=Coalesce(
                Subquery(
                    approved_comments,
                    output_field=IntegerField(),
                ),
                Value(0),
                output_field=IntegerField(),
            )
        ).select_related(
            "category",
            "author",
            "featured_image",
            "audio_snippet",
            "audio_snippet__media",
            "stats",
        ).prefetch_related(
            "tags",
            "sections",
            "sections__quotes",
            "sections__specifications",
            "highlights",
            "related_post_links__related_post__category",
            "related_post_links__related_post__author",
            "related_post_links__related_post__featured_image",
        )

        user = self.request.user

        if user.is_authenticated and user.is_staff:
            return queryset

        return queryset.filter(
            status=BlogPost.Status.PUBLISHED,
            published_at__isnull=False,
            published_at__lte=timezone.now(),
        )

    @transaction.atomic
    def perform_create(self, serializer):
        serializer.save()

    @transaction.atomic
    def perform_update(self, serializer):
        serializer.save()

    @action(
        detail=True,
        methods=["post"],
        permission_classes=[IsAdminUser],
    )
    @transaction.atomic
    def publish(self, request, slug=None):
        post = self.get_object()

        # Explicit editorial action publishes immediately.
        post.status = BlogPost.Status.PUBLISHED
        if post.published_at is None:
            post.published_at = timezone.now()

        # try:
        #     post.full_clean()
        # except Exception as exc:
        #     from django.core.exceptions import ValidationError as DjangoValidationError

        #     if isinstance(exc, DjangoValidationError):
        #         detail = getattr(exc, "message_dict", None) or exc.messages
        #         raise ValidationError(detail) from exc
        #     raise
        try:
            post.full_clean()
        except DjangoValidationError as exc:
            raise ValidationError(
                getattr(exc, "message_dict", None) or exc.messages
            ) from exc

        post.save(update_fields=["status", "published_at", "updated_at"])

        return Response(
            self.get_serializer(post).data,
            status=status.HTTP_200_OK,
        )


class AuthorViewSet(viewsets.ModelViewSet):
    serializer_class = AuthorSerializer
    pagination_class = BlogPostPagination

    # Public read access; authenticated staff can create, update or delete.
    def get_permissions(self):
        if self.action in ["list", "retrieve"]:
            from rest_framework.permissions import AllowAny
            return [AllowAny()]
        return [IsAdminUser()]

    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]

    filterset_class = AuthorFilter
    search_fields = ["name", "role", "bio"]
    ordering_fields = ["name", "created_at", "updated_at"]
    ordering = ["name", "id"]

    def get_queryset(self):
        queryset = Author.objects.select_related("avatar")

        # Public users see active authors only.
        if not (
            self.request.user.is_authenticated
            and self.request.user.is_staff
        ):
            queryset = queryset.filter(is_active=True)

        return queryset


class CategoryViewSet(viewsets.ModelViewSet):
    serializer_class = CategorySerializer
    lookup_field = "pk"

    filter_backends = [SearchFilter, OrderingFilter]
    search_fields = ["name", "description", "slug"]
    ordering_fields = ["name", "sort_order", "created_at", "updated_at"]
    ordering = ["sort_order", "name"]

    def get_permissions(self):
        if self.action in ["list", "retrieve"]:
            return [AllowAny()]
        return [IsAdminUser()]

    def get_queryset(self):
        queryset = Category.objects.all()

        # Public users can only see active categories.
        if not (
            self.request.user.is_authenticated
            and self.request.user.is_staff
        ):
            queryset = queryset.filter(is_active=True)

        return queryset

    def destroy(self, request, *args, **kwargs):
        category = self.get_object()

        try:
            self.perform_destroy(category)
        except ProtectedError:
            return Response(
                {
                    "detail": (
                        "This category is linked to existing blog posts. "
                        "Deactivate it instead of deleting it."
                    )
                },
                status=status.HTTP_409_CONFLICT,
            )

        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"], permission_classes=[IsAdminUser])
    def deactivate(self, request, pk=None):
        category = self.get_object()
        category.is_active = False
        category.save(update_fields=["is_active", "updated_at"])

        return Response(
            {
                "detail": "Category deactivated successfully.",
                "id": category.id,
                "is_active": category.is_active,
            },
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=["post"], permission_classes=[IsAdminUser])
    def activate(self, request, pk=None):
        category = self.get_object()
        category.is_active = True
        category.save(update_fields=["is_active", "updated_at"])

        return Response(
            {
                "detail": "Category activated successfully.",
                "id": category.id,
                "is_active": category.is_active,
            },
            status=status.HTTP_200_OK,
        )
        
        

# ============================================================
# BLOG READER AUTHENTICATION APIs
# ============================================================

User = get_user_model()

OTP_EXPIRY_MINUTES = 5
OTP_RESEND_SECONDS = 60
OTP_MAX_ATTEMPTS = 5


def send_reader_otp(reader, purpose="email_verification"):
    """
    Generate and email a six-digit OTP.
    Supports email verification and password reset.
    The OTP is stored as a hash, never as plain text.
    """

    if purpose not in ("email_verification", "password_reset"):
        raise ValueError("Invalid OTP purpose.")

    user = reader.user

    latest_otp = ReaderOTP.objects.filter(
        user=user,
        purpose=purpose,
    ).order_by("-created_at").first()

    if latest_otp:
        elapsed = (
            timezone.now() - latest_otp.created_at
        ).total_seconds()

        if elapsed < OTP_RESEND_SECONDS:
            remaining = max(
                1,
                OTP_RESEND_SECONDS - int(elapsed),
            )

            return Response(
                {
                    "detail": "Please wait before requesting another OTP.",
                    "retry_after_seconds": remaining,
                },
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

    otp_code = f"{secrets.randbelow(1000000):06d}"

    # Invalidate previous unused OTPs for this purpose only.
    ReaderOTP.objects.filter(
        user=user,
        purpose=purpose,
        is_used=False,
    ).update(is_used=True)

    otp_record = ReaderOTP.objects.create(
        user=user,
        purpose=purpose,
        code_hash=make_password(otp_code),
        expires_at=timezone.now() + timedelta(
            minutes=OTP_EXPIRY_MINUTES
        ),
    )

    if purpose == "password_reset":
        subject = "Your Iktaraa Password Reset Code"
        purpose_text = "password reset"
    else:
        subject = "Your Iktaraa Verification Code"
        purpose_text = "email verification"

    message = (
        f"Hello {reader.full_name},\n\n"
        f"Your Iktaraa {purpose_text} code is: {otp_code}\n\n"
        f"This code expires in {OTP_EXPIRY_MINUTES} minutes.\n"
        "Please do not share this code with anyone.\n\n"
        "Regards,\n"
        "Iktaraa Team"
    )

    try:
        send_mail(
            subject,
            message,
            settings.DEFAULT_FROM_EMAIL,
            [user.email],
            fail_silently=False,
        )

    except Exception:
        otp_record.delete()

        return Response(
            {
                "detail": (
                    "Unable to send the email. "
                    "Please try again later."
                )
            },
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    return Response(
        {
            "detail": "OTP sent successfully.",
            "email": user.email,
            "expires_in_minutes": OTP_EXPIRY_MINUTES,
            "resend_after_seconds": OTP_RESEND_SECONDS,
        },
        status=status.HTTP_200_OK,
    )

class ReaderRegisterView(APIView):
    """
    Register a new reader and send an email OTP.
    """

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):

        serializer = ReaderRegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        reader = serializer.save()

        return send_reader_otp(reader)



class ReaderResendOTPView(APIView):
    """
    Resend email-verification OTP for an existing unverified account.
    Does not create users or change passwords.
    """

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        email = request.data.get("email", "").strip().lower()

        if not email:
            return Response(
                {"detail": "Email address is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        users = User.objects.filter(email__iexact=email)

        if users.count() != 1:
            return Response({
                "detail": (
                    "If an eligible unverified account exists, "
                    "a verification code will be sent."
                )
            })

        user = users.first()

        if user.is_staff or user.is_superuser:
            return Response({
                "detail": (
                    "If an eligible unverified account exists, "
                    "a verification code will be sent."
                )
            })

        profile = IktaraaProfile.objects.filter(
            user=user
        ).first()

        if not profile or profile.is_email_verified:
            return Response({
                "detail": (
                    "If an eligible unverified account exists, "
                    "a verification code will be sent."
                )
            })

        return send_reader_otp(
            profile,
            purpose="email_verification",
        )



class ReaderLoginOTPView(APIView):
    """
    Authenticate a shared Iktaraa account using email and password.
    Supports both Blog and Events.
    """

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        serializer = ReaderLoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        email = serializer.validated_data["email"]
        password = serializer.validated_data["password"]
        platform = serializer.validated_data["platform"]

        User = get_user_model()

        # Find the account using its email address.
        users = User.objects.filter(email__iexact=email)

        # Avoid ambiguous accounts and account enumeration.
        if users.count() != 1:
            return Response(
                {"detail": "Invalid email or password."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user = users.first()

        # Authenticate using Django's configured username field.
        authenticated_user = authenticate(
            request,
            **{
                User.USERNAME_FIELD: user.get_username(),
                "password": password,
            },
        )

        if not authenticated_user:
            return Response(
                {"detail": "Invalid email or password."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if authenticated_user.is_staff or authenticated_user.is_superuser:
            return Response(
                {"detail": "Invalid email or password."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            profile = IktaraaProfile.objects.get(
                user=authenticated_user,
                is_email_verified=True,
            )
        except IktaraaProfile.DoesNotExist:
            return Response(
                {
                    "detail": (
                        "Please verify your email address "
                        "before signing in."
                    )
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        # Record the successful login in the shared profile.
        now = timezone.now()

        profile.last_login_at = now
        profile.last_login_platform = platform

        profile.save(
            update_fields=[
                "last_login_at",
                "last_login_platform",
                "updated_at",
            ]
        )

        # Keep the existing BlogReader login timestamp synchronized
        # when a blog reader record already exists.
        BlogReader.objects.filter(
            user=authenticated_user,
        ).update(
            last_login_at=now,
        )

        # Create or reuse the shared authentication token.
        token, _ = Token.objects.get_or_create(
            user=authenticated_user,
        )

        return Response(
            {
                "detail": "Login successful.",
                "token": token.key,
                "reader": IktaraaProfileSerializer(profile).data,
            },
            status=status.HTTP_200_OK,
        )




class ReaderVerifyOTPView(APIView):
    """
    Verify an email OTP and create a shared authentication token.
    """

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):

        serializer = ReaderOTPVerificationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        email = serializer.validated_data["email"]
        otp_code = serializer.validated_data["otp"]
        platform = serializer.validated_data["platform"]

        with transaction.atomic():

            user = User.objects.select_for_update().filter(
                email__iexact=email
            ).first()

            if not user:
                return Response(
                    {"detail": "Invalid email or verification code."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            reader = BlogReader.objects.select_for_update().filter(
                user=user
            ).first()

            if not reader:
                return Response(
                    {"detail": "Reader account not found."},
                    status=status.HTTP_404_NOT_FOUND,
                )

            profile = IktaraaProfile.objects.select_for_update().filter(
                user=user
            ).first()

            if not profile:
                return Response(
                    {"detail": "Shared account profile not found."},
                    status=status.HTTP_404_NOT_FOUND,
                )

            otp_record = ReaderOTP.objects.select_for_update().filter(
                user=user,
                purpose="email_verification",
                is_used=False,
            ).order_by("-created_at").first()

            if not otp_record:
                return Response(
                    {
                        "detail": (
                            "No active OTP found. Please request a new one."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if otp_record.expires_at <= timezone.now():
                otp_record.is_used = True
                otp_record.save(
                    update_fields=["is_used", "updated_at"]
                )

                return Response(
                    {
                        "detail": (
                            "OTP has expired. Please request a new one."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if otp_record.attempts >= OTP_MAX_ATTEMPTS:
                otp_record.is_used = True
                otp_record.save(
                    update_fields=["is_used", "updated_at"]
                )

                return Response(
                    {
                        "detail": (
                            "Maximum OTP attempts reached. "
                            "Request a new OTP."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if not check_password(otp_code, otp_record.code_hash):

                otp_record.attempts += 1

                if otp_record.attempts >= OTP_MAX_ATTEMPTS:
                    otp_record.is_used = True

                otp_record.save(
                    update_fields=[
                        "attempts",
                        "is_used",
                        "updated_at",
                    ]
                )

                remaining = max(
                    0,
                    OTP_MAX_ATTEMPTS - otp_record.attempts,
                )

                return Response(
                    {
                        "detail": "Incorrect verification code.",
                        "attempts_remaining": remaining,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # OTP verified successfully.
            now = timezone.now()

            otp_record.is_used = True
            otp_record.save(
                update_fields=["is_used", "updated_at"]
            )

            # Update the shared account profile.
            profile.is_email_verified = True
            profile.last_login_at = now
            profile.last_login_platform = platform

            profile.save(
                update_fields=[
                    "is_email_verified",
                    "last_login_at",
                    "last_login_platform",
                    "updated_at",
                ]
            )

            # Keep the legacy blog reader record synchronized.
            reader.is_email_verified = True
            reader.last_login_at = now

            reader.save(
                update_fields=[
                    "is_email_verified",
                    "last_login_at",
                    "updated_at",
                ]
            )

        token, created = Token.objects.get_or_create(user=user)

        return Response(
            {
                "detail": (
                    "Email verified successfully. "
                    "You are now logged in."
                ),
                "token": token.key,
                "reader": IktaraaProfileSerializer(profile).data,
            },
            status=status.HTTP_200_OK,
        )



class ReaderPasswordResetRequestView(APIView):
    """
    Request a password-reset OTP.
    Does not reveal whether an email address has an account.
    """

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        serializer = ReaderPasswordResetRequestSerializer(
            data=request.data
        )
        serializer.is_valid(raise_exception=True)

        email = serializer.validated_data["email"]

        users = User.objects.filter(email__iexact=email)

        # Only proceed when exactly one eligible account exists.
        if users.count() == 1:
            user = users.first()

            if not user.is_staff and not user.is_superuser:
                profile = IktaraaProfile.objects.filter(
                    user=user,
                    is_email_verified=True,
                ).first()

                if profile:
                    send_reader_otp(
                        profile,
                        purpose="password_reset",
                    )

        # Always return the same response to prevent email enumeration.
        return Response(
            {
                "detail": (
                    "If an eligible account exists for this email, "
                    "a password-reset code will be sent."
                )
            },
            status=status.HTTP_200_OK,
        )



class ReaderPasswordResetVerifyView(APIView):
    """
    Verify a password-reset OTP without changing the password.
    The OTP remains active until the password is successfully reset.
    """

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        serializer = ReaderPasswordResetVerifySerializer(
            data=request.data
        )
        serializer.is_valid(raise_exception=True)

        email = serializer.validated_data["email"]
        otp_code = serializer.validated_data["otp"]

        with transaction.atomic():
            user = User.objects.select_for_update().filter(
                email__iexact=email
            ).first()

            if not user or user.is_staff or user.is_superuser:
                return Response(
                    {"detail": "Invalid email or verification code."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            profile = IktaraaProfile.objects.select_for_update().filter(
                user=user,
                is_email_verified=True,
            ).first()

            if not profile:
                return Response(
                    {"detail": "Invalid email or verification code."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            otp_record = ReaderOTP.objects.select_for_update().filter(
                user=user,
                purpose="password_reset",
                is_used=False,
            ).order_by("-created_at").first()

            if not otp_record:
                return Response(
                    {"detail": "Invalid email or verification code."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if otp_record.expires_at <= timezone.now():
                otp_record.is_used = True
                otp_record.save(
                    update_fields=["is_used", "updated_at"]
                )

                return Response(
                    {"detail": "OTP has expired. Request a new one."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if otp_record.attempts >= OTP_MAX_ATTEMPTS:
                otp_record.is_used = True
                otp_record.save(
                    update_fields=["is_used", "updated_at"]
                )

                return Response(
                    {"detail": "Maximum OTP attempts reached. Request a new OTP."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if not check_password(otp_code, otp_record.code_hash):
                otp_record.attempts += 1

                if otp_record.attempts >= OTP_MAX_ATTEMPTS:
                    otp_record.is_used = True

                otp_record.save(
                    update_fields=[
                        "attempts",
                        "is_used",
                        "updated_at",
                    ]
                )

                return Response(
                    {
                        "detail": "Incorrect verification code.",
                        "attempts_remaining": max(
                            0,
                            OTP_MAX_ATTEMPTS - otp_record.attempts,
                        ),
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

        return Response(
            {"detail": "OTP verified successfully. You may set a new password."},
            status=status.HTTP_200_OK,
        )



class ReaderPasswordResetConfirmView(APIView):
    """
    Confirm password reset using a valid password-reset OTP.
    """

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        serializer = ReaderPasswordResetConfirmSerializer(
            data=request.data
        )
        serializer.is_valid(raise_exception=True)

        email = serializer.validated_data["email"]
        otp_code = serializer.validated_data["otp"]
        new_password = serializer.validated_data["password"]

        with transaction.atomic():
            user = User.objects.select_for_update().filter(
                email__iexact=email
            ).first()

            if not user or user.is_staff or user.is_superuser:
                return Response(
                    {"detail": "Invalid email or verification code."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            profile = IktaraaProfile.objects.select_for_update().filter(
                user=user,
                is_email_verified=True,
            ).first()

            if not profile:
                return Response(
                    {"detail": "Invalid email or verification code."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            otp_record = ReaderOTP.objects.select_for_update().filter(
                user=user,
                purpose="password_reset",
                is_used=False,
            ).order_by("-created_at").first()

            if not otp_record:
                return Response(
                    {"detail": "Invalid email or verification code."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if otp_record.expires_at <= timezone.now():
                otp_record.is_used = True
                otp_record.save(
                    update_fields=["is_used", "updated_at"]
                )

                return Response(
                    {"detail": "OTP has expired. Request a new one."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if otp_record.attempts >= OTP_MAX_ATTEMPTS:
                otp_record.is_used = True
                otp_record.save(
                    update_fields=["is_used", "updated_at"]
                )

                return Response(
                    {"detail": "Maximum OTP attempts reached. Request a new OTP."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if not check_password(otp_code, otp_record.code_hash):
                otp_record.attempts += 1

                if otp_record.attempts >= OTP_MAX_ATTEMPTS:
                    otp_record.is_used = True

                otp_record.save(
                    update_fields=[
                        "attempts",
                        "is_used",
                        "updated_at",
                    ]
                )

                return Response(
                    {
                        "detail": "Incorrect verification code.",
                        "attempts_remaining": max(
                            0,
                            OTP_MAX_ATTEMPTS - otp_record.attempts,
                        ),
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # OTP is valid. Change the password.
            user.set_password(new_password)
            user.save(update_fields=["password"])

            # Consume the OTP.
            otp_record.is_used = True
            otp_record.save(
                update_fields=["is_used", "updated_at"]
            )

            # Invalidate all existing shared authentication tokens.
            Token.objects.filter(user=user).delete()

        return Response(
            {
                "detail": (
                    "Password reset successfully. "
                    "Please sign in using your new password."
                )
            },
            status=status.HTTP_200_OK,
        )



class ReaderMeView(APIView):
    """
    Return the authenticated user's shared Iktaraa profile.
    """

    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):

        try:
            profile = IktaraaProfile.objects.select_related(
                "user"
            ).get(
                user=request.user,
                is_email_verified=True,
            )

        except IktaraaProfile.DoesNotExist:
            return Response(
                {"detail": "Verified Iktaraa profile not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        return Response(
            IktaraaProfileSerializer(profile).data,
            status=status.HTTP_200_OK,
        )



class ReaderLogoutView(APIView):
    """
    Delete the current reader's authentication token.
    """

    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        Token.objects.filter(user=request.user).delete()

        return Response(
            {"detail": "Logged out successfully."},
            status=status.HTTP_200_OK,
        )



# ============================================================
# VERIFIED BLOG READER PERMISSION
# ============================================================

def get_or_create_blog_reader(user):
    """
    Get the blog-specific reader record for a verified
    shared Iktaraa account. Create it if it does not exist.
    """

    profile = IktaraaProfile.objects.get(
        user=user,
        is_email_verified=True,
    )

    reader, created = BlogReader.objects.get_or_create(
        user=user,
        defaults={
            "full_name": profile.full_name,
            "is_email_verified": True,
            "last_login_at": profile.last_login_at,
        },
    )

    # Keep the legacy blog reader synchronized.
    update_fields = []

    if reader.full_name != profile.full_name:
        reader.full_name = profile.full_name
        update_fields.append("full_name")

    if not reader.is_email_verified:
        reader.is_email_verified = True
        update_fields.append("is_email_verified")

    if update_fields:
        update_fields.append("updated_at")
        reader.save(update_fields=update_fields)

    return reader



class IsVerifiedBlogReader(BasePermission):
    """
    Only authenticated users with a verified shared
    Iktaraa profile can use protected blog features.
    """

    message = "A verified Iktaraa account is required."

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False

        return IktaraaProfile.objects.filter(
            user=request.user,
            is_email_verified=True,
        ).exists()



# ============================================================
# BLOG COMMENTS API
# ============================================================

class BlogPostCommentsView(APIView):
    """
    GET: Display approved comments for a published article.
    POST: Submit a comment for admin approval.
    """

    authentication_classes = [TokenAuthentication]

    def get_permissions(self):
        if self.request.method == "GET":
            return [AllowAny()]

        return [IsAuthenticated(), IsVerifiedBlogReader()]

    def get_published_post(self, slug):
        return BlogPost.objects.filter(
            slug=slug,
            status=BlogPost.Status.PUBLISHED,
            published_at__isnull=False,
            published_at__lte=timezone.now(),
        ).first()

    def get(self, request, slug):
        post = self.get_published_post(slug)

        if not post:
            return Response(
                {"detail": "Article not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        comments = BlogComment.objects.filter(
            post=post,
            status="approved",
        ).select_related(
            "reader",
        ).order_by("-created_at")

        serializer = BlogCommentSerializer(
            comments,
            many=True,
        )

        return Response(
            {
                "count": comments.count(),
                "results": serializer.data,
            },
            status=status.HTTP_200_OK,
        )

    
    def post(self, request, slug):
        post = self.get_published_post(slug)

        if not post:
            return Response(
                {"detail": "Article not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        reader = get_or_create_blog_reader(request.user)

        serializer = BlogCommentSerializer(
            data={
                "post": post.id,
                "content": request.data.get("content", ""),
            }
        )

        serializer.is_valid(raise_exception=True)

        comment = serializer.save(
            reader=reader,
            post=post,
        )

        return Response(
            {
                "detail": (
                    "Your comment has been submitted "
                    "and is awaiting admin approval."
                ),
                "comment": BlogCommentSerializer(comment).data,
            },
            status=status.HTTP_201_CREATED,
        )



# ============================================================
# BLOG BOOKMARKS API
# ============================================================

class BlogBookmarkListCreateView(APIView):
    """
    GET: List the authenticated reader's bookmarks.
    POST: Add an article to the reader's bookmarks.
    """

    authentication_classes = [TokenAuthentication]
    permission_classes = [
        IsAuthenticated,
        IsVerifiedBlogReader,
    ]

    def get_reader(self, request):
        return get_or_create_blog_reader(request.user)

    def get(self, request):
        reader = self.get_reader(request)

        bookmarks = BlogBookmark.objects.filter(
            reader=reader,
            post__status=BlogPost.Status.PUBLISHED,
            post__published_at__isnull=False,
            post__published_at__lte=timezone.now(),
        ).select_related(
            "post",
        )

        serializer = BlogBookmarkSerializer(
            bookmarks,
            many=True,
        )

        return Response(
            {
                "count": bookmarks.count(),
                "results": serializer.data,
            },
            status=status.HTTP_200_OK,
        )

    def post(self, request):
        reader = self.get_reader(request)

        post_id = request.data.get("post")

        if not post_id:
            return Response(
                {"detail": "Article ID is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        post = BlogPost.objects.filter(
            pk=post_id,
            status=BlogPost.Status.PUBLISHED,
            published_at__isnull=False,
            published_at__lte=timezone.now(),
        ).first()

        if not post:
            return Response(
                {"detail": "Published article not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        bookmark, created = BlogBookmark.objects.get_or_create(
            reader=reader,
            post=post,
        )

        return Response(
            {
                "detail": (
                    "Article bookmarked successfully."
                    if created
                    else "This article is already bookmarked."
                ),
                "bookmark": BlogBookmarkSerializer(bookmark).data,
            },
            status=(
                status.HTTP_201_CREATED
                if created
                else status.HTTP_200_OK
            ),
        )


# ============================================================
# BLOG POST LIKES API
# ============================================================

class BlogPostLikeView(APIView):
    """
    GET: Check whether the authenticated reader liked an article.
    POST: Like an article.
    DELETE: Unlike an article.
    """

    authentication_classes = [TokenAuthentication]
    permission_classes = [
        IsAuthenticated,
        IsVerifiedBlogReader,
    ]

    def get_reader(self, request):
        return get_or_create_blog_reader(request.user)

    def get_published_post(self, slug):
        return get_object_or_404(
            BlogPost,
            slug=slug,
            status=BlogPost.Status.PUBLISHED,
            published_at__isnull=False,
            published_at__lte=timezone.now(),
        )

    def get_like_count(self, post):
        stats, created = BlogPostStats.objects.get_or_create(
            post=post
        )
        return stats.likes

    def get(self, request, slug):
        reader = self.get_reader(request)
        post = self.get_published_post(slug)

        is_liked = BlogPostLike.objects.filter(
            reader=reader,
            post=post,
        ).exists()

        return Response(
            {
                "liked": is_liked,
                "likes": self.get_like_count(post),
            },
            status=status.HTTP_200_OK,
        )

    @transaction.atomic
    def post(self, request, slug):
        reader = self.get_reader(request)
        post = self.get_published_post(slug)

        like, created = BlogPostLike.objects.get_or_create(
            reader=reader,
            post=post,
        )

        if created:
            BlogPostStats.objects.get_or_create(post=post)

            BlogPostStats.objects.filter(
                post=post
            ).update(
                likes=F("likes") + 1
            )

        return Response(
            {
                "detail": (
                    "Article liked successfully."
                    if created
                    else "You have already liked this article."
                ),
                "liked": True,
                "likes": self.get_like_count(post),
            },
            status=(
                status.HTTP_201_CREATED
                if created
                else status.HTTP_200_OK
            ),
        )

    @transaction.atomic
    def delete(self, request, slug):
        reader = self.get_reader(request)
        post = self.get_published_post(slug)

        deleted_count, _ = BlogPostLike.objects.filter(
            reader=reader,
            post=post,
        ).delete()

        if deleted_count:
            BlogPostStats.objects.filter(
                post=post,
                likes__gt=0,
            ).update(
                likes=F("likes") - 1
            )

        return Response(
            {
                "detail": (
                    "Like removed successfully."
                    if deleted_count
                    else "You have not liked this article."
                ),
                "liked": False,
                "likes": self.get_like_count(post),
            },
            status=status.HTTP_200_OK,
        )
        

class BlogBookmarkDeleteView(APIView):
    """
    DELETE: Remove a bookmark belonging to the authenticated reader.
    """

    authentication_classes = [TokenAuthentication]
    permission_classes = [
        IsAuthenticated,
        IsVerifiedBlogReader,
    ]

    def delete(self, request, pk):
        reader = get_or_create_blog_reader(request.user)

        bookmark = BlogBookmark.objects.filter(
            pk=pk,
            reader=reader,
        ).first()

        if not bookmark:
            return Response(
                {"detail": "Bookmark not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        bookmark.delete()

        return Response(
            {"detail": "Bookmark removed successfully."},
            status=status.HTTP_200_OK,
        )


class BlogPostViewCountView(APIView):
    permission_classes = [AllowAny]

    def post(self, request, slug):
        post = get_object_or_404(
            BlogPost,
            slug=slug,
            status="published",
        )

        stats, created = BlogPostStats.objects.get_or_create(
            post=post
        )

        BlogPostStats.objects.filter(pk=stats.pk).update(
            views=F("views") + 1
        )

        stats.refresh_from_db(fields=["views"])

        return Response(
            {
                "message": "View counted successfully.",
                "views": stats.views,
            },
            status=status.HTTP_200_OK,
        )
        
        
class HighlightListView(ListAPIView):
    """
    Public read-only API for Iktaraa homepage highlights.
    """

    queryset = Highlight.objects.all()
    serializer_class = HighlightSerializer
    permission_classes = [AllowAny]