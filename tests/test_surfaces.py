"""The reading behind both surface guards, driven on files written here.

:mod:`surfaces` is what ``tests/test_present.py`` and ``tests/test_notify.py``
use to find every class that owes a surface — fakes and shipped wrappers alike.
The guards themselves assert one thing each ("nothing is missing"), so a change
that quietly stopped *finding* anything would leave both of them green.  This
file is what makes the finding itself fail.

The sample classes are written into files here rather than defined in this
module, for two reasons: a class defined here would be found by the very guards
this file exists to check, and a base class that cannot be seen has to live in
a file where it genuinely cannot be seen.
"""

from __future__ import annotations

from pathlib import Path

import surfaces

#: What the sample notifiers below owe, standing in for the real surface.
SURFACE = {"start", "say", "stay"}


def _written(tmp_path: Path, name: str, source: str) -> list[Path]:
    """One sample module on disk, ready to be read."""
    path = tmp_path / name
    path.write_text(source, encoding="utf-8")
    return [path]


def test_a_class_with_no_base_is_measured_on_its_own_methods(tmp_path: Path) -> None:
    files = _written(tmp_path, "sample.py", """
class Whole:
    async def start(self): ...
    async def say(self, m): ...
    async def stay(self, m): ...

class Partial:
    async def say(self, m): ...
""")

    assert surfaces.incomplete(files, "say", SURFACE) == {
        "sample.py::Partial": {"start", "stay"}
    }


def test_a_base_class_in_the_same_file_is_folded_in(tmp_path: Path) -> None:
    """The reason the guards ever skipped a class with a base.

    Several fakes in this suite subclass a complete one to override a single
    method, and they are whole — through the base.  Reporting them would make
    the guard something people learn to ignore.
    """
    files = _written(tmp_path, "sample.py", """
class Whole:
    async def start(self): ...
    async def say(self, m): ...
    async def stay(self, m): ...

class Ordered(Whole):
    async def say(self, m): ...
""")

    assert surfaces.incomplete(files, "say", SURFACE) == {}


def test_a_base_class_that_cannot_be_seen_is_no_longer_an_exemption(
    tmp_path: Path,
) -> None:
    """The GitHub issue #76 defect, pinned.

    Both guards used to skip *any* class that named a base, on the grounds that
    it inherits the surface.  That is true of a base standing in the same file
    and false of everything else — a ``Protocol``, a mixin, a class imported
    from elsewhere.  ``class TrayNotifier(SomeMixin)`` with a ``say`` and no
    ``stay`` passed the guard and re-opened the swallowed-``AttributeError``
    hole the guard exists to close.
    """
    files = _written(tmp_path, "sample.py", """
from somewhere import SomeMixin
import other

class TrayNotifier(SomeMixin):
    async def say(self, m): ...

class Dotted(other.Base):
    async def say(self, m): ...
""")

    assert surfaces.incomplete(files, "say", SURFACE) == {
        "sample.py::TrayNotifier": {"start", "stay"},
        "sample.py::Dotted": {"start", "stay"},
    }


def test_a_name_defined_twice_folds_nothing_in(tmp_path: Path) -> None:
    """Two classes, one name: which one a subclass got is not knowable by reading.

    Guessing would mean reading the whole surface off a class the subclass may
    never have seen, which is the guard passing something it cannot vouch for.
    """
    files = _written(tmp_path, "sample.py", """
class Whole:
    async def start(self): ...
    async def say(self, m): ...
    async def stay(self, m): ...

class Whole:
    async def say(self, m): ...

class Child(Whole):
    async def say(self, m): ...
""")

    incomplete = surfaces.incomplete(files, "say", SURFACE)

    assert incomplete["sample.py::Child"] == {"start", "stay"}


def test_a_class_that_inherits_the_marker_is_still_found(tmp_path: Path) -> None:
    """A subclass that overrides nothing is still a notifier, and still owes one."""
    files = _written(tmp_path, "sample.py", """
class Partial:
    async def say(self, m): ...

class Quiet(Partial):
    pass
""")

    assert surfaces.incomplete(files, "say", SURFACE) == {
        "sample.py::Partial": {"start", "stay"},
        "sample.py::Quiet": {"start", "stay"},
    }


def test_two_classes_that_name_each_other_do_not_hang(tmp_path: Path) -> None:
    """Impossible in Python and possible in a file; reading must survive it."""
    files = _written(tmp_path, "sample.py", """
class A(B):
    async def say(self, m): ...

class B(A):
    async def stay(self, m): ...
""")

    assert surfaces.incomplete(files, "say", SURFACE) == {
        "sample.py::A": {"start"},
        "sample.py::B": {"start"},
    }


def test_a_synchronous_method_does_not_count(tmp_path: Path) -> None:
    """Every method on both surfaces is awaited by its callers.

    A synchronous stand-in fails loudly at the ``await`` rather than silently,
    so it is not the failure these guards are for — and counting it would let a
    fake answer the surface with something the caller cannot use.
    """
    files = _written(tmp_path, "sample.py", """
class Sync:
    async def say(self, m): ...
    def start(self): ...
    def stay(self, m): ...
""")

    assert surfaces.incomplete(files, "say", SURFACE) == {
        "sample.py::Sync": {"start", "stay"}
    }


def test_both_roots_hold_the_classes_the_guards_are_written_for() -> None:
    """The guards assert an empty answer, so an empty *search* would pass too.

    If :func:`surfaces.answering` ever stopped finding anything — a renamed
    directory, a glob that matches nothing — both guards in
    ``tests/test_present.py`` and both in ``tests/test_notify.py`` would go
    green while checking no class at all.  This is what fails instead.
    """
    shipped = surfaces.answering(surfaces.package_files(), "present")
    fakes = surfaces.answering(surfaces.test_files(), "present")
    wrappers = surfaces.answering(surfaces.package_files(), "say")
    fake_notifiers = surfaces.answering(surfaces.test_files(), "say")

    assert "daemon.py::_ClipboardOnlyPresenter" in shipped
    assert "test_pipeline.py::FakePresenter" in fakes
    assert "daemon.py::_PrefixedNotifier" in wrappers
    assert "test_daemon.py::FakeNotifier" in fake_notifiers


def test_a_nested_class_cannot_vouch_for_an_imported_base(tmp_path: Path) -> None:
    """Only a module-level class can be folded in as a base.

    A class nested inside a function shares a name with an imported base; the
    runtime never uses the nested one, so folding its methods in reported an
    incomplete class as whole (wave review of c021483..HEAD, 2026-08-27).
    """
    path = tmp_path / "probe.py"
    path.write_text(
        "from somewhere import Sneaky\n"
        "def helper():\n"
        "    class Sneaky:\n"
        "        async def present(self): ...\n"
        "        async def listening(self): ...\n"
        "class Fooled(Sneaky):\n"
        "    async def present(self): ...\n",
        encoding="utf-8",
    )
    missing = surfaces.incomplete([path], "present", {"present", "listening"})
    assert missing == {"probe.py::Fooled": {"listening"}}


def test_an_async_generator_does_not_count_as_answering(tmp_path: Path) -> None:
    """Calling one returns a generator and never runs the body — silence.

    Exactly the swallowed nothing the guards exist to prevent (wave review of
    c021483..HEAD, 2026-08-27).
    """
    path = tmp_path / "probe.py"
    path.write_text(
        "class Gen:\n"
        "    async def present(self):\n"
        "        yield 1\n"
        "    async def listening(self): ...\n",
        encoding="utf-8",
    )
    missing = surfaces.incomplete([path], "present", {"present", "listening"})
    assert missing == {"probe.py::Gen": {"present"}}
