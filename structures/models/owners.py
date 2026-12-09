"""Owner related models for Structures."""

import datetime as dt
import json
import os
import re
from collections.abc import Iterable
from email.utils import format_datetime, parsedate_to_datetime
from http import HTTPStatus
from typing import Any

from typing_extensions import override

from django.contrib.auth.models import Group, User
from django.core.exceptions import ObjectDoesNotExist
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models, transaction
from django.db.models import F
from django.utils.timezone import now
from django.utils.translation import gettext_lazy as _
from esi.errors import TokenError
from esi.exceptions import HTTPClientError, HTTPServerError
from esi.models import Token
from eveuniverse.models import EveMoon, EvePlanet, EveSolarSystem, EveType

from allianceauth.authentication.models import CharacterOwnership
from allianceauth.eveonline.models import EveCorporationInfo
from allianceauth.notifications import notify
from allianceauth.services.hooks import get_extension_logger
from app_utils.allianceauth import notify_admins
from app_utils.datetime import DATETIME_FORMAT
from app_utils.helpers import chunks

from structures import __title__
from structures.app_settings import (
    STRUCTURES_ADMIN_NOTIFICATIONS_ENABLED,
    STRUCTURES_DEVELOPER_MODE,
    STRUCTURES_ESI_DIRECTOR_ERROR_MAX_RETRIES,
    STRUCTURES_FEATURE_CUSTOMS_OFFICES,
    STRUCTURES_FEATURE_SKYHOOKS,
    STRUCTURES_FEATURE_STARBASES,
    STRUCTURES_HOURS_UNTIL_STALE_NOTIFICATION,
    STRUCTURES_NOTIFICATION_SYNC_GRACE_MINUTES,
    STRUCTURES_NOTIFICATIONS_ARCHIVING_ENABLED,
    STRUCTURES_STRUCTURE_SYNC_GRACE_MINUTES,
)
from structures.constants import EveGroupId, EveTypeId
from structures.managers import OwnerManager
from structures.models.eveuniverse import EveSovereigntyMap
from structures.models.notifications import (
    EveEntity,
    GeneratedNotification,
    Notification,
    NotificationType,
    Webhook,
)
from structures.models.structures_1 import Structure, StructureItem
from structures.models.structures_2 import (
    PocoDetails,
    StarbaseDetail,
    StarbaseDetailFuel,
)
from structures.providers import esi

logger = get_extension_logger(__name__)

# items closer than this to a starbase in meters are assumed to belong to it
STARBASE_ITEM_MAX_DISTANCE = 100_000


class General(models.Model):  # noqa: DJ008
    """Meta model for global app permissions"""

    class Meta:
        managed = False
        default_permissions = ()
        permissions = (
            ("basic_access", "Can access this app and view public pages"),
            ("view_corporation_structures", "Can view corporation structures"),
            ("view_alliance_structures", "Can view alliance structures"),
            ("view_all_structures", "Can view all structures"),
            ("add_structure_owner", "Can add new structure owner"),
            (
                "view_all_unanchoring_status",
                "Can view unanchoring timers for all structures the user can see",
            ),
            ("view_structure_fit", "Can view structure fit"),
        )


