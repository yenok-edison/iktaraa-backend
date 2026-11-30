from django.contrib import admin
from .models import (
    EventHostProfile,
    Event,
    EventBooking,
    EventTicket,
    EventPayment,
    EventCategory,
)


@admin.register(EventHostProfile)
class EventHostProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "organization", "city", "is_verified", "is_approved")
    list_filter = ("is_verified", "is_approved", "city")
    search_fields = ("user__email", "user__username", "organization")


# @admin.register(Event)
# class EventAdmin(admin.ModelAdmin):
#     list_display = ("title", "host", "event_type", "city", "start_datetime", "status")
#     list_filter = ("event_type", "status", "city")
#     search_fields = ("title", "city", "host__user__email")
#     prepopulated_fields = {"slug": ("title",)}
@admin.register(Event)
class EventAdmin(admin.ModelAdmin):

    list_display = (
        "title",
        "host",
        "event_type",
        "city",
        "start_datetime",
        "status",
    )

    list_filter = (
        "event_type",
        "status",
        "city",
    )

    search_fields = (
        "title",
        "city",
        "host__user__email",
    )

    prepopulated_fields = {
        "slug": ("title",),
    }

    readonly_fields = ("status",)

    actions = [
        "publish_selected_events",
        "close_selected_events",
    ]

    @admin.action(description="Approve and publish selected events")
    def publish_selected_events(self, request, queryset):

        from .email_service import send_event_approved_email

        published_count = 0

        for event in queryset.select_related("host__user"):

            if event.status not in (
                Event.EventStatus.PENDING,
                Event.EventStatus.DRAFT,
            ):
                continue

            event.status = Event.EventStatus.PUBLISHED
            event.save()

            send_event_approved_email(event.pk)

            published_count += 1

        self.message_user(
            request,
            f"{published_count} event(s) approved and published.",
        )

    @admin.action(description="Close selected events")
    def close_selected_events(self, request, queryset):

        from .email_service import send_event_closed_email

        closed_count = 0

        for event in queryset.select_related("host__user"):

            if event.status not in (
                Event.EventStatus.PENDING,
                Event.EventStatus.PUBLISHED,
            ):
                continue

            event.status = Event.EventStatus.CLOSED
            event.save()

            send_event_closed_email(event.pk)

            closed_count += 1

        self.message_user(
            request,
            f"{closed_count} event(s) closed.",
        )

@admin.register(EventBooking)
class EventBookingAdmin(admin.ModelAdmin):
    list_display = ("booking_reference", "event", "user", "quantity", "total_amount", "status")
    list_filter = ("status", "booking_type")
    search_fields = ("booking_reference", "user__email", "event__title")


@admin.register(EventTicket)
class EventTicketAdmin(admin.ModelAdmin):
    list_display = ("ticket_number", "booking", "attendee_name", "attendee_email", "status")
    list_filter = ("status",)
    search_fields = ("ticket_number", "attendee_name", "attendee_email")


@admin.register(EventPayment)
class EventPaymentAdmin(admin.ModelAdmin):
    list_display = ("booking", "amount", "status", "razorpay_order_id", "razorpay_payment_id")
    list_filter = ("status",)
    search_fields = ("booking__booking_reference", "razorpay_order_id", "razorpay_payment_id")
    
    

@admin.register(EventCategory)
class EventCategoryAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "label",
        "display_order",
        "is_active",
    )

    list_editable = (
        "label",
        "display_order",
        "is_active",
    )

    prepopulated_fields = {
        "slug": ("name",),
    }

    search_fields = (
        "name",
        "label",
    )