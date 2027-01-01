from django.apps import AppConfig


class PortfolioConfig(AppConfig):
    name = "portfolio"

    def ready(self) -> None:
        from briefs import jobs

        from . import counting

        jobs.HANDLERS[counting.COUNT_JOB] = counting.run
        if counting.look not in jobs.HOUSEKEEPING:
            jobs.HOUSEKEEPING.append(counting.look)
