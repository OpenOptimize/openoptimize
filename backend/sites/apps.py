from django.apps import AppConfig


class SitesConfig(AppConfig):
    name = "sites"

    def ready(self) -> None:
        from briefs import jobs

        from . import finding, indexing, scoring

        jobs.HANDLERS[finding.JOB_KIND] = finding.run
        jobs.FAILURE_HANDLERS[finding.JOB_KIND] = finding.failed
        jobs.HANDLERS[indexing.JOB_KIND] = indexing.run
        jobs.FAILURE_HANDLERS[indexing.JOB_KIND] = indexing.failed
        jobs.HANDLERS[scoring.JOB_KIND] = scoring.run
