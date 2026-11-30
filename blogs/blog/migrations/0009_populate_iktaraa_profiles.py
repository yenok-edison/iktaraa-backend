
from django.conf import settings
from django.db import migrations


def populate_iktaraa_profiles(apps, schema_editor):
    IktaraaProfile = apps.get_model("blog", "IktaraaProfile")
    BlogReader = apps.get_model("blog", "BlogReader")

    app_label, model_name = settings.AUTH_USER_MODEL.split(".")
    User = apps.get_model(app_label, model_name)

    # Index existing reader profiles by their user ID.
    readers = {
        reader.user_id: reader
        for reader in BlogReader.objects.all().iterator()
    }

    # Create a common profile for every existing user.
    for user in User.objects.all().iterator():
        reader = readers.get(user.pk)

        if reader:
            full_name = reader.full_name
            is_email_verified = reader.is_email_verified
            last_login_at = reader.last_login_at
        else:
            name_parts = [
                getattr(user, "first_name", ""),
                getattr(user, "last_name", ""),
            ]
            full_name = " ".join(part for part in name_parts if part).strip()

            if not full_name:
                full_name = (
                    getattr(user, "email", "")
                    or getattr(user, "username", "")
                    or f"User {user.pk}"
                )

            # Do not assume an existing user's email is verified.
            is_email_verified = False
            last_login_at = None

        IktaraaProfile.objects.get_or_create(
            user_id=user.pk,
            defaults={
                "full_name": full_name,
                "is_email_verified": is_email_verified,
                "last_login_at": last_login_at,
                "mobile_number": "",
                "last_login_platform": "",
            },
        )


class Migration(migrations.Migration):

    dependencies = [
        ("blog", "0008_iktaraaprofile"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunPython(
            populate_iktaraa_profiles,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
