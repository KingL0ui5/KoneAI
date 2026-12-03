"""Verda Cloud (GPU instances) public API: https://api.verda.com/v1, OAuth2 client credentials.

The same endpoints the official ``verda`` Python SDK uses, called with httpx so the backend stays async and needs no
extra dependency. Credentials: VERDA_CLIENT_ID / VERDA_CLIENT_SECRET (Verda console > Credentials > Cloud API
Credentials), or ``verda_client_id`` / ``verda_client_secret`` in .venv/api.yml.
"""

from __future__ import annotations

import re
import time

import httpx

from kone_api import config

BASE_URL = "https://api.verda.com/v1"


class VerdaError(RuntimeError):
    def __init__(self, status: int, code: str | None, message: str):
        super().__init__(f"Verda API {status} {code or ''}: {message}".strip())
        self.status, self.code = status, code


def configured() -> bool:
    return bool(config.VERDA_CLIENT_ID and config.VERDA_CLIENT_SECRET)


class Verda:
    def __init__(self, client_id: str | None = None, client_secret: str | None = None, base_url: str = BASE_URL,
                 transport: httpx.AsyncBaseTransport | None = None):
        self.client_id = client_id or config.VERDA_CLIENT_ID
        self.client_secret = client_secret or config.VERDA_CLIENT_SECRET
        if not (self.client_id and self.client_secret):
            raise VerdaError(0, "not_configured", "set VERDA_CLIENT_ID and VERDA_CLIENT_SECRET")
        self.base_url = base_url
        self._transport = transport
        self._token: str | None = None
        self._expires = 0.0

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.base_url, timeout=30, transport=self._transport,
                                 headers={"User-Agent": "kone-api"})

    @staticmethod
    def _raise(r: httpx.Response) -> None:
        if r.is_success:
            return
        try:
            body = r.json()
        except ValueError:
            body = {}
        raise VerdaError(r.status_code, body.get("code"), body.get("message") or r.text[:300])

    async def _auth(self) -> str:
        if self._token and time.time() < self._expires - 60:
            return self._token
        async with self._client() as c:
            r = await c.post("/oauth2/token", json={"grant_type": "client_credentials", "client_id": self.client_id,
                                                    "client_secret": self.client_secret})
        self._raise(r)
        data = r.json()
        self._token, self._expires = data["access_token"], time.time() + float(data.get("expires_in", 3600))
        return self._token

    async def request(self, method: str, path: str, **kw) -> httpx.Response:
        token = await self._auth()
        async with self._client() as c:
            r = await c.request(method, path, headers={"Authorization": f"Bearer {token}"}, **kw)
        self._raise(r)
        return r

    # -------------------------------------------------------------------------------------------- catalogue
    async def balance(self) -> dict:
        return (await self.request("GET", "/balance")).json()

    async def instance_types(self, currency: str = "eur") -> list[dict]:
        return (await self.request("GET", "/instance-types", params={"currency": currency})).json()

    async def availability(self, is_spot: bool = False) -> dict[str, set[str]]:
        """{location_code: {instance_type, ...}} of what can be deployed right now."""
        data = (await self.request("GET", "/instance-availability", params={"isSpot": str(is_spot).lower()})).json()
        out: dict[str, set[str]] = {}
        for loc in data if isinstance(data, list) else []:
            if isinstance(loc, dict):
                out[loc.get("location_code", "?")] = set(loc.get("availabilities") or [])
        return out

    async def images(self, instance_type: str | None = None) -> list[dict]:
        params = {"instance_type": instance_type} if instance_type else None
        return (await self.request("GET", "/images", params=params)).json()

    # -------------------------------------------------------------------------------------------- ssh keys
    async def ssh_keys(self) -> list[dict]:
        return (await self.request("GET", "/sshkeys")).json()

    async def ensure_ssh_key(self, public_key: str, name: str = "kone-backend") -> str:
        """Id of the account's SSH key with this public key, uploading it first if needed."""
        want = " ".join(public_key.split()[:2])
        for key in await self.ssh_keys():
            if " ".join(str(key.get("key", "")).split()[:2]) == want:
                return key["id"]
        return (await self.request("POST", "/sshkeys", json={"name": name, "key": public_key.strip()})).text.strip().strip('"')

    # -------------------------------------------------------------------------------------------- instances
    async def create_instance(self, *, instance_type: str, image: str, hostname: str, ssh_key_ids: list[str],
                              location: str, description: str = "", is_spot: bool = False,
                              os_volume_gb: int | None = None) -> str:
        payload = {"instance_type": instance_type, "image": image, "hostname": hostname, "description": description,
                   "ssh_key_ids": ssh_key_ids, "location_code": location, "is_spot": is_spot, "volumes": [],
                   "existing_volumes": []}
        if os_volume_gb:
            payload["os_volume"] = {"name": f"{hostname}-os", "size": int(os_volume_gb)}
        return (await self.request("POST", "/instances", json=payload)).text.strip().strip('"')

    async def instance(self, instance_id: str) -> dict:
        return (await self.request("GET", f"/instances/{instance_id}")).json()

    async def instances(self) -> list[dict]:
        return (await self.request("GET", "/instances")).json()

    async def delete_instance(self, instance_id: str, volume_ids: list[str] | None = None) -> None:
        """Delete the instance and the listed volumes (permanently: no trash, nothing keeps billing)."""
        payload: dict = {"id": [instance_id], "action": "delete", "volume_ids": volume_ids or None}
        if volume_ids:
            payload["delete_permanently"] = True
        await self.request("PUT", "/instances", json=payload)


