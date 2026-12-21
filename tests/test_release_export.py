"""The export into the public copy, and its gate (GitHub issue #360).

This file ships, so the gate reads it: nothing here spells a private name or a
private link out.  They are read from the tool's own lists or built from pieces.

Two kinds of test.  The first run the export over a small repository made under
``tmp_path``, clean except for what a test plants, so that a refusal can come
from one check only.  The last run it over this repository's working tree, so
that a shipped file that gains something private fails here the day it is
written, not on the day of a release.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "release_export"

# Both are missing only in the public copy.  In the working repository a tool
# that has gone missing still fails the import below.
if not TOOL.is_dir() and not (ROOT / "docs" / "agents").is_dir():
    pytest.skip("the public copy ships no export tool to test", allow_module_level=True)

from tools.release_export import export, gate, rewrite, shipped  # noqa: E402

ALIAS = "alias@duck.com"
PERSONAL = "grace.hopperson@mail.invalid"
SURNAME = "hopperson"
HOST = "github.com/"
OWNER = "nick" + "din"
TRACKER = f"https://{HOST}{OWNER}/Tersio/issues"


def _claude() -> str:
    """A ``CLAUDE.md`` holding every sentence and heading the trim looks for."""
    sentences = "\n\n".join(old for rel, old, _new in shipped.SENTENCES if rel == "CLAUDE.md")
    dropped = "".join(f"\n\n{heading}\n\nOnly the owner needs this." for heading in shipped.DROPPED_HEADINGS)
    return f"# CLAUDE.md\n\n## Rules\n\n{sentences}{dropped}\n"


def _sources() -> dict[str, str]:
    backlog = next(old for rel, old, _new in shipped.SENTENCES if rel == "docs/BACKLOG.md")
    return {
        "CLAUDE.md": _claude(),
        "README.md": f"# Tersio\n\n{shipped.README_ANCHOR} run them.\n",
        "docs/BACKLOG.md": f"# Backlog\n\n{backlog}\n\n| [#8]({TRACKER}/8) | [the sign]({TRACKER}/9) |\n",
        "docs/note.md": "A clean page.\n",
        "docs/agents/labels.md": "Labels.\n",
        "docs/plans/plan.md": "A plan.\n",
        "docs/acceptance-queue.md": "A queue.\n",
        "docs/acceptance-shots/shot.txt": "A shot.\n",
        "tools/release_export/list.py": "pass\n",
    }


def _git(repo: Path, *args: str, committer: str = ALIAS) -> None:
    env = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Grace",
        "GIT_AUTHOR_EMAIL": ALIAS,
        "GIT_COMMITTER_NAME": "Grace",
        "GIT_COMMITTER_EMAIL": committer,
    }
    subprocess.run(
        ["git", "-C", str(repo), "-c", "commit.gpgsign=false", *args],
        check=True, capture_output=True, env=env,
    )


def _repo(tmp_path: Path, sources: dict[str, str | bytes], committer: str = PERSONAL) -> Path:
    repo = tmp_path / "repo"
    for rel, content in sources.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "one", committer=committer)
    return repo


def _run(tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, list[str], Path]:
    out = tmp_path / "public"
    code = export.main([str(repo), "HEAD", str(out)])
    return code, capsys.readouterr().out.splitlines(), out


def _assert_nothing_written(tmp_path: Path, out: Path) -> None:
    assert not out.exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["repo"]


# --- a pass ------------------------------------------------------------------


def test_a_clean_commit_is_exported_without_the_private_record(tmp_path, capsys) -> None:
    code, lines, out = _run(tmp_path, _repo(tmp_path, _sources()), capsys)

    assert lines == ["shipped 4 files, rewrote 2 tracker links, personal addresses checked: 1"]
    assert code == 0
    assert sorted(p.relative_to(out).as_posix() for p in out.rglob("*")) == [
        "CLAUDE.md", "README.md", "docs", "docs/BACKLOG.md", "docs/note.md",
    ]
    assert "| #8 | *the sign* (#9) |" in (out / "docs/BACKLOG.md").read_text()
    claude = (out / "CLAUDE.md").read_text()
    assert "## Rules" in claude
    assert not any(heading in claude for heading in shipped.DROPPED_HEADINGS)
    assert "Only the owner needs this." not in claude
    for rel, old, new in shipped.SENTENCES:
        text = (out / rel).read_text()
        assert old not in text
        assert new in text
    assert (out / "README.md").read_text().split("\n")[2:5] == [
        f"{shipped.README_ANCHOR} run them.", "", shipped.README_PARAGRAPH,
    ]


def test_the_commit_is_exported_and_not_what_is_on_disk(tmp_path, capsys) -> None:
    repo = _repo(tmp_path, _sources())
    (repo / "docs/note.md").write_text("Changed since the commit.\n")

    code, _lines, out = _run(tmp_path, repo, capsys)

    assert code == 0
    assert (out / "docs/note.md").read_text() == "A clean page.\n"


def test_the_documented_command_runs_in_isolated_mode_from_another_folder(tmp_path) -> None:
    repo = _repo(tmp_path, _sources())
    done = subprocess.run(
        [sys.executable, "-I", "-B", str(TOOL / "export.py"), str(repo), "HEAD", "public"],
        cwd=tmp_path, capture_output=True, text=True,
    )

    assert done.returncode == 0, done.stdout + done.stderr
    assert (tmp_path / "public" / "CLAUDE.md").is_file()


def test_an_output_folder_that_exists_is_refused_and_left_alone(tmp_path, capsys) -> None:
    repo = _repo(tmp_path, _sources())
    (tmp_path / "public").mkdir()

    code, lines, out = _run(tmp_path, repo, capsys)

    assert code == 1
    assert len(lines) == 1 and lines[0].startswith("REFUSED the output folder already exists")
    assert list(out.iterdir()) == []


# --- the gate ----------------------------------------------------------------


@pytest.mark.parametrize("index", range(len(shipped.PRIVATE_NAMES)))
def test_a_planted_private_name_is_refused_and_nothing_is_written(tmp_path, capsys, index) -> None:
    name = shipped.PRIVATE_NAMES[index]
    sources = _sources() | {"docs/note.md": f"A clean line.\nSee {name.swapcase()} here.\n"}

    code, lines, out = _run(tmp_path, _repo(tmp_path, sources), capsys)

    assert code == 1
    assert f"REFUSED docs/note.md:2: private path or name {name}" in lines
    assert all(line.startswith("REFUSED docs/note.md:2: ") for line in lines)
    _assert_nothing_written(tmp_path, out)


@pytest.mark.parametrize(
    "link",
    [
        f"{HOST}{OWNER}/Tersio",
        f"{HOST}users/{OWNER}/projects/1",
        f"{HOST}{OWNER}/{shipped.PUBLIC_REPOS[0]}-private",
        f"git@github.com:{OWNER}/Tersio.git",
    ],
)
def test_a_private_link_is_refused(tmp_path, capsys, link) -> None:
    sources = _sources() | {"docs/note.md": f"See {link} there.\n"}

    code, lines, out = _run(tmp_path, _repo(tmp_path, sources), capsys)

    assert code == 1
    assert len(lines) == 1 and lines[0].startswith("REFUSED docs/note.md:1: private link ")
    _assert_nothing_written(tmp_path, out)


def test_the_public_repositories_may_be_linked(tmp_path, capsys) -> None:
    links = " ".join(f"https://{HOST}{OWNER}/{name}.git" for name in shipped.PUBLIC_REPOS)
    sources = _sources() | {"docs/note.md": f"{links}\n"}

    code, lines, _out = _run(tmp_path, _repo(tmp_path, sources), capsys)

    assert code == 0, lines


@pytest.mark.parametrize("planted", [PERSONAL, SURNAME.title()])
def test_a_personal_address_from_the_history_is_refused_and_never_printed(
    tmp_path, capsys, planted
) -> None:
    sources = _sources() | {"docs/note.md": f"Ask {planted}.\n"}

    code, lines, out = _run(tmp_path, _repo(tmp_path, sources), capsys)

    assert code == 1
    assert lines == ["REFUSED docs/note.md:1: a personal address or a part of its name"]
    assert SURNAME not in " ".join(lines).lower()
    _assert_nothing_written(tmp_path, out)


def test_the_first_name_the_alias_commits_under_is_allowed(tmp_path, capsys) -> None:
    sources = _sources() | {"docs/note.md": "Grace holds the licence.\n"}

    code, lines, _out = _run(tmp_path, _repo(tmp_path, sources), capsys)

    assert code == 0, lines


def test_a_history_with_no_personal_address_is_refused(tmp_path, capsys) -> None:
    repo = _repo(tmp_path, _sources(), committer=ALIAS)

    code, lines, out = _run(tmp_path, repo, capsys)

    assert code == 1
    assert len(lines) == 1 and "holds no personal address" in lines[0]
    _assert_nothing_written(tmp_path, out)


@pytest.mark.parametrize("content", [b"\xff\xfe", b"text\x00more"])
def test_a_file_that_is_not_text_is_refused(tmp_path, capsys, content) -> None:
    repo = _repo(tmp_path, _sources() | {"docs/picture.bin": content})

    code, lines, out = _run(tmp_path, repo, capsys)

    assert code == 1
    assert lines == ["REFUSED docs/picture.bin: not text, the gate cannot read it"]
    _assert_nothing_written(tmp_path, out)


def test_the_gate_refuses_an_untrimmed_claude_file(tmp_path) -> None:
    source = b"# CLAUDE.md\n\nNothing private here.\n"
    (tmp_path / "CLAUDE.md").write_bytes(source)

    assert gate.gate(tmp_path, ["CLAUDE.md"], [], source) == [
        "CLAUDE.md: reached the copy unchanged from the source"
    ]
    assert gate.gate(tmp_path, ["CLAUDE.md"], [], source + b"A section the trim cut.\n") == []


def test_an_agent_note_that_is_not_left_out_is_refused(tmp_path, capsys, monkeypatch) -> None:
    monkeypatch.setattr(
        shipped, "LEFT_OUT", tuple(p for p in shipped.LEFT_OUT if p != shipped.NEVER_SHIPPED)
    )

    code, lines, out = _run(tmp_path, _repo(tmp_path, _sources()), capsys)

    assert code == 1
    assert lines == ["REFUSED docs/agents/labels.md: a file under docs/agents/ reached the copy"]
    _assert_nothing_written(tmp_path, out)


# --- a rewrite that no longer matches ----------------------------------------


@pytest.mark.parametrize("copies", [0, 2])
@pytest.mark.parametrize("index", range(len(shipped.SENTENCES)))
def test_a_sentence_not_found_exactly_once_is_refused(tmp_path, capsys, index, copies) -> None:
    rel, old, _new = shipped.SENTENCES[index]
    sources = _sources()
    assert sources[rel].count(old) == 1
    sources[rel] = sources[rel].replace(old, "\n\n".join([old] * copies))

    code, lines, out = _run(tmp_path, _repo(tmp_path, sources), capsys)

    assert code == 1
    assert any(
        line.startswith(f"REFUSED {rel}: expected the sentence") and line.endswith(f"found {copies}")
        for line in lines
    ), lines
    _assert_nothing_written(tmp_path, out)


@pytest.mark.parametrize("copies", [0, 2])
@pytest.mark.parametrize("heading", shipped.DROPPED_HEADINGS)
def test_a_dropped_heading_not_found_exactly_once_is_refused(tmp_path, capsys, heading, copies) -> None:
    sources = _sources()
    replacement = "\n\n".join([heading] * copies) if copies else f"{heading} renamed"
    sources["CLAUDE.md"] = sources["CLAUDE.md"].replace(heading, replacement)

    code, lines, out = _run(tmp_path, _repo(tmp_path, sources), capsys)

    assert code == 1
    assert lines == [f"REFUSED CLAUDE.md: expected the heading '{heading}' once, found {copies}"]
    _assert_nothing_written(tmp_path, out)


@pytest.mark.parametrize("copies", [0, 2])
def test_a_readme_anchor_not_found_exactly_once_is_refused(tmp_path, capsys, copies) -> None:
    sources = _sources() | {"README.md": "# Tersio\n" + f"{shipped.README_ANCHOR} run them.\n" * copies}

    code, lines, out = _run(tmp_path, _repo(tmp_path, sources), capsys)

    assert code == 1
    assert lines == [f"REFUSED README.md: expected the paragraph's anchor line once, found {copies}"]
    _assert_nothing_written(tmp_path, out)


def test_a_link_labelled_with_another_issues_number_is_refused(tmp_path, capsys) -> None:
    sources = _sources() | {"docs/note.md": f"[#3]({TRACKER}/4)\n"}

    code, lines, out = _run(tmp_path, _repo(tmp_path, sources), capsys)

    assert code == 1
    assert lines == ["REFUSED docs/note.md: link text #3 points at issue 4"]
    _assert_nothing_written(tmp_path, out)


def test_a_dropped_section_ends_at_the_next_heading_and_not_at_a_comment_in_a_code_block() -> None:
    text = "## Keep\n\n## Gone\n\n```bash\n## a comment\n```\n\n### Under it\n\n## Kept too\n\nbody\n"

    assert rewrite.drop_sections(text, ("## Gone",), "x.md") == ("## Keep\n\n## Kept too\n\nbody\n", [])


# --- this repository ---------------------------------------------------------


def test_the_export_of_the_working_tree_passes_the_gate(tmp_path) -> None:
    out = tmp_path / "public"

    result = export.export_working_tree(ROOT, out)

    assert result.refused == []
    claude = (out / "CLAUDE.md").read_text(encoding="utf-8")
    assert "The reuse goes one way and only one way" in claude
    headings = [line for line in claude.split("\n") if line.startswith("## ")]
    for kept in ("## Traps", "## Tests", "## Do not translate these", "## The Dikta boundary"):
        assert kept in headings
    assert "docs/releasing.md" in claude
    for word in ("laptop", "the server", "../Dikta", "docs/agents", *shipped.PRIVATE_NAMES):
        assert word.lower() not in claude.lower()
    assert not (out / "docs" / "agents").exists()
    assert not (out / "tools").exists()
    assert (out / "docs" / "releasing.md").is_file()
    assert (out / "tests" / "test_release_export.py").is_file()


# --- the alias is one exact address -------------------------------------------

PROVIDER = ALIAS.split("@")[1]
SECOND_SURNAME = "byronsson"
SECOND = f"ada.{SECOND_SURNAME}@{PROVIDER}"
NOREPLY = "users.noreply." + HOST.rstrip("/")


@pytest.fixture(autouse=True)
def _the_fixtures_alias_is_an_alias(monkeypatch) -> None:
    """The gate knows the alias by its digest, so the invented one is added to
    the list, beside the real one the working tree's own export needs."""
    invented = hashlib.sha256(ALIAS.encode()).hexdigest()
    known = getattr(shipped, "ALIAS_DIGESTS", ())
    monkeypatch.setattr(shipped, "ALIAS_DIGESTS", (*known, invented), raising=False)


