from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import SimpleTestCase

from structures.constants import EveCategoryId, EveGroupId, EveTypeId

MODULE_PATH = "structures.management.commands.structures_load_eve"


@patch(MODULE_PATH + ".call_command")
class TestStructuresLoadEve(SimpleTestCase):
    def test_should_load_all_required_types(self, mock_call_command):
        # when
        call_command("structures_load_eve", stdout=StringIO())

        # then
        args = mock_call_command.call_args.args
        self.assertEqual(args[0], "eveuniverse_load_types")
        self.assertNotIn("--noinput", args)
        options = list(zip(args[2::2], args[3::2], strict=True))
        self.assertCountEqual(
            options,
            [
                ("--category_id_with_dogma", EveCategoryId.STRUCTURE.value),
                ("--group_id", EveGroupId.CONTROL_TOWER.value),
                ("--group_id", EveGroupId.FUEL_BLOCK.value),
                ("--type_id", EveTypeId.CUSTOMS_OFFICE.value),
                ("--type_id", EveTypeId.IHUB.value),
                ("--type_id", EveTypeId.LIQUID_OZONE.value),
                ("--type_id", EveTypeId.STRONTIUM.value),
                ("--type_id", EveTypeId.TCU.value),
            ],
        )

    def test_should_pass_on_noinput_option(self, mock_call_command):
        # when
        call_command("structures_load_eve", "--noinput", stdout=StringIO())

        # then
        self.assertIn("--noinput", mock_call_command.call_args.args)
