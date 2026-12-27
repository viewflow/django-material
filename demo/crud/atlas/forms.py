from django.utils.translation import gettext_lazy as _

from material.forms import ModelForm

from . import models


class CountryForm(ModelForm):
    class Meta:
        model = models.Country
        fields = ["name", "code", "independence_day", "democratic_status", "continent"]


class OceanForm(ModelForm):
    class Meta:
        model = models.Ocean
        fields = ["area", "slug", "map_url", "description"]
        labels = {"map_url": _("Map URL")}
        help_texts = {"map_url": _("Use HTTPS.")}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Capture saved links before validation updates the instance with POST data.
        if self.instance._state.adding:
            return
        self.public_url = self.instance.get_absolute_url()
        url = self.instance.map_url
        if url and url.lower().startswith("https://"):
            self.fields["map_url"].widget.attrs.update(
                {
                    "help-link": url,
                    "help-link-label": _("Open saved map of the %(name)s Ocean")
                    % {"name": self.instance.name},
                }
            )
