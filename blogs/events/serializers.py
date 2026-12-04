from rest_framework import serializers
from .models import (
    EventHostProfile,
    Event,
    EventBooking,
    EventTicket,
    EventPayment,
    EventCategory,
    EventLanguage,
)
from django.utils import timezone
from django.db.models import (
    Q,
    Sum,
)


class EventCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = EventCategory
        fields = [
            "id",
            "name",
            "slug",
            "label",
        ]


class EventHostProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = EventHostProfile
        fields = [
            "id",
            "organization",
            "bio",
            "city",
            "is_verified",
            "is_approved",
        ]
        read_only_fields = ["is_verified", "is_approved"]


class EventLanguageSerializer(serializers.ModelSerializer):
    
    class Meta:
        model = EventLanguage
        fields = ["id", "name", "code"]
        

class EventSerializer(serializers.ModelSerializer):
    host_name = serializers.SerializerMethodField()
    reserved_seats = serializers.SerializerMethodField()
    available_seats = serializers.SerializerMethodField()
    booking_full = serializers.SerializerMethodField()
    
    category = serializers.PrimaryKeyRelatedField(
        queryset=EventCategory.objects.filter(is_active=True),
        required=True,
    )

    category_label = serializers.CharField(
        source="category.label",
        read_only=True,
        allow_null=True,
    )

    category_slug = serializers.CharField(
        source="category.slug",
        read_only=True,
        allow_null=True,
    )
    
    languages = serializers.PrimaryKeyRelatedField(
        queryset=EventLanguage.objects.filter(is_active=True),
        many=True,
        required=False,
    )

    language_details = serializers.SerializerMethodField()

    def get_host_name(self, obj):
        full_name = obj.host.user.get_full_name().strip()

        return full_name or obj.host.organization
    
    def get_reserved_seats(self, obj):
        if hasattr(obj, "reserved_seats"):
            return obj.reserved_seats

        now = timezone.now()

        return obj.bookings.filter(
            Q(status=EventBooking.BookingStatus.CONFIRMED)
            | Q(
                status=EventBooking.BookingStatus.PENDING,
                expires_at__gt=now,
            )
        ).aggregate(
            total=Sum("quantity")
        )["total"] or 0
        
        
    def get_language_details(self, obj):
        return [
        {
            "id": language.id,
            "name": language.name,
            "code": language.code,
        }
        for language in obj.languages.filter(is_active=True).order_by("name")
    ]


    def get_available_seats(self, obj):
        reserved = self.get_reserved_seats(obj)
        return max(obj.capacity - reserved, 0)


    def get_booking_full(self, obj):
        return self.get_available_seats(obj) == 0

    class Meta:
        model = Event
        fields = [
            "id",
            "title",
            "slug",
            "short_description",
            "description",
            "category",
            "category_label",
            "category_slug",
            "languages",
            "language_details",
            "event_type",
            "price",
            "venue_name",
            "address",
            "comforts",
            "google_maps_url",
            "city",
            "is_online",
            "online_meeting_url",
            "start_datetime",
            "end_datetime",
            "booking_start",
            "booking_end",
            "capacity",
            "reserved_seats",
            "available_seats",
            "booking_full",
            "status",
            "cover_image",
            "listing_image",
            "host_name",
            "created_at",
        ]
        read_only_fields = ["id", "created_at", "host_name", "status",]

    def validate(self, attrs):
        start_datetime = attrs.get(
            "start_datetime",
            getattr(self.instance, "start_datetime", None),
        )
        end_datetime = attrs.get(
            "end_datetime",
            getattr(self.instance, "end_datetime", None),
        )
        booking_start = attrs.get(
            "booking_start",
            getattr(self.instance, "booking_start", None),
        )
        booking_end = attrs.get(
            "booking_end",
            getattr(self.instance, "booking_end", None),
        )

        event_type = attrs.get(
            "event_type",
            getattr(self.instance, "event_type", Event.EventType.FREE),
        )
        price = attrs.get(
            "price",
            getattr(self.instance, "price", 0),
        )
        capacity = attrs.get(
            "capacity",
            getattr(self.instance, "capacity", None),
        )

        if price < 0:
            raise serializers.ValidationError({
                "price": "Price cannot be negative."
            })

        if event_type == Event.EventType.FREE and price != 0:
            raise serializers.ValidationError({
                "price": "Free events must have a price of zero."
            })

        if event_type == Event.EventType.PAID and price <= 0:
            raise serializers.ValidationError({
                "price": "Paid events must have a price greater than zero."
            })

        if capacity is not None and capacity < 1:
            raise serializers.ValidationError({
                "capacity": "Event capacity must be at least 1."
            })

        if start_datetime and end_datetime:
            if end_datetime <= start_datetime:
                raise serializers.ValidationError({
                    "end_datetime": "Event end must be after its start."
                })

        if booking_start and booking_end:
            if booking_end <= booking_start:
                raise serializers.ValidationError({
                    "booking_end": "Booking end must be after booking start."
                })

        if booking_end and start_datetime:
            if booking_end > start_datetime:
                raise serializers.ValidationError({
                    "booking_end": "Booking must close before the event starts."
                })
                
        if booking_start and start_datetime:
            if booking_start >= start_datetime:
                raise serializers.ValidationError({
                    "booking_start": "Booking must start before the event starts."
                })
                
                # Restrictions that only apply when EDITING an event that has bookings
        if self.instance is not None and self.instance.bookings.exists():

            if (
                event_type != self.instance.event_type
                or price != self.instance.price
            ):
                raise serializers.ValidationError({
                    "price": "Price and type cannot change after bookings exist."
                })

            active_seats = self.instance.bookings.filter(
                status__in=[
                    EventBooking.BookingStatus.CONFIRMED,
                    EventBooking.BookingStatus.PENDING,
                ]
            ).aggregate(total=Sum("quantity"))["total"] or 0

            if capacity is not None and capacity < active_seats:
                raise serializers.ValidationError({
                    "capacity": (
                        f"Capacity cannot be lower than the "
                        f"{active_seats} seats already booked."
                    )
                })

        return attrs

    
    def to_representation(self, instance):
        representation = super().to_representation(instance)

        request = self.context.get("request")
        user = getattr(request, "user", None)

        is_owner = (
            user
            and user.is_authenticated
            and instance.host.user_id == user.id
        )

        is_staff = (
            user
            and user.is_authenticated
            and user.is_staff
        )

        if not is_owner and not is_staff:
            representation.pop("online_meeting_url", None)

        return representation
        
        
