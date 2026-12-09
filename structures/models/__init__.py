"""Models for Structures."""

from structures.models.eveuniverse import EveSovereigntyMap, EveSpaceType
from structures.models.notifications import (
    FuelAlert,
    FuelAlertConfig,
    GeneratedNotification,
    JumpFuelAlert,
    JumpFuelAlertConfig,
    Notification,
    Webhook,
    get_default_notification_types,
)
from structures.models.owners import Owner, OwnerCharacter
from structures.models.structures_1 import Structure, StructureItem, StructureTag
from structures.models.structures_2 import (
    PocoDetails,
    StarbaseDetail,
    StarbaseDetailFuel,
    StructureService,
)

__all__ = [
    "EveSovereigntyMap",
    "EveSpaceType",
    "FuelAlert",
    "FuelAlertConfig",
    "GeneratedNotification",
    "JumpFuelAlert",
    "JumpFuelAlertConfig",
    "Notification",
    "Owner",
    "OwnerCharacter",
    "PocoDetails",
    "StarbaseDetail",
    "StarbaseDetailFuel",
    "Structure",
    "StructureItem",
    "StructureService",
    "StructureTag",
    "Webhook",
    "get_default_notification_types",
]
