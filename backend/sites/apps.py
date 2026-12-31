from django.apps import AppConfig


class SitesConfig(AppConfig):
    name = "sites"

    def ready(self) -> None:
        from alerts import registry
        from briefs import jobs

        from . import finding, icons, indexing, link_alerts, linkchecks, scoring

        registry.source(link_alerts.SOURCE, "Internal links", link_alerts.newest)
        registry.register(
            "links.broken",
            "Broken internal links",
            link_alerts.Broken,
            link_alerts.broken,
            source=link_alerts.SOURCE,
            about="Links between the site's pages that answer with an error.",
        )
        registry.register(
            "links.lost",
            "Pages that lost their links",
            link_alerts.Lost,
            link_alerts.lost,
            source=link_alerts.SOURCE,
            about="Pages that other pages linked to in their text before, and none does now.",
        )

        jobs.HANDLERS[finding.JOB_KIND] = finding.run
        jobs.FAILURE_HANDLERS[finding.JOB_KIND] = finding.failed
        jobs.HANDLERS[indexing.JOB_KIND] = indexing.run
        jobs.FAILURE_HANDLERS[indexing.JOB_KIND] = indexing.failed
        jobs.HANDLERS[indexing.LINKS_JOB] = linkchecks.run
        jobs.HANDLERS[icons.JOB_KIND] = icons.run
        if icons.forget not in jobs.HOUSEKEEPING:
            jobs.HOUSEKEEPING.append(icons.forget)
        jobs.HANDLERS[scoring.JOB_KIND] = scoring.run
