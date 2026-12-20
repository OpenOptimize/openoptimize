from django.apps import AppConfig


class WorkspacesConfig(AppConfig):
    name = "workspaces"

    def ready(self) -> None:
        from briefs import jobs

        from . import exports, removed

        jobs.HANDLERS[exports.JOB_KIND] = exports.run
        jobs.FAILURE_HANDLERS[exports.JOB_KIND] = exports.failed
        if exports.purge_expired not in jobs.HOUSEKEEPING:
            jobs.HOUSEKEEPING.append(exports.purge_expired)
        if removed.purge_suspended not in jobs.HOUSEKEEPING:
            jobs.HOUSEKEEPING.append(removed.purge_suspended)
