"""Forms for Structures."""

from typing_extensions import override

from django import forms

from structures.models import StructureTag


class TagsFilterForm(forms.Form):
    """Generated form with a checkbox for each structure tag"""

    @override
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        for tag in StructureTag.objects.all():
            self.fields[tag.name] = forms.BooleanField(required=False)
