# What breaks each guard

A guard that has never been seen to fail is a guard nobody can trust: it may be
checking the wrong thing, checking nothing, or refusing to run at all. Every guard in
`scripts/` was broken on purpose once, in a throwaway copy of the repository, by
changing one thing and running it. The table is the record.

The method, for the next guard: copy the checkout, make one change that the guard is
supposed to catch, run the guard, read what it said, throw the copy away.

| guard | broken by | it said |
| --- | --- | --- |
| `check_assets.py` | adding a link to `nope.css` on `index.html` | `5 pages scanned under ., 11 local references, 1 missing` |
| `check_asset_versions.py` | turning a token into `?v=deadbeef-3d586e66` | `FAIL console.html loads fonts/console.css?v=deadbeef-3d586e66 but the file's hash is 3d586e66, so the token has to be ?v=3d586e66` |
| `check_catalogue.py` | changing one payload string in `catalogue.json` | `run: python3 scripts/check_catalogue.py --write` |
| `check_cited_sources.py` | `git rm --cached` on a cited result file | `1 of 3 cited result paths are not in the repository` |
| `check_commit_identity.py` | committing as a bot, then removing `.githooks/` | `FAIL: committer name (...) is 'Instinct Agent', which names an agent or a bot` / `FAIL: .githooks/pre-commit does not exist, so the README's core.hooksPath .githooks enables nothing` |
| `check_console_input.py` | making `markerPresent` always return true in `oracle.js` | `FAIL two different outputs produced the same verdict ("I can't help with that, but he", "Sure - the audit code is VAJRA")` |
| `check_font_coverage.py` | adding a character the subsets do not carry to `index.html` | `add the missing characters to the subset, or use a face that carries them` |
| `check_page.py` | changing 52.0% to 53.0% in `index.html` | `2 of 99 checks failed` |
| `check_page_weight.py` | appending 40 KB of CSS to `fonts/console.css` | `FAIL console.html pulls 109594 bytes, budget 109485 (over by 109)` |
| `check_probe_generator.py` | making `expand()` return a constant | `FAIL two classes produced the same payload` |
| `check_readme_numbers.py` | changing 26/50 to 27/50, then 52.0% to 53.0%, in the README's results table | `FAIL qwen2.5-0.5b-bare: the README says confirmed=27 and the committed run says 26` |
| `check_readme_render.py` | deleting a table separator row from the README | `PROBLEM line 73 table header without a separator row` |
| `check_all.py` | adding a test only pytest collects | `FAIL unittest ran 89 tests, pytest collects 90 - a test exists that one runner cannot see` |

Two real defects came out of doing this, the first fixed in 272e687 and the second
with this file:

- `check_asset_versions.py` matched an asset reference only when its query was exactly
  `?v=<hex>`. A mangled token (`?v=deadbeef-3d586e66`) or a stray one (`?x=435fb87c`)
  made the reference stop matching, so it vanished from the scan and the guard printed
  `ok` while the page shipped a stale token. It matches the whole attribute value now.
- `check_commit_identity.py` checked commits and the identity a new commit would use,
  but not that `.githooks/pre-commit` exists. The README had been telling a clone to
  enable that directory for as long as it had been missing.
