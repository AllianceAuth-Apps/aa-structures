from app_utils.testing import NoSocketsTestCase

from structures.constants import EveTypeId
from structures.core import sovereignty


class TestSovereignty(NoSocketsTestCase):
    def test_should_return_type_id_or_none(self):
        my_map = [(1, EveTypeId.TCU), (2, EveTypeId.IHUB), (3, None), (0, None)]
        for event_type, expected in my_map:
            with self.subTest(event_type=event_type):
                self.assertEqual(
                    sovereignty.event_type_to_type_id(event_type), expected
                )

    def test_should_return_structure_type_names(self):
        my_map = [(1, "TCU"), (2, "I-HUB"), (3, "Other"), (0, "Other")]
        for event_type, expected in my_map:
            with self.subTest(event_type=event_type):
                self.assertEqual(
                    sovereignty.event_type_to_structure_type_name(event_type), expected
                )
