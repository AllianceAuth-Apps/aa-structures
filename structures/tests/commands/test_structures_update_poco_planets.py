from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from eveuniverse.models import EveSolarSystem
from eveuniverse.tests.testdata.factories_2 import EveSolarSystemFactory

from app_utils.testing import NoSocketsTestCase

from structures.tests.testdata.factories import CustomsOfficeFactory, StructureFactory

MODULE_PATH = "structures.management.commands.structures_update_poco_planets"


@patch(MODULE_PATH + ".EveSolarSystem.objects.update_or_create_esi")
class TestStructuresUpdatePocoPlanets(NoSocketsTestCase):
    def test_should_update_each_solar_system_with_pocos_once(self, mock_update):
        # given
        system_1 = EveSolarSystemFactory()
        system_2 = EveSolarSystemFactory()
        CustomsOfficeFactory(eve_solar_system=system_1)
        CustomsOfficeFactory(eve_solar_system=system_1)
        CustomsOfficeFactory(eve_solar_system=system_2)
        StructureFactory(eve_solar_system=EveSolarSystemFactory())
        out = StringIO()

        # when
        call_command("structures_update_poco_planets", stdout=out)

        # then
        system_ids = [call.kwargs["id"] for call in mock_update.call_args_list]
        self.assertCountEqual(system_ids, [system_1.id, system_2.id])
        for call in mock_update.call_args_list:
            self.assertTrue(call.kwargs["include_children"])
            self.assertTrue(call.kwargs["wait_for_children"])
            self.assertEqual(
                call.kwargs["enabled_sections"], [EveSolarSystem.Section.PLANETS]
            )
        self.assertIn("2 solar systems", out.getvalue())
        self.assertIn("DONE", out.getvalue())

    def test_should_do_nothing_when_there_are_no_pocos(self, mock_update):
        # given
        StructureFactory()

        # when
        call_command("structures_update_poco_planets", stdout=StringIO())

        # then
        mock_update.assert_not_called()