class Owner(models.Model):  # noqa: PLR0904
    """A corporation that owns structures"""

    class RotateCharactersType(models.TextChoices):
        """Type of sync to rotate characters for."""

        STRUCTURES = "structures"
        NOTIFICATIONS = "notifications"

        @property
        def last_used_at_name(self) -> str:
            """Name of last used at property."""
            if self is self.STRUCTURES:
                return "structures_last_used_at"
            if self is self.NOTIFICATIONS:
                return "notifications_last_used_at"
            raise NotImplementedError(f"Not defined for: {self}")

        @property
        def esi_cache_duration(self) -> int:
            """ESI cache duration in seconds."""
            if self is self.STRUCTURES:
                return 3600
            if self is self.NOTIFICATIONS:
                return 600
            raise NotImplementedError(f"Not defined for: {self}")

    # PK
    corporation = models.OneToOneField(
        EveCorporationInfo,
        primary_key=True,
        on_delete=models.CASCADE,
        related_name="structure_owner",
        verbose_name=_("corporation"),
        help_text=_("Corporation owning structures"),
    )
    # regular
    are_pocos_public = models.BooleanField(
        default=False,
        verbose_name=_("are pocos public"),
        help_text=_("whether pocos of this owner are shown on public POCO page"),
    )
    assets_last_update_at = models.DateTimeField(
        null=True,
        default=None,
        blank=True,
        verbose_name=_("assets last update at"),
        help_text=_("when the last successful update happened"),
    )
    character_ownership = models.ForeignKey(
        CharacterOwnership,
        on_delete=models.SET_DEFAULT,
        default=None,
        null=True,
        blank=True,
        related_name="+",
        help_text="OUTDATED. Has been replaced by OwnerCharacter",  # TODO: Remove
    )
    forwarding_last_update_at = models.DateTimeField(
        null=True,
        default=None,
        blank=True,
        verbose_name=_("forwarding last update at"),
        help_text=_("When the last successful update happened"),
    )
    has_default_pings_enabled = models.BooleanField(
        default=True,
        verbose_name=_("has default pings enabled"),
        help_text=_(
            "To enable or disable pinging of notifications for this owner "
            "e.g. with @everyone and @here"
        ),
    )
    is_active = models.BooleanField(
        default=True,
        verbose_name=_("is active"),
        help_text=_("Whether this owner is currently included in the sync process"),
    )
    is_alliance_main = models.BooleanField(
        default=False,
        verbose_name=_("is alliance main"),
        help_text=_(
            "Whether alliance wide notifications "
            "are forwarded for this owner (e.g. sov notifications)"
        ),
    )
    is_included_in_service_status = models.BooleanField(
        default=True,
        verbose_name=_("is included in service status"),
        help_text=_(
            "Whether the sync status of this owner is included in "
            "the overall status of this services"
        ),
    )
    is_up = models.BooleanField(
        null=True,
        default=None,
        editable=False,
        verbose_name=_("is up"),
        help_text=_("Whether all services for this owner are currently up"),
    )
    notifications_last_update_at = models.DateTimeField(
        null=True,
        default=None,
        blank=True,
        verbose_name=_("notifications last update at"),
        help_text=_("When the last successful update happened"),
    )
    ping_groups = models.ManyToManyField(
        Group,
        default=None,
        blank=True,
        related_name="+",
        verbose_name=_("ping groups"),
        help_text=_("Groups to be pinged for each notification. "),
    )
    structures_last_update_at = models.DateTimeField(
        null=True,
        default=None,
        blank=True,
        verbose_name=_("structures last update at"),
        help_text=_("When the last successful update happened"),
    )
    webhooks = models.ManyToManyField(
        "Webhook",
        default=None,
        blank=True,
        related_name="owners",
        verbose_name=_("webhooks"),
        help_text=_("Notifications are sent to these webhooks."),
    )

    objects = OwnerManager()

    class Meta:
        verbose_name = _("owner")
        verbose_name_plural = _("owners")

    def __str__(self) -> str:
        return str(self.corporation.corporation_name)

    def __repr__(self):
        return (
            f"{self.__class__.__name__}(pk={self.pk}, corporation='{self.corporation}')"
        )

    @override
    def save(self, *args, **kwargs) -> None:
        """Ensure only one owner per alliance is the alliance main."""
        if self.is_alliance_main:
            Owner.objects.filter(
                corporation__alliance_id=self.corporation.alliance_id
            ).exclude(corporation__alliance_id__isnull=True).update(
                is_alliance_main=False
            )
            if "update_fields" in kwargs:
                u = set(kwargs["update_fields"])
                u.add("is_alliance_main")
                kwargs["update_fields"] = u
        super().save(*args, **kwargs)

    @property
    def is_structure_sync_fresh(self) -> bool:
        """True if last sync happened with grace time, else False."""
        return bool(
            self.structures_last_update_at
        ) and self.structures_last_update_at > (
            now() - dt.timedelta(minutes=STRUCTURES_STRUCTURE_SYNC_GRACE_MINUTES)
        )

    @property
    def is_notification_sync_fresh(self) -> bool:
        """True if last sync happened with grace time, else False."""
        return bool(
            self.notifications_last_update_at
        ) and self.notifications_last_update_at > (
            now() - dt.timedelta(minutes=STRUCTURES_NOTIFICATION_SYNC_GRACE_MINUTES)
        )

    @property
    def is_forwarding_sync_fresh(self) -> bool:
        """True if last sync happened with grace time, else False."""
        return bool(
            self.forwarding_last_update_at
        ) and self.forwarding_last_update_at > (
            now() - dt.timedelta(minutes=STRUCTURES_NOTIFICATION_SYNC_GRACE_MINUTES)
        )

    @property
    def is_assets_sync_fresh(self) -> bool:
        """True if last sync happened with grace time, else False."""
        return bool(self.assets_last_update_at) and self.assets_last_update_at > (
            now() - dt.timedelta(minutes=STRUCTURES_STRUCTURE_SYNC_GRACE_MINUTES)
        )

    @property
    def are_all_syncs_ok(self) -> bool:
        """returns true if they have been no errors
        and last syncing occurred within alloted time for all sync categories
        """
        return (
            self.is_structure_sync_fresh
            and self.is_notification_sync_fresh
            and self.is_forwarding_sync_fresh
            and self.is_assets_sync_fresh
        )

    def update_is_up(self) -> bool:
        """Check if all services for this owner are up, notify admins if necessary
        and store result.
        """

        def fresh_str(value: bool) -> str:
            return "up" if value else "down"

        is_up = self.are_all_syncs_ok
        if (
            STRUCTURES_ADMIN_NOTIFICATIONS_ENABLED
            and self.is_included_in_service_status
        ):
            if self.is_up and is_up is False:
                title = f"{__title__}: Services are down for {self}"
                msg = (
                    f"Structure services for {self} are down. "
                    "Admin action is likely required to restore services.\n"
                    f"- Structures: {fresh_str(self.is_structure_sync_fresh)}\n"
                    f"- Notifications: {fresh_str(self.is_notification_sync_fresh)}\n"
                    f"- Forwarding: {fresh_str(self.is_forwarding_sync_fresh)}\n"
                    f"- Assets: {fresh_str(self.is_assets_sync_fresh)}\n"
                )
                notify_admins(message=msg, title=title, level="danger")
            elif self.is_up is False and is_up:
                title = f"{__title__}: Services restored for {self}"
                msg = f"Structure services for {self} have been restored. "
                notify_admins(message=msg, title=title, level="success")
            elif self.is_up is None and is_up:
                title = f"{__title__}: Services enabled {self}"
                msg = f"Structure services for {self} have been enabled. "
                notify_admins(message=msg, title=title, level="success")
        if self.is_up != is_up:
            self.is_up = is_up
            self.save(update_fields=["is_up"])
        return is_up

    def add_character(
        self, character_ownership: CharacterOwnership
    ) -> "OwnerCharacter":
        """Add character to this owner.

        Raises ValueError when character does not belong to owner's corporation.
        """
        if (
            character_ownership.character.corporation_id
            != self.corporation.corporation_id
        ):
            raise ValueError(
                f"Character {character_ownership.character} does not belong "
                "to owner corporation."
            )
        obj: OwnerCharacter = self.characters.get_or_create(
            character_ownership=character_ownership
        )[0]
        obj.reset()
        return obj

    def valid_characters_count(self) -> int:
        """Count of valid owner characters."""
        return self.characters.filter(is_enabled=True).count()

    def has_sov(self, eve_solar_system: EveSolarSystem) -> bool:
        """Determine whether this owner has sov in the given solar system."""
        return EveSovereigntyMap.objects.corporation_has_sov(
            eve_solar_system=eve_solar_system, corporation=self.corporation
        )

    def disable_character_with_error_threshold(
        self,
        character: "OwnerCharacter",
        reason: str,
        max_allowed_errors: int = 0,
    ) -> None:
        """Disable character and notify it's owner and admins about it
        when to many errors have occurred for this character.

        Args:
        - character: Character to disable
        - reason: User friendly reason for the deletion
        - max_allowed_errors: Maximum number of allowed errors for this type of error
        """
        if character.error_count < max_allowed_errors:
            character.increase_error_count()
            return

        character.disable(reason)

        title = f"{__title__}: {self}: Character has been disabled"
        level = "warning"
        message = (
            f"{character.character_ownership}: {reason}\n"
            "This character caused too many errors and has been disabled. "
            "Administrator action is required to resolve this issue."
        )
        notify(
            user=character.character_ownership.user,
            title=title,
            message=message,
            level=level,
        )
        if not self.valid_characters_count():
            message += (
                " This owner has no configured characters anymore "
                "and it's services are now down."
            )
            level = "danger"

        notify_admins(title=f"FYI: {title}", message=message, level=level)

    def delete_character(self, character: "OwnerCharacter", reason: str) -> None:
        """Delete character and notify it's owner and admin about the reason

        Args:
        - character: Character this error refers to
        - reason: User friendly reason for the deletion
        """
        character.delete()

        title = f"{__title__}: {self}: Invalid character has been removed"
        level = "warning"
        message = (
            f"{character.character_ownership}: {reason}\n"
            "Your character is no longer valid for syncing this owner and has been removed. "
        )
        notify(
            user=character.character_ownership.user,
            title=title,
            message=message,
            level=level,
        )
        if not self.valid_characters_count():
            message += (
                " This owner has no valid characters anymore "
                "and it's services are now down."
            )
            level = "danger"
        notify_admins(title=f"FYI: {title}", message=message, level=level)

    def _rotate_character(
        self,
        character: "OwnerCharacter",
        ignore_schedule: bool,
        rotate_characters: RotateCharactersType,
    ) -> None:
        """Rotate this character such that all are spread evenly
        across the ESI cache duration for each ESI call.
        """
        time_since_last_used = (
            (
                now() - getattr(character, rotate_characters.last_used_at_name)
            ).total_seconds()
            if getattr(character, rotate_characters.last_used_at_name)
            else None
        )
        try:
            minimum_time_between_rotations = max(
                rotate_characters.esi_cache_duration / self.valid_characters_count(),
                60,
            )
        except ZeroDivisionError:
            minimum_time_between_rotations = rotate_characters.esi_cache_duration
        if (
            ignore_schedule
            or not time_since_last_used
            or time_since_last_used >= minimum_time_between_rotations
        ):
            setattr(character, rotate_characters.last_used_at_name, now())
            character.save()

    def fetch_token(
        self,
        rotate_characters: RotateCharactersType | None = None,
        ignore_schedule: bool = False,
    ) -> Token:
        """Fetch a valid token for the owner and return it.

        Args:
            rotate_characters: For which sync type to rotate through characters \
                with every new call
            ignore_schedule: Ignore current schedule when rotating

        Raises TokenError when no valid token can be provided.
        """
        order_by_last_used = (
            rotate_characters.last_used_at_name
            if rotate_characters
            else "notifications_last_used_at"
        )
        enabled_characters: models.QuerySet[OwnerCharacter] = self.characters.filter(
            is_enabled=True
        ).order_by(order_by_last_used)
        for character in enabled_characters:
            if (
                character.character_ownership.character.corporation_id
                != self.corporation.corporation_id
            ):
                corporation_name = self.corporation.corporation_name
                self.delete_character(
                    character=character,
                    reason=f"Character is no longer a member of {corporation_name}",
                )
                continue

            if not character.character_ownership.user.has_perm(
                "structures.add_structure_owner"
            ):
                self.delete_character(
                    character=character,
                    reason="Character no longer has permission to sync",
                )
                continue

            token = character.valid_token()
            if not token:
                if not character.has_token():
                    self.delete_character(
                        character=character,
                        reason="Character has no valid token anymore",
                    )
                else:  # token could not be refreshed, e.g. during an SSO outage
                    logger.warning(
                        "%s: Token for character %s currently not valid. Skipping.",
                        self,
                        character,
                    )
                continue

            found_character = character
            break  # leave the for loop if we have found a valid token

        else:
            raise TokenError(
                f"{self}: No valid character found for sync. "
                "Service down for this owner."
            )

        if rotate_characters:
            self._rotate_character(
                character=found_character,
                ignore_schedule=ignore_schedule,
                rotate_characters=rotate_characters,
            )
        return token

    def _report_esi_issue(self, action: str, ex: Exception, token: Token):
        """Report an ESI issue to admins."""
        message = f"{self}: Failed to {action} from ESI with token {token} due to {ex}"
        logger.warning(message, exc_info=True)

    def update_structures_esi(self, user: User | None = None):
        """Updates all structures from ESI."""
        token = self.fetch_token(rotate_characters=self.RotateCharactersType.STRUCTURES)
        is_ok = self._fetch_upwell_structures(token)

        if STRUCTURES_FEATURE_CUSTOMS_OFFICES:
            is_ok &= self._fetch_custom_offices(token)

        if STRUCTURES_FEATURE_STARBASES:
            is_ok &= self._fetch_starbases(token)

        if is_ok:
            self.structures_last_update_at = now()
            self.save(update_fields=["structures_last_update_at"])
            if user:
                self._send_report_to_user(
                    topic="structures", topic_count=self.structures.count(), user=user
                )

    def _remove_structures_not_returned_from_esi(
        self, existing_structures: models.QuerySet, new_structures: Iterable[dict]
    ):
        """Remove structures no longer returned from ESI."""
        ids_local = {x.id for x in existing_structures}
        ids_from_esi = {x["structure_id"] for x in new_structures}
        ids_to_remove = ids_local - ids_from_esi
        if len(ids_to_remove) > 0:
            existing_structures.filter(id__in=ids_to_remove).delete()
            logger.info(
                "Removed %d structures which apparently no longer exist.",
                len(ids_to_remove),
            )

    def _fetch_locations_for_assets(
        self, item_ids: Iterable[int], token: Token
    ) -> dict:
        """Fetch locations for given asset items from ESI."""
        item_ids = list(item_ids)
        logger.info(
            "%s: Fetching locations for %d assets from ESI", self, len(item_ids)
        )
        locations_data = []
        for item_ids_chunk in chunks(item_ids, 999):
            try:
                locations_data_chunk = (
                    esi.client.Assets.PostCorporationsCorporationIdAssetsLocations(
                        corporation_id=self.corporation.corporation_id,
                        body=item_ids_chunk,
                        token=token,
                    )
                ).results(use_etag=False)
            except HTTPClientError as ex:
                if ex.status_code == HTTPStatus.NOT_FOUND:
                    continue
                raise ex

            locations_data += locations_data_chunk

        locations = {
            obj.item_id: {"x": obj.position.x, "y": obj.position.y, "z": obj.position.z}
            for obj in locations_data
        }
        return locations

    def _fetch_upwell_structures(self, token: Token) -> bool:
        """Fetches Upwell structures from ESI an reports whether it was successful."""
        # fetch main list of structure for this corporation
        try:
            structures_objs = (
                esi.client.Corporation.GetCorporationsCorporationIdStructures(
                    corporation_id=self.corporation.corporation_id,
                    token=token,
                ).results(use_etag=False)
            )
        except (HTTPClientError, HTTPServerError) as ex:
            self._report_esi_issue("fetch corporation structures", ex, token)
            return False

        structures = [obj.model_dump() for obj in structures_objs]

        # fetch additional information for structures
        if not structures:
            is_ok = True
            logger.info("%s: No Upwell structures retrieved from ESI", self)
        else:
            is_ok = self._fetch_universe_infos_for_structures(token, structures)
            is_ok &= self._store_structure_updates(structures)
            self._resolve_metenox_moons()

        if STRUCTURES_DEVELOPER_MODE:
            self._store_raw_data("structures", structures)

        self._remove_structures_not_returned_from_esi(
            existing_structures=self.structures.filter_upwell_structures(),
            new_structures=structures,
        )
        return is_ok

    def _fetch_universe_infos_for_structures(
        self, token: Token, structures: list[dict]
    ) -> bool:
        count = 0
        existing_names = dict(
            self.structures.filter(
                id__in=[s["structure_id"] for s in structures]
            ).values_list("id", "name")
        )
        for s in structures:
            try:
                structure_info_obj = (
                    esi.client.Universe.GetUniverseStructuresStructureId(
                        structure_id=s["structure_id"],
                        token=token,
                    )
                ).result(use_etag=False)
            except (HTTPClientError, HTTPServerError) as ex:
                if ex.status_code == HTTPStatus.NOT_FOUND:
                    logger.error(
                        "Failed to fetch structure with ID #%d belonging to %s, "
                        "because the character '%s' is missing docking rights.",
                        s["structure_id"],
                        self,
                        token.character_name,
                    )
                else:
                    self._report_esi_issue(
                        f"fetch structure #{s['structure_id']}", ex, token
                    )
                # Don't clobber a previously resolved name on a transient failure.
                s["name"] = existing_names.get(s["structure_id"]) or "(no data)"
            else:
                structure_info = structure_info_obj.model_dump()
                count += 1
                s["name"] = Structure.extract_name_from_esi_response(
                    structure_info["name"]
                )
                s["position"] = structure_info["position"]

        logger.info(
            "%s: Fetched universe infos for %d / %d Upwell structures from ESI",
            self,
            count,
            len(structures),
        )
        return count == len(structures)

    def _store_structure_updates(self, structures: list[dict]) -> bool:
        count = 0
        for s in structures:
            try:
                Structure.objects.update_or_create_from_dict(s, self)
            except (HTTPServerError, HTTPClientError) as ex:
                logger.error(
                    "%s: Failed to store update for structure with ID %s: %s",
                    self,
                    s["structure_id"],
                    ex,
                )
            else:
                count += 1
        logger.info(
            "%s: Stored updates for %d/%d upwell structures",
            self,
            count,
            len(structures),
        )
        return count == len(structures)

    def _resolve_metenox_moons(self):
        """Add moons to all unresolved metenox structures."""
        s: Structure
        for s in self.structures.filter(
            eve_type__eve_group=EveGroupId.UPWELL_MOON_DRILL,
            eve_moon__isnull=True,
            position_x__isnull=False,
            position_y__isnull=False,
            position_z__isnull=False,
        ):
            try:
                celestial = s.eve_solar_system.nearest_celestial(
                    x=s.position_x,
                    y=s.position_y,
                    z=s.position_z,
                    group_id=EveGroupId.MOON,
                )
            except (HTTPClientError, HTTPServerError) as ex:
                logger.warning(
                    "%s: Failed to get moon celestial for %s: %s ",
                    self,
                    s.eve_solar_system,
                    ex,
                )
                continue

            if not celestial or not isinstance(celestial.eve_object, EveMoon):
                continue

            s.eve_moon = celestial.eve_object
            s.save()
            logger.info("%s: Resolved moon for Metenox: %s", self, s.name)

    def _fetch_custom_offices(self, token: Token) -> bool:
        """Fetch custom offices from ESI for this owner.

        Return True when successful, else False.
        """
        structures = {}
        try:
            pocos = esi.client.Planetary_Interaction.GetCorporationsCorporationIdCustomsOffices(
                corporation_id=self.corporation.corporation_id,
                token=token,
            ).results(use_etag=False)

            if not pocos:
                logger.info("%s: No custom offices retrieved from ESI", self)

            else:
                pocos_2 = {row.office_id: row for row in pocos}
                office_ids = list(pocos_2.keys())
                locations = self._fetch_locations_for_assets(office_ids, token)
                names = self._fetch_names_for_pocos(office_ids, token)

                # making sure we have all solar systems loaded
                # incl. their planets for later name matching
                solar_system_ids = {int(obj.system_id) for obj in pocos}
                for solar_system_id in solar_system_ids:
                    EveSolarSystem.objects.get_or_create_esi(
                        id=solar_system_id,
                        include_children=True,
                        wait_for_children=True,
                        enabled_sections=[EveSolarSystem.Section.PLANETS],
                    )

                structures.update(
                    self._compile_pocos_for_structures(pocos_2, locations, names)
                )

                self._store_poco_details(structures, pocos_2)

            if STRUCTURES_DEVELOPER_MODE:
                self._store_raw_data("customs_offices", structures)

        except (HTTPClientError, HTTPServerError) as ex:
            self._report_esi_issue("fetch custom offices", ex, token)
            return False

        self._remove_structures_not_returned_from_esi(
            existing_structures=self.structures.filter_customs_offices(),
            new_structures=structures.values(),
        )
        return True

    def _store_poco_details(self, structures: dict, pocos_2: dict):
        logger.info("%s: Storing updates for %d customs offices", self, len(structures))
        for office_id, structure in structures.items():
            try:
                poco = pocos_2[office_id]
            except KeyError:
                logger.warning(
                    "%s: No details found for this POCO: %d", self, office_id
                )
                continue

            standing_level = PocoDetails.StandingLevel.from_esi(poco.standing_level)
            structure_obj, _ = Structure.objects.update_or_create_from_dict(
                structure, self
            )
            PocoDetails.objects.update_or_create(
                structure=structure_obj,
                defaults={
                    "alliance_tax_rate": poco.alliance_tax_rate,
                    "allow_access_with_standings": poco.allow_access_with_standings,
                    "allow_alliance_access": poco.allow_alliance_access,
                    "bad_standing_tax_rate": poco.bad_standing_tax_rate,
                    "corporation_tax_rate": poco.corporation_tax_rate,
                    "excellent_standing_tax_rate": poco.excellent_standing_tax_rate,
                    "good_standing_tax_rate": poco.good_standing_tax_rate,
                    "neutral_standing_tax_rate": poco.neutral_standing_tax_rate,
                    "reinforce_exit_end": poco.reinforce_exit_end,
                    "reinforce_exit_start": poco.reinforce_exit_start,
                    "standing_level": standing_level,
                    "terrible_standing_tax_rate": poco.terrible_standing_tax_rate,
                },
            )

    def _compile_pocos_for_structures(
        self, pocos_2: dict, locations: dict, names
    ) -> dict:
        structures = {}
        for office_id, poco in pocos_2.items():
            planet_name = names.get(office_id, "")
            if planet_name:
                try:
                    eve_planet = EvePlanet.objects.get(name=planet_name)
                except EvePlanet.DoesNotExist:
                    name = ""
                    planet_id = None
                else:
                    planet_id = eve_planet.id
                    name = eve_planet.eve_type.name
            else:
                name = None
                planet_id = None

            reinforce_exit_start = dt.datetime(
                year=2000,
                month=1,
                day=1,
                hour=poco.reinforce_exit_start,
                tzinfo=dt.timezone.utc,
            )
            reinforce_hour = reinforce_exit_start + dt.timedelta(hours=1)
            structure = {
                "structure_id": office_id,
                "type_id": EveTypeId.CUSTOMS_OFFICE,
                "corporation_id": self.corporation.corporation_id,
                "name": name if name else "",
                "system_id": poco.system_id,
                "reinforce_hour": reinforce_hour.hour,
                "state": Structure.State.UNKNOWN,
            }
            if planet_id:
                structure["planet_id"] = planet_id

            if office_id in locations:
                structure["position"] = locations[office_id]

            structures[office_id] = structure

        return structures

    def _fetch_names_for_pocos(self, item_ids: list, token: Token) -> dict:
        logger.info(
            "%s: Fetching names for %d custom office names from ESI",
            self,
            len(item_ids),
        )
        names_data = []
        for item_ids_chunk in chunks(item_ids, 999):
            try:
                names_data_chunk = (
                    esi.client.Assets.PostCorporationsCorporationIdAssetsNames(
                        body=item_ids_chunk,
                        corporation_id=self.corporation.corporation_id,
                        token=token,
                    )
                ).results(use_etag=False)
            except HTTPClientError as ex:
                if ex.status_code == HTTPStatus.NOT_FOUND:
                    continue
                raise ex

            names_data += names_data_chunk

        names = {x.item_id: _extract_planet_name_from_asset(x.name) for x in names_data}
        return names

    def _fetch_starbases(self, token: Token) -> bool:
        """Fetch starbases from ESI for this owner.

        Return True when successful, else False.
        """
        try:
            character: OwnerCharacter = self.characters.get(
                character_ownership__character__character_id=token.character_id
            )
        except ObjectDoesNotExist:
            return False

        structures = []
        try:
            starbases_data = (
                esi.client.Corporation.GetCorporationsCorporationIdStarbases(
                    corporation_id=self.corporation.corporation_id,
                    token=token,
                )
            ).results(use_etag=False)
            if not starbases_data:
                logger.info("%s: This corporation has no starbases.", self)

            else:
                starbases_data = {obj.starbase_id: obj for obj in starbases_data}
                names = self._fetch_starbases_names(starbases_data.keys(), token)
                locations = self._fetch_locations_for_assets(
                    starbases_data.keys(), token
                )
                structures += self._convert_starbases_to_structures(
                    starbases_data, names, locations
                )

                self._store_updates_for_starbases(token, structures)

            if STRUCTURES_DEVELOPER_MODE:
                self._store_raw_data("starbases", structures)

        except (HTTPClientError, HTTPServerError) as ex:
            if ex.status_code == HTTPStatus.FORBIDDEN:
                self.disable_character_with_error_threshold(
                    character=character,
                    reason=("This character is not a director or CEO"),
                    max_allowed_errors=STRUCTURES_ESI_DIRECTOR_ERROR_MAX_RETRIES,
                )
                return False

            self._report_esi_issue("fetch starbases", ex, token)
            return False

        self._remove_structures_not_returned_from_esi(
            existing_structures=self.structures.filter_starbases(),
            new_structures=structures,
        )
        character.reset_error_counter()
        return True

    def _store_updates_for_starbases(self, token, structures):
        logger.info("%s: Storing updates for %d starbases", self, len(structures))
        for structure in structures:
            structure_obj, _ = Structure.objects.update_or_create_from_dict(
                structure, self
            )
            detail = self._update_starbase_detail(structure=structure_obj, token=token)

            fuel_expires_at = detail.calc_fuel_expires()
            if fuel_expires_at:
                structure_obj.fuel_expires_at = fuel_expires_at
                structure_obj.save()

            if (
                structure_obj.state == Structure.State.POS_REINFORCED
                and structure_obj.state_timer_end
            ):
                GeneratedNotification.objects.get_or_create_from_structure(
                    structure=structure_obj,
                    notif_type=NotificationType.TOWER_REINFORCED_EXTRA,
                )

    def _convert_starbases_to_structures(
        self, starbases_data, names, locations
    ) -> list[dict]:
        structures = []
        for structure_id, starbase in starbases_data.items():
            try:
                name = names[structure_id]
            except KeyError:
                name = "Starbase"
            structure = {
                "corporation_id": self.corporation.corporation_id,
                "moon_id": starbase.moon_id,
                "name": name,
                "state_timer_end": starbase.reinforced_until,
                "state": starbase.state,
                "structure_id": structure_id,
                "system_id": starbase.system_id,
                "type_id": starbase.type_id,
                "unanchors_at": starbase.unanchor_at,
            }
            if structure_id in locations:
                structure["position"] = locations[structure_id]
            structures.append(structure)

        return structures

    def _fetch_starbases_names(self, item_ids: Iterable, token: Token) -> dict:
        item_ids = list(item_ids)
        logger.info("%s: Fetching names for %d starbases from ESI", self, len(item_ids))
        names_data = []
        for item_ids_chunk in chunks(item_ids, 999):
            try:
                names_data_chunk = (
                    esi.client.Assets.PostCorporationsCorporationIdAssetsNames(
                        body=item_ids_chunk,
                        corporation_id=self.corporation.corporation_id,
                        token=token,
                    )
                ).results(use_etag=False)
            except HTTPClientError as ex:
                if ex.status_code == HTTPStatus.NOT_FOUND:
                    continue
                raise ex

            names_data += names_data_chunk

        names = {x.item_id: x.name for x in names_data}
        return names

    def _update_starbase_detail(self, structure, token: Token) -> StarbaseDetail:
        """Update detail for the starbase from ESI."""
        operation = (
            esi.client.Corporation.GetCorporationsCorporationIdStarbasesStarbaseId(
                corporation_id=structure.owner.corporation.corporation_id,
                starbase_id=structure.id,
                system_id=structure.eve_solar_system.id,
                token=token,
            )
        )
        data, response = operation.result(use_etag=False, return_response=True)
        last_modified_at = parsedate_to_datetime(
            response.headers.get("Last-Modified", format_datetime(now()))
        )
        defaults = {
            "allow_alliance_members": data.allow_alliance_members,
            "allow_corporation_members": data.allow_corporation_members,
            "anchor_role": StarbaseDetail.Role.from_esi(data.anchor),
            "attack_if_at_war": data.attack_if_at_war,
            "attack_if_other_security_status_dropping": (
                data.attack_if_other_security_status_dropping
            ),
            "attack_security_status_threshold": data.attack_security_status_threshold,
            "attack_standing_threshold": data.attack_standing_threshold,
            "fuel_bay_take_role": StarbaseDetail.Role.from_esi(data.fuel_bay_take),
            "fuel_bay_view_role": StarbaseDetail.Role.from_esi(data.fuel_bay_view),
            "last_modified_at": last_modified_at,
            "offline_role": StarbaseDetail.Role.from_esi(data.offline),
            "online_role": StarbaseDetail.Role.from_esi(data.online),
            "unanchor_role": StarbaseDetail.Role.from_esi(data.unanchor),
            "use_alliance_standings": data.use_alliance_standings,
        }
        for fuel in data.fuels:
            EveType.objects.get_or_create_esi(id=fuel.type_id)
        with transaction.atomic():
            detail, _ = StarbaseDetail.objects.update_or_create(
                structure=structure, defaults=defaults
            )
            detail.fuels.all().delete()
            for fuel in data.fuels:
                StarbaseDetailFuel.objects.create(
                    eve_type_id=fuel.type_id,
                    detail=detail,
                    quantity=fuel.quantity,
                )
        return detail

    def add_or_remove_timers_from_notifications(self):
        """Add/remove timers from esi and generated notification of this owner."""
        self.notification_set.add_or_remove_timers()
        self.generatednotification_set.add_or_remove_timers()

    def fetch_notifications_esi(self, user: User | None = None) -> None:
        """Fetch notifications for this owner from ESI and process them."""
        notifications_count_all = 0
        token = self.fetch_token(
            rotate_characters=self.RotateCharactersType.NOTIFICATIONS
        )
        notifications = self._fetch_notifications_from_esi(token)
        notifications_count_new = self._store_notifications(notifications)
        self._process_moon_notifications()
        if notifications_count_new > 0:
            logger.info(
                "%s: Received %d new notifications from ESI",
                self,
                notifications_count_new,
            )
            notifications_count_all += notifications_count_new
        else:
            logger.info("%s: No new notifications received from ESI", self)

        self.notifications_last_update_at = now()
        self.save(update_fields=["notifications_last_update_at"])
        if user:
            self._send_report_to_user(
                topic="notifications",
                topic_count=notifications_count_all,
                user=user,
            )

    def _fetch_notifications_from_esi(self, token: Token) -> list[dict]:
        """fetching all notifications from ESI for current owner"""
        notifications = esi.client.Character.GetCharactersCharacterIdNotifications(
            character_id=token.character_id, token=token
        ).results(use_etag=False)
        if STRUCTURES_DEVELOPER_MODE:
            self._store_raw_data("notifications", notifications)
        if STRUCTURES_NOTIFICATIONS_ARCHIVING_ENABLED:
            self._store_raw_notifications(notifications)
        logger.debug(
            "%s: Processing %d notifications received from ESI",
            self,
            len(notifications),
        )
        return notifications

    def _store_raw_notifications(self, notifications):
        """Store notifications to disk in continuous file per corp."""
        folder_name = "structures_notifications_archive"
        os.makedirs(folder_name, exist_ok=True)
        corporation_id = self.corporation.corporation_id
        now_str = now().date().isoformat()
        filename = f"{folder_name}/notifications_{corporation_id}_{now_str}.txt"
        logger.info(
            "%s: Storing notifications into archive file: %s", self, format(filename)
        )
        with open(file=filename, mode="a", encoding="utf-8") as file:
            now_str_2 = now().strftime(DATETIME_FORMAT)
            file.write(f"[{now_str_2}] {self.corporation.corporation_ticker}:\n")
            json.dump(
                notifications, file, cls=DjangoJSONEncoder, sort_keys=True, indent=4
            )
            file.write("\n")

    def _store_notifications(self, notifications: list) -> int:
        """Store new notifications in database.
        Returns number of newly created objects.
        """
        # identify new notifications
        existing_notification_ids = set(
            self.notification_set.values_list("notification_id", flat=True)
        )
        new_notifications = [
            obj
            for obj in notifications
            if obj.notification_id not in existing_notification_ids
        ]
        # create new notification objects
        for notification in new_notifications:
            if notification.sender_type == "other":
                sender = None
            else:
                sender, _ = EveEntity.objects.get_or_create_esi(
                    id=notification.sender_id
                )
            # at least one type has a trailing white space
            # which we need to remove
            notif_type = notification.type.strip()
            Notification.objects.create(
                notification_id=notification.notification_id,
                owner=self,
                sender=sender,
                timestamp=notification.timestamp,
                notif_type=notif_type,
                text=notification.text,
                is_read=notification.is_read,
                last_updated=now(),
                created=now(),
            )
        return len(new_notifications)

    def _process_moon_notifications(self):
        """processes notifications for timers if any"""
        empty_refineries = Structure.objects.filter(
            owner=self,
            eve_type__eve_group_id=EveGroupId.REFINERY,
            eve_moon__isnull=True,
        )
        if empty_refineries.exists():
            logger.info(
                "%s: Trying to find moons for up to %d refineries which have no moon.",
                self,
                empty_refineries.count(),
            )
            notifications = (
                self.notification_set.filter(
                    notif_type__in=NotificationType.relevant_for_moonmining()
                )
                .select_related("owner", "sender")
                .order_by("timestamp")
            )
            structure_id_2_moon_id = {}
            for notification in notifications:
                parsed_text = notification.parsed_text()
                moon_id = parsed_text["moonID"]
                structure_id = parsed_text["structureID"]
                structure_id_2_moon_id[structure_id] = moon_id
            for refinery in empty_refineries:
                if refinery.id in structure_id_2_moon_id:
                    logger.info("%s: Updating moon for structure %s", self, refinery)
                    eve_moon, _ = EveMoon.objects.get_or_create_esi(
                        id=structure_id_2_moon_id[refinery.id]
                    )
                    refinery.eve_moon = eve_moon
                    refinery.save()

    def send_new_notifications(self, user: User | None = None):
        """Forward all new notification of this owner to configured webhooks."""
        notifications_count = 0
        cutoff_dt_for_stale = now() - dt.timedelta(
            hours=STRUCTURES_HOURS_UNTIL_STALE_NOTIFICATION
        )
        my_filter = {
            "notif_type__in": (
                Webhook.objects.enabled_notification_types()
                & NotificationType.relevant_for_forwarding()
            ),
            "is_sent": False,
            "timestamp__gte": cutoff_dt_for_stale,
        }
        new_eve_notifications: models.QuerySet[Notification] = (
            self.notification_set.filter(**my_filter)
            .select_related("owner", "sender", "owner__corporation")
            .order_by("timestamp")
        )
        for notif in new_eve_notifications:
            notif.send_to_configured_webhooks()
            notifications_count += 1

        new_generated_notifications: models.QuerySet[GeneratedNotification] = (
            self.generatednotification_set.filter(**my_filter)
            .select_related("owner", "owner__corporation")
            .order_by("timestamp")
        )
        for notif in new_generated_notifications:
            notif.send_to_configured_webhooks()
            notifications_count += 1

        if (
            not new_eve_notifications.exists()
            and not new_generated_notifications.exists()
        ):
            logger.info("%s: No new notifications found for forwarding", self)

        self.forwarding_last_update_at = now()
        self.save(update_fields=["forwarding_last_update_at"])
        if user:
            self._send_report_to_user(
                topic="notifications", topic_count=notifications_count, user=user
            )

    def _send_report_to_user(self, topic: str, topic_count: int, user: User):
        message_details = f"{topic_count} {topic} synced."
        message = _(
            "Syncing of %(topic)s for %(owner)s %(result)s.\n %(message_details)s"
        ) % {
            "topic": topic,
            "owner": self.corporation.corporation_name,
            "result": _("completed successfully"),
            "message_details": message_details,
        }
        notify(
            user,
            title=_("%(title)s: %(topic)s updated for %(owner)s: %(result)s")
            % {
                "title": _(__title__),
                "topic": topic,
                "owner": self.corporation.corporation_name,
                "result": _("OK"),
            },
            message=message,
            level="success",
        )

    def _store_raw_data(self, name: str, data: Any):
        """store raw data for debug purposes"""
        with open(
            f"{name}_raw_{self.corporation.corporation_id}.json", "w", encoding="utf-8"
        ) as file:
            json.dump(data, file, cls=DjangoJSONEncoder, sort_keys=True, indent=4)

    def update_asset_esi(self, user: User | None = None):
        """Update assets from ESI."""
        token = self.fetch_token()
        assets_data = self._fetch_owner_assets_from_esi(token)
        self._store_items_for_upwell_structures(assets_data)
        self._store_items_for_starbases(assets_data)
        if STRUCTURES_FEATURE_SKYHOOKS:
            self._update_skyhooks_from_assets(assets_data)
            skyhooks = self.structures.filter_skyhooks().filter(
                eve_planet__isnull=True,
                position_x__isnull=False,
                position_y__isnull=False,
                position_z__isnull=False,
            )
            if skyhooks.exists():
                _resolve_skyhook_planets(skyhooks)

        if user:
            self._send_report_to_user(
                topic="assets", topic_count=self.structures.count(), user=user
            )

    def _fetch_owner_assets_from_esi(self, token: Token) -> dict:
        assets_raw = esi.client.Assets.GetCorporationsCorporationIdAssets(
            corporation_id=self.corporation.corporation_id,
            token=token,
        ).results(use_etag=False)
        assets = {obj.item_id: obj.model_dump() for obj in assets_raw}
        locations = self._fetch_locations_for_assets(assets.keys(), token)
        for item_id, asset in assets.items():
            asset["position"] = locations.get(item_id)
        return assets

    def _store_items_for_upwell_structures(self, assets_data: dict):
        structure_ids = set(
            self.structures.filter_upwell_structures().values_list("id", flat=True)
        )
        assets_in_structures = {id: {} for id in structure_ids}
        for item_id, item in assets_data.items():
            location_id = item["location_id"]
            if location_id in structure_ids and item["location_flag"] not in [
                StructureItem.LocationFlag.CORP_DELIVERIES,
                StructureItem.LocationFlag.OFFICE_FOLDER,
                StructureItem.LocationFlag.SECONDARY_STORAGE,
                StructureItem.LocationFlag.AUTOFIT,
            ]:
                assets_in_structures[location_id][item_id] = item

        structure: Structure
        for structure in self.structures.all():
            structure_items = []
            if structure.id in assets_in_structures:
                structure_assets = assets_in_structures[structure.id]
                has_fitting = any(
                    True
                    for asset in structure_assets.values()
                    if asset["location_flag"]
                    != StructureItem.LocationFlag.QUANTUM_CORE_ROOM
                )
                has_core = any(
                    True
                    for asset in structure_assets.values()
                    if asset["location_flag"]
                    == StructureItem.LocationFlag.QUANTUM_CORE_ROOM
                )
                structure.has_fitting = has_fitting
                structure.has_core = has_core
                structure.save()

                structure_items.extend(
                    StructureItem.from_esi_asset(asset, structure)
                    for asset in structure_assets.values()
                )

            structure.update_items(structure_items)
            structure.reevaluate_jump_fuel_alerts()

        self.assets_last_update_at = now()
        self.save(update_fields=["assets_last_update_at"])

    def _store_items_for_starbases(self, assets_raw: dict):
        relevant_assets = {
            item_id: item
            for item_id, item in assets_raw.items()
            if item["location_type"] == "solar_system"
            and item["location_flag"] == "AutoFit"
            and item["position"]
        }
        for structure in self.structures.filter_starbases().filter(
            position_x__isnull=False, position_y__isnull=False, position_z__isnull=False
        ):
            structure_items = []
            for item_id, item in relevant_assets.items():
                if (
                    item["location_id"] == structure.eve_solar_system_id
                    and item_id != structure.id
                    and structure.distance_to_object(
                        item["position"]["x"],
                        item["position"]["y"],
                        item["position"]["z"],
                    )
                    < STARBASE_ITEM_MAX_DISTANCE
                ):
                    structure_items.append(
                        StructureItem.from_esi_asset(item, structure)
                    )
            structure.update_items(structure_items)

    def _update_skyhooks_from_assets(self, assets_data: dict):
        skyhooks = {
            item_id: item
            for item_id, item in assets_data.items()
            if item["type_id"] == EveTypeId.ORBITAL_SKYHOOK
            and item["location_type"] == "solar_system"
            and item["location_flag"] == "AutoFit"
            and item["is_singleton"]
            and item["position"]
        }
        structures = [
            {
                "corporation_id": self.corporation.corporation_id,
                "type_id": item["type_id"],
                "position": item["position"],
                "structure_id": item["item_id"],
                "system_id": item["location_id"],
            }
            for item in skyhooks.values()
        ]

        for s in structures:
            Structure.objects.update_or_create_from_dict(s, self)

        self._remove_structures_not_returned_from_esi(
            existing_structures=self.structures.filter_skyhooks(),
            new_structures=structures,
        )

    @staticmethod
    def esi_scopes() -> list[str]:
        """Return all required ESI scopes."""
        scopes = [
            "esi-corporations.read_structures.v1",
            "esi-universe.read_structures.v1",
            "esi-characters.read_notifications.v1",
            "esi-assets.read_corporation_assets.v1",
        ]
        if STRUCTURES_FEATURE_CUSTOMS_OFFICES:
            scopes += ["esi-planets.read_customs_offices.v1"]
        if STRUCTURES_FEATURE_STARBASES:
            scopes += ["esi-corporations.read_starbases.v1"]
        return scopes


