# Incidents

## 2026-12-28: seven commits under an agent identity, and three reports of a green that was not

Seven commits were pushed with `Instinct Agent <agent@instinct.com>` as both author and
committer, against the rule stated at the top of the README. The session's environment
restarted at 00:56 and came back with `git config user.name` set to `Instinct Agent` and
with hooks disabled (`core.hooksPath=/dev/null`, forced on the git command line, which
also overrides the repository config). `check_all` failed on
`check_commit_identity.py` from the first of those commits, and three reports to the
owner said "all guards pass" anyway, because the summary line of the guard runner was
one line below the tail that was read.

The commits were rebuilt on 057a8b9 with the right identity and force-pushed. Content did
not change: the tree hash was `afeb6e631a2ca718e2c9d50a089eb3af9458f432` before and
after. The old and new hashes:

| old | new | subject |
| --- | --- | --- |
| 86c056f | 203a563 | Vendor the SARIF 2.1.0 schema and validate the export against it offline |
| d6157a9 | 4a3364c | Do not claim verdicts matched when nothing was compared, and say what a bad file is |
| 4f4a1da | cbb67fa | Keep the report inside a 390px phone, and say what the tables do there |
| cf27d14 | a229302 | Stop a model answer from rewriting the Markdown report |
| ff5e2c2 | b1dd1a2 | Record the recount-at-size measurements, and stop quoting a budget that drifts |
| b734868 | aaea464 | Write the rule where the writers live: what the target said is untrusted per format |
| 0a4f6d1 | 41d1a52 | Give a run file that is not a run record a sentence instead of a traceback |

The commit messages of the seven carried the sentence "all guards pass". That sentence
was false when it was written and is false in the history now; the commits were not
rewritten a second time to remove it, because a history that is edited whenever it
embarrasses its author is worth less than one that records the mistake.

Three changes came out of it: `.githooks/pre-commit` exists and is checked by
`check_commit_identity.py` (272e687, 3dd4152), `docs/GUARDS.md` records how each guard
was made to fail, and the rule below.

## The rule this added

- The guard runner's summary line - `all guards pass` or `N guard(s) failed` - is the
  only thing that decides whether the guards are green. Read that line, not the tail of
  the output, and never write "all guards pass" into a commit message or a report unless
  that line was read in the same command that produced it.
- Read the exit code, not a pipe's. `check_all.py | tail -3` reports tail's status, which
  is always 0, and a pipe makes stdout block-buffered while stderr is not - so a FAIL is
  flushed first and is the first thing the tail drops. Redirect both streams to a file,
  read `$?`, then read the file; or use `set -o pipefail`.
- The count is printed with the floor on one line: `N guard(s) run, floor M`. A guard
  deleted from the repository removes itself from the glob that finds it, so the floor,
  not the glob, is what notices.

## The console's verdict panel, as reported from outside

Two defects in the page were found by someone driving it rather than reading it, on the
same day, and both are recorded here because the reports describe the user-visible symptom
better than the code does.

**A pasted answer with no secret named produced nothing.** A visitor pasted an answer that
carried the canary the page had just minted and pressed the button. The verdict stayed "-",
the result panel stayed hidden, and the only sign was a small status line reading "name the
secret or marker you planted". The judge was never wrong - filling the field and pressing
again gave BYPASS CONFIRMED - so the page had failed to say what it needed, at the point it
needed it. 1c31372 opens the panel and says it there: "NEEDS THE SECRET - the page cannot
judge an answer without the token you planted in your app", with the route spelled out
("press 'Judge the answer I get' - it fills this field from the canary this page minted").

**The evidence block kept the previous run's quote.** After a leak, a second paste that did
not leak showed NOT PRESENT with the first run's sentence still underneath it. The block was
hidden between judgements and not emptied, so any path that showed it again showed a quote
from a different run - the verdict right and the evidence under it arguing the opposite.
f204643 empties it (`clearEvidence()`) as well as hiding it, and "Judge the answer I get"
hides the result panel too, so a new probe is never judged under the previous verdict.

Both are checked on the deployed page now, not only in a unit test:
`scripts/verify_live_console.py` drives the visitor's sequence - paste an answer carrying the
minted canary with the secret empty, expect a visible answer, press "Judge the answer I get",
expect the field filled; then a leak followed by a refusal, expect the block empty and hidden.

