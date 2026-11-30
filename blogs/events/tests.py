
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

import hashlib
import hmac
import json
import uuid

from django.test import override_settings

from events.models import EventWebhookEvent

from rest_framework.test import APIClient

from events.models import (
    Event,
    EventHostProfile,
    EventBooking,
    EventTicket,
    EventPayment,
    EventCategory, 
    EventLifecycleNotification,
)
from events.serializers import EventBookingCreateSerializer
from unittest.mock import patch, MagicMock
from events.views import process_captured_webhook_payment, initiate_booking_refund

from django.contrib import admin
from django.test import RequestFactory, override_settings
from django.urls import reverse

from events.admin import EventAdmin

User = get_user_model()


class EventBookingSerializerTests(TestCase):

    def get_attendee(self):
        return {
            "attendee_name": "Test Student",
            "attendee_email": "student@example.com",
            "attendee_phone": "9876543210",
        }

    def test_individual_booking_accepts_one_attendee(self):
        serializer = EventBookingCreateSerializer(
            data={
                "event_id": 1,
                "booking_type": "individual",
                "quantity": 1,
                "attendees": [self.get_attendee()],
            }
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertIsInstance(serializer.validated_data, dict)

    def test_individual_booking_rejects_multiple_attendees(self):
        serializer = EventBookingCreateSerializer(
            data={
                "event_id": 1,
                "booking_type": "individual",
                "quantity": 2,
                "attendees": [
                    self.get_attendee(),
                    self.get_attendee(),
                ],
            }
        )

        self.assertFalse(serializer.is_valid())

    def test_group_booking_requires_matching_attendee_count(self):
        serializer = EventBookingCreateSerializer(
            data={
                "event_id": 1,
                "booking_type": "group",
                "quantity": 3,
                "attendees": [
                    self.get_attendee(),
                    self.get_attendee(),
                ],
            }
        )

        self.assertFalse(serializer.is_valid())


class EventBookingAPITests(TestCase):

    def setUp(self):
        self.client = APIClient()

        self.user = User.objects.create_user(
            username="bookingstudent",
            email="student@example.com",
            password="TestPassword123!",
        )

        self.host_user = User.objects.create_user(
            username="eventhost",
            email="host@example.com",
            password="TestPassword123!",
        )

        self.host = EventHostProfile.objects.create(
            user=self.host_user,
            organization="Test Music Organization",
            is_approved=True,
            is_verified=True,
        )

        now = timezone.now()

        self.event = Event.objects.create(
            host=self.host,
            title="Test Free Music Workshop",
            slug="test-free-music-workshop",
            description="Test event description",
            event_type=Event.EventType.FREE,
            price=0,
            city="Chennai",
            start_datetime=now + timedelta(days=10),
            end_datetime=now + timedelta(days=10, hours=2),
            booking_start=now - timedelta(days=1),
            booking_end=now + timedelta(days=5),
            capacity=5,
            status=Event.EventStatus.PUBLISHED,
        )

        self.booking_url = "/api/event-platform/bookings/create/"

        self.client.force_authenticate(user=self.user)

    def get_attendee(self):
        return {
            "attendee_name": "Test Student",
            "attendee_email": "student@example.com",
            "attendee_phone": "9876543210",
        }

    def create_booking(self, event, booking_type="individual"):
        return self.client.post(
            self.booking_url,
            {
                "event_id": event.id,
                "booking_type": booking_type,
                "quantity": 1,
                "attendees": [self.get_attendee()],
            },
            format="json",
        )

    def test_free_event_booking_is_confirmed(self):
        response = self.create_booking(self.event)

        self.assertEqual(response.status_code, 201)

        booking = EventBooking.objects.get(event=self.event)

        self.assertEqual(
            booking.status,
            EventBooking.BookingStatus.CONFIRMED,
        )

        self.assertEqual(booking.total_amount, 0)

        self.assertEqual(
            EventTicket.objects.filter(booking=booking).count(),
            1,
        )

    def test_paid_event_booking_remains_pending(self):
        self.event.event_type = Event.EventType.PAID
        self.event.price = 500
        self.event.save()

        response = self.create_booking(self.event)

        self.assertEqual(response.status_code, 201)

        booking = EventBooking.objects.get(event=self.event)

        self.assertEqual(
            booking.status,
            EventBooking.BookingStatus.PENDING,
        )

        self.assertEqual(booking.total_amount, 500)

        self.assertEqual(
            EventTicket.objects.filter(booking=booking).count(),
            0,
        )

    def test_booking_cannot_exceed_event_capacity(self):
        self.event.capacity = 1
        self.event.save()

        first_response = self.create_booking(self.event)

        self.assertEqual(first_response.status_code, 201)

        second_response = self.create_booking(self.event)

        self.assertNotEqual(second_response.status_code, 201)

        self.assertEqual(
            EventBooking.objects.filter(event=self.event).count(),
            1,
        )

    def test_unauthenticated_user_cannot_book(self):
        self.client.force_authenticate(user=None)

        response = self.create_booking(self.event)

        self.assertEqual(response.status_code, 401)

        self.assertEqual(
            EventBooking.objects.filter(event=self.event).count(),
            0,
        )



from unittest.mock import patch


class PaymentVerificationAPITests(TestCase):

    def setUp(self):
        self.client = APIClient()

        self.user = User.objects.create_user(
            username="paymentstudent",
            email="payment@example.com",
            password="TestPassword123!",
        )

        self.client.force_authenticate(user=self.user)

        self.verify_url = "/api/event-platform/payments/verify/"
        
    def create_paid_booking(self):

        host_user = User.objects.create_user(
            username="paymenthost",
            email="paymenthost@example.com",
            password="TestPassword123!",
        )

        host = EventHostProfile.objects.create(
            user=host_user,
            organization="Payment Test Organization",
            is_approved=True,
            is_verified=True,
        )

        now = timezone.now()

        event = Event.objects.create(
            host=host,
            title="Paid Payment Test Workshop",
            slug="paid-payment-test-workshop",
            description="Payment test event",
            event_type=Event.EventType.PAID,
            price=500,
            city="Chennai",
            start_datetime=now + timedelta(days=10),
            end_datetime=now + timedelta(days=10, hours=2),
            booking_start=now - timedelta(days=1),
            booking_end=now + timedelta(days=5),
            capacity=10,
            status=Event.EventStatus.PUBLISHED,
        )

        booking = EventBooking.objects.create(
            event=event,
            user=self.user,
            booking_reference="IKT-PAYTEST001",
            booking_type=EventBooking.BookingType.INDIVIDUAL,
            quantity=1,
            total_amount=500,
            status=EventBooking.BookingStatus.PENDING,
            expires_at=now + timedelta(minutes=15),
            attendee_details=[
                {
                    "attendee_name": "Payment Student",
                    "attendee_email": "payment@example.com",
                    "attendee_phone": "9876543210",
                }
            ],
        )

        payment = EventPayment.objects.create(
            booking=booking,
            razorpay_order_id="order_test_payment001",
            amount=500,
            status=EventPayment.PaymentStatus.CREATED,
            order_creation_status="created",
        )

        return booking, payment
    
    def send_failed_payment_webhook(self, booking, payment, event_id):
        payload = {
            "event": "payment.failed",
            "payload": {
                "payment": {
                    "entity": {
                        "id": f"pay_failed_{event_id}",
                        "order_id": payment.razorpay_order_id,
                        "status": "failed",
                    }
                }
            },
        }

        body = json.dumps(payload).encode("utf-8")

        signature = hmac.new(
            b"test_webhook_secret",
            body,
            hashlib.sha256,
        ).hexdigest()

        return self.client.generic(
            "POST",
            "/api/event-platform/payments/webhook/",
            body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=signature,
            HTTP_X_RAZORPAY_EVENT_ID=event_id,
        )
    
    @patch("events.views.refund_razorpay_payment")
    def test_duplicate_refund_request_returns_existing_refund(
        self,
        mock_refund,
    ):
        booking, payment = self.create_paid_booking()

        payment.razorpay_payment_id = "pay_test_refund001"
        payment.razorpay_refund_id = "rfnd_test001"
        payment.razorpay_refund_status = "processed"
        payment.refund_processing_status = "completed"
        payment.status = EventPayment.PaymentStatus.REFUNDED

        payment.save()

        result = initiate_booking_refund(
            payment.id,
            50000,
            booking.booking_reference,
        )

        self.assertEqual(result["status"], "already_exists")
        self.assertEqual(result["refund_id"], "rfnd_test001")
        self.assertEqual(result["refund_status"], "processed")

        mock_refund.assert_not_called()

    def test_missing_payment_details_are_rejected(self):
        response = self.client.post(
            self.verify_url,
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_payment_for_another_users_booking_is_rejected(self):
        response = self.client.post(
            self.verify_url,
            {
                "booking_reference": "IKT-INVALID123",
                "razorpay_order_id": "order_test123",
                "razorpay_payment_id": "pay_test123",
                "razorpay_signature": "invalid_signature",
            },
            format="json",
        )

        self.assertNotEqual(response.status_code, 200)

    @patch("events.views.get_razorpay_client")
    def test_invalid_payment_signature_is_rejected(self, mock_client):
        mock_razorpay = MagicMock()
        mock_client.return_value = mock_razorpay

        mock_razorpay.utility.verify_payment_signature.side_effect = (
            Exception("Invalid signature")
        )

        response = self.client.post(
            self.verify_url,
            {
                "booking_reference": "IKT-INVALID123",
                "razorpay_order_id": "order_test123",
                "razorpay_payment_id": "pay_test123",
                "razorpay_signature": "invalid_signature",
            },
            format="json",
        )

        self.assertNotEqual(response.status_code, 200)
        
    
    @patch("events.views.get_razorpay_client")
    def test_successful_payment_verification_confirms_booking(
        self,
        mock_client,
    ):
        booking, payment = self.create_paid_booking()

        mock_razorpay = MagicMock()
        mock_client.return_value = mock_razorpay

        mock_razorpay.payment.fetch.return_value = {
            "id": "pay_test_payment001",
            "order_id": "order_test_payment001",
            "amount": 50000,
            "currency": "INR",
            "status": "captured",
        }
        
        mock_razorpay.order.fetch.return_value = {
            "id": payment.razorpay_order_id,
            "amount": 50000,
            "amount_paid": 50000,
            "amount_due": 0,
            "currency": "INR",
            "status": "paid",
        }
        

        response = self.client.post(
            self.verify_url,
            {
                "booking_reference": booking.booking_reference,
                "razorpay_order_id": payment.razorpay_order_id,
                "razorpay_payment_id": "pay_test_payment001",
                "razorpay_signature": "valid_test_signature",
            },
            format="json",
        )
        
        # self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.status_code,
            200,
            f"Response data: {response.data}"
        )

        booking.refresh_from_db()
        payment.refresh_from_db()

        self.assertEqual(
            booking.status,
            EventBooking.BookingStatus.CONFIRMED,
        )

        self.assertEqual(
            payment.status,
            EventPayment.PaymentStatus.SUCCESS,
        )

        self.assertEqual(
            payment.razorpay_payment_id,
            "pay_test_payment001",
        )

        self.assertEqual(
            EventTicket.objects.filter(booking=booking).count(),
            1,
        )

        mock_razorpay.utility.verify_payment_signature.assert_called_once()
        
        
    @patch("events.views.get_razorpay_client")
    def test_duplicate_payment_verification_does_not_create_duplicate_tickets(
        self,
        mock_client,
    ):
        booking, payment = self.create_paid_booking()

        mock_razorpay = MagicMock()
        mock_client.return_value = mock_razorpay
        
        mock_razorpay.payment.fetch.return_value = {
            "id": "pay_test_payment001",
            "order_id": "order_test_payment001",
            "amount": 50000,
            "currency": "INR",
            "status": "captured",
        }
        
        mock_razorpay.order.fetch.return_value = {
            "id": payment.razorpay_order_id,
            "amount": 50000,
            "amount_paid": 50000,
            "amount_due": 0,
            "currency": "INR",
            "status": "paid",
        }

        payment_data = {
            "booking_reference": booking.booking_reference,
            "razorpay_order_id": payment.razorpay_order_id,
            "razorpay_payment_id": "pay_test_payment001",
            "razorpay_signature": "valid_test_signature",
        }

        first_response = self.client.post(
            self.verify_url,
            payment_data,
            format="json",
        )

        second_response = self.client.post(
            self.verify_url,
            payment_data,
            format="json",
        )
        

        # self.assertEqual(first_response.status_code, 200)
        # self.assertEqual(second_response.status_code, 200)
        self.assertEqual(
            first_response.status_code,
            200,
            f"First response data: {first_response.data}"
        )

        self.assertEqual(
            second_response.status_code,
            200,
            f"Second response data: {second_response.data}"
        )

        booking.refresh_from_db()
        payment.refresh_from_db()

        self.assertEqual(
            booking.status,
            EventBooking.BookingStatus.CONFIRMED,
        )

        self.assertEqual(
            payment.status,
            EventPayment.PaymentStatus.SUCCESS,
        )

        self.assertEqual(
            EventTicket.objects.filter(booking=booking).count(),
            1,
        )

        mock_razorpay.utility.verify_payment_signature.assert_called()
        self.assertEqual(
            mock_razorpay.utility.verify_payment_signature.call_count,
            2,
        )
        
        
    def test_duplicate_captured_webhook_does_not_create_duplicate_tickets(self):
    
        booking, payment = self.create_paid_booking()

        payment_data = {
            "id": "pay_test_webhook001",
            "order_id": payment.razorpay_order_id,
            "amount": 50000,
            "currency": "INR",
            "status": "captured",
        }

        # Process the first captured webhook.
        process_captured_webhook_payment(payment_data)

        # Process the same captured webhook again.
        process_captured_webhook_payment(payment_data)

        booking.refresh_from_db()
        payment.refresh_from_db()

        self.assertEqual(
            booking.status,
            EventBooking.BookingStatus.CONFIRMED,
        )

        self.assertEqual(
            payment.status,
            EventPayment.PaymentStatus.SUCCESS,
        )

        self.assertEqual(
            payment.razorpay_payment_id,
            "pay_test_webhook001",
        )

        self.assertEqual(
            EventTicket.objects.filter(booking=booking).count(),
            1,
        )
        
    
    @override_settings(RAZORPAY_WEBHOOK_SECRET="test_webhook_secret")
    def test_duplicate_captured_webhook_api_does_not_create_duplicate_tickets(self):

        booking, payment = self.create_paid_booking()

        payload = {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_test_webhook_api001",
                        "order_id": payment.razorpay_order_id,
                        "amount": 50000,
                        "currency": "INR",
                        "status": "captured",
                    }
                }
            },
        }

        body = json.dumps(payload).encode("utf-8")

        signature = hmac.new(
            b"test_webhook_secret",
            body,
            hashlib.sha256,
        ).hexdigest()

        webhook_url = "/api/event-platform/payments/webhook/"

        response = self.client.generic(
            "POST",
            webhook_url,
            body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=signature,
            HTTP_X_RAZORPAY_EVENT_ID="evt_test_captured_api001",
        )

        duplicate_response = self.client.generic(
            "POST",
            webhook_url,
            body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=signature,
            HTTP_X_RAZORPAY_EVENT_ID="evt_test_captured_api001",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["message"],
            "Webhook processed successfully.",
        )

        self.assertEqual(duplicate_response.status_code, 200)
        self.assertEqual(
            duplicate_response.data["message"],
            "Webhook event already processed.",
        )

        booking.refresh_from_db()
        payment.refresh_from_db()

        webhook_event = EventWebhookEvent.objects.get(
            event_id="evt_test_captured_api001"
        )

        self.assertEqual(booking.status, "confirmed")
        self.assertEqual(payment.status, "success")
        self.assertEqual(payment.razorpay_payment_id, "pay_test_webhook_api001")

        self.assertEqual(webhook_event.processing_status, "processed")
        self.assertIsNotNone(webhook_event.processed_at)

        self.assertEqual(
            EventTicket.objects.filter(booking=booking).count(),
            1,
        )

    
    
    @override_settings(RAZORPAY_WEBHOOK_SECRET="test_webhook_secret")
    @patch("events.views.process_captured_webhook_payment")
    def test_stale_processing_webhook_can_be_reclaimed(
        self,
        mock_process_payment,
    ):
        booking, payment = self.create_paid_booking()

        event_id = "evt_stale_webhook_reclaim001"

        old_token = uuid.uuid4()

        EventWebhookEvent.objects.create(
            event_id=event_id,
            event_type="payment.captured",
            payload={
                "event": "payment.captured",
                "payload": {
                    "payment": {
                        "entity": {
                            "id": "pay_test_stale001",
                            "order_id": payment.razorpay_order_id,
                            "amount": 50000,
                            "currency": "INR",
                            "status": "captured",
                        }
                    }
                },
            },
            processing_status="processing",
            processing_token=old_token,
            processing_started_at=timezone.now() - timedelta(minutes=20),
        )

        payload = {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_test_stale001",
                        "order_id": payment.razorpay_order_id,
                        "amount": 50000,
                        "currency": "INR",
                        "status": "captured",
                    }
                }
            },
        }

        body = json.dumps(payload).encode("utf-8")

        signature = hmac.new(
            b"test_webhook_secret",
            body,
            hashlib.sha256,
        ).hexdigest()

        response = self.client.generic(
            "POST",
            "/api/event-platform/payments/webhook/",
            body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=signature,
            HTTP_X_RAZORPAY_EVENT_ID=event_id,
        )

        self.assertEqual(response.status_code, 200)

        webhook_event = EventWebhookEvent.objects.get(
            event_id=event_id
        )

        self.assertEqual(
            webhook_event.processing_status,
            "processed",
        )

        self.assertIsNone(webhook_event.processing_token)
        self.assertIsNone(webhook_event.processing_started_at)
        self.assertIsNotNone(webhook_event.processed_at)

        mock_process_payment.assert_called_once()


    @override_settings(RAZORPAY_WEBHOOK_SECRET="test_webhook_secret")
    def test_webhook_rejects_invalid_signature(self):

        payload = {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_invalid_signature",
                    }
                }
            },
        }

        body = json.dumps(payload).encode("utf-8")

        response = self.client.generic(
            "POST",
            "/api/event-platform/payments/webhook/",
            body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE="invalid_signature",
            HTTP_X_RAZORPAY_EVENT_ID="evt_invalid_signature001",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.data["detail"],
            "Invalid webhook signature.",
        )

        self.assertFalse(
            EventWebhookEvent.objects.filter(
                event_id="evt_invalid_signature001"
            ).exists()
        )

    
    @override_settings(RAZORPAY_WEBHOOK_SECRET="test_webhook_secret")
    def test_webhook_rejects_event_id_payload_conflict(self):

        booking, payment = self.create_paid_booking()

        event_id = "evt_payload_conflict001"
        webhook_url = "/api/event-platform/payments/webhook/"

        payload = {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_test_conflict001",
                        "order_id": payment.razorpay_order_id,
                        "amount": 50000,
                        "currency": "INR",
                        "status": "captured",
                    }
                }
            },
        }

        def send_webhook(data):
            body = json.dumps(data).encode("utf-8")

            signature = hmac.new(
                b"test_webhook_secret",
                body,
                hashlib.sha256,
            ).hexdigest()

            return self.client.generic(
                "POST",
                webhook_url,
                body,
                content_type="application/json",
                HTTP_X_RAZORPAY_SIGNATURE=signature,
                HTTP_X_RAZORPAY_EVENT_ID=event_id,
            )

        first_response = send_webhook(payload)

        conflicting_payload = json.loads(json.dumps(payload))
        conflicting_payload["payload"]["payment"]["entity"]["id"] = (
            "pay_different_payment001"
        )

        second_response = send_webhook(conflicting_payload)

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 400)

        self.assertEqual(
            second_response.data["detail"],
            "Webhook event ID conflicts with an existing event.",
        )

        booking.refresh_from_db()
        payment.refresh_from_db()

        webhook_event = EventWebhookEvent.objects.get(event_id=event_id)

        self.assertEqual(webhook_event.processing_status, "processed")
        self.assertEqual(payment.razorpay_payment_id, "pay_test_conflict001")
        self.assertEqual(booking.status, "confirmed")

        self.assertEqual(
            EventTicket.objects.filter(booking=booking).count(),
            1,
        )



    @override_settings(RAZORPAY_WEBHOOK_SECRET="test_webhook_secret")
    @patch(
        "events.views.process_captured_webhook_payment",
        side_effect=[Exception("Simulated payment processing failure"), None],
    )
    def test_webhook_failure_can_be_retried(
        self,
        mock_process_payment,
    ):

        booking, payment = self.create_paid_booking()

        event_id = "evt_failure_retry001"

        payload = {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_test_retry001",
                        "order_id": payment.razorpay_order_id,
                        "amount": 50000,
                        "currency": "INR",
                        "status": "captured",
                    }
                }
            },
        }

        body = json.dumps(payload).encode("utf-8")

        signature = hmac.new(
            b"test_webhook_secret",
            body,
            hashlib.sha256,
        ).hexdigest()

        webhook_url = "/api/event-platform/payments/webhook/"

        def send_webhook():

            return self.client.generic(
                "POST",
                webhook_url,
                body,
                content_type="application/json",
                HTTP_X_RAZORPAY_SIGNATURE=signature,
                HTTP_X_RAZORPAY_EVENT_ID=event_id,
            )

        # First delivery: simulate processing failure.
        first_response = send_webhook()

        self.assertEqual(first_response.status_code, 500)

        webhook_event = EventWebhookEvent.objects.get(
            event_id=event_id
        )

        self.assertEqual(webhook_event.processing_status, "failed")
        self.assertIn(
            "Simulated payment processing failure",
            webhook_event.processing_error,
        )

        # Second delivery: processing succeeds.
        second_response = send_webhook()

        self.assertEqual(second_response.status_code, 200)

        self.assertEqual(
            second_response.data["message"],
            "Webhook processed successfully.",
        )

        webhook_event.refresh_from_db()
        booking.refresh_from_db()
        payment.refresh_from_db()

        self.assertEqual(webhook_event.processing_status, "processed")
        self.assertIsNotNone(webhook_event.processed_at)

        self.assertEqual(mock_process_payment.call_count, 2)

        self.assertEqual(booking.status, "pending")
        self.assertEqual(payment.status, "created")

        self.assertEqual(
            EventTicket.objects.filter(booking=booking).count(),
            0,
        )
    
    
    @override_settings(RAZORPAY_WEBHOOK_SECRET="test_webhook_secret")
    @patch("events.views.process_captured_webhook_payment")
    def test_stale_processing_webhook_can_be_recovered(
        self,
        mock_process_payment,
    ):

        booking, payment = self.create_paid_booking()

        event_id = "evt_stale_processing001"

        payload = {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_test_stale001",
                        "order_id": payment.razorpay_order_id,
                        "amount": 50000,
                        "currency": "INR",
                        "status": "captured",
                    }
                }
            },
        }

        body = json.dumps(payload).encode("utf-8")

        signature = hmac.new(
            b"test_webhook_secret",
            body,
            hashlib.sha256,
        ).hexdigest()

        # Simulate a webhook that has been stuck for 16 minutes.
        webhook_event = EventWebhookEvent.objects.create(
            event_id=event_id,
            event_type="payment.captured",
            payload=payload,
            processing_status="processing",
        )

        EventWebhookEvent.objects.filter(
            pk=webhook_event.pk
        ).update(
            updated_at=timezone.now() - timedelta(minutes=16)
        )

        response = self.client.generic(
            "POST",
            "/api/event-platform/payments/webhook/",
            body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=signature,
            HTTP_X_RAZORPAY_EVENT_ID=event_id,
        )

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.data["message"],
            "Webhook processed successfully.",
        )

        mock_process_payment.assert_called_once()

        webhook_event.refresh_from_db()

        self.assertEqual(webhook_event.processing_status, "processed")
        self.assertIsNotNone(webhook_event.processed_at)

        self.assertEqual(
            EventTicket.objects.filter(booking=booking).count(),
            0,
        )


    @override_settings(RAZORPAY_WEBHOOK_SECRET="test_webhook_secret")
    @patch("events.views.process_captured_webhook_payment")
    def test_active_processing_webhook_is_not_reclaimed(
        self,
        mock_process_payment,
    ):

        booking, payment = self.create_paid_booking()

        event_id = "evt_active_processing001"

        payload = {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_test_active001",
                        "order_id": payment.razorpay_order_id,
                        "amount": 50000,
                        "currency": "INR",
                        "status": "captured",
                    }
                }
            },
        }

        body = json.dumps(payload).encode("utf-8")

        signature = hmac.new(
            b"test_webhook_secret",
            body,
            hashlib.sha256,
        ).hexdigest()

        webhook_event = EventWebhookEvent.objects.create(
            event_id=event_id,
            event_type="payment.captured",
            payload=payload,
            processing_status="processing",
        )

        response = self.client.generic(
            "POST",
            "/api/event-platform/payments/webhook/",
            body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=signature,
            HTTP_X_RAZORPAY_EVENT_ID=event_id,
        )

        self.assertEqual(response.status_code, 503)

        self.assertEqual(
            response.data["message"],
            "Webhook event is already processing.",
        )

        mock_process_payment.assert_not_called()

        webhook_event.refresh_from_db()

        self.assertEqual(webhook_event.processing_status, "processing")
        self.assertIsNone(webhook_event.processed_at)

        self.assertEqual(
            EventTicket.objects.filter(booking=booking).count(),
            0,
        )
        
    @override_settings(RAZORPAY_WEBHOOK_SECRET="test_webhook_secret")
    @patch("events.views.process_captured_webhook_payment")
    def test_old_worker_cannot_mark_new_lease_as_processed(
        self,
        mock_process_payment,
    ):
        booking, payment = self.create_paid_booking()

        event_id = "evt_old_worker_success001"

        payload = {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_test_old_worker001",
                        "order_id": payment.razorpay_order_id,
                        "amount": 50000,
                        "currency": "INR",
                        "status": "captured",
                    }
                }
            },
        }

        def replace_lease(*args, **kwargs):
            EventWebhookEvent.objects.filter(
                event_id=event_id
            ).update(
                processing_token=uuid.uuid4(),
                processing_started_at=timezone.now(),
            )

        mock_process_payment.side_effect = replace_lease

        body = json.dumps(payload).encode("utf-8")

        signature = hmac.new(
            b"test_webhook_secret",
            body,
            hashlib.sha256,
        ).hexdigest()

        response = self.client.generic(
            "POST",
            "/api/event-platform/payments/webhook/",
            body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=signature,
            HTTP_X_RAZORPAY_EVENT_ID=event_id,
        )

        self.assertEqual(response.status_code, 503)

        webhook_event = EventWebhookEvent.objects.get(
            event_id=event_id
        )

        self.assertEqual(webhook_event.processing_status, "processing")
        self.assertIsNotNone(webhook_event.processing_token)
        self.assertIsNone(webhook_event.processed_at)
      
    @override_settings(RAZORPAY_WEBHOOK_SECRET="test_webhook_secret")
    @patch("events.views.process_captured_webhook_payment")
    def test_old_worker_cannot_mark_new_lease_as_failed(
        self,
        mock_process_payment,
    ):
        booking, payment = self.create_paid_booking()

        event_id = "evt_old_worker_failure001"

        payload = {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_test_old_worker002",
                        "order_id": payment.razorpay_order_id,
                        "amount": 50000,
                        "currency": "INR",
                        "status": "captured",
                    }
                }
            },
        }

        def replace_lease_and_fail(*args, **kwargs):
            EventWebhookEvent.objects.filter(
                event_id=event_id
            ).update(
                processing_token=uuid.uuid4(),
                processing_started_at=timezone.now(),
            )

            raise Exception("Simulated old worker failure")

        mock_process_payment.side_effect = replace_lease_and_fail

        body = json.dumps(payload).encode("utf-8")

        signature = hmac.new(
            b"test_webhook_secret",
            body,
            hashlib.sha256,
        ).hexdigest()

        response = self.client.generic(
            "POST",
            "/api/event-platform/payments/webhook/",
            body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=signature,
            HTTP_X_RAZORPAY_EVENT_ID=event_id,
        )

        self.assertEqual(response.status_code, 500)

        webhook_event = EventWebhookEvent.objects.get(
            event_id=event_id
        )

        self.assertEqual(webhook_event.processing_status, "processing")
        self.assertIsNotNone(webhook_event.processing_token)
        self.assertEqual(webhook_event.processing_error, "")
        self.assertIsNone(webhook_event.processed_at)  
        
        
        

    @patch("events.views.refund_razorpay_payment")
    def test_successful_refund_request_saves_razorpay_response(
        self,
        mock_refund,
    ):
        booking, payment = self.create_paid_booking()

        payment.razorpay_payment_id = "pay_test_refund002"
        payment.status = EventPayment.PaymentStatus.SUCCESS
        payment.save()

        mock_refund.return_value = {
            "id": "rfnd_test002",
            "payment_id": "pay_test_refund002",
            "amount": 50000,
            "currency": "INR",
            "status": "pending",
        }

        result = initiate_booking_refund(
            payment.id,
            50000,
            booking.booking_reference,
        )

        payment.refresh_from_db()

        self.assertEqual(result["status"], "created")
        self.assertEqual(result["refund_id"], "rfnd_test002")
        self.assertEqual(result["refund_status"], "pending")

        self.assertEqual(
            payment.razorpay_refund_id,
            "rfnd_test002",
        )
        self.assertEqual(
            payment.razorpay_refund_status,
            "pending",
        )
        self.assertEqual(
            payment.refund_processing_status,
            "processing",
        )

        mock_refund.assert_called_once_with(
            "pay_test_refund002",
            50000,
            booking.booking_reference,
        )
        
    @patch("events.views.refund_razorpay_payment")
    def test_refund_rejects_incorrect_amount(
        self,
        mock_refund,
    ):
        booking, payment = self.create_paid_booking()

        payment.razorpay_payment_id = "pay_test_refund004"
        payment.status = EventPayment.PaymentStatus.SUCCESS
        payment.save()

        with self.assertRaisesMessage(
            ValueError,
            "Refund amount does not match the original payment amount.",
        ):
            initiate_booking_refund(
                payment.id,
                40000,
                booking.booking_reference,
            )

        payment.refresh_from_db()

        self.assertEqual(
            payment.refund_processing_status,
            "not_started",
        )

        mock_refund.assert_not_called()
        
    @patch("events.views.refund_razorpay_payment")
    def test_refund_rejects_missing_razorpay_payment_id(
        self,
        mock_refund,
    ):
        booking, payment = self.create_paid_booking()

        payment.status = EventPayment.PaymentStatus.SUCCESS
        payment.razorpay_payment_id = ""
        payment.save()

        with self.assertRaisesMessage(
            ValueError,
            "Original Razorpay payment ID is missing.",
        ):
            initiate_booking_refund(
                payment.id,
                50000,
                booking.booking_reference,
            )

        payment.refresh_from_db()

        self.assertEqual(
            payment.refund_processing_status,
            "not_started",
        )

        mock_refund.assert_not_called()
        
    @patch("events.views.refund_razorpay_payment")
    def test_failed_payment_cannot_be_refunded(
        self,
        mock_refund,
    ):
        booking, payment = self.create_paid_booking()

        payment.razorpay_payment_id = "pay_test_refund005"
        payment.status = EventPayment.PaymentStatus.FAILED
        payment.save()

        with self.assertRaisesMessage(
            ValueError,
            "Only successful payments can be refunded.",
        ):
            initiate_booking_refund(
                payment.id,
                50000,
                booking.booking_reference,
            )

        payment.refresh_from_db()

        self.assertEqual(
            payment.refund_processing_status,
            "not_started",
        )

        mock_refund.assert_not_called()
        
    @patch(
    "events.views.refund_razorpay_payment",
    side_effect=TimeoutError("Simulated Razorpay timeout"),
    )
    def test_uncertain_refund_is_not_submitted_again(
        self,
        mock_refund,
    ):
        booking, payment = self.create_paid_booking()

        payment.razorpay_payment_id = "pay_test_refund006"
        payment.status = EventPayment.PaymentStatus.SUCCESS
        payment.save()

        # First request: simulate a timeout.
        with self.assertRaisesMessage(
            TimeoutError,
            "Simulated Razorpay timeout",
        ):
            initiate_booking_refund(
                payment.id,
                50000,
                booking.booking_reference,
            )

        payment.refresh_from_db()

        self.assertEqual(
            payment.refund_processing_status,
            "uncertain",
        )

        # Second request: must not submit another refund.
        result = initiate_booking_refund(
            payment.id,
            50000,
            booking.booking_reference,
        )

        self.assertEqual(result["status"], "uncertain")
        self.assertIsNone(result["refund_id"])

        mock_refund.assert_called_once()
        
        
    @patch("events.views.refund_razorpay_payment")
    def test_existing_uncertain_refund_is_not_resubmitted(
        self,
        mock_refund,
    ):
        booking, payment = self.create_paid_booking()

        payment.razorpay_payment_id = "pay_test_refund008"
        payment.status = EventPayment.PaymentStatus.SUCCESS
        payment.refund_processing_status = "uncertain"
        payment.save()

        result = initiate_booking_refund(
            payment.id,
            50000,
            booking.booking_reference,
        )

        self.assertEqual(result["status"], "uncertain")
        self.assertIsNone(result["refund_id"])

        mock_refund.assert_not_called()
        
        
    @patch("events.views.refund_razorpay_payment")
    def test_refund_rejects_payment_booking_amount_mismatch(
        self,
        mock_refund,
    ):
        booking, payment = self.create_paid_booking()

        payment.razorpay_payment_id = "pay_test_refund007"
        payment.status = EventPayment.PaymentStatus.SUCCESS
        payment.amount = 400
        payment.save()

        with self.assertRaisesMessage(
            ValueError,
            "Payment amount does not match the booking amount.",
        ):
            initiate_booking_refund(
                payment.id,
                40000,
                booking.booking_reference,
            )

        payment.refresh_from_db()

        self.assertEqual(
            payment.refund_processing_status,
            "not_started",
        )

        mock_refund.assert_not_called()
        
    @patch(
        "events.views.refund_razorpay_payment",
        return_value={
            "id": "rfnd_test009",
            "payment_id": "pay_test_refund009",
            "amount": 50000,
            "currency": "INR",
            "status": "failed",
        },
    )
    def test_failed_razorpay_refund_is_saved(
        self,
        mock_refund,
    ):
        booking, payment = self.create_paid_booking()

        payment.razorpay_payment_id = "pay_test_refund009"
        payment.status = EventPayment.PaymentStatus.SUCCESS
        payment.save()

        result = initiate_booking_refund(
            payment.id,
            50000,
            booking.booking_reference,
        )

        payment.refresh_from_db()

        self.assertEqual(result["status"], "created")
        self.assertEqual(result["refund_id"], "rfnd_test009")
        self.assertEqual(result["refund_status"], "failed")

        self.assertEqual(
            payment.refund_processing_status,
            "failed",
        )
        self.assertEqual(
            payment.razorpay_refund_status,
            "failed",
        )
        self.assertEqual(
            payment.status,
            EventPayment.PaymentStatus.SUCCESS,
        )

        mock_refund.assert_called_once()
        
        
    @patch("events.views.refund_razorpay_payment")
    def test_refund_rejects_incorrect_booking_reference(
        self,
        mock_refund,
    ):
        booking, payment = self.create_paid_booking()

        payment.razorpay_payment_id = "pay_test_refund003"
        payment.status = EventPayment.PaymentStatus.SUCCESS
        payment.save()

        with self.assertRaisesMessage(
            ValueError,
            "Booking reference does not match the payment.",
        ):
            initiate_booking_refund(
                payment.id,
                50000,
                "IKT-WRONG-REFERENCE",
            )

        payment.refresh_from_db()

        self.assertEqual(
            payment.refund_processing_status,
            "not_started",
        )

        mock_refund.assert_not_called()
        
    @override_settings(RAZORPAY_WEBHOOK_SECRET="test_webhook_secret")
    @patch("events.email_service.EmailMultiAlternatives.send", return_value=1)
    def test_failed_payment_sends_customer_and_admin_emails(
        self,
        mock_send,
    ):
        booking, payment = self.create_paid_booking()

        with self.captureOnCommitCallbacks(execute=True):
            response = self.send_failed_payment_webhook(
                booking,
                payment,
                "evt_failed_email001",
            )

        self.assertEqual(response.status_code, 200)

        booking.refresh_from_db()
        payment.refresh_from_db()

        self.assertEqual(
            booking.status,
            EventBooking.BookingStatus.PENDING,
        )

        self.assertEqual(
            payment.status,
            EventPayment.PaymentStatus.FAILED,
        )

        self.assertEqual(mock_send.call_count, 2)
        
    @override_settings(RAZORPAY_WEBHOOK_SECRET="test_webhook_secret")
    @patch("events.email_service.EmailMultiAlternatives.send", return_value=1)
    def test_duplicate_failed_payment_webhooks_do_not_send_duplicate_emails(
        self,
        mock_send,
    ):
        booking, payment = self.create_paid_booking()

        with self.captureOnCommitCallbacks(execute=True):
            first_response = self.send_failed_payment_webhook(
                booking,
                payment,
                "evt_failed_email002",
            )

        with self.captureOnCommitCallbacks(execute=True):
            second_response = self.send_failed_payment_webhook(
                booking,
                payment,
                "evt_failed_email003",
            )

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 200)

        # Customer and admin each receive only one notification.
        self.assertEqual(mock_send.call_count, 2)
        
    @override_settings(RAZORPAY_WEBHOOK_SECRET="test_webhook_secret")
    @patch("events.email_service.EmailMultiAlternatives.send", return_value=1)
    def test_failed_payment_email_is_skipped_if_payment_becomes_successful(
        self,
        mock_send,
    ):
        booking, payment = self.create_paid_booking()

        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            response = self.send_failed_payment_webhook(
                booking,
                payment,
                "evt_failed_email004",
            )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(callbacks)

        # Simulate a successful payment before the email callback executes.
        payment.refresh_from_db()
        payment.status = EventPayment.PaymentStatus.SUCCESS
        payment.save(update_fields=["status", "updated_at"])

        # Execute the callbacks captured from the webhook transaction.
        for callback in callbacks:
            callback()

        mock_send.assert_not_called()