def _commit_as(repo: Path, address: str, name: str) -> None:
    """One more commit, authored and committed by someone else."""
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    for role in ("AUTHOR", "COMMITTER"):
        env |= {f"GIT_{role}_NAME": name, f"GIT_{role}_EMAIL": address}
    subprocess.run(
        ["git", "-C", str(repo), "-c", "commit.gpgsign=false",
         "commit", "-q", "--allow-empty", "-m", "two"],
        check=True, capture_output=True, env=env,
    )


@pytest.mark.parametrize("planted", [SECOND, SECOND_SURNAME])
def test_a_second_address_at_the_aliass_provider_is_refused(tmp_path, capsys, planted) -> None:
    sources = _sources() | {"docs/note.md": f"Ask {planted}.\n"}
    repo = _repo(tmp_path, sources, committer=ALIAS)
    _commit_as(repo, SECOND, "Ada")

    code, lines, out = _run(tmp_path, repo, capsys)

    assert code == 1
    assert lines == ["REFUSED docs/note.md:1: a personal address or a part of its name"]
    _assert_nothing_written(tmp_path, out)


def test_a_name_committed_under_a_second_address_there_allows_no_first_name(
    tmp_path, capsys
) -> None:
    sources = _sources() | {"docs/note.md": f"Ask {SECOND_SURNAME}.\n"}
    repo = _repo(tmp_path, sources, committer=ALIAS)
    _commit_as(repo, SECOND, SECOND_SURNAME.title())

    code, lines, out = _run(tmp_path, repo, capsys)

    assert code == 1
    assert lines == ["REFUSED docs/note.md:1: a personal address or a part of its name"]
    _assert_nothing_written(tmp_path, out)