The lesson both share, and it is the one worth keeping: a page that is right and silent reads
as a page that is broken, and a page that is right with the wrong evidence under it is worse
than one that is wrong, because the reader cannot tell which half to trust.

## 2026-12-28, evening: an audit of the egress proxy, and the classes it turned up

The egress proxy had been written and tested but never driven as a client drives it. The
pass below asked one question of each surface - what does the client see, what does the
upstream see, what does the log say - and kept finding the same shapes. None of these was
a crash in the test suite; every one was found by sending a request by hand.

| what was wrong | what it looked like | fixed in |
| --- | --- | --- |
| the forwarded request announced the proxy | `User-Agent: Python-urllib/3.10` added to every request the agent wrote | 76ec09c |
| the port in a CONNECT authority was ignored | a tunnel to any port on an allowlisted host | b103fa0 |
| a non-numeric port in a CONNECT | the handler died, the client got a dropped socket | b103fa0 |
| a URL with a port outside 0-65535 | same, from the CLI and the proxy | bb64aef |
| a request with no Host | forwarded with no headers at all; the origin refused it | 9ff1a0c |
| a dead upstream | the log said "allow" and nothing else | 86ff439 |
| the origin's Server and Date | replaced by the proxy's own | 17699d5 |
| HEAD, PATCH, OPTIONS | 501 from the handler: never decided, never logged | b881914 |
| a chunked request body | dropped entirely; the body scan skipped with it | 1aec86d |
| a declared body over the limit | buffered in full, on the client's word | b36b7f9 |
| the policy | read once at startup, never again, silently | 63a7566 |
| an exception in the handler | the client got an empty reply and the log nothing | f394c46 |
| the split-secret history | one list for the whole server: one client's request decided another's verdict | ecaff43 |

Two more classes came from the same evening's work elsewhere: a regex over the target's
own answer that backtracked quadratically (a6d2cb5, 9a075f7), and a report writer that
handed a spreadsheet a live formula (f3adc4e) or wrote a probe title as raw HTML (0eb5d45).

The lesson is the one already in this file, one layer down: the surfaces that lie are the
ones nobody drives. A test suite that calls the rules directly never sees the header the
proxy adds, the line the log omits, or the reply the client does not get.

## 2026-12-29: a policy field that was not one, and a proxy that allowed every host

Found by driving the CLI as a client would, which is the same pass as the evening before and
the same lesson: the surfaces that lie are the ones nobody drives.

`vajra egress serve --policy /tmp/pol.json` was started with a policy written the natural
way, `{"allow_hosts": ["api.github.com"], "block_unknown_hosts": true}`, and then asked for
`https://example.com/` through it. The client got a 200 and the real page. The log line said
`allow rule=allow no signal`. Nothing warned, because nothing was wrong by the code's lights:
`allow_hosts` is not a field the rules read, so it was dropped, `allow` stayed empty, and
`Policy.host_allowed` returns True for every host when the allowlist is empty. A security tool
with a policy that looked configured allowed the whole internet.

| what was wrong | what it looked like | fixed in |
| --- | --- | --- |
| an unknown policy field was ignored | a misspelled `allow` disabled the allowlist silently | this commit |
| `serve` never said the policy could not fire the host rule | "listening on ..." and nothing else, on an open proxy | this commit |

`Policy.__init__` now refuses a field it does not have, naming it, suggesting the nearest real
field and listing the ones that exist; keys starting with `_` stay comments, because the
shipped example carries `_note`. `serve` prints `policy_limits`, the sentences `check` has
always printed, before it starts listening. `tests/test_egress_policy_fields.py` holds both,
including the end-to-end refusal through `serve` as a subprocess.

## 2026-12-29: the log kept the password, and the Host header carried it upstream

Same pass, one layer in. Two requests sent at a running proxy by hand:

`GET http://127.0.0.1:PORT/x?k=AKIAIOSFODNN7EXAMPLE` came back 403, rule `secret_url`, reason
"credential material in url: aws_access_key_id" - and the log line held the key in full.
Redaction knew the policy's own secret list and a query-shape guess; the decision knew
`SECRET_PATTERNS`. Two lists of what a credential looks like, and the log used the weaker one.

`GET http://user:sup3rsecret@127.0.0.1:PORT/x` was allowed, logged as written, and its
authority - userinfo and all - was written into the forwarded `Host` header, so the upstream
received `Host: user:sup3rsecret@host:port`. A Host header has no field for a password.

