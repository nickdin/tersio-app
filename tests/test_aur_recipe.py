"""The AUR recipe for the package ``tersio`` (GitHub issue #469, ADR-0013).

The server has no Arch: no ``makepkg``, no ``namcap``, no ``pacman``.  So the
recipe is read here as data (its install locations against ``docs/package.md``,
its dependencies, the install script's messages) and its two small functions are
*run*: the PKGBUILD is a bash file, and sourcing it defines them.  The build, an
install and ``namcap`` are the laptop's hand-drive (#471).
"""
from __future__ import annotations

import gzip
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
RECIPE = ROOT / "packaging" / "aur"
PKGBUILD = RECIPE / "PKGBUILD"
INSTALL = RECIPE / "tersio.install"
LAYOUT = ROOT / "docs" / "package.md"
RECIPE_FILES = ("PKGBUILD", "tersio.install", ".SRCINFO", "io.github.nickdin.Tersio.desktop")

# What ./install.sh names as Arch's packages for the overlay, the microphone and the
# clipboard; the recipe depends on exactly these and on python.
ARCH_PACKAGES = {"python-gobject", "python-cairo", "gtk4-layer-shell", "wl-clipboard", "portaudio"}


def _bash(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", "-c", script], cwd=RECIPE, capture_output=True, text=True, timeout=60, check=False
    )


def _variable(name: str) -> str:
    """One scalar the PKGBUILD sets, as bash reads it."""
    done = _bash(f'source "{PKGBUILD}"; printf %s "${{{name}}}"')
    assert done.returncode == 0, done.stderr
    return done.stdout


def _array(name: str) -> list[str]:
    done = _bash(f'source "{PKGBUILD}"; printf "%s\\n" "${{{name}[@]}}"')
    assert done.returncode == 0, done.stderr
    return done.stdout.splitlines()


def _package_body() -> str:
    text = PKGBUILD.read_text()
    return text[text.index("package() {"):]


def _code(path: Path) -> str:
    """A file without its comment lines."""
    return "\n".join(l for l in path.read_text().splitlines() if not l.lstrip().startswith("#"))


# --- the files, and the export ------------------------------------------------


def test_the_recipe_the_install_script_and_the_srcinfo_are_in_the_repository() -> None:
    for name in RECIPE_FILES:
        assert (RECIPE / name).is_file(), name


def test_the_release_export_ships_the_recipe(tmp_path) -> None:
    # The export tool does not ship, so in the public copy there is nothing to
    # run; the agent notes are missing only there too.  In the working
    # repository a tool that has gone missing still fails the import below.
    if not (ROOT / "tools" / "release_export").is_dir() and not (ROOT / "docs" / "agents").is_dir():
        pytest.skip("the public copy ships no export tool to test")
    from tools.release_export import export

    for name in RECIPE_FILES:
        assert not export._is_left_out(f"packaging/aur/{name}"), name

    out = tmp_path / "copy"
    result = export.export_working_tree(ROOT, out)
    assert result.refused == [], result.refused  # the gate passes over the recipe too
    for name in RECIPE_FILES:
        assert (out / "packaging" / "aur" / name).is_file(), name


ADDRESS = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def _files_spelling_an_address(folder: Path) -> list[str]:
    """The names of the files the AUR receives (``RECIPE_FILES``) that spell an address.

    Only those four are read: ``updpkgsums`` leaves the tag's tarball in the folder and
    ``makepkg`` leaves ``src/``, ``pkg/`` and the built package, none of it text and none
    of it sent to the AUR."""
    return [name for name in sorted(RECIPE_FILES) if ADDRESS.search((folder / name).read_text())]


def _folder_after_updpkgsums(tmp_path: Path) -> Path:
    """A copy of the four files the AUR receives, with the tag's gzip tarball beside them
    as ``updpkgsums`` leaves it (a gzip file's second byte, 0x8b, is not valid UTF-8)."""
    folder = tmp_path / "aur"
    folder.mkdir()
    for name in RECIPE_FILES:
        shutil.copy2(RECIPE / name, folder / name)
    (folder / "tersio-0.1.0.tar.gz").write_bytes(gzip.compress(b"the tag's source"))
    return folder


