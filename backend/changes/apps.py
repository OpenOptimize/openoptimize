from django.apps import AppConfig


class ChangesConfig(AppConfig):
    name = "changes"

    def ready(self) -> None:
        from . import marks, notes, sends

        marks.SOURCES["note"] = notes.marks
        marks.SOURCES["send"] = sends.marks
