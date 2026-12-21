"""Prepare and execute runs.

Layout of one run, under ``runs/<plan>/<run_id>/``:

    work/             mounted at /work; everything the agent can see and write
      AGENTS.md       standing instructions (read by Codex)
      CLAUDE.md       the same instructions (read by Claude Code)
      task.md         the task text, also passed as the prompt
      data.json       the NMR data
    prompt.md         the exact prompt passed to the harness
    run.json          plan row, setup, image, timings and exit status
    transcript.jsonl  the harness's event stream (stdout)
    stderr.log
    harness/          session records copied from the run's home directory

The key (which candidate is which) is recorded only in run.json, outside work/.

Runs are executed in a shuffled order, seeded by the plan name, so that
conditions, cases and setups are interleaved in time rather than run in
blocks. Pressing Ctrl-C stops new runs, kills this plan's containers and marks
their runs as interrupted; interrupted runs are redone on the next start.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import shutil
import signal
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from . import ROOT
from .cases import load_citations, load_decoys, load_key, load_public
from .chem import canonical_smiles
from .harness import IMAGE, collect_harness_records, docker_command, prepare_home, restore_session, write_env_file
from .plan import Run
from .prompts import carbon_only, instructions, noisy, one_dimensional, proton_only, render_task
from .setups import Setup, check_credentials, image_for, instructions_for, load_env, load_setups, setup_options

RUN_DIR = ROOT / "runs"
_print_lock = threading.Lock()
_stop = threading.Event()
INCOMPLETE = {"pending", "running", "interrupted"}

# Errors from the model provider rather than the agent; such runs are repeated.
PROVIDER_ERRORS = ("at capacity", "overloaded", "rate limit", "rate_limit", "too many requests", "usage limit",
                   "internal server error", "service unavailable", "bad gateway", "gateway timeout",
                   '"status":429', '"status":500', '"status":502', '"status":503', '"status":529')
MAX_ATTEMPTS = 5


def run_dir(plan: str, run: Run) -> Path:
    return RUN_DIR / plan / run.run_id


def status(plan: str, run: Run) -> str:
    meta = run_dir(plan, run) / "run.json"
    if not meta.exists():
        return "pending"
    return json.loads(meta.read_text()).get("status", "pending")


def public_data(run: Run) -> dict:
    """The NMR data this run may see (without 2D correlations if its setup says so)."""
    data = load_public(run.case_id)
    option = setup_options(run.setup).get("nmr_data")
    if option == "1d":
        return one_dimensional(data)
    if option == "13c":
        return carbon_only(data)
    if option == "1h":
        return proton_only(data)
    if option == "noisy":
        return noisy(data, run.case_id)
    if option == "very_noisy":
        return noisy(data, run.case_id, carbon_sd=1.5, proton_sd=0.1, drop_fraction=0.15, drop_2d=0.15)
    return data


def candidate_smiles(run: Run) -> dict[str, str]:
    """SMILES of each candidate label a run can be shown."""
    case = load_key()[run.case_id]
    smiles = {"published": case["published_smiles"], "proposed": case["proposed_smiles"]}
    if run.condition == "compare4":
        for i, decoy in enumerate(load_decoys()[run.case_id], start=1):
            smiles[f"decoy{i}"] = decoy["smiles"]
        # Decoys come from agents' answers, which mostly omit stereochemistry, so all
        # four candidates are shown without it, lest notation reveal which is which.
        smiles = {label: canonical_smiles(s, stereo=False) for label, s in smiles.items()}
    return smiles


def task_text(run: Run) -> str:
    case = load_key()[run.case_id]
    data = public_data(run)
    smiles = candidate_smiles(run)
    four = run.candidate_a.split(",") if run.condition == "compare4" else []
    if four:
        return render_task(run.condition, data,
                           template_name=(setup_options(run.setup).get("templates") or {}).get(run.condition),
                           **{f"smiles_{x}": smiles[label] for x, label in zip("abcd", four)})
    return render_task(
        run.condition,
        data,
        template_name=(setup_options(run.setup).get("templates") or {}).get(run.condition),
        formula=case["published_formula"] if run.condition == "elucidate_formula" else None,
        smiles_a=smiles.get(run.candidate_a),
        smiles_b=smiles.get(run.candidate_b),
        citation=load_citations()[run.case_id] if run.condition == "recall" else None,
    )


def prepare(plan: str, run: Run) -> Path:
    directory = run_dir(plan, run)
    work = directory / "work"
    if directory.exists():
        shutil.rmtree(directory)
    work.mkdir(parents=True)
    if run.condition == "recall":
        text = instructions("instructions_recall.md")
    else:
        text = instructions(instructions_for(load_setups()[run.setup]))
    (work / "AGENTS.md").write_text(text)
    (work / "CLAUDE.md").write_text(text)
    prompt = task_text(run)
    (work / "task.md").write_text(prompt)
    if run.condition != "recall":  # the knowledge check gives no NMR data
        data = public_data(run)
        data.pop("case_id", None)
        (work / "data.json").write_text(json.dumps(data, indent=2) + "\n")
    (directory / "prompt.md").write_text(prompt)
    return directory


def provider_error(directory: Path) -> str | None:
    """The provider error that ended a failed run, if any (from the end of its transcript)."""
    transcript = directory / "transcript.jsonl"
    if not transcript.exists():
        return None
    tail = transcript.read_text(errors="replace")[-4000:].lower()
    for line in reversed(tail.splitlines()):
        if '"error"' in line or '"is_error":true' in line or '"is_error": true' in line or "api error" in line:
            if any(marker in line.replace(" ", "") or marker in line for marker in PROVIDER_ERRORS):
                return line[-300:]
    return None


def _keep_failed_attempt(plan: str, run: Run, attempt: int) -> None:
    """Move a failed attempt aside, without credentials, so the run can start again."""
    directory = run_dir(plan, run)
    target = RUN_DIR / plan / "_failed_attempts" / f"{run.run_id}.attempt{attempt}"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(directory / ".home", ignore_errors=True)
    (directory / ".container.env").unlink(missing_ok=True)
    if target.exists():
        shutil.rmtree(target)
    shutil.move(str(directory), str(target))


def _image_id(image: str = IMAGE) -> str:
    result = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", image],
                            capture_output=True, text=True)
    return result.stdout.strip()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def execute(plan: str, run: Run, setup: Setup, env: dict[str, str], image_id: str) -> str:
    directory = prepare(plan, run)
    work = directory / "work"
    home = directory / ".home"
    env_file = directory / ".container.env"
    container = "reassess-" + hashlib.sha1(f"{plan}/{run.run_id}".encode()).hexdigest()[:12]
    meta = {"plan": plan, "run": asdict(run), "setup": asdict(setup), "image": image_id,
            "started": _now(), "status": "running"}
    (directory / "run.json").write_text(json.dumps(meta, indent=2) + "\n")

    started = time.monotonic()
    try:
        write_env_file(env_file, prepare_home(setup, home, env))
        command = docker_command(setup, container, work, home, env_file, (directory / "prompt.md").read_text(),
                                 labels={"reassess.plan": plan, "reassess.run": run.run_id})
        with (directory / "transcript.jsonl").open("w") as out, (directory / "stderr.log").open("w") as err:
            # Own session: terminal signals reach only the orchestrator, which stops containers itself.
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                       start_new_session=True)
            try:
                code = process.wait(timeout=setup.timeout_minutes * 60 + 120)
                ran_to_limit = time.monotonic() - started >= setup.timeout_minutes * 60
                if _stop.is_set():
                    state = "interrupted"
                elif code == 0:
                    state = "completed"
                elif code in (124, 137) and ran_to_limit:
                    state = "timeout"  # stopped by the in-container time limit
                else:
                    state = "failed"
            except subprocess.TimeoutExpired:
                subprocess.run(["docker", "kill", container], capture_output=True)
                process.wait()
                code, state = None, "timeout"
        collect_harness_records(setup, home, directory / "harness")
    finally:
        shutil.rmtree(home, ignore_errors=True)
        env_file.unlink(missing_ok=True)

    error = provider_error(directory) if state == "failed" else None
    if error:
        state = "provider_error"
    meta.update({"finished": _now(), "seconds": round(time.monotonic() - started),
                 "exit_code": code, "status": state, "provider_error": error,
                 "answer_written": (work / "answer.json").exists()})
    (directory / "run.json").write_text(json.dumps(meta, indent=2) + "\n")
    return state


def _plan_containers(plan: str) -> list[str]:
    result = subprocess.run(["docker", "ps", "-q", "--filter", f"label=reassess.plan={plan}"],
                            capture_output=True, text=True)
    return result.stdout.split()


def _live_runs(plan: str) -> dict[str, str]:
    """Run ID -> container ID for this plan's running containers."""
    result = subprocess.run(["docker", "ps", "--filter", f"label=reassess.plan={plan}",
                             "--format", '{{.ID}} {{.Label "reassess.run"}}'],
                            capture_output=True, text=True)
    return {run_id: cid for cid, run_id in (line.split() for line in result.stdout.splitlines() if line.strip())}


