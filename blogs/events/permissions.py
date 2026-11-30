from django.core.exceptions import ObjectDoesNotExist
from rest_framework.permissions import BasePermission


class IsApprovedEventHost(BasePermission):
    message = (
        "You must be an approved event host "
        "to perform this action."
    )

    def has_permission(self, request, view):
        user = request.user

        if not user or not user.is_authenticated:
            return False

        try:
            host_profile = user.event_host_profile
        except ObjectDoesNotExist:
            return False

        return (
            host_profile.is_verified
            and host_profile.is_approved
        )