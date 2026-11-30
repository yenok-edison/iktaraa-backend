
import re
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password, make_password
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from rest_framework.test import APIClient
from rest_framework.authtoken.models import Token

from .models import IktaraaProfile, ReaderOTP


User = get_user_model()


class ReaderPasswordResetTests(TestCase):

    def setUp(self):
        self.client = APIClient()

        self.email = "passwordreset@example.com"
        self.old_password = "OldSecurePassword123!"

        self.user = User.objects.create_user(
            username=self.email,
            email=self.email,
            password=self.old_password,
        )

        self.profile = IktaraaProfile.objects.create(
            user=self.user,
            full_name="Password Reset Test",
            mobile_number="9876543210",
            is_email_verified=True,
        )

        self.request_url = reverse(
            "reader-password-reset-request"
        )

        self.verify_url = reverse(
            "reader-password-reset-verify"
        )

        self.confirm_url = reverse(
            "reader-password-reset-confirm"
        )

    def request_reset_otp(self):
        response = self.client.post(
            self.request_url,
            {"email": self.email},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)

        otp_code = re.search(
            r"\b\d{6}\b",
            mail.outbox[0].body,
        ).group()

        return otp_code

    def create_reset_otp(self, otp_code="123456"):
        return ReaderOTP.objects.create(
            user=self.user,
            purpose="password_reset",
            code_hash=make_password(otp_code),
            expires_at=timezone.now() + timedelta(minutes=5),
        )

    def test_request_password_reset_sends_otp(self):
        response = self.client.post(
            self.request_url,
            {"email": self.email},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)

        otp_record = ReaderOTP.objects.get(
            user=self.user,
            purpose="password_reset",
        )

        self.assertTrue(
            check_password(
                re.search(r"\b\d{6}\b", mail.outbox[0].body).group(),
                otp_record.code_hash,
            )
        )

    def test_request_reset_does_not_reveal_unknown_email(self):
        response = self.client.post(
            self.request_url,
            {"email": "unknown@example.com"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)

    def test_verify_valid_reset_otp(self):
        otp_code = "123456"
        otp_record = self.create_reset_otp(otp_code)

        response = self.client.post(
            self.verify_url,
            {
                "email": self.email,
                "otp": otp_code,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        otp_record.refresh_from_db()

        # Verification alone must not consume the OTP.
        self.assertFalse(otp_record.is_used)

    def test_confirm_password_reset_changes_password(self):
        otp_code = "123456"
        otp_record = self.create_reset_otp(otp_code)

        token = Token.objects.create(user=self.user)

        new_password = "NewSecurePassword456!"

        response = self.client.post(
            self.confirm_url,
            {
                "email": self.email,
                "otp": otp_code,
                "password": new_password,
                "password_confirm": new_password,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        self.user.refresh_from_db()
        otp_record.refresh_from_db()

        self.assertTrue(self.user.check_password(new_password))
        self.assertFalse(self.user.check_password(self.old_password))
        self.assertTrue(otp_record.is_used)

        # Existing shared authentication token must be invalidated.
        self.assertFalse(
            Token.objects.filter(key=token.key).exists()
        )

    def test_incorrect_otp_is_rejected(self):
        otp_record = self.create_reset_otp("123456")

        response = self.client.post(
            self.confirm_url,
            {
                "email": self.email,
                "otp": "654321",
                "password": "NewSecurePassword456!",
                "password_confirm": "NewSecurePassword456!",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)

        otp_record.refresh_from_db()
        self.assertEqual(otp_record.attempts, 1)
        self.assertFalse(otp_record.is_used)

    def test_expired_otp_is_rejected(self):
        otp_record = self.create_reset_otp("123456")

        otp_record.expires_at = timezone.now() - timedelta(minutes=1)
        otp_record.save(update_fields=["expires_at", "updated_at"])

        response = self.client.post(
            self.confirm_url,
            {
                "email": self.email,
                "otp": "123456",
                "password": "NewSecurePassword456!",
                "password_confirm": "NewSecurePassword456!",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)

        otp_record.refresh_from_db()
        self.assertTrue(otp_record.is_used)
        self.assertFalse(self.user.check_password("NewSecurePassword456!"))