def _extract_planet_name_from_asset(text: str) -> str:
    """Extract name of planet from assert name for a customs office."""
    reg_ex = re.compile(r"Customs Office \((.+)\)")
    matches = reg_ex.match(text)
    return matches.group(1) if matches else ""


def _resolve_skyhook_planets(skyhooks: models.QuerySet[Structure]):
    """Update planets of Skyhooks."""
    for s in skyhooks:
        if not s.is_skyhook:
            continue

        try:
            celestial = s.eve_solar_system.nearest_celestial(
                x=s.position_x,
                y=s.position_y,
                z=s.position_z,
                group_id=EveGroupId.PLANET,
            )
        except (HTTPClientError, HTTPServerError, ValueError) as ex:
            logger.warning("%s: Failed to resolve planet for skyhook: %s", s, ex)
            continue

        if not celestial or not isinstance(celestial.eve_object, EvePlanet):
            logger.warning("%s: Failed to resolve planet for skyhook", s)
            continue

        s.eve_planet = celestial.eve_object
        s.name = celestial.eve_type.name
        s.save()
        logger.info("%s: Resolved planet for skyhook: %s", s.owner, s.eve_planet.name)


class OwnerCharacter(models.Model):
    """Character for syncing owner data with ESI."""

    owner = models.ForeignKey(
        Owner,
        on_delete=models.CASCADE,
        related_name="characters",
        verbose_name=_("owner"),
    )
    character_ownership = models.ForeignKey(
        CharacterOwnership,
        on_delete=models.CASCADE,
        related_name="+",
        verbose_name=_("character_ownership"),
        help_text="Character used for syncing",
    )
    structures_last_used_at = models.DateTimeField(
        null=True,
        default=None,
        editable=False,
        db_index=True,
        verbose_name=_("structures last used at"),
        help_text=_("When this character was last used for syncing structures"),
    )
    notifications_last_used_at = models.DateTimeField(
        null=True,
        default=None,
        editable=False,
        db_index=True,
        verbose_name=_("notifications last used at"),
        help_text=_("When this character was last used for syncing notifications"),
    )
    error_count = models.PositiveIntegerField(
        default=0,
        editable=False,
        verbose_name=_("error count"),
        help_text="Count of ESI errors which happened with this character.",
    )
    is_enabled = models.BooleanField(
        default=True,
        verbose_name=_("is enabled"),
        help_text=_("Disabled characters are not used for syncing owners"),
    )
    disabled_reason = models.TextField(default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("owner character")
        verbose_name_plural = _("owner characters")
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "character_ownership"], name="functional_pk_ownertoken"
            )
        ]

    def __str__(self) -> str:
        return (
            f"{self.owner.corporation.corporation_name}-"
            f"{self.character_ownership.character.character_name}"
        )

    def character_id(self) -> int:
        """Return character ID of this character."""
        return self.character_ownership.character.character_id

    def valid_token(self) -> Token | None:
        """Provide a valid token or None if none can be found."""
        return (
            Token.objects.filter(
                user=self.character_ownership.user,
                character_id=self.character_ownership.character.character_id,
            )
            .require_scopes(Owner.esi_scopes())
            .require_valid()
            .first()
        )

    def has_token(self) -> bool:
        """Report whether the character has a token with the required scopes,
        valid or not.
        """
        return (
            Token.objects.filter(
                user=self.character_ownership.user,
                character_id=self.character_ownership.character.character_id,
            )
            .require_scopes(Owner.esi_scopes())
            .exists()
        )

    def reset(self) -> None:
        """Resets a disabled owner character."""
        self.is_enabled = True
        self.disabled_reason = ""
        self.error_count = 0
        self.save()

    def reset_error_counter(self) -> None:
        """Reset the error counter"""
        self.error_count = 0
        self.save(update_fields=["error_count"])

    def disable(self, reason: str = "") -> None:
        """Disables a character."""
        self.is_enabled = False
        self.disabled_reason = reason
        self.save()

    def increase_error_count(self):
        """Increase error count of this character by one."""
        with transaction.atomic():
            self.error_count = F("error_count") + 1
            self.save(update_fields=["error_count"])