def test_no_address_is_spelled_in_the_recipe() -> None:
    assert _files_spelling_an_address(RECIPE) == []


def test_a_binary_file_left_in_the_recipe_folder_does_not_fail_the_address_check(tmp_path) -> None:
    """The break that turns this red: reading every file in the folder again, which
    reaches the tarball ``updpkgsums`` leaves and raises ``UnicodeDecodeError`` (#557)."""
    folder = _folder_after_updpkgsums(tmp_path)
    assert (folder / "tersio-0.1.0.tar.gz").is_file()
    assert _files_spelling_an_address(folder) == []


@pytest.mark.parametrize("name", RECIPE_FILES)
def test_an_address_in_one_of_the_four_files_the_aur_receives_still_fails_the_check(tmp_path, name) -> None:
    """The break that turns this red: reading none of the four files, which lets an
    address through whatever else lies in the folder (#557)."""
    folder = _folder_after_updpkgsums(tmp_path)
    with (folder / name).open("a") as file:
        file.write("\n# maintainer: someone@example.org\n")
    assert _files_spelling_an_address(folder) == [name]


# --- the source ---------------------------------------------------------------


def test_the_source_is_a_numbered_release_tag_of_the_public_copy_and_its_checksum_is_written_as_a_digest() -> None:
    """The shape only: whether the digest is a real one, or the placeholder of a recipe
    that says it is unreleased, is the next test's question."""
    sources = _array("source")
    assert sources[0].endswith("/nickdin/tersio-app/archive/refs/tags/v" + _variable("pkgver") + ".tar.gz")
    sums = _array("sha256sums")
    assert len(sums) == len(sources)
    assert re.fullmatch(r"[0-9a-f]{64}", sums[0]), "the tarball's checksum is a digest, never SKIP"
    assert re.fullmatch(r"\d+(\.\d+)+", _variable("pkgver"))


def _digest_kind(digest: str) -> str:
    """'real', 'placeholder' (one character repeated, as the all-zero stand-in) or 'not a digest'."""
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        return "not a digest"
    return "placeholder" if len(set(digest)) == 1 else "real"


def test_a_placeholder_is_told_from_a_real_digest() -> None:
    assert _digest_kind("0" * 64) == "placeholder"
    assert _digest_kind("f" * 64) == "placeholder"
    assert _digest_kind("SKIP") == "not a digest"
    assert _digest_kind("0" * 63) == "not a digest"
    assert _digest_kind("9b1f" * 16) == "real"
    assert _digest_kind("0123456789abcdef" * 4) == "real"


def test_the_tarballs_checksum_is_a_real_digest_or_the_recipe_says_it_is_unreleased() -> None:
    """#469: the pin waits for the first release that carries ``packaging/``. Until then
    the recipe ships a placeholder and marks itself with ``_unreleased``; the marker and
    the placeholder go together, and neither stands alone."""
    digest = _array("sha256sums")[0]
    kind = _digest_kind(digest)
    marked = bool(_variable("_unreleased"))
    assert kind != "not a digest", f"the first checksum is {digest!r}: neither a digest nor a placeholder"
    assert (kind, marked) in {("real", False), ("placeholder", True)}, (
        f"the test sees a {kind} checksum and a recipe that "
        f"{'marks itself _unreleased' if marked else 'does not mark itself _unreleased'}: "
        "a placeholder needs the marker, and pinning the real digest removes it"
    )


# --- where the files go: against docs/package.md --------------------------------


