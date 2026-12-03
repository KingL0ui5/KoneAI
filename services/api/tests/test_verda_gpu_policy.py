"""Which Verda instance type practice runs rent: the RTX PRO 6000 first, else the best GPU type no dearer, never a
CPU-only one; and the hardware line the Training page shows."""

import pytest

from kone_api import config
from kone_api.gpu import hardware
from kone_api.integrations import verda

PRO = "8RTXPRO6000.240V"


def T(name, price, cores, gpus, desc="", mem=None):
    t = {"instance_type": name, "price_per_hour": str(price), "spot_price": str(price / 3), "currency": "eur",
         "cpu": {"number_of_cores": cores}, "gpu": {"number_of_gpus": gpus, "description": desc}}
    if mem:
        t["gpu_memory"] = {"size_in_gigabytes": mem}
    return t


TYPES = [
    T(PRO, 22.63, 240, 8, "8x RTX PRO 6000 96GB", 768),
    T("8B300.240V", 99.0, 240, 8, "8x B300 288GB", 2304),        # better GPU, dearer: never as a fallback
    T("4H100.80S.176V", 12.0, 176, 4, "4x H100 SXM5 80GB", 320),  # score 220
    T("8A100.40S.176V", 10.0, 176, 8, "8x A100 SXM4 40GB", 320),  # score 128
    T("8L40S.160V", 8.0, 160, 8, "8x L40S 48GB", 384),            # score 176
    T("1V100.6V", 0.4, 6, 1, "1x V100 16GB", 16),
    T("CPU.360V.1440G", 5.0, 360, 0),
]
ALL = {"FIN-01": {t["instance_type"] for t in TYPES} - {PRO}, "FIN-03": {PRO}}


def choose(available, **kw):
    return verda.choose_instance_type(TYPES, available, wanted=kw.pop("wanted", PRO), **kw)


def test_default_is_the_rtx_pro_6000():
    assert config.VERDA_INSTANCE_TYPE  # 8RTXPRO6000.240V unless .env says otherwise
    assert verda.gpu_info(TYPES[0])["gpu"] == "NVIDIA RTX PRO 6000"
    assert verda.gpu_label(TYPES[0]) == "8x NVIDIA RTX PRO 6000 (96 GB)"


def test_pro_6000_is_picked_when_available():
    t, loc = choose(ALL)
    assert (t["instance_type"], loc) == (PRO, "FIN-03")


def test_fallback_is_the_best_gpu_type_no_dearer_than_the_pro_6000():
    no_pro = {"FIN-01": ALL["FIN-01"]}
    t, _ = choose(no_pro)
    assert t["instance_type"] == "4H100.80S.176V"  # best score under 22.63; the B300 costs more
    t, _ = choose({"FIN-01": {"8L40S.160V", "8A100.40S.176V", "CPU.360V.1440G"}})
    assert t["instance_type"] == "8L40S.160V"  # 8x L40S outranks 8x A100 40GB


def test_a_dearer_type_is_never_chosen():
    with pytest.raises(verda.VerdaError, match="no NVIDIA RTX PRO 6000 available on Verda right now"):
        choose({"FIN-01": {"8B300.240V"}})


def test_cpu_only_types_are_never_chosen():
    with pytest.raises(verda.VerdaError, match="available on Verda right now"):
        choose({"FIN-01": {"CPU.360V.1440G"}})
    with pytest.raises(verda.VerdaError):  # need_gpu=False does not open the door either
        choose({"FIN-01": {"CPU.360V.1440G"}}, need_gpu=False)


def test_error_when_nothing_qualifies():
    with pytest.raises(verda.VerdaError, match="at or under 22.63"):
        choose({"FIN-01": set(), "FIN-03": set()})
    with pytest.raises(verda.VerdaError):  # the V100 has too few cores
        choose({"FIN-01": {"1V100.6V"}})


def test_cap_from_config_when_verda_does_not_list_the_preferred_type():
    types = [t for t in TYPES if t["instance_type"] != PRO]
    t, _ = verda.choose_instance_type(types, ALL, wanted=PRO, max_price=9.0)
    assert t["instance_type"] == "8L40S.160V"  # the H100 (12.0) is over the configured cap
    assert verda.price_cap(TYPES, PRO) == 22.63


def test_ranking_order():
    order = ["B300", "B200", "H200", "H100", "RTXPRO6000", "A100 80", "L40S", "RTX6000ADA", "A100 40", "V100"]
    names = {"B300": "1B300.30V", "B200": "1B200.30V", "H200": "1H200.30V", "H100": "1H100.80S.30V",
             "RTXPRO6000": "1RTXPRO6000.30V", "A100 80": "1A100.80S.22V", "L40S": "1L40S.20V",
             "RTX6000ADA": "1RTX6000ADA.10V", "A100 40": "1A100.40S.22V", "V100": "1V100.6V"}
    scores = [verda.gpu_info({"instance_type": names[k], "gpu": {"number_of_gpus": 1}})["score"] for k in order]
    assert scores == sorted(scores, reverse=True) and len(set(scores)) == len(scores)


def test_hardware_line(monkeypatch):
    monkeypatch.setattr(config, "GPU_PROVIDER", "verda")
    monkeypatch.setattr(config, "VERDA_INSTANCE_TYPE", PRO)
    assert hardware.describe(None)["label"] == "8x NVIDIA RTX PRO 6000 (96 GB) on Verda"
    running = {"provider": "verda", "status": "ready", "instance_type": "4H100.80S.176V"}
    assert hardware.describe(running)["label"] == "4x NVIDIA H100 (80 GB) on Verda"  # names the fallback in use
    monkeypatch.setattr(config, "GPU_PROVIDER", "local")
    monkeypatch.setattr(hardware, "local_gpu", lambda: None)
    assert hardware.describe(None)["label"] == "this machine (CPU)"
    monkeypatch.setattr(hardware, "local_gpu", lambda: ("NVIDIA GeForce RTX 4070", 8))
    assert hardware.describe(None)["label"] == "NVIDIA GeForce RTX 4070 (8 GB) on this machine"