def vcpus(itype: dict) -> int:
    cpu = itype.get("cpu") or {}
    if isinstance(cpu.get("number_of_cores"), (int, float)):
        return int(cpu["number_of_cores"])
    m = re.search(r"(\d+)", str(cpu.get("description", "")))
    return int(m.group(1)) if m else 0


def gpu_count(itype: dict) -> int:
    gpu = itype.get("gpu") or {}
    if isinstance(gpu.get("number_of_gpus"), (int, float)):
        return int(gpu["number_of_gpus"])
    m = re.search(r"(\d+)", str(gpu.get("description", "")))
    return int(m.group(1)) if m else 0


def choose_image(images: list[dict], wanted: str = "") -> str:
    """``wanted`` if this instance type offers it, else plain Ubuntu + CUDA (no Docker/Kubernetes/CC), newest CUDA,
    preferring Ubuntu 24.04. Image names differ per instance type and change over time (e.g. ``24.04.cuda13.4``)."""
    names = [str(i.get("image_type", "")) for i in images]
    if wanted and wanted in names:
        return wanted

    def cuda(name: str) -> tuple[int, ...]:
        m = re.search(r"cuda(\d+)\.(\d+)", name)
        return (int(m.group(1)), int(m.group(2))) if m else (0, 0)

    plain = [n for n in names if re.fullmatch(r"(24|26)\.04\.cuda\d+\.\d+", n)]
    if not plain:
        raise VerdaError(0, "no_image", f"no plain Ubuntu + CUDA image among {names}; set VERDA_IMAGE")
    return max(plain, key=lambda n: (n.startswith("24.04"), cuda(n)))


# GPU ranking for massively parallel RL (MuJoCo Warp + torch): memory and throughput per GPU.
# (match key in the type name / GPU description, product name, memory per GPU in GB, units per GPU). A type's score is
# GPUs x units; higher is better. Edit the units to change the order. Rows are tried in order: longer keys first.
GPU_TABLE: list[tuple[str, str, int, float]] = [
    ("RTXPRO6000", "NVIDIA RTX PRO 6000", 96, 45),
    ("RTX6000ADA", "NVIDIA RTX 6000 Ada", 48, 20),
    ("B300", "NVIDIA B300", 288, 100),
    ("B200", "NVIDIA B200", 180, 85),
    ("H200", "NVIDIA H200", 141, 70),
    ("H100", "NVIDIA H100", 80, 55),
    ("A100", "NVIDIA A100", 80, 30),  # A100 80GB
    ("A100", "NVIDIA A100", 40, 16),  # A100 40GB (picked by memory per GPU)
    ("L40S", "NVIDIA L40S", 48, 22),
    ("V100", "NVIDIA V100", 16, 6),
]
UNKNOWN_UNITS_PER_GB = 0.25  # unknown GPU: units = memory per GPU (GB) x this (96 GB -> 24, below a PRO 6000)


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _gpu_memory_total(itype: dict) -> int:
    mem = itype.get("gpu_memory") or {}
    if isinstance(mem.get("size_in_gigabytes"), (int, float)):
        return int(mem["size_in_gigabytes"])
    m = re.search(r"(\d+)\s*GB", str(mem.get("description", "")), re.I)
    return int(m.group(1)) if m else 0


