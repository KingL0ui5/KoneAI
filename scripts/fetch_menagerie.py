"""Download MuJoCo Menagerie model directories into sim/assets/menagerie/<id>/ without cloning the repository.

    python scripts/fetch_menagerie.py franka_emika_panda universal_robots_ur5e ufactory_lite6 kinova_gen3

Standard library only. Files that already exist with the right size are skipped.
"""

from __future__ import annotations

import json
import ssl
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = "google-deepmind/mujoco_menagerie"
TREE = f"https://api.github.com/repos/{REPO}/git/trees/main?recursive=1"
RAW = f"https://raw.githubusercontent.com/{REPO}/main/"
DEST = Path(__file__).resolve().parents[1] / "sim" / "assets" / "menagerie"


def _ssl_context() -> ssl.SSLContext:
    """Default verification; a Python without a CA bundle (python.org macOS builds) falls back to the system file."""
    ctx = ssl.create_default_context()
    if not ctx.cert_store_stats()["x509_ca"]:
        for ca in ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt"):
            if Path(ca).exists():
                ctx.load_verify_locations(ca)
                break
    return ctx


CTX = _ssl_context()


def _get(url: str, tries: int = 3) -> bytes:
    for n in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "kone-fetch-menagerie"})
            with urllib.request.urlopen(req, timeout=60, context=CTX) as r:
                return r.read()
        except Exception:
            if n == tries - 1:
                raise
            time.sleep(1.5 * (n + 1))
    raise RuntimeError("unreachable")


def _fetch(entry: dict) -> tuple[str, int, str | None]:
    """Returns (path, bytes downloaded, error)."""
    path, size = entry["path"], entry.get("size", -1)
    out = DEST / path
    if out.exists() and out.stat().st_size == size:
        return path, 0, None
    try:
        data = _get(RAW + urllib.parse.quote(path))
        if size >= 0 and len(data) != size:
            return path, 0, f"size {len(data)} != {size}"
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.name + ".part")
        tmp.write_bytes(data)
        tmp.replace(out)
        return path, len(data), None
    except Exception as e:  # noqa: BLE001  (report and carry on with the other files)
        return path, 0, f"{type(e).__name__}: {e}"


def main(ids: list[str]) -> int:
    if not ids:
        print(__doc__)
        return 2
    tree = json.loads(_get(TREE))
    if tree.get("truncated"):
        print("warning: GitHub truncated the file list; some files may be missing")
    blobs = [e for e in tree["tree"] if e["type"] == "blob"]
    failed = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        for mid in ids:
            files = [e for e in blobs if e["path"].startswith(mid.strip("/") + "/")]
            if not files:
                print(f"{mid}: not in Menagerie")
                failed += 1
                continue
            t0 = time.time()
            res = list(pool.map(_fetch, files))
            errs = [(p, e) for p, _, e in res if e]
            got = sum(1 for _, n, e in res if n and not e)
            print(f"{mid}: {len(files)} files, {got} downloaded ({sum(n for _, n, _ in res) / 1e6:.1f} MB), "
                  f"{len(files) - got - len(errs)} already present, {len(errs)} failed, {time.time() - t0:.0f} s")
            for p, e in errs[:5]:
                print(f"  failed {p}: {e}")
            failed += bool(errs)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
