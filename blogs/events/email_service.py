
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.utils import timezone
from django.template.loader import render_to_string

from .models import EventBooking, EventEmailNotification, EventLifecycleNotification, EventPayment, Event


def send_event_notification(
    *,
    booking,
    notification_type,
    recipient_email,
    subject,
    text_body,
    html_body=None,
):
    """
    Send an event email with database-backed duplicate protection.

    A previously successful notification is never sent again.
    Failed notifications can be retried.
    """

    recipient_email = recipient_email.strip().lower()

    if not recipient_email:
        return False

    notification, _ = EventEmailNotification.objects.get_or_create(
        booking=booking,
        notification_type=notification_type,
        recipient_email=recipient_email,
    )

    # Lock the notification so concurrent requests cannot send
    # the same email simultaneously.
    with transaction.atomic():

        notification = EventEmailNotification.objects.select_for_update().get(
            pk=notification.pk
        )

        if notification.sent_at:
            return True

        try:
            email = EmailMultiAlternatives(
                subject=subject,
                body=text_body,
                from_email=settings.DEFAULT_FROM_EMAIL,
                to=[recipient_email],
            )

            if html_body:
                email.attach_alternative(html_body, "text/html")

            sent_count = email.send(fail_silently=False)

            if sent_count != 1:
                raise RuntimeError("Email backend did not send the email.")

            notification.sent_at = timezone.now()
            
            notification.failed_at = None
            notification.last_error = ""

            notification.save(
                update_fields=[
                    "sent_at",
                    "failed_at",
                    "last_error",
                ]
            )

            return True

        except Exception as exc:

            notification.failed_at = timezone.now()
            notification.last_error = str(exc)[:5000]

            notification.save(
                update_fields=[
                    "failed_at",
                    "last_error",
                ]
            )

            return False


def send_booking_confirmation_emails(booking_id):
    """
    Send booking confirmation to the registered customer
    and a new-booking notification to the admin.
    """

    try:
        booking = EventBooking.objects.select_related(
            "event",
            "user",
        ).get(pk=booking_id)

        if booking.status != EventBooking.BookingStatus.CONFIRMED:
            return False

        tickets = list(booking.tickets.all())

        # Customer confirmation
        attendee_email = booking.user.email.strip().lower()

        attendee_html = render_to_string(
            "events/emails/booking_confirmation.html",
            {
                "booking": booking,
                "tickets": tickets,
            },
        )

        attendee_text = (
            f"Hello {booking.user.first_name or booking.user.email},\n\n"
            f"Your booking for {booking.event.title} is confirmed.\n"
            f"Booking reference: {booking.booking_reference}\n"
            f"Number of tickets: {booking.quantity}\n\n"
            "Thank you for choosing Iktaraa!"
        )

        attendee_sent = send_event_notification(
            booking=booking,
            notification_type=(
                EventEmailNotification.NotificationType.BOOKING_CONFIRMED
            ),
            recipient_email=attendee_email,
            subject=f"Booking Confirmed - {booking.event.title}",
            text_body=attendee_text,
            html_body=attendee_html,
        )

        # Admin notification
        admin_email = getattr(
            settings,
            "ADMIN_NOTIFICATION_EMAIL",
            "",
        )

        admin_sent = True

        if admin_email:
            admin_html = render_to_string(
                "events/emails/admin_booking_notification.html",
                {
                    "booking": booking, 
                    "tickets": tickets,
                },
            )

            admin_sent = send_event_notification(
                booking=booking,
                notification_type=(
                    EventEmailNotification.NotificationType.ADMIN_BOOKING_CONFIRMED
                ),
                recipient_email=admin_email,
                subject=f"New Booking - {booking.event.title}",
                text_body=(
                    f"New booking received.\n"
                    f"Event: {booking.event.title}\n"
                    f"Reference: {booking.booking_reference}\n"
                    f"Customer: {booking.user.email}\n"
                    f"Quantity: {booking.quantity}\n"
                    f"Amount: INR {booking.total_amount}"
                ),
                html_body=admin_html,
            )

        return attendee_sent and admin_sent

    except Exception:
        return False


