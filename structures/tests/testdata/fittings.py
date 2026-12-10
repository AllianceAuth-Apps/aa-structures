"""Generate plausible fittings for Upwell structures and starbases."""

import random
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from django.utils.timezone import now
from eveuniverse.models import EveType

from structures.constants import EveGroupId, EveTypeId
from structures.core.starbases import StarbaseSize, fuel_per_hour, starbase_size
from structures.models import (
    StarbaseDetail,
    StarbaseDetailFuel,
    Structure,
    StructureItem,
    StructureService,
)
from structures.views.structures import Slot

ATTRIBUTE_RIG_SIZE = 1547
ATTRIBUTE_FIGHTER_TUBES = 2216

RIG_SIZE_LARGE = 3

FUEL_BLOCKS_PER_MODULE_AND_HOUR = 10
MISSING_CORE_CHANCE = 0.1


@dataclass(frozen=True)
class ServiceModule:
    """A service module and the services it provides."""

    type_id: int
    services: tuple[str, ...]
    refinery_only: bool = False
    large_only: bool = False

    def can_fit(self, structure: Structure, rig_size: int) -> bool:
        if self.large_only and rig_size < RIG_SIZE_LARGE:
            return False
        return (
            not self.refinery_only
            or structure.eve_type.eve_group_id == EveGroupId.REFINERY
        )


SERVICE_MODULES = [
    ServiceModule(35894, ("Clone Bay",)),
    ServiceModule(35892, ("Market Hub",), large_only=True),
    ServiceModule(35878, ("Manufacturing (Standard)",)),
    ServiceModule(
        35891,
        (
            "Blueprint Copying",
            "Material Efficiency Research",
            "Time Efficiency Research",
        ),
    ),
    ServiceModule(35886, ("Invention",)),
    ServiceModule(35899, ("Reprocessing",)),
    ServiceModule(45009, ("Moon Drilling",), refinery_only=True),
    ServiceModule(45537, ("Composite Reactions",), refinery_only=True),
]
SERVICES_BY_MODULE = {module.type_id: module.services for module in SERVICE_MODULES}

ANTICAPITAL_LAUNCHER = 35921
MULTIROLE_LAUNCHER = 35922
AMMO_BY_LAUNCHER = {
    ANTICAPITAL_LAUNCHER: 37844,  # Standup XL Cruise Missile
    MULTIROLE_LAUNCHER: 37846,  # Standup Cruise Missile
}

HIGH_MODULES = [
    ANTICAPITAL_LAUNCHER,
    MULTIROLE_LAUNCHER,
    35925,  # Standup Heavy Energy Neutralizer I
]
MEDIUM_MODULES = [
    35940,  # Standup Variable Spectrum ECM I
    35943,  # Standup Stasis Webifier I
    35947,  # Standup Target Painter I
    35949,  # Standup Focused Warp Disruptor I
]
LOW_MODULES = [
    35959,  # Standup Ballistic Control System I
    35962,  # Standup Missile Guidance Enhancer I
    35963,  # Standup Co-Processor Array I
    35965,  # Standup Reactor Control Unit I
]
RIGS_BY_SIZE = {
    2: [
        37216,  # Standup M-Set Missile Precision I
        37220,  # Standup M-Set Missile Projection I
        37234,  # Standup M-Set Enhanced Targeting System I
        43879,  # Standup M-Set Invention Cost Optimization I
        43920,  # Standup M-Set Equipment Manufacturing Material Efficiency I
    ],
    3: [
        37170,  # Standup L-Set Equipment Manufacturing Efficiency I
        37248,  # Standup L-Set Missile Flight Processor I
        37260,  # Standup L-Set Target Acquisition Array I
        46639,  # Standup L-Set Reprocessing Monitor I
    ],
    4: [
        37180,  # Standup XL-Set Ship Manufacturing Efficiency I
        37183,  # Standup XL-Set Laboratory Optimization I
        37268,  # Standup XL-Set Missile Fire Control Computer I
        46641,  # Standup XL-Set Reprocessing Monitor I
    ],
}
FIGHTERS = [
    47035,  # Standup Templar I
    47117,  # Standup Cyclops I
    47138,  # Standup Dragonfly I
    47139,  # Standup Firbolg I
    47140,  # Standup Einherji I
]
FUEL_BLOCK_BY_RACE = {
    "Amarr": 4247,  # Helium Fuel Block
    "Caldari": EveTypeId.NITROGEN_FUEL_BLOCK,
    "Gallente": 4312,  # Oxygen Fuel Block
    "Minmatar": 4246,  # Hydrogen Fuel Block
}
FUEL_BLOCKS = list(FUEL_BLOCK_BY_RACE.values())
CORE_BY_STRUCTURE_TYPE = {
    35825: 56203,  # Raitaru
    35826: 56206,  # Azbel
    35827: 56208,  # Sotiyo
    35832: 56201,  # Astrahus
    35833: 56204,  # Fortizar
    35834: 56207,  # Keepstar
    35835: 56202,  # Athanor
    35836: 56205,  # Tatara
}

