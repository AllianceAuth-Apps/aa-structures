"""Script for creating generated notifications for testing."""

from datetime import timedelta
from random import randrange

from app_utils.scripts import start_django

start_django()


def main():
    from django.utils.timezone import now

    from allianceauth.eveonline.models import EveCorporationInfo

    from structures.models import Owner, Structure, Webhook
    from structures.tests.testdata.factories import (
        GeneratedNotificationFactory,
        StarbaseFactory,
    )

    # corporation the notifications will be generated for
    CORPORATION_ID = 1000127  # Guristas

    try:
        corporation = EveCorporationInfo.objects.get(corporation_id=CORPORATION_ID)
    except EveCorporationInfo.DoesNotExist:
        corporation = EveCorporationInfo.objects.create_corporation(CORPORATION_ID)
    owner, created = Owner.objects.get_or_create(
        corporation=corporation, defaults={"is_active": False}
    )
    if created and not owner.webhooks.exists():
        webhook = Webhook.objects.filter(is_active=True, is_default=True).first()
        if webhook:
            owner.webhooks.add(webhook)

    reinforced_until = now() + timedelta(hours=24)
    starbase = StarbaseFactory(
        id=randrange(1_700_000_000_000, 1_800_000_000_000),
        owner=owner,
        state=Structure.State.POS_REINFORCED,
        state_timer_end=reinforced_until,
    )
    notif = GeneratedNotificationFactory(
        owner=owner,
        details={"reinforced_until": reinforced_until.isoformat()},
        structures=[starbase],
    )
    print(f"Created new generated notification: {notif}")


if __name__ == "__main__":
    main()
