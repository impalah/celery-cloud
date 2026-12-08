"""The extras: a missing one fails with a message that says what to install."""

import importlib
import sys

import pytest

from celery_cloud._extras import missing_extra_message, require


def test_message_names_the_extra_and_the_module():
    assert missing_extra_message("lambda", "pynamodb") == (
        "The Lambda runner needs the 'lambda' extra (missing module 'pynamodb'): "
        "pip install 'celery-cloud[lambda]'"
    )
    assert missing_extra_message("ecs", "celery") == (
        "The ECS worker toolkit needs the 'ecs' extra (missing module 'celery'): "
        "pip install 'celery-cloud[ecs]'"
    )


def test_require_passes_when_installed():
    require("lambda", "json", "os")


def test_require_raises_with_the_message(monkeypatch):
    monkeypatch.setitem(sys.modules, "pynamodb", None)  # import fails
    with pytest.raises(ImportError) as exc:
        require("lambda", "json", "pynamodb")
    assert str(exc.value) == missing_extra_message("lambda", "pynamodb")
    assert exc.value.name == "pynamodb"


@pytest.mark.parametrize(
    ("package", "missing", "extra"),
    [
        ("celery_cloud.runners", "ksuid", "lambda"),
        ("celery_cloud.models", "pynamodb", "lambda"),
        ("celery_cloud.logging", "loguru", "lambda"),
        ("celery_cloud.ecs", "celery", "ecs"),
    ],
)
def test_packages_of_an_extra_fail_without_it(monkeypatch, package, missing, extra):
    monkeypatch.setitem(sys.modules, missing, None)
    monkeypatch.delitem(sys.modules, package, raising=False)
    try:
        with pytest.raises(ImportError) as exc:
            importlib.import_module(package)
        assert str(exc.value) == missing_extra_message(extra, missing)
    finally:
        monkeypatch.undo()  # put the real modules back before other tests run


def test_the_core_imports_none_of_the_extras():
    code = (
        "import sys, celery_cloud, celery_cloud.client, celery_cloud.queues;"
        "bad = {'pynamodb', 'loguru', 'ksuid', 'pybreaker', 'tenacity', 'celery'}"
        " & set(sys.modules); print(sorted(bad))"
    )
    import subprocess  # nosec B404

    out = subprocess.run(  # nosec B603
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert out.stdout.strip() == "[]"
