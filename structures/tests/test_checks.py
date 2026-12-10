from django.test import SimpleTestCase, override_settings

from structures.checks import structures_deprecated_settings_check


class TestStructuresDeprecatedSettingsCheck(SimpleTestCase):
    @override_settings(STRUCTURES_SHOW_JUMP_GATES=False)
    def test_should_warn_when_show_jump_gates_is_set(self):
        # when
        result = structures_deprecated_settings_check(None)
        # then
        self.assertEqual([obj.id for obj in result], ["structures.W002"])

    def test_should_not_warn_when_show_jump_gates_is_not_set(self):
        # when
        result = structures_deprecated_settings_check(None)
        # then
        self.assertEqual(result, [])
