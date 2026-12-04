from django.urls import path
from .views import (
    EventListView,
    EventCategoryListView,
    EventLanguageListView,
    EventDetailView,
    HostEventListCreateView,
    EventHostApplicationView,
    MyEventHostProfileView,
    HostEventDetailView,
    EventBookingCreateView,
    CreateRazorpayOrderView,
    VerifyRazorpayPaymentView,
    RazorpayWebhookView,
    AdminRefundReconciliationView,
    HostEventDetailUpdateView,
    MyEventBookingHistoryView,
)

urlpatterns = [
    # Public event APIs
    path("", EventListView.as_view(), name="event-list"),
    path("events/", EventListView.as_view(), name="public-event-list"),
    path("events/<slug:slug>/", EventDetailView.as_view(), name="public-event-detail"),
    
    path(
        "categories/",
        EventCategoryListView.as_view(),
        name="event-category-list",
    ),
    path(
        "bookings/my/",
        MyEventBookingHistoryView.as_view(),
        name="my-event-bookings",
    ),

    path(
        "event-languages/",
        EventLanguageListView.as_view(),
        name="event-language-list",
    ),
    # Host management
    path(
        "host/manage/",
        HostEventListCreateView.as_view(),
        name="host-event-list-create",
    ),
    path(
        "host/manage/<int:pk>/",
        HostEventDetailUpdateView.as_view(),
        name="host-event-detail-update",
    ),
    path(
        "host/apply/",
        EventHostApplicationView.as_view(),
        name="event-host-application",
    ),
    path(
        "host/me/",
        MyEventHostProfileView.as_view(),
        name="my-event-host-profile",
    ),
    path(
        "host/manage/<slug:slug>/",
        HostEventDetailView.as_view(),
        name="host-event-detail",
    ),

    # Bookings
    path(
        "bookings/create/",
        EventBookingCreateView.as_view(),
        name="event-booking-create",
    ),

    # Razorpay payments
    path(
        "payments/create-order/",
        CreateRazorpayOrderView.as_view(),
        name="create-razorpay-order",
    ),
    path(
        "payments/verify/",
        VerifyRazorpayPaymentView.as_view(),
        name="verify-razorpay-payment",
    ),
    path(
        "payments/webhook/",
        RazorpayWebhookView.as_view(),
        name="razorpay-webhook",
    ),
    # Admin refund reconciliation
    path(
        "admin/payments/<int:payment_id>/reconcile-refund/",
        AdminRefundReconciliationView.as_view(),
        name="admin-reconcile-refund",
    ),

    # Backward compatibility for existing event detail URLs
    path("<slug:slug>/", EventDetailView.as_view(), name="event-detail"),
]