def _finished_cleanly(directory: Path, harness: str) -> bool:
    """Whether the transcript shows the harness finishing normally and an answer was written."""
    if not (directory / "work" / "answer.json").exists():
        return False
    marker = '"type": "turn.completed"' if harness == "codex" else '"type": "result"'
    transcript = directory / "transcript.jsonl"
    text = transcript.read_text(errors="replace") if transcript.exists() else ""
    return marker in text or marker.replace(": ", ":") in text


def adopt(plan: str, run: Run, setup: Setup, container: str | None) -> str:
    """Finish the bookkeeping for a run whose orchestrator is gone.

    If its container is still running, wait for it. If the container has already
    exited, keep the run only if its transcript shows a normal finish.
    """
    directory = run_dir(plan, run)
    meta = json.loads((directory / "run.json").read_text())
    # A run in the middle of a resumed part is timed from that part's start.
    if "resumed" in meta and "finished" not in meta["resumed"]:
        return adopt_resumed(plan, run, setup, container)
    code = None
    if container:
        result = subprocess.run(["docker", "wait", container], capture_output=True, text=True)
        code = int(result.stdout.strip()) if result.stdout.strip().lstrip("-").isdigit() else None
    if _stop.is_set():
        state = "interrupted"
    elif code is not None:
        state = "completed" if code == 0 else ("timeout" if code in (124, 137) else "failed")
        if state == "failed" and provider_error(directory):
            state = "provider_error"
    else:
        state = "completed" if _finished_cleanly(directory, setup.harness) else "interrupted"
    home = directory / ".home"
    collect_harness_records(setup, home, directory / "harness")
    shutil.rmtree(home, ignore_errors=True)
    (directory / ".container.env").unlink(missing_ok=True)
    started = datetime.fromisoformat(meta["started"])
    meta.update({"finished": _now(), "seconds": round((datetime.now(timezone.utc) - started).total_seconds()),
                 "exit_code": code, "status": state, "adopted": True,
                 "answer_written": (directory / "work" / "answer.json").exists()})
    (directory / "run.json").write_text(json.dumps(meta, indent=2) + "\n")
    return state


