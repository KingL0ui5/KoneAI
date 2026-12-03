"""GPU worker operations from the terminal (the backend does the same things on its own when the website asks).

    uv run python -m kone_api.gpu balance            # Verda credit left
    uv run python -m kone_api.gpu types              # instance types available now, best ranked first
    uv run python -m kone_api.gpu up                 # start (or reconnect to) the worker; prints progress
    uv run python -m kone_api.gpu train --preset arm --steps 500000   # run a training job and follow it
    uv run python -m kone_api.gpu status             # worker, machine load and runs
    uv run python -m kone_api.gpu deploy             # push code changes to the running worker, restart its agent
    uv run python -m kone_api.gpu ssh                # print the ssh command for the worker
    uv run python -m kone_api.gpu down               # copy finished runs home, then DELETE the Verda instance
    uv run python -m kone_api.gpu instances          # every instance on the Verda account (spot strays)

Uses the same settings as the backend (GPU_PROVIDER, VERDA_* in .env or .venv/api.yml) and the same worker record in
artifacts/store.json. Stop the backend first: both rewrite that file and the last writer wins.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time

from kone_api import config
from kone_api.gpu import training, workers
from kone_api.integrations import verda


def _p(obj) -> None:
    print(json.dumps(obj, indent=2, default=str))


async def cmd_balance(_):
    _p(await verda.Verda().balance())


async def cmd_types(args):
    api = verda.Verda()
    types, available = await api.instance_types("eur"), await api.availability(args.spot)
    where: dict[str, list[str]] = {}
    for loc, names in available.items():
        for n in names:
            where.setdefault(n, []).append(loc)
    key = "spot_price" if args.spot else "price_per_hour"
    cap = verda.price_cap(types, config.VERDA_INSTANCE_TYPE, spot=args.spot)
    preferred = [n.strip() for n in config.VERDA_INSTANCE_TYPE.split(",") if n.strip()]
    rows = sorted(types, key=lambda t: (-verda.gpu_info(t)["score"], float(t.get(key) or 0)))
    print(f"preferred: {', '.join(preferred)}; fallback: best score at or under {cap:.2f} EUR/h, GPU types only")
    print("P = preferred, * = may be rented as a fallback, score = GPUs x units (integrations/verda.py GPU_TABLE)")
    print(f"   {'instance type':24} {'EUR/h':>7} {'vCPU':>5} {'GPUs':>4} {'score':>6}  {'GPU':30} available in")
    for t in rows:
        locs = where.get(t["instance_type"], [])
        if locs or args.all:
            mark = "P" if t["instance_type"] in preferred else (
                "*" if verda.eligible(t, cap, spot=args.spot, min_vcpus=config.VERDA_MIN_VCPUS) else " ")
            g = verda.gpu_info(t)
            print(f"{mark}  {t['instance_type']:24} {float(t.get(key) or 0):7.2f} {verda.vcpus(t):5} {g['gpu_count']:4} "
                  f"{g['score']:6.0f}  {verda.gpu_label(t)[:30]:30} {', '.join(sorted(locs)) or '-'}")
    try:
        chosen, loc = verda.choose_instance_type(
            types, available, wanted=config.VERDA_INSTANCE_TYPE, min_vcpus=config.VERDA_MIN_VCPUS,
            max_price=config.VERDA_MAX_PRICE_PER_HOUR, spot=args.spot, location=config.VERDA_LOCATION)
        print(f"\n`up` would create: {chosen['instance_type']} ({verda.gpu_label(chosen)}) in {loc}")
    except verda.VerdaError as e:
        print(f"\n`up` would fail: {e}")


async def cmd_images(_):
    for img in await verda.Verda().images():
        print(f"{img.get('image_type', ''):45} {img.get('name', '')}")


async def cmd_instances(_):
    for i in await verda.Verda().instances():
        print(f"{i.get('id')}  {i.get('status'):12} {i.get('instance_type'):20} {i.get('ip') or '-':16} {i.get('hostname')}"
              f"  {i.get('price_per_hour')}/h  created {i.get('created_at')}")


async def _follow_worker(task: asyncio.Task) -> None:
    seen = 0
    while not task.done():
        log = (workers.record() or {}).get("log", [])
        for line in log[seen:]:
            print(line)
        seen = len(log)
        await asyncio.sleep(1)
    for line in (workers.record() or {}).get("log", [])[seen:]:
        print(line)


async def cmd_up(_):
    print(f"provider: {config.GPU_PROVIDER}")
    task = asyncio.create_task(workers.ensure())
    await _follow_worker(task)
    w = task.result()
    base, headers = await workers.connect()
    r = await workers.call("GET", "/machine")
    _p({"worker": workers.public(w), "machine": r.json()})


async def cmd_status(_):
    w = workers.record()
    out = {"provider": config.GPU_PROVIDER, "worker": workers.public(w)}
    if w and w.get("status") == "ready":
        try:
            out["machine"] = (await workers.call("GET", "/machine")).json()
            out["runs_on_worker"] = (await workers.call("GET", "/runs")).json()
        except workers.WorkerUnavailable as e:
            out["machine"] = f"not answering: {e}"
    out["runs"] = [{k: r.get(k) for k in ("run_id", "status", "preset", "created_at", "local_dir", "error")}
                   | {"progress": training.elapsed_label(r)} for r in training.trainings.values()][-10:]
    _p(out)


async def cmd_deploy(_):
    w = workers.record()
    if not w or w.get("status") != "ready":
        sys.exit("no ready worker; run `up` first")
    if w["provider"] != "verda":
        sys.exit("the local worker runs this checkout directly; restart the backend instead")
    await workers.deploy_code(w)
    await workers.start_agent(w)
    print("code pushed and agent restarted (runs in progress were stopped by the restart)")


async def cmd_ssh(_):
    w = workers.record()
    if not w or not w.get("ip"):
        sys.exit("no Verda worker with an IP address")
    print(workers.ssh_command(w))


async def cmd_down(args):
    w = workers.record()
    if not w or w.get("status") == "deleted":
        print("no worker to release")
        return
    if training.active_runs() and not args.force:
        sys.exit(f"{len(training.active_runs())} run(s) still active; stop them or pass --force")
    for rec in training.trainings.values():
        if rec["status"] in ("done", "stopped") and rec["models"].get("final") and not rec.get("local_dir"):
            print(f"copying {rec['run_id']} home ...")
            await training.fetch(rec["run_id"])
    _p(workers.public(await workers.release("released from the CLI")))


async def cmd_train(args):
    overrides = {"total_timesteps": args.steps} if args.steps else {}
    rec = training.start(preset=args.preset, config_overrides=overrides)
    run_id = rec["run_id"]
    print(f"run {run_id} ({args.preset}) on {config.GPU_PROVIDER}")
    submit = training._tasks[run_id]
    await _follow_worker(submit)
    t0, last = time.time(), ""
    while True:
        rec = await training.refresh(run_id)
        p = rec.get("progress") or {}
        line = (f"{rec['status']:8} {training.elapsed_label(rec):28} {p.get('steps_per_s', 0):>8} steps/s  "
                f"eval {p.get('eval_mean_reward')}  best {p.get('best_mean_reward')}")
        if line != last:
            print(f"[{time.time() - t0:6.0f}s] {line}")
            last = line
        if rec["status"] in training.TERMINAL and (rec.get("local_dir") or not rec["models"].get("final")):
            break
        await asyncio.sleep(3)
    if rec.get("error"):
        print("error:", rec["error"])
        print("\n".join(rec.get("log_tail") or []))
    if rec.get("local_dir"):
        out = (config.ROOT / rec["local_dir"]).resolve() / "out"  # local_dir is repo-relative or absolute
        print(f"results: {out}\nwatch it: cd sim && uv run kone-eval {out} --render human")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m kone_api.gpu", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("balance")
    t = sub.add_parser("types")
    t.add_argument("--all", action="store_true", help="include types not available right now")
    t.add_argument("--spot", action="store_true")
    sub.add_parser("images")
    sub.add_parser("instances")
    sub.add_parser("up")
    sub.add_parser("status")
    sub.add_parser("deploy")
    sub.add_parser("ssh")
    d = sub.add_parser("down")
    d.add_argument("--force", action="store_true", help="release even if runs are still active (they are lost)")
    tr = sub.add_parser("train")
    tr.add_argument("--preset", default="arm", choices=training.PRESETS)
    tr.add_argument("--steps", type=int, help="total timesteps (default: the preset's)")
    args = p.parse_args(argv)
    async def run():
        try:
            await globals()[f"cmd_{args.cmd}"](args)
        finally:
            await workers.close_tunnel()  # before the event loop closes, so the ssh child is reaped cleanly

    try:
        asyncio.run(run())
    except (verda.VerdaError, workers.WorkerUnavailable, training.TrainingError) as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
