"""An exception's log text always names its type (GitHub issue #287).

An exception whose message is empty — ``TimeoutError()``, many ``OSError``\\ s
and D-Bus errors — prints as nothing through a bare ``%s``, and the log line
then reads ``could not … ()``.  Issue #280 met that on the lines it fixed;
this is the one spelling every log line in ``tersio/`` now uses.
"""
from __future__ import annotations

from tersio.exception_text import exception_text


def test_an_exception_with_a_message_reads_as_its_type_and_its_message() -> None:
    assert exception_text(OSError("the socket is gone")) == "OSError: the socket is gone"


def test_an_exception_with_an_empty_message_reads_as_its_type_alone() -> None:
    assert exception_text(TimeoutError()) == "TimeoutError"


class _Unprintable(Exception):
    def __str__(self) -> str:
        raise ValueError("no text for this one")


def test_an_exception_whose_text_cannot_be_read_still_names_its_type() -> None:
    assert exception_text(_Unprintable()) == "_Unprintable"