class EventTicketSerializer(serializers.ModelSerializer):
    class Meta:
        model = EventTicket
        fields = [
            "id",
            "attendee_name",
            "attendee_email",
            "attendee_phone",
            "ticket_number",
            "status",
            "created_at",
        ]
        read_only_fields = fields


class EventBookingSerializer(serializers.ModelSerializer):
    event_title = serializers.CharField(
        source="event.title",
        read_only=True,
    )

    tickets = EventTicketSerializer(
        many=True,
        read_only=True,
    )

    class Meta:
        model = EventBooking
        fields = [
            "id",
            "booking_reference",
            "event",
            "event_title",
            "booking_type",
            "quantity",
            "total_amount",
            "status",
            "tickets",
            "created_at",
        ]
        read_only_fields = fields
        
        
class EventPaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = EventPayment
        fields = [
            "id",
            "amount",
            "status",
            "razorpay_order_id",
            "razorpay_payment_id",
            "created_at",
        ]
        read_only_fields = fields
        


class MyEventBookingHistorySerializer(serializers.ModelSerializer):
    event_details = EventSerializer(
        source="event",
        read_only=True,
    )

    tickets = EventTicketSerializer(
        many=True,
        read_only=True,
    )

    payment = serializers.SerializerMethodField()

    class Meta:
        model = EventBooking
        fields = [
            "id",
            "booking_reference",
            "event",
            "event_details",
            "booking_type",
            "quantity",
            "total_amount",
            "status",
            "expires_at",
            "attendee_details",
            "tickets",
            "payment",
            "created_at",
        ]
        read_only_fields = fields

    def get_payment(self, obj):
        try:
            payment = obj.payment
        except EventPayment.DoesNotExist:
            return None

        return {
            "amount": str(payment.amount),
            "status": payment.status,
            "refund_status": payment.razorpay_refund_status,
            "refund_processing_status": payment.refund_processing_status,
        }

     
class EventAttendeeInputSerializer(serializers.Serializer):
    attendee_name = serializers.CharField(
        max_length=150,
        trim_whitespace=True,
    )
    attendee_email = serializers.EmailField()
    attendee_phone = serializers.CharField(
        max_length=20,
        required=False,
        allow_blank=True,
        trim_whitespace=True,
    )


class EventBookingCreateSerializer(serializers.Serializer):
    event_id = serializers.IntegerField()
    booking_type = serializers.ChoiceField(
        choices=EventBooking.BookingType.choices
    )
    quantity = serializers.IntegerField(
        min_value=1,
        max_value=100,
    )
    attendees = EventAttendeeInputSerializer(many=True)

    def validate(self, attrs):
        booking_type = attrs["booking_type"]
        quantity = attrs["quantity"]
        attendees = attrs["attendees"]

        if booking_type == EventBooking.BookingType.INDIVIDUAL and quantity != 1:
            raise serializers.ValidationError({
                "quantity": "Individual bookings must have exactly one attendee."
            })

        if booking_type == EventBooking.BookingType.GROUP and quantity < 2:
            raise serializers.ValidationError({
                "quantity": "Group bookings must have at least two attendees."
            })

        if len(attendees) != quantity:
            raise serializers.ValidationError({
                "attendees": "The number of attendees must match the booking quantity."
            })

        return attrs