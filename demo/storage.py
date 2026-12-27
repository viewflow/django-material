from pathlib import Path

from django.contrib.staticfiles import finders
from django.contrib.staticfiles.storage import StaticFilesStorage


class DemoStaticFilesStorage(StaticFilesStorage):
    """Let boosted navigation detect rebuilt scripts and styles during development."""

    def url(self, name):
        url = super().url(name)
        if name.endswith((".js", ".css")) and (path := finders.find(name)):
            return f"{url}?v={Path(path).stat().st_mtime_ns}"
        return url
