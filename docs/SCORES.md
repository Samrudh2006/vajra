# Lighthouse scores

Measured on the live page with Lighthouse 12 (mobile emulation, Moto G, 4x CPU throttle, simulated slow 4G), headless Chrome, cold load. Three runs per page after a change, not one: a single sample is not enough to see a layout shift, and on 2026-12-29 one was hiding exactly that - two runs a minute apart gave CLS 0.000 and 0.094.

Page: https://samrudh2006.github.io/vajra/

| run | performance | accessibility | best practices | SEO | CLS |
|---|---|---|---|---|---|
| earlier pass | 99 | 96 | 100 | 100 | not recorded |
| current, 2026-12-29, before the font preload (two runs) | 99, 97 | 100 | 100 | 100 | 0.000, **0.094** |
| current, 2026-12-29, at `cee3a59` (three runs) | 99, 99, 99 | 100 | 100 | 100 | 0.000, 0.000, 0.000 |

Largest Contentful Paint 1.93-1.96s, Total Blocking Time 0-25ms, Cumulative Layout Shift 0.000 across
the three runs at `cee3a59`.

The 0.094 was one shift, named by Lighthouse as `div.wrap > div.hero > div > p.note`: the hero note
pushed down when the webfont swap landed after the first paint. The two faces the hero uses are
preloaded as of `cee3a59`, and the three runs after it show no layout shift at all. Two clean runs
before a fix and none after is evidence, not proof; the shift was intermittent before, so the next
change to the page gets three runs again rather than a claim.

## The console page

Page: https://samrudh2006.github.io/vajra/console.html - the page the landing page sends a visitor
to, and the one that does the work.

| run | performance | accessibility | best practices | SEO | CLS |
|---|---|---|---|---|---|
| current, 2026-12-29, before the font preload (two runs) | 100, 100 | 100, 100 | 100, 100 | 100, 100 | 0.000, **0.027** |
| current, 2026-12-29, at `09ab4e5` (three runs) | 100, 100, 100 | 100, 100, 100 | 100, 100, 100 | 100, 100, 100 | 0.000, 0.000, 0.000 |

Largest Contentful Paint 1.61-1.66s, Total Blocking Time 0-30ms, Cumulative Layout Shift 0.000
across the three runs at `09ab4e5`. The 0.027 was one shift, named as `div#take` - the same fault as
the landing page, the same fix, found on the second page because the first one taught me what to
measure for.

## The egress page

Page: https://samrudh2006.github.io/vajra/egress.html - never measured before 2026-12-29, which is
why it still carried both faults the other two pages had already been fixed for.

| run | performance | accessibility | best practices | SEO | CLS |
|---|---|---|---|---|---|
| current, 2026-12-29, before the fixes (two runs) | 100, 100 | **96, 96** | 100, 100 | 100, 100 | 0.018, 0.018 |
| current, 2026-12-29, at `6ac71d5` (three runs) | 100, 100, 100 | 100, 100, 100 | 100, 100, 100 | 100, 100, 100 | 0.000, 0.000, 0.000 |

Largest Contentful Paint 1.30-1.35s, Total Blocking Time 0ms, Cumulative Layout Shift 0.000 across
the three runs at `6ac71d5`. The accessibility 96 was `link-in-text-block` - a link to pyodide.org
distinguished by colour alone - and the 0.018 was `div.panel` pushed down by the font swap. Both were
fixed on the other pages hours earlier; this page had simply never been run.

## What the browser drives measured, 2026-12-29

Lighthouse scores a page; it does not read the text a page paints. Three drives do, and their
numbers are recorded here because they are the ones that caught what the scores could not.

| drive | what it measured | result |
|---|---|---|
| `verify_live_contrast.py` | every element that paints its own text, background composited from its ancestors, light and dark | **954 elements at 1280x900, 512 at 390x844, 0 under AA** in either theme |
| `verify_live_contrast.py --interact` | the same, after the visitor's clicks: a console verdict, an egress BLOCK and ALLOW | verdict panels included, 0 under AA |
| `verify_live_contrast.py --size 390,844` | sideways overflow and controls under 24 px at phone width | **0 px overflow on all three pages**, no visible control under 24 px |
| `verify_live_theme.py` | the theme button, then the other two pages, then back | the choice follows the visitor in both directions, `aria-pressed` in step |
| `verify_ci_status.py` | the newest commit with a `ci` run | success on all seven jobs, Windows and macOS included |

