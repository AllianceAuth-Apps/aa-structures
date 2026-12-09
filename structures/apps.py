"""Django app definition."""

from typing_extensions import override

from django.apps import AppConfig

from structures import __version__


class StructuresConfig(AppConfig):
    """App config for Structures."""

    name = "structures"
    label = "structures"
    verbose_name = f"Structures v{__version__}"

    @override
    def ready(self) -> None:
        from structures import checks  # noqa: F401