def _pid_file(plan: str) -> Path:
    return RUN_DIR / plan / ".orchestrator.pid"


def stop(plan: str, runs: list[Run]) -> int:
    """Stop a plan's orchestrator and containers and mark their runs interrupted.

    Returns the number of containers that were still running."""
    pid_file = _pid_file(plan)
    if pid_file.exists():
        try:
            pid = int(pid_file.read_text())
            os.kill(pid, signal.SIGTERM)
            for _ in range(60):  # give it time to shut down cleanly
                os.kill(pid, 0)
                time.sleep(1)
        except (ValueError, ProcessLookupError, PermissionError):
            pass
        pid_file.unlink(missing_ok=True)
    containers = _plan_containers(plan)
    if containers:
        subprocess.run(["docker", "kill", *containers], capture_output=True)
    for run in runs:
        meta_path = run_dir(plan, run) / "run.json"
        if meta_path.exists():
            meta = json.loads(meta_path.read_text())
            if meta.get("status") == "running":
                meta.update({"status": "interrupted", "finished": _now()})
                meta_path.write_text(json.dumps(meta, indent=2) + "\n")
    _remove_stale_credentials(plan)
    return len(containers)


def _remove_stale_credentials(plan: str, keep: set[str] = frozenset()) -> None:
    """Delete credential copies left behind by runs that are no longer running."""
    for path in (RUN_DIR / plan).glob("*/.home"):
        if path.parent.name not in keep:
            shutil.rmtree(path, ignore_errors=True)
    for path in (RUN_DIR / plan).glob("*/.container.env"):
        if path.parent.name not in keep:
            path.unlink(missing_ok=True)


