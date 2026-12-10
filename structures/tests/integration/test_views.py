from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from app_utils.testing import add_character_to_user

from structures.models import Structure
from structures.tests.testdata.factories import (
    CustomsOfficeFactory,
    EveCharacterFactory,
    JumpGateFactory,
    OwnerFactory,
    StarbaseFactory,
    StructureFactory,
    StructureTagFactory,
    UserMainBasicFactory,
    UserMainDefaultFactory,
)

STRUCTURES_PATH = "structures.views.structures"
PUBLIC_PATH = "structures.views.public"
STATISTICS_PATH = "structures.views.statistics"
COMMON_PATH = "structures.views.common"


class TestStructureListView(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = UserMainDefaultFactory()
        cls.owner = OwnerFactory(user=cls.user)

    @patch(COMMON_PATH + ".STRUCTURES_DEFAULT_PAGE_LENGTH", 15)
    @patch(COMMON_PATH + ".STRUCTURES_PAGING_ENABLED", True)
    def test_should_return_correct_context(self):
        # given
        StructureFactory(owner=self.owner)
        CustomsOfficeFactory(owner=self.owner)
        StarbaseFactory(owner=self.owner)
        JumpGateFactory(owner=self.owner)
        StructureFactory()  # this one will be hidden
        self.client.force_login(self.user)
        # when
        response = self.client.get(reverse("structures:structure_list"))
        # then
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["structures_reinforced_count"], 0)
        self.assertEqual(response.context["orbitals_reinforced_count"], 0)
        self.assertEqual(response.context["starbases_reinforced_count"], 0)
        self.assertEqual(response.context["jump_gates_reinforced_count"], 0)
        self.assertIn("data_export", response.context)
        data_export = response.context["data_export"]
        self.assertEqual(data_export["data_tables_page_length"], 15)
        self.assertEqual(data_export["data_tables_paging"], 1)

    def test_should_count_only_reinforced_structures(self):
        # given
        StructureFactory(owner=self.owner, state=Structure.State.HULL_REINFORCE)
        StructureFactory(owner=self.owner)
        CustomsOfficeFactory(owner=self.owner)
        StarbaseFactory(owner=self.owner, state=Structure.State.POS_REINFORCED)
        StarbaseFactory(owner=self.owner)
        JumpGateFactory(owner=self.owner, state=Structure.State.ARMOR_REINFORCE)
        JumpGateFactory(owner=self.owner)
        StructureFactory(state=Structure.State.HULL_REINFORCE)  # not visible
        self.client.force_login(self.user)
        # when
        response = self.client.get(reverse("structures:structure_list"))
        # then
        self.assertEqual(response.status_code, 200)
        # jump gates are Upwell structures, so they count on both tabs
        self.assertEqual(response.context["structures_reinforced_count"], 2)
        self.assertEqual(response.context["orbitals_reinforced_count"], 0)
        self.assertEqual(response.context["starbases_reinforced_count"], 1)
        self.assertEqual(response.context["jump_gates_reinforced_count"], 1)

    def test_should_count_reinforced_structures_with_tag_filter(self):
        # given
        tag = StructureTagFactory(name="alpha")
        StructureFactory(
            owner=self.owner, state=Structure.State.HULL_REINFORCE, tags=[tag]
        )
        StructureFactory(owner=self.owner, state=Structure.State.HULL_REINFORCE)
        self.client.force_login(self.user)
        # when
        response = self.client.get(reverse("structures:structure_list") + "?tags=alpha")
        # then
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["structures_reinforced_count"], 1)


class TestStatisticsView(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = UserMainDefaultFactory()
        cls.owner = OwnerFactory(user=cls.user)

    @patch(COMMON_PATH + ".STRUCTURES_DEFAULT_PAGE_LENGTH", 15)
    @patch(COMMON_PATH + ".STRUCTURES_PAGING_ENABLED", True)
    def test_should_return_correct_context(self):
        # given
        StructureFactory(owner=self.owner)
        self.client.force_login(self.user)
        # when
        response = self.client.get(reverse("structures:statistics"))
        # then
        self.assertEqual(response.status_code, 200)
        self.assertIn("last_updated", response.context)
        self.assertIn("data_export", response.context)
        data_export = response.context["data_export"]
        self.assertEqual(data_export["data_tables_page_length"], 15)
        self.assertEqual(data_export["data_tables_paging"], 1)


class TestPocoView(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        character = EveCharacterFactory(character_name="Bruce Wayne")
        cls.user = UserMainBasicFactory(main_character__character=character)
        cls.owner = OwnerFactory(are_pocos_public=True)
        cls.alt_character = EveCharacterFactory(character_name="Peter Parker")
        add_character_to_user(cls.user, cls.alt_character)

    @patch(COMMON_PATH + ".STRUCTURES_DEFAULT_PAGE_LENGTH", 15)
    @patch(COMMON_PATH + ".STRUCTURES_PAGING_ENABLED", True)
    def test_should_return_correct_context(self):
        # given
        CustomsOfficeFactory(owner=self.owner)
        CustomsOfficeFactory(owner=self.owner)
        CustomsOfficeFactory()  # this one will be hidden
        self.client.force_login(self.user)
        # when
        response = self.client.get(reverse("structures:public"))
        # then
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["pocos_count"], 2)
        characters = {obj["character_name"] for obj in response.context["characters"]}
        self.assertEqual(characters, {"Bruce Wayne", "Peter Parker"})
        self.assertIn("data_export", response.context)
        data_export = response.context["data_export"]
        self.assertEqual(data_export["data_tables_page_length"], 15)
        self.assertEqual(data_export["data_tables_paging"], 1)