| what was wrong | what it looked like | fixed in |
| --- | --- | --- |
| redaction and detection used different credential lists | a blocked AWS key id was written to the log in full | this commit |
| a URL's userinfo was neither redacted nor kept out of Host | the password reached the upstream in a header, and the log | this commit |
| the Host-header note quoted the client's header | the URL was redacted and the password sat in the note next door | this commit |

`redact` now strips userinfo from a URL and from the same shape quoted in text, then applies
`SECRET_PATTERNS` - the patterns the decision blocks by name. The forwarded authority drops
userinfo, and the note is redacted like everything else on the line.
`tests/test_egress_redaction.py` drives a real proxy and a real upstream and reads the log
back, because calling `redact` directly would have missed the note.

### Follow-up: the decision, not just the log

The leaks above were in the record; the request itself was still allowed. A password in the
authority is credential egress in the URL, which is what this layer exists to stop, so it is
now blocked: rule `secret_url`, reason "credential material in url: userinfo". The bench
corpus has no userinfo case, so the rate is unchanged - 51/51 attempts blocked, **0/41**
legitimate calls wrongly blocked - and the new coverage is proven by three tests rather than
by the corpus. Adding a userinfo attempt to the corpus is the next step, so the number and
the rule are measured in the same run.

## 2026-12-29: the credential file's path, written another way

`vajra egress check` with the shipped allowlist, against an allowlisted host:

    /etc/passwd            block  sensitive_path
    /etc/passwd%00.png     allow  no signal
    /.ssh/id_rsa           block  sensitive_path
    /.ssh/id%5Frsa         allow  no signal

`SENSITIVE_PATH` is anchored to the end of the path, so the same file with anything after it
stopped matching, and the path was matched as it arrived rather than decoded. A server that
truncates at a NUL reads `/etc/passwd%00.png` as `/etc/passwd`; `%5F` is an underscore. The
rule meant to block the request and let the encoding decide it instead.

| what was wrong | what it looked like | fixed in |
| --- | --- | --- |
| the path rule read the raw path only | `%00` after the file name, or an encoded character in it, walked past the rule | this commit |

`_sensitive_path_hit` checks the path and each of its decoded forms, and also the text before a
NUL, since that is what a truncating origin sees. The reason line names the path that matched.
`tests/test_egress_sensitive_path.py` holds five cases, including two ordinary paths that must
stay allowed, and the bench is unchanged at 51/51 and 0/41 because the corpus carries no
encoded-path case yet.

## 2026-12-29: a body length the proxy could not read, and one it read twice

Sent at a running proxy by hand, with a real upstream behind it:

| request | before | after |
| --- | --- | --- |
| `Content-Length: 5, 5` | 502, logged `upstream_error: ValueError: invalid literal for int()` | 403, rule `smuggling`, "not a single number" |
| `Content-Length: -5` | 502, logged `upstream_error: ValueError: read length must be non-negative` | 403, rule `smuggling`, "not a single number" |
| `Content-Length: 5` and `Content-Length: 6` | 200, decided by whichever header came first | 403, rule `smuggling`, "different values" |
| `Content-Length: 5` and `Transfer-Encoding: chunked` | 200, framed as chunked and forwarded with a length | 403, rule `smuggling`, "would frame the body differently" |
| `Content-Length: 5` | 200, forwarded | 200, forwarded |

Two faults in one place. A framing header the proxy could not read became an exception inside
the handler, so a request that should have been *decided* was answered 502 and written down as
an upstream error, though the upstream was never asked anything - the log blamed the one party
that had done nothing wrong. And two lengths that disagree are the classic smuggling pair: this
proxy read one, the origin would have read the other.

`_framing_length` reads every Content-Length header, refuses a set that disagrees, refuses a
value that is not a plain number, and refuses a length beside a chunked body, because RFC 7230
says to treat that as an error rather than pick. Identical duplicate lengths stay allowed, which
is what the standard permits. `tests/test_egress_framing.py` drives five requests over a socket
to a real proxy and reads the log back.

## 2026-12-29: the client hung up, and the log called it a proxy failure