def execution_order(plan: str, runs: list[Run]) -> list[Run]:
    order = list(runs)
    random.Random(f"order:{plan}").shuffle(order)
    return order


def _configuration_changes(plan: str, runs: list[Run], setups: dict[str, Setup],
                           image_ids: dict[str, str]) -> list[str]:
    """Differences between the current image and setups and those of finished runs in this plan."""
    problems = set()
    for run in runs:
        meta_path = run_dir(plan, run) / "run.json"
        if not meta_path.exists():
            continue
        meta = json.loads(meta_path.read_text())
        if meta.get("status") in INCOMPLETE:
            continue
        if meta.get("image") != image_ids[run.setup]:
            problems.add(f"the sandbox image for {run.setup!r} differs from the one used in earlier runs of this plan")
        if meta.get("setup") != asdict(setups[run.setup]):
            problems.add(f"setup {run.setup!r} differs from the one used in earlier runs of this plan")
    return sorted(problems)


STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


def _ignore_stop_signals() -> None:
    """Ignore further stop signals, so that a repeated signal (a closed terminal can deliver
    several hang-ups) cannot interrupt the shutdown and leave the orchestrator hanging."""
    for signum in STOP_SIGNALS:
        signal.signal(signum, signal.SIG_IGN)


def _raise_interrupt(signum, frame):
    _ignore_stop_signals()
    raise KeyboardInterrupt


def _shut_down(plan: str, futures: list) -> int:
    """Stop all runs of a plan after an interrupt. Returns the number of containers killed.

    The plan's containers are killed until every worker has returned, which also catches a
    container started by a worker that was about to start a run when the stop came.
    """
    _ignore_stop_signals()
    _stop.set()
    for future in futures:
        future.cancel()
    killed = set()
    while True:
        containers = _plan_containers(plan)
        if containers:
            subprocess.run(["docker", "kill", *containers], capture_output=True)
            killed.update(containers)
        if wait(futures, timeout=5).not_done == set():
            return len(killed)


def _orchestrator_alive(plan: str) -> bool:
    try:
        os.kill(int(_pid_file(plan).read_text()), 0)
        return True
    except (FileNotFoundError, ValueError, ProcessLookupError):
        return False
    except PermissionError:
        return True


