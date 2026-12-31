from django.apps import AppConfig
from django.db.models import TextField
from django.db.models.functions import Lower


class FiltersConfig(AppConfig):
    name = "filters"

    def ready(self) -> None:
        # So a list can be compared whatever its capitals: `query__lower__in`.
        TextField.register_lookup(Lower)
