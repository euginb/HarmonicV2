"""Режим эксплуатации (Д-201, OQ-74): профиль нагрузки -> T_eq, n_ср, L10h, N.

Профиль — спектр интервалов: T (доля M_req), n (доля n_in_max), t (доля времени цикла).
Эквивалентный момент и ресурс — по стандартной методике подбора редукторов для роботов:
    n_ср = Σ nᵢ·tᵢ / Σ tᵢ                       (интервалы «стоп» входят во время, не в обороты)
    T_eq = (Σ nᵢ·tᵢ·Tᵢᵖ / Σ nᵢ·tᵢ)^(1/p)       p = 3 (шарик) | 10/3 (ролик)
    P_eq = f_d·P1·T_eq·M_ref                    P1 — Н на 1 Н·м на подшипник ряда
    L10h = 10⁶/(60·n_ср·n_in_max)·(C/P_eq)ᵖ     условие L10h >= L_req_h
    N    = 60·n_ср·n_in_max·L_req_h             оборотов входа за срок
Параметры в ID не входят, но через выбор подшипника меняют ID — поэтому профиль
фиксируется на выпуск сети строкой duty_rev (имя + sha записи).
"""
import hashlib
import json
import math
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
DUTY = ROOT / "specs" / "duty.yaml"
P_EXP = {"ball": 3.0, "roller": 10.0 / 3.0}


def load(name="robot_std", path=None):
    """Профиль режима по имени из specs/duty.yaml (или path)."""
    p = Path(path or DUTY)
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    prof = dict(data.get(name) or {})
    if not prof:
        raise ValueError(f"duty: профиль {name!r} не найден в {p}")
    prof["name"] = name
    return prof


def rev(prof):
    """duty_rev: имя профиля и sha1 его записи (8 знаков) — для шапки SPEC-10."""
    blob = json.dumps(prof, sort_keys=True, ensure_ascii=False, default=str).encode()
    return f"{prof.get('name') or 'duty'}:{hashlib.sha1(blob).hexdigest()[:8]}"


def equiv(prof, kind="roller"):
    """n_ср (об/мин), T_eq (доля M_req) для показателя p по типу подшипника."""
    p = P_EXP.get(kind, P_EXP["roller"])
    bins = prof.get("bins") or []
    tt = sum(float(b["t"]) for b in bins)
    nt = sum(float(b["n"]) * float(b["t"]) for b in bins)
    if tt <= 0 or nt <= 0:
        return 0.0, 0.0
    t_eq = (sum(float(b["n"]) * float(b["t"]) * (float(b["T"]) ** p) for b in bins) / nt) ** (1 / p)
    return nt / tt * float(prof.get("n_in_max", 0.0)), t_eq


def life(prof, kind, C_kn, p1, m_ref, m_val):
    """Ресурс подшипника по профилю: L10h, ч; N, оборотов; P_eq, кН; T_eq; n_ср.

    p1 — радиальная сила на подшипник ряда, Н на 1 Н·м. m_ref — расчётный момент
    (M_req, если достигнут; иначе фактический M).
    """
    n_cp, t_eq = equiv(prof, kind)
    n_in = float(prof.get("n_in_max", 0.0))
    f_d = float(prof.get("f_d", 1.0))
    l_req = float(prof.get("L_req_h", 0.0))
    p_eq = f_d * p1 * t_eq * m_ref / 1000.0                      # кН
    p = P_EXP.get(kind, P_EXP["roller"])
    l10h = (1e6 / (60.0 * n_cp) * (C_kn / p_eq) ** p) if n_cp > 0 and p_eq > 0 else math.inf
    n_cyc = 60.0 * n_cp * l_req
    return {"L10h": l10h, "N": n_cyc, "P_eq": p_eq, "T_eq": t_eq, "n_cp": n_cp,
            "L_req_h": l_req, "ok": l10h >= l_req if l_req else True,
            "duty_rev": rev(prof), "name": prof.get("name", ""), "m_ref": m_ref}


def self_test():
    """Базовый профиль robot_std: T_eq, n_ср и ресурс NU213 (C 122 кН) — как в Д-201."""
    prof = load("robot_std")
    nr, tr = equiv(prof, "roller")
    nb, tb = equiv(prof, "ball")
    assert abs(nr - 1066.7) < 0.5 and abs(nb - 1066.7) < 0.5, (nr, nb)
    assert abs(tr - 0.6151) < 0.002 and abs(tb - 0.5935) < 0.002, (tr, tb)
    r = life(prof, "roller", 122.0, 5.581, 1100.0, 1100.0)
    assert abs(r["L10h"] / 7.0e5 - 1) < 0.05, r["L10h"]
    assert r["ok"] and rev(prof).startswith("robot_std:")
    thin = life(prof, "ball", 19.5, 5.581, 1100.0, 1100.0)          # 61819 — не проходит
    assert not thin["ok"], thin
    assert life(prof, "ball", 19.5, 5.581, 1100.0, 1100.0)["L10h"] < 2000
    return True
