"""Command-line interface: ``reassess <command>``.

    plan          write a run manifest under plans/
    replan        write a plan repeating selected runs of an existing plan
    show          print the prompt a run would receive
    sandbox       build the image, or start/stop/check the networks and proxies
    run           execute the pending runs of a plan
    stop          kill a plan's containers and mark their runs interrupted
    resume        continue runs that reached an earlier time limit
    status        count runs by state
    grade         score completed runs into a CSV file
    cost          token use and API cost of each run into a CSV file
"""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from . import ROOT
from .plan import CONDITIONS, DEFAULT_CONDITIONS, PLAN_DIR, make_runs, read_plan, write_plan
from .setups import load_setups



def _filter(runs, args):
    if getattr(args, "setup", None):
        runs = [r for r in runs if r.setup in args.setup]
    if getattr(args, "condition", None):
        runs = [r for r in runs if r.condition in args.condition]
    if getattr(args, "case", None):
        runs = [r for r in runs if r.case_id in args.case]
    if getattr(args, "limit", None):
        runs = runs[: args.limit]
    return runs


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="reassess", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("plan")
    p.add_argument("name", help="plan name; written to plans/<name>.csv")
    p.add_argument("--replicates", type=int, required=True)
    p.add_argument("--setups", nargs="+", default=None)
    p.add_argument("--conditions", nargs="+", default=list(DEFAULT_CONDITIONS), choices=CONDITIONS)
    p.add_argument("--case", nargs="+", help="plan only these cases")

    p = sub.add_parser("replan", help="repeat selected runs of an existing plan in a new plan")
    p.add_argument("name", help="new plan name; written to plans/<name>.csv")
    p.add_argument("--from", dest="source", type=Path, required=True, help="existing plan CSV")
    p.add_argument("--status", nargs="+", required=True, help="statuses to repeat, e.g. timeout")
    p.add_argument("--setups", nargs="+", default=None)

    p = sub.add_parser("show")
    p.add_argument("plan", type=Path)
    p.add_argument("run_id")

    p = sub.add_parser("sandbox")
    p.add_argument("action", choices=["build", "up", "down", "check"])

    p = sub.add_parser("resume")
    p.add_argument("plan", type=Path)
    p.add_argument("--status", nargs="+", default=["timeout"])
    p.add_argument("--setup", nargs="+")
    p.add_argument("--case", nargs="+")
    p.add_argument("--condition", nargs="+")
    p.add_argument("--jobs", type=int, default=3)
    p.add_argument("--log", type=Path)

    p = sub.add_parser("stop")
    p.add_argument("plan", type=Path)

    for name in ("run", "status", "grade", "cost"):
        p = sub.add_parser(name)
        p.add_argument("plan", type=Path)
        p.add_argument("--setup", nargs="+")
        p.add_argument("--condition", nargs="+")
        p.add_argument("--case", nargs="+")
        if name == "run":
            p.add_argument("--jobs", type=int, default=2, help="concurrent runs per setup")
            p.add_argument("--setup-jobs", nargs="+", default=[], metavar="SETUP=N",
                           help="concurrency for particular setups, e.g. claude-opus=10")
            p.add_argument("--limit", type=int)
            p.add_argument("--retry-failed", action="store_true")
            p.add_argument("--setup-replicates", nargs="+", default=[], metavar="SETUP=N",
                           help="start new runs of a setup only up to replicate N")
            p.add_argument("--log", type=Path, help="also append progress lines to this file")
            p.add_argument("--allow-changes", action="store_true",
                           help="continue a plan although the image or setups have changed")
        if name in ("grade", "cost"):
            p.add_argument("--out", type=Path, help="output CSV (default: runs/<plan>/graded.csv, "
                                                    "or runs/<plan>/costs.csv for cost)")

    args = parser.parse_args(argv)

    if args.command == "plan":
        setups = args.setups or list(load_setups())
        runs = make_runs(setups, args.conditions, args.replicates, args.case)
        path = PLAN_DIR / f"{args.name}.csv"
        write_plan(path, runs)
        print(f"Wrote {len(runs)} runs to {path.relative_to(ROOT)}")
    elif args.command == "replan":
        from .run import status
        source = read_plan(args.source)
        runs = [r for r in source if status(args.source.stem, r) in set(args.status)
                and (args.setups is None or r.setup in args.setups)]
        path = PLAN_DIR / f"{args.name}.csv"
        write_plan(path, runs)
        print(f"Wrote {len(runs)} runs from {args.source.stem} ({', '.join(args.status)}) to {path.relative_to(ROOT)}")
    elif args.command == "show":
        from .run import task_text
        run = next(r for r in read_plan(args.plan) if r.run_id == args.run_id)
        print(task_text(run))
    elif args.command == "sandbox":
        from . import sandbox
        if args.action == "check":
            expected = {"api via proxy": True, "other host via proxy": False, "any host directly": False}
            for provider in ("openai", "anthropic", "deepseek", "deepinfra"):
                results = sandbox.check_isolation(provider)
                verdict = "ok" if results == expected else "PROBLEM"
                details = ", ".join(f"{k}: {'reachable' if v else 'unreachable'}" for k, v in results.items())
                print(f"{provider:10s} {verdict:8s} {details}")
        else:
            getattr(sandbox, args.action)()
    elif args.command == "resume":
        from .run import resume_all
        resume_all(args.plan.stem, _filter(read_plan(args.plan), args), jobs=args.jobs,
                   statuses=set(args.status), log=args.log)
    elif args.command == "stop":
        from .run import stop
        leftover = stop(args.plan.stem, read_plan(args.plan))
        print(f"Stopped plan {args.plan.stem}" + (f"; killed {leftover} leftover containers" if leftover else ""))
    elif args.command == "run":
        from .run import run_all
        setup_jobs = {name: int(n) for name, n in (item.split("=", 1) for item in args.setup_jobs)}
        run_all(args.plan.stem, _filter(read_plan(args.plan), args), jobs=args.jobs,
                retry_failed=args.retry_failed, allow_changes=args.allow_changes, log=args.log,
                setup_jobs=setup_jobs,
                setup_replicates={name: int(n) for name, n in (item.split("=", 1) for item in args.setup_replicates)})
    elif args.command == "status":
        from .run import status
        runs = _filter(read_plan(args.plan), args)
        counts = Counter((r.setup, status(args.plan.stem, r)) for r in runs)
        for (setup, state), n in sorted(counts.items()):
            print(f"{setup:16s} {state:10s} {n}")
    elif args.command == "grade":
        from .grade import grade
        out = args.out or ROOT / "runs" / args.plan.stem / "graded.csv"
        rows = grade(args.plan.stem, _filter(read_plan(args.plan), args), out)
        print(f"Wrote {len(rows)} rows to {out}")
    elif args.command == "cost":
        from .cost import cost
        out = args.out or ROOT / "runs" / args.plan.stem / "costs.csv"
        rows = cost(args.plan.stem, _filter(read_plan(args.plan), args), out)
        print(f"Wrote {len(rows)} rows to {out}")


if __name__ == "__main__":
    main()
