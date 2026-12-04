"""The one spelling of a caught exception in a log line (GitHub issue #287).

A bare ``%s`` prints an exception's message and nothing else, so one whose
message is empty — ``TimeoutError()``, many ``OSError``\\ s and D-Bus errors —
prints as nothing, and the line reads ``could not … ()``.  Issue #280 fixed the
lines it met in two different spellings; this module replaces both, and
``tests/test_logged_exceptions.py`` fails on any log call in ``tersio/`` that
hands a caught exception to the logger without passing it through here.

It lives outside ``tersio/desktop/`` so every module, above the layer or in it,
may import it.
"""
from __future__ import annotations


def exception_text(exc: BaseException) -> str:
    """``"<TypeName>: <message>"``, or ``"<TypeName>"`` when there is no message.

    An exception whose ``str()`` itself raises answers its type name: this is
    called from inside ``except`` blocks that are already reporting one failure,
    and raising a second one there would lose the first.
    """
    name = type(exc).__name__
    try:
        message = str(exc)
    except Exception:  # noqa: BLE001 — the type name is still the report
        return name
    return f"{name}: {message}" if message else name


def exception_message(exc: BaseException) -> str:
    """The exception's own words, for text a person reads (GitHub issue #386).

    ``exception_text`` puts the Python class in front of the message, which a
    log line wants and a window does not.  This answers ``str(exc)``, and
    :func:`exception_text` when that is empty or cannot be read: a class name
    says more than nothing.  Every log line keeps :func:`exception_text`.
    """
    try:
        message = str(exc)
    except Exception:  # noqa: BLE001 — the type name is still the report
        return exception_text(exc)
    return message if message else exception_text(exc)