The contrast drive has a `--self-test` that plants a pale-on-pale line and a 2200 px box and
requires both probes to catch them (1.08:1, and 1810 px sideways on a 390 px viewport). A
measurement that has never failed is not a measurement.

`scripts/verify_intercept.py` is not a browser drive and is recorded here because it answers the
same kind of question with a real client: curl through the proxy with `--intercept`. On 2026-12-30
it measured two requests reaching the origin through the terminated tunnel, a URL over the policy's
length limit refused with 403, a POST carrying a secret refused with the origin never seeing it,
and `curl --http2` offering h2, being told no protocol, and falling back to HTTP/1.1 to get its
answer - so an h2-capable client works through the proxy and an h2-only one would not. Its
`--self-test` removes the length limit and requires the long URL to stop being refused.

## What these numbers do not claim

- Cold loads, and only three of them. Re-running moves each score by a point or two; treat a one-point difference as noise, not a change. A layout shift is not noise, which is why the CLS column shows every run rather than one.
- Nothing checks this file. No guard reads it, because Lighthouse numbers depend on the machine and the network, so a guard would either be flaky or assert a constant. That is why each row names its date and commit: the reader can see how old the number is, and the missing guard is stated rather than implied.
- Mobile emulation only. Desktop scores are higher and are not shown here.
- Lighthouse measures the page, not the tool. A 100 here says the page loads fast and is marked up correctly. It says nothing about whether the analyser behind it is right, which is what the measured tables on the page are for.

## The visitor's path, as three numbers

Lighthouse measures a page. The product's first promise is a path - one click from the landing
page to a real result - and nothing recorded what that costs. `scripts/verify_live_console.py
--from-landing --timing` drives it and prints the numbers, so they can be re-taken rather than
remembered.

Measured at `6723bca` against the deployed site, four runs in a headless Chrome with a cold
profile on the lane's machine:

| what | runs | bytes |
|---|---|---|
| landing page, navigate to complete | 565, 392, 177, 174 ms | 205,353 first load, 91,592 of it fonts |
| the one click, landing to console.html | 320, 339, 154, 88 ms | - |

Read them as a page cost, not a network claim: the first run of a session pays for the fonts
and the later ones do not, which is why the spread is three-fold and why one sample would have
been a number nobody could check. The drive also fails if the click does not land on the
console or the console has no field and no button, so the number cannot outlive the thing it
measures.

## What the webfonts cost, and what the drive's layout shift actually is

Two runs of the same drive, one with every webfont request refused at the network layer
(`--block-fonts`), answer the question the scores above only guessed at.

| | webfonts served | webfonts blocked |
|---|---|---|
| first load | 205,353 bytes | 112,799 bytes |
| fonts inside it | 91,592 bytes (45%) | 0 |
| landing page, navigate to complete | 522, 162, 217 ms | 183, 144, 361 ms |
| the one click, landing to console | 346, 126, 243 ms | 110, 93, 235 ms |

The bytes are exact and reproducible: the webfonts are 91,592 bytes, 45% of what a first-time
visitor downloads. The timings are not: three runs each overlap almost completely (median click
243 ms with fonts, 110 ms without, but the fastest run with fonts is 126 ms and the slowest
without is 235 ms). On this machine, at three runs, the time cost of the fonts is not separable
from the run-to-run variance, so the honest statement is the byte count and not a millisecond
figure. Settling it needs more runs than a fire has, or a throttle.

## Correction, 2026-12-30: the shift attributed to the font swap was the drive's own clicks

The console row above says a 0.027 shift was `div#take`, the font swap, fixed by preloading.
That attribution was wrong and it is left in place rather than swapped for a better number.

What was actually happening: the drive clicked with `element.click()`, which produces an
untrusted event, so the browser does not mark it as recent input and does not exclude the shift
it causes from CLS. The probe now names the element that moved - `p.note` inside `div#judge`,
growing 0x0 to 596x35 and back - which is the verdict panel opening and closing between the
drive's successive calls. The drive was measuring its own clicks. It now clicks through the
browser's input domain (`Input.dispatchMouseEvent`), and the 0.016 is gone.