def gpu_info(itype: dict) -> dict:
    """{gpu, gpu_count, gpu_memory_gb (per GPU), units (per GPU), score (gpu_count x units), known}."""
    count = gpu_count(itype)
    gpu = itype.get("gpu") or {}
    hay = _norm(" ".join(str(x) for x in (itype.get("instance_type", ""), gpu.get("description", ""),
                                           itype.get("model", ""), itype.get("name", ""))))
    total = _gpu_memory_total(itype)
    per_gpu = total // count if count and total else 0
    if not per_gpu:  # "1H100.80S.30V", "8x A100 40GB"
        m = re.search(r"(\d+)\s*G", str(gpu.get("description", ""))) or re.search(r"\.(\d+)[SG]?\.", itype.get("instance_type", ""))
        per_gpu = int(m.group(1)) if m and int(m.group(1)) >= 8 else 0
    rows = [r for r in GPU_TABLE if _norm(r[0]) in hay]
    if rows:
        key = rows[0][0]
        same = [r for r in rows if r[0] == key]
        row = min(same, key=lambda r: abs(r[2] - per_gpu)) if per_gpu else same[0]
        name, mem, units, known = row[1], per_gpu or row[2], row[3], True
    else:
        name = str(gpu.get("description") or itype.get("model") or itype.get("instance_type", ""))
        name, mem, known = re.sub(r"^\d+\s*x\s*", "", name), per_gpu, False
        units = mem * UNKNOWN_UNITS_PER_GB
    return {"gpu": name if count else None, "gpu_count": count, "gpu_memory_gb": mem or None,
            "units": units if count else 0, "score": count * units, "known": known}


def gpu_label(itype: dict) -> str:
    """"8x NVIDIA RTX PRO 6000 (96 GB)"."""
    g = gpu_info(itype)
    if not g["gpu_count"]:
        return "CPU only"
    count = f"{g['gpu_count']}x " if g["gpu_count"] > 1 else ""
    mem = f" ({g['gpu_memory_gb']} GB)" if g["gpu_memory_gb"] else ""
    return f"{count}{g['gpu']}{mem}"


def price_of(itype: dict, spot: bool = False) -> float:
    return float(itype.get("spot_price" if spot else "price_per_hour") or 0)


def price_cap(types: list[dict], wanted: str, *, spot: bool = False, default: float | None = None) -> float:
    """The fallback's price limit: the first preferred type's price in Verda's list, else ``default``
    (``config.VERDA_MAX_PRICE_PER_HOUR``)."""
    by_name = {t["instance_type"]: t for t in types}
    for name in (n.strip() for n in wanted.split(",") if n.strip()):
        if name in by_name and price_of(by_name[name], spot) > 0:
            return price_of(by_name[name], spot)
        break
    return config.VERDA_MAX_PRICE_PER_HOUR if default is None else default


def eligible(itype: dict, cap: float, *, spot: bool = False, min_vcpus: int = 0) -> bool:
    """May be rented as a fallback: has a GPU, a price, costs no more than ``cap`` and has enough cores."""
    price = price_of(itype, spot)
    return gpu_count(itype) >= 1 and 0 < price <= cap and vcpus(itype) >= min_vcpus


def choose_instance_type(types: list[dict], available: dict[str, set[str]], *, wanted: str | None = None,
                         min_vcpus: int = 16, max_price: float | None = None, need_gpu: bool = True,
                         spot: bool = False, location: str = "") -> tuple[dict, str]:
    """(instance type, location) to rent.

    1. ``wanted`` (default ``config.VERDA_INSTANCE_TYPE``, 8RTXPRO6000.240V; a list "A,B": first available wins).
    2. Nothing wanted available: the best-ranked available GPU type (``gpu_info`` score: GPUs x units from
       ``GPU_TABLE``; ties: cheaper) that costs no more per hour than the first wanted type in Verda's list right now,
       or ``max_price`` (``config.VERDA_MAX_PRICE_PER_HOUR``) if that type is not listed. Never a CPU-only type, never
       a dearer one. ``need_gpu`` is kept for callers: a GPU is always required.
    """
    wanted = config.VERDA_INSTANCE_TYPE if wanted is None else wanted
    by_name = {t["instance_type"]: t for t in types}
    where = {loc: names for loc, names in available.items() if not location or loc == location}
    where_txt = f" in {location}" if location else ""

    def locations_for(name: str) -> list[str]:
        return sorted(loc for loc, names in where.items() if name in names)

    names = [n.strip() for n in wanted.split(",") if n.strip()]
    for name in names:
        if name in by_name and gpu_count(by_name[name]) >= 1 and (locs := locations_for(name)):
            return by_name[name], locs[0]
    cap = price_cap(types, wanted, spot=spot, default=max_price)
    candidates = []
    for t in types:
        locs = locations_for(t["instance_type"])
        if locs and eligible(t, cap, spot=spot, min_vcpus=min_vcpus):
            candidates.append((-gpu_info(t)["score"], price_of(t, spot), -vcpus(t), t["instance_type"], t, locs[0]))
    if not candidates:
        first = by_name.get(names[0]) if names else None
        what = gpu_info(first)["gpu"] if first else (names[0] if names else "the preferred type")
        raise VerdaError(0, "unavailable", f"no {what} available on Verda right now{where_txt}, and no other GPU type "
                                           f"with >= {min_vcpus} vCPUs at or under {cap:.2f}/h")
    candidates.sort(key=lambda c: c[:4])
    return candidates[0][4], candidates[0][5]