def send_booking_pending_emails(booking_id):
    """
    Send pending-payment notification to the customer
    and admin.
    """

    try:
        booking = EventBooking.objects.select_related(
            "event",
            "user",
        ).get(pk=booking_id)

        if booking.status != EventBooking.BookingStatus.PENDING:
            return False

        attendee_email = booking.user.email.strip().lower()

        attendee_text = (
            f"Hello {booking.user.first_name or booking.user.email},\n\n"
            f"Your booking for {booking.event.title} has been created.\n"
            f"Booking reference: {booking.booking_reference}\n"
            f"Number of tickets: {booking.quantity}\n"
            f"Amount payable: INR {booking.total_amount}\n\n"
            "Please complete your payment within 15 minutes "
            "to confirm your booking.\n\n"
            "Thank you for choosing Iktaraa!"
        )

        attendee_sent = send_event_notification(
            booking=booking,
            notification_type=(
                EventEmailNotification.NotificationType.BOOKING_PENDING
            ),
            recipient_email=attendee_email,
            subject=f"Payment Pending - {booking.event.title}",
            text_body=attendee_text,
        )

        admin_email = getattr(
            settings,
            "ADMIN_NOTIFICATION_EMAIL",
            "",
        )

        admin_sent = True

        if admin_email:
            admin_sent = send_event_notification(
                booking=booking,
                notification_type=(
                    EventEmailNotification.NotificationType.ADMIN_BOOKING_PENDING
                ),
                recipient_email=admin_email,
                subject=f"New Pending Booking - {booking.event.title}",
                text_body=(
                    "A new paid booking has been created.\n\n"
                    f"Event: {booking.event.title}\n"
                    f"Reference: {booking.booking_reference}\n"
                    f"Customer: {booking.user.email}\n"
                    f"Quantity: {booking.quantity}\n"
                    f"Amount: INR {booking.total_amount}\n"
                    f"Status: {booking.status}"
                ),
            )

        return attendee_sent and admin_sent

    except Exception:
        return False
    
    

def send_payment_success_emails(booking_id):
    """
    Send payment-success confirmation with tickets to the customer
    and payment-success notification to the admin.
    """

    try:
        booking = EventBooking.objects.select_related(
            "event",
            "user",
            "payment",
        ).get(pk=booking_id)

        if (
            booking.status != EventBooking.BookingStatus.CONFIRMED
            or booking.payment.status
            != booking.payment.PaymentStatus.SUCCESS
        ):
            return False

        tickets = list(booking.tickets.all())

        if len(tickets) != booking.quantity:
            return False

        # Customer payment-success email
        attendee_email = booking.user.email.strip().lower()

        attendee_text = (
            f"Hello {booking.user.first_name or booking.user.email},\n\n"
            f"Your payment for {booking.event.title} was successful.\n"
            f"Booking reference: {booking.booking_reference}\n"
            f"Number of tickets: {booking.quantity}\n"
            f"Amount paid: INR {booking.total_amount}\n\n"
            "Your booking is confirmed. Please find your ticket details "
            "in this email.\n\n"
            "Thank you for choosing Iktaraa!"
        )

        attendee_sent = send_event_notification(
            booking=booking,
            notification_type=(
                EventEmailNotification.NotificationType.PAYMENT_SUCCESS
            ),
            recipient_email=attendee_email,
            subject=f"Payment Successful - {booking.event.title}",
            text_body=attendee_text,
            html_body=render_to_string(
                "events/emails/booking_confirmation.html",
                {
                    "booking": booking,
                    "tickets": tickets,
                },
            ),
        )

        # Admin payment-success email
        admin_email = getattr(
            settings,
            "ADMIN_NOTIFICATION_EMAIL",
            "",
        )

        admin_sent = True

        if admin_email:
            admin_sent = send_event_notification(
                booking=booking,
                notification_type=(
                    EventEmailNotification.NotificationType.ADMIN_PAYMENT_SUCCESS
                ),
                recipient_email=admin_email,
                subject=f"Payment Successful - {booking.event.title}",
                text_body=(
                    "A paid booking has been successfully confirmed.\n\n"
                    f"Event: {booking.event.title}\n"
                    f"Booking reference: {booking.booking_reference}\n"
                    f"Customer: {booking.user.email}\n"
                    f"Quantity: {booking.quantity}\n"
                    f"Amount paid: INR {booking.total_amount}\n"
                    f"Razorpay payment ID: "
                    f"{booking.payment.razorpay_payment_id}"
                ),
            )

        return attendee_sent and admin_sent

    except Exception:
        return False



