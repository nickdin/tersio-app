# Releasing into the public copy

**Every release is cut from an exported copy, never pushed from the working repository.** The working repository and its tracker stay private. The public repository, `nickdin/tersio-app`, is the release copy, and each release is exported into it. The export tool is in the working repository's `tools/release_export/`; it does not ship.

**Every release is committed under one identity, in the public copy and in the AUR alike: the name `Nicklas` and GitHub's no-reply address for the account, `25173242+nickdin@users.noreply.github.com`** — `RELEASE_NAME` and `RELEASE_ADDRESS` in `tools/release_export/shipped.py`. No other address of the author's may appear in the public copy or the AUR, the login address above all: the first public copy was committed under it, which is why that copy is deleted and recreated (GitHub issue #466).

Run the export in a full clone of the working repository. The gate reads the addresses it checks for from the work's own history: the checked-out commit (`HEAD`, which may be detached), every local branch (`refs/heads/`), every tag (`refs/tags/`) and every remote-tracking branch (`refs/remotes/`). No other ref counts, so T3 Code's session checkpoints under `refs/t3/`, which exist on the laptop's clone and on no plain clone, never change the verdict. The export refuses if that history holds no personal address. Every address there counts as personal except GitHub's no-reply address for the account and the few listed in `tools/release_export/shipped.py`. Each is matched whole, so another address that merely resembles an allowed one is personal. A personal address's parts are refused as well, except the first word of the release name.

Before exporting, bring `docs/release-notes.md` up to the release: complete its *Next release* section and rename that heading to the tag. The notes are what an existing user reads to learn what changes for them, above all a step they have to take.

1. **Export** the commit to be released, with that commit checked out, into a folder that does not exist yet:

   ```bash
   python3 -I tools/release_export/export.py . <commit> <output-folder>
   ```

   A pass exits 0 and prints how many files shipped, how many tracker links it rewrote and how many personal addresses it checked for. A refusal exits 1, prints one `REFUSED` line per problem, and leaves no output folder.

2. **Run the full suite inside a throwaway duplicate of the copy**, so that what the run writes never reaches the release: `cp -a <output-folder> <tested-folder>`, then in `<tested-folder>` run the working repository's `.venv/bin/python -m pytest` by its full path. It must pass. The export's own tests are skipped there, and say so.

3. **Replace the whole tree of a fresh clone** of `nickdin/tersio-app`, so that a file the export no longer ships is deleted there too:

   ```bash
   git clone https://github.com/nickdin/tersio-app <clone>
   cd <clone>
   git rm -rq .
   cp -a <output-folder>/. .
   git add -A -f
   who=(-c user.name='Nicklas' -c user.email='25173242+nickdin@users.noreply.github.com')
   git "${who[@]}" commit -m '<tag>'
   git "${who[@]}" tag -a <tag> -m '<tag>'
   ```

   **One commit per release, with the release name and address passed explicitly**, as above: a machine's global git config may hold another identity. `git ls-files | wc -l` must print the number of files the export said it shipped. Then push the branch and the tag, and nothing else.

4. **Check from a fresh clone.** Clone the public repository again into a new folder. `diff -r --exclude=.git <fresh-clone> <output-folder>` must print nothing. `git log --format='%an %ae %cn %ce'` must show only the release identity above, and `git ls-remote --refs origin` only the main branch and the release tags.

5. **Publish the GitHub release.** The tag alone shows on the public copy's *Tags* page; a release puts it on the *Releases* page with its notes, which is where people look for the latest build. Write the tag's section of `docs/release-notes.md`, from the exported copy, its heading left out, to a file outside both folders, and publish:

   ```bash
   gh release create <tag> -R nickdin/tersio-app --verify-tag --title <tag> --notes-file <notes-file>
   ```

   `--verify-tag` refuses if the tag was not pushed in step 3. Then open <https://github.com/nickdin/tersio-app/releases/latest> and check that it shows `<tag>`.

6. **Bring the AUR to the new version, in the same sitting.** **Until the package has been published once, skip this step**: its first upload (GitHub issue #472) waits on an AUR account, and the release is finished at step 5 (ADR-0013's amendment of 2026-12-21). The README's Install section then says the package is not in the AUR yet. **The first upload deletes that notice** (the paragraph that begins "The package is not in the AUR yet") in the working repository, in the same sitting, and from the next release on this step is never skipped. Tersio's package, `tersio` in the Arch User Repository, is built from a release tag of the public copy (ADR-0013). This step runs on an Arch machine, because `makepkg` and `updpkgsums` (from `pacman-contrib`) exist only there, and it pushes with the SSH key of the AUR account `nickdin`. It comes after the tag is pushed, because the recipe pins the checksum of the tag's tarball, and a tarball cannot hold its own checksum. So the recipe inside each release names the release before it; the copy in the AUR repository is the one users build from.

   In the working repository, set `pkgver` in `packaging/aur/PKGBUILD` to the new tag without its `v`, and `pkgrel` to `1`. The first release made for the package also deletes the line `_unreleased=yes`: `tests/test_aur_recipe.py` fails on a real checksum with that line and on the placeholder without it. Then, from the working repository's top folder:

   ```bash
   (cd packaging/aur && updpkgsums && makepkg --printsrcinfo > .SRCINFO)
   .venv/bin/python -m pytest tests/test_aur_recipe.py
   git add packaging/aur/PKGBUILD packaging/aur/.SRCINFO
   git commit -m 'AUR recipe: <version>-1'
   git push
   ```

   `updpkgsums` downloads the tag's tarball from the public copy into `packaging/aur/` and pins its checksum. `.gitignore` keeps that tarball, and anything else `makepkg` leaves there, out of the commit and out of the next export. The commit is what the next export ships.

   Then, still from the top folder, commit the same four files to the AUR repository and push them. `<aur-clone>` is a new folder outside the working repository. The clone names its branch `master` explicitly, because a first clone of the still-empty AUR repository would otherwise take the machine's own default branch name:

   ```bash
   git -c init.defaultBranch=master clone ssh://aur@aur.archlinux.org/tersio.git <aur-clone>
   cp packaging/aur/{PKGBUILD,.SRCINFO,tersio.install,io.github.nickdin.Tersio.desktop} <aur-clone>/
   cd <aur-clone>
   git add PKGBUILD .SRCINFO tersio.install io.github.nickdin.Tersio.desktop
   who=(-c user.name='Nicklas' -c user.email='25173242+nickdin@users.noreply.github.com')
   git "${who[@]}" commit -m '<version>-1'
   git push
   ```

   **The AUR commit carries the release identity too, passed explicitly as in step 3.** The address the AUR account is registered to never appears in a commit, and neither does any other address of the author's.

   **Then open <https://aur.archlinux.org/packages/tersio> and check that it shows `<version>-1`. A release is not finished until it does.** A package that falls behind gets flagged out of date by its users, which is the sign that a release stopped before this step.

**A refusal is fixed in the source, and the export run again**, never by editing the output, which the next export would overwrite. The same export and gate run over the working tree in the test suite (`tests/test_release_export.py`), so a refusal on release day means a test here was already failing.

## What the export changes

The lists are in `tools/release_export/shipped.py`, side by side.

- **Left out:** the plans, the acceptance queue and its evidence, the agent notes on the tracker, the refused ideas in `.out-of-scope/`, and the export tool.
- **Rewritten:** each link into the private tracker becomes a plain issue number. A few exact sentences are replaced, some sections of `CLAUDE.md` are cut, and the README gains a paragraph saying what the issue numbers point at. Each sentence, section heading and the README's anchor line must be found exactly once.
- **Refused:** a link to the private tracker, the project board or another private repository; a private path or name; a personal address from the history, or a part of its name other than a first name; a file that is not text; anything under the agent notes' folder; and a `CLAUDE.md` that is unchanged from the source.

## When Arch moves to a new Python version

About once a year Arch replaces its system Python with a new version, in place. The sealed copy each user's machine built stays under the old version, and from then on `tersio` refuses to start: it raises a card and prints a line saying to run `yay -S tersio` (`docs/package.md`). That repairs one machine. The recipe's release number repairs every machine, because an AUR helper rebuilds a package only when its version or release number changes.

**Within days of the new Python reaching Arch's repositories**, on an Arch machine:

1. In the working repository, raise `pkgrel` in `packaging/aur/PKGBUILD` by one. `pkgver` and the checksum stay, because the source is the same tag.
2. From the working repository's top folder, run `(cd packaging/aur && makepkg --printsrcinfo > .SRCINFO)`, then `.venv/bin/python -m pytest tests/test_aur_recipe.py`, then commit `packaging/aur/PKGBUILD` and `packaging/aur/.SRCINFO` and push.
3. Copy, commit and push the four files to the AUR repository as in step 6, with the message `<version>-<pkgrel>`, and check that the AUR page shows the new release number.

Ordinary updates then rebuild the sealed copy for everyone. What says the bump is due: the new Python arriving in an update of your own machine, your own Tersio raising the rebuild card, or a user flagging the package out of date.
