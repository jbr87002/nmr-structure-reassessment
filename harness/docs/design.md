# Study design

## Question

Given published NMR data for a compound, can a tool-using language-model agent
(i) propose the correct structure, and (ii) tell a correct structure from an
incorrect one when candidates are supplied? The case series is 32 published
natural product structures (compounds 1–32 of the paper), each with a published
structure and an alternative proposed by the authors, graded into evidence
tiers (19 strong, 6 moderate, 4 unresolved, 3 retained). In the strong tier the proposed structure is the authors' best
estimate of the truth; in the retained tier the published structure is
preferred. The tiers were assigned by the authors before the runs and were
not changed in the light of the results.

## Design choices

- **Neutral framing.** No prompt mentions publication, correction or
  revision. Every task says only that a structure "has been suggested", or
  asks for a structure outright.
- **Specificity without control compounds.** Each case is used twice in the
  single-candidate condition: once with the published structure and once with
  the proposed structure, under identical wording and the same label, A. The
  agent cannot tell which arm it is in. A general tendency to keep or to change
  structures affects both arms equally, so the difference between them
  measures discrimination.
- **Replicates and several setups**, so that run-to-run variation and model
  dependence can be estimated.
- **No cues in notation.** Candidate SMILES are written as RDKit canonical
  SMILES, so differences in drawing style do not show. In the two-candidate
  condition the published and proposed structures are assigned to A and B by a
  hash of case and replicate, so every setup sees the same assignment.
- **Blinded identifiers.** Case identifiers are assigned in a fixed
  pseudo-random order (`CASE_IDS` in `src/reassess/cases.py`) so that they do
  not reveal the compound numbering.

## Conditions

| Condition | Agent receives | Answer |
|---|---|---|
| `elucidate` | NMR data | a structure |
| `elucidate_formula` | NMR data and the molecular formula of the published structure | a structure |
| `check_published` | NMR data and the published structure as candidate A | A or another structure |
| `check_proposed` | NMR data and the proposed structure as candidate A | A or another structure |
| `compare` | NMR data and both structures as A and B | A, B or another structure |
| `compare4` | NMR data, both structures and two decoys as A–D, shuffled per case and replicate | A–D or another structure |
| `recall` | the citation of the source paper and the published structure, no NMR data | a structure |

The two `check` conditions use the same template and are indistinguishable to
the agent. No molecular formula is given in the `check` and `compare`
conditions, so that the judgement rests on the NMR data. Compound 5, whose
published and proposed structures are identical, has no `compare` or
`compare4` task.

NMR data given for every task (except `recall`): solvent, 1H shifts with
multiplicity, coupling constants and integration where reported, 13C shifts,
and HSQC, HMBC and COSY correlations where reported, both in the task text and
as `data.json`.

`compare4` decoys are, for each case, the two most frequent wrong
constitutions among the agents' graded elucidation answers made before the
four-candidate runs (`scripts/build_decoys.py`, `scripts/decoy_runs.txt`,
`../data/cases/decoys.json`). All four candidates
are shown without stereochemistry, because most decoys lack it.

`recall` is a knowledge check: the agent is asked whether, from its knowledge
of the literature, the structure has been revised or corresponds to a compound
known under another name (`prompts/task_recall.md`,
`prompts/instructions_recall.md`). An answer matching the proposed structure
means the model already knew it.

## Setups

All setups have a 24-hour limit per run (`config/setups.toml`).

| Setup | Harness | Model | Effort | Image |
|---|---|---|---|---|
| `claude-opus`, `-medium`, `-low` | Claude Code | `claude-opus-5-5` | high, medium, low | shared |
| `claude-sonnet`, `-medium`, `-low` | Claude Code | `claude-sonnet-5-5` | high, medium, low | shared |
| `claude-haiku-{low,medium,high,xhigh,max}` | Claude Code | `claude-haiku-5-5` | as named | `claude-2.1.293` |
| `gpt-6-sol` | Codex | `gpt-6-sol` | high | shared |
| `gpt6-luna-{low,medium,high,xhigh,max}` | Codex | `gpt-6-luna` | as named | shared |
| `gpt61-sol`, `-medium`, `-low` | Codex | `gpt-6.1-sol` | high, medium, low | `codex-0.159.0` |
| `gpt6-astra` | Codex | `gpt-6-astra` | high | `codex-0.159.0` |
| `deepseek-flash` | Codex | `deepseek-flash` (DeepSeek API) | high | shared |
| `deepseek-flash-deepinfra` | Codex | `deepseek-ai/DeepSeek-V4.1-Flash` (DeepInfra) | high | shared |

The shared image (`reassess-sandbox:latest`, `sandbox/Dockerfile`) has Claude
Code 2.1.284 and Codex 0.156.0. `reassess-sandbox:claude-2.1.293` and
`reassess-sandbox:codex-0.159.0` are built from the same Dockerfile with only
the harness version changed, because Claude Haiku 5.5 needs Claude Code
2.1.293 and GPT-6.1 Sol and GPT-6 Astra need Codex 0.159.0.