def send_payment_failed_emails(booking_id):
    """
    Notify the customer and admin about a failed payment attempt.
    The booking remains pending so the customer can retry.
    """

    try:
        booking = EventBooking.objects.select_related(
            "event",
            "user",
            "payment",
        ).get(pk=booking_id)

        payment = booking.payment

        if (
            booking.status != EventBooking.BookingStatus.PENDING
            or payment.status != EventPayment.PaymentStatus.FAILED
            or payment.refund_processing_status
            in ["processing", "uncertain", "completed"]
        ):
            return False

        attendee_email = booking.user.email.strip().lower()

        attendee_text = (
            f"Hello {booking.user.first_name or booking.user.email},\n\n"
            f"Your payment attempt for {booking.event.title} was unsuccessful.\n"
            f"Booking reference: {booking.booking_reference}\n"
            f"Amount: INR {booking.total_amount}\n"
            f"Payment reference: {payment.razorpay_payment_id or 'Not available'}\n\n"
            "Your booking is still pending. You may retry your payment "
            "before the booking expires.\n\n"
            "If you have already completed another payment attempt, "
            "please disregard this notification.\n\n"
            "Thank you,\nIktaraa"
        )

        attendee_sent = send_event_notification(
            booking=booking,
            notification_type=(
                EventEmailNotification.NotificationType.PAYMENT_FAILED
            ),
            recipient_email=attendee_email,
            subject=f"Payment Attempt Unsuccessful - {booking.event.title}",
            text_body=attendee_text,
        )

        admin_email = getattr(
            settings,
            "ADMIN_NOTIFICATION_EMAIL",
            "",
        )

        admin_sent = True

        if admin_email:
            admin_sent = send_event_notification(
                booking=booking,
                notification_type=(
                    EventEmailNotification.NotificationType.ADMIN_PAYMENT_FAILED
                ),
                recipient_email=admin_email,
                subject=f"Failed Payment Attempt - {booking.event.title}",
                text_body=(
                    "A payment attempt has failed.\n\n"
                    f"Event: {booking.event.title}\n"
                    f"Booking reference: {booking.booking_reference}\n"
                    f"Customer: {booking.user.email}\n"
                    f"Amount: INR {booking.total_amount}\n"
                    f"Razorpay order ID: {payment.razorpay_order_id}\n"
                    f"Razorpay payment ID: "
                    f"{payment.razorpay_payment_id or 'Not available'}\n"
                    f"Booking status: {booking.status}\n"
                    f"Payment status: {payment.status}"
                ),
            )

        return attendee_sent and admin_sent

    except Exception:
        return False


def send_refund_completed_emails(booking_id):
    """
    Notify the customer and admin after a refund is completed.
    """

    try:
        booking = EventBooking.objects.select_related(
            "event",
            "user",
            "payment",
        ).get(pk=booking_id)

        payment = booking.payment

        if (
            payment.status != EventPayment.PaymentStatus.REFUNDED
            or payment.refund_processing_status != "completed"
            or payment.razorpay_refund_status != "processed"
        ):
            return False

        attendee_email = booking.user.email.strip().lower()

        attendee_text = (
            f"Hello {booking.user.first_name or booking.user.email},\n\n"
            f"Your refund for {booking.event.title} has been completed.\n\n"
            f"Booking reference: {booking.booking_reference}\n"
            f"Refund amount: INR {payment.amount}\n"
            f"Razorpay refund ID: {payment.razorpay_refund_id}\n\n"
            "The time taken for the refund to appear in your account "
            "may depend on your bank or payment provider.\n\n"
            "Thank you,\nIktaraa"
        )

        attendee_sent = send_event_notification(
            booking=booking,
            notification_type=(
                EventEmailNotification.NotificationType.REFUND_COMPLETED
            ),
            recipient_email=attendee_email,
            subject=f"Refund Completed - {booking.event.title}",
            text_body=attendee_text,
        )

        admin_email = getattr(
            settings,
            "ADMIN_NOTIFICATION_EMAIL",
            "",
        )

        admin_sent = True

        if admin_email:
            admin_sent = send_event_notification(
                booking=booking,
                notification_type=(
                    EventEmailNotification.NotificationType.ADMIN_REFUND_COMPLETED
                ),
                recipient_email=admin_email,
                subject=f"Refund Completed - {booking.event.title}",
                text_body=(
                    "A booking refund has been completed.\n\n"
                    f"Event: {booking.event.title}\n"
                    f"Booking reference: {booking.booking_reference}\n"
                    f"Customer: {booking.user.email}\n"
                    f"Refund amount: INR {payment.amount}\n"
                    f"Razorpay payment ID: {payment.razorpay_payment_id}\n"
                    f"Razorpay refund ID: {payment.razorpay_refund_id}\n"
                    f"Booking status: {booking.status}\n"
                    f"Payment status: {payment.status}"
                ),
            )

        return attendee_sent and admin_sent

    except Exception:
        return False
    
    