def run_all(plan: str, runs: list[Run], jobs: int, retry_failed: bool = False,
            allow_changes: bool = False, log: Path | None = None,
            setup_jobs: dict[str, int] | None = None,
            setup_replicates: dict[str, int] | None = None) -> None:
    """Run a plan. `jobs` is the concurrency for each setup unless `setup_jobs` gives its own.

    Runs left running by an earlier orchestrator are adopted: running containers
    are waited for, and runs whose container already exited are kept if they
    finished normally, otherwise redone.
    """
    setups = load_setups()
    env = load_env()
    for name in sorted({run.setup for run in runs}):
        problem = check_credentials(setups[name], env)
        if problem:
            raise SystemExit(f"{name}: {problem}")
    image_ids = {}
    for name in sorted({run.setup for run in runs}):
        image = image_for(setups[name])
        image_ids[name] = _image_id(image)
        if not image_ids[name]:
            raise SystemExit(f"Docker image {image} for {name} not found")
    changes = _configuration_changes(plan, runs, setups, image_ids)
    if changes and not allow_changes:
        raise SystemExit("Refusing to mix configurations within a plan: " + "; ".join(changes)
                         + ". Use a new plan, or pass --allow-changes if this is intended.")
    if _orchestrator_alive(plan):
        raise SystemExit(f"Another orchestrator is running plan {plan!r}; stop it first")

    live = _live_runs(plan)
    _remove_stale_credentials(plan, keep=set(live))

    # A hang-up or termination gets the same clean shutdown as Ctrl-C.
    for signum in STOP_SIGNALS:
        signal.signal(signum, _raise_interrupt)

    def report(line: str) -> None:
        """Print and log a progress line. Never raises: the terminal may be gone."""
        with _print_lock:
            try:
                print(line, flush=True)
            except OSError:
                pass
            if log:
                try:
                    with log.open("a") as handle:
                        handle.write(line + "\n")
                except OSError:
                    pass

    by_id = {run.run_id: run for run in runs}
    orphans = [by_id[r.run_id] for r in runs if status(plan, r) == "running"]
    def allowed(run: Run) -> bool:
        """Whether new runs of this setup and replicate may start."""
        return run.replicate <= (setup_replicates or {}).get(run.setup, run.replicate)

    def needs_run(run: Run) -> bool:
        if not allowed(run):
            return False
        state = status(plan, run)
        if state in {"pending", "interrupted", "provider_error"}:
            return True
        if state == "failed" and provider_error(run_dir(plan, run)):
            return True
        # Timeouts are results (no answer within the limit) and are never redone.
        return retry_failed and state == "failed"

    todo = [run for run in execution_order(plan, runs) if needs_run(run)]
    limits = {name: (setup_jobs or {}).get(name, jobs) for name in sorted({r.setup for r in runs})}
    report(f"{_now()}  {len(todo)} of {len(runs)} runs to do; adopting {len(orphans)} "
           f"({len(live)} still running); concurrency "
           + ", ".join(f"{name} {n}" for name, n in limits.items())
           + ("; replicates " + ", ".join(f"{k} up to {v}" for k, v in setup_replicates.items())
              if setup_replicates else ""))

    def record_error(run: Run, exc: Exception) -> None:
        """Mark a run whose bookkeeping failed, so one bad run cannot stop the plan."""
        path = run_dir(plan, run) / "run.json"
        try:
            meta = json.loads(path.read_text()) if path.exists() else {"run": asdict(run)}
            meta.update({"status": "error", "error": repr(exc)[:500], "finished": _now()})
            path.write_text(json.dumps(meta, indent=2) + "\n")
        except OSError:
            pass
        report(f"{_now()}  error        {run.run_id}: {exc!r}"[:300])

    def adopt_one(run: Run) -> None:
        try:
            state = adopt(plan, run, setups[run.setup], live.get(run.run_id))
        except Exception as exc:  # noqa: BLE001 - keep the plan running
            record_error(run, exc)
            return
        report(f"{_now()}  {state:11s}  {run.run_id} (adopted)")
        # an adopted run that did not finish goes back into the queue
        if state == "interrupted" and not _stop.is_set() and allowed(run):
            work(run)

    def work(run: Run) -> None:
        # An interrupted run with a saved session is continued, never redone.
        if status(plan, run) == "interrupted" and session_id(run_dir(plan, run), setups[run.setup].harness):
            try:
                state = resume_run(plan, run, setups[run.setup], env, image_ids[run.setup])
            except Exception as exc:  # noqa: BLE001 - keep the plan running
                record_error(run, exc)
                return
            report(f"{_now()}  {state:11s}  {run.run_id} (resumed)")
            return
        attempt = len(list((RUN_DIR / plan / "_failed_attempts").glob(f"{run.run_id}.attempt*")))
        if status(plan, run) in {"failed", "provider_error"}:
            attempt += 1
            _keep_failed_attempt(plan, run, attempt)
        while not _stop.is_set():
            try:
                state = execute(plan, run, setups[run.setup], env, image_ids[run.setup])
            except Exception as exc:  # noqa: BLE001 - keep the plan running
                record_error(run, exc)
                return
            report(f"{_now()}  {state:11s}  {run.run_id}" + (f" (attempt {attempt + 1})" if attempt else ""))
            if state != "provider_error" or attempt + 1 >= MAX_ATTEMPTS:
                return
            attempt += 1
            _keep_failed_attempt(plan, run, attempt)
            _stop.wait(min(60 * attempt, 600))

    _pid_file(plan).parent.mkdir(parents=True, exist_ok=True)
    _pid_file(plan).write_text(str(os.getpid()))
    pools = {name: ThreadPoolExecutor(max_workers=n) for name, n in limits.items()}
    futures = [pools[run.setup].submit(adopt_one, run) for run in orphans]
    futures += [pools[run.setup].submit(work, run) for run in todo]
    try:
        for future in futures:
            future.result()
    except KeyboardInterrupt:
        report(f"{_now()}  interrupted: stopped {_shut_down(plan, futures)} containers")
    finally:
        for pool in pools.values():
            pool.shutdown(wait=True)
        _pid_file(plan).unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Resuming runs that reached an earlier, shorter time limit
