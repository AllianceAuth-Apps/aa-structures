"""Generate large amount of random structures for load testing.

Re-running the script will keep the owners and webhook and re-create new structures.
"""

from datetime import timedelta
from itertools import count
from random import random, randrange, sample

from faker import Faker
from tqdm import tqdm

from django.utils.timezone import now

from app_utils.scripts import start_django

STRUCTURES_COUNT = 10
REINFORCED_STRUCTURES_COUNT = 2
JUMP_GATES_COUNT = 5
REINFORCED_JUMP_GATES_COUNT = 1
POCOS_COUNT = 10
PUBLIC_POCOS_COUNT = 4
STARBASES_COUNT = 10
REINFORCED_STARBASES_COUNT = 2
STRUCTURE_ID_START = 1_600_000_000_000
ITEM_ID_START = 1_700_000_000_000
UNFITTED_LOW_POWER_CHANCE = 0.15


start_django()
fake = Faker()


def get_random(lst: list) -> object:
    return lst[randrange(len(lst))]


def get_random_subset(lst: list, max_members: int | None = None) -> list:
    lst2 = lst.copy()
    subset = []
    if not max_members:
        max_members = len(lst)
    else:
        max_members = min(max_members, len(lst))

    for _ in range(randrange(max_members) + 1):
        m = lst2.pop(randrange(len(lst2)))
        subset.append(m)

    return subset


def set_reinforcement_timer(structure):
    structure.state_timer_start = now() - timedelta(
        days=randrange(3), hours=randrange(12)
    )
    structure.state_timer_end = now() + timedelta(
        days=randrange(3), hours=randrange(1, 12)
    )
    structure.save()


def make_upwell_params(num: int, reinforced_count: int) -> dict:
    """Return the params shared by all Upwell structures, incl. jump gates."""
    from structures.models import Structure

    if num >= reinforced_count:
        state = Structure.State.SHIELD_VULNERABLE
    elif num % 2:
        state = Structure.State.HULL_REINFORCE
    else:
        state = Structure.State.ARMOR_REINFORCE

    is_low_power = get_random([True, False]) or state == Structure.State.HULL_REINFORCE
    unanchors_at = None
    if not is_low_power:
        fuel_expires_at = now() + timedelta(days=randrange(14), hours=randrange(1, 12))
        last_online_at = now()
        if randrange(1, 10) == 1:
            unanchors_at = now() + timedelta(days=randrange(6), hours=randrange(1, 12))
    else:
        fuel_expires_at = None
        last_online_at = now() - timedelta(days=get_random([1, 2, 3, 10]))

    return {
        "reinforce_hour": randrange(24),
        "state": state,
        "fuel_expires_at": fuel_expires_at,
        "last_online_at": last_online_at,
        "unanchors_at": unanchors_at,
    }


def make_poco_details_params() -> dict:
    """Return random poco details params for CustomsOfficeFactory.

    Tax rates rise as the standing falls, like in typical poco setups.
    """
    from structures.models import PocoDetails

    params = {
        "allow_access_with_standings": random() < 0.7,
        "allow_alliance_access": random() < 0.8,
        "standing_level": get_random(
            [
                PocoDetails.StandingLevel.NEUTRAL,
                PocoDetails.StandingLevel.GOOD,
                PocoDetails.StandingLevel.EXCELLENT,
            ]
        ),
        "corporation_tax_rate": get_random([0.0, 0.02, 0.05]),
        "alliance_tax_rate": get_random([0.05, 0.07, 0.1]),
        "excellent_standing_tax_rate": 0.1,
        "good_standing_tax_rate": 0.12,
        "neutral_standing_tax_rate": 0.15,
        "bad_standing_tax_rate": 0.2,
        "terrible_standing_tax_rate": 0.25,
    }
    return {f"poco_details__{key}": value for key, value in params.items()}