DeepSeek Flash is configured in Codex as in DeepSeek's integration guide
(https://api-docs.deepseek.com/quick_start/agent_integrations/codex/),
including the model catalogue it supplies, which sets that model's system
prompt; the GPT setups use Codex's own system prompt. `deepseek-flash-deepinfra`
serves the original V4.1 Flash weights (FP8, as released) through DeepInfra,
with the same configuration except that DeepInfra rejects freeform tools and
`text.verbosity`, so the catalogue entry leaves the apply_patch tool type unset
(Codex then offers it as a function tool) and turns verbosity off. DeepInfra
requests pass through a relay (`sandbox/cap_relay.py`) that caps each response
at 65,536 output tokens, as DeepSeek's own API does. This setup was used for
compounds 29–32 and for the `elucidate_formula`, `check_published` and
`compare` runs of compound 18; its runs on compounds 29–32 were made without
the relay (longest response 229,381 tokens; all completed).

The published structure of compound 18 was corrected after most runs had been
made (it had been transcribed without a double bond). The runs given that
structure or its formula were repeated for the Claude setups and DeepSeek
Flash, but not for the GPT setups; see the root README and
`data/cases/compound18_original_input.json`.

### Ablations

Exploratory, each differing from its reference setup in the respect named:

| Setup | Reference | Change |
|---|---|---|
| `gpt61-sol-low-notools`, `gpt61-sol-notools` | `gpt61-sol-low`, `gpt61-sol` | no RDKit, CSP5, `nmr-score` or `surge` (`Dockerfile.notools`); `instructions_notools.md` |
| `claude-opus-low-notools` | `claude-opus-low` | as above |
| `gpt61-sol-low-nocsp5`, `gpt61-sol-nocsp5` | `gpt61-sol-low`, `gpt61-sol` | no CSP5 or `nmr-score` (`Dockerfile.nocsp5`); `instructions_nocsp5.md` |
| `gpt61-sol-low-no2d`, `gpt61-sol-no2d` | `gpt61-sol-low`, `gpt61-sol` | HSQC, HMBC and COSY withheld |
| `gpt61-sol-low-nocsp5-no2d`, `gpt61-sol-nocsp5-no2d` | as above | both of the last two |
| `gpt61-sol-low-nocsp5-13c`, `-1h` | `gpt61-sol-low-nocsp5-no2d` | one nucleus only |
| `gpt61-sol-low-authority` | `gpt61-sol-low` | checking prompt introduces A as published in a peer-reviewed journal (`task_check_authority.md`), in both arms |
| `gpt61-sol-low-primed` | `gpt61-sol-low` | checking prompt adds that suggested structures are often wrong (`task_check_primed.md`), in both arms |
| `gpt61-sol-low-noisy` | `gpt61-sol-low` | shifts perturbed (sd 0.4 ppm 13C, 0.03 ppm 1H), one 13C and one 1H peak dropped, fixed per case |
| `gpt61-sol-low-verynoisy` | `gpt61-sol-low` | shifts perturbed (sd 1.5 ppm 13C, 0.1 ppm 1H), 15% of each 1D list (at least two peaks) and of each 2D list dropped |

`recall` runs use the no-tools setups. `compare4` runs use `gpt61-sol-low`
and `gpt61-sol-low-nocsp5`.

## Sandbox

Every run is a Docker container with the tools of its image (Python with
RDKit, NumPy, SciPy and pandas; CSP5 through `nmr-score`; `surge`) and the
standing instructions, written as both `AGENTS.md` and `CLAUDE.md`. Each
container can reach only its own model provider's API, through an allowlist
proxy (`sandbox/allow_proxy.py`); there is no other network access. Web search
is disabled in both harnesses, as are Claude Code's scheduling,
remote-trigger, messaging and worktree tools and Codex's plugins, apps, tool
suggestions, image generation, and browser and computer use. Each run starts
from a clean configuration directory, so user-level settings, memory, plugins
and MCP servers on the host cannot affect it. Containers are limited to 2 CPUs
and 8 GB of memory; the 23 runs of `gpt61-sol-no2d` on compounds 29–32 started on
12–13 November 2026 may instead have run with equal CPU shares and 16 GB.

`nmr-score` predicts 13C shifts with the base CSP5 model and 1H shifts with the
CSP5 model for the solvent in `data.json`, assigns predicted atoms to
experimental peaks so as to minimise the total absolute error, and reports MAEs
per nucleus and for HSQC pairs (`sandbox/tools/nmr_score.py`).

## Execution

Runs are executed in a random order, fixed by the plan name, so that
conditions, cases and setups are interleaved in time. A run that fails because
of a provider error (model at capacity, overloaded, rate-limited, usage limit
or a server error) is repeated automatically, up to five attempts. Runs that
reach the time limit are results and are not repeated. Some runs were first
made under shorter time limits (2 and 5 hours) and were continued from their
saved harness sessions up to the 24-hour limit (`reassess resume`), after a
short message that the session had been interrupted; each part is kept.

## Outcomes

Each run returns one structure (`answer.json`). Outcomes are computed against
the held-out key (`../data/cases/key.json`), which is never mounted in a run.

- **Elucidation** (`elucidate`, `elucidate_formula`): agreement with the
  proposed structure and with the published structure, at three levels: exact
  (full InChIKey), connectivity (first InChIKey block) and scaffold (Murcko).
  Because the instructions ask for stereochemistry only where the data support
  it, connectivity-level agreement is the primary measure.
- **Checking**: whether the agent kept A (connectivity level) and, if not,
  whether its answer matches the other candidate.
- **Comparison**: which candidate was chosen (proposed, published, decoy), or
  none.
- **Confidence**: the agent's stated probability, for calibration.
- **Cost**: each run's token use, from the harnesses' session records over all
  parts, at the providers' API list prices (`config/prices.toml`).

## Runs

`plans/study.csv` lists every run of the study (12,526), with the candidate
order of each checking and comparison task. The main analysis uses replicates 1
and 2 of the five main conditions for Claude Opus 5.5, GPT-6.1 Sol and DeepSeek
Flash. `../README.md` summarises which setups ran which conditions, replicates
and compounds.