def test_the_install_locations_are_the_layouts() -> None:
    layout = LAYOUT.read_text()
    body = _package_body()
    # The two roots, as docs/package.md names them.
    assert "/usr/bin/tersio" in layout and "/usr/lib/tersio/" in layout
    assert _variable("_lib") == "/usr/lib/tersio"
    assert 'install -Dm755 packaging/tersio "$pkgdir/usr/bin/tersio"' in body
    # The marker, the sealed copy and the program, each under the root.
    assert '> "$pkgdir$_lib/PACKAGE"' in body
    assert 'final="$_lib/venv"' in body and 'venv="$pkgdir$final"' in body
    # app/ holds exactly the entries the layout lists.
    for entry in ("tersio/", "run.sh", "install.sh", "autostart/", "requirements.txt",
                  "docs/design/assets/logos/tersio-app-icon.svg"):
        assert entry in layout, entry
    assert 'cp -a tersio autostart "$pkgdir$_lib/app/"' in body
    assert 'install -m755 run.sh install.sh "$pkgdir$_lib/app/"' in body
    assert 'install -m644 requirements.txt "$pkgdir$_lib/app/"' in body
    assert '"$pkgdir$_lib/app/docs/design/assets/logos/tersio-app-icon.svg"' in body
    # And no other part of the repository is put under app/.
    under_app = set(re.findall(r'"\$pkgdir\$_lib/app/([^"/]*)', body))
    assert under_app <= {"", "docs/design/assets/logos/tersio-app-icon.svg".split("/")[0]}


def _layout_entries() -> dict[str, bool]:
    """The fenced layout block of docs/package.md, as {absolute path: is a folder}.

    A line holds one or more paths (``run.sh  install.sh``) and then a description,
    the first piece of the line that holds a space. A line is indented under the
    nearest folder above it that has less indentation.
    """
    block = re.search(r"## The layout\n.*?```\n(.*?)```", LAYOUT.read_text(), re.S)
    assert block, "docs/package.md has no fenced layout block under '## The layout'"
    entries: dict[str, bool] = {}
    folders: list[tuple[int, str]] = []
    for line in block.group(1).splitlines():
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        while folders and folders[-1][0] >= indent:
            folders.pop()
        parent = folders[-1][1] if folders else ""
        tokens = []
        for piece in re.split(r" {2,}", line.strip()):
            if " " in piece:
                break  # the description
            tokens.append(piece)
        assert tokens, f"no path on the layout line {line!r}"
        for token in tokens:
            entries[token if token.startswith("/") else parent + token] = token.endswith("/")
        if tokens[0].endswith("/"):
            folders.append((indent, tokens[0] if tokens[0].startswith("/") else parent + tokens[0]))
    return entries


def _installed_by_package(tmp_path: Path, *, sealed_copy_files: dict[str, str] | None = None) -> Path:
    """Run the recipe's real ``package()`` against a pretend release and a pretend sealed
    copy, and return the ``$pkgdir`` it filled.

    The release holds what the public copy holds, and more (tests, docs, a README), so a
    recipe that copies too much shows. The sealed copy is a folder in ``$srcdir/venv``
    whose interpreter is a script that answers the two questions ``package()`` asks it;
    ``sealed_copy_files`` adds files to it, named relative to ``$srcdir/venv``, with the
    text ``@SRCDIR@`` standing for the build folder. Linking ``gi`` and ``cairo`` is its
    own tests' business and is a no-op here.
    """
    srcdir, pkgdir = tmp_path / "src", tmp_path / "pkg"
    release = srcdir / "tersio-app-0.1.0"
    files = {
        "tersio/__init__.py": "", "tersio/road.py": "", "autostart/io.github.nickdin.Tersio.desktop": "",
        "autostart/earlier/old.desktop": "", "run.sh": "#!/bin/sh\n", "install.sh": "#!/bin/sh\n",
        "requirements.txt": "numpy\n", "LICENSE": "MIT\n", "README.md": "", "tests/test_x.py": "",
        "tools/x.py": "", "docs/other.md": "", "docs/design/assets/logos/tersio-app-icon.svg": "<svg/>",
        "packaging/tersio": "#!/bin/sh\n",
    }
    for name, text in files.items():
        (release / name).parent.mkdir(parents=True, exist_ok=True)
        (release / name).write_text(text)
    (srcdir / "io.github.nickdin.Tersio.desktop").write_text("[Desktop Entry]\n")
    venv = srcdir / "venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "bin" / "python").write_text(
        "#!/usr/bin/env bash\n"
        'case "$*" in\n'
        '  *sysconfig*) echo "$(cd "$(dirname "$0")/.." && pwd)/lib/python3.13/site-packages" ;;\n'
        "  *compileall*) exit 0 ;;\n"
        '  *) echo "the pretend python was asked: $*" >&2; exit 1 ;;\n'
        "esac\n"
    )
    (venv / "bin" / "python").chmod(0o755)
    (venv / "pyvenv.cfg").write_text(f"home = /usr/bin\ncommand = /usr/bin/python -m venv {venv}\n")
    for name, text in (sealed_copy_files or {}).items():
        (venv / name).parent.mkdir(parents=True, exist_ok=True)
        (venv / name).write_text(text.replace("@SRCDIR@", str(srcdir)))
    pkgdir.mkdir()
    done = _bash(
        f'set -e; srcdir="{srcdir}"; pkgdir="{pkgdir}"; source "{PKGBUILD}"; '
        "_link_gtk_bindings() { :; }; package"
    )
    assert done.returncode == 0, done.stderr
    return pkgdir


