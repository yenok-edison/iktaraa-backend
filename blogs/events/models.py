from django.conf import settings
from django.db import models

from blog.models import TimeStampedModel


class EventCategory(TimeStampedModel):
    
    name = models.CharField(
        max_length=100,
        unique=True,
    )

    slug = models.SlugField(
        max_length=120,
        unique=True,
    )

    label = models.CharField(
        max_length=150,
    )

    is_active = models.BooleanField(
        default=True,
    )

    display_order = models.PositiveIntegerField(
        default=0,
    )

    class Meta:
        ordering = ["display_order", "name"]
        verbose_name_plural = "Event Categories"

    def __str__(self):
        return self.label


class EventHostProfile(TimeStampedModel):
    """
    Additional profile for users who want to host Iktaraa events.
    Host approval is controlled by administrators.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="event_host_profile",
    )

    organization = models.CharField(max_length=200, blank=True)

    bio = models.TextField(blank=True)

    city = models.CharField(max_length=100, blank=True)

    is_verified = models.BooleanField(default=False)

    is_approved = models.BooleanField(default=False)

    def __str__(self):
        return f"Host: {self.user.email}"
    
    
class EventLanguage(TimeStampedModel):
    name = models.CharField(
        max_length=50,
        unique=True,
    )

    code = models.CharField(
        max_length=10,
        unique=True,
    )

    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name
    
    
class Event(TimeStampedModel):
    class EventType(models.TextChoices):
        FREE = "free", "Free"
        PAID = "paid", "Paid"

    class EventStatus(models.TextChoices):
        DRAFT = "draft", "Draft"
        PENDING = "pending", "Pending Approval"
        PUBLISHED = "published", "Published"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled"
        COMPLETED = "completed", "Completed"
        CLOSED = "closed", "Closed"

    host = models.ForeignKey(
        EventHostProfile,
        on_delete=models.PROTECT,
        related_name="events",
    )

    title = models.CharField(max_length=250)

    slug = models.SlugField(max_length=255, unique=True)

    short_description = models.CharField(max_length=300, blank=True)

    description = models.TextField()
    
    category = models.ForeignKey(
        EventCategory,
        on_delete=models.PROTECT,
        related_name="events",
        null=True,
        blank=True,
    )
    
    languages = models.ManyToManyField(
        EventLanguage,
        related_name="events",
        blank=True,
    )

    event_type = models.CharField(
        max_length=10,
        choices=EventType.choices,
        default=EventType.FREE,
    )

    price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
    )


    venue_name = models.CharField(max_length=200, blank=True)

    address = models.TextField(blank=True)
    
    comforts = models.JSONField(
        default=list,
        blank=True,
    )

    google_maps_url = models.URLField(
        blank=True,
    )

    city = models.CharField(max_length=100)

    is_online = models.BooleanField(default=False)

    online_meeting_url = models.URLField(blank=True)

    start_datetime = models.DateTimeField()

    end_datetime = models.DateTimeField()

    booking_start = models.DateTimeField(null=True, blank=True)

    booking_end = models.DateTimeField(null=True, blank=True)

    capacity = models.PositiveIntegerField()

    status = models.CharField(
        max_length=12,
        choices=EventStatus.choices,
        default=EventStatus.DRAFT,
    )

    cover_image = models.ImageField(
        upload_to="events/covers/%Y/%m/",
        blank=True,
        null=True,
    )
    
    listing_image = models.ImageField(
        upload_to="events/listings/%Y/%m/",
        blank=True,
        null=True,
    )

    class Meta:
        ordering = ["start_datetime"]
        indexes = [
            models.Index(fields=["status", "start_datetime"]),
            models.Index(fields=["city", "status"]),
        ]

    def __str__(self):
        return self.title

    
    
class EventBooking(TimeStampedModel):
    
    class BookingStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        CONFIRMED = "confirmed", "Confirmed"
        CANCELLED = "cancelled", "Cancelled"
        FAILED = "failed", "Failed"

    class BookingType(models.TextChoices):
        INDIVIDUAL = "individual", "Individual"
        GROUP = "group", "Group"

    event = models.ForeignKey(
        Event,
        on_delete=models.PROTECT,
        related_name="bookings",
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="event_bookings",
    )

    booking_reference = models.CharField(
        max_length=30,
        unique=True,
    )

    booking_type = models.CharField(
        max_length=15,
        choices=BookingType.choices,
        default=BookingType.INDIVIDUAL,
    )

    quantity = models.PositiveIntegerField(default=1)

    total_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
    )

    status = models.CharField(
        max_length=12,
        choices=BookingStatus.choices,
        default=BookingStatus.PENDING,
    )
    
    expires_at = models.DateTimeField(
        null=True,
        blank=True,
    )
    
    attendee_details = models.JSONField(
        default=list,
        blank=True,
    )

    def __str__(self):
        return self.booking_reference
    
    
class EventTicket(TimeStampedModel):
    
    class TicketStatus(models.TextChoices):
        ACTIVE = "active", "Active"
        CANCELLED = "cancelled", "Cancelled"

    booking = models.ForeignKey(
        EventBooking,
        on_delete=models.PROTECT,
        related_name="tickets",
    )

    attendee_name = models.CharField(max_length=150)
    attendee_email = models.EmailField()
    attendee_phone = models.CharField(max_length=20, blank=True)

    ticket_number = models.CharField(
        max_length=40,
        unique=True,
    )

    status = models.CharField(
        max_length=12,
        choices=TicketStatus.choices,
        default=TicketStatus.ACTIVE,
    )

    def __str__(self):
        return self.ticket_number
    
    
class EventPayment(TimeStampedModel):
    
    class PaymentStatus(models.TextChoices):
        CREATED = "created", "Created"
        SUCCESS = "success", "Success"
        FAILED = "failed", "Failed"
        REFUNDED = "refunded", "Refunded"

    booking = models.OneToOneField(
        EventBooking,
        on_delete=models.PROTECT,
        related_name="payment",
    )

    razorpay_order_id = models.CharField(
        max_length=100,
        unique=True,
        null=True,
        blank=True,
    )

    razorpay_payment_id = models.CharField(
        max_length=100,
        unique=True,
        null=True,
        blank=True,
    )
    
    razorpay_refund_id = models.CharField(
        max_length=100,
        unique=True,
        null=True,
        blank=True,
    )
    
    razorpay_refund_status = models.CharField(
        max_length=20,
        blank=True,
        default="",
    )

    razorpay_signature = models.CharField(
        max_length=255,
        blank=True,
    )

    amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
    )

    status = models.CharField(
        max_length=12,
        choices=PaymentStatus.choices,
        default=PaymentStatus.CREATED,
    )
    
    order_creation_status = models.CharField(
        max_length=12,
        choices=[
            ("not_started", "Not Started"),
            ("creating", "Creating"),
            ("created", "Created"),
            ("uncertain", "Uncertain"),
        ],
        default="not_started",
    )
    
    order_creation_started_at = models.DateTimeField(
        null=True,
        blank=True,
    )
    
    refund_processing_status = models.CharField(
        max_length=20,
        choices=[
            ("not_started", "Not Started"),
            ("processing", "Processing"),
            ("uncertain", "Uncertain"),
            ("completed", "Completed"),
            ("failed", "Failed"),
        ],
        default="not_started",
    )

    def __str__(self):
        return f"{self.booking.booking_reference} - {self.status}"
    
    
class EventWebhookEvent(TimeStampedModel):
    
    event_id = models.CharField(
        max_length=150,
        unique=True,
    )

    event_type = models.CharField(
        max_length=100,
    )

    payload = models.JSONField(
        default=dict,
        blank=True,
    )

    processing_status = models.CharField(
        max_length=20,
        choices=[
            ("pending", "Pending"),
            ("processing", "Processing"),
            ("processed", "Processed"),
            ("failed", "Failed"),
        ],
        default="pending",
    )
    
    processing_token = models.UUIDField(
        null=True,
        blank=True,
        editable=False,
    )
    
    processing_started_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    processing_error = models.TextField(
        blank=True,
        default="",
    )

    processed_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    def __str__(self):
        return f"{self.event_type} - {self.event_id}"
    
    

class EventEmailNotification(TimeStampedModel):

    class NotificationType(models.TextChoices):
        BOOKING_CONFIRMED = "booking_confirmed", "Booking Confirmed"
        BOOKING_PENDING = "booking_pending", "Booking Pending"
        PAYMENT_SUCCESS = "payment_success", "Payment Success"
        PAYMENT_FAILED = "payment_failed", "Payment Failed"
        BOOKING_CANCELLED = "booking_cancelled", "Booking Cancelled"
        REFUND_COMPLETED = "refund_completed", "Refund Completed"
        ADMIN_BOOKING_CONFIRMED = "admin_booking_confirmed", "Admin Booking Confirmed"
        ADMIN_BOOKING_PENDING = "admin_booking_pending", "Admin Booking Pending"
        ADMIN_PAYMENT_SUCCESS = "admin_payment_success", "Admin Payment Success"
        ADMIN_PAYMENT_FAILED = (
            "admin_payment_failed",
            "Admin Payment Failed",
        )
        ADMIN_REFUND_COMPLETED = (
            "admin_refund_completed",
            "Admin Refund Completed",
        )

    booking = models.ForeignKey(
        EventBooking,
        on_delete=models.PROTECT,
        related_name="email_notifications",
    )

    notification_type = models.CharField(
        max_length=30,
        choices=NotificationType.choices,
    )

    recipient_email = models.EmailField()

    sent_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    failed_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    last_error = models.TextField(
        blank=True,
        default="",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "booking",
                    "notification_type",
                    "recipient_email",
                ],
                name="unique_booking_email_notification",
            ),
        ]

    def __str__(self):
        return (
            f"{self.booking.booking_reference} - "
            f"{self.notification_type} - "
            f"{self.recipient_email}"
        )



class EventLifecycleNotification(TimeStampedModel):

    class NotificationType(models.TextChoices):
        EVENT_SUBMITTED = "event_submitted", "Event Submitted"
        EVENT_APPROVED = "event_approved", "Event Approved"
        EVENT_CLOSED = "event_closed", "Event Closed"

    event = models.ForeignKey(
        Event,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="lifecycle_notifications",
    )
    
    event_title = models.CharField(
        max_length=255,
        blank=True,
        default="",
    )

    notification_type = models.CharField(
        max_length=30,
        choices=NotificationType.choices,
    )

    recipient_email = models.EmailField()

    sent_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    failed_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    last_error = models.TextField(
        blank=True,
        default="",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "event",
                    "notification_type",
                    "recipient_email",
                ],
                name="unique_event_lifecycle_notification",
            ),
        ]

    def __str__(self):
        title = self.event.title if self.event else self.event_title

        return (
            f"{title} - "
            f"{self.notification_type} - "
            f"{self.recipient_email}"
        )