STARBASE_DEFENSES = [
    16689,  # Large Artillery Battery
    16692,  # Large Railgun Battery
    16694,  # Large Beam Laser Battery
    16696,  # Cruise Missile Battery
    17178,  # Stasis Webification Battery
    17180,  # Sensor Dampening Battery
    17181,  # Warp Disruption Battery
    17182,  # Warp Scrambling Battery
    27672,  # Energy Neutralizing Battery
]
STARBASE_HARDENERS = [
    17184,  # Ballistic Deflection Array
    17185,  # Explosion Dampening Array
    17186,  # Heat Dissipation Array
    17187,  # Photon Scattering Array
]
STARBASE_FACILITIES = [
    12237,  # Ship Maintenance Array
    12239,  # Compression Array
    14343,  # Silo
    17621,  # Corporate Hangar Array
    33149,  # Personal Hangar Array
]
MAX_STARBASE_DEFENSES = {
    StarbaseSize.SMALL: 4,
    StarbaseSize.MEDIUM: 10,
    StarbaseSize.LARGE: 20,
}


def preload_types():
    """Fetch all types up front, so that generating fittings needs no ESI calls."""
    type_ids = {
        *SERVICES_BY_MODULE,
        *HIGH_MODULES,
        *MEDIUM_MODULES,
        *LOW_MODULES,
        *(type_id for rigs in RIGS_BY_SIZE.values() for type_id in rigs),
        *AMMO_BY_LAUNCHER.values(),
        *FUEL_BLOCKS,
        *CORE_BY_STRUCTURE_TYPE.values(),
        *STARBASE_DEFENSES,
        *STARBASE_HARDENERS,
        *STARBASE_FACILITIES,
        EveTypeId.STRONTIUM,
    }
    for type_id in type_ids:
        EveType.objects.get_or_create_esi(id=type_id)
    for type_id in FIGHTERS:
        # the details view needs the squadron size
        EveType.objects.get_or_create_esi(
            id=type_id, enabled_sections=[EveType.Section.DOGMAS]
        )


