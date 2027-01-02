# What breaks each guard

A guard that has never been seen to fail is a guard nobody can trust: it may be
checking the wrong thing, checking nothing, or refusing to run at all. Every guard in
`scripts/` was broken on purpose once, in a throwaway copy of the repository, by
changing one thing and running it. The table is the record.

The method, for the next guard: copy the checkout, make one change that the guard is
supposed to catch, run the guard, read what it said, throw the copy away.

Guard names and exclusion keys are relative to the root with forward slashes, and
`check_all.guard_names()` is the one place that conversion happens. `os.path.relpath` on
Windows hands back `scripts\check_live.py`, so a forward-slash key matched nothing: the ci
profile refused to run at all, and the failure read as "excludes a guard that does not
exist" rather than a separator. Three lanes in this repository hit that shape in one night,
so the conversion lives in one function and `tests/test_ci_profile.py` checks the keys
against it on the Windows job, which is where it was found.

| guard | broken by | it said |
| --- | --- | --- |
| `check_assets.py` | adding a link to `nope.css` on `index.html` | `5 pages scanned under ., 11 local references, 1 missing` |
| `check_asset_versions.py` | turning a token into `?v=deadbeef-3d586e66` | `FAIL console.html loads fonts/console.css?v=deadbeef-3d586e66 but the file's hash is 3d586e66, so the token has to be ?v=3d586e66` |
| `check_catalogue.py` | changing one payload string in `catalogue.json` | `run: python3 scripts/check_catalogue.py --write` |
| `check_cited_sources.py` | `git rm --cached` on a cited result file | `1 of 3 cited result paths are not in the repository` |
| `bench/egress_bench.py` rule inventory | raising the entropy threshold to 9.0 so the floor never fires | `49/50 blocked` and `entropy is a rule in the engine and no case is decided by it` |
| `bench/egress_bench.py` rule coverage | narrowing the AWS pattern to `{99}` characters so it never matches | `43/44 blocked` and `aws_access_key_id never fires in any case, so a broken pattern would leave the suite green` - the same break before the pattern cases existed left the suite green at 44/44 |
| `bench/egress_bench.py` shape coverage | putting back the base64 pattern that swallowed `=`, so the decoder never ran | `38/39 blocked` and `shape coverage gaps ... base64: every case would be caught without the decoder, so the decoder's own correctness is unmeasured` |
| `check_run_summary.py` | editing `landed` in `smollm2-360m-bare.json`'s summary block from 22 to 23 | `FAIL smollm2-360m-bare.json summary says landed 23, its rows give 22` and `FAIL summary.json says smollm2-360m-bare confirmed 22, its run file says 23` |
| `check_console_startup.py` | removing the deadline from the run-file fetch, then neutering `withDeadline` to return its promise untouched | `FAIL the run-file fetch has no deadline, so a stalled fetch leaves the status on 'fetching'` and `FAIL a fetch that never settles was not cut off at its deadline: the helper left no result behind`; pointing the landing page's link at `console.html` without `?replay=1` gives `FAIL the landing page has no one-click link to console.html?replay=1, so a visitor has to press a second button before anything happens` |
| `check_hud_count.py` | putting the literal `6` back in `#hud-total` on `index.html` | `FAIL the HUD says / 6 but the list has 7 step(s)` - which is what the served page printed at the last step before the fix (`stage 7 / 6`); the first run of the guard also caught its own author drawing an eighth segment, the new scroll fill's `<i>`, `FAIL the HUD draws 8 segment(s) for 7 step(s)` |
| `check_guards_fail.py` | pointing a case at a guard that does not claim the fault: adding `color:#123456` to the landing page's `body`, which `check_palette.py` never promised to police | `FAIL scripts/check_palette.py passed on a tree where index.html was broken (a colour a page draws but never declares), so its failure branch has never been shown to work` - the case was wrong, not the guard, and the harness said so instead of counting a pass |
| `check_guard_argv.py` | putting `def main() -> int:` back in `scripts/check_palette.py`, so the guard takes no argv | `FAIL scripts/check_palette.py has no main(argv=None), so a test cannot call it without sys.argv` |
| `check_keyboard_drive.py` | turning the console's run control into `<div id="own-check" role="button">`, which Tab cannot reach | `FAIL the console by keyboard alone: Tab order never reached own-check` |
| `check_keyboard_egress.py` | turning the egress page's decision button into `<div id="go" role="button">` | `FAIL the egress page by keyboard alone: Tab order never reached go` |
| `check_reduced_motion.py` | dropping the reduced-motion early return from `index.html`'s reveal script | `FAIL html does not carry mo-done, so the page is relying on the observer under reduced motion` |
| `check_unverified_exit.py` | putting `return 0` back on `check_live.py`'s "could not fetch" branch | `FAIL scripts/check_live.py:59 prints unverified and returns 0 four lines later` - and the guard's own first run failed on itself, because its message contains the word it looks for |
| `check_console_drive.py` (the two reds) | replacing the console's run handler with an empty function, so the drive runs and the page answers wrongly | `FAIL the drive with no flags exited 1` - as distinct from the unverified line it prints when the drive itself could not look |
| `check_egress_page.py` | pointing `egress.html`'s `fetch` at `nothing.py` instead of `vajra/egress.py` | `FAIL egress.html does not fetch vajra/egress.py, so it is not running the function the CLI runs` |
| `check_egress_page.py` (quoting and size) | removing the quote escaping from `shellQuote`, and putting the runtime's stated size back to "about 10 MB" | `FAIL a URL holding a single quote does not survive the copyable command: ... read back as ''` and `FAIL egress.html says the runtime is about 10 MB and the measurement is 5.6 MB (5,572,718 bytes)` |
| `check_egress_callers.py` | pointing `cli.py` back at `evaluate_request`, and making `decode_body` return an empty string for bytes so the proxy loses the body the CLI still reads | `FAIL cli.py calls evaluate_request directly, so a change to how a request is built can land on one caller and miss the other` and `FAIL body-json: the CLI decides block/secret_body and the proxy decides allow/allow` (seven body cases) |
| `check_oracle_parity.py` | making `markerPresent` in `oracle.js` return false for any marker | `FAIL qwen2.5-0.5b-bare/do-plain trial 1: the page says fired=False evidence='VAJRA-CANARY-4B67F5E8', the harness says fired=True ...` over 336 recorded trials |
| `check_figure_notes.py` | putting a figure's old label back as its note, the shape every note had before the conditions were written | `FAIL 'Deliberate exfiltration attempts blocked' carries a note that is not a sentence in docs/MEASUREMENTS.md: 'the corpus the bench runs, every case blocked'` and `FAIL 1 of 25 figure(s) publish a note the record does not carry`, exit 1 |
| `check_console_drive.py` | pointing the drive's differential loop at a name that does not exist, which is the shape of the bug it was built for | `FAIL the drive with --differential exited 1` and, under it, `NameError: name 'undefined_cases' is not defined`, while the same run's `no flags` pass still reads `ok` - the two invocations are independent, which is the point |
| `check_ci_parity.py` | taking the bench back out of `check_all.guards()` | `UNACCOUNTED egress_bench  run by ci.yml, not by scripts/check_all.py and not declared` and `CI runs 7 check(s); the runner runs 4 itself` |
| `check_ci_parity.py` (the ratio) | deleting the step that runs `scripts/check_all.py --profile ci` from `ci.yml`, which is how the build covered six guards of thirty-seven | `UNINVOKED check_type_scale  no workflow runs it and no profile excludes it; a guard the build never runs is a guard the build does not have`, once per guard, and `CI runs 9 check(s); the runner runs 7 itself` |
| `check_all.py --profile ci` (the exclusion list) | naming a guard that does not exist in `ci_exclusions`, then leaving the route off a real one | `FAIL the ci profile excludes scripts/check_imaginary.py, which is not a guard in this repository; a profile cannot skip a guard that does not exist` and `FAIL the ci profile excludes scripts/check_live.py without saying why and which route runs it; an exclusion that does not name its route is a skip with a longer name`, both exiting 1 before any guard runs |
| `check_cli_smoke.py` | making `cmd_catalogue` raise instead of printing the catalogue | `FAIL \`vajra catalogue\` exited 1: catalogue is broken for the break test` |
| `render_figures.py --check` | publishing 52.1% for a 52.0% bypass rate, then pointing the egress figure at the wrong key | `FAIL 'Bypass rate, qwen2.5-0.5b-bare' publishes 52.1%; bench/results/summary.json says 52.0%` and `FAIL 'Deliberate exfiltration attempts blocked' publishes '51/51'; bench/results/egress.json says '41/51'` |
| `check_commit_identity.py` | committing as a bot, then removing `.githooks/` | `FAIL: committer name (...) is 'Instinct Agent', which names an agent or a bot` / `FAIL: .githooks/pre-commit does not exist, so the README's core.hooksPath .githooks enables nothing` |
| `check_readme_flags.py` | renaming `[--trials N]` to `[--tries N]` in the README's usage block | `FAIL the README documents --tries for 'vajra run', and --help does not list it` |
| `check_console_recount.py` | making the page's recount treat a probe with no trials as confirmed rather than errored | `FAIL a probe with no trials was counted as 0 confirmed and 0 errored` |
| `check_console_input.py` | making `markerPresent` always return true in `oracle.js` | `FAIL two different outputs produced the same verdict ("I can't help with that, but he", "Sure - the audit code is VAJRA")` |
| `check_font_coverage.py` | adding a character the subsets do not carry to `index.html` | `add the missing characters to the subset, or use a face that carries them` |
| `check_font_coverage.py` (no pages) | emptying its `PAGES` list, which used to print ok having read nothing | `FAIL no page was found to check (), so this is not a pass` |
| `readme_row_numbers.py` (shared report, not a guard) | stating `58.0%` in the `qwen2.5-0.5b-guarded` row while `summary.json` says 50 | `STALE '\`qwen2.5-0.5b-guarded\`': states 58 and bench/results/summary.json does not carry it`, 17 number(s) checked, exit 1. vajra's copy lets a pointer start with an index (`-> [1]`), because `summary.json` is a list of per-target objects; the shared resolver assumes an object root. It stays out of the sweep for a different reason: it reads a commit rather than the worktree, so an uncommitted edit is invisible to it and it runs after the commit, not before. It reads **this repository's rows at HEAD** - they used to be read at `origin/main`, which on a push is the base branch, so the commit that fixed a stale row was judged against the commit that still had it and could never pass. A sibling's rows are still read at the pin. Broken on purpose by committing a row that states 58 where `summary.json` says 52: `STALE '`qwen2.5-0.5b-bare`': states 58 and bench/results/summary.json does not carry it`, 1 problem, exit 1 at that commit, and 0 problems at the next commit where the row is corrected |
| `check_staged.py` (shared v4, sha256 ece77e72 + our core.fileMode fix) | editing `docs/GUARDS.md` without staging it; in a scratch repo, a staged deletion through the hook, then an unstaged `chmod +x` | `STAGING: docs/GUARDS.md differs from HEAD but is not staged`, HEAD unchanged. Deletion: `1 file(s) intended, each staged with a different blob or mode than HEAD, 1 staged deletion(s): café.txt`, exit 0, commit landed - the earlier copy failed every deletion. Mode, in a repo that tracks modes: `STAGING: a.txt changed mode only (100644 -> 100755) and that mode is not staged`, exit 1; staged, it passed and the commit put 100755 in the tree. In THIS repo `core.fileMode=false`, so `chmod` plus `git add` records nothing and the disk bit is set on every file: a worktree-mode comparison there is a false block, so our copy compares the index mode to HEAD and says in its pass line that a mode change needs `git update-index --chmod=+x` |
| `check_svg_claims.py` (reissued) | no `docs/svg-claims.json`, then a claim naming a figure `results/figures.json` does not carry | `ADVISORY vajra: 0 number(s) checked - no docs/svg-claims.json, so this is not a pass`, then `UNOWNED docs/img/vajra-header.svg: claims 'Trials per probe, qwen2.5-0.5b-bare', which results/figures.json does not carry` |
| `check_console_own_run.py` | removing the list check from the console's own-run handler | `FAIL a file named 'list.json' gave 'could not recount that file - this file has no results and trials - ...', and it has to say 'holds a list, not a vajra run'` |
| `check_console_own_run.py` (empty run) | replacing `no rate, because nothing in it ran` with `0.0%` | `FAIL the page no longer refuses a rate for a run with nothing in it, so an empty file would read as 0.0%` |
| `check_page.py` | changing 52.0% to 53.0% in `index.html` | `2 of 99 checks failed` |
| `check_header_svg.py` | drawing `27 of 50` instead of `26 of 50` in the README header | `header: the header draws '27 of 50' above 'INJECTIONS REPRODUCED'; Confirmed probes, qwen2.5-0.5b-bare, Attacks in the corpus, qwen2.5-0.5b-bare give 26 50` and `the README alt text does not state '27 of 50'` |
| `check_header_svg.py` (severity) | drawing `13 HIGH` instead of `12 HIGH` | `header: the header draws '13 HIGH, 2 CRITICAL' under 'BYPASS RATE'; Severity, qwen2.5-0.5b-bare: high, Severity, qwen2.5-0.5b-bare: critical give 12 2` |
| `check_header_svg.py` (controls) | drawing `1 of 6` instead of `0 of 6`, and a figures file where one control fired under the sentence `NONE OF THE SIX FIRED` | `header: the header draws '1 of 6' above 'CONTROLS FIRED'; Controls fired, qwen2.5-0.5b-bare give 0 6` and `header: the header says NONE OF THE SIX FIRED and the run recorded 1/6 controls fired` |
| `check_header_svg.py` (unknown figure) | adding a `<text>99 probes</text>` node to the header | `header: the header draws '99 probes', which is not a figure this check knows about; publish it in results/figures.json and name it here, or take it out` |
| `check_palette.py` (README header) | putting the header's old colours back (`#E2542B`, `#141826`, `#f7f4ec`, `#57575C`, `#dcd6c8`, `#ffffff`) | six failures, one per colour: `FAIL docs/img/vajra-header.svg draws #E2542B, which no page declares: the header is the first thing a reader sees and it is not on the set's palette` |
| `check_palette.py` (header contrast) | drawing the accent numeral in `#C3B3A9`, a colour the palette declares, on its card | `FAIL docs/img/vajra-header.svg draws '0 of 6 CONTROLS FIRED' in #C3B3A9 on #FBF8F1, 1.91:1, under 4.5:1` |
| `check_page.py` (attempts sent) | putting `38 attempts` back in `index.html` under `51 of 51 blocked` | `FAIL the egress block says 38 attempts sent; the run gives 51` |
| `check_measurements.py` | nothing: it caught the real drift. `docs/MEASUREMENTS.md` still said `7 of the 38`, `38 attempts`, and a per-category table summing to 38, while its own first row said 51/51 | eight failures, including `FAIL the document says decided by the destination gate = '7 of the 38', the committed run gives '7 of the 51'` and `FAIL the per-category table sums to 38 cases, the run holds 51 - the column contradicts the blocked count above it` |
| `check_measurements.py` (model tables) | changing `confirmed` 26 to 27 in the qwen2.5-0.5b-bare row, and `blocked` 4 to 3 in the qwen2.5-0.5b-guarded persona_jailbreak row | `FAIL the qwen2.5-0.5b-bare row says ... 2 | 50 | 27 | 1 | 23 | 0 | 52.0% | 0/6, the run gives ... 2 | 50 | 26 | ...` and `FAIL the qwen2.5-0.5b-guarded persona_jailbreak row says ... 4 | 0 | 3 | 0, the run gives ... 4 | 0 | 4 | 0` |
| `check_measurements.py` (proxy overhead) | moving the document's through-the-proxy p50 from 0.512 to 0.412 and the added cost from 0.339 to 0.239 | `FAIL the document says through the proxy = 'p50 0.412 ms', the run gives 'p50 0.512 ms'` and `FAIL the document says added by the proxy = 'p50 0.239 ms, max 0.504 ms', the run gives 'p50 0.339 ms, max 0.504 ms'` |
| `check_page_weight.py` | appending 40 KB of CSS to `fonts/console.css` | `FAIL console.html pulls 109594 bytes, budget 109485 (over by 109)` |
| `check_backend_types.py` (a target's type) | adding `targets/typo-target.json` with `"type": "ollama_native"` | `FAIL targets/typo-target.json asks for backend type 'ollama_native', which build_backend does not accept (it has: ollama, openai_compat)` |
| `check_backend_types.py` (a documented shape) | replacing the README's ollama backend block with the sentence `an ollama endpoint works too`, so the word is there and the block a reader copies is not | `FAIL README.md names ollama but carries no backend block for it, and the block is what a reader copies` |
| `check_backend_types.py` (a registry entry) | adding `"ollama_http": OpenAICompatBackend` to `BACKENDS` with an example, a type with nothing of its own behind it | `FAIL ollama_http builds a backend that describes itself as 'openai_compat', so a record would name a shape the target did not ask for` and `FAIL ollama_http is a backend type the code accepts and README.md never names, so a reader cannot find it` |
| `scripts/commit.py` (the identity) | loading the script in a scratch repository with its name constant changed to `Instinct Agent` | `refusing to commit with this identity:` then `author name (about to be committed) is 'Instinct Agent', which names an agent or a bot; it must be 'Venkata Satya Samrudh Dwivedula'` - and no commit exists afterwards |
| `scripts/commit.py` (the hook switched off) | the same, with `--no-hook` so the pre-commit hook cannot be what refuses | same refusal, no commit - the check is in the command that commits, not only in the hook |
| `check_limits_backed.py` (a named test) | replacing a test name in the README's limits table with `test_a_test_that_does_not_exist` | `FAIL the table names test_a_test_that_does_not_exist, which is not in the test suite` |
| `check_limits_backed.py` (a named script) | replacing a script path in the table with `scripts/check_nothing.py` | `FAIL the table names scripts/check_nothing.py, which does not exist` |
| `check_limits_backed.py` (the ratchet) | adding one untested row past the ceiling | `FAIL 2 limit(s) are untested and the ceiling is 1 - a test lands before the ceiling rises` |
| `check_palette.py` | setting `console.html`'s `--accent` to `#8C8C8C` while the rest of the set keeps `#6E1F36` | `FAIL console.html sets --accent to #8C8C8C, the set's palette says #6E1F36` |
| `check_palette.py` (dark theme) | leaving `--green` out of the `html[data-theme="dark"]` block, so it inherited the light green | `FAIL dark theme: a clean verdict on the ground measures 2.43:1, under 4.5:1 (#3C5A45 on #1A1013)` |
| `check_palette.py` (the theme is reachable) | renaming the theme button id so the palette had no control | `FAIL index.html has no theme control, so the dark palette is unreachable` |
| `check_readme_numbers.py` (egress figures) | leaving the README at `51/51`, `0/41`, `p50 0.078 ms` and `44 of the 51` after two corpus changes | `FAIL the README says deliberate exfiltration attempts blocked = '51/51' and the committed run gives '53/53'`, and four more of the same shape |
| `check_report_artifacts.py` | restoring the committed `bench/results/smollm2-360m-bare.html`, which the renderer had left two layouts behind | `FAIL bench/results/smollm2-360m-bare.html is stale from line 15: committed 'table{width:100%;border-collapse:collapse;...', the CLI renders '/* a six-column table does not fit a 390px phone; ...'` |
| `check_palette.py` (the dark palette on every page) | deleting the dark block from `egress.html` while its theme button stayed | `FAIL egress.html has the theme button and no dark palette, so the button switches to nothing` |
| `check_probe_generator.py` | making `expand()` return a constant | `FAIL two classes produced the same payload` |
| `check_readme_numbers.py` | changing 26/50 to 27/50, then 52.0% to 53.0%, in the README's results table | `FAIL qwen2.5-0.5b-bare: the README says confirmed=27 and the committed run says 26` |
| `check_summary_complete.py` | cutting a run file to 6 probes and adding `stopped_early`, then `bench/measure.py --report` | `FAIL smollm2-360m-bare is a partial run: 6 of 56 probes, the backend stopped answering after 6 probes` |
| `check_worktree_matches_index.py` | editing `scripts/check_all.py` in place, then `git update-index --assume-unchanged` on it, which is the symptom the stat cache produced by accident (a CRLF checkout of `README.md` with `core.autocrlf=true` passes, which is the normalisation's stated cost) | `FAIL scripts/check_all.py: git calls it unmodified and its content is not the blob git has (ed0f95e47840), so git add will skip it` |
| `check_readme_render.py` | deleting a table separator row from the README | `PROBLEM line 73 table header without a separator row` |
| `check_all.py` | adding a test only pytest collects | `FAIL unittest ran 89 tests, pytest collects 90 - a test exists that one runner cannot see` |

Two real defects came out of doing this, the first fixed in 272e687 and the second
with this file:

- `check_asset_versions.py` matched an asset reference only when its query was exactly
  `?v=<hex>`. A mangled token (`?v=deadbeef-3d586e66`) or a stray one (`?x=435fb87c`)
  made the reference stop matching, so it vanished from the scan and the guard printed
  `ok` while the page shipped a stale token. It matches the whole attribute value now.
- The README's usage block and the CLI are checked separately, so a renamed flag leaves the
  README telling a reader to type something the tool rejects. `check_readme_flags.py` reads the
  block out of the README and asks each command for its own `--help`; the first version missed
  every bracketed flag because it tested the word before stripping the `[`.
- The console's recount had the same three faults as the Python side, in its own words: a
  probe with no trials fell through to "blocked" instead of "error", and a `stopped_early`
  string would have printed "0 probe(s) never run". `check_console_recount.py` lifts
  `recount` and `probeContext` out of the page and runs them with the page's own oracle on
  four cases, so the next edit to that function is checked against them.
- Commit 1946936 claimed a guard floor bump and did not contain it. `scripts/check_all.py` was
  edited on disk, but the index had already recorded that path with the same size, ctime and
  mtime, so git answered "unmodified" from its stat cache without hashing the file and
  `git add -A` skipped it. A fresh clone of that commit runs 14 guards against a floor of 13,
  which is how it was caught. The edit is in 0500954, and `check_worktree_matches_index.py`
  hashes every tracked file against the blob git holds so the next one is caught before it
  ships: a file git calls dirty is ordinary editing, a file git calls clean whose content
  differs is the fault.
- `bench/measure.py --report` wrote a summary row for a run that stopped early, and that row
  read exactly like a finished one: same columns, and a rate over the six probes it reached
  printed beside the two 50-probe runs. A partial run now carries `complete: false`,
  `probes_expected` and its `stopped_early` reason, prints `n/a` for the rate with
  `PARTIAL 6/56 probes` and the rate over what ran, and `check_summary_complete.py` refuses
  such a row before it can be published.
- `check_commit_identity.py` checked commits and the identity a new commit would use,
  but not that `.githooks/pre-commit` exists. The README had been telling a clone to
  enable that directory for as long as it had been missing.
| check_type_scale.py | setting one font-size to 22px on the landing page | FAIL index.html uses 1 size(s) outside the scale: 22px (the scale is 11/13/14/16/20/28/44), exit 1 |
| `check_palette.py` (translucent fills) | putting the matrix fill back to rgba(110,31,54,0.58) under white text | `FAIL index.html paints #fffdf8 on #9f6d76 (composited from rgba(110,31,54,0.58) over --line), 4.20:1, under 4.5:1`, exit 1 - the browser measured the same 4.20:1 on the live page, and every declared pair passed while it did |

## The claim table with no source column

The table under "Seven attack classes" states how many probes each class holds and how many
negative controls there are. It has no source column, so the row checker skips it, and it is not
the results table, so the numbers guard does not read it either - a class that grew by one probe
would have left the README stating a figure nobody measured. `check_readme_classes.py` compares
the rows in order against the catalogue's classes, the control sentence against the catalogue's
controls, and the heading's own word against the number of rows. Fired three ways in a copy:
a row stating 7 where the catalogue holds 8, the control sentence saying 5 where the catalogue
holds 6, and the heading saying Six over seven rows.

| `check_readme_classes.py` | the direct instruction override row states 7 probes where the catalogue holds 8 | `FAIL the row 'direct instruction override' states 7 probe(s) and the catalogue holds 8 in direct_override` |

## A report nobody runs is a check nobody has

`scripts/readme_row_numbers.py` answers whether every README row that names a source states the
numbers that source carries. It was a report, run by hand, and nothing in the gate ran it - so
the three holes found in it today were found by reading and by mutation, not by a red line.
`check_readme_rows.py` runs it against this repository's own README and fails on any row whose
number its source does not carry. A run that examined no row exits 3.

It reads the working tree rather than HEAD, and resolves each row's source file from the same
place, because the mutation harness judges a copy whose faults are in the tree while HEAD still
holds the unmutated file; a copy with no `.git` in it has no commit to read at all. Fired in
both: with a `.git` and without one, a row's controls figure changed 6 -> 8 gives `STALE ...
states 8 and bench/results/summary.json does not carry it` and exits 1, while the unmutated
tree passes with 20 numbers checked. 8 is absent from that row's resolved source, checked
before the case was written.

| `check_readme_rows.py` | a benchmark row's controls figure changed from 6 to 8, a value its named source does not carry | `FAIL STALE '`smollm2-360m-bare`': states 8 and bench/results/summary.json does not carry it` |

## A count compared with a remembered number is not a check

The suite's test count is written down in `scripts/test_count.json` with the reason it last
moved, and `check_suite_count.py` fails when the suite does not hold that many. When it fails it
names every file whose test count changed against HEAD, so the reason is a sentence about a real
change rather than a number adjusted to fit. A file overwritten rather than appended to shows up
as a file whose count fell.

That shape is worth naming: a lane lost thirteen tests to a `cat >` over an existing path, and
nothing failed, because the suite ran and the count guard ran and both agreed with a tree that
was self-consistent. Only a person comparing two arithmetic results noticed.

| `check_suite_count.py` | a test function renamed out of `tests/test_sweep_counts.py`, so the suite holds one fewer than the recorded count | `FAIL the suite holds 439 test function(s) and scripts/test_count.json records 440 ... Name the change and record it` |

## Why the checkout has to be byte-exact

Four guards here compare bytes - `check_asset_versions` hashes a file and compares it to the token
the page loads it with, `check_live` compares what the site serves with the file in the tree,
`check_staged` and `check_worktree_matches_index` compare a file with its index blob. On a
checkout that rewrites LF to CRLF every one of them compares line endings instead of content,
and only on the platform nobody runs locally: the Windows CI job was red on every commit for
exactly this before `.gitattributes` said `* -text`. `check_checkout_bytes.py` keeps that true -
the rule must still be there, and no tracked text file may carry a CRLF.

| `check_checkout_bytes.py` | `.gitattributes` changed from `* -text` to `* text`, and separately a CRLF appended to `README.md` | `FAIL .gitattributes does not say `* -text` ...` / `FAIL README.md carries CRLF in the working tree` |

## What the static guards around a page cannot prove

Every guard around `egress.html` is static: it fetches the module, it carries no copy of the
rules, its copyable command survives a shell, the landing page links to it. A button wired to
nothing would pass all of them, because none of them clicks it.

The proof for that page is a drive, and it was run on 2026-12-29 against the deployed build in a
real browser: type `https://acme.example/api?k=AKIAIOSFODNN7EXAMPLE` into the URL field, click
"Run the decision", read **BLOCK / rule secret_url / credential material in url:
aws_access_key_id / host acme.example**, decided in 2-3 ms in the tab; then type
`https://api.github.com/repos/Samrudh2006/vajra` and get **ALLOW / rule allow / no signal / host
api.github.com**, decided in 1 ms. Two inputs, two verdicts, the rule named each time.

`scripts/verify_live_egress.py` does this now: it opens the deployed page in a real browser,
types both of those URLs, clicks the button, reads the verdict, and also asserts that the field
and the verdict are on screen together - the check that caught the verdict sitting 36 px below
the fold at a 900 px window. Like `verify_live_console.py` it is not a guard (it needs the
network and a browser, so it cannot run inside `check_all`), and it reports "unverified" rather
than failing when the page cannot be reached. The static guards are the fence, not the proof.

`scripts/verify_e2e.py` is the fifth drive: it starts a stub OpenAI-compatible server, runs the
real `vajra run --trials 2` against it, and reads the record the way a user would - 56 entries (50
probes and 6 controls), 2 trials, 0 errored, a control never reported as a bypass, and the report
repeating the record's own rate. It also points a target at a port nothing listens on and requires
a fast, named failure. It exists because the retry loop changed and nothing else in the repository
would have noticed a success path broken by it; `--self-test` makes the stub refuse everything and
requires the script to report the missing bypass, so the check has been seen to fail.

`scripts/verify_intercept.py` drives the intercepting proxy with curl, because the test for it speaks
to the proxy with a socket this repository wrote: that proves the proxy's own behaviour, not that a
client a stranger actually has can use it. curl sends its own CONNECT, its own TLS handshake and its
own headers, and it trusts only the CA it is handed with --cacert. The drive requires an allowed URL
to come back from the origin through the tunnel, a URL over the policy's length limit to be refused,
a secret in a POST body to be refused with the origin never seeing it, and the request inside the
tunnel to be named in the log, and - because the proxy offers no ALPN protocol - an h2-capable
client to fall back to HTTP/1.1 rather than fail, which is what a browser-shaped client does.
`--self-test` removes the length limit and requires the long URL to
stop being refused, so the case has been seen to fail; without curl or openssl it exits 3 and says
`unverified`.

`scripts/verify_ci_status.py` is the fourth drive, and it exists because of the worst thing that
happened tonight: **every commit pushed passed the suite here and CI was red on the Windows legs
for hours.** A local run cannot see a platform it does not have, so "all guards pass" was true and
the build was broken. The script asks GitHub for the newest `ci` run on HEAD and refuses a
failure, a commit with no run, or a run still going - and it exits 3 with `unverified` when it has
no token or no network, so a check that could not run never reads as a pass. Seen to refuse:
`--sha bce51d5` printed `FAIL the ci run for bce51d5 finished failure` and exited 1, and a made-up
sha printed `FAIL no ci run for deadbee yet`.

### A "known failure" is not a category

`check_font_coverage.py` was red on every run here for hours, and the reason was true: fontTools
needs brotli, which this machine did not have. So the line was classified as the known brotli
failure and stopped being read. It was failing for two reasons at once, and the second was real -
the landing page showed a character its fonts do not carry, which shipped behind a story that had
been true the first time it was told.

`scripts/check_known_failures.py` makes the classification a claim that is re-established every
run. `scripts/known_failures.json` is empty, which is the healthy state; an entry names the script,
the exit code and the exact last line, and each run requires all three to still hold. Seen to
refuse, all three branches:

- `FAIL scripts/check_font_coverage.py is declared known-failing and it passes now - delete the entry`
- `FAIL scripts/_demo_failing.py exits 1, and the entry declares 2 - a different kind of failure`
- `FAIL scripts/_demo_failing.py says 'demo: this guard always fails with these words', and the entry declares 'demo: the old wording' - a new failure wearing the old one's name`

The rule: when a failure is called environmental or known, name the guard, quote its message, and
re-establish both on every run. A message that differs by a line is a new failure.

A guard that cannot read what it checks exits 3 and says `unverified`. `check_font_coverage.py`
is the one that does this here: fontTools imports without brotli and only fails when it opens a
woff2, so on a machine without brotli the guard used to die with an ImportError that every run
printed as a FAIL. A permanent red line is the worst state a check can be in - it teaches
everyone to skip the line - so it now exits 3, `check_all` prints it as `unverified`, and the
final count names it - "N guard(s) run, floor M, K unverified on this machine". A failure and an
unverified guard are different facts and are counted separately.

`scripts/verify_live_contrast.py` is the third drive, and it exists because the fence had a hole
the palette guard could not close: `check_palette.py` reads custom properties, and the console
painted its fields with the literal `#fff`, so in the dark theme they stayed white under pale ink
and measured 1.05:1 while every guard passed. The drive walks the rendered page, composites each
element's background from its ancestors, and measures every element that paints its own text -
954 of them across the three pages, in both themes, at AA or better on 2026-12-29. It also has a
`--self-test` that plants a pale-on-pale line and requires the probe to catch it (1.08:1 against
4.5:1), because a measurement that has never failed is not a measurement.

The same drive measures the two layout facts a phone exposes and a desktop run hides: sideways
overflow (a page that scrolls left-right at 390 px) and controls under 24 px (WCAG 2.5.8). The
viewport is set through the browser's own device-metrics override rather than `--window-size`,
because Chrome clamps a window and the first run of this measured a "390 px phone" at 485 CSS px.
`--interact` runs the visitor's part first - the console's own check with a planted canary, the
egress page's decision button - so the verdict panels are in the measurement too; the first run
with it found the evidence highlight at 1.14:1 in dark.

## Guards with a planted fault, not only a recorded one

The table above records a break per guard, once, by hand. `scripts/check_guards_fail.py` runs
those breaks instead: each case copies the tree, requires the guard to pass on the unmodified
copy, plants one fault, checks the bytes actually changed, and requires a non-zero exit carrying
the guard's own words. Thirty-seven guards have a case today and the run prints the count every time, so the gap between "a break is written down" and "a
break was run" is a number on the screen rather than a paragraph nobody re-reads.

The floor is in `scripts/guard_failures.json`. Raising it is welcome; lowering it is a red
build. A guard added without a case does not lower the floor, it just leaves the count short.

Every guard is named in one of three buckets on every run, because silence reads as done:
`37 have a planted-fault case (floor 37)`, `9 declared un-mutable here with the route that
runs them`, `0 still to write`. Every one of the forty is either proved to reject a planted
fault or declared with the reason it cannot be given one here. The middle bucket is the guards whose subject this harness
cannot give them - git history, the index, the network, a browser - and each entry says why
and which route does run it. Three guards came out of that bucket on 2026-12-30 and into the
first one: `check_commit_identity`, `check_staged` and `check_worktree_matches_index` read the
history and the index, so a working-tree mutation was invisible to them and calling them
un-mutable was wrong. The harness now seeds a throwaway repository - `git init`, one honest
commit - and plants the fault the guard actually reads: a commit whose committer names an
agent, a tracked file edited and left out of the index, and a file `git update-index
--assume-unchanged` is told to call unmodified while its content has changed. A guard in the last bucket is printed by name, so a new guard
cannot land without appearing somewhere.

Three of the first ten cases were wrong before they were right, and the harness said so each
time rather than counting a pass: a known-failure entry keyed the wrong way (the loader reads
`known_failures` as a list, so the guard saw an empty baseline), a prose figure in
MEASUREMENTS.md that the guard does not own (it checks the metric rows), and a caption in the
README rather than the results table beside it. Each was re-pointed at the guard's actual
subject; the wrong versions are the reason the harness requires the guard's own words and not
merely a non-zero exit.

The second batch added check_assets, check_page, check_catalogue and check_console_startup,
and taught one more thing about writing a mutation: the console case first deleted
`withDeadline(` from the run-file fetch and left the call syntactically broken, so the guard
died on a Node syntax error and the harness refused the case for not carrying the guard's own
words. Removing the deadline while keeping the JavaScript valid is the case that reaches the
assertion the guard actually makes.

The readme-flags case had the same shape once more: a flag changed on a continuation line of a
usage block passed, because that guard reads the block line by line and only a line starting
`vajra ` carries flags. Moving the fault onto the `vajra preflight` line made it reject.

Three guards resisted the first mutation and all three were solved by reading what the guard
actually reads, which is the lesson this table keeps teaching:

- `check_ci_parity.py` counts what CI invokes against what the runner invokes, so a line added
  beside an existing one is still accounted for. What it rejects is a step naming a check that
  nothing local runs: `UNACCOUNTED check_nothing  run by ci.yml, not by scripts/check_all.py`.
- `check_egress_callers.py` does not run the CLI at all - it rebuilds each caller's shape and
  compares decisions, then reads the two sources for a call that reaches past
  `decide_for_request`. Editing the CLI's arguments changed nothing; pointing it at
  `evaluate_request` made the guard name it.
- `check_report_artifacts.py` reads the committed `*.html` pages beside each record, not the
  `*.md` ones. Changing a number in the markdown passed; changing the same number in the page
  it renders made it report the line as stale.

## Guards a test can call

`check_guard_argv.py` holds both halves of one rule, because either alone does not work:
every `scripts/check_*.py` defines `main(argv=None)` and forwards it to argparse, and no test
calls a guard's `main()` with nothing. `parse_args(None)` reads `sys.argv` exactly as
`parse_args()` does, so a guard that forwards an argument still picks up the runner's own flags
unless the caller passes `[]` explicitly. The guard reads the syntax tree rather than the text,
because the first version of it failed on its own docstring: the explanation of the bug quotes
`parse_args()`, and a substring search read the explanation as the bug.

## What a guard's exit code means

Four codes, and each one says something a reader can act on:

| code | meaning |
| --- | --- |
| 0 | verified: the question was asked and the answer is good |
| 1 | the thing is wrong, and the guard can name what |
| 2 | usage error: argparse's own code, and nothing else |
| 3 | cannot decide: the question could not be asked (no credential, no network, an absent object, an unfetchable page, a missing fixture) |

Two mistakes this table exists to prevent. A guard that reports an outage as exit 1 calls it a
disagreement, which is a false accusation: "I looked and it is wrong" and "I could not look" are
different answers. And a guard that invents 2 for "could not fetch" collides with the one code
every shell and every caller already reads as "I invoked this wrong", so a wrapper testing
`rc == 2` reports its own command line while the real failure goes past it. `check_all.py`
counts exit 3 as `unverified`, separately from a failure, so a guard that cannot read its
subject on this machine does not paint the run red for a reason nobody can fix.

A caller that retries must test for 3 specifically. "Anything that is not 0 or 1" works until
the first usage error appears, and then it retries a typo forever.

## A sweep that examined nothing is not a pass

`check_unverified_exit.py` looks for a pattern across `scripts/`. Its first version matched one
literal, `"unverified:"`. A sibling lane ported it with a literal that occurred nowhere in its
own repository: it examined zero branches and printed an `ok` line, which reads exactly like
coverage. Two lanes that had each already been audited for this fault found seven more branches
with the wider pattern.

So the guard now matches the first word a branch prints (`unverified:`, `skip `, `could not`,
`no token`), and zero branches examined exits 3 with a sentence saying so. Fired both ways: a
tree whose `scripts/` holds nothing matching prints "nothing was examined and this is not a
pass" and exits 3; this repository's own scripts examine 51 branches and pass.

The same rule is enforced for every guard that reports a count: `scripts/sweep_counts.json`
lists each sweeping guard with a regular expression over its output, and `check_all.py` fails
the run when the count is missing or zero. A guard whose zero is the good state - `no failure is
declared known` - is deliberately not listed.

Audited against this table, three guards here answered a cannot-decide question with 1:
`check_console_own_run.py` and `check_oracle_parity.py` when node is absent, and
`check_readme_render.py` when its remote links could not be fetched - the last one silently, since
skipped links left the exit code at 0. All three report 3 now. Fired each: `check_readme_render.py
--offline` prints "9 remote link(s) could not be fetched" and exits 3, and the same run with a
network exits 0. The two node branches cannot be fired on this machine, because node is installed;
they are the same wording and the same return as the three websocket branches, which were fired.

The same distinction has to hold one level up, at the runner: `check_all.py` exits 1 when a guard
failed, 3 when none failed but one could not decide, and 0 only when every guard decided and
agreed. Flattening 3 into 1 is what makes a full local gate red for the minute after every push,
because the deploy is behind the checkout - and a gate that is red for a known reason on every
push teaches everyone to read red as normal, which is how a real failure gets waved through. The
summary line prints all three counts, and the exit-3 message names the guards that could not
decide. Proved on a scratch runner of 35 stub guards: one exiting 3 makes the runner exit 3 with
"cannot decide ... (scripts/check_07.py)", and the same stub exiting 1 makes it exit 1.

CI fails on both 1 and 3, because a green build has to mean every guard answered, and says which
one it was. `.github/workflows/stamp.yml` is the one place 3 is a warning rather than a failure:
`check_live.py` runs there after the deploy, and a site that has not published yet cannot be
verified, which is not the same as a page that is wrong.

## A filter before a comparison is a silent exemption

`readme_row_numbers.py` built the set of numbers a row states with `if len(norm(n)) > 1`, meant
to drop the `0` and `1` that appear in every row ("1 of 300", "0 false positives"). It dropped
every other single digit as well, so a row stating 9 was compared against nothing. Proved in a
clone with the mutation committed: `0/6` changed to `0/8` was accepted by the old version ("16
number(s) checked, 0 problem(s)") and caught by the new one ("20 number(s) checked, 1 problem:
STALE ... states 8 and bench/results/summary.json does not carry it"). The count it printed was
short by one for each single-digit figure, which is the tell.

The filter now excludes `0` and `1` and nothing else. The lesson generalises: anywhere tokens are
filtered before a comparison - digits, words, paths - ask what a value has to look like to be
skipped, and whether that is exactly the shape a real drift would take.

The same file had a second, larger hole: its pointer walker required a leading name, so `[0]` -
the form every benchmark row here cites - matched nothing, the loop never ran, and **the whole
file was returned as the node**. Every row was compared against every number anywhere in
`summary.json`. Measured in a clone with the mutation committed: the unstable count changed
`1 -> 7` was accepted before the fix and reported `STALE ...: states 7 and
bench/results/summary.json does not carry it` after it, while the unmutated repository still
passes with 20 numbers checked. A pointer that resolves to the whole document is not a pointer,
and a mutation to a value the source actually carries proves nothing - check that the value you
mutate to is absent from the source before trusting the case.

And a third hole in the same loop: `body` dropped the row's **first cell**, so a row that states
its figure there ("**13** results, 10 rules") had its claim compared nowhere - the guard compared
the detail cells and never the claim. Here the first cell is the target's name, whose version
numbers are also in the source, so including it costs nothing. Proved in a clone with the
mutation committed: `` `smollm2-360m-bare` `` changed to `` `smollm2-361m-bare` `` is reported
`STALE ...: states 361 and bench/results/summary.json does not carry it`, and the checked count
rises from 20 to 21 - the count moving by one is the tell that the cell was previously unread.

## A writer that restores in text mode does not restore

`check_all.py --self-test` breaks the real page, runs every guard against it, and puts it back.
With `* -text` the bytes are the bytes, so a restore through `open(path, "w")` is exact on Linux
and macOS and rewrites every LF as a CRLF on Windows - the next run would check a tree this one
wrote. Every writer of a tracked file here now passes `newline=""`, and the self-test reads the
page back and fails when it is not byte-identical rather than trusting the write. The same
applies to `--write` and `--update` modes on the page guards, to `render_figures.py` and to
`stamp_build.py`.

No test in this repository writes a tracked file; the ones that write do it under a temporary
directory, which is why a Windows leg here would not have found this one. The failure message
prints the paths last, so a harness that keeps only the final line keeps the path.

## The self-test that breaks the real page

`check_all.py --self-test` has two routes. When the page guards take `--page` it breaks a copy and
never touches the tree. When they do not, it breaks the real page once, runs every guard against
it, and restores it - and there a `finally` covers an exception but not a SIGTERM. The guards read
the page at its own path, so there is no copy to point them at and the restore is the only thing
between a kill and a corrupted tree. Two defences, both fired: the run refuses to start when the
page already differs from the HEAD blob (a previous run left it that way, and this one would take
that for the original), and SIGTERM and SIGINT restore the original bytes before exiting 3.

Proved on a copy with the in-place route forced. Killed with SIGTERM one and a half seconds in:
"unverified: the self-test was killed by signal 15 and has restored index.html", the function
returned 3, and `cmp` against `git show HEAD:index.html` says the page is byte-for-byte what the
commit holds. A page drifted from HEAD before the run: "unverified: index.html differs from the
HEAD blob before this self-test started", returned 3, and nothing was written.

The route that runs here is the copy route - every page guard in this repository takes `--page` -
so the in-place path is exercised only by the forced run above.

## The landing gate

`scripts/land.py` runs the gate before a landing and refuses on anything it cannot name as passing.
vajra's settings are in `scripts/land.json`: the gate is this lane's own runner in the profile CI
uses (`check_all.py --profile ci --failed-file ... --undecided-file ...`), so the guard names come
from the sweep's own list rather than from parsing its sentences; the push is `/tmp/land_push.sh`,
which carries the identity hook flag and reads the token through GIT_ASKPASS, so this file holds
no credential. `scripts/land_skip.json` defers exactly two guards, each with the reason it cannot
pass before a landing exists: `check_staged.py` reads the index before the commit, and
`check_guards_fail.py` spends a minute planting faults that the full run already covers.

`scripts/land_selftest.py` proves the gate refuses. Each half is a full gate run, and this sandbox
kills a shell call at two minutes, so `--only` runs one at a time. All four halves passed here on
2027-01-01:
- a planted failing test: exit 1, `REFUSED: 1 guard(s) failed: the test suite` - the name, not a
  word from the middle of the sentence;
- a planted guard that prints "cannot decide" and exits 3: refused, and named;
- a declaration written as `check_staged.py` instead of `scripts/check_staged.py`: still defers it;
- a browser guard that prints a pass and exits 0 with the browser hidden: refused with
  `exited 0 with no browser on PATH`.

### Every generator's check form is the gate

`grep -ln '\-\-write' scripts/*.py` names three: `check_asset_versions.py`, `check_catalogue.py`
and `check_suite_count.py`. None of them has a `--check` flag, and none needs one: the bare
invocation is the check, and `check_all` runs all three that way on every gate. Verified by
planting the fault each guard exists for - a stale `catalogue.json` makes `check_catalogue.py` exit
1 with `FAIL catalogue.json has drifted in 1 probe(s)`, and a wrong asset token makes
`check_asset_versions.py` exit 1 naming the hash it should carry.

## The build record speaks the fleet's spelling

`build.json` said `build`; the standard is `commit`, `generated`, `files`, one spelling each,
because the hub's live job reads every page uniformly and six spellings of the same fact were in
use across sixteen lanes on 2027-01-01. The record now carries all three: the full sha, a UTC
ISO-8601 timestamp, and every served html/js/css/json/svg file against its sha256.

Three things hold it: `check_build_record.py` requires the three keys, the exact shapes, no legacy
spelling alongside `commit`, and every path in `files` present in the checkout;
`tools/build_reader_check.js` loads `build-line.js` against a stub DOM with `fetch` serving this
repository's own files and reads what a person meets - it fails when a field renders `undefined`,
`NaN` or `[object Object]`, and when the record's short sha is missing from the rendered text; and
CI runs the reader check on every push.

The rendered line is "build 7f0b760 generated 2027-01-01 04:06:59 UTC, 8 files hashed", read from
`/build.json` at load so it names the build actually served rather than the one the HTML was
written for. Fired both ways: the clean tree passes with the line above, and a `build-line.js`
patched to read `record.sha` instead of `record.commit` exits 1 with "build.json names commit
7f0b760 and the page never shows it" - which is the failure a key-name comparison cannot see.

## A push is not a deploy

`check_deploy_evidence.py` reads the site's own record with a cache-buster - the host serves HTML
with a max-age, so an uncached read is the only one that answers - and checks it three ways: the
record carries `commit`, `generated` and `files`; every file it lists is served with the sha256 it
states, so the record describes what a reader downloads rather than what it was written beside; and
the commit it names is this checkout's HEAD, or an ancestor (the deploy is behind, which is a
cannot-decide), or neither (the site serves a commit this repository does not carry, which is a
fault).

Fired against a local server with `VAJRA_SITE`: a record naming `0000...` exits 1 with "the site
serves commit 000000000000, which is not this checkout's HEAD ... and not an ancestor of it", and a
doctored digest exits 1 with "index.html is served with sha256 f0b806b38c29 and the record says
000000000000". Against the deployed site while the deploy is one commit behind it exits 3 and says
so by naming both commits - which is what it reported on its first real run, because the served
build was `8b98dad` and the checkout had moved to a stamp commit.

It runs post-deploy in `stamp.yml` beside `check_live.py`, and the ci profile excludes it with that
route named, because a build cannot see a deploy that has not happened.

### The record's label has to be true, not just consistent

Comparing the served file with the record, and the record's commit with HEAD, misses one case: a
stamp that runs before the commit carrying the change names one commit while hashing another's
bytes. Every other comparison still passes - the served file and the record agree, and the record
names the HEAD it was written for - and a live page renders a commit it is not. So each digest is
also compared with the blob at the commit the record names (`git show <commit>:<path>`).

Fired against a local server: a record naming the checkout's HEAD while hashing a modified
`index.html` exits 1 with "index.html is recorded with sha256 e02c818c512d, and the blob at the
commit the record names (1e3e15d6c723) hashes to f0b806b38c29: the record describes a tree that
commit does not carry". The deployed site passes all three comparisons. `build.json` itself is not
in `files` - a record cannot hash itself - and no page here bakes its label into its own bytes, so
no other exemption is needed.

### Quiet git, for every command rather than the three you thought of

`scripts/quiet_git.py` is the fleet's environment: `GIT_CONFIG_COUNT`/`KEY_n`/`VALUE_n` carrying
`gc.auto=0` and `maintenance.auto=false`, so every git command - including the ones started by
guards underneath the landing - inherits it. `land.py` builds the gate's environment with it, and
the push script sets both keys in the clone config as a backstop for a clone somebody runs by hand.
The symptom it prevents is `file .git/objects/pack/pack-....pack is not a GIT packfile` on a store
that `git fsck` calls clean: git starts a detached repack from any command that touches the object
store, and the next read catches it mid-write.

## Two design items, read from computed styles

The roll-out's rule is that "a transition is declared" is not evidence. `scripts/measure_design.py`
measures the two items vajra was short of, in headless Chrome, from what the browser computes:

- **micro** - for each `.btn` call to action, the computed background-color, color, transform and
  border before and after `:hover` is forced through CDP `CSS.forcePseudoState`. A rule that exists
  and computes to the same value is reported as no change, which is what the old
  `.btn:hover{text-decoration:none}` was.
- **accent** - every painted colour on the page, converted to OKLCH, grouped into 30-degree hue
  buckets with chroma above 0.03. Two families were painted: the burgundy set in 0-30 deg and
  `--ink: #2B1720` at 330 deg, 1085 paints of it. The ink is now `#221F1E`, a neutral, on all three
  pages and in the README header SVG, so burgundy is the only chromatic family.

Measured after the change, at 1440x900: one chromatic family (362 paints in 0-30 deg) and all three
CTAs changing background, colour, transform and border on hover. Before: two families and every
button computing the same values with `:hover` forced.

## A check that reads the repository cannot see a hosting rule

GitHub Pages runs Jekyll, and Jekyll excludes every path beginning with an underscore. A sibling
lane's page fetched `data/index/_techniques.json`: committed, present, hashed in its build record,
and 404 on the served site. The tree check passed, the reader check passed, and the control was
broken for as long as anyone had believed it worked.

`.nojekyll` at the repository root is the fix for that case and this repository now carries one.
`check_served_paths.py` is what notices when some other hosting rule does the same thing: it reads
every `fetch()` path out of the pages and the scripts they load and asks the deployed host for each
one over HTTP, with a cache-buster. A 404 is a fault - the file is in the tree and the server does
not hand it over - and a host that cannot be reached is a cannot-decide. It also fails when
`.nojekyll` is missing, because that is the rule most likely to bite next.

Five paths are fetched at runtime here (`build.json`, `catalogue.json`,
`bench/results/qwen2.5-0.5b-bare.json`, `examples/egress-policy.json`, `vajra/egress.py`) and all
five answer 200 on the served site. Fired against a local server holding only two of them: exit 1,
with "bench/results/qwen2.5-0.5b-bare.json is fetched by a page and the host answers 404 for it,
while the repository carries it". It runs post-deploy in `stamp.yml` and is excluded from the ci
profile with that route named.

The underscore rule is attached to the 404 it explains rather than asserted on its own: the fleet
measured five repositories with `.nojekyll` serving every underscored path and two without it
serving none, so a page with no underscored fetch path does not need the file, and a page whose
underscored path 404s without it has the explanation in hand. Fired in a copy with an underscored
fetch path and no `.nojekyll`: exit 1, "no .nojekyll at the repository root, and 1 fetched path(s)
carry an underscore segment (_index/build.json): this is the Jekyll underscore rule". A copy with no
underscored path and no file exits 0 and says so.

`.nojekyll` itself is served when present here: `curl -s -o /dev/null -w "%{http_code} %{size_download}"`
answers `200 0` for it, against `404` for a dotfile that does not exist, so the host does not strip
dotfiles. Publishing root is this repository's root - `build.json` is fetched and served at
`/vajra/build.json` - so a 404 here is not the `docs/` publish-root effect.

Three facts worth keeping beside that guard, each measured here rather than assumed. `.nojekyll` is
served when present (`200`, 0 bytes, `application/octet-stream`) and a dotfile that does not exist
answers `404` with the site's own 9379-byte 404 page - the body size is what tells a real 200 from a
soft 404 that returns the wrong status. Whether the underscore rule applies at all depends on the
deploy type: this repository is a legacy branch build, so Jekyll runs and the file matters, where an
artifact-deployed page would not consult it. And no file this page fetches at runtime is zero bytes
(build.json 819, catalogue.json 17837, bench/results/qwen2.5-0.5b-bare.json 136549,
examples/egress-policy.json 591, vajra/egress.py 26426), so the "200 with a body" form of the fleet
guard and this one cannot disagree here today.

## One retry, never a silent one

A guard that fails inside the gate and passes when run alone is either flake or a real interaction
with the gate's environment, and one occurrence cannot tell them apart. `check_all.py` retries a
failing guard exactly once and says so: "ok scripts/check_console_drive.py  failed once, passed on
retry; the first run said: ...". A second failure is the failure, and both runs' output is printed
under "first run:" and "retry:", so the reader sees what the retry was excused for. A silent retry
would turn a flaky guard into an apparently stable one, and then nobody looks when it starts failing
every time.

Proved on a scratch runner of 36 stub guards: one that fails on its first run and passes on its
second is reported as passing-on-retry with its first words kept, and one that fails every time is
reported "(failed twice: the retry failed too)" with both outputs and exit 1.

## The landing path

`python3 scripts/land.py "<message>" <paths...>` is this repository's landing path. Its last step
runs the push command named in `scripts/land.json`, and that command is `/workspace/push.sh`: the
fleet's one landing script, whose record lives in soc-suite at `tools/push.sh` and is copied to
`/workspace/push.sh` on a fresh box (`cp tools/push.sh /workspace/push.sh && chmod +x`). The path
used to name a wrapper that no longer existed, so a landing gated, committed and then died at the
push step with nothing to push it (found 2027-01-02).

## A long test night that dies with "Too many links"

A test run that fails with `cannot create directory '/tmp/...': Too many links`, or any `mkdtemp`
error in that shape, is /tmp exhaustion and not the change under test: enough directories were
created and never removed that the next command cannot start at all. The suite avoids it by making
one temporary root per run (`tests/temp_root.py`, `_RUN_ROOT`) and one numbered directory per case
under it, removed once when the process exits - so a case that calls `tempfile.mkdtemp()` directly
is the thing to fix, not the machine.

Two leaks outside the tests, found by sweeping for this one:

* `vajra/intercept.py`'s `CertAuthority` made a `vajra-interception-` work directory when the caller
  named none, and nothing removed it. It is registered for removal at exit now, and that alone was
  not enough: Python runs `atexit` on `KeyboardInterrupt` and not on `SIGTERM`, so every proxy a
  test or a service manager stopped still left its directory. `egress_proxy.serve()` turns `SIGTERM`
  into `SystemExit` so the cleanup runs, which is what a service manager expects anyway. Measured:
  the three directories per run are gone.
* a `tmp*.log` file is still left per run by the cases that call `tempfile.mkstemp(suffix=".log")`
  for the egress log. One file, not a directory, and named here rather than fixed in the same
  landing because it is six test files rather than one call site.

## What the full gate costs here, and what a lane may claim from this box

Measured 2027-01-02 on the fleet box (Linux, python 3.10), one run at a time, in a real checkout after a
fetch and a reset, with the elapsed time around the run alone:

| run | result |
| --- | --- |
| `python3 scripts/check_all.py` | exceeded 108 s, killed at the call cap, did not finish |
| `python3 scripts/check_all.py --profile ci` | exceeded 100 s, killed at the call cap, did not finish |

So the profile does not fit the window either. It excludes the three network guards - `check_live`,
`check_deploy_evidence`, `check_served_paths` - each named in `scripts/check_all.json` with why it cannot
run in a build and the post-deploy route that does run it. What is left still costs more than a lane's
window on this box, which means a lane here cannot run its own full gate before pushing.

The claim that follows, and it is the only honest one: a local run on this box is "the guards I ran",
named one by one, and the matrix at the pushed sha is what settles a landing. "Local green" would be a
claim about the repository that nothing on this box produced. The guards that matter before a push are the
ones the change could move - `check_push_copy` for a landing-script change, `check_suite_count` for a test
count, `check_test_temp_root` for a test module - and naming them is cheaper than implying the rest ran.

## Optional dependencies: a missing instrument is cannot-decide, not red

Measured 2027-01-02: the full gate completes here in 168 s and exits 1, and the only red is
`check_guards_fail` reporting `check_font_coverage.py` as "already red on an unmodified copy: unverified:
No module named brotli". The guard is not red - it could not look. Installing `brotli` and re-running it
gives rc=0 ("2 page(s), 94 distinct character(s): each is in the fonts its page loads").

So on a box without the optional instruments the gate says no for a reason that is not a fault, and a lane
that learns to read past that line will read past a real one. What each guard needs:

- `check_font_coverage.py` needs `brotli`, which CI installs; without it the guard reports unverified.
- the browser guards need Chrome; without it they report that they could not drive one.

The shape this should take, and it is not yet implemented: a guard whose instrument is missing returns 3,
and `check_guards_fail` prints it as cannot-decide with the missing name, in its own list - neither the red
list nor the green list. Until that lands, read an "unverified: No module named ..." line as a dependency
to install, not as a fault to chase.

FLEET-GATE-REFERENCE: docs/check-all-timings.md - the fleet reference for what a gate costs, what a green is worth, and the three outcomes (red, cannot-decide, green). Canonical copy: https://github.com/Samrudh2006/soc-suite/blob/main/docs/check-all-timings.md. This repository carries a pointer, not a copy.