@pytest.mark.parametrize("prefix", ["", "12345+"])
def test_the_accounts_noreply_address_is_not_personal(tmp_path, capsys, prefix) -> None:
    repo = _repo(tmp_path, _sources())
    _commit_as(repo, f"{prefix}{OWNER}@{NOREPLY}", "Grace")

    code, lines, _out = _run(tmp_path, repo, capsys)

    assert code == 0, lines
    assert lines[0].endswith("personal addresses checked: 1")


@pytest.mark.parametrize("login", ["adabyronsson", f"not-{OWNER}", f"12345+x{OWNER}"])
def test_another_accounts_noreply_address_is_personal(tmp_path, capsys, login) -> None:
    repo = _repo(tmp_path, _sources())
    _commit_as(repo, f"{login}@{NOREPLY}", "Ada")

    code, lines, _out = _run(tmp_path, repo, capsys)

    assert code == 0, lines
    assert lines[0].endswith("personal addresses checked: 2")


# --- the release identity (GitHub issue #466) ---------------------------------

def _digest(address: str) -> str:
    return hashlib.sha256(address.lower().encode()).hexdigest()


def test_the_former_alias_in_this_repositorys_history_is_personal() -> None:
    """The address releases were once committed under is the author's login
    address, so the gate must count it as personal.  It is known here only by
    its digest, kept in the tool's own list, which does not ship.

    Red when its digest is put back into ``ALIAS_DIGESTS``."""
    history = export.history(ROOT)
    every = {_digest(address) for address, _name in history.entries}
    personal = {_digest(address) for address in gate.personal_addresses(history)}

    assert shipped.FORMER_ALIAS_DIGESTS
    for digest in shipped.FORMER_ALIAS_DIGESTS:
        assert digest in every, "the former alias is not in this history, so this test checks nothing"
        assert digest in personal