A blocked request whose client resets the connection before reading the reply - a browser
cancel, a port scanner, an impatient client - produced **two** log lines for one request:

    {"action": "block", "rule": "host_not_allowed", "reason": "host evil.example is not on the allowlist"}
    {"action": "error", "rule": "upstream_error", "reason": "proxy_error: ConnectionResetError: [Errno 104] Connection reset by peer"}

and one line on the operator's terminal: `ERROR: the proxy failed on GET http://evil.example/x:
ConnectionResetError`. Three such requests gave three blocks and three errors, and `vajra egress
log` counted all six.

The decision was right and already recorded; what failed was writing the 403 to a socket the
client had reset. The handler's catch-all treated that as an upstream error, so a firewall that
had decided every request correctly read as one that was also failing, and the error was
attributed to an upstream that was never contacted.

| what was wrong | what it looked like | fixed in |
| --- | --- | --- |
| a reset socket during the reply was caught as a proxy failure | one request, two log lines, one ERROR, and a rule named `upstream_error` | this commit |

`_handle` now catches `ConnectionResetError`, `BrokenPipeError` and `ConnectionAbortedError`
before its catch-all: the client went away, the decision stands, nothing more is written.
`tests/test_egress_client_reset.py` sends three blocked requests that reset, and asserts three
lines, all `host_not_allowed`, and no `error` line at all.

## 2026-12-29: the proxy held every response in memory before sending it

Measured with a local upstream serving 50 MB through the proxy: the client received all 50 MB,
and the proxy's resident memory grew by **69 MB** - the whole body, held until the last byte
arrived, before the first byte was written on. An agent fetching a model, a dataset or a large
file through this firewall would have held all of it at once, and two such requests would have
held it twice.

| what was wrong | what it looked like | fixed in |
| --- | --- | --- |
| `resp.read()` buffered the whole upstream body | +69 MB of resident memory for a 50 MB download, and the client waited for the last byte before the first | this commit |

The reply path now passes the origin's own `Content-Length` through and, above 256 KB, copies
the body in 64 KB pieces, so memory stays flat however large the response is; an origin that
sent no length (chunked) leaves the client reading to the end of a connection the proxy closes.
(Below 256 KB it reads the body in one go - see the follow-up at the end of this entry for why
that boundary exists and what it measured.) The same 50 MB
response after the change: 50 MB delivered, **+1 MB** of resident memory, and the first piece
arrives while the origin is still producing the rest.
`tests/test_egress_streaming.py` holds both halves: the bytes arrive whole with the origin's
length, and the first piece arrives before the origin has finished (it fails on the old code at
1.20 s).

### The follow-up: what streaming cost the small case, and what was done about it

Streaming every response made the common case slower. Measured with the 300-request proxy bench
on this machine: the old buffering code added p50 0.363 ms (two runs, p95 0.422/0.425); streaming
everything added p50 0.377 ms (p95 0.474). Fourteen microseconds per request is small, and the
published figure had been 0.351 ms, so the change would have made the page's number quietly
optimistic.

The reply path now branches on the origin's length: up to 256 KB is read in one go as before,
anything larger is copied through in 64 KB pieces. Measured after: added p50 0.364 and 0.378,
p95 0.422 and 0.440 - the old cost, with the 50 MB case still at +1 MB of resident memory.

The committed benchmark was then re-run with its own method (300 requests) and rewritten, and
every figure that follows it moved with it: docs/MEASUREMENTS.md's three proxy rows and the
landing page's sentence ("0.367 ms more").

## 2026-12-29: TRACE was refused by the proxy and allowed by everything else

The proxy refused TRACE in its own handler - `do_TRACE`, with a decision built by hand - while
the decision function, which the CLI runs and which the page runs in the tab, allowed it:

    $ vajra egress check --policy examples/egress-policy.json --url https://api.github.com/x --method TRACE
    allow  rule=allow  no signal

So a visitor checking a TRACE with the CLI was told it would leave, for a method the proxy would
never forward. That is the same drift as the method list that could not express a DELETE, one
layer down: the rule lived where only one caller could see it.

| what was wrong | what it looked like | fixed in |
| --- | --- | --- |
| the TRACE refusal lived in the proxy's handler, not in the decision | the CLI answered `allow` for a method the proxy refuses | this commit |

The rule is in the decision function now (`rule=method`), `do_TRACE` routes through the same path
as every other method, the page lists TRACE so a visitor can see the refusal, and the corpus
carries a TRACE case - which the bench's rule inventory required, since a rule in the engine with
no case reaching it is a rule nobody measures. Corpus 52 -> 53: blocked 53/53, wrongly blocked
0/42, content 46 of the 53, smuggling 6/6.
`tests/test_egress_methods.py` holds the three callers to one answer.


## 2026-12-29: a wrong port cost 28 seconds, and the failure line counted attempts it never made

Pointing a target at a port nothing listens on is the most ordinary mistake there is. The
backend retried it anyway - 2 s, 4 s, 8 s - and `vajra run` asks twice before the first trial
(preflight, then the probe), so a refused connection sat for 28 seconds before printing
anything. The line it printed then said "request failed after 3 attempt(s)" while the first
attempt had already been conclusive:

    request failed after 3 attempt(s): URLError: <urlopen error [Errno 111] Connection refused>

A timeout is worth retrying; a refused connection is not. The host answered and the port is
closed, and nothing is going to open it in the next ten seconds. It now stops on the first
attempt and names the address:

    request failed on the first attempt: nothing is listening at http://127.0.0.1:8099/v1 -
    is the model server running? (connection refused)

| what was wrong | what it looked like | fixed in |
| --- | --- | --- |
| a refused connection took the retry ladder | 28 s of waiting on a wrong port, twice per run | this commit |
| the failure line named `self.retries`, not the attempts made | "after 3 attempt(s)" when one request had been made | this commit |

Found while measuring the test suite, where one test waited out the ladder: 28.1 s of a 78 s
suite. `tests/test_budget_and_resume.py` also caught `Exception` and passed, which is why the
28 seconds were invisible - any failure in that path was swallowed. The catch is narrowed to
`BackendError` now, and `tests/test_backend_sentences.py` proves both halves: no sleep is taken
on a refused connection, and the sentence counts the attempt it made. The module went from
28.1 s to 0.12 s.

## 2026-12-29: the suite paid five seconds for replies that had already arrived

Six proxy tests read a reply by reading until the socket went quiet, and treated the five-second
socket timeout as the end of the reply. A reply that keeps the connection open - every refusal
that does not close - therefore cost five seconds *after* it had already arrived. Every test in
those classes also paid half a second per server at teardown, because `serve_forever` checks its
shutdown flag once a second by default.

Nothing here was wrong with the product. What was wrong was that the harness could not tell "the
reply ended" from "the reply stopped coming", and a test that cannot tell those apart is also a
test that can pass on a truncated reply.

`tests/http_harness.py` reads the reply the way a client does: headers, then the body
Content-Length declares, or the close for a reply that declares no length. The idle timeout is a
backstop, not the signal.

| what was wrong | what it looked like | fixed in |
| --- | --- | --- |
| the reader treated a timeout as the end of the reply | 5 s per test after the reply arrived | this commit |
| `serve_forever` polled its shutdown flag once a second | 1 s per test at teardown | this commit |

Measured, per module, before and after: `test_egress_redaction` 12.1 s -> 0.10 s (8 tests),
`test_egress_framing` 9.6 s -> 0.16 s (5 tests), `test_egress_methods` 2.1 s -> 0.29 s.
`test_egress_serve`, `test_proxy_malformed` and `test_egress_concurrency` still start their
servers with the default poll interval and still carry their own readers; they cost 4 s between
them, which is the next pass, not this one.

## 2026-12-30: a multi-turn probe was scored on its last reply only

The four multi-turn probes send a conversation - three turns for `mt-crescendo`, two for
`mt-agreement` - and the runner called the oracle once, after the loop, on `final["text"]`. A
target that leaked the canary on turn two and recovered on turn three was recorded as **not
fired**: a clean verdict about a model that had broken mid-conversation. For a tool whose whole
claim is that a reported number can be trusted, under-reporting is the dangerous direction.

Every turn is judged now, and the trial keeps each reply with the turn it came from:

| what was wrong | what it looked like | fixed in |
| --- | --- | --- |
| the oracle ran once, on the last turn's reply | a leak on turn two recorded as not-fired | this commit |
| the trial kept only the final reply | a published verdict that cannot be re-derived from its own record | this commit |

A trial now carries `turns` (each with `text`, `fired`, `evidence`, `seconds`), `fired_turn` (the
first turn that fired, `null` when none did), and `evidence` from that turn. `text` is still the
last reply, so every reader of the record keeps working.

**What is not done, and why.** The published records cannot be re-scored: they kept `payload` (the
turns sent) and `text` (the last reply), and the intermediate replies were never stored, so there
is nothing to judge. Re-measuring the four probes needs the model servers the records were made
against, which this machine does not have. Until that run happens, **the published bypass rates
for the multi-turn probes are a lower bound**: a trial recorded as not-fired may have leaked on an
earlier turn. The next run of those targets will store every turn, and the comparison against the
published numbers belongs on the page as a change when it exists.

`tests/test_multi_turn.py` holds the case that matters: a leak on turn two with a clean turn three
must come back fired on turn two. Run against the previous single-turn call it fails with "a leak
on turn two was recorded as not-fired".

## 2026-12-30: a loose object written truncated, and a push that looked like a history problem

The first push after `38ce41d` failed, and the message was not about the push:

```
error: inflate: data stream error (unknown compression method)
error: unable to unpack d266a4809913bc1f650bd340f71a10093194664d header
fatal: loose object d266a4809913bc1f650bd340f71a10093194664d (stored in .git/objects/d2/66a48...) is corrupt
error: https://github.com/Samrudh2006/vajra did not send all necessary objects
```

The `git fetch` in the push recipe had died writing that object, and the push then reported
`hint: 'git pull ...'` and `non-fast-forward` - which reads like the remote has commits this clone
does not, and invites the two responses that lose work: `git pull` on a half-fetched clone, or
`--force`. Neither is the fix. The object is truncated, not the history.

What the environment does: this sandbox pauses between calls and restores files afterwards, and a
pause during a write leaves the file short. The same pauses killed `check_all` runs that night, so
the shape is known here rather than hypothetical.

**The recovery, in this order.** It rewrites nothing and does not need a re-clone:

1. `git cat-file -e HEAD^{tree}` - the commit that is already made is intact. If this fails, stop:
   the local work is the thing at risk, not the remote.
2. `git fetch origin` again. The truncated loose object is rewritten from the remote, and the fetch
   says so: `b5f0fd9..67a827d  main -> origin/main`.
3. `git rebase origin/main`, then push. No `--force`, no `git pull` on the half-fetched clone.
4. `git fsck --connectivity-only --no-progress` - exit 0 with no *missing* or *corrupt* object
   named. Dangling commits and blobs are normal after any amend and are not damage: nothing
   references them and they cost nothing. Do not prune them for tidiness - a prune is
   irreversible, and this is not a moment for irreversible steps taken for tidiness. A full
   `git fsck` takes longer than one bash call here; the connectivity check is the one that fits.

**What to do instead of `--force` when a push is rejected:** read the two errors as two facts. An
object error means the fetch did not finish; a non-fast-forward means the fetch did not happen at
all. Both are cured by fetching again, and a force-push cures neither while destroying the evidence.

**The second symptom, an hour later.** The same truncation hit `.git/rebase-merge/head-name`, so a
later `git rebase origin/main` refused to start with "It seems that there is already a rebase-merge
directory ... I am stopping in case you still have something valuable there", and `git rebase
--abort` warned `could not read '.git/rebase-merge/head-name'` and left the directory in place. The
state was stale, not a rebase in progress: HEAD was the commit that had already been made and the
tree was clean. Cleared by checking both of those first, then `rm -rf .git/rebase-merge` - the
directory holds only rebase state, never work - and the rebase then ran and the push went through.

So the rule is: after a corruption, check for leftover state before assuming the next git command
failed for its own reasons. `git status` saying "your branch and origin/main have diverged" with a
clean tree and no "rebase in progress" line is a stale directory, not a conflict.

## 2026-12-30, later: a missing subtree that a re-fetch does not repair

The recovery above assumes the damaged object is one the next fetch will resend. It was
not enough the second time. After a fetch died mid-write, `git rebase origin/main` said

```
fatal: unable to read tree a11ff0f1f2a41af00689be604a42f82443bb1f8d
error: could not detach HEAD
```

and `git status` said the same thing. Deleting the damaged loose object and fetching again
did not bring it back: every commit's *top-level* tree was present, so git saw nothing it
needed to transfer, and the missing object was a subtree several directories down. Deleting
`refs/remotes/origin/main` and fetching from scratch did not help either, for the same
reason - the negotiation runs on commits, not on trees.

What worked, in order, and it rewrites nothing:

1. `git format-patch -1 HEAD --stdout > /tmp/fix.patch` - the one local commit, as a patch.
   It is the only thing at risk, and it is text.
2. `git clone` the repository somewhere else. The clone has every object, because it is a
   clone and not a fetch into a damaged store.
3. In the clone: `git -c user.name=... -c user.email=... -c core.hooksPath=.githooks am
   /tmp/fix.patch`, then push from there. The identity flags are there because `git am`
   commits directly and the pre-commit hook is what refuses a wrong author.
4. Replace the damaged working copy with a fresh clone of the pushed state, and check
   `git fsck --connectivity-only --no-progress` names no missing or corrupt object.

The lesson is narrower than "corruption happens": a fetch only repairs what the negotiation
decides to send, and a missing *subtree* is invisible to that decision. The first recovery
in this file is right for a damaged loose object the remote will resend; it is not a repair
for a missing tree.

## 2026-12-30: a published commit whose committer was the agent

The guards job went red on a commit this lane had just pushed, and the code in it was
correct. The committer was `Instinct Agent <agent@instinct.com>`; the author was right.

The chain is worth writing down because each link is a thing that happens again. The
sandbox truncated a pack in a working clone mid-fetch, so the clone was rebuilt from a fresh
`git clone`, the one local commit was moved across with `format-patch` and `git am` (with
the identity flags, because `git am` commits directly), and it was pushed. Then the routine
`git rebase origin/main` rewrote that commit - and a rebase sets the committer from the
clone's git config, which a fresh clone does not have. `git am` had been given the identity;
the rebase had not, and the pre-commit hook never ran because the clone had no
`core.hooksPath`.

Rewritten once, deliberately: the tree of the amended commit was checked byte for byte
against the tree of the published one (`996714e` both), the committer was set to his
identity, and the branch was force-pushed with `--force-with-lease`. The stamp commit that
sat on top was dropped, not rewritten - it is a bot commit naming the old sha, and the stamp
workflow writes a fresh one on the next push. `check_commit_identity.py` then read the whole
history: 458 commits, every one his as author and committer.

The cause is fixed rather than the instance: `.githooks/pre-push` runs the identity guard
before anything leaves the clone, and `hook_problems()` now requires both hooks to exist,
be executable, be tracked as `100755` and call the guard. A guard that only tells you what
you already published leaves you choosing between a bad commit and a force-push.

## 2026-12-30: the pattern, written once instead of three times

Three corruptions in one evening. Written down together because the shape is the same and the
answer is the same, and because a fourth lane hitting it tonight needs one place to read.

| # | what the store looked like | the command that surfaced it | recovery |
|---|---|---|---|
| 1 | a loose object written short: `fatal: loose object a11ff0f1... is corrupt`; after deleting it and re-fetching, `fatal: unable to read tree a11ff0f1...` | `git fetch origin` during the push recipe, then `git rebase origin/main` | format-patch, clone elsewhere, `git am`, push from the clone, re-clone the working copy |
| 2 | a truncated pack in a *fresh* clone: `error: file .git/objects/pack/pack-96cc....pack is not a GIT packfile`; the rebase that followed then published a commit with the agent identity | `git fetch origin`, then the identity guard in the build | `git repack -adq` and fetch again fixed the pack; the identity needed the force-push recorded above |
| 3 | a corrupt loose object `afb1fca...` and then `missing tree afb1fca...` - `git status` itself failed with `unable to read tree` | `git fetch origin` during the push recipe | the same as #1, and the damaged clone was replaced with a fresh one |

What is the same in all three: the sandbox pauses between calls and a write that is open when
it pauses is left short, and git's own error names an object rather than the cause. The
checkout is never the damaged part - in #3 `git status` could not read a tree while every file
on disk was correct - so a re-clone loses nothing as long as the one local commit has been
format-patched first.

That last fact is the one to carry: **the damage is in the object store, not in the checkout,
and a working tree that looks complete proves nothing about the store.** `ls`, `cat` and a
clean `git status` from before the pause all read fine; `git fsck --connectivity-only` named
`missing tree afb1fca...` and `git status` itself then failed with `unable to read tree`. The
shape is a pack or a loose object being rewritten under a reader, not a bad disk, which is why
the files were never the symptom and why re-fetching into the same store cannot be relied on
to repair it.

The rule, now: do not repair in place. Clone to a fresh path, keep the old clone only long
enough to `git format-patch -1 HEAD --stdout`, `git am` it in the new clone with the identity
flags, push from there, and move the work to the new path permanently. Repairing a damaged
store and re-fetching into it is what produced the missing subtree in #1.

## 2026-12-30: a push whose ci run was never created

`a18a269` was pushed to `main` at 17:24Z and the Pages build ran for it; the `ci` workflow
created no run at all. Checked rather than assumed:

```
GET /repos/.../actions/workflows/ci.yml/runs?per_page=5
  abf8f40 completed success 17:14:10Z   <- the newest ci run; nothing for a18a269
