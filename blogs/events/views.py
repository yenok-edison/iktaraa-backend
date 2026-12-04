from datetime import timedelta
import uuid

import hashlib
import hmac
import json

from django.conf import settings

from django.db import transaction, IntegrityError
from django.db.models import (
    Q,
    Sum,
    OuterRef,
    Subquery,
    Value,
    IntegerField,
    F,
    ExpressionWrapper,
)
from django.db.models.functions import Coalesce, Greatest

from django.utils import timezone

from rest_framework import generics, status
from rest_framework.authentication import TokenAuthentication
from rest_framework.permissions import AllowAny, IsAuthenticated, IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.exceptions import ValidationError, NotFound

import requests

from .models import (
    Event,
    EventCategory,
    EventHostProfile,
    EventBooking,
    EventTicket,
    EventPayment,
    EventWebhookEvent,
    EventLanguage,
)

from .serializers import (
    EventSerializer,
    EventHostProfileSerializer,
    EventBookingCreateSerializer,
    EventCategorySerializer,
    EventLanguageSerializer,
    MyEventBookingHistorySerializer,
)

from django.conf import settings

from .permissions import IsApprovedEventHost

from .email_service import (
    send_booking_confirmation_emails,
    send_booking_pending_emails,
    send_payment_success_emails,
    send_payment_failed_emails,
    send_refund_completed_emails,
    send_event_submitted_email,
)

from .razorpay_utils import (
    get_razorpay_client,
    refund_razorpay_payment,
)
from decimal import Decimal

import logging

logger = logging.getLogger(__name__)

from razorpay.errors import (
    BadRequestError,
    GatewayError,
    ServerError,
)


class EventCategoryListView(generics.ListAPIView):
    """
    Public API to list active event categories.
    """

    serializer_class = EventCategorySerializer
    permission_classes = [AllowAny]

    def get_queryset(self):
        return EventCategory.objects.filter(
            is_active=True
        ).order_by(
            "display_order",
            "name",
        )
        
        
# class EventLanguageListView(generics.ListAPIView):
#     """
#     Public API to list active event languages.
#     """

#     permission_classes = [AllowAny]

#     def get_queryset(self):
#         return EventLanguage.objects.filter(
#             is_active=True
#         ).order_by("name")

#     def list(self, request, *args, **kwargs):
#         languages = self.get_queryset()

#         data = [
#             {
#                 "id": language.id,
#                 "name": language.name,
#                 "code": language.code,
#             }
#             for language in languages
#         ]

#         return Response(data)
class EventLanguageListView(generics.ListAPIView):
    
    serializer_class = EventLanguageSerializer
    permission_classes = [AllowAny]
    pagination_class = None
    filter_backends = []

    def get_queryset(self):
        return EventLanguage.objects.filter(
            is_active=True
        ).order_by("name")


def get_public_events_queryset():
    now = timezone.now()

    reserved_bookings = (
        EventBooking.objects
        .filter(event_id=OuterRef("pk"))
        .filter(
            Q(status=EventBooking.BookingStatus.CONFIRMED)
            | Q(
                status=EventBooking.BookingStatus.PENDING,
                expires_at__gt=now,
            )
        )
        .order_by()
        .values("event_id")
        .annotate(total=Sum("quantity"))
        .values("total")[:1]
    )

    return (
        Event.objects
        .filter(status=Event.EventStatus.PUBLISHED)
        .select_related("host__user")
        .annotate(
            reserved_seats=Coalesce(
                Subquery(
                    reserved_bookings,
                    output_field=IntegerField(),
                ),
                Value(0),
            )
        )
        .annotate(
            available_seats=Greatest(
                F("capacity") - F("reserved_seats"),
                Value(0),
                output_field=IntegerField(),
            )
        )
        .order_by("start_datetime")
    )
    

class EventListView(generics.ListAPIView):
    """
    Public API to list published events.
    """

    serializer_class = EventSerializer
    permission_classes = [AllowAny]

    def get_queryset(self):
        now = timezone.now()

        queryset = Event.objects.filter(
            status=Event.EventStatus.PUBLISHED,
            end_datetime__gte=now,
        )

        # Optional language filter.
        language_param = self.request.query_params.get("languages")

        if language_param is not None:
            language_values = [
                item.strip()
                for item in language_param.split(",")
            ]

            if not language_values or any(
                not item.isdigit() or int(item) < 1
                for item in language_values
            ):
                raise ValidationError({
                    "languages": "Provide valid language IDs, separated by commas."
                })

            language_ids = list(dict.fromkeys(
                int(item) for item in language_values
            ))

            queryset = queryset.filter(
                languages__id__in=language_ids
            ).distinct()

        return queryset.select_related(
            "host__user"
        ).prefetch_related(
            "languages"
        ).annotate(
            reserved_seats=Coalesce(
                Sum(
                    "bookings__quantity",
                    filter=(
                        Q(
                            bookings__status=EventBooking.BookingStatus.CONFIRMED
                        )
                        | Q(
                            bookings__status=EventBooking.BookingStatus.PENDING,
                            bookings__expires_at__gt=now,
                        )
                    ),
                ),
                Value(0),
                output_field=IntegerField(),
            )
        ).order_by(
            "start_datetime"
        )


class EventDetailView(generics.RetrieveAPIView):
    """
    Public API to retrieve a published event.
    """

    serializer_class = EventSerializer
    permission_classes = [AllowAny]
    lookup_field = "slug"

    def get_queryset(self):
        now = timezone.now()

        return Event.objects.filter(
            status=Event.EventStatus.PUBLISHED
        ).select_related(
            "host__user"
        ).annotate(
            reserved_seats=Coalesce(
                Sum(
                    "bookings__quantity",
                    filter=(
                        Q(
                            bookings__status=EventBooking.BookingStatus.CONFIRMED
                        )
                        | Q(
                            bookings__status=EventBooking.BookingStatus.PENDING,
                            bookings__expires_at__gt=now,
                        )
                    ),
                ),
                Value(0),
                output_field=IntegerField(),
            )
        )


class HostEventListCreateView(generics.ListCreateAPIView):
    """
    Approved hosts can list and create their own events.
    """
    
    authentication_classes = [TokenAuthentication]
    serializer_class = EventSerializer
    permission_classes = [IsAuthenticated, IsApprovedEventHost]

    def get_queryset(self):
        return Event.objects.filter(
            host__user=self.request.user
        ).select_related(
            "host__user"
        )

    def perform_create(self, serializer):
        event = serializer.save(
            host=self.request.user.event_host_profile,
            status=Event.EventStatus.PENDING,
        )


        transaction.on_commit(
            lambda: send_event_submitted_email(event.pk)
        )
        
        
class HostEventDetailUpdateView(generics.RetrieveUpdateDestroyAPIView):
    """
    Approved hosts can retrieve and update their own events.
    """

    authentication_classes = [TokenAuthentication]
    serializer_class = EventSerializer
    permission_classes = [IsAuthenticated, IsApprovedEventHost]

    lookup_field = "pk"

    def get_queryset(self):
        return Event.objects.filter(
            host__user=self.request.user
        ).select_related(
            "host__user",
            "category",
        )
        
    def perform_destroy(self, instance):
        if instance.bookings.exists():
            raise ValidationError({
                "detail": (
                    "This event cannot be deleted because booking records "
                    "already exist."
                )
            })

        instance.delete()
        
        
