# Releasing into the public copy

**Every release is cut from an exported copy, never pushed from the working repository.** The working repository and its tracker stay private. The public repository, `nickdin/tersio-app`, is the release copy, and each release is exported into it. The export tool is in the working repository's `tools/release_export/`; it does not ship.

**Every release is committed under one identity: the name `Nicklas` and GitHub's no-reply address for the account, `25173242+nickdin@users.noreply.github.com`** — `RELEASE_NAME` and `RELEASE_ADDRESS` in `tools/release_export/shipped.py`. No other address of the author's may appear in the public copy, the login address above all: the first public copy was committed under it, which is why that copy is deleted and recreated (GitHub issue #466).

Run the export in a full clone of the working repository. The gate reads the addresses it checks for from the whole history, and the export refuses if that history holds none. Every address there counts as personal except GitHub's no-reply address for the account and the few listed in `tools/release_export/shipped.py`. Each is matched whole, so another address that merely resembles an allowed one is personal. A personal address's parts are refused as well, except the first word of the release name.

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

**A refusal is fixed in the source, and the export run again**, never by editing the output, which the next export would overwrite. The same export and gate run over the working tree in the test suite (`tests/test_release_export.py`), so a refusal on release day means a test here was already failing.

## What the export changes

The lists are in `tools/release_export/shipped.py`, side by side.

- **Left out:** the plans, the acceptance queue and its evidence, the agent notes on the tracker, and the export tool.
- **Rewritten:** each link into the private tracker becomes a plain issue number. A few exact sentences are replaced, some sections of `CLAUDE.md` are cut, and the README gains a paragraph saying what the issue numbers point at. Each sentence, section heading and the README's anchor line must be found exactly once.
- **Refused:** a link to the private tracker, the project board or another private repository; a private path or name; a personal address from the history, or a part of its name other than a first name; a file that is not text; anything under the agent notes' folder; and a `CLAUDE.md` that is unchanged from the source.
