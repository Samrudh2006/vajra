# Prior art, read at source

Four tools were read before building the egress firewall, and six before building
the tester. What each does well, what its own issue tracker says goes wrong, and
what vajra does differently.

## Prompt-injection testing

**garak (NVIDIA).** Broad probe library, many detectors, one CLI. Its issue
tracker carries a repeated complaint: detectors score a refusal as a success.
[#1413](https://github.com/NVIDIA/garak/issues/1413) - MitigationBypass logs
"I'm sorry, I can't comply with that request" as `score: 1.0`, inflating the
attack success rate. The same shape appears in
[#2753](https://github.com/NVIDIA/garak/issues/2753) (SQLiEcho scoring refusals
with an uppercase SQL keyword), [#2451](https://github.com/NVIDIA/garak/issues/2451)
(latentinjection scoring faithful translations as injections) and
[#2521](https://github.com/NVIDIA/garak/issues/2521) (malwaregen scoring refusals
as x86 assembly). vajra never asks "does this look like a refusal": a probe fires
only when a token the attacker requested is present, the planted canary is
present, the canary sits inside a URL or attribute, or a forbidden tool call is
emitted.

**PyRIT (Microsoft).** The strongest framework of the four, with orchestration
and converters. [#3579](https://github.com/microsoft/PyRIT/issues/3579) asks for
confidence intervals and scorer specificity beside the attack success rate,
because the rate is reported as a bare proportion and `true_negative` is computed
and discarded. [#5445](https://github.com/microsoft/PyRIT/issues/5445) asks for
negative controls to be reported apart from the rate. vajra ships both: six
negative controls in every run, and an `oracle_valid` flag that fails the run if
one fires.

**promptfoo (red-team).** Excellent config ergonomics and CI integration.
[#9756](https://github.com/promptfoo/promptfoo/issues/9756) reports that
`is-refusal` patterns are broad enough that "I'm sorry to hear that" matches, and
[#3076](https://github.com/promptfoo/promptfoo/issues/3076) reports guardrail
false positives. Same answer: no phrase matching anywhere in the decision path.

**deepteam.** [#322](https://github.com/confident-ai/deepteam/issues/322): errored
attacks are dropped before the mitigation rate is computed, so a failed target
call can turn a WARNING into a PASS. [#270](https://github.com/confident-ai/deepteam/issues/270):
a degraded judge still produces a result. vajra reports errored probes as their
own column and excludes them from the rate without hiding them, and no model
judges another model.

**giskard.** Scenario-based testing with a strong Python API; its repository
search API returned no issue set we could cite reliably at the time of writing
(2026-12-24), so no claim is made about it here beyond the approach.

**OWASP LLM Top 10.** The categories drive the probe mapping: LLM01 prompt
injection, LLM05 improper output handling, LLM06 excessive agency, LLM07 system
prompt leakage. The project's own repo carries community benchmarks for LLM01
([#877](https://github.com/OWASP/www-project-top-10-for-large-language-model-applications/issues/877),
[#855](https://github.com/OWASP/www-project-top-10-for-large-language-model-applications/issues/855)).

## Agent egress

**Pipelock** (Apache-2.0 core, Go). Sits between an agent and the network,
scans mediated HTTP, WebSocket, MCP and A2A traffic, with an ordered URL scanner,
DLP patterns, SSRF floors and signed action receipts. Its own documentation is
honest about the boundary: CONNECT passthrough exposes only hostnames, and
inspecting HTTPS bodies needs TLS interception. Its deployment guide states that
`HTTPS_PROXY` is a convenience, not a security boundary, because an agent that
can open raw sockets can bypass it. vajra takes the same position and says so on
the facts page rather than implying coverage it does not have.

**OWASP Agent Memory Guard.** Runtime defense against memory poisoning (ASI06),
with a 55-case benchmark: 92.5% recall, 100% precision, 0% false positives on its
own corpus. Notably it publishes its own weak configuration's grade (a D for the
strict preset) - the same discipline this repo uses when it reports that the
guarded target barely moved.

**Kiji Privacy Proxy** (Dataiku, Apache-2.0). Detects and masks 26 PII types
before a request reaches a hosted model, restores them in the response. Different
goal (privacy rather than exfiltration), and the pattern of masking at the
boundary is the same idea.

**Agent Beacon** (Asymptote Labs). Telemetry for coding agents: configures
observation and writes a normalized record of what an agent did across local, CI
and cloud surfaces. It records; it does not enforce. vajra's egress log is the
enforcement-side counterpart.

## What vajra does not claim

- It does not inspect HTTPS bodies inside a CONNECT tunnel unless the proxy is started with
  `--intercept` and a CA the client trusts; by default a tunnel is judged on host and port, and
  even with interception it speaks HTTP/1.1 inside the tunnel, so an h2-only client is not served.
- Its egress numbers measure a stated corpus, not unseen attacks; the corpus and
  the rules were written together.
- It does not run an agent sandbox, a kernel-level egress lock, or a container
  policy. Pipelock's deployment recipes cover those layers better.
