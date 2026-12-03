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


def choose_instance_type(types: list[dict], available: dict[str, set[str]], *, wanted: str = "", min_vcpus: int = 16,
                         max_price: float = 3.0, need_gpu: bool = True, spot: bool = False,
                         location: str = "") -> tuple[dict, str]:
    """(instance type, location): ``wanted`` if given, else the cheapest available type meeting the limits.

    PPO with small networks is limited by simulation on the CPU cores, so vCPUs matter more than the GPU model.
    """
    price_key = "spot_price" if spot else "price_per_hour"
    by_name = {t["instance_type"]: t for t in types}
    where = {loc: names for loc, names in available.items() if not location or loc == location}

    def locations_for(name: str) -> list[str]:
        return sorted(loc for loc, names in where.items() if name in names)

    if wanted:  # one type, or a preference list "8B300.240V,8RTXPRO6000.240V": the first available wins
        names = [n.strip() for n in wanted.split(",") if n.strip()]
        unknown = [n for n in names if n not in by_name]
        if unknown:
            raise VerdaError(0, "unknown_type", f"instance type(s) {unknown} do not exist (see `python -m kone_api.gpu types`)")
        for name in names:
            if locs := locations_for(name):
                return by_name[name], locs[0]
        raise VerdaError(0, "unavailable", f"none of {names} is available right now{' in ' + location if location else ''}")
    candidates = []
    for t in types:
        price = float(t.get(price_key) or 0)
        locs = locations_for(t["instance_type"])
        if not locs or price <= 0 or price > max_price or vcpus(t) < min_vcpus:
            continue
        if need_gpu and gpu_count(t) < 1:
            continue
        candidates.append((price, -vcpus(t), t["instance_type"], t, locs[0]))
    if not candidates:
        raise VerdaError(0, "no_match", f"no available instance type with >= {min_vcpus} vCPUs{' and a GPU' if need_gpu else ''} "
                                        f"under {max_price}/h; set VERDA_INSTANCE_TYPE or raise VERDA_MAX_PRICE_PER_HOUR")
    candidates.sort(key=lambda c: c[:3])
    return candidates[0][3], candidates[0][4]
