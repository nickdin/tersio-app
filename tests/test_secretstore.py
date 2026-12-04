"""Where the cleanup key is kept, and what each kind of failure means.

GitHub issue #95 moved the key out of Proton Pass and into the desktop's own
secret store, so that a key stored while Tersio is running reaches the next
cleaned dictation with no restart.  ``docs/adr/0002-…`` is the decision.

**Nothing here touches a real secret store.**  :mod:`tersio.secretstore` is the
policy and :mod:`tersio.secretstore_dbus` is the protocol, and
``_import_secret_service`` is the seam between them — the same arrangement as
``tersio/overlay.py``'s ``_import_sign``.  ``conftest.py`` points that seam at
an empty store for every test in the suite, and the fakes here replace it when
a test needs something to be in there.  Reading the real one would read
Nicklas's own passwords, and writing it would change them.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tersio import secretstore

REPO = Path(__file__).resolve().parent.parent

FAKE_KEY = "fake-credential-for-tests-0123456789"


class _Store:
    """A secret store with a fixed set of items, and a record of what happened."""

    def __init__(self, **items: str) -> None:
        self.items = dict(items)
        self.reads: list[dict[str, str]] = []
        self.writes: list[tuple[dict[str, str], str, str]] = []

    def read(self, attributes: dict[str, str]) -> str | None:
        self.reads.append(attributes)
        return self.items.get(attributes[secretstore.VARIABLE_ATTRIBUTE])

    def store(self, attributes: dict[str, str], secret: str, label: str) -> str:
        self.writes.append((attributes, secret, label))
        self.items[attributes[secretstore.VARIABLE_ATTRIBUTE]] = secret
        return "a test keyring"


class _Unreachable:
    """A store that is there in name only — absent, or locked."""

    def read(self, attributes: dict[str, str]) -> str | None:
        raise secretstore.SecretStoreError("the desktop keyring is locked")

    def store(self, attributes: dict[str, str], secret: str, label: str) -> str:
        raise secretstore.SecretStoreError("the desktop keyring is locked")


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> _Store:
    made = _Store()
    monkeypatch.setattr(secretstore, "_import_secret_service", lambda: made)
    secretstore.forget_cached_secrets()
    return made


# ---------------------------------------------------------------------------
# How an item is named
# ---------------------------------------------------------------------------


def test_an_item_is_found_by_tersios_own_desktop_name() -> None:
    """The same string the autostart entry and the shortcuts are filed under.

    A person looking through their keyring should see one name for Tersio
    rather than two (``tersio/identity.py``).
    """
    attributes = secretstore.attributes_for("ANTHROPIC_API_KEY")

    assert attributes[secretstore.APPLICATION_ATTRIBUTE] == "io.github.nickdin.Tersio"
    assert attributes[secretstore.VARIABLE_ATTRIBUTE] == "ANTHROPIC_API_KEY"


def test_each_provider_gets_its_own_item() -> None:
    """One item per provider, so ``cleanup_provider = "openrouter"`` has
    somewhere of its own to put a key."""
    assert secretstore.attributes_for("ANTHROPIC_API_KEY") != secretstore.attributes_for(
        "OPENROUTER_API_KEY"
    )


def test_the_label_says_what_it_is_to_somebody_who_has_never_heard_of_tersio() -> None:
    """It is read in the desktop's own list of passwords, next to bank logins."""
    label = secretstore.label_for("ANTHROPIC_API_KEY")

    assert "Tersio" in label
    assert "ANTHROPIC_API_KEY" in label


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def test_reading_asks_for_the_right_item(store: _Store) -> None:
    store.items["ANTHROPIC_API_KEY"] = FAKE_KEY

    assert secretstore.read("ANTHROPIC_API_KEY") == FAKE_KEY
    assert store.reads == [secretstore.attributes_for("ANTHROPIC_API_KEY")]


def test_nothing_stored_is_none_rather_than_an_error(store: _Store) -> None:
    """"There is no key here" and "nobody could be asked" are different answers,
    and the caller has to be able to tell them apart."""
    assert secretstore.read("ANTHROPIC_API_KEY") is None


def test_a_store_that_cannot_be_asked_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(secretstore, "_import_secret_service", lambda: _Unreachable())
    secretstore.forget_cached_secrets()

    with pytest.raises(secretstore.SecretStoreError, match="locked"):
        secretstore.read("ANTHROPIC_API_KEY")


# ---------------------------------------------------------------------------
# The cache
# ---------------------------------------------------------------------------


