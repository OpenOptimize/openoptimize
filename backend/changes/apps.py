from django.apps import AppConfig


class ChangesConfig(AppConfig):
    name = "changes"

    def ready(self) -> None:
        from briefs import jobs, schedules
        from sites import indexing

        from . import marks, moves, notes, pagelog, rereading, sends, seotests, updates

        marks.SOURCES["note"] = notes.marks
        marks.SOURCES["send"] = sends.marks
        marks.SOURCES["update"] = updates.marks
        marks.SOURCES["page"] = pagelog.marks
        marks.SOURCES["test"] = seotests.marks
        marks.SOURCES["move"] = moves.marks
        marks.COUNTS |= {
            "note": notes.count,
            "page": pagelog.count,
            "test": seotests.count,
            "move": moves.count,
        }
        marks.DETAILS["send"] = sends.details
        for told, hook in (
            (indexing.RECORDERS, pagelog.keep),
            (indexing.UNREAD, pagelog.unread),
            (indexing.READ, rereading.begin),
            (indexing.MOVED, moves.redirected),
            (indexing.APART, moves.kept_apart),
            (indexing.BACK, moves.back_to),
        ):
            if hook not in told:
                told.append(hook)
        schedules.EVERY[rereading.JOB_KIND] = rereading.EVERY
        jobs.HANDLERS[rereading.JOB_KIND] = rereading.run
        if updates.read not in jobs.HOUSEKEEPING:
            jobs.HOUSEKEEPING.append(updates.read)