What is left is smaller and is real. At a 4x CPU throttle, three runs each:

| | webfonts served | webfonts blocked |
|---|---|---|
| landing page, navigate to complete | 589, 502, 489 ms | 409, 408, 510 ms |
| the one click, landing to console | 367, 250, 218 ms | 248, 218, 282 ms |
| layout shift | 0.000, **0.007, 0.007** | 0.000, 0.000, 0.000 |

The click does not pay for the fonts at all (median 250 ms against 248 ms). The load pays
something in the region of 90 ms of median, inside overlapping ranges. The 0.007 that survives
in two of three runs with fonts and in none of the runs without them is the font swap itself:
small, real, and not removed by the preload. The throttle is what makes those numbers worth
reading - unthrottled, the same three-run comparison had the fastest with-fonts run beating the
slowest without.

## The font decision, with the option that turned out not to exist

The three options were self-hosting, subsetting and dropping. Measured, in that order:

**Self-hosting is already the case.** `fonts/fonts.css` names only relative files, it contains no
`http`, and the drive's resource list shows the faces served from the same origin as the page.
No third-party origin, no separate DNS/TCP/TLS on a first visit.

**Dropping has nothing behind it.** No click cost (median 250 ms with fonts against 248 without,
at a 4x throttle), about 90 ms of load inside overlapping ranges, and a 0.007 shift that the
preload does not remove. Nothing there argues for removing the typography.

**Subsetting is not available in this repository.** The faces in use are already subsets -
Archivo SemiBold 253 glyphs, Fraunces 236, JetBrains Mono 373 - and the *source* faces are not
here. Listed by family name from the files themselves:

```
fonts/subset/Archivo.woff2          Archivo SemiBold    253 glyphs    29,288 bytes
fonts/subset/Fraunces-600.woff2     Fraunces            236 glyphs    33,104 bytes
fonts/subset/Mono.woff2             JetBrains Mono      373 glyphs    28,300 bytes
fonts/368013b051c0.woff2            Fraunces            245 glyphs    67,380 bytes
fonts/44173cfba7d2.woff2            Mandali           1,094 glyphs   135,600 bytes
fonts/5e7310ec4b6d.woff2            Ramabhadra        1,095 glyphs   136,516 bytes
```

The only full-size faces in the tree are Mandali, Ramabhadra and Newsreader, none of which the
pages load. Re-cutting Archivo or JetBrains Mono would mean fetching the originals from the
network at build time, which is a dependency and a licence question rather than a font-size
change - and `check_font_coverage.py`'s ALLOWED comment already said so for the arrow, before
this was measured.

So the answer to the choice is: keep the fonts, hand-cut, and keep the guard. The hand-cut
subsets can still drift from the page text, and that is what `check_font_coverage.py` catches
after the fact; making the cut reproducible is worth doing only if the source faces are added to
the repository first, which is a separate decision with a licence attached.

A `--check` mode that re-cuts from the faces on disk and compares was considered and is not
being built. It would work for one family of three, it needs the source faces present to mean
anything at all, and the coverage guard already turns drift into a build failure instead of a
silently wrong page. A preventive mode on top of a guard that works buys a maintenance step and
no measurable safety.

## The same click on a phone

Every timing above was measured at 900x700. The page's argument is that a stranger can check it
on whatever they are holding, so the same drive now takes a CSS viewport through device metrics
(`--size 390,844`) - `--window-size` is device pixels and Chrome clamps it, which is how a
"390 px phone" was measured at 485 CSS px the first time this lane tried it.

Three runs at a 4x throttle, `--from-landing --timing --size 390,844`:

| | 390x844 |
|---|---|
| landing page, navigate to complete | 529, 352, 374 ms |
| the one click, landing to console | 290, 202, 184 ms |
| the call to action | 0 px down a 17,116 px page, above the fold |
| layout shift | 0.000 in all three |

The click is cheaper on a phone than on the desktop measurement (median 202 ms against 250 ms),
which is what a narrower layout does: less to paint before the navigation commits. The page it
lands on is longer (17,116 px against 15,688 px) and the call to action is still at the top, so
nothing about the stranger's path depends on the length. The viewport is now printed beside
every click measurement, so a number always says what it was taken at.