def test_a_key_once_found_is_not_looked_for_again(store: _Store) -> None:
    store.items["ANTHROPIC_API_KEY"] = FAKE_KEY

    assert secretstore.cached_read("ANTHROPIC_API_KEY") == FAKE_KEY
    assert secretstore.cached_read("ANTHROPIC_API_KEY") == FAKE_KEY
    assert len(store.reads) == 1


def test_an_absence_is_never_remembered(store: _Store) -> None:
    """The whole point of the move.

    A remembered absence is the morning restart reappearing inside the process:
    the first cleaned dictation of the day would decide there is no key and
    every one after it would agree without asking.
    """
    assert secretstore.cached_read("ANTHROPIC_API_KEY") is None

    store.items["ANTHROPIC_API_KEY"] = FAKE_KEY

    assert secretstore.cached_read("ANTHROPIC_API_KEY") == FAKE_KEY


def test_a_failure_is_never_remembered(monkeypatch: pytest.MonkeyPatch) -> None:
    """A keyring that was locked at nine can be unlocked at nine-oh-one."""
    broken = _Unreachable()
    monkeypatch.setattr(secretstore, "_import_secret_service", lambda: broken)
    secretstore.forget_cached_secrets()

    with pytest.raises(secretstore.SecretStoreError):
        secretstore.cached_read("ANTHROPIC_API_KEY")

    working = _Store(ANTHROPIC_API_KEY=FAKE_KEY)
    monkeypatch.setattr(secretstore, "_import_secret_service", lambda: working)

    assert secretstore.cached_read("ANTHROPIC_API_KEY") == FAKE_KEY


def test_two_providers_are_cached_apart(store: _Store) -> None:
    store.items["ANTHROPIC_API_KEY"] = FAKE_KEY

    assert secretstore.cached_read("ANTHROPIC_API_KEY") == FAKE_KEY
    assert secretstore.cached_read("OPENROUTER_API_KEY") is None


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------


def test_storing_writes_the_item_and_says_where_it_went(store: _Store) -> None:
    where = secretstore.store("ANTHROPIC_API_KEY", FAKE_KEY)

    attributes, secret, label = store.writes[0]
    assert attributes == secretstore.attributes_for("ANTHROPIC_API_KEY")
    assert secret == FAKE_KEY
    assert label == secretstore.label_for("ANTHROPIC_API_KEY")
    assert where == "a test keyring"


def test_storing_replaces_what_this_process_had_remembered(store: _Store) -> None:
    """A stale cached key would outrank the one just written, for the rest of
    the run — which is the failure that looks most like success."""
    store.items["ANTHROPIC_API_KEY"] = "an-older-key-0123456789012345"
    assert secretstore.cached_read("ANTHROPIC_API_KEY") == "an-older-key-0123456789012345"

    secretstore.store("ANTHROPIC_API_KEY", FAKE_KEY)

    assert secretstore.cached_read("ANTHROPIC_API_KEY") == FAKE_KEY


def test_a_write_that_could_not_happen_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """A write that half happened must never read as a write that happened."""
    monkeypatch.setattr(secretstore, "_import_secret_service", lambda: _Unreachable())

    with pytest.raises(secretstore.SecretStoreError):
        secretstore.store("ANTHROPIC_API_KEY", FAKE_KEY)


# ---------------------------------------------------------------------------
# The wall around the real keyring
# ---------------------------------------------------------------------------


def test_the_suite_cannot_reach_a_real_secret_service() -> None:
    """``conftest.py``'s autouse fixture, made checkable.

    Without it, every test that resolves a credential with no key in the
    environment would fall through to ``org.freedesktop.secrets`` and read the
    passwords on this machine.  A wall with a gap in it is not a wall, so the
    default has to be the empty store rather than the real one.
    """
    assert secretstore._import_secret_service().read(
        secretstore.attributes_for("ANTHROPIC_API_KEY")
    ) is None


def test_no_test_file_imports_the_module_that_talks_to_the_bus() -> None:
    """The seam is only a seam while nothing steps around it.

    ``tersio/secretstore_dbus.py`` connects to the session bus the moment one
    of its functions runs; a test that imported it would be one edit away from
    calling it.  Read as text rather than by importing, for the reason
    ``tests/surfaces.py`` gives: importing would load the thing being guarded
    against.
    """
    offenders = [
        path.name
        for path in sorted((REPO / "tests").glob("test_*.py"))
        for line in path.read_text().splitlines()
        if "secretstore_dbus" in line and line.lstrip().startswith(("import ", "from "))
    ]

    assert offenders == [], (
        f"these test files name tersio/secretstore_dbus.py: {offenders}. "
        f"Drive tersio/secretstore.py through its seam instead."
    )