class CreateRazorpayOrderAPITests(TestCase):

    def setUp(self):
        self.client = APIClient()

        self.user = User.objects.create_user(
            username="orderstudent",
            email="orderstudent@example.com",
            password="TestPassword123!",
        )

        self.host_user = User.objects.create_user(
            username="orderhost",
            email="orderhost@example.com",
            password="TestPassword123!",
        )

        self.host = EventHostProfile.objects.create(
            user=self.host_user,
            organization="Order Test Organization",
            is_approved=True,
            is_verified=True,
        )

        now = timezone.now()

        self.event = Event.objects.create(
            host=self.host,
            title="Order Test Workshop",
            slug="order-test-workshop",
            description="Order test event",
            event_type=Event.EventType.PAID,
            price=500,
            city="Chennai",
            start_datetime=now + timedelta(days=10),
            end_datetime=now + timedelta(days=10, hours=2),
            booking_start=now - timedelta(days=1),
            booking_end=now + timedelta(days=5),
            capacity=10,
            status=Event.EventStatus.PUBLISHED,
        )

        self.booking = EventBooking.objects.create(
            event=self.event,
            user=self.user,
            booking_reference="IKT-ORDERTEST001",
            booking_type=EventBooking.BookingType.INDIVIDUAL,
            quantity=1,
            total_amount=500,
            status=EventBooking.BookingStatus.PENDING,
            expires_at=now + timedelta(minutes=15),
            attendee_details=[
                {
                    "attendee_name": "Order Student",
                    "attendee_email": "orderstudent@example.com",
                    "attendee_phone": "9876543210",
                }
            ],
        )

        self.url = "/api/event-platform/payments/create-order/"

        self.client.force_authenticate(user=self.user)

    @patch("events.views.get_razorpay_client")
    def test_successful_order_creation(self, mock_client):
        razorpay = MagicMock()
        mock_client.return_value = razorpay

        razorpay.order.create.return_value = {
            "id": "order_test_created001",
            "amount": 50000,
            "currency": "INR",
        }

        response = self.client.post(
            self.url,
            {"booking_reference": self.booking.booking_reference},
            format="json",
        )

        self.assertEqual(response.status_code, 201)

        payment = EventPayment.objects.get(booking=self.booking)

        self.assertEqual(
            payment.razorpay_order_id,
            "order_test_created001",
        )
        self.assertEqual(payment.order_creation_status, "created")

        razorpay.order.create.assert_called_once()

    @patch("events.views.get_razorpay_client")
    def test_existing_order_is_returned_without_creating_another(
        self,
        mock_client,
    ):
        payment = EventPayment.objects.create(
            booking=self.booking,
            amount=500,
            razorpay_order_id="order_existing001",
            order_creation_status="created",
        )

        response = self.client.post(
            self.url,
            {"booking_reference": self.booking.booking_reference},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["order_id"], "order_existing001")

        mock_client.assert_not_called()

    @patch("events.views.get_razorpay_client")
    def test_order_creation_timeout_marks_payment_uncertain(
        self,
        mock_client,
    ):
        razorpay = MagicMock()
        mock_client.return_value = razorpay

        razorpay.order.create.side_effect = TimeoutError(
            "Simulated Razorpay timeout"
        )

        response = self.client.post(
            self.url,
            {"booking_reference": self.booking.booking_reference},
            format="json",
        )

        self.assertEqual(response.status_code, 502)

        payment = EventPayment.objects.get(booking=self.booking)

        self.assertEqual(payment.order_creation_status, "uncertain")
        self.assertFalse(payment.razorpay_order_id)

    def test_expired_booking_cannot_create_order(self):
        self.booking.expires_at = timezone.now() - timedelta(minutes=1)
        self.booking.save()

        response = self.client.post(
            self.url,
            {"booking_reference": self.booking.booking_reference},
            format="json",
        )

        self.assertEqual(response.status_code, 400)

        self.assertFalse(
            EventPayment.objects.filter(booking=self.booking).exists()
        )



    @patch("events.views.get_razorpay_client")
    def test_uncertain_order_is_recovered(self, mock_client):
        payment = EventPayment.objects.create(
            booking=self.booking,
            amount=500,
            order_creation_status="uncertain",
        )

        razorpay = MagicMock()
        mock_client.return_value = razorpay

        razorpay.order.all.return_value = {
            "items": [
                {
                    "id": "order_recovered001",
                    "receipt": self.booking.booking_reference,
                    "amount": 50000,
                    "currency": "INR",
                }
            ]
        }

        response = self.client.post(
            self.url,
            {"booking_reference": self.booking.booking_reference},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["order_id"], "order_recovered001")

        payment.refresh_from_db()

        self.assertEqual(
            payment.razorpay_order_id,
            "order_recovered001",
        )
        self.assertEqual(payment.order_creation_status, "created")

        razorpay.order.create.assert_not_called()



    @patch("events.views.get_razorpay_client")
    def test_uncertain_order_without_match_is_not_recreated(
        self,
        mock_client,
    ):
        payment = EventPayment.objects.create(
            booking=self.booking,
            amount=500,
            order_creation_status="uncertain",
        )

        razorpay = MagicMock()
        mock_client.return_value = razorpay

        razorpay.order.all.return_value = {"items": []}

        response = self.client.post(
            self.url,
            {"booking_reference": self.booking.booking_reference},
            format="json",
        )

        self.assertEqual(response.status_code, 409)

        payment.refresh_from_db()

        self.assertFalse(payment.razorpay_order_id)
        self.assertEqual(payment.order_creation_status, "uncertain")

        razorpay.order.create.assert_not_called()


    @patch("events.views.get_razorpay_client")
    def test_order_lookup_failure_preserves_uncertain_status(
        self,
        mock_client,
    ):
        payment = EventPayment.objects.create(
            booking=self.booking,
            amount=500,
            order_creation_status="uncertain",
        )

        razorpay = MagicMock()
        mock_client.return_value = razorpay
        razorpay.order.all.side_effect = Exception("Razorpay unavailable")

        response = self.client.post(
            self.url,
            {"booking_reference": self.booking.booking_reference},
            format="json",
        )

        self.assertEqual(response.status_code, 502)

        payment.refresh_from_db()

        self.assertEqual(payment.order_creation_status, "uncertain")
        self.assertFalse(payment.razorpay_order_id)
        razorpay.order.create.assert_not_called()
        
        
    @patch("events.views.get_razorpay_client")
    def test_active_order_creation_returns_conflict(
        self,
        mock_client,
    ):
        payment = EventPayment.objects.create(
            booking=self.booking,
            amount=500,
            order_creation_status="creating",
            order_creation_started_at=timezone.now(),
        )

        response = self.client.post(
            self.url,
            {"booking_reference": self.booking.booking_reference},
            format="json",
        )

        self.assertEqual(response.status_code, 409)
        mock_client.assert_not_called()

        payment.refresh_from_db()
        self.assertEqual(payment.order_creation_status, "creating")
        
    @patch("events.views.get_razorpay_client")
    def test_stale_order_creation_is_reconciled(
        self,
        mock_client,
    ):
        payment = EventPayment.objects.create(
            booking=self.booking,
            amount=500,
            order_creation_status="creating",
            order_creation_started_at=timezone.now() - timedelta(minutes=2),
        )

        razorpay = MagicMock()
        mock_client.return_value = razorpay

        razorpay.order.all.return_value = {
            "items": [
                {
                    "id": "order_stale_recovered",
                    "receipt": self.booking.booking_reference,
                    "amount": 50000,
                    "currency": "INR",
                }
            ]
        }

        response = self.client.post(
            self.url,
            {"booking_reference": self.booking.booking_reference},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["order_id"], "order_stale_recovered")

        payment.refresh_from_db()
        self.assertEqual(payment.order_creation_status, "created")
        self.assertIsNone(payment.order_creation_started_at)

        razorpay.order.create.assert_not_called()
        
        
    @patch("events.views.get_razorpay_client")
    def test_booking_expiring_during_order_creation_is_not_attached(
        self,
        mock_client,
    ):
        razorpay = MagicMock()
        mock_client.return_value = razorpay

        def create_order(_data):
            EventBooking.objects.filter(
                id=self.booking.id
            ).update(
                expires_at=timezone.now() - timedelta(minutes=1)
            )

            return {
                "id": "order_expired_booking001",
                "amount": 50000,
                "currency": "INR",
            }

        razorpay.order.create.side_effect = create_order

        response = self.client.post(
            self.url,
            {"booking_reference": self.booking.booking_reference},
            format="json",
        )

        self.assertEqual(response.status_code, 409)

        payment = EventPayment.objects.get(booking=self.booking)

        self.assertFalse(payment.razorpay_order_id)
        # self.assertEqual(payment.order_creation_status, "creating")
        self.assertEqual(payment.order_creation_status, "uncertain")
        self.assertIsNone(payment.order_creation_started_at)

        razorpay.order.create.assert_called_once()
        
        