def send_event_lifecycle_notification(
    *,
    event,
    notification_type,
    recipient_email,
    subject,
    text_body,
):
    """
    Send an event lifecycle email with database-backed
    duplicate protection and failed-email retry support.
    """

    recipient_email = (recipient_email or "").strip().lower()

    if not recipient_email:
        return False

    notification, created = EventLifecycleNotification.objects.get_or_create(
        event=event,
        notification_type=notification_type,
        recipient_email=recipient_email,
        defaults={
            "event_title": event.title,
        },
    )

    if not created and not notification.event_title:
        notification.event_title = event.title
        notification.save(update_fields=["event_title"])

    with transaction.atomic():
        notification = (
            EventLifecycleNotification.objects
            .select_for_update()
            .get(pk=notification.pk)
        )

        if notification.sent_at:
            return True

        try:
            email = EmailMultiAlternatives(
                subject=subject,
                body=text_body,
                from_email=settings.DEFAULT_FROM_EMAIL,
                to=[recipient_email],
            )

            sent_count = email.send(fail_silently=False)

            if sent_count != 1:
                raise RuntimeError(
                    "Email backend did not send the email."
                )

            notification.sent_at = timezone.now()
            notification.failed_at = None
            notification.last_error = ""

            notification.save(
                update_fields=[
                    "sent_at",
                    "failed_at",
                    "last_error",
                ]
            )

            return True

        except Exception as exc:
            notification.failed_at = timezone.now()
            notification.last_error = str(exc)[:5000]

            notification.save(
                update_fields=[
                    "failed_at",
                    "last_error",
                ]
            )

            return False


def send_event_submitted_email(event_id):
    """
    Notify the Iktaraa team when a host submits an event.
    """

    try:
        event = Event.objects.select_related(
            "host__user"
        ).get(pk=event_id)

        if event.status != Event.EventStatus.PENDING:
            return False

        admin_email = getattr(
            settings,
            "ADMIN_NOTIFICATION_EMAIL",
            "",
        )

        if not admin_email:
            return False

        return send_event_lifecycle_notification(
            event=event,
            notification_type=(
                EventLifecycleNotification.NotificationType.EVENT_SUBMITTED
            ),
            recipient_email=admin_email,
            subject=f"New Event Submitted for Approval - {event.title}",
            text_body=(
                "A new event has been submitted for Iktaraa team approval.\n\n"
                f"Event: {event.title}\n"
                f"Host: {event.host.user.get_full_name() or event.host.user.email}\n"
                f"Host email: {event.host.user.email}\n"
                f"City: {event.city}\n"
                f"Start: {event.start_datetime}\n"
                f"Status: {event.status}\n\n"
                "Please review this event in Django Admin."
            ),
        )

    except Exception:
        return False


def send_event_approved_email(event_id):
    """
    Notify the host when their event is published.
    """

    try:
        event = Event.objects.select_related(
            "host__user"
        ).get(pk=event_id)

        if event.status != Event.EventStatus.PUBLISHED:
            return False

        host_email = event.host.user.email

        return send_event_lifecycle_notification(
            event=event,
            notification_type=(
                EventLifecycleNotification.NotificationType.EVENT_APPROVED
            ),
            recipient_email=host_email,
            subject=f"Your Event Has Been Approved - {event.title}",
            text_body=(
                f"Hello {event.host.user.first_name or 'Host'},\n\n"
                f"Good news! Your event '{event.title}' has been approved "
                "by the Iktaraa team and is now published.\n\n"
                f"Event: {event.title}\n"
                f"City: {event.city}\n"
                f"Start: {event.start_datetime}\n\n"
                "Your event is now visible on the Iktaraa events platform.\n\n"
                "Thank you,\nIktaraa Team"
            ),
        )

    except Exception:
        return False


def send_event_closed_email(event_id):
    try:
        event = Event.objects.select_related("host__user").get(pk=event_id)

        if event.status != Event.EventStatus.CLOSED:
            return False

        host_email = event.host.user.email

        return send_event_lifecycle_notification(
            event=event,
            notification_type=EventLifecycleNotification.NotificationType.EVENT_CLOSED,
            recipient_email=host_email,
            subject=f"Your Event Has Been Closed - {event.title}",
            text_body=(
                f"Hello {event.host.user.first_name or 'Host'},\n\n"
                f"Your event '{event.title}' has been closed by the "
                "Iktaraa team.\n\n"
                f"Event: {event.title}\n"
                f"City: {event.city}\n"
                f"Start: {event.start_datetime}\n\n"
                "If you have questions, please contact the Iktaraa team.\n\n"
                "Thank you,\nIktaraa Team"
            ),
        )

    except Exception:
        return False