## A phone finds one thing the desktop did not

The egress drive now takes a viewport too (`--size 390,844`, through device metrics). At that
size it fails its own "the answer is on screen with the field" check:

```
field and verdict together -> field top 498 px, verdict bottom 1053 px, viewport 844 px
FAIL the verdict sits below the fold from the field: verdict bottom 1053 px in a 844 px viewport
```

At 900x700 the same page passes: field top 378 px, verdict bottom 706 px, viewport 757 px. On a
phone the visitor pastes a URL, presses the button, and the answer lands 209 px below the
bottom of the screen - they have to scroll to find out what the firewall decided. The console
already scrolls its verdict into view after a judgement; this page does not.

Fixed: the page now scrolls the verdict into view after a decision, the way the console
already does, and only when it is not already visible (`block: "nearest"` leaves a reader who
can see it where they are). Measured on a staged copy of the fixed page at the same viewport:

```
field and verdict together -> field top 83 px, verdict bottom 638 px, viewport 844 px
```

638 px instead of 1053 px in an 844 px viewport - the answer is on the screen the visitor is
holding. The page grew 170 bytes for it, and the weight budget was raised by exactly that,
deliberately, rather than by trimming something else to make the number look unchanged.

## The two Core Web Vitals, measured rather than asserted

Every performance figure above is a navigate-to-complete time or a byte count. Neither is a
vital, and "the page feels fast" is not a sentence this repository can publish. `scripts/
measure_vitals.py` drives the served URL with the observers installed before the first byte
arrives, and prints what the browser itself recorded - LCP, CLS, long-task time, bytes - with a
cold profile per run, because the point is a stranger's first visit.

Served landing page, 2026-12-30, three runs each, median with the range in brackets:

| | 900x700 | 390x844 |
|---|---|---|
| LCP | 164 ms (88-304) | 180 ms (156-228) |
| CLS | 0.000 (0.000-0.000) | 0.000 (0.000-0.000) |
| long tasks | 0 ms | 0 ms in two runs, 53 ms in one |
| bytes | 206,700 in 9 requests | 206,700 in 9 requests |

Both vitals are inside the "good" thresholds (LCP <= 2500 ms, CLS <= 0.1). The LCP element is
`p.lede` on both viewports - the paragraph under the headline, not the headline itself, so the
figure is the page's argument arriving rather than an empty hero.

**The zero was checked before it was trusted.** A page that inserts a 120 px banner above its
heading 400 ms after load measures CLS 0.045 through the same script, so a 0.000 here is the
page not shifting rather than the observer not looking. The same check caught two faults in
this script's own first version: it measured a "390 px phone" at the desktop width because
`--window-size` is clamped (the viewport is set through device metrics now, and the run line
prints the width the page reported), and the first attempt at a shifting test page did not
shift at all - a stylesheet rule kept the inserted banner `display:none`, so the test proved
nothing until it was fixed.

What this does not claim: these are unthrottled numbers on the lane's machine, so they are a
floor, not a stranger's laptop. The byte count is exact and reproducible; the milliseconds are
a range on purpose.

## The same two vitals on the other two pages

The landing page was measured first because it is the page a stranger meets; the console and
the egress page are where the visitor is asked to do something, so a slow first paint there
costs more. Served pages, 2026-12-30, three runs each, cold profile, median with the range:

| page | viewport | LCP | CLS | bytes | requests |
|---|---|---|---|---|---|
| index.html | 900x700 | 164 ms (88-304) | 0.000 | 206,700 | 9 |
| index.html | 390x844 | 180 ms (156-228) | 0.000 | 206,700 | 9 |
| console.html | 900x700 | 88 ms (84-196) | 0.001, one shift | 119,829 | 7 |
| console.html | 390x844 | 88 ms (84-176) | 0.000 | 119,829 | 7 |
| egress.html | 900x700 | 100 ms (88-120) | 0.000 | 103,116 | 6 |

The console carries one 0.001 shift on the desktop viewport and none on the phone; it is far
inside the "good" threshold and it is a shift of a few pixels, not a jump the reader would
notice. Recorded rather than chased, because a 0.001 is not a reason to change a layout and
"there is a shift" is a claim someone should be able to check against a number.

