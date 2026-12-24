from material.forms import ModelForm

from . import models


class CountryForm(ModelForm):
    class Meta:
        model = models.Country
        fields = ["name", "code", "independence_day", "democratic_status", "continent"]