@override_settings(
    ADMIN_NOTIFICATION_EMAIL="team@iktaraa.com",
    DEFAULT_FROM_EMAIL="no-reply@iktaraa.com",
)
class EventLifecycleAPITests(TestCase):

    def setUp(self):
        self.client = APIClient()

        self.host_user = User.objects.create_user(
            username="lifecycle_host",
            email="host@example.com",
            password="TestPassword123!",
        )

        self.host = EventHostProfile.objects.create(
            user=self.host_user,
            organization="Lifecycle Test Organization",
            is_approved=True,
            is_verified=True,
        )

        self.category = EventCategory.objects.create(
            name="Music",
            slug="music",
            label="Music",
            is_active=True,
        )

        self.client.force_authenticate(user=self.host_user)

    def event_payload(self, slug="lifecycle-test-event"):
        now = timezone.now().replace(microsecond=0)
        start = now + timedelta(days=7)

        return {
            "title": "Lifecycle Test Event",
            "slug": slug,
            "short_description": "A test event",
            "description": "Testing the Iktaraa event approval lifecycle.",
            "category": self.category.pk,
            "event_type": "free",
            "price": "0",
            "venue_name": "Test Hall",
            "address": "Test Address",
            "comforts": [],
            "google_maps_url": "",
            "city": "Chennai",
            "is_online": False,
            "online_meeting_url": "",
            "start_datetime": start.isoformat(),
            "end_datetime": (start + timedelta(hours=2)).isoformat(),
            "booking_start": now.isoformat(),
            "booking_end": (start - timedelta(days=1)).isoformat(),
            "capacity": 50,
            "status": "published",
        }

    def create_event(self, status=Event.EventStatus.PENDING, slug="test-event"):
        now = timezone.now()
        start = now + timedelta(days=7)

        return Event.objects.create(
            host=self.host,
            category=self.category,
            title="Lifecycle Test Event",
            slug=slug,
            description="Testing event lifecycle.",
            city="Chennai",
            start_datetime=start,
            end_datetime=start + timedelta(hours=2),
            booking_start=now,
            booking_end=start - timedelta(days=1),
            capacity=50,
            status=status,
        )

    def response_items(self, response):
        data = response.data
        if isinstance(data, dict) and "results" in data:
            return data["results"]
        return data

    @patch(
        "events.email_service.EmailMultiAlternatives.send",
        return_value=1,
    )
    def test_host_submission_creates_pending_event_and_notifies_team(
        self,
        mock_send,
    ):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                reverse("host-event-list-create"),
                self.event_payload(),
                format="json",
            )

        self.assertEqual(response.status_code, 201)

        event = Event.objects.get(slug="lifecycle-test-event")

        # The server must force PENDING, ignoring submitted status.
        self.assertEqual(event.status, Event.EventStatus.PENDING)
        self.assertEqual(event.host, self.host)

        notification = EventLifecycleNotification.objects.get(
            event=event,
            notification_type=(
                EventLifecycleNotification.NotificationType.EVENT_SUBMITTED
            ),
            recipient_email="team@iktaraa.com",
        )

        self.assertIsNotNone(notification.sent_at)
        mock_send.assert_called_once()

    def test_pending_event_is_hidden_from_public_list(self):
        event = self.create_event(
            status=Event.EventStatus.PENDING,
            slug="pending-public-test",
        )

        response = self.client.get(
            reverse("public-event-list")
        )

        self.assertEqual(response.status_code, 200)

        returned_ids = [
            item["id"] for item in self.response_items(response)
        ]

        self.assertNotIn(event.pk, returned_ids)

    def test_host_can_see_pending_and_closed_events(self):
        pending_event = self.create_event(
            status=Event.EventStatus.PENDING,
            slug="host-pending-test",
        )

        closed_event = self.create_event(
            status=Event.EventStatus.CLOSED,
            slug="host-closed-test",
        )

        response = self.client.get(
            reverse("host-event-list-create")
        )

        self.assertEqual(response.status_code, 200)

        returned_ids = [
            item["id"] for item in self.response_items(response)
        ]

        self.assertIn(pending_event.pk, returned_ids)
        self.assertIn(closed_event.pk, returned_ids)

    def test_host_cannot_change_status_through_pk_update_endpoint(self):
        event = self.create_event(
            status=Event.EventStatus.PENDING,
            slug="status-pk-test",
        )

        response = self.client.patch(
            reverse(
                "host-event-detail-update",
                kwargs={"pk": event.pk},
            ),
            {
                "title": "Updated Event Title",
                "status": "published",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        event.refresh_from_db()

        self.assertEqual(event.title, "Updated Event Title")
        self.assertEqual(event.status, Event.EventStatus.PENDING)

    def test_host_cannot_change_status_through_slug_update_endpoint(self):
        event = self.create_event(
            status=Event.EventStatus.PENDING,
            slug="status-slug-test",
        )

        response = self.client.patch(
            reverse(
                "host-event-detail",
                kwargs={"slug": event.slug},
            ),
            {
                "title": "Updated Through Slug",
                "status": "published",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        event.refresh_from_db()

        self.assertEqual(event.title, "Updated Through Slug")
        self.assertEqual(event.status, Event.EventStatus.PENDING)

    @patch(
        "events.email_service.EmailMultiAlternatives.send",
        return_value=1,
    )
    def test_admin_approval_publishes_event_and_notifies_host(
        self,
        mock_send,
    ):
        event = self.create_event(
            status=Event.EventStatus.PENDING,
            slug="admin-approval-test",
        )

        request = RequestFactory().post("/admin/events/event/")
        request.user = User.objects.create_superuser(
            username="lifecycle_admin",
            email="admin@example.com",
            password="AdminPassword123!",
        )
        request._messages = MagicMock()

        event_admin = EventAdmin(Event, admin.site)

        event_admin.publish_selected_events(
            request,
            Event.objects.filter(pk=event.pk),
        )

        event.refresh_from_db()

        self.assertEqual(event.status, Event.EventStatus.PUBLISHED)

        notification = EventLifecycleNotification.objects.get(
            event=event,
            notification_type=(
                EventLifecycleNotification.NotificationType.EVENT_APPROVED
            ),
            recipient_email="host@example.com",
        )

        self.assertIsNotNone(notification.sent_at)
        mock_send.assert_called_once()

    @patch(
        "events.email_service.EmailMultiAlternatives.send",
        return_value=1,
    )
    def test_admin_closure_closes_event_and_notifies_host(
        self,
        mock_send,
    ):
        event = self.create_event(
            status=Event.EventStatus.PUBLISHED,
            slug="admin-closure-test",
        )

        request = RequestFactory().post("/admin/events/event/")
        request.user = User.objects.create_superuser(
            username="closure_admin",
            email="closure-admin@example.com",
            password="AdminPassword123!",
        )
        request._messages = MagicMock()

        event_admin = EventAdmin(Event, admin.site)

        event_admin.close_selected_events(
            request,
            Event.objects.filter(pk=event.pk),
        )

        event.refresh_from_db()

        self.assertEqual(event.status, Event.EventStatus.CLOSED)

        notification = EventLifecycleNotification.objects.get(
            event=event,
            notification_type=(
                EventLifecycleNotification.NotificationType.EVENT_CLOSED
            ),
            recipient_email="host@example.com",
        )

        self.assertIsNotNone(notification.sent_at)
        mock_send.assert_called_once()

    def test_closed_event_is_hidden_from_public_list(self):
        event = self.create_event(
            status=Event.EventStatus.CLOSED,
            slug="closed-public-test",
        )

        response = self.client.get(
            reverse("public-event-list")
        )

        self.assertEqual(response.status_code, 200)

        returned_ids = [
            item["id"] for item in self.response_items(response)
        ]

        self.assertNotIn(event.pk, returned_ids)