def test_package_installs_the_paths_of_the_layouts_block_and_nothing_else(tmp_path) -> None:
    """``package()`` run against a pretend release installs the paths of docs/package.md's
    layout block, all of them and nothing else, both read from the files themselves."""
    entries = _layout_entries()
    assert len(entries) >= 12, entries  # the block was read, not an empty one
    pkgdir = _installed_by_package(tmp_path)

    missing = sorted(
        path for path, is_folder in entries.items()
        if not (pkgdir / path.lstrip("/")).exists() or (pkgdir / path.lstrip("/")).is_dir() != is_folder
    )
    assert not missing, f"in the layout and not installed (or the wrong kind): {missing}"

    containers = {path for path in entries if any(other != path and other.startswith(path) for other in entries)}
    unlisted = []
    for file in sorted(p for p in pkgdir.rglob("*") if not p.is_dir() or p.is_symlink()):
        name = "/" + file.relative_to(pkgdir).as_posix()
        owners = [path for path, is_folder in entries.items()
                  if name == path or (is_folder and name.startswith(path))]
        if not owners or max(owners, key=len) in containers:
            unlisted.append(name)
    assert not unlisted, f"installed and not in the layout: {unlisted}"


def test_no_build_path_survives_into_the_package_not_even_inside_site_packages(tmp_path) -> None:
    """#500: a ``.pth`` file and a script under ``site-packages`` that name the build
    folder are rewritten to the folder the sealed copy will live in, and nothing in the
    package names ``$srcdir`` afterwards."""
    site = "lib/python3.13/site-packages"
    pkgdir = _installed_by_package(tmp_path, sealed_copy_files={
        "bin/pip": "#!@SRCDIR@/venv/bin/python\n",
        f"{site}/extra.pth": "@SRCDIR@/venv/lib/python3.13/site-packages/extra\n",
        f"{site}/tool/launcher.sh": "#!@SRCDIR@/venv/bin/python\nexec tool\n",
    })
    final = pkgdir / "usr/lib/tersio/venv"
    srcdir = str(tmp_path / "src")
    assert (final / "bin/pip").read_text() == "#!/usr/lib/tersio/venv/bin/python\n"
    pth = final / "lib/python3.13/site-packages/extra.pth"
    assert pth.read_text() == "/usr/lib/tersio/venv/lib/python3.13/site-packages/extra\n"
    assert (final / "lib/python3.13/site-packages/tool/launcher.sh").read_text() == (
        "#!/usr/lib/tersio/venv/bin/python\nexec tool\n"
    )
    leftovers = [p for p in pkgdir.rglob("*") if p.is_file() and srcdir in p.read_text(errors="ignore")]
    assert leftovers == []