class HostEventDetailView(generics.RetrieveUpdateDestroyAPIView):
    """
    Approved hosts can view, update and delete their own events.
    """

    serializer_class = EventSerializer
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated, IsApprovedEventHost]

    lookup_field = "slug"

    def get_queryset(self):
        return Event.objects.filter(
            host__user=self.request.user
        )
        
    def perform_update(self, serializer):
        serializer.save(
        host=self.request.user.event_host_profile
    )
        
    def perform_destroy(self, instance):
        if instance.bookings.exists():
            raise ValidationError({
                "detail": "This event cannot be deleted because booking records already exist."
            })

        instance.delete()
        
        
class EventHostApplicationView(generics.CreateAPIView):
    """
    Authenticated readers can apply to become event hosts.
    Approval is handled by administrators.
    """

    serializer_class = EventHostProfileSerializer
    permission_classes = [IsAuthenticated]
    authentication_classes = [TokenAuthentication]

    def create(self, request, *args, **kwargs):
        if EventHostProfile.objects.filter(user=request.user).exists():
            raise ValidationError(
                {"detail": "You have already submitted a host application."}
            )
        try:
            return super().create(request, *args, **kwargs)
        except IntegrityError:
            raise ValidationError(
                {"detail": "You have already submitted a host application."}
            )

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)
        
        
class MyEventHostProfileView(generics.RetrieveAPIView):
    """
    Return the logged-in user's event host profile.
    """

    serializer_class = EventHostProfileSerializer
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def get_object(self):
        from rest_framework.exceptions import NotFound

        try:
            return EventHostProfile.objects.get(
                user=self.request.user
            )
        except EventHostProfile.DoesNotExist:
            raise NotFound(
                "You have not submitted an event host application."
            )
            
            