def test_the_release_address_is_not_personal_and_the_release_name_is_allowed(
    tmp_path, monkeypatch
) -> None:
    """Releases commit under the account's no-reply address and the release
    name.  The address is never personal, and the release name's first word is
    never refused as a part of another address, even in a history where no
    alias ever committed.

    Red when ``personal_needles`` takes no first name from ``RELEASE_NAME``,
    and when ``RELEASE_ADDRESS`` stops matching ``ACCOUNT_NOREPLY``."""
    monkeypatch.setattr(shipped, "RELEASE_NAME", "Grace Q")
    history = gate.History(((PERSONAL, "Someone"), (shipped.RELEASE_ADDRESS, "Someone")))
    (tmp_path / "first.md").write_text("Grace holds the licence.\n", encoding="utf-8")
    (tmp_path / "surname.md").write_text(f"Ask {SURNAME}.\n", encoding="utf-8")

    hits = gate.gate(tmp_path, ["first.md", "surname.md"], gate.personal_needles(history), None)

    assert gate.personal_addresses(history) == [PERSONAL]
    assert not any(hit.startswith("first.md") for hit in hits)
    assert hits == ["surname.md:1: a personal address or a part of its name"]


# --- which refs the gate reads (GitHub issue #555) ---------------------------

CHECKPOINT = "refs/t3/checkpoints/session-one"