def main():  # ruff: ignore[too-many-branches]
    from structure_fittings import (
        FittingGenerator,
        add_starbase_fuel,
        add_starbase_modules,
        preload_types,
    )

    from eveuniverse.models import EveMoon, EvePlanet, EveSolarSystem, EveType

    from allianceauth.eveonline.models import EveCorporationInfo

    from structures.constants import EveTypeId
    from structures.models import Owner, Structure, StructureTag
    from structures.tests.testdata.factories import (
        CustomsOfficeFactory,
        JumpGateFactory,
        StarbaseFactory,
        StructureFactory,
        WebhookFactory,
    )

    print(
        "generate_structure - "
        "scripts generates large amount of random structures for load testing "
    )

    # random pick of most active corporations on zKillboard in Jan 2020
    corporation_ids = [
        98388312,
        98558506,
        98370861,
        98410772,
        98148549,
        98431483,
        667531913,
        427125032,
        98514543,
        98013740,
    ]
    structure_type_ids = [35825, 35826, 35827, 35832, 35833, 35834, 35835, 35836]
    solar_system_ids = [30000142, 30001445, 30002355, 30004046, 30003833, 30045338]
    # jump gates can only be anchored in null sec
    jump_gate_solar_system_ids = [
        30000734,
        30001161,
        30002355,
        30004046,
        30004608,
        30004759,
    ]
    planet_ids = [
        40477808,
        40393603,
        40423560,
        40024173,
        40189130,
        40133677,
        40161704,
        40045256,
        40026932,
        40147622,
    ]
    moon_ids = [
        40423562,
        40171691,
        40419806,
        40133313,
        40380849,
        40411632,
        40379111,
        40325304,
        40393615,
        40380579,
    ]
    tag_names = [
        "Top Secret",
        "Priority",
        "Trash",
        "Needs caretaker",
        "Taskforce Bravo",
        "Not so friendly",
    ]

    # generating data
    webhook = WebhookFactory(name="Generated webhook")
    owners = []
    for corporation_id in tqdm(corporation_ids, desc="Creating owners"):
        try:
            corporation = EveCorporationInfo.objects.get(corporation_id=corporation_id)
        except EveCorporationInfo.DoesNotExist:
            corporation = EveCorporationInfo.objects.create_corporation(corporation_id)

        owner, created = Owner.objects.get_or_create(
            corporation=corporation, defaults={"is_active": False}
        )
        if created:
            owner.webhooks.add(webhook)

        owner.assets_last_update_at = now()
        owner.structures_last_update_at = now()
        owner.save()
        owners.append(owner)

    # fetching data from ESI
    structure_eve_types = [
        EveType.objects.get_or_create_esi(
            id=type_id, enabled_sections=[EveType.Section.DOGMAS]
        )[0]
        for type_id in structure_type_ids
    ]
    preload_types()
    jump_gate_eve_type, _ = EveType.objects.get_or_create_esi(
        id=EveTypeId.ANSIBLE_JUMP_BRIDGE, enabled_sections=[EveType.Section.DOGMAS]
    )
    EveType.objects.get_or_create_esi(id=EveTypeId.LIQUID_OZONE)
    EveType.objects.get_or_create_esi(id=EveTypeId.CUSTOMS_OFFICE)
    starbase_eve_type_ids = [
        12235,
        12236,
        16213,
        16214,
        16286,
        20059,
        20060,
        20061,
        20062,
        20063,
        20064,
        20065,
        20066,
    ]
    starbase_eve_types = [
        EveType.objects.get_or_create_esi(id=type_id)[0]
        for type_id in starbase_eve_type_ids
    ]
    eve_solar_systems = [
        EveSolarSystem.objects.get_or_create_esi(id=system_id)[0]
        for system_id in solar_system_ids
    ]
    jump_gate_solar_systems = [
        EveSolarSystem.objects.get_or_create_esi(id=system_id)[0]
        for system_id in jump_gate_solar_system_ids
    ]
    eve_planets = [
        EvePlanet.objects.get_or_create_esi(id=system_id)[0] for system_id in planet_ids
    ]
    eve_moons = [
        EveMoon.objects.get_or_create_esi(id=system_id)[0] for system_id in moon_ids
    ]

    # generate random tags
    tags = []
    for name in tag_names:
        tag, _ = StructureTag.objects.update_or_create(
            name=name,
            defaults={"style": get_random([x[0] for x in StructureTag.Style.choices])},
        )
        tags.append(tag)

    # remove old structures
    Structure.objects.filter(owner__in=owners).delete()

    structure_ids = count(STRUCTURE_ID_START)
    item_ids = count(ITEM_ID_START)

    # creating upwell structures
    for num in tqdm(range(STRUCTURES_COUNT), desc="Creating upwell structures"):
        params = make_upwell_params(num, REINFORCED_STRUCTURES_COUNT)
        structure = StructureFactory(
            **params,
            id=next(structure_ids),
            owner=get_random(owners),
            name=fake.city(),
            eve_solar_system=get_random(eve_solar_systems),
            eve_type=get_random(structure_eve_types),
            quantum_core=False,
        )

        is_low_power = params["fuel_expires_at"] is None
        generator = FittingGenerator(structure, item_ids)
        if is_low_power and random() < UNFITTED_LOW_POWER_CHANCE:
            generator.add_core_only()
        else:
            generator.add_fitting(is_low_power)

        if structure.is_reinforced:
            set_reinforcement_timer(structure)

        structure.tags.add(*get_random_subset(tags, max_members=1))

    # creating jump gates
    for num in tqdm(range(JUMP_GATES_COUNT), desc="Creating jump gates"):
        origin, destination = sample(jump_gate_solar_systems, k=2)
        is_running_low = num == JUMP_GATES_COUNT - 1
        structure = JumpGateFactory(
            **make_upwell_params(num, REINFORCED_JUMP_GATES_COUNT),
            id=next(structure_ids),
            owner=get_random(owners),
            name=f"{origin.name} » {destination.name}",
            eve_solar_system=origin,
            eve_type=jump_gate_eve_type,
            has_core=False,
            has_fitting=True,
            jump_fuel_quantity=(
                randrange(100, 1_000) if is_running_low else randrange(5_000, 30_000)
            ),
        )

        if structure.is_reinforced:
            set_reinforcement_timer(structure)

        structure.tags.add(*get_random_subset(tags, max_members=1))

    # creating pocos
    # the first owner gets the first pocos and shows them on the public page
    public_poco_owner = owners[0]
    public_poco_owner.are_pocos_public = True
    public_poco_owner.save()

    for num in tqdm(range(POCOS_COUNT), desc="Creating pocos"):
        eve_planet = get_random(eve_planets)
        reinforce_hour = randrange(24)
        owner = public_poco_owner if num < PUBLIC_POCOS_COUNT else get_random(owners)

        structure = CustomsOfficeFactory(
            id=next(structure_ids),
            owner=owner,
            eve_planet=eve_planet,
            eve_solar_system=eve_planet.eve_solar_system,
            reinforce_hour=reinforce_hour,
            **make_poco_details_params(),
        )

        structure.tags.add(*get_random_subset(tags, max_members=1))

    # creating starbases
    for num in tqdm(range(STARBASES_COUNT), desc="Creating starbases"):
        eve_type = get_random(starbase_eve_types)
        eve_moon = get_random(eve_moons)
        owner = get_random(owners)
        if num < REINFORCED_STARBASES_COUNT:
            state = Structure.State.POS_REINFORCED
        else:
            state = get_random(
                [
                    Structure.State.POS_ONLINE,
                    Structure.State.POS_ONLINE,
                    Structure.State.POS_ONLINE,
                    Structure.State.POS_ONLINE,
                    Structure.State.POS_ONLINE,
                    Structure.State.POS_ONLINE,
                    Structure.State.POS_ONLINING,
                    Structure.State.POS_OFFLINE,
                    Structure.State.POS_UNANCHORING,
                ]
            )

        structure = StarbaseFactory(
            id=next(structure_ids),
            name=fake.city(),
            owner=owner,
            eve_moon=eve_moon,
            eve_solar_system=eve_moon.eve_planet.eve_solar_system,
            eve_type=eve_type,
            state=state,
            starbase_detail__fuel_detail=False,
        )
        add_starbase_fuel(structure.starbase_detail)
        add_starbase_modules(structure, item_ids)

        if structure.is_reinforced:
            set_reinforcement_timer(structure)

        # common
        structure.tags.add(*get_random_subset(tags, max_members=1))

    print("DONE")


if __name__ == "__main__":
    main()