class FittingGenerator:
    """Add a random fitting to an Upwell structure.

    Fittings respect slot layout and module restrictions, but not CPU or powergrid.
    """

    def __init__(self, structure: Structure, item_ids: Iterator[int]):
        self._structure = structure
        self._item_ids = item_ids
        self._attributes = {
            obj.eve_dogma_attribute_id: int(obj.value)
            for obj in structure.eve_type.dogma_attributes.all()
        }

    def add_fitting(self, is_low_power: bool):
        """Fit the structure and create the services provided by its modules."""
        service_modules = self._pick_service_modules()
        high_modules = self._pick_modules(HIGH_MODULES, Slot.HIGH)
        rigs = RIGS_BY_SIZE[self._attributes[ATTRIBUTE_RIG_SIZE]]
        items = [
            *self._fit_slots("HiSlot", high_modules),
            *self._fit_slots(
                "MedSlot", self._pick_modules(MEDIUM_MODULES, Slot.MEDIUM)
            ),
            *self._fit_slots("LoSlot", self._pick_modules(LOW_MODULES, Slot.LOW)),
            *self._fit_slots(
                "RigSlot", random.sample(rigs, k=self._attributes[Slot.RIG])
            ),
            *self._fit_slots("ServiceSlot", service_modules),
            *self._make_ammo(high_modules),
            *self._make_fighters(),
        ]
        if not is_low_power:
            items.append(self._make_fuel(len(service_modules)))

        self._store(items)
        self._create_services(service_modules, is_low_power)

    def add_core_only(self):
        """Leave the structure unfitted."""
        self._store([])

    def _store(self, items: list[StructureItem]):
        has_core = random.random() >= MISSING_CORE_CHANCE
        self._structure.has_fitting = bool(items)
        self._structure.has_core = has_core
        self._structure.save()
        if has_core:
            core = self._make_item(
                CORE_BY_STRUCTURE_TYPE[self._structure.eve_type_id],
                StructureItem.LocationFlag.QUANTUM_CORE_ROOM,
            )
            items = [*items, core]
        self._structure.update_items(items)

    def _pick_modules(self, type_ids: list[int], slot: Slot) -> list[int]:
        return random.choices(type_ids, k=self._attributes[slot])

    def _pick_service_modules(self) -> list[int]:
        rig_size = self._attributes[ATTRIBUTE_RIG_SIZE]
        candidates = [
            module.type_id
            for module in SERVICE_MODULES
            if module.can_fit(self._structure, rig_size)
        ]
        max_count = min(len(candidates), self._attributes[Slot.SERVICE])
        return random.sample(candidates, k=random.randint(1, max_count))

    def _make_item(
        self,
        type_id: int,
        location_flag: str,
        quantity: int = 1,
        is_singleton: bool = False,
    ) -> StructureItem:
        return StructureItem(
            id=next(self._item_ids),
            structure=self._structure,
            eve_type_id=type_id,
            is_singleton=is_singleton,
            location_flag=location_flag,
            quantity=quantity,
        )

    def _fit_slots(self, prefix: str, type_ids: Iterable[int]) -> list[StructureItem]:
        return [
            self._make_item(type_id, f"{prefix}{num}", is_singleton=True)
            for num, type_id in enumerate(type_ids)
        ]

    def _make_ammo(self, high_modules: list[int]) -> list[StructureItem]:
        launchers = AMMO_BY_LAUNCHER.keys() & set(high_modules)
        return [
            self._make_item(
                AMMO_BY_LAUNCHER[launcher],
                StructureItem.LocationFlag.CARGO,
                quantity=random.randint(50, 1000),
            )
            for launcher in launchers
        ]

    def _make_fighters(self) -> list[StructureItem]:
        tubes = self._attributes.get(ATTRIBUTE_FIGHTER_TUBES, 0)
        if not tubes:
            return []

        in_tubes = random.choices(FIGHTERS, k=random.randint(0, tubes))
        in_bay = random.sample(FIGHTERS, k=random.randint(1, 3))
        return [
            *self._fit_slots("FighterTube", in_tubes),
            *(
                self._make_item(
                    type_id,
                    StructureItem.LocationFlag.FIGHTER_BAY,
                    quantity=random.randint(5, 50),
                )
                for type_id in in_bay
            ),
        ]

    def _make_fuel(self, service_modules_count: int) -> StructureItem:
        """Match quantity with fuel expiry, so that the estimated usage is realistic."""
        hours = (self._structure.fuel_expires_at - now()).total_seconds() / 3600
        quantity = round(
            hours * service_modules_count * FUEL_BLOCKS_PER_MODULE_AND_HOUR
        )
        return self._make_item(
            random.choice(FUEL_BLOCKS),
            StructureItem.LocationFlag.STRUCTURE_FUEL,
            quantity=max(1, quantity),
        )

    def _create_services(self, service_modules: list[int], is_low_power: bool):
        state = (
            StructureService.State.OFFLINE
            if is_low_power
            else StructureService.State.ONLINE
        )
        StructureService.objects.bulk_create(
            StructureService(structure=self._structure, name=name, state=state)
            for type_id in service_modules
            for name in SERVICES_BY_MODULE[type_id]
        )


def add_starbase_modules(starbase: Structure, item_ids: Iterator[int]):
    """Anchor random modules at a starbase."""
    max_defenses = MAX_STARBASE_DEFENSES[starbase_size(starbase.eve_type)]
    type_ids = [
        *random.choices(STARBASE_DEFENSES, k=random.randint(1, max_defenses)),
        *random.sample(STARBASE_HARDENERS, k=random.randint(0, 4)),
        *random.sample(STARBASE_FACILITIES, k=random.randint(1, 3)),
    ]
    starbase.update_items(
        [
            StructureItem(
                id=next(item_ids),
                structure=starbase,
                eve_type_id=type_id,
                is_singleton=True,
                location_flag=StructureItem.LocationFlag.AUTOFIT,
                quantity=1,
            )
            for type_id in type_ids
        ]
    )


def add_starbase_fuel(detail: StarbaseDetail):
    """Fill the fuel and strontium bays and align the fuel expiry with it."""
    starbase = detail.structure
    race = starbase.eve_type.name.split()[0]
    units_per_hour = fuel_per_hour(starbase.eve_type)
    quantities = {
        # the QA tower has no race
        FUEL_BLOCK_BY_RACE.get(race, EveTypeId.NITROGEN_FUEL_BLOCK): (
            units_per_hour * random.randint(6, 14 * 24)
        ),
        EveTypeId.STRONTIUM: units_per_hour * 10 * random.randint(6, 40),
    }
    StarbaseDetailFuel.objects.bulk_create(
        StarbaseDetailFuel(detail=detail, eve_type_id=type_id, quantity=quantity)
        for type_id, quantity in quantities.items()
    )
    starbase.fuel_expires_at = detail.calc_fuel_expires()
    starbase.save()
