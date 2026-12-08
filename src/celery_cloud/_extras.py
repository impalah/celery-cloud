"""Checks for the optional parts of the package (the ``lambda`` and ``ecs`` extras).

The core of ``celery-cloud`` only needs ``boto3``, ``pydantic`` and ``python-dotenv``.
The Lambda runner and the ECS worker toolkit live behind extras; importing one of
them without its extra raises an :class:`ImportError` that says what to install,
instead of a bare ``No module named 'pynamodb'``.
"""

from importlib import import_module

#: What each extra provides, for the error message
EXTRAS: dict[str, str] = {
    "lambda": "The Lambda runner",
    "ecs": "The ECS worker toolkit",
}


def missing_extra_message(extra: str, module: str) -> str:
    """Build the message of a missing extra.

    Args:
        extra: Name of the extra (``lambda`` or ``ecs``).
        module: The module that could not be imported.

    Returns:
        str: The message, with the command that installs the extra.
    """
    return (
        f"{EXTRAS[extra]} needs the '{extra}' extra "
        f"(missing module '{module}'): pip install 'celery-cloud[{extra}]'"
    )


def require(extra: str, *modules: str) -> None:
    """Import the modules an extra provides, or fail with a helpful message.

    Args:
        extra: Name of the extra (``lambda`` or ``ecs``).
        *modules: Top-level modules the extra installs.

    Raises:
        ImportError: One of the modules is not installed.
    """
    for module in modules:
        try:
            import_module(module)
        except ImportError as exc:
            raise ImportError(
                missing_extra_message(extra, module), name=module
            ) from exc
