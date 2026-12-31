from django.apps import AppConfig
from django.utils.module_loading import autodiscover_modules


class ReportsConfig(AppConfig):
    name = "reports"

    def ready(self) -> None:
        # Any app adds its own from its own `site_reports.py`, with no shared list to edit.
        autodiscover_modules("site_reports")
