# NMR reassessment harness

Code for running tool-using language-model agents (Claude Code and Codex) on
published natural product structures and their NMR data, in an isolated Docker
sandbox, and for grading and costing the runs. The study design (conditions,
setups, ablations, outcomes) is described in [`docs/design.md`](docs/design.md).

The cases and graded runs are in the sibling `data/` directory of this
release: the harness reads cases from `../data/cases`, and the graded runs of
the study are in `../data/runs.csv`.

## Layout

```
src/reassess/       planning, prompt rendering, running, grading and costing (CLI: reassess)
prompts/            standing instructions and one task template per condition
config/setups.toml  agent setups (harness, model, effort, provider, image, ablation options)
config/prices.toml  API list prices used for costs
sandbox/            Docker images, nmr-score tool, allowlist proxy and output-cap relay
plans/study.csv     the study's run manifest, one row per run
scripts/            decoy selection for the four-candidate comparison
baselines/prism/    PRISM, a non-agent elucidation baseline
runs/<plan>/        run outputs (created when running; not part of the release)
```

## Setup

Requirements: Docker (with `buildx`) and [`uv`](https://docs.astral.sh/uv/).

```bash
uv sync
uv run reassess sandbox build     # build reassess-sandbox:latest
uv run reassess sandbox up        # internal networks, allowlist proxies and the DeepInfra relay
uv run reassess sandbox check     # each network reaches its provider's API and nothing else
```

The other images are built from the same Dockerfiles:

```bash
# harness versions needed by some models
docker buildx build --load --build-arg CLAUDE_CODE_VERSION=2.1.293 -t reassess-sandbox:claude-2.1.293 sandbox
docker buildx build --load --build-arg CODEX_VERSION=0.159.0 -t reassess-sandbox:codex-0.159.0 sandbox
# ablation images, built on the Codex 0.159.0 image
docker build -f sandbox/Dockerfile.notools -t reassess-sandbox:codex-0.159.0-notools sandbox
docker build -f sandbox/Dockerfile.nocsp5 -t reassess-sandbox:codex-0.159.0-nocsp5 sandbox
```

Credentials are read from the environment or from a `.env` file in this
directory:

| Provider | Credential |
|---|---|
| Anthropic (Claude Code setups) | `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN` |
| OpenAI (Codex setups) | a Codex login (`codex login`), read from `~/.codex/auth.json` or the file named by `CODEX_AUTH_JSON` |
| DeepSeek | `DEEPSEEK_API_KEY` |
| DeepInfra | `DEEPINFRA_API_KEY` |

Credentials are copied into a per-run home directory that is deleted when the
run ends; they are never written into the run's task directory.

## Running a plan

```bash
uv run reassess show plans/study.csv gpt-6-sol.compare.case01.r1  # print the prompt a run receives
uv run reassess run plans/study.csv --jobs 4                       # execute pending runs
uv run reassess status plans/study.csv
uv run reassess grade plans/study.csv
uv run reassess cost plans/study.csv
```

Without `--out`, `grade` and `cost` write to `runs/<plan>/graded.csv` and
`runs/<plan>/costs.csv`.

New plans are written with `reassess plan NAME --replicates N [--setups ...]
[--conditions ...] [--case ...]`; the default conditions are the five main
ones, and `recall` and `compare4` must be named.

Each run gets a task directory (`runs/<plan>/<run_id>/work/`, mounted at
`/work`) holding the standing instructions (`AGENTS.md`, `CLAUDE.md`), the task
(`task.md`, also passed as the prompt) and the NMR data (`data.json`). The
agent writes `answer.json` there. The key is never copied into a run. Each run
directory also keeps the exact prompt (`prompt.md`), the harness event stream
(`transcript.jsonl`), the harness's session records and `run.json` (plan row,
setup, image ID, timings, status).

`run` executes runs in a random order fixed by the plan name and skips runs
that have finished. `--jobs` is the concurrency for each setup and
`--setup-jobs SETUP=N` overrides it for particular setups. Runs that fail with
a provider error are repeated automatically (up to five attempts, failed
attempts kept under `runs/<plan>/_failed_attempts/`); `--retry-failed` also
repeats other failures; timeouts are results and are not repeated. Ctrl-C or
`reassess stop PLAN` stops a plan's containers and marks their runs
interrupted; the next `run` continues them from their saved sessions. If an
orchestrator dies, the next `run` adopts the runs it left. `run` refuses to
continue a plan whose image or setups have changed since its earlier runs
(`--allow-changes` overrides). `reassess resume` continues runs that reached an
earlier, shorter time limit. Use `--setup`, `--condition`, `--case` and
`--limit` to run a subset.

`grade` scores each run's answer against the key at the exact, connectivity
and scaffold levels (`src/reassess/grade.py`); `cost` counts token use from the
harnesses' session records and prices it at `config/prices.toml`.

## Setups and conditions

Setups (`config/setups.toml`): Claude Opus 5.5, Sonnet 5.5 and Haiku 5.5 in
Claude Code; GPT-6 Sol, GPT-6.1 Sol, GPT-6 Luna and GPT-6 Astra in Codex;
DeepSeek V4.1 Flash in Codex through DeepSeek's API or DeepInfra; at several
reasoning efforts; and ablations of GPT-6.1 Sol (and one of Claude Opus 5.5)
without chemistry tools, without CSP5, without 2D NMR data, with one nucleus,
with noisy data, or with altered checking prompts.

Conditions (`src/reassess/prompts.py`): `elucidate`, `elucidate_formula`,
`check_published`, `check_proposed`, `compare`, `compare4` (four candidates,
two of them decoys) and `recall` (knowledge check without NMR data).

See `docs/design.md` for details.
