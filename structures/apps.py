"""Django app definition."""

from typing_extensions import override

from django.apps import AppConfig


class StructuresConfig(AppConfig):
    """App config for Structures."""

    name = "structures"
    label = "structures"
    verbose_name = "Structures"

    @override
    def ready(self) -> None:
        from structures import checks  # noqa: F401
