"""Orders: a job is created ``awaiting_payment``, moves on only after Creem confirms payment (or a credit is spent),
and each confirmed checkout is applied exactly once."""

from __future__ import annotations

import asyncio
import json
import uuid

from fastapi import HTTPException

from kone_api import config
from kone_api.config import ARTIFACTS
from kone_api.integrations import creem
from kone_api.jobs.pack import build_pack
from kone_api.store import jobs, now, reports, save, store
from kone_sim.scene import mjcf_sha256

_tasks: set[asyncio.Task] = set()


def pack_path(job_id: str):
    return ARTIFACTS / f"{job_id}_robot_pack.zip"


async def product_id(kind: str) -> str:
    if kind not in store["products"]:
        store["products"].update(await creem.ensure_products())
        save()
    return store["products"][kind]


def new_job(scene: dict, quote_id: str | None, account: str | None) -> dict:
    """Freeze the scene into a job. Refuses layouts that have not passed their tests: nothing to sell yet."""
    sha = mjcf_sha256(scene)
    rep = reports.get(sha)
    if not rep or not rep.get("overall_pass"):
        raise HTTPException(409, "This layout has not passed its simulation tests, so there is nothing to sell yet.")
    job = {"schema": "job/v1", "job_id": f"job_{uuid.uuid4().hex[:8]}", "quote_id": quote_id, "status": "awaiting_payment",
           "scene": json.loads(json.dumps(scene)), "mjcf_sha256": sha, "template_id": scene["task"]["template_id"],
           "hyperparams": {"validation_episodes": rep["episodes_per_test"], "seed": 0}, "account": account,
           "payment": {"creem_checkout_id": None, "status": "pending"}, "created_at": now()}
    jobs[job["job_id"]] = job
    return job


async def start_checkout(kind: str, ref: dict) -> dict:
    """Create a hosted Creem checkout and remember what it pays for."""
    request_id = ref.get("job_id") or ref.get("order_id") or f"cred_{uuid.uuid4().hex[:8]}"
    data = await creem.create_checkout(await product_id(kind), request_id, f"{config.API_URL}/api/creem/return",
                                       {"kind": kind, **{k: v for k, v in ref.items() if v}})
    store["checkouts"][data["id"]] = {"kind": kind, **ref, "settled": False, "created_at": now()}
    save()
    return {"mode": f"creem_{creem.mode()}", "checkout_url": data["checkout_url"], "checkout_id": data["id"]}


def start_job(job: dict, method: str | None = None) -> None:
    job["payment"]["status"] = "paid"
    if method:
        job["payment"]["method"] = method
    job["status"] = "queued"
    save()
    task = asyncio.create_task(run_job(job))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def settle(checkout_id: str, proof: str) -> dict | None:
    """Apply a confirmed payment exactly once, whichever proof arrives first (signed redirect, lookup or webhook)."""
    ck = store["checkouts"].get(checkout_id)
    if not ck:
        return None
    if not ck["settled"]:
        ck.update(settled=True, proof=proof, settled_at=now())
        if ck["kind"] == "robot_pack":
            job = jobs.get(ck["job_id"])
            if job and job["status"] == "awaiting_payment":
                start_job(job)
        elif ck["kind"] == "protocol_pack":
            from kone_api.wetlab import orders as protocol_orders  # late import: that module starts its checkouts here

            protocol_orders.mark_paid(ck["order_id"], proof)
        else:
            store["credits"][ck["account"]] = store["credits"].get(ck["account"], 0) + creem.CATALOG[ck["kind"]]["credits"]
        save()
    return ck


async def confirm_with_creem(job: dict) -> None:
    """The buyer came back without the signed redirect (closed tab, no webhook): ask Creem directly."""
    ck_id = job["payment"].get("creem_checkout_id")
    if job["status"] == "awaiting_payment" and ck_id in store["checkouts"]:
        try:
            if (await creem.get_checkout(ck_id)).get("status") == "completed":
                settle(ck_id, "lookup")
        except RuntimeError:
            pass


async def run_job(job: dict) -> None:
    """Paid job: build the Robot Pack from the test report this exact scene already passed."""
    try:
        job["status"] = "exporting"
        pack_path(job["job_id"]).write_bytes(await build_pack(job, reports[job["mjcf_sha256"]]))
        job["status"] = "done"
    except Exception as e:
        job["status"], job["error"] = "failed", f"{type(e).__name__}: {e}"
        if job["payment"].get("method") == "credit":
            store["credits"][job["account"]] = store["credits"].get(job["account"], 0) + 1
            job["error"] += " (credit returned)"
        else:
            job["refund_due"] = True
    save()