def _commit_on_ref(repo: Path, ref: str, address: str, name: str) -> None:
    """One commit by someone else, reachable only from ``ref``: the checked-out
    branch, the index and the working tree stay as they were."""
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    for role in ("AUTHOR", "COMMITTER"):
        env |= {f"GIT_{role}_NAME": name, f"GIT_{role}_EMAIL": address}
    made = subprocess.run(
        ["git", "-C", str(repo), "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "side"],
        check=True, capture_output=True, text=True, env=env,
    )
    _git(repo, "update-ref", ref, made.stdout.strip())


def _a_note_naming_the_second_address(tmp_path: Path) -> Path:
    """A repository whose own history holds one personal address, and whose
    shipped note names the surname of a second one that only a side ref holds."""
    sources = _sources() | {"docs/note.md": f"Ask {SECOND_SURNAME}.\n"}
    return _repo(tmp_path, sources)


def test_a_checkpoint_ref_adds_no_personal_address(tmp_path, capsys) -> None:
    """T3 Code's session checkpoints sit under ``refs/t3/`` on one machine and
    on no plain clone; their author must not decide the verdict.

    Red when ``history`` reads ``git log --all`` again: the second address
    becomes personal, the note naming its surname is refused and the count
    printed is 2."""
    repo = _a_note_naming_the_second_address(tmp_path)
    _commit_on_ref(repo, CHECKPOINT, SECOND, "Ada")

    code, lines, _out = _run(tmp_path, repo, capsys)

    assert code == 0, lines
    assert lines[0].endswith("personal addresses checked: 1")


@pytest.mark.parametrize("ref", ["refs/heads/side", "refs/tags/v1"])
def test_a_branch_or_a_tag_that_is_not_checked_out_still_counts(tmp_path, capsys, ref) -> None:
    """Guard: the work's own history is read from every local branch and every
    tag, not from ``HEAD`` or ``main`` alone.

    Red when ``history`` is narrowed to ``HEAD`` or one branch: the note naming
    the second surname is then exported, and the exit code is 0."""
    repo = _a_note_naming_the_second_address(tmp_path)
    _commit_on_ref(repo, ref, SECOND, "Ada")

    code, lines, out = _run(tmp_path, repo, capsys)

    assert code == 1
    assert lines == ["REFUSED docs/note.md:1: a personal address or a part of its name"]
    _assert_nothing_written(tmp_path, out)


def test_a_commit_only_a_detached_head_reaches_counts(tmp_path, capsys) -> None:
    """The release is exported from a checked-out commit (docs/releasing.md
    step 1), which may be detached: a commit made there is the work being
    exported, though no branch, tag or remote-tracking branch holds it.

    Red when ``history`` reads only branches, tags and remotes: the note naming
    the second surname is then exported and the exit code is 0."""
    repo = _a_note_naming_the_second_address(tmp_path)
    _commit_on_ref(repo, "refs/heads/scratch", SECOND, "Ada")
    _git(repo, "checkout", "-q", "--detach", "refs/heads/scratch")
    _git(repo, "branch", "-q", "-D", "scratch")

    code, lines, out = _run(tmp_path, repo, capsys)

    assert code == 1
    assert lines == ["REFUSED docs/note.md:1: a personal address or a part of its name"]
    _assert_nothing_written(tmp_path, out)


def test_a_remote_tracking_branch_counts_as_the_works_history(tmp_path, capsys) -> None:
    """Guard of the chosen answer: ``refs/remotes/`` counts.  A clone holds the
    other branches of the work there, and an address on one of them is as
    much the author's as one on a local branch; reading it can only add a
    refusal, never let an address through.

    Red when ``history`` stops reading remote-tracking branches: the note
    naming the second surname is then exported, and the exit code is 0."""
    repo = _a_note_naming_the_second_address(tmp_path)
    _commit_on_ref(repo, "refs/remotes/origin/side", SECOND, "Ada")

    code, lines, out = _run(tmp_path, repo, capsys)

    assert code == 1
    assert lines == ["REFUSED docs/note.md:1: a personal address or a part of its name"]
    _assert_nothing_written(tmp_path, out)