def test_the_build_fails_when_a_build_path_is_left_in_the_package(tmp_path) -> None:
    """A path the rewrite cannot have meant (the release's folder, not the sealed copy's)
    is left in a file: ``package()`` stops instead of shipping it."""
    try:
        _installed_by_package(tmp_path, sealed_copy_files={
            "lib/python3.13/site-packages/leftover.txt": "@SRCDIR@/tersio-app-0.1.0/x\n",
        })
    except AssertionError as error:
        assert "leftover.txt" in str(error)
    else:
        raise AssertionError("package() succeeded with the build folder named inside the package")


def test_the_layout_block_is_read_as_the_paths_it_lists() -> None:
    """The reader itself, on the block as it stands: it finds the lines #498 names."""
    entries = _layout_entries()
    assert entries["/usr/bin/tersio"] is False
    assert entries["/usr/lib/tersio/"] is True and entries["/usr/lib/tersio/venv/"] is True
    assert entries["/usr/lib/tersio/app/run.sh"] is False and entries["/usr/lib/tersio/app/install.sh"] is False
    assert entries["/usr/lib/tersio/app/docs/design/assets/logos/tersio-app-icon.svg"] is False
    assert entries["/usr/share/applications/io.github.nickdin.Tersio.desktop"] is False
    assert entries["/usr/share/icons/hicolor/scalable/apps/io.github.nickdin.Tersio.svg"] is False
    assert entries["/usr/share/licenses/tersio/LICENSE"] is False


def test_the_icon_and_the_desktop_entry_go_where_the_desktop_and_the_portal_look() -> None:
    body = _package_body()
    app_id = _variable("_app_id")
    assert app_id == "io.github.nickdin.Tersio"
    assert "/usr/share/icons/hicolor/scalable/apps/$_app_id.svg" in body
    assert "/usr/share/applications/$_app_id.desktop" in body
    entry = (RECIPE / f"{app_id}.desktop").read_text()
    assert re.search(r"^Exec=tersio$", entry, re.M)
    assert re.search(rf"^Icon={re.escape(app_id)}$", entry, re.M)


def test_nothing_is_put_in_the_systems_autostart_folder() -> None:
    code = _code(PKGBUILD)
    assert "/etc/xdg" not in code
    assert "/usr/share/autostart" not in code
    assert not [l for l in code.splitlines() if "install" in l and "/autostart" in l and "$_lib/app" not in l]


def test_a_tree_laid_out_as_the_recipe_writes_it_is_the_package_to_tersio_road(tmp_path) -> None:
    from tersio import road

    body = _package_body()
    marker = re.search(r'> "\$pkgdir\$_lib/(\w+)"', body)
    program = re.search(r'cp -a tersio autostart "\$pkgdir\$_lib/(\w+)/"', body)
    assert marker and program
    # The names are the recipe's own, read out of it; the question is road.py's own.
    root = tmp_path / "usr" / "lib" / "tersio"
    (root / program.group(1) / "tersio").mkdir(parents=True)
    (root / program.group(1) / "tersio" / "road.py").write_text("")
    assert road.package_root(root / program.group(1) / "tersio" / "road.py") is None  # no marker yet
    (root / marker.group(1)).write_text("0.1.0\n")
    assert road.package_root(root / program.group(1) / "tersio" / "road.py") == root


def test_the_command_is_the_launcher_in_the_repository_and_is_installed_executable() -> None:
    assert (ROOT / "packaging" / "tersio").stat().st_mode & stat.S_IXUSR
    assert "install -Dm755 packaging/tersio" in _package_body()


# --- what it depends on -------------------------------------------------------