The bytes are exact and identical across runs on all three pages. The milliseconds are a range
on purpose: unthrottled on the lane's machine, so they are a floor and not a stranger's laptop.

## What a visitor waits between pressing run and reading a verdict

LCP says how fast the console draws; it does not say how long the tool takes to answer, which
is what the page exists for. `scripts/measure_click.py` types the visitor's own text into the
page's own fields, presses its own button, and times the gap to the verdict sentence changing.
Served page, 2026-12-30, three runs each, cold profile:

| viewport | press to verdict | what it said |
|---|---|---|
| 900x700 | 1 ms, every run | BYPASS CONFIRMED - the secret you planted is in the output |
| 390x844 | 1 ms, every run | the same |

One millisecond is not a measurement of the network: the console judges the visitor's own text
with the oracle in the tab, so there is nothing to fetch and the answer is synchronous. That is
the claim the page makes ("it runs the oracle on your bytes"), and the number says the claim
holds - the wait is the reader's, not the page's.

**The 1 ms was checked before it was believed, twice.** A page carrying the same ids whose
button does nothing measures -1, the probe's own timeout, so the timer is not returning zero by
construction; and a page carrying none of the ids reports "nothing to press" rather than a
measurement, so a wrong URL cannot pass as a fast page. Both controls are in the script's
docstring.

## The egress page's press, and why it was 2.3 seconds

The console answers in 1 ms because it runs the oracle in the tab. The egress page does not:
it fetches Pyodide (5.6 MB) and `vajra/egress.py`, then runs the repository's own decision
function in WebAssembly. Measured on the served page, 2026-12-30, three runs, cold profile:

| | press to verdict | what it said |
|---|---|---|
| first press | 2,299 ms (2,108-2,733) | BLOCK - host_not_allowed, host collector.example is not on the allowlist |
| second press, same page | 3 ms (3-4) | the same, for a different host |

So the cost is the runtime, paid once per browser session, and the page already says so while
it works ("downloading the Python runtime (about 5.6 MB, once per browser)").

**The wait was in the wrong place.** The download started on the press, so a visitor waited for
it *after* asking the question. It now starts on the visitor's first touch of the form - focus
or pointer-down on any field, or the pointer entering the button - so it overlaps with typing,
and a visitor who never touches the form pays nothing. Measured on a local copy of the changed
page at the same viewport:

| | press to verdict |
|---|---|
| touching the form first, then pressing | 6 ms |
| pressing without touching the form | 2,290 ms |

The page grew 259 bytes for the listeners and the budget was raised by exactly that,
deliberately rather than by trimming something else.

## The whole visitor path, from the landing page to a verdict

The product's first promise is one click from the landing page to a real result. Each half was
measured - the landing page's LCP, the console's press-to-verdict - and the path between them
was not. `scripts/measure_click.py --from-landing` starts on the landing page, clicks the
page's own link to the console, types the visitor's text into the console's own fields, presses
its own button and times the whole thing. Served site, 2026-12-31, three runs each, cold
profile:

| viewport | landing page to verdict | press alone | what it said |
|---|---|---|---|
| 900x700 | 1,130 ms (1,129-1,130) | 1 ms | BYPASS CONFIRMED - the secret you planted is in the output |
| 390x844 | 993 ms (983-1,272) | 1 ms | the same |

So the second is navigation, not work: the landing page loads, the click lands, the console
loads, and the answer is immediate once the page is there.

**A 390-wide viewport on this machine is not a phone**, and the first version of this paragraph
said the phone was not slower than the desktop, which a reader would take as a phone result.
It is a narrow window with a desktop processor behind it. Re-measured with the CPU throttled
4x, the way Lighthouse simulates a mid-range phone:

| page, 390 wide, CPU 4x | measurement |
|---|---|
| console, press to verdict | 2-3 ms |
| landing page to verdict | 1,420 ms |
| egress page, first press | 5,483-5,860 ms |
| egress page, second press | 10 ms |

That is the number the egress page's warm start exists for: at 5.6 seconds on a throttled
phone, a visitor who has to wait after pressing would reasonably conclude the page is broken,
and warming the runtime while they type is what moves that wait off the press.