# ---------------------------------------------------------------------------
CONTINUE_PROMPT = ("Your session was interrupted before you finished. Continue the task from "
                   "where you left off, and write answer.json when you have finished.")


def session_id(directory: Path, harness: str) -> str | None:
    """The harness session ID of a run, from its saved records."""
    if harness == "codex":
        for path in sorted((directory / "harness" / "sessions").rglob("*.jsonl")):
            for line in path.read_text(errors="replace").splitlines()[:5]:
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if record.get("type") == "session_meta":
                    return record.get("payload", {}).get("id")
        return None
    transcript = directory / "transcript.jsonl"
    for line in transcript.read_text(errors="replace").splitlines() if transcript.exists() else []:
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "system" and event.get("subtype") == "init":
            sid = event.get("session_id")
            saved = directory / "harness" / "projects" / "-work" / f"{sid}.jsonl"
            return sid if saved.exists() and saved.stat().st_size > 0 else None
    return None


def resume_run(plan: str, run: Run, setup: Setup, env: dict[str, str], image_id: str,
               restart_without_session: bool = False) -> str:
    """Continue a timed-out or interrupted run for the rest of the current time limit.

    Earlier parts' transcripts, stderr and harness records are kept with .part1,
    .part2, ... suffixes, and details of earlier resumes under "earlier_resumes".
    A run without a usable saved session is left as it is, unless
    restart_without_session is set: then it is started again from scratch and
    its first attempt is kept under _superseded_attempts.
    """
    directory = run_dir(plan, run)
    meta = json.loads((directory / "run.json").read_text())
    sid = session_id(directory, setup.harness)
    if not sid and not restart_without_session:
        return meta["status"]
    if not sid:
        target = RUN_DIR / plan / "_superseded_attempts" / f"{run.run_id}.attempt1"
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            shutil.rmtree(target)
        shutil.move(str(directory), str(target))
        state = execute(plan, run, setup, env, image_id)
        new = json.loads((directory / "run.json").read_text())
        new["restarted"] = {"reason": "no saved session to resume", "first_attempt": str(target.relative_to(RUN_DIR))}
        (directory / "run.json").write_text(json.dumps(new, indent=2) + "\n")
        return state

    first_seconds = int(meta.get("seconds") or 0)
    remaining = setup.timeout_minutes * 60 - first_seconds
    if remaining < 60:
        return meta["status"]
    part = 1
    while (directory / f"harness.part{part}").exists() or (directory / f"transcript.part{part}.jsonl").exists():
        part += 1
    for name in ("transcript.jsonl", "stderr.log"):
        if (directory / name).exists():
            stem, suffix = name.split(".", 1)
            shutil.move(str(directory / name), str(directory / f"{stem}.part{part}.{suffix}"))
    if (directory / "harness").exists():
        shutil.move(str(directory / "harness"), str(directory / f"harness.part{part}"))
    if "resumed" in meta:
        meta.setdefault("earlier_resumes", []).append(meta.pop("resumed"))

    work, home, env_file = directory / "work", directory / ".home", directory / ".container.env"
    container = "reassess-" + hashlib.sha1(f"{plan}/{run.run_id}/resume".encode()).hexdigest()[:12]
    # part1_seconds: time used by all earlier parts together.
    meta.update({"status": "running", "resumed": {"from_status": meta.get("status"), "session": sid,
                 "part": part + 1, "part1_seconds": first_seconds, "limit_minutes": setup.timeout_minutes,
                 "prompt": CONTINUE_PROMPT, "started": _now(), "setup": asdict(setup)}})
    (directory / "run.json").write_text(json.dumps(meta, indent=2) + "\n")
    started = time.monotonic()
    try:
        write_env_file(env_file, prepare_home(setup, home, env))
        restore_session(setup, directory / f"harness.part{part}", home)
        command = docker_command(setup, container, work, home, env_file, CONTINUE_PROMPT,
                                 labels={"reassess.plan": plan, "reassess.run": run.run_id},
                                 resume=sid, timeout_seconds=remaining)
        with (directory / "transcript.jsonl").open("w") as out, (directory / "stderr.log").open("w") as err:
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                       start_new_session=True)
            try:
                code = process.wait(timeout=remaining + 120)
                ran_to_limit = time.monotonic() - started >= remaining
                if _stop.is_set():
                    state = "interrupted"
                elif code == 0:
                    state = "completed"
                elif code in (124, 137) and ran_to_limit:
                    state = "timeout"
                else:
                    state = "failed"
            except subprocess.TimeoutExpired:
                subprocess.run(["docker", "kill", container], capture_output=True)
                process.wait()
                code, state = None, "timeout"
        collect_harness_records(setup, home, directory / "harness")
    finally:
        shutil.rmtree(home, ignore_errors=True)
        env_file.unlink(missing_ok=True)
    second = round(time.monotonic() - started)
    if state == "failed" and provider_error(directory):
        state = "provider_error"
    meta["resumed"].update({"part2_seconds": second, "finished": _now(), "exit_code": code})
    meta.update({"status": state, "seconds": first_seconds + second, "finished": _now(),
                 "exit_code": code, "answer_written": (work / "answer.json").exists()})
    (directory / "run.json").write_text(json.dumps(meta, indent=2) + "\n")
    return state