def test_it_depends_on_python_and_the_systems_overlay_microphone_and_clipboard_packages() -> None:
    depends = set(_array("depends"))
    assert depends == ARCH_PACKAGES | {"python"}
    # install.sh's own list is the README's Arch list: the recipe and the script agree.
    listed = re.search(r'^ARCH_PACKAGES="([^"]*)"', (ROOT / "install.sh").read_text(), re.M)
    assert listed is not None and set(listed.group(1).split()) == ARCH_PACKAGES


def test_none_of_the_sealed_copys_libraries_is_an_arch_dependency() -> None:
    # ADR-0013: the libraries requirements.txt names are the package's own, never Arch's.
    sealed = re.compile(r"python-(anthropic|faster|ctranslate|sounddevice|numpy|httpx|av|dbus)")
    assert not [d for d in _array("depends") + _array("makedepends") if sealed.match(d)]


# --- the sealed copy ----------------------------------------------------------


def _names(lines: list[str]) -> list[str]:
    return [
        re.split(r"[<>=!~;\[ ]", line.strip(), maxsplit=1)[0].lower()
        for line in lines
        if line.strip() and not line.lstrip().startswith("#")
    ]


def test_the_sealed_copy_is_built_from_requirements_without_pytest() -> None:
    done = _bash(f'source "{PKGBUILD}"; _runtime_requirements "{ROOT / "requirements.txt"}"')
    assert done.returncode == 0, done.stderr
    kept = _names(done.stdout.splitlines())
    everything = _names((ROOT / "requirements.txt").read_text().splitlines())
    assert "pytest" in everything  # the file does name it, so the filter has something to do
    assert "pytest" not in kept
    assert kept == [n for n in everything if n != "pytest"]  # and drops nothing else


def test_the_filter_does_not_drop_a_library_whose_name_begins_with_pytest(tmp_path) -> None:
    requirements = tmp_path / "r.txt"
    requirements.write_text("pytest>=8\npytest-asyncio==1\nPyTest [x] >=9\nnumpy>=1\n")
    done = _bash(f'source "{PKGBUILD}"; _runtime_requirements "{requirements}"')
    # The test runner goes, in any spelling; a different library with the prefix stays.
    assert done.stdout.splitlines() == ["pytest-asyncio==1", "numpy>=1"]


def test_the_build_installs_the_filtered_list_and_never_the_file_itself() -> None:
    build = PKGBUILD.read_text().split("build() {")[1].split("package() {")[0]
    assert '_runtime_requirements requirements.txt > "$srcdir/requirements-runtime.txt"' in build
    installs = [l for l in build.splitlines() if "pip" in l and "install" in l]
    assert installs and all('-r "$srcdir/requirements-runtime.txt"' in l for l in installs)


def _fake_python(path: Path, *, version: str, gi: str | None, cairo: str | None) -> Path:
    """An interpreter that answers the three questions the linker asks."""
    def answer(found: str | None, name: str) -> str:
        if found:
            return f"echo {found}"
        return f'echo "ModuleNotFoundError: No module named {name}" >&2; exit 1'

    path.write_text(
        "#!/usr/bin/env bash\n"
        'code="$2"\n'
        'case "$code" in\n'
        f'  *version_info*) echo "{version}" ;;\n'
        f'  "import gi"*) {answer(gi, "gi")} ;;\n'
        f'  "import cairo"*) {answer(cairo, "cairo")} ;;\n'
        "esac\n"
    )
    path.chmod(0o755)
    return path


def _link(tmp_path: Path, *, venv_version: str, system_version: str, gi="/usr/lib/py/gi",
          cairo="/usr/lib/py/cairo") -> tuple[subprocess.CompletedProcess[str], Path]:
    site = tmp_path / "site"
    site.mkdir(exist_ok=True)
    venv_python = _fake_python(tmp_path / "venv-python", version=venv_version, gi=None, cairo=None)
    system_python = _fake_python(tmp_path / "system-python", version=system_version, gi=gi, cairo=cairo)
    done = _bash(f'source "{PKGBUILD}"; _link_gtk_bindings "{venv_python}" "{system_python}" "{site}"')
    return done, site


