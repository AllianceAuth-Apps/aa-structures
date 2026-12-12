"""Create the data some screenshots need beyond the generated structures.

Run inside the Django shell of the dev site, e.g.:

    python manage.py shell < test_data.py

Creates the structure fuel alert config from the first example in docs/user.md.
Can be run again: an existing config with the same timing gets the documented
ping type and color.
"""

from structures.models import FuelAlertConfig, Webhook

config, created = FuelAlertConfig.objects.update_or_create(
    start=72,
    end=24,
    repeat=12,
    defaults={
        "channel_ping_type": Webhook.PingType.HERE,
        "color": Webhook.Color.WARNING,
    },
)
print(f"Fuel alert config {'created' if created else 'updated'}: {config}")