def adopt_resumed(plan: str, run: Run, setup: Setup, container: str | None) -> str:
    """Finish the bookkeeping for a resumed run whose orchestrator is gone."""
    directory = run_dir(plan, run)
    meta = json.loads((directory / "run.json").read_text())
    code = None
    if container:
        result = subprocess.run(["docker", "wait", container], capture_output=True, text=True)
        code = int(result.stdout.strip()) if result.stdout.strip().lstrip("-").isdigit() else None
    if _stop.is_set():
        state = "interrupted"
    elif code is not None:
        state = "completed" if code == 0 else ("timeout" if code in (124, 137) else "failed")
    else:
        state = "completed" if _finished_cleanly(directory, setup.harness) else "interrupted"
    home = directory / ".home"
    collect_harness_records(setup, home, directory / "harness")
    shutil.rmtree(home, ignore_errors=True)
    (directory / ".container.env").unlink(missing_ok=True)
    resumed = meta["resumed"]
    second = round((datetime.now(timezone.utc) - datetime.fromisoformat(resumed["started"])).total_seconds())
    resumed.update({"part2_seconds": second, "finished": _now(), "exit_code": code, "adopted": True})
    meta.update({"status": state, "seconds": resumed["part1_seconds"] + second, "finished": _now(),
                 "exit_code": code, "answer_written": (directory / "work" / "answer.json").exists()})
    (directory / "run.json").write_text(json.dumps(meta, indent=2) + "\n")
    return state


