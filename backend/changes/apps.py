from django.apps import AppConfig


class ChangesConfig(AppConfig):
    name = "changes"

    def ready(self) -> None:
        from briefs import jobs, schedules
        from sites import indexing

        from . import marks, notes, pagelog, rereading, sends, seotests, updates

        marks.SOURCES["note"] = notes.marks
        marks.SOURCES["send"] = sends.marks
        marks.SOURCES["update"] = updates.marks
        marks.SOURCES["page"] = pagelog.marks
        marks.SOURCES["test"] = seotests.marks
        for told, hook in (
            (indexing.RECORDERS, pagelog.keep),
            (indexing.UNREAD, pagelog.unread),
            (indexing.READ, rereading.begin),
        ):
            if hook not in told:
                told.append(hook)
        schedules.EVERY[rereading.JOB_KIND] = rereading.EVERY
        jobs.HANDLERS[rereading.JOB_KIND] = rereading.run
        if updates.read not in jobs.HOUSEKEEPING:
            jobs.HOUSEKEEPING.append(updates.read)
