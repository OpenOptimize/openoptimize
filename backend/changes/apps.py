from django.apps import AppConfig


class ChangesConfig(AppConfig):
    name = "changes"

    def ready(self) -> None:
        from briefs import jobs

        from . import marks, notes, sends, updates

        marks.SOURCES["note"] = notes.marks
        marks.SOURCES["send"] = sends.marks
        marks.SOURCES["update"] = updates.marks
        if updates.read not in jobs.HOUSEKEEPING:
            jobs.HOUSEKEEPING.append(updates.read)