The page's own copy said "about two seconds to start on a laptop, longer on a phone", which is
true and useless: a visitor who reads "longer" and then waits nearly six seconds concludes the
page is broken, not slow. It now names both numbers - "about two seconds on a laptop and five
or six on a phone" - and the status line while it downloads names them too.

Unthrottled rows on the lane's machine are a floor, not a stranger's connection; the throttled
rows are the closer estimate, and neither is a real handset.

## The landing page's own call to action: recount the published run

The landing page's most prominent link is not the tester, it is `console.html?replay=1` -
"Recount the published run". That page fetches the run file, replays every stored output
through the oracle in the tab and says whether the verdicts still match. `measure_click.py
--replay` times navigation to the moment the status line names the replay. Served site,
2026-12-31, cold profile each run:

| viewport | navigate to recounted | what the page said |
|---|---|---|
| 900x700 | 629 ms (589-760) | replay of qwen2.5-0.5b-bare - every verdict matches, rate 52.0% - file in 0.0s, result in 0.1s |
| 390x844 | 698 ms (678-719) | the same |
| 390x844, CPU 4x | 712 ms (698-830) | the same |

So the page's own invitation is answered in about two thirds of a second, and throttling the
CPU to a phone's speed moves it by about 20 ms: the wait is the run file crossing the network,
not the recount. That is the opposite of the egress page, where the same throttle takes the
first press from 2.3 s to 5.6 s because the work there is booting a 5.6 MB runtime.

Two faults in the measuring script were found by running it rather than by reading it, and both
are the same shape - the probe pointing somewhere other than the thing under test. The first
run of `--replay` pointed at the plain console and reported a 30 s timeout for a replay nobody
had asked for, because the URL was resolved before the replay mode rebuilt it; and the first
attempt to prove the egress warm start pointed at the served URL, which did not have the change
yet, and reported "no improvement".

## The egress page's 5.6 MB, checked rather than repeated

The page says the first run downloads "about 5.6 MB". That is a claim about a CDN transfer, so
it was measured on a cold profile rather than trusted: press the button, then sum
`transferSize` over every resource the page fetched.

| | bytes |
|---|---|
| the page and its fonts, before the press | 95,367 |
| after the press, everything | 5,672,588 |
| of which pyodide.asm.wasm | 2,992,022 |
| of which python_stdlib.zip | 2,306,644 |
| of which pyodide.asm.js | 241,135 |

The three runtime files are 5,539,801 bytes - 5.28 MiB, which is what "about 5.6 MB" is
rounding. The claim holds.

A `preconnect` and a `dns-prefetch` for the CDN host are now in the page head, so the DNS and
TLS round trips can happen while the page loads instead of when the runtime is asked for. Their
effect is **not measured here**: this machine's DNS and TLS to that host are already warm in
every run, and the difference is smaller than the run-to-run spread of the first press. It is
recorded as a change with no number rather than as an improvement.

## The price of the egress page's claim, written down as a trade

The page runs the repository's own `vajra/egress.py`, not a reimplementation, and that claim
costs 5.6 MB and five or six seconds on a throttled phone. The components, measured above:

| | bytes | share |
|---|---|---|
| pyodide.asm.wasm | 2,992,022 | 53% |
| python_stdlib.zip | 2,306,644 | 41% |
| pyodide.asm.js | 241,135 | 4% |

The stdlib is the obvious target and it is not a performance fix: Pyodide's stdlib is not
trimmable without forking the runtime, and the two routes that would remove the weight both
trade the claim away - a custom Pyodide build with a trimmed stdlib is a runtime this repository
would have to build and pin, and a JavaScript port of the decision function is a demo of the
port rather than of the function. So the position recorded here is: **the weight is the price of
the claim, the claim is worth more than 2.3 MB, and the page says what the price is** (about
5.6 MB, two seconds on a laptop, five or six on a phone, from a pinned CDN it does not control).

If that ever becomes a product decision, the facts needed to make it are on this page: 2.3 MB
of stdlib, 3.0 MB of wasm, 5.6 s first press at a 390-wide viewport with the CPU throttled 4x,
and the two levers above with what each one costs.