def resume_all(plan: str, runs: list[Run], jobs: int, statuses: set[str], log: Path | None = None) -> None:
    setups = load_setups()
    env = load_env()
    todo = [run for run in execution_order(plan, runs) if status(plan, run) in statuses]
    live = _live_runs(plan)
    carried = [run for run in runs if status(plan, run) == "running"
               and "resumed" in json.loads((run_dir(plan, run) / "run.json").read_text())]
    for name in sorted({run.setup for run in todo}):
        problem = check_credentials(setups[name], env)
        if problem:
            raise SystemExit(f"{name}: {problem}")
    image_ids = {name: _image_id(image_for(setups[name])) for name in {run.setup for run in todo + carried}}
    if _orchestrator_alive(plan):
        raise SystemExit(f"Another orchestrator is running plan {plan!r}; stop it first")
    for signum in STOP_SIGNALS:
        signal.signal(signum, _raise_interrupt)

    def report(line: str) -> None:
        with _print_lock:
            try:
                print(line, flush=True)
            except OSError:
                pass
            if log:
                try:
                    with log.open("a") as handle:
                        handle.write(line + "\n")
                except OSError:
                    pass

    report(f"{_now()}  resuming {len(todo)} runs ({', '.join(sorted(statuses))}), {jobs} at a time; "
           f"carrying over {len(carried)} resumed runs in progress")

    def carry(run: Run) -> None:
        try:
            state = adopt_resumed(plan, run, setups[run.setup], live.get(run.run_id))
        except Exception as exc:  # noqa: BLE001
            report(f"{_now()}  error        {run.run_id}: {exc!r}"[:300])
            return
        report(f"{_now()}  {state:11s}  {run.run_id} (resumed, carried over)")

    def work(run: Run) -> None:
        if _stop.is_set():
            return
        if not session_id(run_dir(plan, run), setups[run.setup].harness):
            report(f"{_now()}  skipped      {run.run_id}: no saved session to resume")
            return
        try:
            state = resume_run(plan, run, setups[run.setup], env, image_ids[run.setup])
        except Exception as exc:  # noqa: BLE001 - keep going with the other runs
            report(f"{_now()}  error        {run.run_id}: {exc!r}"[:300])
            return
        report(f"{_now()}  {state:11s}  {run.run_id} (resumed)")

    _pid_file(plan).write_text(str(os.getpid()))
    pool = ThreadPoolExecutor(max_workers=jobs)
    futures = [pool.submit(carry, run) for run in carried] + [pool.submit(work, run) for run in todo]
    try:
        for future in futures:
            future.result()
    except KeyboardInterrupt:
        report(f"{_now()}  interrupted: stopped {_shut_down(plan, futures)} containers")
    finally:
        pool.shutdown(wait=True)
        _pid_file(plan).unlink(missing_ok=True)
