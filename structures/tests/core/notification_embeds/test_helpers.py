import datetime as dt
import os
import time
from contextlib import contextmanager
from unittest.mock import patch

from django.test import TestCase
from eveuniverse.models import EveEntity

from structures.core.notification_embeds import helpers
from structures.tests.testdata.factories import EveEntityCharacterFactory


class TestConvertToNaiveDatetime(TestCase):
    def test_should_convert_aware_datetime_to_naive_utc(self):
        # given
        value = dt.datetime(
            2023, 7, 29, 14, 0, tzinfo=dt.timezone(dt.timedelta(hours=2))
        )
        # when
        with _local_timezone("Europe/Berlin"):
            result = helpers.convert_to_naive_datetime(value)
        # then
        self.assertEqual(dt.datetime(2023, 7, 29, 12, 0), result)  # noqa: DTZ001
        self.assertIsNone(result.tzinfo)

    def test_should_pass_through_naive_datetime(self):
        # given
        value = dt.datetime(2023, 7, 29, 12, 0)  # noqa: DTZ001
        # when
        result = helpers.convert_to_naive_datetime(value)
        # then
        self.assertEqual(value, result)


@contextmanager
def _local_timezone(name: str):
    """Change the process timezone, which the old local-time conversion used."""
    try:
        with patch.dict(os.environ, {"TZ": name}):
            time.tzset()
            yield
    finally:
        time.tzset()


class TestTimeuntil(TestCase):
    def test_should_return_time(self):
        # given
        to_date = dt.datetime(2023, 7, 29, 12, 00, tzinfo=dt.timezone.utc)
        from_date = dt.datetime(2023, 7, 28, 11, 00, tzinfo=dt.timezone.utc)
        # when
        result = helpers.timeuntil(to_date=to_date, from_date=from_date)
        # then
        self.assertEqual("a day from now", result)


class TestGenEveEntityLinkFromId(TestCase):
    def test_should_return_eve_entity(self):
        # given
        obj = EveEntityCharacterFactory()
        # when
        result = helpers.gen_eve_entity_link_from_id(obj.id)
        # then
        self.assertIn(str(obj.id), result)

    def test_should_return_empty_string(self):
        self.assertEqual(helpers.gen_eve_entity_link_from_id(None), "")


class TestGenEveEntityLink(TestCase):
    def test_should_return_eve_entity(self):
        # given
        obj = EveEntityCharacterFactory()
        # when
        result = helpers.gen_eve_entity_link(obj)
        # then
        self.assertIn(str(obj.id), result)

    def test_should_return_empty_string_when_obj_not_valid(self):
        # when
        result = helpers.gen_eve_entity_link(None)
        # then
        self.assertEqual(result, "")

    def test_should_return_empty_string_when_eve_entity_not_supported(self):
        # given
        obj = EveEntity(id=99, name="special", category=EveEntity.CATEGORY_SOLAR_SYSTEM)
        # when
        result = helpers.gen_eve_entity_link(obj)
        # then
        self.assertEqual(result, "")