class EventBookingCreateView(APIView):
    
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        serializer = EventBookingCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        now = timezone.now()

        with transaction.atomic():

            event = Event.objects.select_for_update().filter(
                id=data["event_id"],
                status=Event.EventStatus.PUBLISHED,
            ).first()

            if not event:
                return Response(
                    {"detail": "Event not found or not available."},
                    status=status.HTTP_404_NOT_FOUND,
                )
                
            if (
                event.event_type == Event.EventType.FREE
                and event.price != 0
            ):
                return Response(
                    {"detail": "Free event pricing is incorrectly configured."},
                    status=status.HTTP_409_CONFLICT,
                )

            if (
                event.event_type == Event.EventType.PAID
                and event.price <= 0
            ):
                return Response(
                    {"detail": "Paid event pricing is incorrectly configured."},
                    status=status.HTTP_409_CONFLICT,
                )

            if event.start_datetime <= now:
                return Response(
                    {"detail": "This event has already started."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if event.booking_start and now < event.booking_start:
                return Response(
                    {"detail": "Event bookings have not opened yet."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if event.booking_end and now > event.booking_end:
                return Response(
                    {"detail": "Event booking is closed."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            quantity = data["quantity"]

            reserved_bookings = EventBooking.objects.filter(
                event=event
            ).filter(
                Q(status=EventBooking.BookingStatus.CONFIRMED)
                | Q(
                    status=EventBooking.BookingStatus.PENDING,
                    expires_at__gt=now,
                )
            )

            reserved_seats = reserved_bookings.aggregate(
                total=Sum("quantity")
            )["total"] or 0

            # if event.capacity is not None:
    
            available_seats = max(event.capacity - reserved_seats, 0)

            if available_seats == 0:
                return Response(
                    {
                        "detail": "Booking is full. No seats are currently available.",
                        "booking_full": True,
                        "available_seats": 0,
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            if quantity > available_seats:
                return Response(
                    {
                        "detail": f"Only {available_seats} seat(s) are available.",
                        "booking_full": False,
                        "available_seats": available_seats,
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            total_amount = event.price * quantity

            is_free = (
                event.event_type == Event.EventType.FREE
            )

            booking_status = (
                EventBooking.BookingStatus.CONFIRMED
                if is_free
                else EventBooking.BookingStatus.PENDING
            )

            expires_at = (
                None if is_free
                else now + timedelta(minutes=15)
            )

            booking = EventBooking.objects.create(
                event=event,
                user=request.user,
                booking_reference=f"IKT-{uuid.uuid4().hex[:12].upper()}",
                booking_type=data["booking_type"],
                quantity=quantity,
                total_amount=total_amount,
                status=booking_status,
                expires_at=expires_at,
                attendee_details=data["attendees"],
            )

            tickets = []

            if is_free:
    
                for attendee in data["attendees"]:

                    ticket = EventTicket.objects.create(
                        booking=booking,
                        attendee_name=attendee["attendee_name"],
                        attendee_email=attendee["attendee_email"],
                        attendee_phone=attendee.get("attendee_phone", ""),
                        ticket_number=f"IKT-TKT-{uuid.uuid4().hex[:16].upper()}",
                    )

                    tickets.append({
                        "ticket_number": ticket.ticket_number,
                        "attendee_name": ticket.attendee_name,
                        "attendee_email": ticket.attendee_email,
                    })

                transaction.on_commit(
                    lambda booking_id=booking.id:
                        send_booking_confirmation_emails(booking_id)
                )
                
            else:
                transaction.on_commit(
                    lambda booking_id=booking.id:
                        send_booking_pending_emails(booking_id)
                )

        return Response(
            {
                "message": (
                    "Booking confirmed successfully."
                    if is_free
                    else "Booking created. Complete payment within 15 minutes."
                ),
                "booking_reference": booking.booking_reference,
                "event_title": event.title,
                "booking_type": booking.booking_type,
                "quantity": booking.quantity,
                "total_amount": str(booking.total_amount),
                "status": booking.status,
                "payment_required": not is_free,
                "expires_at": booking.expires_at,
                "tickets": tickets,
            },
            status=status.HTTP_201_CREATED,
        )
        


class MyEventBookingHistoryView(APIView):
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        bookings = (
            EventBooking.objects
            .filter(user=request.user)
            .select_related(
                "event",
                "event__host",
                "event__host__user",
                "event__category",
                "payment",
            )
            .prefetch_related(
                "event__languages",
                "tickets",
            )
            .order_by("-created_at")
        )

        serializer = MyEventBookingHistorySerializer(
            bookings,
            many=True,
            context={"request": request},
        )

        return Response(serializer.data)


def initiate_booking_refund(payment_id, amount_paise, booking_reference):

    # Step 1: Claim the refund request using a database lock.
    with transaction.atomic():

        payment = EventPayment.objects.select_for_update().get(
            id=payment_id
        )
        
        

        if not payment.razorpay_payment_id:
            raise ValueError(
                "Original Razorpay payment ID is missing."
            )

        if payment.amount != payment.booking.total_amount:
            raise ValueError(
                "Payment amount does not match the booking amount."
            )

        if amount_paise != int(payment.amount * 100):
            raise ValueError(
                "Refund amount does not match the original payment amount."
            )

        if booking_reference != payment.booking.booking_reference:
            raise ValueError(
                "Booking reference does not match the payment."
            )

        if payment.razorpay_refund_id:
            return {
                "status": "already_exists",
                "refund_id": payment.razorpay_refund_id,
                "refund_status": payment.razorpay_refund_status,
            }
            
        if payment.status != EventPayment.PaymentStatus.SUCCESS:
            raise ValueError(
            "Only successful payments can be refunded."
        )

        if payment.refund_processing_status != "not_started":
            return {
                "status": payment.refund_processing_status,
                "refund_id": None,
                "refund_status": payment.razorpay_refund_status,
            }

        payment.refund_processing_status = "processing"

        payment.save(update_fields=[
            "refund_processing_status",
            "updated_at",
        ])

    # Step 2: Call Razorpay outside the database transaction.
    try:
        refund_data = refund_razorpay_payment(
            payment.razorpay_payment_id,
            amount_paise,
            booking_reference,
        )

    except Exception:
        # The request outcome may be unknown.
        # Never automatically submit another refund.
        with transaction.atomic():

            payment = EventPayment.objects.select_for_update().get(
                id=payment_id
            )

            if payment.refund_processing_status == "processing":
                payment.refund_processing_status = "uncertain"

                payment.save(update_fields=[
                    "refund_processing_status",
                    "updated_at",
                ])

        raise

    # Step 3: Save the Razorpay refund response.
    try:
        with transaction.atomic():
            payment = EventPayment.objects.select_for_update().get(
                id=payment_id
            )

            refund_id = refund_data["id"]
            refund_status = refund_data.get("status", "pending")

            if (
                payment.razorpay_refund_id
                and payment.razorpay_refund_id != refund_id
            ):
                raise ValueError(
                    "A different refund is already linked to this payment."
                )

            payment.razorpay_refund_id = refund_id

            if payment.refund_processing_status not in [
                "completed",
                "failed",
            ]:
                payment.razorpay_refund_status = refund_status

                if refund_status == "processed":
                    payment.refund_processing_status = "completed"
                elif refund_status == "failed":
                    payment.refund_processing_status = "failed"
                else:
                    payment.refund_processing_status = "processing"

            if payment.refund_processing_status == "completed":
                payment.status = EventPayment.PaymentStatus.REFUNDED

            payment.save(update_fields=[
                "razorpay_refund_id",
                "razorpay_refund_status",
                "refund_processing_status",
                "status",
                "updated_at",
            ])

    except Exception:
        with transaction.atomic():
            payment = EventPayment.objects.select_for_update().get(
                id=payment_id
            )

            if payment.refund_processing_status == "processing":
                payment.refund_processing_status = "uncertain"
                payment.save(update_fields=[
                    "refund_processing_status",
                    "updated_at",
                ])

        raise

    return {
        "status": "created",
        "refund_id": refund_id,
        "refund_status": refund_status,
    }
    
class AdminRefundReconciliationView(APIView):
    
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAdminUser]

    def post(self, request, payment_id):

        try:
            result = reconcile_booking_refund(payment_id)

        except EventPayment.DoesNotExist:
            return Response(
                {"detail": "Payment record not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        except ValueError as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_409_CONFLICT,
            )
        
        except (
            BadRequestError,
            GatewayError,
            ServerError,
            requests.exceptions.RequestException,
        ) as exc:
            return Response(
                {
                    "detail": "Unable to reconcile the refund with Razorpay. Please try again later.",
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )

        return Response(result, status=status.HTTP_200_OK)

def reconcile_booking_refund(payment_id):
    payment = EventPayment.objects.select_related(
    "booking"
    ).get(id=payment_id)

    recovery_threshold = timezone.now() - timedelta(minutes=15)

    if payment.refund_processing_status not in [
        "uncertain",
        "processing",
    ]:
        return {
            "status": "not_required",
            "message": "This refund does not require reconciliation.",
        }

    if (
        payment.refund_processing_status == "processing"
        and payment.updated_at >= recovery_threshold
    ):
        return {
            "status": "processing",
            "message": "Refund processing is still within its recovery window.",
        }

    if payment.refund_processing_status == "processing":
        with transaction.atomic():
            payment = EventPayment.objects.select_for_update().get(
                id=payment_id
            )

            if (
                payment.refund_processing_status == "processing"
                and payment.updated_at < recovery_threshold
            ):
                payment.refund_processing_status = "uncertain"
                payment.save(
                    update_fields=[
                        "refund_processing_status",
                        "updated_at",
                    ]
                )

    payment.refresh_from_db()

    if not payment.razorpay_payment_id:
        raise ValueError("Original Razorpay payment ID is missing.")

    client = get_razorpay_client()

    refunds = []
    skip = 0
    batch_size = 100

    while True:
        response = client.payment.fetch_multiple_refund(
            payment.razorpay_payment_id,
            {
                "count": batch_size,
                "skip": skip,
            },
        )

        batch = response.get("items", [])
        refunds.extend(batch)

        if not batch or len(batch) < batch_size:
            break

        skip += len(batch)

    matching_refunds = [
        refund for refund in refunds
        if (refund.get("notes") or {}).get("booking_reference")
        == payment.booking.booking_reference
    ]

    if len(matching_refunds) == 0:
        return {
            "status": "uncertain",
            "message": "No matching refund was found. Manual reconciliation is required.",
        }

    if len(matching_refunds) > 1:
        raise ValueError(
            "Multiple matching refunds were found. Manual reconciliation is required."
        )

    refund_data = matching_refunds[0]

    if (
        refund_data.get("payment_id")
        != payment.razorpay_payment_id
        or refund_data.get("amount")
        != int(payment.amount * 100)
        or refund_data.get("currency") != "INR"
    ):
        raise ValueError("Refund details do not match the original payment.")

    refund_event_type = {
        "pending": "refund.created",
        "processed": "refund.processed",
        "failed": "refund.failed",
    }.get(refund_data.get("status"))

    if not refund_event_type:
        raise ValueError(
            "Unexpected Razorpay refund status. Manual reconciliation is required."
        )

    process_refund_webhook(
        refund_data,
        refund_event_type,
    )

    payment.refresh_from_db()

    return {
        "status": payment.refund_processing_status,
        "refund_id": payment.razorpay_refund_id,
        "refund_status": payment.razorpay_refund_status,
    }   
   
    

class CreateRazorpayOrderView(APIView):

    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        booking_reference = request.data.get("booking_reference")

        if not booking_reference:
            return Response(
                {"detail": "Booking reference is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            # --------------------------------------------------
            # PHASE 1: Validate and claim order creation.
            # Lock order: Event -> Booking -> Payment.
            # --------------------------------------------------

            with transaction.atomic():

                booking_event = EventBooking.objects.filter(
                    booking_reference=booking_reference,
                    user=request.user,
                ).values("event_id").first()

                if not booking_event:
                    return Response(
                        {"detail": "Booking not found."},
                        status=status.HTTP_404_NOT_FOUND,
                    )

                event = Event.objects.select_for_update().filter(
                    id=booking_event["event_id"]
                ).first()

                if not event:
                    return Response(
                        {"detail": "Event not found."},
                        status=status.HTTP_404_NOT_FOUND,
                    )

                booking = EventBooking.objects.select_for_update().filter(
                    booking_reference=booking_reference,
                    user=request.user,
                ).first()

                if not booking:
                    return Response(
                        {"detail": "Booking not found."},
                        status=status.HTTP_404_NOT_FOUND,
                    )

                if booking.event_id != event.id:
                    return Response(
                        {"detail": "The booking event has changed. Please retry."},
                        status=status.HTTP_409_CONFLICT,
                    )

                if booking.status != EventBooking.BookingStatus.PENDING:
                    return Response(
                        {"detail": "This booking is not awaiting payment."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                if (
                    booking.expires_at
                    and booking.expires_at <= timezone.now()
                ):
                    booking.status = EventBooking.BookingStatus.FAILED
                    booking.save(update_fields=["status", "updated_at"])

                    return Response(
                        {"detail": "The booking has expired. Please book again."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                if booking.total_amount <= 0:
                    return Response(
                        {"detail": "Payment is not required for this booking."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                payment, _ = EventPayment.objects.get_or_create(
                    booking=booking,
                    defaults={
                        "amount": booking.total_amount,
                        "status": EventPayment.PaymentStatus.CREATED,
                    },
                )

                payment = EventPayment.objects.select_for_update().get(
                    id=payment.id
                )

                if payment.status in [
                    EventPayment.PaymentStatus.SUCCESS,
                    EventPayment.PaymentStatus.REFUNDED,
                ]:
                    return Response(
                        {"detail": "This payment has already been processed."},
                        status=status.HTTP_409_CONFLICT,
                    )

                if payment.amount != booking.total_amount:
                    return Response(
                        {"detail": "Payment amount does not match the booking amount."},
                        status=status.HTTP_409_CONFLICT,
                    )

                # An order already exists. Return it instead of creating another.
                if payment.razorpay_order_id:
                    return Response({
                        "key_id": settings.RAZORPAY_KEY_ID,
                        "order_id": payment.razorpay_order_id,
                        "amount": int(payment.amount * 100),
                        "currency": "INR",
                        "booking_reference": booking.booking_reference,
                        "event_title": event.title,
                    })

                # Check whether another request is currently creating an order.
                if payment.order_creation_status == "creating":

                    creation_started_at = payment.order_creation_started_at

                    if (
                        creation_started_at
                        and timezone.now() - creation_started_at
                        < timedelta(seconds=60)
                    ):
                        return Response(
                            {
                                "detail": (
                                    "Order creation is still in progress. "
                                    "Please retry shortly."
                                )
                            },
                            status=status.HTTP_409_CONFLICT,
                        )

                    # The previous attempt is stale.
                    # Reconcile it instead of blindly creating another order.
                    payment.order_creation_status = "uncertain"
                    payment.order_creation_started_at = None

                    payment.save(
                        update_fields=[
                            "order_creation_status",
                            "order_creation_started_at",
                            "updated_at",
                        ]
                    )

                should_create_order = (
                    payment.order_creation_status == "not_started"
                )

                if should_create_order:

                    payment.order_creation_status = "creating"
                    payment.order_creation_started_at = timezone.now()

                    payment.save(
                        update_fields=[
                            "order_creation_status",
                            "order_creation_started_at",
                            "updated_at",
                        ]
                    )

                event_title = event.title
                amount_paise = int(booking.total_amount * 100)

            # --------------------------------------------------
            # PHASE 2: Reconcile an uncertain previous attempt.
            # Never blindly create another order.
            # --------------------------------------------------

            if not should_create_order:

                client = get_razorpay_client()

                orders_response = client.order.all({
                    "receipt": booking_reference,
                    "count": 100,
                })

                matching_orders = [
                    order
                    for order in orders_response.get("items", [])
                    if order.get("id")
                    and order.get("receipt") == booking_reference
                    and order.get("amount") == amount_paise
                    and order.get("currency") == "INR"
                ]

                # Do not arbitrarily select an order if zero or multiple
                # matching orders are returned.
                # if len(matching_orders) == 0:
                if len(matching_orders) == 0:
                    return Response(
                    {
                        "detail": (
                            "Unable to confirm the previous Razorpay "
                            "order creation. Please contact support."
                        )
                    },
                    status=status.HTTP_409_CONFLICT,
                )

                if len(matching_orders) > 1:
                    return Response(
                    {
                        "detail": (
                            "Multiple orders were found for this booking. "
                            "Please contact support."
                        )
                    },
                    status=status.HTTP_409_CONFLICT,
                )

                recovered_order = matching_orders[0]

                with transaction.atomic():

                    event = Event.objects.select_for_update().get(
                        id=booking.event_id
                    )

                    locked_booking = EventBooking.objects.select_for_update().get(
                        id=booking.id,
                        user=request.user,
                    )

                    payment = EventPayment.objects.select_for_update().get(
                        id=payment.id
                    )

                    if payment.status in [
                        EventPayment.PaymentStatus.SUCCESS,
                        EventPayment.PaymentStatus.REFUNDED,
                    ]:
                        return Response(
                            {"detail": "This payment has already been processed."},
                            status=status.HTTP_409_CONFLICT,
                        )

                    if locked_booking.event_id != event.id:
                        return Response(
                            {"detail": "The booking event has changed. Please retry."},
                            status=status.HTTP_409_CONFLICT,
                        )

                    if locked_booking.status != EventBooking.BookingStatus.PENDING:
                        return Response(
                            {"detail": "The booking is no longer eligible for payment."},
                            status=status.HTTP_409_CONFLICT,
                        )

                    if (
                        locked_booking.expires_at
                        and locked_booking.expires_at <= timezone.now()
                    ):
                        locked_booking.status = EventBooking.BookingStatus.FAILED
                        locked_booking.save(
                            update_fields=["status", "updated_at"]
                        )

                        return Response(
                            {"detail": "The booking has expired. Please book again."},
                            status=status.HTTP_409_CONFLICT,
                        )

                    if locked_booking.total_amount != payment.amount:
                        return Response(
                            {"detail": "Payment amount does not match the booking amount."},
                            status=status.HTTP_409_CONFLICT,
                        )

                    # Another request may have recovered and saved the order
                    # while this request was waiting for the database lock.
                    if payment.razorpay_order_id:
                        recovered_order_id = payment.razorpay_order_id

                    else:
                        payment.razorpay_order_id = recovered_order["id"]
                        payment.order_creation_status = "created"
                        payment.order_creation_started_at = None

                        payment.save(
                            update_fields=[
                                "razorpay_order_id",
                                "order_creation_status",
                                "order_creation_started_at",
                                "updated_at",
                            ]
                        )

                        recovered_order_id = recovered_order["id"]

                return Response({
                    "key_id": settings.RAZORPAY_KEY_ID,
                    "order_id": recovered_order_id,
                    "amount": amount_paise,
                    "currency": "INR",
                    "booking_reference": booking_reference,
                    "event_title": event_title,
                })

            # --------------------------------------------------
            # PHASE 3: Create a new Razorpay order.
            # Do NOT hold database locks during the API call.
            # --------------------------------------------------

            client = get_razorpay_client()
            try:

                order = client.order.create({
                    "amount": amount_paise,
                    "currency": "INR",
                    "receipt": booking_reference,
                    "notes": {
                        "booking_reference": booking_reference,
                        "event_title": event_title,
                    },
                })

                if (
                    not order.get("id")
                    or order.get("amount") != amount_paise
                    or order.get("currency") != "INR"
                ):
                    raise ValueError("Unexpected Razorpay order response.")

            except Exception:

                # The remote request may have succeeded even if the response
                # was lost. Mark it uncertain; never blindly retry creation.
                with transaction.atomic():

                    payment = EventPayment.objects.select_for_update().get(
                        id=payment.id
                    )

                    if not payment.razorpay_order_id:
                        payment.order_creation_status = "uncertain"
                        payment.order_creation_started_at = None

                        payment.save(
                            update_fields=[
                                "order_creation_status",
                                "order_creation_started_at",
                                "updated_at",
                            ]
                        )

                return Response(
                    {
                        "detail": (
                            "The order creation result could not be confirmed. "
                            "Please retry shortly."
                        )
                    },
                    status=status.HTTP_502_BAD_GATEWAY,
                )

            # --------------------------------------------------
            # PHASE 4: Persist the confirmed Razorpay order.
            # Lock order: Event -> Booking -> Payment.
            # --------------------------------------------------

            with transaction.atomic():

                event = Event.objects.select_for_update().get(
                    id=booking.event_id
                )

                locked_booking = EventBooking.objects.select_for_update().get(
                    id=booking.id,
                    user=request.user,
                )

                payment = EventPayment.objects.select_for_update().get(
                    id=payment.id
                )

                if payment.status in [
                    EventPayment.PaymentStatus.SUCCESS,
                    EventPayment.PaymentStatus.REFUNDED,
                ]:
                    return Response(
                        {"detail": "This payment has already been processed."},
                        status=status.HTTP_409_CONFLICT,
                    )

                # The remote order exists, but its booking/event association
                # must still be checked before saving it.
                if locked_booking.event_id != event.id:

                    payment.order_creation_status = "uncertain"
                    payment.order_creation_started_at = None

                    payment.save(
                        update_fields=[
                            "order_creation_status",
                            "order_creation_started_at",
                            "updated_at",
                        ]
                    )

                    return Response(
                        {"detail": "The booking event has changed. Please retry."},
                        status=status.HTTP_409_CONFLICT,
                    )

                if locked_booking.status != EventBooking.BookingStatus.PENDING:

                    payment.order_creation_status = "uncertain"
                    payment.order_creation_started_at = None

                    payment.save(
                        update_fields=[
                            "order_creation_status",
                            "order_creation_started_at",
                            "updated_at",
                        ]
                    )

                    return Response(
                        {
                            "detail": (
                                "The booking is no longer eligible for payment. "
                                "The created order requires reconciliation."
                            )
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

                if (
                    locked_booking.expires_at
                    and locked_booking.expires_at <= timezone.now()
                ):

                    locked_booking.status = EventBooking.BookingStatus.FAILED
                    locked_booking.save(
                        update_fields=["status", "updated_at"]
                    )

                    payment.order_creation_status = "uncertain"
                    payment.order_creation_started_at = None

                    payment.save(
                        update_fields=[
                            "order_creation_status",
                            "order_creation_started_at",
                            "updated_at",
                        ]
                    )

                    return Response(
                        {
                            "detail": (
                                "The booking has expired. "
                                "The created order requires reconciliation."
                            )
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

                if locked_booking.total_amount != payment.amount:

                    payment.order_creation_status = "uncertain"
                    payment.order_creation_started_at = None

                    payment.save(
                        update_fields=[
                            "order_creation_status",
                            "order_creation_started_at",
                            "updated_at",
                        ]
                    )

                    return Response(
                        {"detail": "Payment amount does not match the booking amount."},
                        status=status.HTTP_409_CONFLICT,
                    )

                # A concurrent request or webhook may already have saved
                # the order ID. Never overwrite it.
                if payment.razorpay_order_id:
                    saved_order_id = payment.razorpay_order_id

                else:
                    payment.razorpay_order_id = order["id"]
                    payment.order_creation_status = "created"
                    payment.order_creation_started_at = None

                    payment.save(
                        update_fields=[
                            "razorpay_order_id",
                            "order_creation_status",
                            "order_creation_started_at",
                            "updated_at",
                        ]
                    )

                    saved_order_id = order["id"]

            return Response(
                {
                    "key_id": settings.RAZORPAY_KEY_ID,
                    "order_id": saved_order_id,
                    "amount": amount_paise,
                    "currency": "INR",
                    "booking_reference": booking_reference,
                    "event_title": event_title,
                },
                status=status.HTTP_201_CREATED,
            )

        except Exception:
            logger.exception("Order creation failed for booking %s", booking_reference)
            return Response(
                {"detail": "Unable to process the payment order. Please try again."},
                status=status.HTTP_502_BAD_GATEWAY,
            )




def ensure_booking_tickets(booking):

    with transaction.atomic():

        booking = EventBooking.objects.select_for_update().get(
            id=booking.id
        )

        existing_count = EventTicket.objects.filter(
            booking=booking
        ).count()

        if existing_count == booking.quantity:
            return

        if existing_count > booking.quantity:
            raise ValueError(
                "Booking has more tickets than its quantity."
            )

        attendees = booking.attendee_details

        if not isinstance(attendees, list):
            raise ValueError("Invalid booking attendee details.")

        if len(attendees) != booking.quantity:
            raise ValueError(
                "Attendee count does not match booking quantity."
            )

        for attendee in attendees[existing_count:]:

            EventTicket.objects.create(
                booking=booking,
                attendee_name=attendee["attendee_name"],
                attendee_email=attendee["attendee_email"],
                attendee_phone=attendee.get("attendee_phone", ""),
                ticket_number=f"IKT-TKT-{uuid.uuid4().hex[:16].upper()}",
            )

        

class VerifyRazorpayPaymentView(APIView):

    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        booking_reference = request.data.get("booking_reference")
        razorpay_order_id = request.data.get("razorpay_order_id")
        razorpay_payment_id = request.data.get("razorpay_payment_id")
        razorpay_signature = request.data.get("razorpay_signature")

        if not all([
            booking_reference,
            razorpay_order_id,
            razorpay_payment_id,
            razorpay_signature,
        ]):
            return Response(
                {"detail": "All payment details are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Find the booking belonging to the authenticated user.
        booking = EventBooking.objects.filter(
            booking_reference=booking_reference,
            user=request.user,
        ).first()

        if not booking:
            return Response(
                {"detail": "Booking not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        # Only accept the order already stored against this booking.
        payment = EventPayment.objects.filter(
            booking=booking,
            razorpay_order_id=razorpay_order_id,
        ).first()

        if not payment:
            return Response(
                {"detail": "Payment order not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        server_order_id = payment.razorpay_order_id
        expected_amount = int(booking.total_amount * 100)

        try:
            client = get_razorpay_client()
        except Exception:
            logger.exception(
                "Unable to initialize Razorpay client. Booking: %s",
                booking_reference,
            )
            return Response(
                {"detail": "Unable to connect to the payment service."},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        # 1. Verify the signature using the server-stored order ID.
        try:
            client.utility.verify_payment_signature({
                "razorpay_order_id": server_order_id,
                "razorpay_payment_id": razorpay_payment_id,
                "razorpay_signature": razorpay_signature,
            })
        except Exception:
            logger.warning(
                "Invalid Razorpay payment signature. Booking: %s",
                booking_reference,
            )
            return Response(
                {"detail": "Invalid payment signature."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 2. Fetch the payment and order directly from Razorpay.
        try:
            razorpay_payment = client.payment.fetch(
                razorpay_payment_id
            )

            razorpay_order = client.order.fetch(
                server_order_id
            )
        except Exception:
            logger.exception(
                "Unable to fetch payment/order from Razorpay. Booking: %s",
                booking_reference,
            )
            return Response(
                {"detail": "Unable to verify payment with Razorpay."},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        # 3. Verify the payment details returned by Razorpay.
        if (
            razorpay_payment.get("id") != razorpay_payment_id
            or razorpay_payment.get("order_id") != server_order_id
            or razorpay_payment.get("amount") != expected_amount
            or razorpay_payment.get("currency") != "INR"
            or razorpay_payment.get("status") != "captured"
        ):
            return Response(
                {"detail": "Payment is not successfully captured."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 4. Verify the Razorpay order is fully paid.
        if (
            razorpay_order.get("id") != server_order_id
            or razorpay_order.get("amount") != expected_amount
            or razorpay_order.get("currency") != "INR"
            or razorpay_order.get("status") != "paid"
            or razorpay_order.get("amount_paid") != expected_amount
            or razorpay_order.get("amount_due") != 0
        ):
            return Response(
                {"detail": "Razorpay order is not fully paid."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        refund_required = False

        # 5. Lock records in the consistent order:
        # Event → Booking → Payment.
        with transaction.atomic():

            event = Event.objects.select_for_update().get(
                id=booking.event_id
            )

            booking = EventBooking.objects.select_for_update().get(
                id=booking.id
            )

            payment = EventPayment.objects.select_for_update().get(
                id=payment.id
            )

            booking.event = event

            # Make sure the stored order has not changed.
            if payment.razorpay_order_id != server_order_id:
                return Response(
                    {"detail": "Payment order does not match this booking."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # Never link a different payment to an existing order.
            if (
                payment.razorpay_payment_id
                and payment.razorpay_payment_id != razorpay_payment_id
            ):
                return Response(
                    {
                        "detail": (
                            "A different payment is already linked to this order."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # A refunded payment must never be changed back to success.
            if payment.status == EventPayment.PaymentStatus.REFUNDED:
                return Response(
                    {"detail": "This payment has already been refunded."},
                    status=status.HTTP_409_CONFLICT,
                )

            # Idempotent response for an already completed verification.
            if (
                booking.status == EventBooking.BookingStatus.CONFIRMED
                and payment.status == EventPayment.PaymentStatus.SUCCESS
                and payment.razorpay_payment_id == razorpay_payment_id
            ):
                ensure_booking_tickets(booking)

                transaction.on_commit(
                    lambda booking_id=booking.id:
                        send_payment_success_emails(booking_id)
                )
                
                return Response({
                    "message": "Payment already verified.",
                    "booking_reference": booking.booking_reference,
                    "status": booking.status,
                    "payment_status": payment.status,
                })

            # Razorpay has confirmed that this payment was captured.
            payment.razorpay_payment_id = razorpay_payment_id
            payment.razorpay_signature = razorpay_signature
            payment.status = EventPayment.PaymentStatus.SUCCESS

            payment.save(update_fields=[
                "razorpay_payment_id",
                "razorpay_signature",
                "status",
                "updated_at",
            ])

            # A confirmed booking must not be refunded just because
            # this verification request was repeated or delayed.
            if booking.status == EventBooking.BookingStatus.CONFIRMED:

                ensure_booking_tickets(booking)
                
                transaction.on_commit(
                    lambda booking_id=booking.id:
                        send_payment_success_emails(booking_id)
                )

            elif (
                booking.status == EventBooking.BookingStatus.PENDING
                and can_confirm_paid_booking(booking)
            ):

                booking.status = EventBooking.BookingStatus.CONFIRMED
                booking.expires_at = None

                booking.save(update_fields=[
                    "status",
                    "expires_at",
                    "updated_at",
                ])

                ensure_booking_tickets(booking)
                
                transaction.on_commit(
                    lambda booking_id=booking.id:
                        send_payment_success_emails(booking_id)
                )

            else:
                # Payment was captured, but this booking cannot
                # be confirmed. A refund must be initiated.
                booking.status = EventBooking.BookingStatus.FAILED
                booking.expires_at = None

                booking.save(update_fields=[
                    "status",
                    "expires_at",
                    "updated_at",
                ])

                refund_required = True

        # 6. Initiate the refund only after the database transaction.
        if refund_required:

            try:
                initiate_booking_refund(
                    payment.id,
                    expected_amount,
                    booking.booking_reference,
                )
            except Exception:
                logger.exception(
                    "Refund initiation requires reconciliation. "
                    "Booking reference: %s",
                    booking.booking_reference,
                )

            payment.refresh_from_db()

            return Response(
                {
                    "message": (
                        "Payment was captured, but booking could not "
                        "be confirmed. Refund processing has been "
                        "initiated or requires reconciliation."
                    ),
                    "booking_reference": booking.booking_reference,
                    "status": booking.status,
                    "payment_status": payment.status,
                    "refund_processing_status": (
                        payment.refund_processing_status
                    ),
                },
                status=status.HTTP_409_CONFLICT,
            )

        payment.refresh_from_db()
        booking.refresh_from_db()

        return Response({
            "message": "Payment verified and booking confirmed.",
            "booking_reference": booking.booking_reference,
            "status": booking.status,
            "payment_status": payment.status,
        })


        
        
def can_confirm_paid_booking(booking):
    now = timezone.now()
    event = booking.event

    # The payment must arrive before the booking hold expires.
    if booking.expires_at and booking.expires_at <= now:
        return False

    # Do not confirm bookings for unavailable or already-started events.
    if (
        event.status != Event.EventStatus.PUBLISHED
        or event.start_datetime <= now
    ):
        return False

    # No capacity limit means there is no seat-capacity restriction.
    if event.capacity is None:
        return True

    other_bookings = EventBooking.objects.filter(
        event=event
    ).exclude(
        id=booking.id
    ).filter(
        Q(status=EventBooking.BookingStatus.CONFIRMED)
        | Q(
            status=EventBooking.BookingStatus.PENDING,
            expires_at__gt=now,
        )
    )

    reserved_seats = (
        other_bookings.aggregate(total=Sum("quantity"))["total"] or 0
    )

    return reserved_seats + booking.quantity <= event.capacity
        
        

def process_captured_webhook_payment(payment_data):
    razorpay_order_id = payment_data.get("order_id")
    razorpay_payment_id = payment_data.get("id")

    if not razorpay_order_id or not razorpay_payment_id:
        raise ValueError("Webhook payment details are incomplete.")

    payment = EventPayment.objects.filter(
        razorpay_order_id=razorpay_order_id
    ).select_related("booking").first()

    if not payment:
        logger.warning("Ignoring captured webhook for unknown order %s", razorpay_order_id)
        return
    
    if payment.amount != payment.booking.total_amount:
        raise ValueError(
            "Payment amount does not match the booking amount."
        )

    booking_id = payment.booking_id
    expected_amount = int(payment.booking.total_amount * 100)

    if (
        payment_data.get("amount") != expected_amount
        or payment_data.get("currency") != "INR"
        or payment_data.get("status") != "captured"
    ):
        raise ValueError("Captured payment details do not match the booking.")

    refund_required = False

    event_id = payment.booking.event_id

    with transaction.atomic():

        # Lock records in a consistent order:
        # Event → Booking → Payment.
        event = Event.objects.select_for_update().get(
            id=event_id
        )

        booking = EventBooking.objects.select_for_update().get(
            id=booking_id
        )

        payment = EventPayment.objects.select_for_update().get(
            id=payment.id
        )

        if payment.amount != booking.total_amount:
            raise ValueError(
                "Payment amount does not match the booking amount."
            )

        expected_amount = int(booking.total_amount * 100)

        if (
            payment_data.get("amount") != expected_amount
            or payment_data.get("currency") != "INR"
            or payment_data.get("status") != "captured"
        ):
            raise ValueError(
                "Captured payment details do not match the booking."
            )

        if (
            payment.razorpay_payment_id
            and payment.razorpay_payment_id != razorpay_payment_id
        ):
            raise ValueError(
                "A different payment is already linked to this order."
            )
        
        if payment.status == EventPayment.PaymentStatus.REFUNDED:
            return

        # if (
        #     payment.status == EventPayment.PaymentStatus.SUCCESS
        #     and booking.status == EventBooking.BookingStatus.FAILED
        # ):
        #     return
        
        # A previously confirmed booking must not generate duplicate tickets.
        if (
            booking.status == EventBooking.BookingStatus.CONFIRMED
            and payment.status == EventPayment.PaymentStatus.SUCCESS
        ):
            ensure_booking_tickets(booking)
            
            transaction.on_commit(
                lambda booking_id=booking.id:
                    send_payment_success_emails(booking_id)
            )
            
            return

        payment.razorpay_payment_id = razorpay_payment_id
        payment.status = EventPayment.PaymentStatus.SUCCESS
        payment.save(update_fields=[
            "razorpay_payment_id",
            "status",
            "updated_at",
        ])

        if (
            booking.status != EventBooking.BookingStatus.PENDING
            or not can_confirm_paid_booking(booking)
        ):
            booking.status = EventBooking.BookingStatus.FAILED
            booking.expires_at = None
            booking.save(update_fields=[
                "status",
                "expires_at",
                "updated_at",
            ])

            refund_required = True

        else:
            booking.status = EventBooking.BookingStatus.CONFIRMED
            booking.expires_at = None
            booking.save(update_fields=[
                "status",
                "expires_at",
                "updated_at",
            ])

            ensure_booking_tickets(booking)
            transaction.on_commit(
                lambda booking_id=booking.id:
                    send_payment_success_emails(booking_id)
            )

    if refund_required:
        initiate_booking_refund(
        payment.id,
        expected_amount,
        booking.booking_reference,
    )
        
        
def process_failed_webhook_payment(payment_data):
    razorpay_payment_id = payment_data.get("id")
    razorpay_order_id = payment_data.get("order_id")

    if not razorpay_payment_id:
        raise ValueError("Failed payment is missing its payment ID.")

    if payment_data.get("status") != "failed":
        raise ValueError("Invalid payment status in failed payment webhook.")

    if not razorpay_order_id:
        raise ValueError("Failed payment is missing its order ID.")

    with transaction.atomic():
        payment = EventPayment.objects.select_for_update().filter(
            razorpay_order_id=razorpay_order_id
        ).first()

        if not payment:
            # Not one of our orders. Ignore it so Razorpay stops retrying.
            logger.warning("Ignoring failed webhook for unknown order %s", razorpay_order_id)
            return

        # Never downgrade a successful or refunded payment.
        # This check must come BEFORE the payment-ID comparison.
        if payment.status in [
            EventPayment.PaymentStatus.SUCCESS,
            EventPayment.PaymentStatus.REFUNDED,
        ]:
            return

        if payment.refund_processing_status in ["processing", "uncertain", "completed"]:
            return

        if (
            payment.razorpay_payment_id
            and payment.razorpay_payment_id != razorpay_payment_id
        ):
            # An older failed attempt; the order may still be paid by another attempt.
            return

        payment.status = EventPayment.PaymentStatus.FAILED
        payment.save(update_fields=["status", "updated_at"])
        
        transaction.on_commit(
            lambda booking_id=payment.booking_id:
                send_payment_failed_emails(booking_id)
        )



def process_refund_webhook(refund_data, event_type):
    refund_id = refund_data.get("id")
    razorpay_payment_id = refund_data.get("payment_id")

    if not refund_id or not razorpay_payment_id:
        raise ValueError("Refund details are incomplete.")

    if event_type not in [
        "refund.created",
        "refund.processed",
        "refund.failed",
    ]:
        raise ValueError("Unsupported refund event type.")

    with transaction.atomic():

        payment = EventPayment.objects.select_for_update().filter(
            razorpay_payment_id=razorpay_payment_id
        ).first()
        
        if not payment:
            logger.warning("Ignoring refund webhook for unknown payment %s", razorpay_payment_id)
            return
        
        if payment.amount != payment.booking.total_amount:
            raise ValueError(
            "Payment amount does not match the booking amount."
        )

            
        expected_refund_amount = int(
            payment.amount * 100
        )

        if refund_data.get("amount") != expected_refund_amount:
            raise ValueError(
                "Refund amount does not match the original payment amount."
            )
            
        if refund_data.get("currency") != "INR":
            raise ValueError(
            "Refund currency does not match the booking currency."
        )
            
        refund_notes = refund_data.get("notes") or {}

        if (
            refund_notes.get("booking_reference")
            != payment.booking.booking_reference
        ):
            raise ValueError(
                "Refund booking reference does not match the payment."
            )
        
        expected_statuses = {
            "refund.created": ["pending"],
            "refund.processed": ["processed"],
            "refund.failed": ["failed"],
        }

        if refund_data.get("status") not in expected_statuses[event_type]:
            raise ValueError(
                "Refund status does not match the webhook event type."
            )
            
        if payment.status not in [
            EventPayment.PaymentStatus.SUCCESS,
            EventPayment.PaymentStatus.REFUNDED,
        ]:
            raise ValueError(
                "Refund cannot be processed for an unsuccessful payment."
            )

        # This model currently supports one refund per payment.
        if (
            payment.razorpay_refund_id
            and payment.razorpay_refund_id != refund_id
        ):
            raise ValueError(
                "A different refund is already linked to this payment."
            )

        current_refund_status = payment.razorpay_refund_status

        # Do not downgrade a processed refund.
        if current_refund_status == "processed":
            return

        if (
            current_refund_status == "failed"
            and event_type == "refund.created"
        ):
            return

        if event_type == "refund.created":
    
            payment.razorpay_refund_id = refund_id

            if current_refund_status != "failed":
                payment.razorpay_refund_status = (
                    refund_data.get("status") or "pending"
                )
                payment.refund_processing_status = "processing"

        elif event_type == "refund.processed":

            payment.razorpay_refund_id = refund_id
            payment.razorpay_refund_status = "processed"
            payment.refund_processing_status = "completed"
            payment.status = EventPayment.PaymentStatus.REFUNDED

        elif event_type == "refund.failed":

            payment.razorpay_refund_id = refund_id
            payment.razorpay_refund_status = "failed"
            payment.refund_processing_status = "failed"

            # The original payment was captured.
            # A failed refund does not undo that capture.

        payment.save(update_fields=[
            "razorpay_refund_id",
            "razorpay_refund_status",
            "refund_processing_status",
            "status",
            "updated_at",
        ])
        
        if event_type == "refund.processed":
            transaction.on_commit(
                lambda booking_id=payment.booking_id:
                    send_refund_completed_emails(booking_id)
            )
            
                    
def get_webhook_entity(payload, resource):
    payload_data = payload.get("payload")

    if not isinstance(payload_data, dict):
        raise ValueError("Invalid webhook payload structure.")

    resource_data = payload_data.get(resource)

    if not isinstance(resource_data, dict):
        raise ValueError("Invalid webhook resource.")

    entity = resource_data.get("entity")

    if not isinstance(entity, dict):
        raise ValueError("Invalid webhook entity.")

    return entity


class RazorpayWebhookView(APIView):

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):

        webhook_secret = settings.RAZORPAY_WEBHOOK_SECRET

        if not webhook_secret:
            return Response(
                {"detail": "Webhook secret is not configured."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        signature = request.headers.get("X-Razorpay-Signature")

        if not signature:
            return Response(
                {"detail": "Missing webhook signature."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        expected_signature = hmac.new(
            webhook_secret.encode("utf-8"),
            request.body,
            hashlib.sha256,
        ).hexdigest()

        if not hmac.compare_digest(expected_signature, signature):
            return Response(
                {"detail": "Invalid webhook signature."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            payload = json.loads(request.body)
        except (ValueError, TypeError):
            return Response(
                {"detail": "Invalid webhook payload."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not isinstance(payload, dict):
            return Response(
                {"detail": "Webhook payload must be a JSON object."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        event_id = request.headers.get("X-Razorpay-Event-Id")
        event_type = payload.get("event")
        
        if (
            not isinstance(event_id, str)
            or not event_id.strip()
            or not isinstance(event_type, str)
            or not event_type.strip()
        ):
            return Response(
                {"detail": "Invalid webhook event details."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if len(event_id) > 150 or len(event_type) > 100:
            return Response(
                {"detail": "Webhook event details are invalid."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        supported_events = [
            "payment.captured",
            "payment.failed",
            "refund.created",
            "refund.processed",
            "refund.failed",
        ]

        if event_type not in supported_events:
            return Response({
                "message": "Webhook event is not handled.",
                "event": event_type,
            })

        try:
            with transaction.atomic():

                webhook_event, _ = (
                    EventWebhookEvent.objects.get_or_create(
                        event_id=event_id,
                        defaults={
                            "event_type": event_type,
                            "payload": payload,
                            "processing_status": "pending",
                        },
                    )
                )

                webhook_event = (
                    EventWebhookEvent.objects
                    .select_for_update()
                    .get(pk=webhook_event.pk)
                )
                
                if (
                    webhook_event.event_type != event_type
                    or webhook_event.payload != payload
                ):
                    return Response(
                        {"detail": "Webhook event ID conflicts with an existing event."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                if webhook_event.processing_status == "processed":
                    return Response({
                        "message": "Webhook event already processed."
                    })

                if webhook_event.processing_status == "processing":
    
                    recovery_threshold = timezone.now() - timedelta(minutes=15)

                    processing_started_at = (
                        webhook_event.processing_started_at
                        or webhook_event.updated_at
                    )

                    if processing_started_at >= recovery_threshold:
                        return Response(
                            {"message": "Webhook event is already processing."},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE,
                        )   

                    # Previous processing attempt is stale.
                    # Reclaim the event for another attempt.

                processing_token = uuid.uuid4()
                processing_started_at = timezone.now()

                webhook_event.processing_status = "processing"
                webhook_event.processing_token = processing_token
                webhook_event.processing_started_at = processing_started_at
                webhook_event.processing_error = ""

                webhook_event.save(update_fields=[
                    "processing_status",
                    "processing_token",
                    "processing_started_at",
                    "processing_error",
                    "updated_at",
                ])

        except Exception:
            return Response(
                {"detail": "Could not register webhook event."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        try:

            if event_type == "payment.captured":

                payment_data = get_webhook_entity(payload, "payment")

                process_captured_webhook_payment(payment_data)

            elif event_type == "payment.failed":
 
                payment_data = get_webhook_entity(payload, "payment")

                process_failed_webhook_payment(payment_data)

            elif event_type in [
                "refund.created",
                "refund.processed",
                "refund.failed",
            ]:
                refund_data = get_webhook_entity(payload, "refund")

                process_refund_webhook(
                    refund_data,
                    event_type,
                )

            with transaction.atomic():

                webhook_event = (
                    EventWebhookEvent.objects
                    .select_for_update()
                    .get(event_id=event_id)
                )

                # Only the worker holding the current lease can complete it.
                if webhook_event.processing_token != processing_token:
                    return Response(
                        {"message": "Webhook processing lease was superseded."},
                        status=status.HTTP_503_SERVICE_UNAVAILABLE,
                    )

                webhook_event.processing_status = "processed"
                webhook_event.processing_error = ""
                webhook_event.processed_at = timezone.now()
                webhook_event.processing_token = None
                webhook_event.processing_started_at = None

                webhook_event.save(update_fields=[
                    "processing_status",
                    "processing_error",
                    "processed_at",
                    "processing_token",
                    "processing_started_at",
                    "updated_at",
                ])

        except Exception as exc:

            with transaction.atomic():

                webhook_event = (
                    EventWebhookEvent.objects
                    .select_for_update()
                    .get(event_id=event_id)
                )

                # Never downgrade a successfully processed event.
                if (
                    webhook_event.processing_status == "processing"
                    and webhook_event.processing_token == processing_token
                ):
                    webhook_event.processing_token = None
                    webhook_event.processing_started_at = None
                    webhook_event.processing_status = "failed"
                    webhook_event.processing_error = str(exc)[:5000]
                    webhook_event.processed_at = None

                    webhook_event.save(update_fields=[
                        "processing_status",
                        "processing_error",
                        "processed_at",
                        "processing_token",
                        "processing_started_at",
                        "updated_at",
                    ])
                    
            return Response(
                {
                    "detail": "Webhook processing failed. Retry is required."
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response({
            "message": "Webhook processed successfully.",
            "event": event_type,
        })