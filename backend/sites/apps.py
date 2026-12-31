from django.apps import AppConfig


class SitesConfig(AppConfig):
    name = "sites"

    def ready(self) -> None:
        from briefs import jobs

        from . import finding, icons, indexing, linkchecks, scoring

        jobs.HANDLERS[finding.JOB_KIND] = finding.run
        jobs.FAILURE_HANDLERS[finding.JOB_KIND] = finding.failed
        jobs.HANDLERS[indexing.JOB_KIND] = indexing.run
        jobs.FAILURE_HANDLERS[indexing.JOB_KIND] = indexing.failed
        jobs.HANDLERS[indexing.LINKS_JOB] = linkchecks.run
        jobs.HANDLERS[icons.JOB_KIND] = icons.run
        if icons.forget not in jobs.HOUSEKEEPING:
            jobs.HOUSEKEEPING.append(icons.forget)
        jobs.HANDLERS[scoring.JOB_KIND] = scoring.run
