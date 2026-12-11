from app_utils.testing import NoSocketsTestCase

from structures.tests.testdata.factories import OwnerFactory


class TestOwnerFactory(NoSocketsTestCase):
    def test_should_create_no_character_by_default(self):
        # when
        owner = OwnerFactory()
        # then
        self.assertEqual(owner.characters.count(), 0)

    def test_should_create_character_when_only_character_args_given(self):
        # when
        owner = OwnerFactory(characters__is_enabled=False)
        # then
        self.assertEqual(owner.characters.count(), 1)
        self.assertFalse(owner.characters.first().is_enabled)
