
import requests

from django.conf import settings
from decimal import Decimal
import razorpay

import logging
logger = logging.getLogger(__name__)


def get_razorpay_client():
    key_id = settings.RAZORPAY_KEY_ID
    key_secret = settings.RAZORPAY_KEY_SECRET

    if not key_id or not key_secret:
        raise ValueError(
            "Razorpay API credentials are not configured."
        )

    session = requests.Session()

    original_request = session.request

    def request_with_timeout(method, url, **kwargs):
        kwargs.setdefault("timeout", (5, 30))
        return original_request(method, url, **kwargs)

    session.request = request_with_timeout

    return razorpay.Client(
        auth=(key_id, key_secret),
        session=session,
    )



def refund_razorpay_payment(
    payment_id,
    amount_paise,
    booking_reference,
    idempotency_key=None,
):
    key_id = settings.RAZORPAY_KEY_ID
    key_secret = settings.RAZORPAY_KEY_SECRET

    if not key_id or not key_secret:
        raise ValueError(
            "Razorpay API credentials are not configured."
        )

    if not payment_id:
        raise ValueError("Payment ID is required.")

    if not isinstance(amount_paise, int) or amount_paise <= 0:
        raise ValueError("Refund amount must be a positive integer.")
    

    if not booking_reference:
        raise ValueError("Booking reference is required.")

    if idempotency_key is None:
        idempotency_key = f"refund-{booking_reference}"

    if (
        len(idempotency_key) < 10
        or not all(
            c.isalnum() or c in "-_"
            for c in idempotency_key
        )
    ):
        raise ValueError("Invalid refund idempotency key.")

    response = requests.post(
        f"https://api.razorpay.com/v1/payments/{payment_id}/refund",
        auth=(key_id, key_secret),
        headers={
            "Content-Type": "application/json",
            "X-Refund-Idempotency": idempotency_key,
        },
        json={
            "amount": amount_paise,
            "notes": {
                "booking_reference": booking_reference,
                "reason": "Booking could not be confirmed",
            },
        },
        timeout=(5, 30),
    )

    # response.raise_for_status()
    if not response.ok:
        logger.error("Razorpay refund failed: %s %s", response.status_code, response.text)
        response.raise_for_status()

    refund_data = response.json()

    if not refund_data.get("id"):
        raise ValueError("Razorpay returned no refund ID.")

    if refund_data.get("payment_id") != payment_id:
        raise ValueError("Refund payment ID does not match.")

    if refund_data.get("amount") != amount_paise:
        raise ValueError("Refund amount does not match.")

    if refund_data.get("currency") != "INR":
        raise ValueError("Refund currency does not match.")

    if refund_data.get("status") not in [
        "pending",
        "processed",
        "failed",
    ]:
        raise ValueError("Unexpected Razorpay refund status.")

    return refund_data