def test_gi_and_cairo_are_linked_into_the_sealed_copy_to_the_systems_folders(tmp_path) -> None:
    done, site = _link(tmp_path, venv_version="3.13", system_version="3.13")
    assert done.returncode == 0, done.stderr
    assert (site / "gi").readlink() == Path("/usr/lib/py/gi")
    assert (site / "cairo").readlink() == Path("/usr/lib/py/cairo")
    assert sorted(p.name for p in site.iterdir()) == ["cairo", "gi"]  # nothing else is linked in


def test_the_link_is_refused_when_the_python_versions_differ(tmp_path) -> None:
    done, site = _link(tmp_path, venv_version="3.12", system_version="3.13")
    assert done.returncode != 0
    assert "3.12" in done.stderr and "3.13" in done.stderr and "not linked" in done.stderr
    assert list(site.iterdir()) == []


def test_the_link_is_refused_when_the_system_has_no_gtk_bindings(tmp_path) -> None:
    done, site = _link(tmp_path, venv_version="3.13", system_version="3.13", gi=None)
    assert done.returncode != 0
    assert "no gi" in done.stderr
    assert list(site.iterdir()) == []


def test_a_copy_of_gi_already_in_the_sealed_copy_is_never_overwritten(tmp_path) -> None:
    (tmp_path / "site").mkdir()
    (tmp_path / "site" / "gi").mkdir()
    done, site = _link(tmp_path, venv_version="3.13", system_version="3.13")
    assert done.returncode != 0
    assert (site / "gi").is_dir() and not (site / "gi").is_symlink()


def test_a_failing_link_fails_the_build() -> None:
    code = _code(PKGBUILD)
    assert re.search(r'^\s*_link_gtk_bindings "\$venv/bin/python" /usr/bin/python3 "\$site"\s*$', code, re.M)
    assert "|| true" not in code  # nothing in the recipe swallows a failure


# --- the messages -------------------------------------------------------------


def _message(function: str) -> str:
    done = _bash(f'source "{INSTALL}"; {function}')
    assert done.returncode == 0, done.stderr
    return done.stdout


def test_after_install_one_line_says_to_run_tersio_install() -> None:
    lines = _message("post_install").splitlines()
    assert len(lines) == 1
    assert "tersio install" in lines[0]


def test_after_an_upgrade_one_line_says_to_restart_tersio_for_the_new_version() -> None:
    lines = _message("post_upgrade").splitlines()
    assert len(lines) == 1
    assert re.search(r"restart tersio for the new version", lines[0], re.I)
    assert "tersio install" not in lines[0]


def test_the_recipe_never_starts_stops_or_restarts_tersio() -> None:
    code = _code(INSTALL) + "\n" + _code(PKGBUILD)
    for word in ("systemctl", "pkill", "killall", "kill ", "nohup", "setsid", "daemon-reload"):
        assert word not in code, word
    assert not re.search(r"^\s*(exec\s+)?tersio\b", code, re.M)  # no line runs it
    hooks = re.findall(r"^(\w+)\(\) \{", _code(INSTALL), re.M)
    assert sorted(hooks) == ["post_install", "post_upgrade"]  # no hook for a removal or a start


def test_the_srcinfo_agrees_with_the_pkgbuild() -> None:
    info = (RECIPE / ".SRCINFO").read_text()
    pairs = [tuple(part.strip() for part in line.split("=", 1)) for line in info.splitlines() if "=" in line]

    def values(key: str) -> list[str]:
        return [v for k, v in pairs if k == key]

    assert values("pkgver") == [_variable("pkgver")]
    assert values("pkgrel") == [_variable("pkgrel")]
    assert set(values("depends")) == set(_array("depends"))
    assert set(values("makedepends")) == set(_array("makedepends"))
    assert values("sha256sums") == _array("sha256sums")
    assert values("install") == ["tersio.install"]