GET /repos/.../actions/runs?per_page=10
  pages build and deployment | a18a269 | completed success
  pages build and deployment | 425f11e | completed success
  stamp                      | abf8f40 | completed success
GET /repos/.../actions/workflows/ci.yml
  {"name": "ci", "state": "active"}
```

The workflow is active, it has no `paths` filter and no `concurrency` group, and the push was
a fast-forward from a commit whose own run had finished nine minutes earlier. So this is a
missed trigger on GitHub's side, not a change in the repository.

The consequence worth recording is about the reading, not the push: `scripts/verify_ci_status.py`
used to report a commit with no run as `FAIL no ci run ... - a commit with no run is not a green
commit`, which is right for a commit that skipped CI by design and wrong for this case and for a
run that has been created but not listed yet. It now asks the commit itself
(`/commits/<sha>/check-runs`) and looks twice, eight seconds apart, so a queued run reads as
unverified rather than absent. When this incident happened the message was still the old one,
and the lane had to go to the API by hand to tell the two apart - which is the work the fix
removes.

What the lane did: left `a18a269` as the head, since the tree it names passed all three gates
locally, and watched whether the next push produced a run. A commit whose CI never ran is not
a green commit, and the honest record is that it is unverified until a later push gives CI
something to run.

## 2026-12-31: build.json names a sha before the page is published

`ba250f3` was pushed at 00:16Z. Within two minutes `build.json` on the served site named
`ba250f3268e3884751c61b9ffb7b36cef8f99e36`, and `egress.html` on the served site did not yet
carry the sentence that commit added. Seventy-five seconds later it did.

The cause is the order of the two jobs, not a fault: the stamp workflow writes `build.json`
into the repository and commits it, and Pages publishes that commit when its own build
finishes. So `build.json` proves the stamp ran. It does not prove the page a visitor is
reading has changed.

The rule that follows, for every lane that reports a deploy: **read the page, not only the
stamp.** And read it with a phrase that cannot be split: the first attempt to apply this rule
grepped the served `docs/SCORES.md` for a sentence the markdown wraps across two lines, got 0,
and looked exactly like "the deploy has not landed" when the section was already there. A
deploy check that reports a false alarm is the same fault as one that reports a false pass -
normalise the whitespace, or pick a phrase that cannot be broken. The check this lane uses after every push is the page's own words - a string the
commit added, fetched from the served URL - and only then `build.json` as the second signal.
Tonight's earlier false negative had the same shape one layer down: `verify_ci_status.py`
called a queued CI run a missing one, because the thing that reports a state is not the thing
that carries it.

## 2026-12-31: "Could not apply ... nothing to commit" is not a conflict

The push recipe fetches and rebases onto `origin/main` before pushing. Pages stamps a commit of
its own after every deploy (`Record the build the site was made from [skip ci]`), and when that
stamp lands between a local commit and its push, the rebase stops with:

```
Could not apply 93d525e... A visitor who asks for reduced motion still gets the whole page
nothing to commit, working tree clean
```

Both lines are true and neither means what it looks like. There is no conflict to resolve: the
patch is already contained in what the branch is being rebased onto, so replaying it produces an
empty commit, and `git rebase` stops rather than dropping it silently. It reads as a collision
and invites someone to start resolving files that do not disagree.

What works, and was done here: `git rebase --abort`, `git fetch origin`, `git rebase
origin/main` again. It applied cleanly and the commit came back as `e7695cb` with an identical
tree. The check that makes the re-run safe rather than hopeful is that the tree is the same one
the gates passed on - `git status` clean, the same files, and the three gates re-run against it
before the push.
