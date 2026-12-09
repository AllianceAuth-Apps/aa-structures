"""Command to preload eveuniverse object for migration to Structures 2."""

from typing_extensions import override

from django.core.management.base import BaseCommand, CommandError
from eveuniverse.models import EveEntity, EveMoon, EvePlanet, EveSolarSystem, EveType

from allianceauth.services.hooks import get_extension_logger
from app_utils.esi import fetch_esi_status

from structures.models import Notification, StarbaseDetailFuel, Structure, StructureItem

logger = get_extension_logger(__name__)


class Command(BaseCommand):
    """Preload missing eveuniverse objects for migrating to eveuniverse with release 2."""

    help = "Preload missing eveuniverse objects in preparation for migrating to eveuniverse with release 2."

    @override
    def handle(self, *args, **options):
        if not fetch_esi_status().is_ok:
            raise CommandError("ESI currently not available. Aborting.")
        logger.info("Running command for preloading eveuniverse objects.")
        models_map = [
            (Notification, "sender", EveEntity),
            (StarbaseDetailFuel, "eve_type", EveType),
            (Structure, "eve_moon", EveMoon),
            (Structure, "eve_planet", EvePlanet),
            (Structure, "eve_solar_system", EveSolarSystem),
            (Structure, "eve_type", EveType),
            (StructureItem, "eve_type", EveType),
        ]
        for (
            structures_model,
            structures_field,
            eveuniverse_model,
        ) in models_map:
            ids_target = {
                value
                for value in structures_model.objects.values_list(
                    f"{structures_field}_id", flat=True
                )
                if value is not None
            }
            ids_current = set(eveuniverse_model.objects.values_list("id", flat=True))
            ids_diff = ids_target.difference(ids_current)
            if ids_diff:
                logger.info("%s: Missing IDs: %s", structures_model.__name__, ids_diff)
                self.stdout.write(
                    f"{structures_model.__name__}: Need to fetch {len(ids_diff)} "
                    "missing object(s) from ESI."
                )
            else:
                logger.info("%s: No missing IDs", structures_model.__name__)
                self.stdout.write(f"{structures_model.__name__}: OK")
            eveuniverse_model.objects.bulk_get_or_create_esi(ids=ids_target)
        logger.info("Preloading eveuniverse objects completed")
        self.stdout.write(self.style.SUCCESS("DONE"))
