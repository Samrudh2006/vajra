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

## What these numbers do not claim

- Cold loads, and only three of them. Re-running moves each score by a point or two; treat a one-point difference as noise, not a change. A layout shift is not noise, which is why the CLS column shows every run rather than one.
- Nothing checks this file. No guard reads it, because Lighthouse numbers depend on the machine and the network, so a guard would either be flaky or assert a constant. That is why each row names its date and commit: the reader can see how old the number is, and the missing guard is stated rather than implied.
- Mobile emulation only. Desktop scores are higher and are not shown here.
- Lighthouse measures the page, not the tool. A 100 here says the page loads fast and is marked up correctly. It says nothing about whether the analyser behind it is right, which is what the measured tables on the page are for.
