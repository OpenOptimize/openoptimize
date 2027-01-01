"""Upgrading a database whose moves are from before what an undo needs was kept (docs/decisions/0174)."""

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from changes.models import Move

OLD = [("changes", "0005_moves")]


@pytest.mark.django_db(transaction=True)
def test_moves_from_before_keep_what_came_with_them():
    executor = MigrationExecutor(connection)
    executor.migrate(OLD)
    try:
        old = executor.loader.project_state(OLD).apps
        org = old.get_model("accounts", "Organisation").objects.create(name="Org")
        workspace = old.get_model("accounts", "Workspace").objects.create(organisation=org, name="A")
        Page, PageUrl = old.get_model("sites", "Page"), old.get_model("sites", "PageUrl")

        def page(name: str, *urls: str, mark: str = ""):
            made = Page.objects.create(
                workspace=workspace,
                address=f"https://example.com/{name}",
                mark=mark,
                first_seen="2026-11-01T00:00Z",
                last_seen="2026-11-01T00:00Z",
            )
            for path in urls:
                kind = "current" if path == name else "redirect"
                PageUrl.objects.create(
                    workspace=workspace,
                    page=made,
                    key=f"example.com/{path}",
                    host="example.com",
                    path=f"/{path}",
                    kind=kind,
                )
            return made

        def move(was, new: str, **more):
            key = was.address.removeprefix("https://")
            old.get_model("changes", "Move").objects.create(
                workspace=workspace,
                old=was.address,
                old_key=key,
                new=f"https://example.com/{new}",
                new_key=f"example.com/{new}",
                was=was,
                keys=[[key, "current"]],
                how="redirect",
                **more,
            )

        # /print said it was /old, which moved to /new. Two moved to /hub, so /copy came with either.
        page("new", "new", "old", "print")
        move(page("old"), "new")
        move(page("print", mark="canonical"), "new")
        page("hub", "hub", "one", "two", "copy")
        for name, mark in (("one", ""), ("two", ""), ("copy", "canonical")):
            move(page(name, mark=mark), "hub")
        # One seen since is as it was.
        page("end", "end", "late")
        move(page("late", mark="canonical"), "end", day="2026-11-09")
    finally:
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
    said = {m.old_key.removeprefix("example.com/"): m for m in Move.objects.all()}
    assert said.keys() == {"old", "one", "two", "late"}
    assert said["old"].keys == [["example.com/old", "current"], ["example.com/print", "variant"]]
    assert said["one"].keys == [["example.com/one", "current"]]
    assert {(m.lists, str(m.split)) for m in said.values()} == {(None, "[]")}
