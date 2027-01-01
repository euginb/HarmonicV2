"""Калькулятор волнового редуктора ПТК: кинематика, профиль венца, реализуемость.

Схема (Д-11, Д-31): генератор волн — вход, венец с z впадинами неподвижен, сепаратор
с n телами — выход; u = n = z − 1, для заданного u — z = u + 1 (egm/calc_vptc.py:
zg = i + 1, zsh = i). 4 ряда 0/90/180/270° (Д-08). Отверстия венца — крепёж и
технологические базы (Д-16), пакет сквозной, фаза ряда — поворот сверловки (Д-19).

Порядок расчёта (Д-38): u, D_ш, a_ω → R_Σ — наименьший без подреза вершины зуба, с
перемычкой сепаратора и D_г ≥ Dgen_min → профиль по (6) Янгулова → D_В, α max →
отверстия, D. Обозначения — Д-37. Параметры — specs/ptk_input.yaml (INS-10);
значения по умолчанию в dataclass — только для self_test() (Д-79).
"""
import copy
import hashlib
import yaml
from pathlib import Path as _Path
import json
import math
from dataclasses import asdict, dataclass, field, fields, replace
from fractions import Fraction

from egm import (bearings, duty, fea, materials, ptk_force, ptk_join, ptk_parts, ptk_profile,
                  ptk_rim18)

SEP_K = 1.1    # полутолщина кольца сепаратора / a_ω (egm/calc_vptc.py: hc = 2.2·e)
GEN_TYPES = ("bearing", "eccentric", "rim")   # Д-42; CP-96: rim — малый подшипник + обод .18


@dataclass
class PtkLimits:
    d_out_max: float = 110.0      # D max — наружный Ø редуктора, мм (Д-08); None — без предела (Д-43)
    wall_min: float = 4.0         # стенка впадины–отверстие и отверстие–D, мм; у тела — своя
    a_k: float = 0.2              # a_ω = a_k·D_ш, если у тела нет a_w (calc_vptc.py: 0.2)
    r_tip_min: float = 0.05       # наименьший радиус вершины зуба венца, мм
    sep_web_min: float = 1.0      # наименьшая перемычка сепаратора между пазами, мм
    shaft_d_min: float = 6.0      # Ø входного вала в эксцентрике, мм (Д-40)
    ecc_wall_min: float = 1.0     # стенка эксцентрика: d подш. ≥ shaft_d_min + 2(a_ω + ecc_wall_min)
    d_bc_step: float = 0.1        # округление вверх D_отв, мм (Д-35)
    d_out_step: float = 1.0       # округление вверх D, мм (Д-35)
    row_gap: float = 1.0          # осевой зазор (шайба) между рядами, мм
    rows: int = 4
    row_phases: tuple = (0, 90, 180, 270)   # фазы эксцентриков рядов, град (Д-19)
    u_list: tuple = (10, 16, 20, 25, 32, 40, 50, 63)
    u_range: tuple = ()           # CP-103 (A-5): [u_min, u_max] явно; () — края u_list (Д-119)

    # Д-119: границы одноступенчатого диапазона не задаются в ptk_input.yaml, а берутся
    # из u_list — первый и последний элементы. В хэш ID не входят (заменяли u_min/u_max).
    @property
    def u_min(self) -> int:
        """Нижняя граница одноступенчатого u — первый элемент u_list (Д-08)."""
        return int(self.u_range[0]) if self.u_range else int(self.u_list[0])

    @property
    def u_max(self) -> int:
        """Верхняя граница — последний элемент u_list; u > u_max — две ступени (Д-11)."""
        return int(self.u_range[-1]) if self.u_range else int(self.u_list[-1])
    E_mod: float = 210000.0       # модуль упругости тел, венца, колец подшипника, МПа (Д-41)
    nu: float = 0.3               # коэффициент Пуассона
    sigma_H_line: float = 2500.0  # допускаемое σ_H, линейный контакт (ролик), МПа (OQ-08)
    sigma_H_point: float = 3000.0  # допускаемое σ_H, точечный контакт (шарик), МПа (OQ-08)
    s0_brg: float = 1.0           # запас статической грузоподъёмности подшипника, C0/P0
    duty: str = ""                # Д-201: профиль режима (specs/duty.yaml), пусто — без ресурса
    life_k: float = 1.0           # Д-246: запас ресурса сверх L_req (L_req·life_k); вариант u_calc[u][M_req] может задать
    s0_peak: float = 1.5          # Д-201: запас по C0 при M_req
    s0_em: float = 1.0            # Д-201: запас по C0 при аварийном M_em = k_em·M_req
    rim_bow_max: float = 0.005    # Д-198/OQ-72: прогиб дорожки .18B вдоль тела, мм; 0.5·бомбина
    rim_brg_b_max_k: float = 1.0  # Д-203: B подшипника <= k·b обода (полная опора кольца)
    rim_brg_b_over: float = 2.0   # Д-203: допуск свеса кольца за обод, мм (по 1 на сторону)
    rim_brg_b_mode: str = "strict"   # Д-203/Д-205: как в ptk_input.yaml; penalty — C_eff и предупреждение
    l_ld_max: float = 3.0         # Д-212 (R-6): поиск l (Д-208) не длиннее l_ld_max·d; в ID не входит
    sep_sigma_m1: float = 509.0   # σ₋₁ материала сепаратора, МПа (40Х, materials.yaml; CP-94)
    sep_K: float = 2.0            # концентрация напряжений в углах окон сепаратора (OQ-44)
    sep_S: float = 2.5            # запас многоцикловой усталости перемычки (OQ-44)
    sep_sigma_Hlim: float = 1056.0  # CP-103: σ_Hlim при sep_grade = "" (запасной путь), МПа
    sep_S_H: float = 1.2          # CP-103 (Д-126): запас контактной выносливости
    sep_Z_N: float = 1.0          # CP-103: коэффициент долговечности
    sep_K_depth: float = 2.0      # CP-103: концентрация на границе слоя (OQ-44); CP-112: null —
                                  #   считается из sep_r_corner по затуханию (r/(r+δ))²
    sep_r_corner: float = 0.3     # CP-112: радиус скругления углов окон, мм — затухание K_δ (OQ-44)
    sep_l_scan_min: float = 4.0   # CP-116: скан длины тела при выборе из каталога — сетка, мм
    sep_l_scan_max: float = 40.0  #   (Д-127); в таблицу идут l_опт и наибольший M_sep
    sep_l_scan_step: float = 0.5
    sep_case_k: float = 3.0       # CP-103: слой держит контакт при δ >= k·z_t (OQ-49)
    sep_k_edge: float = 1.2       # рост σ_H у кромки стенки окна — кромочный контакт (OQ-44)
    # CP-102 (Д-125): материал сепаратора — марка materials.yaml и её состояние
    # ("38Х2МЮА" + "nitr" -> ссылка "38Х2МЮА:nitr"). Пусто — σ₋₁ и [σ_H] берутся из
    # sep_sigma_m1 / sep_sigma_H, как до CP-102. Вариант u_calc может задать перечень materials.
    sep_grade: str = ""          # марка сепаратора; "" — числа sep_sigma_* из limits
    sep_state: str = ""          # состояние марки (materials.yaml → states)
    sep_band_t: float = 0.0       # радиальная толщина поясов сепаратора, мм; 0 — = стенка (CP-98, OQ-46)
    sep_band_gap: float = 0.2     # зазор утолщённого пояса до dвн шайбы .05, мм (CP-98)
    sep_asm_gap: float = None     # CP-134 (Д-150): радиальный зазор ввода сепаратора и узла
    # генератора, мм; None — коридор не проверяется
    sep_z_n: tuple = (8, 12, 16, 20, 24)   # CP-146 (Д-286, Д-294): ряд N зубьев .02D; в ID не входит
    sep_z_h: float = 6.0                   # высота зуба .02D, мм (как ring_z_h)
    sep_z_dr_min: float = 5.0              # наименьший пояс контакта Δr удлинения, мм (Д-282 п. 3)
    sep_z_web: float = 3.0                 # CP-151 (Д-294): h_web под впадинами, мм; L_z = z_h + h_web
    s09_ax: float = 0.3                    # Д-295: осевой люфт .09 (кольца + подшипник 618) для g2, мм
    nut_D: float = 0.0                     # Д-296: Ø гайки пакета эксцентриков (ГОСТ 11871); 0 — не задан
    M_min: float = 0.0            # требуемый выходной момент, Н·м; 0 — не проверяется (Д-41)
    # CP-99, Д-123: таблица расчёта по u — {u: {M_req: {параметры варианта}}}. Пустая внутренняя
    # таблица — прямая постановка; ключ внутренней — целевой момент M_req, Н·м. Состав ключей u
    # задаёт u_list. В ID не входят; в хэш попадают только dR, hb и band_fill (geom.*).
    u_calc: dict = field(default_factory=dict)
    u_def: dict = field(default_factory=dict)   # CP-101: {u: параметры} — слои ALL.ALL + u.ALL
    r_step: float = 1.0           # CP-95: шаг подъёма R_Σ по умолчанию, мм (вариант может задать свой)
    r_up_max: float = 40.0        # CP-95: наибольший подъём R_Σ над R_Σ min по умолчанию, мм
    # CP-95b: добавка к шагу ряда — высота пояса сепаратора, мм; перебор под M_req (в ID — hb)
    band_h_list: tuple = (0.0, 2.0, 4.0, 6.0, 8.0)
    gen_types: tuple = ("bearing", "eccentric")   # генераторы для расчёта (Д-42)
    dgen_step: float = 0.1        # округление вверх D_г эксцентрика и обода, мм (Д-42)
    rim_t_min: float = 2.0        # CP-96: наименьшая радиальная толщина обода .18, мм
    rim_dfl_k: float = 0.05       # CP-96: допускаемая овализация обода / a_ω (OQ-48)
    rim_k_ov: float = 0.0068      # CP-96: δ = k·P·r³/(E·I), 2-я гармоника нагрузки (OQ-48)
    rim_fit_k: float = 0.0004     # CP-96: натяг обода на наружное кольцо, δ/D
    rim_sigma_fit: float = 300.0  # CP-96: допускаемое σθ обода от натяга, МПа (OQ-48)
    ring_ov_mode: str = "free"    # CP-130 (Д-140): овализация венца .01 — free | pack | off
    ring_k_w: float = 0.05        # CP-130: допустимый прогиб венца / a_ω (OQ-51, оценка до МКЭ)
    ring_harm: int = 12           # CP-130: гармоник ряда Фурье кольца (m = 2…ring_harm)
    ring_teeth: int = 8           # CP-136 (Д-152, Д-176): торцевых зубьев венец–крышка (торец
                                  #   ряда 1); mono: держат m, если N не делит 2m; 0 — без опоры; не в ID
    ring_kappa: float = 1.0       # CP-139 1b (Д-171): сдвиг толстого кольца, k_m; 0 — тонкая теория
    ring_twist: float = 0.0       # CP-139 (Д-259): кручение оболочки в mono_infl калькулятора (0 —
                                  #   Власов, как до приёмки K-mono; 1 — после приёмки, решение З); не в ID
    ring_twist_fea: float = 1.0   # CP-139 (Д-259): то же для эталона rows_w (K-mono, эталон с кручением); не в ID
    ring_tw_edge: float = 0.0     # CP-139 (Д-263): поправка Сен-Венана к T_m калькулятора (0.63) — вводится вместе
                                  #   с ring_twist = 1 (решение З); не в ID
    ring_tw_edge_fea: float = 0.63  # CP-139 (Д-263): то же для эталона rows_w (K-mono); не в ID
    ring_joint: str = "bolts"     # CP-136b (Д-178): bolts — венцы на крепеже (стопка, шайбы .05);
                                  #   mono — монолит (Д-151), момент через торцевые зубья (Д-152)
    ring_t_min: float = 9.55      # CP-136b (Д-151): наименьшая стенка монолита (D - D_В)/2, мм
    ring_z_h: float = 6.0         # CP-136b (Д-152, Д-189): высота зуба венца за торец A (смятие), мм
    ring_z_b: float = 20.0        #   окружная ширина зуба венца на r_m (срез, изгиб), мм
    ring_z_c_in: float = 1.0      #   Д-189: пояс контакта от D_В/2 + c_in (фаска над профилем), мм
    ring_z_c_out: float = 1.0     #   Д-189: … до D/2 − c_out (фаска наружного Ø), мм
    ring_z_sig: float = 100.0     #   [σ_см] грани, МПа (крышка 40Х 28…32 HRC, реверс; OQ-64)
    ring_z_tau: float = 60.0      #   [τ] зуба, МПа (OQ-64)
    ring_z_K: float = 2.0         #   неравномерность по зубьям (посадка 0…5 мкм, шаг ≤ 5 мкм)
    ring_z_ch: float = 0.5        #   CP-135 (Д-267): потеря рабочей высоты грани (фаска зуба + кромка кармана), мм; h_c = z_h − ch
    ring_z_gap: float = 0.0       #   CP-135 (Д-267): окружной зазор кармана .07A на сторону, мм; L_so = 2πr_m/N − b − 2·gap
    ring_z_sig_st: float = 400.0  #   статика при k_em·M: [σ_см] грани, МПа (40Х 28…32 HRC, оценка OQ-64)
    ring_z_tau_st: float = 220.0  #   статика: [τ], МПа (оценка OQ-64)
    ring_z_rf: float = 0.5        #   радиус галтели основания зуба, мм — технологическое требование (Д-271: чертёж не задаёт; < 0.5 — K не покрывает, Д-268)
    ring_z_seq_st: float = 400.0  # Д-268: статика k_em·M_b: [σ_eq] основания зуба венца, МПа (оценка OQ-64)
    ring_z_th_warn: float = 0.3   # Д-268: предупреждение σ_θ > ring_z_th_warn·[σ] венца
    ring_z_use_fea: float = 0.8   # Д-268: tooth_use выше — нужен МКЭ сектора 45° (C3D10)
    duty_basis: str = "rated"     # Д-268: база duty — rated: M строки | req: max(M, M_req)
    ring_d_keep: float = 2.0      # CP-136d (Д-180): не точить наружный Ø, если d_out_max − D ≤ этого,
                                  #   мм (черновой 1 мм на сторону) — бесплатный запас; не в ID
    ring_grade: str = ""          # CP-130: марка венца (σ₋₁ ядра из materials.yaml); "" — ниже
    ring_sigma_m1: float = 509.0  # CP-130: σ₋₁ венца, МПа, при пустом ring_grade (40Х)
    ring_K: float = 2.0           # CP-130: концентрация (отверстия у нейтрали, зубья) — сверить
    ring_S: float = 2.5           # CP-130: запас многоцикловой усталости венца
    fea_apply: bool = False       # CP-139 (Д-155): применять поправки C из fea/; не в ID
    fea_dir: str = "fea"          # CP-139: каталог прогонов МКЭ от корня репозитория
    fea_c_dead: float = 0.005     # Д-266: C > 1 (МКЭ податливее) — поправка при C − 1 > fea_c_dead
    fea_c_dead_lo: float = 0.02   # Д-266: C < 1 (поправка поднимает M) — только при 1 − C > fea_c_dead_lo
    groove_f: float = 0.52        # жёлоб под шарик на эксцентрике: r = groove_f·D_ш, > 0.5 (Д-45)
    sep_gap: float = 0.05         # зазор тела в окне сепаратора, мм (Д-46)
    rho: float = 7850.0           # плотность стали эксцентрика, тел, колец, кг/м³
    brg_mass_k: float = 0.35      # масса подшипника / сплошное кольцо D×d×B, если нет bearings.m
    shaft_key_b: float = 2.0      # шпонка вала: ширина паза b, мм (DIN 6885 A — сверить)
    shaft_key_t2: float = 1.0     # глубина паза в ступице t2, мм
    key_angle: float = 45.0       # паз ряда 1 от эксцентриситета, град; ряд k: key_angle − φk
    bal_wall: float = 1.0         # стенка у отверстий балансировки, мм
    bal_n_max: int = 3            # наибольшее число отверстий балансировки
    bal_d_min: float = 1.0        # Ø отверстий балансировки: от, мм
    bal_d_step: float = 0.1       # шаг Ø (сверло), мм
    spacer_gap: float = 0.5       # зазор dвн шайбы .05 над DВ венца, мм; не в хэше ID (Д-53)


@dataclass
class RingHoles:
    bolt: str = "M4"              # ключ таблицы fasteners
    n: int = 8                    # число крепёжных отверстий венца (любое, Д-19)
    pins: int = 2                 # штифтовые отверстия H7 в промежутках между болтами
    pin_d: float = 4.0            # Ø штифта, мм
    head_margin: float = 0.5      # зазор головки болта до кромки/впадин, мм
    web_min: float = 1.0          # мин. перемычка между головками/штифтами, мм
    mu: float = 0.12              # коэффициент трения в стыке венец/корпус
    safety: float = 1.5           # запас удержания момента крепежом


@dataclass
class PtkResult:
    u: int
    roller: str                   # ключ vendor_prices.yaml → rollers
    Drol: float                   # D_ш
    id: str = ""
    n: int = 0                    # тел в ряду
    z: int = 0                    # впадин венца
    a_w: float = 0.0              # a_ω
    R_sum: float = 0.0            # R_Σ
    R_by: str = ""                # что задало R_Σ: подрез | сепаратор | генератор
    Dgen: float = 0.0             # D_г
    bearing: str = ""             # подшипник генератора, ключ vendor_prices.yaml → bearings (Д-40)
    gen: str = "bearing"          # тип генератора: bearing | eccentric (Д-42)
    d_root: float = 0.0           # D_В
    d_tip: float = 0.0            # D_верш
    alpha_max: float = 0.0        # α max, град
    r_tip: float = 0.0            # радиус вершины зуба венца, мм
    sep_web: float = 0.0          # перемычка сепаратора, мм
    holes: str = ""
    mount: str = ""
    d_bc: float = 0.0             # D_отв
    d_out: float = 0.0            # D
    width: float = 0.0            # B
    Drol_max: float = 0.0
    t_hold: float = 0.0
    M_H: float = 0.0              # допускаемый момент по Герцу, Н·м (Д-41)
    M_B: float = 0.0              # то же по C0 подшипника, Н·м
    M_sep: float = 0.0            # предел по сепаратору, Н·м (CP-94, Д-116)
    M_ov: float = 0.0             # CP-130: предел по овализации венца .01, Н·м (Д-140)
    M_row: float = 0.0            # референс: предел одного ряда окон, Н·м (CP-98, Д-118)
    k_sep: float = 0.0            # CP-116: сила тела на окно / момент ряда, 1/мм
    sep_t: float = 0.0            # CP-118: стенка сепаратора t = 2·SEP_K·a_ω, мм
    M: float = 0.0                # допускаемый выходной момент, Н·м
    M_by: str = ""                # что ограничивает M: контакт | подшипник | крепление | сепаратор
    M_req: float = 0.0            # CP-95: требуемый момент для u, Н·м; 0 — прямая постановка
    dR: float = 0.0              # CP-95: подъём R_Σ над R_Σ min, мм (у bearing — больший подшипник)
    hb: float = 0.0               # CP-95b: добавка высоты пояса к шагу ряда, мм
    band_fill: bool = False       # CP-95b: пояс сепаратора утолщён до t_max
    sep_mat: dict = field(default_factory=dict)   # CP-102: материал сепаратора (в хэше ID)
    sep_why: str = ""             # причина M_sep: механизм, напряжения, [σ] (CP-94)
    sep_l_req: float = 0.0        # CP-116: наименьшая длина тела того же Ø, при которой сепаратор
                                  #   держит M_req категории, мм (Д-127)
    sep_M_cap: float = 0.0        # CP-116: M_sep в пределах M_req (не выше цели категории), Н·м
    M_body_gen: float = 0.0       # предел тела по контакту с генератором, Н·м (CP-98)
    M_body_ring: float = 0.0      # то же с венцом, Н·м
    M_body_win: float = 0.0       # то же со стороной окна сепаратора, Н·м
    M_by_body: str = ""           # первый контакт тела: генератор | венец | окно
    ring_variants: int = 0
    phasing: list = field(default_factory=list)
    parts: list = field(default_factory=list)
    geom: dict = field(default_factory=dict)
    ok: bool = False
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    tech: list = field(default_factory=list)      # коды TECH (Д-45)
    excluded: str = ""                            # код TECH, по которому исключено из SPEC-10
    sep: dict = field(default_factory=dict)       # сепаратор .02 (Д-46)
    sep_chk: dict = field(default_factory=dict)   # проверка сепаратора при M (CP-94)
    ecc: dict = field(default_factory=dict)       # эксцентрик .03 (Д-46)
    spacer: dict = field(default_factory=dict)    # шайбы .05 (Д-53)
    rim: dict = field(default_factory=dict)       # обод .18 при gen = rim (CP-96)
    ring_ov: dict = field(default_factory=dict)   # CP-130: овализация венца .01 (Д-140)
    joint: dict = field(default_factory=dict)     # CP-136b (Д-178): торцевые зубья венец–крышка
    fea: dict = field(default_factory=dict)       # CP-139 (Д-155): МКЭ-метки пределов
    route: dict = field(default_factory=dict)     # CP-141 (Д-161): высота .01 против ресурса
    life: dict = field(default_factory=dict)      # Д-201/Д-202: ресурс подшипника — справочно
    calib_rev: str = ""                           # CP-139: ревизия калибровки (fea/*/result.yaml)


def _load(cls, d):
    names = {f.name for f in fields(cls)}
    data = {k: v for k, v in d.items() if not k.startswith("_")}
    unknown = sorted(set(data) - names)
    if unknown:
        raise ValueError(f"{cls.__name__}: неизвестные параметры {unknown}")
    return cls(**{k: tuple(v) if isinstance(v, list) else v for k, v in data.items()})


# CP-101 (Д-124): параметры слоя u_calc → u → ALL → M_req
NUM_KEYS = ("r_step", "r_up_max", "band_h_list")          # перебор
LIST_KEYS = ("mounts", "rollers", "gen_types", "materials")   # перечни (пустой — без ограничения)
VARIANT_KEYS = NUM_KEYS + LIST_KEYS + ("life_k",)     # Д-246: запас ресурса — опция варианта
VARIANT_RESERVED = ()                         # зарезервировано на доработку


def _parse_params(where, prm):
    """CP-101 (Д-124): параметры слоя u_calc — проверка и нормализация.

    Проверяются только заданные ключи: перебор (r_step, r_up_max, band_h_list) и перечни
    (mounts, rollers, gen_types, materials). Пустой список перечня — без ограничения (все).
    Имена материалов проверяются в load_config по materials.yaml (CP-102, CP-103)."""
    if prm is None:
        return {}
    if not isinstance(prm, dict):
        raise ValueError(f"{where}: нужна таблица параметров {{ключ: значение}}, получено "
                         f"{type(prm).__name__}")
    bad = sorted(set(prm) - set(VARIANT_KEYS) - set(VARIANT_RESERVED))
    if bad:
        raise ValueError(f"{where}: неизвестные параметры {bad}; допустимы {list(VARIANT_KEYS)}")
    res = sorted(set(prm) & set(VARIANT_RESERVED))
    if res:
        raise ValueError(f"{where}: {res} зарезервированы на дальнейшие доработки — пока не "
                         f"принимаются (CP-101)")
    out = {}
    if "r_step" in prm:
        v = float(prm["r_step"])
        if not v > 0:
            raise ValueError(f"{where}.r_step: шаг подъёма R_Σ должен быть > 0, мм")
        out["r_step"] = v
    if "r_up_max" in prm:
        v = float(prm["r_up_max"])
        if v < 0:
            raise ValueError(f"{where}.r_up_max: наибольший подъём R_Σ должен быть ≥ 0, мм")
        out["r_up_max"] = v
    if "band_h_list" in prm:
        hb = tuple(float(x) for x in prm["band_h_list"])
        if not hb or list(hb) != sorted(hb) or hb[0] < 0:
            raise ValueError(f"{where}.band_h_list: высоты пояса по возрастанию и ≥ 0, мм")
        out["band_h_list"] = hb
    if "life_k" in prm:
        v = float(prm["life_k"])
        if not v >= 1.0:
            raise ValueError(f"{where}.life_k: запас ресурса сверх L_req должен быть ≥ 1")
        out["life_k"] = v
    for k, allowed, note in (("mounts", None, "ring_mounts"),
                             ("rollers", None, "vendor_prices.yaml → rollers"),
                             ("gen_types", GEN_TYPES, "типы генератора (Д-42)"),
                             ("materials", None, "materials.yaml (марка:состояние, CP-102)")):
        if k not in prm or prm[k] is None:
            continue
        v = prm[k]
        if isinstance(v, str) or not isinstance(v, (list, tuple)):
            raise ValueError(f"{where}.{k}: нужен список, получено {type(v).__name__}; "
                             f"пустой список — без ограничения")
        lst = tuple(str(x) for x in v)
        if allowed is not None:
            badl = [x for x in lst if x not in allowed]
            if badl:
                raise ValueError(f"{where}.{k}: {badl} — допустимы {list(allowed)}")
        out[k] = lst
    return out


def _all_layer(where, v):
    """CP-101: слой ALL — {ALL: {параметры}}; возвращает параметры слоя ({} — не задан)."""
    if v is None:
        return {}
    if not isinstance(v, dict):
        raise ValueError(f"{where}: нужна таблица {{ALL: {{параметры}}}} или {{параметры}}, "
                         f"получено {type(v).__name__}")
    if "ALL" in v:                                    # полный вид: {ALL: {параметры}}
        extra = sorted(set(v) - {"ALL"})
        if extra:
            raise ValueError(f"{where}: под ALL допустим только ключ ALL — параметры по умолчанию "
                             f"для всех элементов уровня; найдено {extra}")
        return v["ALL"]
    return v                                          # сокращённый вид: {параметры}


def _merge(*layers):
    """CP-101: слои параметров — следующий перекрывает предыдущий, список заменяется целиком."""
    out = {}
    for l in layers:
        out.update({k: v for k, v in (l or {}).items() if v is not None})
    return out


def _parse_u_calc(raw):
    """CP-99/CP-101 (Д-123, Д-124): таблица расчёта по u -> (u_calc, u_def, u_list).

    {ALL: {ALL: параметры}, u: {ALL: параметры, M_req: параметры}}. Слои: ALL.ALL — для всех u и
    вариантов, u.ALL — для всех вариантов этого u, вариант — для себя (перекрывает, список
    заменяется целиком). Пустая таблица вариантов (или только ALL) — прямая постановка для u.
    Состав ключей u, кроме ALL, задаёт u_list и границы диапазона (Д-119)."""
    if not isinstance(raw, dict) or not raw:
        raise ValueError("limits.u_calc: нужна таблица {u: {M_req: {параметры}}} — состав ключей u "
                         "задаёт таблицу SPEC-10 и u_min…u_max (CP-99, Д-123)")
    base = _parse_params("limits.u_calc.ALL.ALL", _all_layer("limits.u_calc.ALL", raw.get("ALL")))
    out, udef = {}, {}
    for k_u, var in raw.items():
        if k_u == "ALL":
            continue
        try:
            u = int(k_u)
        except (TypeError, ValueError):
            raise ValueError(f"limits.u_calc: ключ {k_u!r} — нужен u (целое) или ALL")
        if u in out:
            raise ValueError(f"limits.u_calc: u = {k_u} задан дважды")
        if u < 2:
            raise ValueError(f"limits.u_calc[{u}]: u < 2 — вне одноступенчатого диапазона (Д-08)")
        if var is None:
            var = {}
        if not isinstance(var, dict):
            raise ValueError(f"limits.u_calc[{u}]: нужно {{M_req: {{параметры}}}}, получено "
                             f"{type(var).__name__}")
        u_all = _parse_params(f"limits.u_calc[{u}].ALL",
                              _all_layer(f"limits.u_calc[{u}]", var.get("ALL")))
        udef[u] = _merge(base, u_all)
        vs = {}
        for k_m, prm in var.items():
            if k_m == "ALL":
                continue
            m = float(k_m)
            if not m > 0:
                raise ValueError(f"limits.u_calc[{u}]: M_req = {k_m} — нужен > 0, Н·м")
            if m in vs:
                raise ValueError(f"limits.u_calc[{u}]: M_req = {m:g} задан дважды")
            vs[m] = _merge(udef[u], _parse_params(f"limits.u_calc[{u}][{m:g}]", prm))
        out[u] = vs
    if not out:
        raise ValueError("limits.u_calc: нет ни одного u — ALL задаёт только параметры по умолчанию; "
                         "нужен хотя бы один u (CP-99, Д-123)")
    return out, udef, tuple(sorted(out))


def u_params(lim):
    """CP-101: все слои параметров u_calc — [(где, параметры)]; проверки и справка."""
    out = [(f"u_calc[{u}].ALL", lim.u_def.get(u, {})) for u in lim.u_list]
    out += [(f"u_calc[{u}][{m:g}]", prm) for u in lim.u_list
            for m, prm in sorted((lim.u_calc.get(u) or {}).items())]
    return out


def _scope(prm, rollers, mounts, lim, where):
    """CP-101: эффективные перечни тел качения, креплений и типов генератора для слоя.

    Пустой или отсутствующий список — без ограничения (все). Неизвестное имя — ошибка: это
    опечатка в конфиге, а не «нет такого варианта». Пустой результат — тоже ошибка, чтобы u не
    выпал из таблицы молча."""
    rl = prm.get("rollers") or ()
    bad = [k for k in rl if k not in rollers]
    if bad:
        have = sorted(k for k in rollers if not k.startswith("_"))
        raise ValueError(f"{where}.rollers: {bad} нет в vendor_prices.yaml → rollers (есть {have})")
    mt = prm.get("mounts") or ()
    bad = [k for k in mt if k not in mounts]
    if bad:
        raise ValueError(f"{where}.mounts: {bad} нет в ring_mounts (есть {list(mounts)})")
    rs = {k: v for k, v in rollers.items() if not k.startswith("_") and (not rl or k in rl)}
    ms = {k: v for k, v in mounts.items() if not mt or k in mt}
    gs = tuple(prm.get("gen_types") or lim.gen_types)
    if not rs or not ms or not gs:
        raise ValueError(f"{where}: после ограничения перечней не осталось вариантов расчёта "
                         f"(тел {len(rs)}, креплений {len(ms)}, генераторов {len(gs)}) — "
                         f"проверьте mounts / rollers / gen_types (CP-101)")
    if getattr(lim, "ring_joint", "bolts") == "mono":   # CP-136b: крепёж не участвует —
        ms = {joint_code(lim): next(iter(ms.values()))}  # одна строка вместо строки на крепление
    return rs, ms, gs


def _variant_limits(lim, params):
    """CP-99: пределы перебора варианта — только числовые ключи (r_step, r_up_max, band_h_list)."""
    kw = {k: params[k] for k in NUM_KEYS if k in params}
    if "life_k" in params:                            # Д-246: запас ресурса сверх L_req
        kw["life_k"] = float(params["life_k"])
    return replace(lim, **kw) if kw else lim


# CP-110 (A-6.1): замечания к входу, которые не привязаны к строке таблицы
CFG_WARN = []


def _dup_warnings(raw):
    """CP-110 (A-6.1): дубли в перечнях u_calc — предупреждение, не ошибка.

    Перечень схлопывается в dict молча, поэтому дубль на расчёт не влияет, но почти всегда
    означает опечатку: одно тело выпало из списка, другое попало дважды. Так 32/400 остался
    без R_D7x20 и не решился при 400 Н·м, хотя 32/700 решился при 718.3 на меньшем габарите."""
    out = []

    def chk(where, prm):
        if not isinstance(prm, dict):
            return
        for k in ("rollers", "mounts", "materials"):
            v = prm.get(k)
            if not isinstance(v, (list, tuple)):
                continue
            seen, d = set(), []
            for x in v:
                if str(x) in seen and str(x) not in d:
                    d.append(str(x))
                seen.add(str(x))
            if d:
                out.append(f"{where}.{k}: дубли {d} — перечень схлопывается; проверьте, "
                           f"не потеряно ли тело/крепление (CP-110, A-6.1)")

    top = raw.get("ALL", {}) if isinstance(raw.get("ALL"), dict) else {}
    chk("limits.u_calc.ALL.ALL", top.get("ALL", top))
    for k_u, var in raw.items():
        if k_u == "ALL" or not isinstance(var, dict):
            continue
        chk(f"limits.u_calc[{k_u}].ALL", var.get("ALL"))
        for k_m, prm in var.items():
            if k_m != "ALL":
                chk(f"limits.u_calc[{k_u}][{k_m}]", prm)
    return out


def mreq_warn(rows):
    """CP-110 (A-6.1): на одном u вариант с меньшим M_req не решён, а с большим решён —
    почти всегда потерянное тело в перечне rollers (или опечатка в самом M_req)."""
    by = {}
    for r in rows:
        if r.get("excluded") or not r.get("M_req"):
            continue
        try:
            mm = float(r["M_req"])
        except (TypeError, ValueError):
            continue
        key = (int(r["u"]), mm)
        ok = bool(r.get("ok")) and float(r.get("M") or 0) + 1e-6 >= mm
        by[key] = by.get(key, False) or ok
    out = []
    for u in sorted({k[0] for k in by}):
        vs = sorted((mm, ok) for (uu, mm), ok in by.items() if uu == u)
        for mm, ok in vs:
            if ok:
                continue
            bigger = [x for x, o in vs if o and x > mm]
            if bigger:
                out.append(f"u_calc[{u}]: M_req {mm:g} не решён, а {bigger[0]:g} решён тем же u — "
                           f"проверьте перечень rollers варианта (CP-110, A-6.1)")
    return out


def load_config(cfg):
    """specs/ptk_input.yaml -> (PtkLimits, {ключ: RingHoles}, fasteners, mount_mode) (Д-33)."""
    fast = {k: v for k, v in cfg["fasteners"].items() if not k.startswith("_")}
    raw = cfg.get("ring_mounts") or {"default": cfg["ring_holes"]}
    mounts = {k: _load(RingHoles, v) for k, v in raw.items() if not k.startswith("_")}
    raw_lim = dict(cfg["limits"])
    for key in ("u_list", "M_req"):                     # CP-99: упразднены, см. limits.u_calc
        if key in raw_lim:
            raise ValueError(f"limits.{key}: устарело — расчёт по u задаётся таблицей limits.u_calc "
                             f"(CP-99, Д-123)")
    if "sep_sigma_H" in raw_lim:                        # CP-103 (Д-126)
        raise ValueError("limits.sep_sigma_H: устарело — допускаемое считается из предела: "
                         "sep_sigma_Hlim (только при пустом sep_grade) и sep_S_H, sep_Z_N (CP-103)")
    if raw_lim.get("u_range"):
        raw_lim["u_range"] = tuple(raw_lim["u_range"])
        if len(raw_lim["u_range"]) != 2 or raw_lim["u_range"][0] >= raw_lim["u_range"][1]:
            raise ValueError("limits.u_range: нужно [u_min, u_max] по возрастанию (CP-103, A-5)")
    lim = _load(PtkLimits, raw_lim)
    lim.u_calc, lim.u_def, lim.u_list = _parse_u_calc(raw_lim.get("u_calc"))   # Д-119: края
    CFG_WARN.clear()                                          # CP-110: дубли в перечнях
    CFG_WARN.extend(_dup_warnings(raw_lim.get("u_calc")))
    bad = [g for g in lim.gen_types if g not in GEN_TYPES]
    if bad or not lim.gen_types:
        raise ValueError(f"limits.gen_types: {list(lim.gen_types)} — допустимы {GEN_TYPES} (Д-42)")
    if lim.ring_ov_mode not in ("free", "pack", "mono", "off"):
        raise ValueError(f"limits.ring_ov_mode = {lim.ring_ov_mode!r}: допустимы free | pack | mono | "
                         f"off (CP-130, CP-136)")
    if lim.ring_teeth < 0:
        raise ValueError("limits.ring_teeth >= 0 (CP-136)")
    if lim.ring_joint not in JOINTS:
        raise ValueError(f"limits.ring_joint = {lim.ring_joint!r}: допустимы {JOINTS} (CP-136b)")
    if lim.ring_joint == "mono" and lim.ring_ov_mode != "mono":
        raise ValueError("limits.ring_joint: mono требует ring_ov_mode: mono (CP-136b, Д-178)")
    if lim.ring_joint == "bolts" and lim.ring_ov_mode == "mono":
        raise ValueError("limits.ring_ov_mode: mono — только при ring_joint: mono (CP-136b, Д-178)")
    if lim.ring_joint == "mono":
        if lim.ring_teeth < 2 or lim.ring_teeth % 2:
            raise ValueError("limits.ring_teeth: чётное ≥ 2 — рез проволокой по диаметру (Д-152)")
        if lim.ring_t_min <= lim.ring_z_c_in + lim.ring_z_c_out:
            raise ValueError("limits.ring_t_min > ring_z_c_in + ring_z_c_out — нет пояса зуба (CP-136b)")
        if lim.ring_z_b < 1.8 * lim.ring_z_h:            # σ_изг/σ_см = 3h²/b² ≤ 0.93
            raise ValueError("limits.ring_z_b ≥ 1.8·ring_z_h — иначе изгиб зуба венца ограничит "
                             "раньше смятия (Д-189)")
    if lim.ring_harm < 2 or lim.ring_k_w <= 0:
        raise ValueError("limits.ring_harm ≥ 2 и ring_k_w > 0 (CP-130)")
    for where, prm in u_params(lim):                    # CP-101: имена креплений — из ring_mounts
        badm = [k for k in (prm.get("mounts") or ()) if k not in mounts]
        if badm:
            raise ValueError(f"limits.{where}.mounts: {badm} нет в ring_mounts (есть {list(mounts)})")
    if lim.groove_f <= 0.5:
        raise ValueError(f"limits.groove_f = {lim.groove_f}: нужно > 0.5 — жёлоб шире шарика (Д-45)")
    if lim.r_step <= 0:
        raise ValueError(f"limits.r_step = {lim.r_step}: шаг подъёма R_Σ должен быть > 0 (CP-95)")
    refs = [lim.sep_grade] if lim.sep_grade else []      # CP-103 (A-1): марки проверяются здесь,
    for _, prm in u_params(lim):                        # а не в середине sweep
        refs += list(prm.get("materials") or ())
    for ref in refs:
        _mat(lim, ref)                                  # ValueError: марки/состояния нет
    return lim, mounts, fast, cfg.get("mount_mode", "first_ok")


def _band(holes, fast, wall):
    """b — от профиля впадин до оси отверстия; столько же от оси до D."""
    f = fast.get(holes.bolt)
    if f is None:
        return wall
    return max(wall + f["d_clear"] / 2, f["dk"] / 2 + holes.head_margin)


def _ceil(x, step):
    """Округление вверх до шага (Д-35)."""
    return round(math.ceil(x / step - 1e-9) * step, 6) if step else x


def _deg(x):
    return round(float(x), 4)


def pin_gaps(holes):
    """Промежутки между болтами под штифты: j = round(i·n/pins); промежуток j —
    между болтами j и j+1 (болт j на угле j·360/n)."""
    if holes.pins <= 0 or holes.n < 1:
        return []
    return sorted({round(i * holes.n / holes.pins) % holes.n for i in range(holes.pins)})


def pattern_order(holes):
    """Порядок N поворотной симметрии сверловки (болты + штифты), шаг σ = 360/N."""
    n = holes.n
    if n < 1:
        return 1
    gaps = set(pin_gaps(holes))
    for m in sorted((m for m in range(1, n + 1) if n % m == 0), reverse=True):
        step = n // m
        if {(g + step) % n for g in gaps} == gaps:
            return m
    return 1


def phasing(z, n_rol, holes, lim):
    """Д-19: сдвиг сверловки венцов при сквозных отверстиях пакета.

    Ряд k — копия ряда 1, повёрнутая на φk. В системе профиля венца сверловка ряда k
    повёрнута на s = (−φk) mod g, g = 360°/НОК(z, N). Равные s — один вариант венца.
    Окна сепаратора ряда k повёрнуты на (−s·z − φk)/n mod (360/n) (Д-46, Д-53, OQ-13)."""
    order = pattern_order(holes)
    mono = getattr(lim, "ring_joint", "bolts") == "mono"   # CP-136b (Д-144): венец — одна деталь, s = 0
    g = Fraction(360, z * order // math.gcd(z, order))
    p = Fraction(360, z)
    q = Fraction(360, max(n_rol, 1))
    phases = [Fraction(str(x)) for x in lim.row_phases]
    base = phases[0] if phases else Fraction(0)
    rows, labels = [], {}
    for k, ph in enumerate(phases):
        phi = (ph - base) % 360
        s = Fraction(0) if mono else (-phi) % g
        var = labels.setdefault(s, chr(ord("A") + len(labels)))
        rows.append({"row": k + 1, "phi": _deg(phi), "delta_p": _deg((phi % p) / p),
                     "s": _deg(s), "cage": _deg(((-s * z - phi) / max(n_rol, 1)) % q),
                     "variant": var})
    return {"z": z, "pitch": _deg(p), "order": order, "g": _deg(g),
            "variants": len(labels), "rows": rows}


def ring(d_root, holes, fast, lim, wall):
    """Отверстия венца (Д-16): D_отв, D, момент удержания, ошибки."""
    err = []
    f = fast.get(holes.bolt)
    band = _band(holes, fast, wall)
    r_bc = _ceil(d_root + 2 * band, lim.d_bc_step) / 2
    pins = f"+{holes.pins}шт Ø{holes.pin_d:g}" if holes.pins else ""
    res = {"d_bc": round(2 * r_bc, 2), "d_out": _ceil(2 * (r_bc + band), lim.d_out_step),
           "t_hold": 0.0, "label": f"{holes.n}×{holes.bolt}{pins}"}
    if f is None:
        return res, [f"крепёж {holes.bolt} отсутствует в таблице fasteners"]
    if holes.n < 1:
        return res, [f"число отверстий венца {holes.n} < 1"]
    n = holes.n
    if n >= 2:
        chord = 2 * r_bc * math.sin(math.pi / n)
        need = max(f["dk"] + holes.web_min, f["d_clear"] + wall)
        if chord < need:
            err.append(f"{holes.n}×{holes.bolt} не помещаются на D_отв {2 * r_bc:.1f}: "
                       f"шаг {chord:.1f} < {need:.1f} мм")
    if holes.pins:
        half = 2 * r_bc * math.sin(math.pi / (2 * n))
        need_p = f["dk"] / 2 + holes.pin_d / 2 + holes.web_min
        if half < need_p:
            err.append(f"штифт Ø{holes.pin_d:g} между болтами не помещается: "
                       f"{half:.1f} < {need_p:.1f} мм")
        if holes.pins > holes.n:
            err.append(f"штифтов {holes.pins} больше, чем промежутков между болтами {holes.n}")
    res["t_hold"] = round(holes.n * f["F_M"] * holes.mu * r_bc, 1)  # кН·мм = Н·м
    return res, err


# Д-80: маркировка. GEOM_REV повышается при смене формул геометрии — меняются все ID.
GEOM_REV = 8                       # Д-42: тип генератора bearing | eccentric в хэше
# Д-125/Д-126 (CP-103): в хэш входит только ссылка на материал сепаратора "марка[:состояние]" —
# она попадает на чертёж .02 (графа 3, ТТ). Числа σ — справка в sep_mat: их уточнение меняет M,
# но не ID; влияние на подбор уже в хэше через dR, hb, band_fill. Номер 8 — один разрыв.
# CP-96: rim — новое значение gen, а gen уже входит в хэш, поэтому rev НЕ повышается (Д-80: номер
# меняют при смене формул геометрии). ID bearing/eccentric остаются, у rim свои — Д-120.
# Д-48: параметры эксцентрика (rho, brg_mass_k, shaft_key_*, key_angle, bal_*) — не в хэше;
# эксцентрик в SPEC-10 предварительный по limits, окончательный — шаг 2 (egm/ptk_design.py)
GEOM_LIMITS = ("a_k", "r_tip_min", "sep_web_min", "shaft_d_min", "ecc_wall_min", "wall_min",
               "row_gap", "rows", "row_phases", "d_bc_step", "d_out_step", "dgen_step",
               "sep_gap")
GEOM_HOLES = ("bolt", "n", "pins", "pin_d", "head_margin")
GEOM_ROLLER = ("type", "d", "l", "a_w", "wall_min")
GEOM_BEARING = ("d", "D", "B")     # Д-40
ROLLER_TYPES = {"roller": "R", "ball": "B"}

# Д-45: технологические ограничения пар тело/генератор/венец — код: (пара, следствие, обоснование)
TECH = {
    "Т1": ("шарик / наружное кольцо подшипника",
           "исключено из результатов SPEC-10",
           "без жёлоба контакт точечный: допускаемая сила на шарик — десятки Н (B_D3, u = 10: "
           "M ≈ 1 Н·м, CP-32); жёлоб на закалённой шлифованной дорожке покупного подшипника "
           "не изготовить"),
    "Т2": ("шарик / эксцентрик",
           "контакт с жёлобом r = groove_f·Dш: k_y = 2/Dш − 1/(groove_f·Dш); Герц в круговом "
           "приближении — оценка",
           "жёлоб точится и шлифуется на эксцентрике .03 (своё изготовление); на чертёж .03 — "
           "радиус и биение жёлоба (CP-28)"),
    "Т3": ("шарик / венец",
           "жёлоба в венце нет: шарик на профиле как на плоскости — обычно ограничивает M",
           "жёлоб по траектории (6) — сферической фрезой (SM-1, ось C) или профильным "
           "электродом ЭЭС; не заложен — OQ-11"),
    "Т4": ("тело / эксцентрик без подшипника",
           "M без проверки по скорости входа; η и износ не считаются",
           "скольжение ≈ ω·Dг/2: твёрдость эксцентрика не ниже тел, смазка; предел скорости — "
           "OQ-10 после калибровки OQ-08"),
    "Т5": ("шарик / обод .18",
           "исключено из результатов SPEC-10",
           "жёлоб на ободе не заложен (CP-96, OQ-48); ролик катится по цилиндру обода"),
}


def _n(v):
    """Нормализация для хэша: 4 и 4.0 — одно значение."""
    if isinstance(v, bool) or v is None or isinstance(v, str):
        return v
    if isinstance(v, (int, float)):
        return round(float(v), 6)
    if isinstance(v, (list, tuple)):
        return [_n(x) for x in v]
    if isinstance(v, dict):
        return {k: _n(x) for k, x in v.items()}
    return v


def _num(x):
    return f"{float(x):g}".replace(".", "_")   # точка занята разделителем детали


_MATS = {}                              # CP-102: кэш materials.yaml для марки сепаратора


def _mats_catalog(mats=None):
    """CP-102: справочник материалов — переданный или specs/materials.yaml (кэш)."""
    if mats is not None:
        return mats
    if not _MATS:
        p = _Path(__file__).resolve().parents[1] / "specs" / "materials.yaml"
        _MATS.update(yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {})
    return _MATS


def _mat(lim, ref="", mats=None):
    """CP-103 (Д-126): материал сепаратора -> {ref, m1_case, m1_core, Hlim_case, Hlim_core,
    depth, src_m1, src_H}. Пределы — materials.yaml; у заданной марки нет σ₋₁ ядра или
    σ_Hlim ядра — ValueError (метка на чертеже не должна расходиться с расчётом). ref = "" —
    запасной путь limits.sep_sigma_m1 / sep_sigma_Hlim без слоя (src = "limits", устарел)."""
    r = str(ref or "")
    if not r:
        m1, H = float(lim.sep_sigma_m1), float(lim.sep_sigma_Hlim)
        return {"ref": "", "m1_case": None, "m1_core": m1, "Hlim_case": None, "Hlim_core": H,
                "depth": 0.0, "src_m1": "limits", "src_H": "limits"}
    p = materials.sep_props(_mats_catalog(mats), r)
    if p is None:
        raise ValueError(f"u_calc.materials: {r!r} — нет такой марки или состояния в "
                         f"specs/materials.yaml (CP-102)")
    c, cs = p["core"], p["case"] or {}
    miss = [k for k, v in (("sigma_m1", c["sigma_m1"]), ("sigma_Hlim | hb", c["sigma_Hlim"]))
            if v is None]
    if p["case"] is not None:
        miss += [f"case.{k}" for k in ("sigma_m1", "sigma_Hlim", "depth") if cs.get(k) is None]
    if miss:
        raise ValueError(f"материал сепаратора {r}: нет {miss} в specs/materials.yaml (CP-103, Д-126)")
    f = lambda x: None if x is None else round(float(x), 6)
    return {"ref": p["ref"], "m1_case": f(cs.get("sigma_m1")), "m1_core": f(c["sigma_m1"]),
            "Hlim_case": f(cs.get("sigma_Hlim")), "Hlim_core": f(c["sigma_Hlim"]),
            "depth": f(p["depth"]), "src_m1": "materials",
            "src_H": "materials" if p["src_Hcore"] == "sigma_Hlim" else p["src_Hcore"]}


def _mat_scope(prm, lim):
    """CP-102: перечень материалов варианта; пусто — марка по умолчанию limits."""
    refs = tuple(str(x) for x in (prm.get("materials") or ()) if str(x).strip())
    if refs:
        return refs
    d = f"{lim.sep_grade}:{lim.sep_state}" if lim.sep_state else lim.sep_grade
    return (d if lim.sep_grade else "",)


def roller_code(rol):
    t = ROLLER_TYPES.get(rol.get("type"), "X")
    if t == "B":
        return f"B{_num(rol['d'])}"
    return f"{t}{_num(rol['d'])}X{_num(rol.get('l', rol['d']))}"


def holes_code(holes):
    return f"{holes.n}{holes.bolt}" + (f"P{holes.pins}" if holes.pins else "")


JOINTS = ("bolts", "mono")                 # CP-136b (Д-178)
RING_BY = ("венец (овализация)", "зубья венца")   # пределы, зависящие от D венца (CP-142)


def joint_code(lim):
    """CP-136b (Д-178): код соединения в ID вместо holes_code — MT<N>: монолит, N торцевых
    зубьев (стопка на зубьях Д-153 получит ST<N>)."""
    return f"MT{int(lim.ring_teeth)}"


def teeth(d_root, d_out, u, lim):
    """CP-136b (Д-152, Д-178), Д-189: пропускная способность зубьев венца в карманах .07A.

    Зубья — выступы венца высотой ring_z_h за торец A, впадины между ними на всю стенку
    (вне дорожки ряда 1); карманы крышки открыты наружу. Пояс контакта граней — вся стенка
    без фасок: r_in = D_В/2 + c_in … r_out = D/2 − c_out.
    Пояс зуба r_in = D_В/2 + ring_z_c_in … r_out = D/2 - ring_z_c_out, Δr = r_out - r_in;
    грань смятия A = ring_z_h·Δr, срез — ring_z_b·Δr. Через зубья идёт M_R = M·(u+1)/u
    (Д-152), сила зуба F = K·M_R/(N·r_m). M_z — предел выходного M, Н·м (= t_hold)."""
    N = int(lim.ring_teeth)
    r_in, r_out = d_root / 2 + lim.ring_z_c_in, d_out / 2 - lim.ring_z_c_out
    dr = r_out - r_in
    out = {"N": N, "r_in": round(r_in, 3), "r_out": round(r_out, 3), "dr": round(dr, 3)}
    if N < 1 or dr <= 0:
        return {**out, "A": 0.0, "M_c": 0.0, "M_t": 0.0, "M_z": 0.0, "by": "нет пояса"}
    rm, k = (r_in + r_out) / 2, u / (u + 1)
    hc = lim.ring_z_h - lim.ring_z_ch                       # Д-267: рабочая высота грани
    lso = 2 * math.pi * rm / N - lim.ring_z_b - 2 * lim.ring_z_gap   # дуга перемычки .07A по дну кармана
    if hc <= 0 or lso <= 0:
        return {**out, "A": 0.0, "M_c": 0.0, "M_t": 0.0, "M_so": 0.0, "M_z": 0.0, "M_z_st": 0.0,
                "by": "нет грани/перемычки"}
    c = N * rm * dr / lim.ring_z_K * k / 1000
    Mc, Mt, Ms = c * hc * lim.ring_z_sig, c * lim.ring_z_b * lim.ring_z_tau, c * lso * lim.ring_z_tau
    M, by = min((Mc, "смятие"), (Mt, "срез зуба"), (Ms, "срез перемычки .07A"))
    gq = math.sqrt((3 * lim.ring_z_h / lim.ring_z_b ** 2) ** 2 + 3 / lim.ring_z_b ** 2)   # σ_eq·Δr/KF (Д-268)
    Mst = c * min(hc * lim.ring_z_sig_st, min(lim.ring_z_b, lso) * lim.ring_z_tau_st,
                  lim.ring_z_seq_st / gq)                   # Д-268: + основание; сравнивать с k_em·M_b
    fl = lambda x: math.floor(10 * x) / 10
    return {**out, "rm": round(rm, 3), "hc": round(hc, 2), "lso": round(lso, 2),
            "A": round(hc * dr, 2), "M_c": fl(Mc), "M_t": fl(Mt), "M_so": fl(Ms),
            "M_z": fl(M), "M_z_st": fl(Mst), "by": by}


TOOTH_BH = 1.8          # CP-135 (Д-181): конструктивно b_осн ≥ 1.8·h
RING_Z_CH_CALC = 0.5            # Д-269: фаска, для которой посчитан CP-135 (TECH-10 §5а); > 0.5 — расчёт не проводился
TOOTH_AX = 0.2          # как ptk_layout.tooth_ax: зазор зуба по торцу кармана .07A, мм
TOOTH_FLOOR = 3.0       # как ptk_layout.tooth_floor: донышко кармана .07A, мм


def _duty_tooth(lim, kind):
    """Д-268: duty для зубьев — t_eq (доля M_b, как колонка SPEC-10 «T_eq»), f_d, k_em из профиля lim.duty.

    Без профиля (lim.duty пусто) — все None: уровни как до Д-268. t_eq — доля M_req/M_ref
    (duty.equiv, p = 3 шарик / 10/3 ролик); T_eq [Н·м] = t_eq·M_b, f_d — коэффициент к рабочему
    моменту (рывки), пик = k_em·M_b (k_em = аварийный момент / M_req, specs/duty.yaml)."""
    if not lim.duty:
        return {"t_eq": None, "f_d": None, "k_em": None}
    prof = duty.load(lim.duty)
    _, t_eq = duty.equiv(prof, kind)
    return {"t_eq": round(t_eq, 4), "f_d": prof.get("f_d"), "k_em": prof.get("k_em")}


def tooth_check(joint, M, u, lim, tA=None, sig_al=None, T_eq=None, f_d=None, k_em=None, M_b=None):
    """CP-135 (Д-181, Д-267): проверка торцевых зубьев венца и перемычки крышки .07A при моменте M.

    Уровень 1 (усталость/фреттинг): M_f = max(M, f_d·T_eq), пределы ring_z_sig (100 МПа) / ring_z_tau (60 МПа);
      T_eq — Н·м (= t_eq·M_b, Д-268), f_d — к рабочему моменту (рывки).
    Уровень 2 (статика, Д-268): пик = k_em·M_b при k_em > 1 (M_b = M строки или max(M, M_req) по lim.duty_basis),
      пределы ring_z_sig_st (400) / ring_z_tau_st (220) / ring_z_seq_st (400) для σ_eq основания.
    Нагрузка M_R = M·(u+1)/u (Д-152), K = ring_z_K = 2; KF = K·F на зуб, Н.
      смятие грани σ = KF/(h_c·Δr), h_c = z_h − ring_z_ch (рабочая высота: фаска зуба + кромка кармана);
      срез зуба τ = KF/(b·Δr);
      срез перемычки .07A по дну кармана τ_so = KF/(L_so·Δr), L_so = 2π·r_m/N − b − 2·ring_z_gap;
      основание зуба σ_eq = √(σ_b² + 3τ²), σ_b = 3·KF·h/(Δr·b²) (с K) ≤ [σ] венца (sig_al = ring_ov.sig_allow);
      конструктивно b ≥ 1.8·h (TOOTH_BH).
    σ_A = KF/(tA·Δr) — среднее сжатие сечения крышки по tA, справочно (не срез; ≤ σ, не ограничивает);
    σ_θ = KF/2 / (t_w·π·r_m/N), t_w = Δr + c_in + c_out — пила окружной силы в стенке у торца, справочно
    (предупреждение, если σ_θ > 0.3·[σ]; концентрация — в ring_K при r_f ≥ ring_z_rf).
    Поля в joint: M_f, M_R, hc, lso, A, tA, b_over_h, sig, tau, tau_so, sig_b, sig_eq, sigA, sig_th,
    tooth_use (наибольшее σ/[σ]), tooth_by, tooth_ok."""
    N = int(joint.get("N") or 0)
    rm, dr = float(joint.get("rm") or 0.0), float(joint.get("dr") or 0.0)
    h, b, K = float(lim.ring_z_h), float(lim.ring_z_b), float(lim.ring_z_K)
    hc = h - float(lim.ring_z_ch)
    lso = (2 * math.pi * rm / N - b - 2 * float(lim.ring_z_gap)) if N else 0.0
    if tA is None and getattr(lim, "ring_joint", "bolts") == "mono" and h > 0:
        tA = round(h + TOOTH_AX + TOOTH_FLOOR, 2)
    out = {"tA": tA, "hc": round(hc, 2), "lso": round(lso, 2), "b_over_h": round(b / h, 2) if h > 0 else 0.0}
    if N < 1 or rm <= 0 or dr <= 0 or hc <= 0 or lso <= 0 or b <= 0 or u <= 1 or M <= 0:
        return {**out, "tooth_ok": False, "tooth_by": "нет пояса зуба", "tooth_use": 0.0}
    Mf = max(M, float(f_d) * float(T_eq)) if (f_d and T_eq) else M
    def st(Mx):
        KF = K * Mx * (u + 1) / u * 1000 / (N * rm)            # K·F на зуб, Н
        sb, ta = 3 * KF * h / (dr * b * b), KF / (b * dr)
        return KF, KF / (hc * dr), ta, KF / (lso * dr), sb, math.hypot(sb, math.sqrt(3) * ta)
    KF, sig, tau, tso, sig_b, seq = st(Mf)
    sal = float(sig_al or lim.ring_z_sig)
    out["sal_src"] = "ring_ov" if sig_al else "ring_z_sig"          # Д-268: откуда [σ] основания
    chk = [("смятие", sig, lim.ring_z_sig), ("срез зуба", tau, lim.ring_z_tau),
           ("срез перемычки .07A", tso, lim.ring_z_tau), ("основание зуба", seq, sal)]
    Mpk = float(k_em) * float(M_b or M) if (k_em and float(k_em) > 1) else 0.0   # Д-268: база — M_b
    if Mpk:
        _, s2, t2, ts2, _, q2 = st(Mpk)
        chk += [("смятие (пик)", s2, lim.ring_z_sig_st), ("срез зуба (пик)", t2, lim.ring_z_tau_st),
                ("срез перемычки (пик)", ts2, lim.ring_z_tau_st),
                ("основание зуба (пик)", q2, lim.ring_z_seq_st)]
        out["M_pk"] = round(Mpk, 1)
    t_w = dr + lim.ring_z_c_in + lim.ring_z_c_out
    out["sig_th"] = round(KF / 2 / (t_w * math.pi * rm / N), 1)
    if tA:
        out["sigA"] = round(KF / (float(tA) * dr), 1)          # справочно
    by, use = max(((nm, s / a) for nm, s, a in chk if a > 0), key=lambda x: x[1])
    if b < TOOTH_BH * h - 1e-9:
        by, use = "b < 1.8·h", max(use, TOOTH_BH * h / b)
    warn = []                                              # Д-268: предупреждения строки (не ошибки)
    if out["sig_th"] > lim.ring_z_th_warn * sal:
        warn.append(f"зубья .01: σ_θ {out['sig_th']} > {lim.ring_z_th_warn:g}·[σ] {sal:g} МПа (Д-268)")
    if use > lim.ring_z_use_fea:
        warn.append(f"зубья .01: загрузка {use:.3f} > {lim.ring_z_use_fea:g} ({by}) — нужен МКЭ сектора 45° (Д-268)")
    if lim.ring_z_rf < 0.5 - 1e-12:
        warn.append(f"зубья .01: галтель r_f {lim.ring_z_rf:g} < 0.5 мм — K не покрывает концентрацию, МКЭ сектора (Д-268)")
    if not sig_al:
        warn.append("зубья .01: [σ] основания по ring_z_sig — нет ring_ov (Д-268)")
    if float(lim.ring_z_ch) > RING_Z_CH_CALC + 1e-12:
        warn.append(f"зубья .01: фаска ring_z_ch {lim.ring_z_ch:g} > {RING_Z_CH_CALC:g} мм — расчёт для фасок > {RING_Z_CH_CALC:g} не проводился (TECH-10 §5а, Д-269)")
    return {**out, "tooth_warn": warn, "M_f": round(Mf, 1), "M_R": round(Mf * (u + 1) / u, 1), "sig": round(sig, 1),
            "tau": round(tau, 1), "tau_so": round(tso, 1), "sig_b": round(sig_b, 1),
            "sig_eq": round(seq, 1), "tooth_use": round(use, 3), "tooth_by": by,
            "tooth_ok": bool(use <= 1.0 + 1e-9)}

def _keep(d, lim):
    """CP-136d (Д-180): труба d_out_max — заготовка всегда; если подобранный D отличается
    от неё не больше ring_d_keep, наружный Ø не точится (D = d_out_max), иначе — точится до D."""
    top = lim.d_out_max
    return top if top and d < top - 1e-9 and top - d <= lim.ring_d_keep + 1e-9 else d


def _ring_mass(d_out, d_root, L, lim):
    """CP-136d: масса монолита без зубьев профиля (кольцо D_В…D), кг — оценка снизу."""
    return round(lim.rho * math.pi / 4 * (d_out ** 2 - d_root ** 2) * L * 1e-9, 2)


def _mono_mass(d_out, d_root, L, tz, lim):
    """Д-189: масса монолита — кольцо D_В…D длиной B плюс N зубьев (доля N·z_b/(2π·r_m)
    кольца высотой z_h), кг; зубья профиля не учтены — оценка снизу."""
    rm = tz.get("rm") or 0.0
    fr = min(1.0, tz["N"] * lim.ring_z_b / (2 * math.pi * rm)) if rm else 0.0
    return round(lim.rho * math.pi / 4 * (d_out ** 2 - d_root ** 2)
                 * (L + lim.ring_z_h * fr) * 1e-9, 2)


def joint_self_test():
    """CP-136b (Д-178): зубья, код ID, хэш bolts без ring_joint, фазировка s = 0."""
    lim = replace(PtkLimits(), ring_joint="mono", ring_ov_mode="mono")
    tz = teeth(174.9, 203.0, 32, lim)
    assert abs(tz["dr"] - 12.05) < 1e-9 and abs(tz["M_z"] - 2428.6) < 0.2 and tz["by"] == "смятие", tz
    assert abs(teeth(174.9, 194.0, 32, lim)["M_z"] - 1485.4) < 0.2
    t0 = teeth(176.9, 203.0, 32, lim)                                    # 0BD052 (Д-189)
    assert abs(t0["M_z"] - 2238.8) < 0.2 and abs(t0["rm"] - 94.975) < 1e-9, t0
    assert teeth(174.9, 178.0, 32, lim)["M_z"] == 0.0
    assert abs(_mono_mass(203.0, 176.9, 113.0, t0, lim) - 7.01) < 0.01
    rol = {"type": "roller", "d": 7.0, "l": 20.0}
    h = RingHoles(bolt="M5", n=22, pins=2, pin_d=5.0)
    fast = {"M5": {"d_clear": 5.5, "dk": 8.5, "F_M": 6.6}}
    cb, gb = config_id(32, rol, PtkLimits(), h, fast)
    cm, gm = config_id(32, rol, lim, h, fast)
    assert "-22M5P2-" in cb and "-MT8-" in cm, (cb, cm)
    assert "ring_joint" not in gb and "ring_holes" not in gm and gm["ring_joint"]["teeth"] == 8
    assert config_id(32, rol, replace(lim, ring_teeth=12), h, fast)[0] != cm
    ph = phasing(33, 32, h, lim)
    assert ph["variants"] == 1 and all(x["s"] == 0 for x in ph["rows"])
    assert [x["cage"] for x in ph["rows"]] == [0.0, 8.4375, 5.625, 2.8125], ph["rows"]
    lk = replace(lim, d_out_max=203.0)                  # CP-136d (Д-180)
    assert _keep(201.0, lk) == 203.0 and _keep(199.0, lk) == 199.0 and _keep(203.0, lk) == 203.0
    assert _keep(202.0, replace(lk, ring_d_keep=0.0)) == 202.0
    assert abs(_ring_mass(203.0, 174.9, 117.0, lim) - 7.66) < 0.01
    assert abs(_ring_mass(203.0, 174.9, 117.0, lim) - _ring_mass(194.0, 174.9, 117.0, lim) - 2.58) < 0.01
    assert kin_self_test()                                  # CP-144 работа 2 (Д-192)
    assert duty.self_test()                                 # Д-201
    assert bearings.self_test()                             # Д-202
    assert rim_pick_self_test()                             # Д-209, Д-211
    assert ptk_rim18.self_test()                            # CP-144 работа 4 (Д-198)
    from egm.cad import ptk_rim as _cad_rim                 # объём по модели; STEP — при cadquery
    assert _cad_rim.self_test()

    jt = teeth(174.9, 203.0, 32, lim)                      # CP-135 (Д-181, Д-267): tooth_check
    tz = tooth_check(jt, jt["M_z"], 32, lim)
    assert tz["tooth_ok"] and tz["tooth_by"] == "смятие" and abs(tz["sig"] - 100.0) < 0.2   # Д-267
    assert tooth_check(jt, 1.01 * jt["M_z"], 32, lim)["tooth_ok"] is False
    assert abs(tz["sigA"] - 100.0 * jt["hc"] / 9.2) < 0.2 and tz["tau_so"] < tz["tau"]   # σ_A ≤ σ — не ограничивает
    assert tooth_check(jt, jt["M_z"], 32, lim, k_em=5.0)["tooth_by"].endswith("(пик)")
    assert tooth_check(jt, 0.5 * jt["M_z"], 32, lim, T_eq=0.5 * jt["M_z"], f_d=3.0)["tooth_ok"] is False
    assert tooth_check(jt, 0.0, 32, lim)["tooth_ok"] is False
    assert tooth_check(jt, jt["M_z"], 32, lim, k_em=2.0)["tooth_by"] == "смятие"   # Д-268: пик не раньше усталости
    assert jt["M_z_st"] >= 2.0 * jt["M_z"]                                         # Д-268: 400/100 = 4 > k_em 2
    assert "M_pk" in tooth_check(jt, 0.5 * jt["M_z"], 32, lim, k_em=2.0, M_b=jt["M_z"])
    t5 = tooth_check(jt, 0.5 * jt["M_z"], 32, lim, sig_al=None)                    # Д-268: fallback [σ] — предупреждение
    assert t5["sal_src"] == "ring_z_sig" and any("ring_z_sig" in w for w in t5["tooth_warn"]), t5.get("tooth_warn")

    jt1 = teeth(174.9, 203.0, 32, replace(lim, ring_z_ch=1.0))              # Д-269: фаска 1.0 — предупреждение
    lim1 = replace(lim, ring_z_ch=1.0)
    t6 = tooth_check(jt1, 0.5 * jt1["M_z"], 32, lim1)
    assert any("> 0.5" in w for w in t6["tooth_warn"]), t6["tooth_warn"]
    assert abs(jt1["M_z"] - round(jt["M_z"] * 5.0 / 5.5, 1)) < 0.05, (jt["M_z"], jt1["M_z"])   # Д-269: h_c 5.5 → 5.0
    assert not any("> 0.5" in w for w in tooth_check(jt, 0.5 * jt["M_z"], 32, lim)["tooth_warn"])
    return True





def _prof_pt(t, a, R, D, z):
    """Точка контура венца при угле тела t — та же формула, что ptk_profile.profile_points."""
    phi = z * t
    y, al = ptk_profile.Y(phi, a, R), ptk_profile.alpha(phi, a, R, z)
    r = D / 2
    return (y * math.cos(t) + r * math.cos(t + al), y * math.sin(t) + r * math.sin(t + al))


def _seg_d(p, a, b):
    """Расстояние от точки p до отрезка ab."""
    ux, uy = b[0] - a[0], b[1] - a[1]
    L = ux * ux + uy * uy
    s = max(0.0, min(1.0, ((p[0] - a[0]) * ux + (p[1] - a[1]) * uy) / L)) if L else 0.0
    return math.hypot(p[0] - a[0] - s * ux, p[1] - a[1] - s * uy)


KIN_CASES = ((0.4, 2.0, 32, 4.0), (1.4, 7.0, 32, 20.0))   # (a_ω, D_ш, u, l): синтетика и R7X20


def kin_self_test(k=240, tol=1e-3, cases=KIN_CASES):
    """CP-144 работа 2 (Д-192): монолит — один профиль на все ряды, фаза — в окнах сепаратора.

    Ряд k — тот же ряд при генераторе, повёрнутом на φ_k. Для 4 рядов × 8 положений генератора:
    (1) центр тела на траектории (6) и на окружности R_Σ генератора ряда; (2) точный контакт —
    |центр − P(t)| = D_ш/2; (3) до ломаной profile_points (k точек на зуб) ≥ D_ш/2 − tol — контур
    не врезается в тело; (4) тело в своём окне separator() при ОДНОМ повороте сепаратора −θ/n на
    все ряды: угловой сдвиг·|c| ≤ sep_gap/2, радиус центра в [r_in, r_out].
    k = 24 (как STEP) даёт заход ломаной ≈ 0.02 мм на дне впадины R7X20 — OQ-66."""
    lim = replace(PtkLimits(), ring_joint="mono", ring_ov_mode="mono")
    h = RingHoles(bolt="M5", n=22, pins=2, pin_d=5.0)
    for a, D, u, l in cases:
        z, n, r = u + 1, u, D / 2
        R = r_sum(u, D, a, lim)[0]
        N, w = z * k, max(2, k // 4)
        pts = ptk_profile.profile_points(a, R, D, z, k)
        for i in (0, N // 7, N // 3):                       # контур CAD = формула (6) + D_ш/2
            assert math.dist(pts[i], _prof_pt(2 * math.pi * i / N, a, R, D, z)) < 1e-12, i
        ph = phasing(z, n, h, lim)
        assert ph["variants"] == 1 and all(x["s"] == 0 for x in ph["rows"]), ph
        sep = ptk_parts.separator(n, R, a, D, l, l, ph["rows"], lim, SEP_K)
        q = 2 * math.pi / n
        for row, win in zip(ph["rows"], sep["rows"]):
            assert win["row"] == row["row"], (win, row)
            for j in range(8):
                th0 = 45.0 * j + 7.3                         # генератор ряда 1; ряд k — th0 + φ_k
                te = th0 + row["phi"]
                ex, ey = a * math.cos(math.radians(te)), a * math.sin(math.radians(te))
                sig = math.radians(win["cage"] - th0 / n)    # окна ряда k: сепаратор один на все ряды
                for x, y in ptk_profile.bodies(a, R, n, te):
                    t = math.atan2(y, x) % (2 * math.pi)
                    rc = math.hypot(x, y)
                    assert abs(rc - ptk_profile.Y(z * t, a, R)) < 1e-9, ("не на траектории (6)", row["row"], j)
                    assert abs(math.hypot(x - ex, y - ey) - R) < 1e-9, ("не на R_Σ", row["row"], j)
                    assert abs(math.dist((x, y), _prof_pt(t, a, R, D, z)) - r) < 1e-9, ("нет контакта", row["row"], j)
                    i0 = int(round(t * N / (2 * math.pi)))
                    dm = min(_seg_d((x, y), pts[i % N], pts[(i + 1) % N]) for i in range(i0 - w, i0 + w))
                    assert dm > r - tol, ("контур врезается в тело", row["row"], j, round(dm - r, 6))
                    dw = (t - sig) % q
                    assert min(dw, q - dw) * rc <= lim.sep_gap / 2 + 1e-9, ("тело вне окна", row["row"], j)
                    assert sep["r_in"] - 1e-9 <= rc <= sep["r_out"] + 1e-9, ("тело вне стенки", row["row"], j)
    return True


def geom_params(u, rol, lim, holes, fast, brg=None, gen="bearing", dR=0.0, hb=0.0, fill=False,
                mat=None, ring_up=0.0):
    """Все параметры, определяющие геометрию исполнения (вход хэша и CAD).

    CP-95: dR — подъём R_Σ у eccentric/rim. Ключ добавляется только при dR > 0, поэтому ID прямой
    постановки не меняются; у bearing R_Σ задаёт подшипник, и он уже в хэше (Д-80, Д-120)."""
    f = fast.get(holes.bolt, {})
    g = {"rev": GEOM_REV, "u": u, "gen": gen,
         "roller": {k: rol.get(k) for k in GEOM_ROLLER},
         "bearing": {k: brg.get(k) for k in GEOM_BEARING} if brg else None,
         "limits": {k: getattr(lim, k) for k in GEOM_LIMITS},
         "ring_holes": {k: getattr(holes, k) for k in GEOM_HOLES},
         "fastener": {k: f.get(k) for k in ("d_clear", "dk")}}
    if getattr(lim, "ring_joint", "bolts") == "mono":   # CP-136b (Д-178): крепежа нет — зубья
        del g["ring_holes"], g["fastener"]
        g["ring_joint"] = {"type": "mono", "teeth": int(lim.ring_teeth), "t_min": lim.ring_t_min,
                           "z_h": lim.ring_z_h, "z_b": lim.ring_z_b,
                           "z_c_in": lim.ring_z_c_in, "z_c_out": lim.ring_z_c_out}
    if dR > 1e-9 and gen != "bearing":                  # CP-95: D_г обода/эксцентрика задан dR
        g["dR"] = dR
    if hb > 1e-9:                                       # CP-95b: шаг ряда, пакет, шайбы — другие
        g["hb"] = hb
    if fill:                                            # CP-95b: пояс до t_max (CAD пояса — OQ-46)
        g["band_fill"] = True
    if ring_up > 1e-9:                                  # CP-130: D венца поднят под M_req (Д-140)
        g["ring_up"] = ring_up
    if mat is not None:                                 # CP-103 (Д-126): только ссылка
        g["material"] = {"ref": mat["ref"]}
    return _n(g)


def config_id(u, rol, lim, holes, fast, brg=None, gen="bearing", dR=0.0, hb=0.0, fill=False,
              mat=None, ring_up=0.0):
    """ID исполнения PTK-<u>-<тело>-<отверстия>-<хэш> (Д-80) и снимок геометрии."""
    g = geom_params(u, rol, lim, holes, fast, brg, gen, dR, hb, fill, mat, ring_up)
    raw = json.dumps(g, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    h = hashlib.sha1(raw.encode("ascii")).hexdigest()[:6].upper()
    code = (joint_code(lim) if getattr(lim, "ring_joint", "bolts") == "mono"
            else holes_code(holes))                     # CP-136b (Д-178)
    return f"PTK-{u:03d}-{roller_code(rol)}-{code}-{h}", g


def ring_parts(cid, ph):
    """Детали .01<вариант> — венцы (Д-19, Д-80)."""
    out = {}
    for row in ph["rows"]:
        v = row["variant"]
        p = out.setdefault(v, {"id": f"{cid}.01{v}", "name": "венец", "variant": v,
                               "s": row["s"], "s_arc_mm": row.get("s_arc_mm"), "rows": []})
        p["rows"].append(row["row"])
    return list(out.values())


def find(rows, cid):
    """Запись ptk_configs.yaml по ID исполнения или детали."""
    base = cid.split(".")[0]
    for r in rows:
        if r.get("id") == base:
            return r
    raise KeyError(f"конфигурация {base} не найдена в ptk_configs.yaml")


def r_sum(u, D, a, lim):
    """Д-38, Д-40: наименьший R_Σ по подрезу и сепаратору -> (R_Σ min, условие)."""
    z, n = u + 1, u
    return max((ptk_profile.r_sum_undercut(round(a, 6), round(D / 2 + lim.r_tip_min, 6), z),
                "подрез"),
               ((D + lim.sep_web_min) / (2 * math.sin(math.pi / n)) + SEP_K * a, "сепаратор"))


def bearing(D, R_min, a, bears, lim):
    """Д-40: подшипник генератора — наименьший D ≥ 2R_Σ min − D_ш с d ≥ shaft_d_min +
    2(a_ω + ecc_wall_min); при равных D — больший C0. -> (ключ | None, D треб., d треб.)."""
    need_D = 2 * R_min - D
    need_d = lim.shaft_d_min + 2 * (a + lim.ecc_wall_min)
    fit = sorted((b["D"], -b["C0"], b["d"], b["B"], b.get("price") or 1e9, k) for k, b in bears.items()
                 if not k.startswith("_") and b["D"] >= need_D - 1e-9 and b["d"] >= need_d - 1e-9
                 and bearings.allowed(b, "gen"))            # Д-273
    return (fit[0][-1] if fit else None), need_D, need_d


def _p1(r, brg, lim):
    """Д-202: сила на подшипник ряда на 1 Н·м, Н. rim — точная обратная формула rim_pick;
    иначе 1000·C0/M_B (верно при s0_brg = 1 — сверить с ptk_force.torque)."""
    o = r.rim
    if o and o.get("M_ov"):
        rm = (o["D"] + o["d"]) / 4
        return o["dfl_allow"] * lim.E_mod * o["b"] * o["t"] ** 3 / 12 / (lim.rim_k_ov * rm ** 3 * o["M_ov"])
    if abs(lim.s0_brg - 1.0) > 1e-9:
        r.warnings.append("P1 = 1000·C0/M_B верно при s0_brg = 1 — ресурс приближённый (Д-202)")
    return 1000.0 * brg["C0"] / r.M_B if r.M_B else 0.0


def pitch_row(l, B, hb):
    """Д-226: шаг ряда = max(l + hb, B). Пояс сепаратора hb — «бесплатный» зазор:
    кольцо подшипника может перекрыть пояс, поэтому B <= l + hb не растит пакет.
    Шире — обод .18 шире (бурт под кольцо), шаг = B."""
    return max(float(l) + float(hb), float(B or 0.0))


def rim_pick(Dg, l, a, MB1, need_d, bears, lim, M_tgt=None, hb=0.0):
    """CP-96: подшипник под обод .18 -> (ключ | None, обод). Кандидаты: d >= need_d,
    D <= Dг - 2·rim_t_min, натяг по Ляме проходит; берётся наибольший min(M_B, M_ov).

    MB1 — M_B пакета на 1 Н C0. Овализация: δ = rim_k_ov·P·r³/(E·I), I = l·t³/12,
    P = 1000·M/(s0·MB1) — сила ряда на 1 Н·м пакета, Н; δ <= rim_dfl_k·a_ω -> M_ov (OQ-48).
    Натяг (кольцо подшипника жёсткое): σθ = E·(δ/D)·k/(k + ν), k = (Dг²+D²)/(Dг²−D²).

    Д-209: проверки Д-200 — при целевом моменте M_tgt (M_req строки); без него — при M_ov обода.
    Ёмкость самого кандидата в проверку не идёт (иначе статика требует C0 ≥ 2·C0). Запасной выбор
    (никто не прошёл) — наибольший M_cap = min(C0_eff·MB1, M_ov), в записи brg_pass: false и brg_why.
    Д-211: ролик — C, C0 по опоре min(Lwe, l)/Lwe (ISO 281: L_we^(7/9), ISO 76: линейно);
    шарик — без понижения, опора — WIDTH в bearings.check; натяг — fit_k записи, иначе rim_fit_k."""
    best, best_ok, allow = None, None, lim.rim_dfl_k * a
    b_lim = max(lim.rim_brg_b_max_k * l, l + max(lim.rim_brg_b_over, hb))   # Д-226: пояс — зазор
    prof = bearings.duty_profile(lim.duty)[0] if getattr(lim, "duty", "") else None
    if prof and float(getattr(lim, "life_k", 1.0) or 1.0) != 1.0:   # Д-246: запас ресурса
        prof = {**prof, "L_req_h": float(prof.get("L_req_h", 0.0)) * lim.life_k}
    P1 = 1000.0 / (lim.s0_brg * MB1) if MB1 > 0 else 0.0          # Н на 1 Н·м, от кандидата не зависит
    for k, b in bears.items():
        if (k.startswith("_") or b["d"] < need_d - 1e-9
                or b["D"] > Dg - 2 * lim.rim_t_min + 1e-9):
            continue
        if b["B"] > b_lim + 1e-9 and lim.rim_brg_b_mode == "strict":   # Д-203
            continue
        if not bearings.allowed(b, "rim"):         # Д-238/Д-273: осевую силу .18 не держит
            continue
        b_seat = max(l, b["B"])                   # Д-226: бурт обода под кольцо, если B > l
        kind = b.get("type") or "ball"
        if kind == "roller":                       # Д-211: опора ролика по Lwe
            lwe = float(b.get("Lwe") or bearings.SEL["lwe_k"] * b["B"])
            sup = min(lwe, l) / lwe        # Д-226: длину ролика задаёт окно l, бурт держит кольцо
            kc, kc0 = sup ** (7 / 9), sup
        else:
            lwe, kc, kc0 = None, 1.0, 1.0
        C, C0 = b["C"] * kc, b["C0"] * kc0
        fk = float(b.get("fit_k") or lim.rim_fit_k)     # Д-211 (R-8a)
        t, rm = (Dg - b["D"]) / 2, (Dg + b["D"]) / 4
        M_ov = (allow * lim.E_mod * l * t ** 3 / 12 / (lim.rim_k_ov * rm ** 3 * P1)
                if P1 else 0.0)
        kk = (Dg ** 2 + b["D"] ** 2) / (Dg ** 2 - b["D"] ** 2)
        s_fit = lim.E_mod * fk * kk / (kk + lim.nu)
        if s_fit > lim.rim_sigma_fit + 1e-9:
            continue
        m = lim.rho * 1e-6 * math.pi / 4 * (Dg ** 2 - b["D"] ** 2) * b_seat   # Д-226: бурт
        M_cap = min(C0 * MB1, M_ov)
        M_t = float(M_tgt) if M_tgt else M_ov                      # Д-209
        rec = {"D": round(Dg, 3), "d": b["D"], "b": b_seat, "t": round(t, 3),
               "fit": round(fk * b["D"], 4), "fit_k": fk, "s_fit": round(s_fit, 1),
               "dfl_allow": round(allow, 4), "M_ov": math.floor(10 * M_ov) / 10,
               "m_g": round(m, 1), "B_brg": b["B"], "b_over": round(b["B"] - l, 2),
               "b_lim": round(b_lim, 2), "shoulder": round(max(0.0, b["B"] - l - hb), 2),
               "Lwe": round(lwe, 2) if lwe else None, "C_eff": round(C, 1), "C0_eff": round(C0, 1),
               "MB1": round(MB1, 4), "M_B": round(C0 * MB1, 1), "M_t": round(M_t, 1)}
        key = (M_cap, C0, -b["D"], -(b.get("price") or 1e9))
        cand = {"type": kind, "d": b["d"], "D": b["D"], "B": b["B"],
                "C": C, "C0": C0, "m": float(b.get("m") or 0.0), "price": b.get("price"),
                "n_lim": b.get("n_lim"), "cl_min": b.get("cl_min"), "cl_max": b.get("cl_max"),
                "clearance": b.get("clearance"), "src": b.get("src") or ""}
        why = bearings.check(cand, P1, M_t, lim, prof, l=l, fit=fk * b["D"]) if prof else []
        l10h = 0.0
        if prof and M_t > 0:
            l10h = float((bearings.life(cand, P1, M_t, prof, lim.duty) or {}).get("L10h") or 0.0)
        try:                                                  # R-1/Д-214: масса .18B, не A
            from egm import ptk_rim18 as _r18
            m_b = _r18.m_web(Dg, b["D"], l, t, lim)[0] or m
        except Exception:
            m_b = m
        rec["m_web_g"] = round(m_b, 1)                        # Д-237: масса .18B для SPEC-10
        rk = bearings.rank_key(k, {"m": float(b.get("m") or 0.0), "price": b.get("price")},
                               0.0, m_b / 1000.0, l10h)      # эксцентрик — в _mass, не здесь
        rec["brg_pass"] = not why
        if why:
            rec["brg_why"] = why
        if best is None or key > best[0]:
            best = (key, k, rec)
        if not why and (best_ok is None or rk < best_ok[0]):
            best_ok = (rk, k, rec)
    pick = best_ok or best
    return (pick[1], pick[2]) if pick else (None, {})


def rim_pick_self_test():
    """Д-209/Д-211: при M_tgt проходит роликовый NU212 (Dг 160.1, l 20, P1 5.581); тонкостенный
    61819 — запасной выбор с LIFE/THIN; ролик понижается по Lwe, шарик — нет."""
    lim = replace(PtkLimits(), duty="robot_std", rim_brg_b_mode="strict")
    MB1 = 1000.0 / 5.581
    nu = {"type": "roller", "d": 60.0, "D": 110.0, "B": 22.0, "C": 113.4, "C0": 107.1, "m": 0.8, "src": "cat"}
    b6 = {"type": "ball", "d": 95.0, "D": 120.0, "B": 13.0, "C": 19.9, "C0": 18.8, "m": 0.271, "src": "mem"}
    k, o = rim_pick(160.1, 20.0, 1.0, MB1, 0.0, {"NU": nu, "B6": b6}, lim, M_tgt=1100.0)
    assert k == "NU" and o["brg_pass"] and "brg_why" not in o, (k, o)
    k, o = rim_pick(160.1, 20.0, 1.0, MB1, 0.0, {"B6": b6}, lim, M_tgt=1100.0)
    assert k == "B6" and o["brg_pass"] is False
    assert {"LIFE", "THIN"} <= {w["code"] for w in o["brg_why"]}, o["brg_why"]
    k, o = rim_pick(160.1, 8.0, 1.0, MB1, 0.0, {"NU": {**nu, "B": 10.0, "Lwe": 10.0}}, lim, M_tgt=1100.0)
    assert abs(o["C0_eff"] - round(0.8 * 107.1, 1)) < 0.05, o           # опора 8 из Lwe 10
    k, o = rim_pick(160.1, 11.0, 1.0, MB1, 0.0, {"B6": b6}, lim, M_tgt=1100.0)
    assert abs(o["C0_eff"] - 18.8) < 0.05, o                            # шарик без понижения
    tp = {"type": "roller", "series": "302", "design": "tapered", "d": 45.0, "D": 85.0, "B": 20.75,
          "C": 81.6, "C0": 76.5, "m": 0.475, "src": "cat"}
    k, o = rim_pick(160.1, 20.0, 1.0, MB1, 0.0, {"TP": tp, "NU": nu}, lim, M_tgt=1100.0)
    assert k == "NU", k                                                 # Д-238
    k, o = rim_pick(160.1, 8.0, 1.0, MB1, 0.0, {"W": {**b6, "B": 14.0}}, lim, M_tgt=1100.0, hb=6.0)
    assert k == "W" and o["b_lim"] == 14.0 and o["shoulder"] == 0.0, o  # Д-237: пояс — зазор
    lo, hi, _ = _l_bounds({"d": 8.0}, lim)
    assert lo == 8.0 and hi <= 24.0 + 1e-9, (lo, hi)                    # l_ld_max·d = 24
    from types import SimpleNamespace as NS                             # Д-244
    base = dict(errors=[], d_out=200.0, d_root=176.9, width=100.0, joint={"m": 4.0}, ecc={},
                geom={"limits": {"rows": 4}}, phasing=[0, 0, 0, 0])
    a = NS(**base, ok=True, M=1000.0, rim={"m_web_g": 500.0, "brg_pass": True},
           life={"L10h": 21600, "L_req_h": 20000})
    b = NS(**base, ok=True, M=1000.0, rim={"m_web_g": 300.0, "brg_pass": False},
           life={"L10h": 10300, "L_req_h": 20000})
    assert _l_crit(a, 12.0) < _l_crit(b, 9.0), "ресурс раньше массы"
    c = NS(**base, ok=False, M=900.0, rim={}, life={})
    e = NS(**{**base, "errors": ["D > d_out_max"]}, ok=False, M=950.0, rim={}, life={})
    assert _l_crit(c, 10.0) < _l_crit(e, 10.0), "без ошибки габарита раньше большего M"
    return True


def _ring_allow(lim):
    """CP-130: [σ] венца = σ₋₁/(ring_K·ring_S); σ₋₁ — ядро марки ring_grade (materials.yaml)
    или limits.ring_sigma_m1 -> (МПа, источник)."""
    m1, src = float(lim.ring_sigma_m1), "limits"
    if lim.ring_grade:
        p = materials.sep_props(_mats_catalog(), lim.ring_grade)
        v = ((p or {}).get("core") or {}).get("sigma_m1")
        if v:
            m1, src = float(v), lim.ring_grade
    return m1 / (lim.ring_K * lim.ring_S), src


def ring_ov(n, z, a, R, d_root, d_out, b, lim, sig_allow, pitch=None):
    """CP-130 (Д-140): овализация венца .01 — прогиб и напряжение на 1 Н·м, предел M_ov.

    Сечение сплошное b × t: t = (D − D_В)/2 (зубья не учитываются — запас), R_c = (D_В + D)/4,
    I = b·t³/12. Отклик нагрузки — ptk_force.ring_unit. На 1 Н·м: w1 = R_c³·W/(E·I); изгиб
    Mb1 = R_c·(Mb + 2π·F/(12·n)) — гармоники до ring_harm и местный изгиб между телами F·s/12;
    σ1 = Mb1/(b·t²/6) + N/(b·t). M_w = ring_k_w·a_ω/w1 (жёсткость), M_s = [σ]/σ1 (прочность),
    M_ov = min. k_ov = w1·E·I/(P·R_c³) — эквивалент rim_k_ov (OQ-48). w_k, s_k — на 1 кН·м.
    CP-139 1b (Д-171): W — с поправкой толстого кольца k_m (ring_kappa, ν = limits.nu); M_s не
    меняется. k2 — множитель гармоники m = 2 (справка).
    CP-136 (Д-176): mono — оболочка длиной B = rows*pitch + (rows+1)*row_gap, полосы ширины b;
    k_mono — податливость гармоник 2…6 относительно free (справка, калибрует K-mono)."""
    t, Rc = (d_out - d_root) / 2, (d_root + d_out) / 4
    al, ks = ptk_force.ring_thick(t, Rc, lim)
    mode = lim.ring_ov_mode if (lim.ring_ov_mode != "mono" or (t > 0 and b > 0)) else "free"
    pz = pitch or b
    L = lim.rows * pz + (lim.rows + 1) * lim.row_gap
    shell = ((round(t, 6), round(Rc, 6), b, pz, lim.row_gap, int(lim.ring_teeth))
             if mode == "mono" else None)
    u1 = ptk_force.ring_unit(n, z, a, R, lim.rows, lim.row_phases, mode, lim.ring_harm,
                             al, ks, shell, tw=lim.ring_twist, nu=lim.nu,
                             te=(lim.ring_tw_edge if lim.ring_twist else 0.0))   # Д-259/263
    I, A, Ws = b * t ** 3 / 12, b * t, b * t ** 2 / 6
    ok = t > 0 and b > 0
    w1 = Rc ** 3 * u1["W"] / (lim.E_mod * I) if ok else math.inf
    s1 = (Rc * (u1["Mb"] + 2 * math.pi * u1["F"] / (12 * n)) / Ws + u1["N"] / A) if ok else math.inf
    allow = lim.ring_k_w * a
    Mw = allow / w1 if w1 > 0 else math.inf
    Ms = sig_allow / s1 if s1 > 0 else math.inf
    M_ov, by = min((Mw, "жёсткость"), (Ms, "прочность"))
    fl = lambda x: math.floor(10 * x) / 10 if math.isfinite(x) else 0.0
    return {"mode": lim.ring_ov_mode, "b": round(b, 3), "t": round(t, 3), "Rc": round(Rc, 3),
            "I": round(I, 1), "w_k": round(1000 * w1, 5) if ok else 0.0,
            "s_k": round(1000 * s1, 2) if ok else 0.0, "w_allow": round(allow, 4),
            "sig_allow": round(sig_allow, 1), "M_w": fl(Mw), "M_s": fl(Ms), "M_ov": fl(M_ov),
            "by": by, "P1": round(u1["P"], 4),
            "k_ov": round(w1 * lim.E_mod * I / (u1["P"] * Rc ** 3), 5) if ok and u1["P"] else 0.0,
            "kappa": float(lim.ring_kappa), "k2": round(ptk_force.k_thick(2, al, ks), 5),
            "k_mono": {str(m): round(u1["rho"][m], 4) for m in range(2, min(6, lim.ring_harm) + 1)},
            "teeth": int(lim.ring_teeth) if mode == "mono" else 0,
            "L": round(L, 2) if mode == "mono" else 0.0}


def ring_fit(n, z, a, R, d_root, d_out, b, lim, sig_allow, target, pitch=None):
    """CP-130 (Д-140): подбор сечения под M_req, а не отбраковка — наименьший D с шагом
    d_out_step, при котором M_ov ≥ target; не выше d_out_max (без предела — до 1.5·D)."""
    o = ring_ov(n, z, a, R, d_root, d_out, b, lim, sig_allow, pitch)
    top, step, d = lim.d_out_max or 1.5 * d_out, lim.d_out_step or 1.0, d_out
    while target > 0 and o["M_ov"] < target - 1e-9 and d + step <= top + 1e-9:
        d = round(d + step, 6)
        o = ring_ov(n, z, a, R, d_root, d, b, lim, sig_allow, pitch)
    return d, o


def mono_fit(n, z, a, R, d_root, u, b, lim, sig_allow, target, pitch):
    """CP-136b (Д-178): D монолита — наименьший с шагом d_out_step от D_min = D_В + 2·ring_t_min
    до d_out_max, при котором min(M_ov, M_z) >= target; target 0 — D_min (легчайший).
    -> (D_min, D, ring_ov, teeth). Не дотянул до d_out_max — D = d_out_max, предел в строке.
    CP-136d (Д-180): D в пределах ring_d_keep от d_out_max — не точится (D = d_out_max)."""
    lo = _ceil(d_root + 2 * lim.ring_t_min, lim.d_out_step)
    top, step, d = lim.d_out_max or 1.5 * lo, lim.d_out_step or 1.0, lo
    while True:
        o = ring_ov(n, z, a, R, d_root, d, b, lim, sig_allow, pitch)
        tz = teeth(d_root, d, u, lim)
        if (target <= 0 or min(o["M_ov"], tz["M_z"]) >= target - 1e-9
                or d + step > top + 1e-9):
            break
        d = round(d + step, 6)
    dk = _keep(d, lim)
    if dk != d:
        d = dk
        o = ring_ov(n, z, a, R, d_root, d, b, lim, sig_allow, pitch)
        tz = teeth(d_root, d, u, lim)
    return lo, d, o, tz


def calc(u, rid, rol, lim, holes, fast, bears, gen="bearing", dR=0.0, hb=0.0, fill=False,
         m_req=0.0, mat=None, ring_cap=None):
    """Расчёт одной конфигурации. rol = {'type','d','l'[, 'a_w', 'wall_min']};
    gen — bearing (тела на наружном кольце подшипника, Д-40) | eccentric (на эксцентрике, Д-42).
    dR — подъём R_Σ над R_Σ min, мм (CP-95): у eccentric/rim — D_г больше на 2·dR,
    у bearing — подшипник с D ≥ 2(R_Σ min + dR) − D_ш."""
    D = rol["d"]
    mat = mat or _mat(lim)                           # CP-102/CP-103: материал сепаратора
    wall = rol.get("wall_min", lim.wall_min)
    a = rol.get("a_w") or lim.a_k * D
    r = PtkResult(u, rid, D, gen=gen, M_req=m_req, dR=dR, hb=hb, band_fill=fill, sep_mat=mat)
    if not mat["ref"]:                                   # CP-103: запасной путь
        r.warnings.append("сепаратор: материал не из справочника — σ₋₁/σ_Hlim из limits "
                          "(sep_grade пуст; устарело, CP-103)")
    r.id, r.geom = config_id(u, rol, lim, holes, fast, None, gen, dR, hb, fill, mat)
    if u > lim.u_max:
        s = two_stage(u, lim)
        r.errors.append(f"u={u} > {lim.u_max}: одноступенчатый ПТК не считается; рекомендуется "
                        f"двухступенчатая схема {s['u1']}×{s['u2']} = {s['u']} (Д-11)")
        return r
    if u < lim.u_min:
        r.errors.append(f"u={u} < {lim.u_min}: вне диапазона (Д-08)")
    if u < 2:
        return r
    z, n = u + 1, u                                     # Д-31
    if rol.get("type") == "ball" and gen in ("bearing", "rim"):  # Д-45; CP-96: жёлоба на ободе нет
        x = "Т1" if gen == "bearing" else "Т5"
        r.n, r.z, r.excluded, r.tech = n, z, x, [x]
        return r
    R, by = r_sum(u, D, a, lim)
    brg = None
    if gen == "bearing":
        bk, need_D, need_d = bearing(D, R + dR, a, bears, lim)     # CP-95: dR -> крупнее подшипник
        brg = bears.get(bk) if bk else None
        if brg is None:
            r.errors.append(f"нет подшипника генератора с D ≥ {need_D:.1f} и d ≥ {need_d:.1f} мм "
                            f"в vendor_prices.yaml → bearings (Д-40)")
        else:
            R = (brg["D"] + D) / 2
            r.bearing = bk
            r.id, r.geom = config_id(u, rol, lim, holes, fast, brg, gen, 0.0, hb, fill, mat)
    else:                                               # Д-42: D_г — наружный Ø эксцентрика
        need_d = lim.shaft_d_min + 2 * (a + lim.ecc_wall_min)
        if need_d > 2 * R - D + 1e-9:
            by = "вал"
        R = (_ceil(max(2 * R - D, need_d) + 2 * dR, lim.dgen_step) + D) / 2   # CP-95: + 2·dR
    if gen == "rim":                                    # CP-96: подшипник на min радиусе эксцентрика
        fit = [b["D"] for k, b in bears.items() if not k.startswith("_")
               and b["d"] >= need_d - 1e-9]
        if fit and min(fit) + 2 * lim.rim_t_min > 2 * R - D + 1e-9:
            R = (_ceil(min(fit) + 2 * lim.rim_t_min, lim.dgen_step) + D) / 2
            by = "обод"
        MB1 = ptk_force.torque(n, z, a, R, D, rol["l"], rol.get("type", "roller"),
                               {"C0": 1000.0, "B": rol["l"]}, lim, lim.rows)["M_B"] / 1000
        bk, r.rim = rim_pick(2 * R - D, rol["l"], a, MB1, need_d, bears, lim,
                             M_tgt=float(m_req) if m_req else None,      # Д-209
                             hb=float(hb or 0.0))                        # Д-237: Д-226 и в отборе
        brg = bears.get(bk) if bk else None
        if brg is None:
            r.errors.append(f"обод .18: нет подшипника с d >= {need_d:.1f} и D <= "
                            f"{2 * R - D - 2 * lim.rim_t_min:.1f} мм, проходящего натяг (CP-96)")
        else:
            r.bearing = bk
            r.id, r.geom = config_id(u, rol, lim, holes, fast, brg, gen, dR, hb, fill, mat)
            if r.rim.get("b_over", 0) > 1e-9:             # Д-203: кольцо шире обода
                r.warnings.append(f"подшипник {bk} шире обода .18 на {r.rim['b_over']:g} мм "
                                  f"(бурт под кольцо {r.rim['shoulder']:g} мм сверх пояса, Д-226) "
                                  f"(B {brg['B']:g} > b {rol['l']:g}); C_eff {r.rim['C_eff']:g}, "
                                  f"C0_eff {r.rim['C0_eff']:g} кН — кольцо опирается на {min(brg['B'], rol['l']):g} мм")
            if rol["l"] > brg["B"] + 1e-9:                # CP-96: обод шире подшипника
                r.warnings.append(f"обод .18 шире подшипника {bk}: {rol['l']:g} > {brg['B']:g} мм — "
                                  f"консоль {((rol['l'] - brg['B']) / 2):.2f} мм на сторону (OQ-48)")
            if r.rim.get("brg_pass") is False:            # Д-209: никто не прошёл — показан запасной
                r.warnings.append(f"подшипник {bk} не прошёл Д-200 при M {r.rim['M_t']:g} Н·м: "
                                  + "; ".join(w["txt"] for w in r.rim.get("brg_why") or []))
    if dR > 1e-9:                                       # CP-95: R_Σ поднят под требуемый момент
        by = "M_req"
    rho_k = ptk_profile.curv_radius_min(a, R, z)
    d_root = 2 * (R + a) + D
    r.n, r.z, r.a_w, r.R_sum, r.R_by = n, z, round(a, 3), round(R, 3), by
    r.Dgen = round(2 * R - D, 2)
    r.d_root, r.d_tip = round(d_root, 2), round(2 * (R - a) + D, 2)
    r.alpha_max = round(ptk_profile.alpha_max(a, R, z), 1)
    r.r_tip = round(min(rho_k, 1e3) - D / 2, 3)
    r.sep_web = round(2 * (R - SEP_K * a) * math.sin(math.pi / n) - D, 2)
    mono = lim.ring_joint == "mono"                     # CP-136b (Д-178): монолит на зубьях
    if mono:
        rg, rerr = {"d_bc": 0.0, "d_out": _ceil(d_root + 2 * lim.ring_t_min, lim.d_out_step),
                    "t_hold": 0.0, "label": f"{int(lim.ring_teeth)} торц. зубьев"}, []
        band = lim.ring_t_min / 2                       # Drol_max: 4·band = 2·ring_t_min
    else:
        rg, rerr = ring(d_root, holes, fast, lim, wall)
        band = _band(holes, fast, wall)                 # CP-136d: только для bolts
    r.errors += rerr
    if lim.d_out_max:                                   # None / 0 — без предела габарита (Д-43)
        r.Drol_max = math.floor((lim.d_out_max - 4 * band) / (d_root / D) * 100) / 100
        if rg["d_out"] > lim.d_out_max:
            r.errors.append(f"D {rg['d_out']:g} > {lim.d_out_max:g}: тела Dш {D:g} при n={n} "
                            f"с отверстиями {rg['label']} не вмещаются; Dш max ≈ "
                            f"{r.Drol_max:g} мм (OQ-05)")
    if lim.ring_ov_mode != "off":                       # CP-130 (Д-140): овализация венца .01
        s_al, s_src = _ring_allow(lim)
        d0 = rg["d_out"]
        fits = not lim.d_out_max or d0 <= lim.d_out_max + 1e-9
        # CP-142 (Д-173): D венца — не выше нужного: цель min(M_req, M без венца)
        tgt = m_req if ring_cap is None else min(m_req, ring_cap)
        pz = pitch_row(rol["l"], brg["B"] if brg else 0.0, hb)                    # Д-226
        if mono:                                        # CP-136b (Д-178): D от ring_t_min вверх
            d1, ro, r.joint = (mono_fit(n, z, a, R, d_root, u, rol["l"], lim, s_al, tgt, pz)[1:]
                               if fits else
                               (d0, ring_ov(n, z, a, R, d_root, d0, rol["l"], lim, s_al, pz),
                                teeth(d_root, d0, u, lim)))
            rg["t_hold"] = r.joint["M_z"]
            Lm = lim.rows * pz + (lim.rows + 1) * lim.row_gap      # длина монолита = B пакета
            r.joint["m"] = _mono_mass(d1, d_root, Lm, r.joint, lim)  # CP-136d (Д-180, Д-189)
            r.joint["L01"] = round(Lm + lim.ring_z_h, 2)             # Д-189: длина .01 (рез SE-1)
            r.joint["turned"] = bool(lim.d_out_max and d1 < lim.d_out_max - 1e-9)
            if fits and r.joint["turned"]:                          # Д-179: оба варианта в строке
                top = lim.d_out_max
                oa = ring_ov(n, z, a, R, d_root, top, rol["l"], lim, s_al, pz)
                ta = teeth(d_root, top, u, lim)
                r.joint["alt"] = {"D": top, "M_ov": oa["M_ov"], "M_z": ta["M_z"],
                                  "dm": round(_mono_mass(top, d_root, Lm, ta, lim) - r.joint["m"], 2)}
        else:
            d1, ro = (ring_fit(n, z, a, R, d_root, d0, rol["l"], lim, s_al, tgt, pz) if fits
                      else (d0, ring_ov(n, z, a, R, d_root, d0, rol["l"], lim, s_al, pz)))
        up = round(d1 - d0, 6)
        r.ring_ov = {**ro, "sig_src": s_src, "d_out0": d0, "ring_up": up,
                     "target": round(tgt, 1)}
        if lim.ring_grade and s_src == "limits":
            r.warnings.append(f"венец .01: у марки {lim.ring_grade} нет σ₋₁ в materials.yaml — "
                              f"[σ] из limits.ring_sigma_m1 (OQ-36, CP-130)")
        if lim.ring_ov_mode == "pack":
            r.warnings.append("венец .01: схема pack — венцы связаны на радиальный сдвиг; верно "
                              "только при торцевых зубьях (Д-144, CP-134), оценка до МКЭ (OQ-51)")
        if lim.ring_ov_mode == "mono":
            r.warnings.append(f"венец .01: схема mono — монолит-оболочка (Власов), опора — "
                              f"{lim.ring_teeth} торцевых зубьев у ряда 1; оценка до K-mono "
                              f"(CP-136c, OQ-51)")
            if mono and lim.d_out_max and d1 < lim.d_out_max - 1e-9:
                r.warnings.append(f"венец .01: D {d1:g} < {lim.d_out_max:g} — наружный Ø точится, "
                                  f"стенка {(d1 - d_root) / 2:.2f} мм; тонкая стенка — после Р-2, "
                                  f"n_τ ≥ 2 (Д-151, OQ-51)")
        if up > 1e-9:                                   # Д-80: другой D — другой ID
            rg["d_out"] = d1
            r.id, r.geom = config_id(u, rol, lim, holes, fast, brg, gen, dR, hb, fill, mat,
                                     ring_up=up)
    if lim.rows != len(lim.row_phases):
        r.errors.append("число рядов не совпадает с фазировкой")
    ph = phasing(z, n, holes, lim)
    for row in ph["rows"]:
        row["s_arc_mm"] = round(row["s"] * math.pi * rg["d_bc"] / 360, 3)
    r.holes, r.d_bc, r.t_hold = rg["label"], rg["d_bc"], rg["t_hold"]
    r.ring_variants, r.phasing = ph["variants"], ph["rows"]
    r.parts = ring_parts(r.id, ph)
    r.d_out = round(rg["d_out"], 2)
    pitch = pitch_row(rol["l"], brg["B"] if brg else 0.0, hb)   # Д-40; Д-226: пояс — зазор
    r.width = round(lim.rows * pitch + (lim.rows + 1) * lim.row_gap, 1)
    if not r.errors and (brg is not None or gen == "eccentric"):    # Д-46: детали .02, .03
        r.sep = ptk_parts.separator(n, R, a, D, rol["l"], pitch, r.phasing, lim, SEP_K)
        r_asm = (None if lim.sep_asm_gap is None else
                 (r.Dgen / 2 + a + lim.sep_asm_gap, r.d_tip / 2 - lim.sep_asm_gap))  # Д-150
        r.sep["band"] = ptk_parts.sep_band(r.sep, d_root, lim, fill, r_asm)  # CP-98; CP-134
        r.sep_t = round(r.sep["r_out"] - r.sep["r_in"], 3)   # CP-118
        r.warnings += r.sep["band"].pop("warnings")
        if fill:                                        # CP-95b: CAD утолщения пояса нет
            r.warnings.append(f"сепаратор: пояс до t_max {r.sep['band']['t']:g} мм — CAD пояса нет (OQ-46)")
        eb = {**brg, "m_rim": r.rim["m_g"]} if r.rim else brg      # CP-96: масса обода
        r.ecc = ptk_parts.eccentric(n, a, D, rol, eb, r.phasing, lim, gen, R)
        r.warnings += r.ecc.pop("warnings")
        r.parts += ptk_parts.parts(r.id, r.ecc)
        if r.rim:                                        # CP-96: обод .18 — по одному на ряд
            r.parts.append({"id": f"{r.id}.18", "name": "обод генератора", "variant": "",
                            "rows": list(range(1, lim.rows + 1))})
        if True:                                        # Д-223: шайбы .05 и при монолите (зазоры)
            d_out_sp = r.d_out if not mono else round(float(r.d_root) - 2 * lim.spacer_gap, 3)
            d_clr = (r.geom.get("fastener") or {}).get("d_clear", 0.0)   # mono: крепежа нет
            r.spacer = ptk_parts.spacers(d_root, d_out_sp, r.d_bc, d_clr,
                                         rol["l"], pitch, lim.rows, lim)
            r.warnings += r.spacer.pop("warnings")
            r.parts += ptk_parts.spacer_parts(r.id, r.spacer, lim.rows)
            r.errors += ptk_parts.sep_gap_check(r.sep, r.spacer, lim, rol["l"], hb,
                                                (brg or {}).get("B", 0.0))     # Д-240/Д-244: ошибка геометрии
    if (brg is not None or gen == "eccentric") and not r.errors:
        bt = {**brg, "B": rol["l"]} if gen == "rim" else brg       # CP-96: дорожка обода = l
        t = ptk_force.torque(n, z, a, R, D, rol["l"], rol.get("type", "roller"), bt, lim,
                             lim.rows)
        r.M_H, r.M_B = t["M_H"], t["M_B"] or 0.0
        r.k_sep = t["k_sep"]
        r.M_body_gen, r.M_body_ring = t["M_g"], t["M_v"]             # CP-98
        cand = [(r.M_H, "контакт"), ((r.t_hold, "зубья венца") if mono      # CP-136b: K в M_z
                                     else (round(r.t_hold / holes.safety, 1), "крепление"))]
        if brg is not None:
            cand.append((r.M_B, "подшипник"))
        if r.rim:                                        # CP-96: овализация обода — свой предел
            cand.append((r.rim["M_ov"], "обод"))
        if r.ring_ov:                                    # CP-130 (Д-140): овализация венца .01
            r.ring_ov, r.fea["M_ov"] = fea.ring_status(r, lim)   # CP-139 (Д-155): метка, C
            r.M_ov = r.ring_ov["M_ov"]
            cand.append((r.M_ov, "венец (овализация)"))
            if r.fea["M_ov"].get("status") == fea.ST_OK:        # Д-266: K-mono сверено — статусный текст
                r.warnings = [("венец .01: mono — оболочка (Власов + кручение, Сен-Венан 0.63), "
                               "сверено K-mono (Д-264)")
                              if (w.startswith("венец .01: схема mono —") and "оценка до K-mono" in w)
                              else w for w in r.warnings]
        sep_in = (r.sep, t["k_sep"], D, rol["l"], rol.get("type", "roller"), lim.rows, R, a, lim,
                  mat)
        ref = {}
        if r.sep:                                        # Д-116, CP-94: предел сепаратора
            r.M_sep, r.sep_why = ptk_force.sep_limit(*sep_in)
            ref = ptk_force.sep_refs(*sep_in)            # CP-98: M_row, M_win
            r.M_row, r.M_body_win = ref["M_row"], ref["M_win"]
            cand.append((r.M_sep, "сепаратор"))
        r.M, r.M_by = min(cand, key=lambda c: (c[0], c[1] in RING_BY))  # CP-142: при равенстве венец не ограничитель
        if r.sep:                                       # CP-151 (Д-294): зона зубьев `.02D`
            rz = None if not lim.nut_D else lim.nut_D / 2 + lim.sep_asm_gap   # Д-296: сборка (без D.10/2)
            kem = _duty_tooth(lim, ((bears.get(r.bearing) or {}).get("type") if r.bearing else None)
                              or rol.get("type", "roller"))["k_em"]             # Д-297 п. 3: пик k_em·M
            Mb_z = r.M if lim.duty_basis == "rated" else max(r.M, r.M_req or 0.0)   # Д-268: база пика
            tj = ptk_join.teeth_join(r.M, r_out=r.sep["r_out"], lim=lim, M_b=Mb_z, k_em=kem, r_asm=rz)
            if tj["ok"]:
                r.sep["band"]["z_out"] = dict(tj["pick"], z0=r.sep["length"])
                r.sep["band"].pop("z_out_why", None)
            else:
                r.sep["band"]["z_out"] = None
                r.sep["band"]["z_out_why"] = tj["by"]                              # для xlsx: «—» с причиной
                r.warnings.append(f"сепаратор: зубья .02D — {tj['by']} (CP-151, Д-294)")
            if not lim.nut_D:                                                      # Д-297 п. 5
                r.warnings.append("сепаратор: зубья .02D — сборка .02D не проверена (nut_D не задан, Д-297)")
        rest = [c for c in cand if c[1] not in RING_BY]   # CP-136b: зубья тоже зависят от D
        if (ring_cap is None and r.ring_ov and r.ring_ov.get("ring_up", 0) > 1e-9
                and min(rest)[0] < m_req - 1e-9):        # CP-142 (Д-173): M_req недостижим
            r2 = calc(u, rid, rol, lim, holes, fast, bears, gen, dR, hb, fill, m_req, mat,
                      ring_cap=min(rest)[0])             # без венца — D только до M без венца
            r2.warnings.append(f"венец .01: D подобран под M без венца {min(rest)[0]:g} "
                               f"< M_req {m_req:g} Н·м (Д-173)")
            return r2
        r.fea = fea.marks(cand, r.fea)                   # CP-139: метка у каждого предела
        if mono and r.joint.get("rm"):                  # CP-135 (Д-181): зубья и перемычка .07A
            Mb = r.M if lim.duty_basis == "rated" else max(r.M, r.M_req or 0.0)   # Д-268: база duty
            du = _duty_tooth(lim, (brg or {}).get("type") or rol.get("type", "roller"))
            tc = tooth_check(r.joint, r.M, u, lim, sig_al=(r.ring_ov or {}).get("sig_allow"),
                             T_eq=(du["t_eq"] * Mb if du["t_eq"] is not None else None),
                             f_d=du["f_d"], k_em=du["k_em"], M_b=Mb)   # Д-268: duty — t_eq·M_b, пик k_em·M_b
            r.warnings += tc.pop("tooth_warn", [])
            r.joint.update(tc)
            if not r.joint["tooth_ok"]:
                r.errors.append(f"зубья венца: запас {r.joint['tooth_use']:g} по «{r.joint['tooth_by']}» "
                                f"< 1 при M {r.M:g} Н·м (CP-135, Д-181)")
        r.calib_rev = fea.registry(lim)["calib_rev"]
        if r.rim:                                        # CP-96: прогиб обода при принятом M, мм
            r.rim["dfl"] = (round(r.rim["dfl_allow"] * r.M / r.rim["M_ov"], 4)
                            if r.rim["M_ov"] else 0.0)
        if r.ring_ov:                                    # CP-130: прогиб, σ и люфт при принятом M
            o = r.ring_ov
            o["w"] = round(o["w_allow"] * r.M / o["M_w"], 4) if o["M_w"] else 0.0
            o["sig"] = round(o["sig_allow"] * r.M / o["M_s"], 1) if o["M_s"] else 0.0
            o["lost"] = round(o["w"] * 5400 / (n * a), 2)   # ′: Δθ ≈ w·π/(2·n·a_ω)
        body = [(r.M_body_gen, "генератор"), (r.M_body_ring, "венец")]
        r.M_by_body = min(body + ([(r.M_body_win, "окно")] if r.sep else []))[1]
        if r.sep:
            eta = round(r.M_sep / (lim.rows * r.M_row), 3) if r.M_row else 0.0
            r.sep_chk = {**ptk_force.sep_check(r.M, *sep_in), **ref,
                         "M_pack": r.M_sep, "eta_pack": eta}
        if r.M < lim.M_min:
            r.errors.append(f"M {r.M:g} < M_min {lim.M_min:g} Н·м, ограничивает: {r.M_by} (Д-41)")
    if gen == "eccentric":                               # Д-45
        r.tech += (["Т2", "Т3"] if rol.get("type") == "ball" else []) + ["Т4"]
    r.ok = not r.errors
    if brg is not None and lim.duty:                 # Д-201/Д-202: ресурс — справочно
        prof, drev = bearings.duty_profile(lim.duty)
        if float(getattr(lim, "life_k", 1.0) or 1.0) != 1.0:   # Д-246: запас ресурса сверх L_req
            prof = {**prof, "L_req_h": float(prof.get("L_req_h", 0.0)) * lim.life_k}
        m_ref = m_req if m_req and r.M + 1e-6 >= m_req else r.M
        bl = {**brg, "C": r.rim["C_eff"]} if r.rim.get("C_eff") else brg      # Д-203
        r.life = bearings.life(bl, _p1(r, brg, lim), m_ref, prof, drev)
        lk = float(getattr(lim, "life_k", 1.0) or 1.0)
        if r.life.get("L_req_h") is not None:                   # Д-249: база и множитель явно
            r.life["life_k"] = lk
            r.life["L_req_base"] = round(float(r.life["L_req_h"]) / lk)
        if r.life["ok"] is None:
            r.warnings.append(f"подшипник {r.bearing}: {r.life['why']}")
        elif not r.life["ok"]:
            r.warnings.append(f"ресурс L10h {r.life['L10h']:,} < L_req {r.life['L_req_h']:,} ч "
                              f"(подшипник {r.bearing}, {drev}; Д-201)")
    return r


def solve(u, rid, rol, gen, bears, lim, mounts, fast, m_req, mat=None):
    """CP-95 (Д-116 п. 2, Д-121), CP-95b, CP-99: обратная постановка для (u, тело, генератор)
    при целевом моменте m_req (вариант limits.u_calc → u → M_req).

    Переменные: крепление × dR (шаг r_step до r_up_max или D > d_out_max) × пояс (hb из
    band_h_list, на каждом hb сначала без fill, затем fill — пояс до t_max). dR идёт вверх (D растёт
    монотонно); пояс перебирается, только пока ограничивает сепаратор (иначе hb не поможет).
    Первое dR с M ≥ M_req — кандидат крепления с наименьшим hb; из кандидатов — наименьший
    (D, B, −M): габарит, затем длина пакета (масса на шаге 1 не считается, Д-48).
    Нет кандидата — реализуемая строка с наибольшим M (при равном — меньшие D, B) и ошибкой
    с потолками M_H, M_win, крепления, подшипника: что именно не пускает к M_req."""
    M_req, best, top, first = float(m_req), None, None, None
    by_mount = {}                                   # CP-115: наибольший M по креплению
    n_up = int(round(lim.r_up_max / lim.r_step)) if lim.r_step > 0 else 0
    tiers = [(hb, f) for hb in (lim.band_h_list or (0.0,)) for f in (False, True)]
    for key, h in mounts.items():
        topk = 0.0
        hit = False
        for i in range(n_up + 1):
            for hb, f in tiers:
                r = calc(u, rid, rol, lim, h, fast, bears, gen, round(i * lim.r_step, 6), hb, f,
                         m_req, mat)
                r.mount = key
                if r.excluded:                          # Т1/Т5 не зависят от dR, пояса, крепления
                    return r
                first = first or r
                if r.ok and (top is None or (r.M, -r.d_out, -r.width) > (top.M, -top.d_out, -top.width)):
                    top = r
                if r.ok:
                    topk = max(topk, r.M)               # CP-115: потолок этого крепления
                if r.ok and r.M >= M_req - 1e-9:
                    if best is None or (r.d_out, r.width, -r.M) < (best.d_out, best.width, -best.M):
                        best = r
                    hit = True
                    break
                if not r.ok or r.M_by != "сепаратор":   # пояс не поможет: ошибка или предел не сепаратор
                    break
            if hit or (lim.d_out_max and r.d_out > lim.d_out_max):
                break                                   # больший dR — больший D: дальше смысла нет
        by_mount[key] = topk
    if best is not None:
        return best
    top = top or first
    mono = lim.ring_joint == "mono"                     # CP-136b: у зубьев запас внутри M_z
    sf = 1.0 if mono or top.mount not in mounts else mounts[top.mount].safety
    tops = ", ".join(f"{k} {v:g}" for k, v in by_mount.items() if v) or "нет реализуемых"
    top.errors.append(f"M_req {M_req:g} Н·м не достигнут: наибольший M {top.M:g} ({top.M_by or '—'}); "
                      f"потолки — контакт M_H {top.M_H:g}, тело/окно M_win {top.M_body_win:g}, "
                      f"{'зубья' if mono else 'крепление'} {top.t_hold / sf:.1f}, "
                      f"венец M_ov {top.M_ov:g}, подшипник {top.M_B:g} Н·м "
                      f"(dR ≤ {lim.r_up_max:g}, hb ≤ {max(lim.band_h_list or (0.0,)):g} мм, "
                      f"по креплениям наибольший M: {tops} Н·м; CP-95b, CP-115)")
    top.ok = False
    return top


def _sep_at(sep, l, pitch, lim):
    """Сепаратор под другую длину тела l при том же n, R, a, D (CP-116): окно h = l + sep_gap,
    шаг рядов pitch, пояса пересчитывает вызывающий."""
    h = l + lim.sep_gap
    rows = [{"row": w["row"], "cage": w["cage"],
             "z0": round(lim.row_gap + k * (pitch + lim.row_gap) + (pitch - h) / 2, 3)}
            for k, w in enumerate(sep["rows"])]
    return {**sep, "h": round(h, 3), "rows": rows,
            "length": round(len(rows) * pitch + (len(rows) + 1) * lim.row_gap, 3)}


def sep_scan(r, lim, bears, rol):
    """CP-116 (Д-127): длина тела под M_req своей категории и M_sep в пределах M_req, Н·м.

    Перебирается только l: n, R_Σ, a_ω, D_ш, материал, ряды зафиксированы строкой; l меняет
    окно h, шаг рядов max(l, B подш.) + hb и пояса. Ёмкость контакта ∝ l, изгиб перемычки на
    пролёте L = h ∝ l² — у M_sep(l) есть максимум. Длина наращивается только до M_req категории:
    если сепаратор держит M_req уже при коротком теле, длиннее брать незачем — категория остаётся
    компактной, а больший момент — отдельная категория с большим M_req. Поэтому в строке печатается
    наименьшая l, при которой M_sep ≥ M_req (l_req), и M_sep, ограниченный M_req (M_cap).
    Контроль: при l из каталога скан обязан дать M_sep строки, иначе — предупреждение."""
    if not r.sep or not r.M_sep or not r.k_sep or not r.sep.get("rows"):
        return 0.0, 0.0
    kind, mat = rol.get("type", "roller"), (r.sep_mat or None)
    bB = ((bears.get(r.bearing) or {}).get("B", 0.0) or 0.0) if r.bearing else 0.0
    l0, M0 = float(rol["l"]), 0.0
    cap = float(r.M_req or 0.0)                     # CP-116: цель категории — предел наращивания
    best, best_l, hit = 0.0, 0.0, 0.0
    n_st = int(round((lim.sep_l_scan_max - lim.sep_l_scan_min) / lim.sep_l_scan_step))
    for i in range(n_st + 1):
        l = round(lim.sep_l_scan_min + i * lim.sep_l_scan_step, 3)
        if l < r.Drol - 1e-9:                       # короче диаметра — не ролик
            continue
        sep = _sep_at(r.sep, l, pitch_row(l, bB, r.hb), lim)   # Д-240: шаг как в calc
        r_asm = (None if lim.sep_asm_gap is None else
                 (r.Dgen / 2 + r.a_w + lim.sep_asm_gap, r.d_tip / 2 - lim.sep_asm_gap))
        sep["band"] = ptk_parts.sep_band(sep, r.d_root, lim, r.band_fill, r_asm)
        sep["band"]["z_out"] = (r.sep.get("band") or {}).get("z_out")   # Д-297 п. 5: зона зубьев не теряется
        # l-скан: sep — копия для оценки M_sep(l), r.sep не подменяется; z_out строки остаётся как был
        # посчитан в calc при окончательных sep и M (self_test проверяет, что скан его не меняет)
        M, _ = ptk_force.sep_limit(sep, r.k_sep, r.Drol, l, kind, lim.rows, r.R_sum, r.a_w, lim, mat)
        if abs(l - l0) < 1e-9:
            M0 = M
        if M > best + 1e-9:
            best, best_l = M, l
        if not hit and cap > 0 and M >= cap - 1e-9:  # сепаратор дорос до M_req — дальше не растим
            hit = l
    if M0 and abs(M0 - r.M_sep) > 0.2:              # скан должен воспроизводить строку
        r.warnings.append(f"скан длины: M_sep при l {l0:g} мм = {M0:g} против {r.M_sep:g} в строке — "
                          f"расхождение (CP-116)")
    l_req = hit or best_l
    M_cap = min(best, cap) if cap > 0 else best
    # CP-116: что делать с длиной — только то, что меняет решение (B или недостижение M_req)
    dB = lim.rows * (max(l0, bB) - max(l_req, bB))
    if cap > 0 and not hit:
        if r.ok:                                  # недостижение уже в ошибке строки — не дублируем
            r.warnings.append(f"длина под M_req {cap:g}: сепаратор не держит ни при какой l ≤ "
                              f"{lim.sep_l_scan_max:g} мм — наибольший M_sep {best:g} при l {best_l:g} "
                              f"(CP-116)")
    elif cap > 0 and l_req < l0 - lim.sep_l_scan_step / 2 and dB > 1e-9:
        r.warnings.append(f"длина под M_req {cap:g}: сепаратор держит уже при l {l_req:g} мм (каталог "
                          f"{l0:g}) — пакет можно укоротить по B на {dB:g} мм (CP-116)")
    elif cap > 0 and l_req > l0 + lim.sep_l_scan_step / 2:
        r.warnings.append(f"длина под M_req {cap:g}: при каталоге l {l0:g} мм M_sep {M0:g} < M_req, "
                          f"нужно l {l_req:g} мм"
                          + (f" (B +{abs(dB):g} мм)" if dB > 1e-9 else "") + " (CP-116)")
    return l_req, M_cap



# ─── Д-208: кэш оптимальной длины тела ─────────────────────────────────────────
_L_CACHE = {"path": None, "data": None, "dirty": False, "hit": 0, "miss": 0, "verify": 0, "bad": []}
L_CACHE_REV = 7          # Д-213/Д-239/Д-244/Д-267/Д-268: 7 — tooth_check (duty, пиковый σ_eq, предупреждения)
PROGRESS = {"quiet": False, "t0": None}                 # Д-210


def _hms(s):
    s = int(max(0, s))
    return f"{s // 3600:d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def _prog(msg, sub=False):
    """Д-210: строка прогресса в stderr, flush; --quiet отключает. Без перерисовки — годится для логов."""
    if PROGRESS["quiet"]:
        return
    import sys, time
    now = time.time()
    if PROGRESS["t0"] is None:
        PROGRESS["t0"] = now
    tail = "" if sub else f" | {_hms(now - PROGRESS['t0'])}"
    print(f"[{time.strftime('%H:%M:%S')}] {msg}{tail}", file=sys.stderr, flush=True)


def _l_cache_path():
    return _Path(__file__).resolve().parents[1] / "specs" / "ptk_l_cache.yaml"


def _lim_digest(lim):
    import dataclasses, hashlib, json
    raw = dataclasses.asdict(lim) if dataclasses.is_dataclass(lim) else dict(vars(lim))
    if float(raw.get("life_k") or 1.0) == 1.0:
        raw.pop("life_k", None)              # Д-246: дефолт не меняет digest (ID и l-ключи прежние)
    if float(raw.get("ring_twist") or 0.0) == 0.0:
        raw.pop("ring_twist", None)          # Д-259: дефолт не меняет digest (l-ключи прежние)
    if float(raw.get("ring_twist_fea") or 1.0) == 1.0:
        raw.pop("ring_twist_fea", None)      # Д-259
    if float(raw.get("ring_tw_edge") or 0.0) == 0.0:
        raw.pop("ring_tw_edge", None)        # Д-263: дефолт не меняет digest
    if abs(float(raw.get("ring_tw_edge_fea") or 0.63) - 0.63) < 1e-12:
        raw.pop("ring_tw_edge_fea", None)    # Д-263
    return hashlib.sha1(json.dumps(raw, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _digest(obj):
    import dataclasses, hashlib, json
    enc = lambda o: dataclasses.asdict(o) if dataclasses.is_dataclass(o) else str(o)
    return hashlib.sha1(json.dumps(obj, sort_keys=True, default=enc).encode()).hexdigest()[:16]


def _l_key(lim, u, r0, gen, mount, mounts, fast, m_req, mat, bears):
    """Д-213 (R-4): ключ l_опт = ревизии + limits + тело (без l) + крепление (значения) + fast +
    M_req + материал целиком + каталог подшипников (rim_pick зависит от него напрямую)."""
    import hashlib
    body = {k: r0.get(k) for k in GEOM_ROLLER if k != "l"}
    brg = {k: v for k, v in bears.items() if not k.startswith("_")}
    s = "|".join([str(L_CACHE_REV), str(GEOM_REV), _lim_digest(lim), str(u), _digest(body), gen,
                  str(mount), _digest(mounts), _digest(fast), f"{m_req:g}", _digest(mat or {}),
                  _digest(brg)])
    return hashlib.sha1(s.encode()).hexdigest()[:20]


def _life_q(r):
    """Д-244: запас ресурса min(1, L10h/L_req_h); нет данных — 1 (нейтрально)."""
    lf = getattr(r, "life", None) or {}
    lh, lr = float(lf.get("L10h") or 0.0), float(lf.get("L_req_h") or 0.0)
    return round(min(1.0, lh / lr), 2) if lh > 0 and lr > 0 else 1.0


def _l_crit(r, l):
    """Д-212/Д-239/Д-244: ok -> подшипник прошёл Д-200 -> запас ресурса -> масса строки -> D -> l.
    Не ok: сначала без ошибок (габарит), затем наибольший M, затем то же. Масса —
    ptk_parts.row_mass (как в Excel). Без ресурса критерий менял проходящий подшипник на
    запасной ради массы (u=50 R_D4x12: 16016 -> 6-7000113, L10h 21.6 -> 10.3 тыс. ч)."""
    m = round(float(ptk_parts.row_mass(r)[0] or 0.0), 2)
    D = float(r.d_out or 0.0)
    fail = 1 if (getattr(r, "rim", None) or {}).get("brg_pass") is False else 0
    if r.ok:
        return (0, fail, -_life_q(r), m, D, l)
    return (2 if r.errors else 1, -float(r.M or 0.0), fail, -_life_q(r), m, l)


def _l_bounds(r0, lim):
    """Д-212 (R-6): диапазон поиска l -> (lo, l_max, что ограничило). B_max — маршрут .01 (Д-191)."""
    d = float(r0["d"])
    lo = max(d, lim.sep_l_scan_min)
    hb0 = min(lim.band_h_list or (0.0,))
    cand = [(float(lim.sep_l_scan_max), "sep_l_scan_max"),
            (lim.l_ld_max * d, f"l_ld_max·d = {lim.l_ld_max:g}·{d:g}")]
    bm = _b_max(lim)
    if bm:
        cand.append(((bm[0] - (lim.rows + 1) * lim.row_gap) / lim.rows - hb0, f"B_max {bm[0]:g} ({bm[1]})"))
    hi, why = min(cand)
    return lo, max(lo, hi), why


def l_cache_load(rebuild=False):
    """Д-208: кэш l_опт по геометрии (аналог кэша МКЭ). Файл `specs/ptk_l_cache.yaml`;
    удалить файл или задать PTK_L_CACHE_REBUILD=1 — перестроить. Кэшируется только l:
    M_sep и остальное всегда считаются по выбранной длине."""
    import os
    if _L_CACHE["data"] is not None:
        return _L_CACHE["data"]
    p = _l_cache_path()
    data = {}
    if not rebuild and not os.environ.get("PTK_L_CACHE_REBUILD") and p.exists():
        try:
            got = yaml.safe_load(p.read_text(encoding="utf-8"))
            if isinstance(got, dict):
                data = got
        except Exception:
            data = {}
    _L_CACHE.update(path=p, data=data)
    return data


def l_cache_save():
    if not _L_CACHE.get("dirty") or _L_CACHE.get("data") is None:
        return
    p = _L_CACHE.get("path") or _l_cache_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(_L_CACHE["data"], allow_unicode=True, sort_keys=True), encoding="utf-8")
    _L_CACHE["dirty"] = False


def _search_l(rid, r0, u, gen, bears, lim, mounts, fast, m_req, mat, grp=(), tag=""):
    """Д-208 + Д-212 (R-5/R-6): перебор l на настоящей геометрии, без раннего выхода.
    Диапазон [lo, l_max] (_l_bounds). Сетка — точки излома M(l): каталожные l группы,
    B − rim_brg_b_over и B/rim_brg_b_max_k подшипников каталога (на них strict Д-203 открывает
    следующий подшипник), плюс равномерно через 2 мм; затем ±2 мм вокруг двух лучших.
    -> (l, строка, info для кэша)."""
    lo, hi, hi_why = _l_bounds(r0, lim)
    q = lambda x: round(round(x * 2) / 2, 3)                   # сетка 0.5 мм
    pts = {q(lo), q(hi)} | {q(float(p["l"])) for _, p in grp}
    for k, b in bears.items():
        if not k.startswith("_") and b.get("B"):
            pts |= {q(b["B"] - lim.rim_brg_b_over), q(b["B"] / max(lim.rim_brg_b_max_k, 1e-9))}
    x = lo
    while x <= hi + 1e-9:
        pts.add(q(x))
        x += 2.0
    seen = {}

    def probe(l):
        if l not in seen:
            r = solve(u, rid, dict(r0, l=float(l)), gen, bears, lim, mounts, fast, m_req, mat)
            seen[l] = (_l_crit(r, l), r, l)
            _prog(f"  {tag} l {l:g}: D {r.d_out:g} B {r.width:g} M {float(r.M or 0):.1f}"
                  f"{' ok' if r.ok else ''} [{len(seen)}]", sub=True)
        return seen[l]

    for p in sorted(p for p in pts if lo - 1e-9 <= p <= hi + 1e-9):
        probe(p)
    st = max(1.0, lim.sep_l_scan_step)
    for c in sorted(seen.values(), key=lambda c: c[0])[:2]:
        x = c[2] - 2.0
        while x <= c[2] + 2.0 + 1e-9:
            if lo - 1e-9 <= x <= hi + 1e-9:
                probe(q(x))
            x += st
    best = min(seen.values(), key=lambda c: c[0])
    return best[2], best[1], {"lo": lo, "hi": hi, "hi_why": hi_why, "probes": len(seen)}


def _fit_len(u, cand, grp, gen, bears, lim, mounts, fast, m_req, mat=None):
    """Д-208: длина тела — переменная поиска вместе с геометрией, l_опт — из кэша.

    CP-116 (sep_scan) менял l внутри сепаратора, построенного под каталожную длину, поэтому
    «наибольший M_sep» зависел от взятого тела (R_D8x8 — 129 при l 9, R_D8x16 — 283 при l 20).
    Здесь l ищется на настоящей геометрии (solve на каждую l). Результат кладётся в кэш по
    ключу геометрии: при попадании берётся одна l и считается один solve; M_sep — всегда по
    фактической длине. Перестроить кэш: удалить specs/ptk_l_cache.yaml или PTK_L_CACHE_REBUILD=1."""
    base = _pick(cand)
    r0, rid = grp[0][1], grp[0][0]
    if base.excluded or r0.get("type") != "roller" or not base.sep:
        return base
    if base.ok and base.M_by != "сепаратор":
        return base
    key = _l_key(lim, u, r0, gen, base.mount, mounts, fast, float(m_req or 0.0), mat, bears)
    cache = l_cache_load()
    ent = cache.get(key)
    run = lambda x: solve(u, rid, dict(r0, l=float(x)), gen, bears, lim, mounts, fast, m_req, mat)
    if isinstance(ent, dict) and ent.get("rev") == L_CACHE_REV:
        l = float(ent["l"])
        _L_CACHE["hit"] += 1
        r = run(l)
        if _L_CACHE["verify"] > 0:                    # Д-213: --l-cache-verify N — первые N попаданий
            _L_CACHE["verify"] -= 1
            lo, hi, _ = _l_bounds(r0, lim)
            st = max(1.0, lim.sep_l_scan_step)
            for x in (l - st, l + st):
                if lo - 1e-9 <= x <= hi + 1e-9 and _l_crit(run(x), x) < _l_crit(r, l):
                    _L_CACHE["bad"].append(f"u={u} {rid} {gen} M_req {float(m_req or 0):g}: l {l:g} "
                                           f"из кэша хуже соседней {x:g} (ключ {key})")
    else:
        l, r, info = _search_l(rid, r0, u, gen, bears, lim, mounts, fast, m_req, mat, grp=grp,
                               tag=f"u={u} {rid}")
        ent = cache[key] = {"l": float(l), "rev": L_CACHE_REV, **info}
        _L_CACHE["dirty"] = True
        _L_CACHE["miss"] += 1
        l_cache_save()                                  # Д-208: копим кэш даже при прерванном прогоне
    r.roller = min(grp, key=lambda q: abs(float(q[1]["l"]) - l))[0]
    r.sep_l_req = l
    r.sep_M_cap = min(r.M_sep, float(m_req)) if m_req else r.M_sep
    if abs(float(r0["l"]) - l) > lim.sep_l_scan_step / 2 + 1e-9:
        r.warnings.append(f"длина тела {l:g} мм не каталожная (каталог {float(r0['l']):g}) — "
                          f"тело .04 по размеру, Д-208 (кэш l)")
    if ent.get("hi") is not None and l >= float(ent["hi"]) - 0.25:
        r.warnings.append(f"длина тела {l:g} мм упёрлась в предел поиска: {ent.get('hi_why')} (Д-212)")
    return r


def _roller_groups(rl):
    """CP-116: тела одного диаметра (и типа) — одна группа: длина перебирается внутри каталога."""
    g = {}
    for rid, rol in rl.items():
        g.setdefault((rol.get("type", "roller"), float(rol["d"])), []).append((rid, rol))
    return list(g.values())


def _pick(cands):
    """CP-116: лучшее тело каталога для заданного диаметра.

    Под M_req — наименьший (D, B) среди реализуемых (как solve); без M_req — наибольший M;
    реализуемых нет — наибольший M. Отброшенные длины — в warnings выбранной строки."""
    exc = [c for c in cands if c.excluded]
    ok = [c for c in cands if c.ok and not c.excluded]
    if ok and any(c.M_req for c in ok):
        best = min(ok, key=lambda c: (c.d_out, c.width, -c.M))
    elif ok:
        best = min(ok, key=lambda c: (-c.M, c.d_out, c.width))
    elif not exc:
        best = min(cands, key=lambda c: (-(c.M or 0), c.d_out, c.width))
    else:
        return exc[0]
    drop = [c for c in cands if c is not best and not c.excluded]
    if drop:
        best.warnings.append(
            f"тело Ø{float(cands[0].Drol):g}: из каталога выбрана {best.roller} "
            f"(M {best.M:g}, D {best.d_out:g}, B {best.width:g}); отброшена "
            + ", ".join(f"{c.roller} (M {c.M:g})" for c in drop) + " — CP-116")
    return best


def sweep(rollers, bears, lim, mounts, fast, mode="first_ok", mats=None):
    """Д-33, Д-42: для (u, тело, генератор) — все крепления (all) или первое прошедшее (first_ok).
    CP-99/CP-101: перечни тел, креплений и генераторов берутся из слоя u_calc (ALL.ALL → u.ALL →
    вариант); для u с вариантами — обратная постановка solve() по каждому варианту (u, M_req).
    CP-116 (Д-127): тела одного диаметра — одна группа, из каталога берётся лучшее (длина тела не
    печатается по вариантам); в строке — l_опт и наибольший M_sep того же диаметра."""
    import time as _time
    out = []
    for u in lim.u_list:
        variants = lim.u_calc.get(u) or {}
        if variants:                                    # CP-99: обратная постановка по вариантам
            jobs = []
            for m, prm in sorted(variants.items()):
                rl, ms, gs = _scope(prm, rollers, mounts, lim, f"u_calc[{u}][{m:g}]")
                vl = _variant_limits(lim, prm)
                for ref in _mat_scope(prm, vl):        # CP-102: материалы варианта
                    mt = _mat(vl, ref, mats)
                    for grp in _roller_groups(rl):     # CP-116: одна строка на диаметр
                        for gen in gs:
                            # CP-115: all — строка на крепление, иначе вторая плита теряется молча
                            for key, h in (ms.items() if mode == "all" else [(None, None)]):
                                jobs.append((m, vl, mt, grp, gen, ms if key is None else {key: h}))
            _prog(f"calc u={u}: вариантов {len(variants)}, заданий {len(jobs)}")   # Д-210
            t_u = _time.time()
            for i, (m, vl, mt, grp, gen, one) in enumerate(jobs, 1):
                _prog(f"calc u={u}/{m:g} тело {i}/{len(jobs)} {grp[0][0]} {gen} …")
                cand = [solve(u, rid, rol, gen, bears, vl, one, fast, m, mt) for rid, rol in grp]
                row = (_fit_len(u, cand, grp, gen, bears, vl, one, fast, m, mt)
                       if gen == "rim" else _pick(cand))
                out.append(row)
                l_txt = (f"l {float(grp[0][1]['l']):g}→{row.sep_l_req:g}" if row.sep_l_req else "l кат.")
                eta = (_time.time() - t_u) / i * (len(jobs) - i)
                _prog(f"calc u={u}/{m:g} тело {i}/{len(jobs)} {row.roller} | {l_txt} | M {float(row.M or 0):.1f}"
                      f"{' ok' if row.ok else ''} | кэш {_L_CACHE['hit']}/{_L_CACHE['hit'] + _L_CACHE['miss']}"
                      f" | ~{_hms(eta)}")
            continue
        prm = lim.u_def.get(u, {})
        _prog(f"calc u={u}: прямой расчёт")                                        # Д-210
        rl, ms, gs = _scope(prm, rollers, mounts, lim, f"u_calc[{u}].ALL")
        for ref in _mat_scope(prm, lim):                # CP-102: материалы слоя u
            mt = _mat(lim, ref, mats)
            for grp in _roller_groups(rl):              # CP-116: одна строка на диаметр
                for gen in gs:
                    by = {key: [] for key in ms}
                    one = []
                    for rid, rol in grp:
                        rs = []
                        for key, h in ms.items():
                            r = calc(u, rid, rol, lim, h, fast, bears, gen, mat=mt)
                            r.mount = key
                            rs.append(r)
                            by[key].append(r)
                        one.append(next((r for r in rs if r.ok), rs[0]))
                    out += [_pick(v) for v in by.values()] if mode == "all" else [_pick(one)]
    for r in out:                                       # CP-116: скан длины — по принятой строке
        if not r.excluded and r.sep and not r.sep_l_req:
            r.sep_l_req, r.sep_M_cap = sep_scan(r, lim, bears, rollers.get(r.roller) or {})
    _route_apply(out)
    keep, seen = [], {}          # Д-217: один ID — одна строка (варианты M_req одной геометрии)
    for r in out:
        k = (getattr(r, "u", None), getattr(r, "id", None), getattr(r, "mount", None),
             getattr(r, "gen", None))
        p0 = seen.get(k) if k[1] else None
        if p0 is None:
            if k[1]:
                seen[k] = r
            keep.append(r)
            continue
        a, b = float(getattr(p0, "M_req", 0) or 0), float(getattr(r, "M_req", 0) or 0)
        if b > a:
            p0.M_req = r.M_req
            if float(getattr(p0, "M", 0) or 0) + 1e-6 < b:              # Д-237: ok был при M_req a
                p0.warnings.append(f"после объединения M {float(p0.M or 0):g} < M_req {b:g} — "
                                   f"ok и ресурс посчитаны для M_req {a:g} (Д-217, Д-237)")
        note = f"варианты M_req {a:g}/{b:g} дали одну геометрию — строка объединена (Д-217)"
        for w in [note] + list(getattr(r, "warnings", []) or []):
            if w not in p0.warnings:
                p0.warnings.append(w)
    return keep

def two_stage(u, lim):
    """Д-11: u = u1·u2, обе ступени в u_min..u_max, ступени по возможности равны."""
    best = None
    for u1 in range(lim.u_min, lim.u_max + 1):
        u2 = min(max(round(u / u1), lim.u_min), lim.u_max)
        key = (abs(u1 * u2 - u), abs(u1 - u2))
        if best is None or key < best[0]:
            best = (key, max(u1, u2), min(u1, u2))
    _, u1, u2 = best
    return {"u": u1 * u2, "u1": u1, "u2": u2, "exact": u1 * u2 == u,
            "ok": lim.u_min ** 2 <= u <= lim.u_max ** 2}


def _body(r):
    """M_body_* (CP-98): генератор / венец / окно, в скобках — первый контакт."""
    if not r.get("M_body_gen"):
        return "—"
    w = f"{r['M_body_win']:g}" if r.get("M_body_win") else "—"
    return f"{r['M_body_gen']:g} / {r['M_body_ring']:g} / {w} ({r['M_by_body']})"


_ROUTE = {}


def _route_res():
    """Д-191: ресурс маршрута .01, реально ограничивающий высоту -> (op, res, cap, margin) | None.
    Общий для _route_apply и _b_max (Д-212). Кэш на процесс."""
    if "v" in _ROUTE:
        return _ROUTE["v"]
    import yaml
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    res = yaml.safe_load((root / "specs/resources.yaml").read_text(encoding="utf-8"))["resources"]
    prods = yaml.safe_load((root / "specs/products.yaml").read_text(encoding="utf-8"))
    rt = ((prods.get("PTK") or {}).get("parts") or {}).get("01", {}).get("route") or []
    cand = []
    for o in rt:
        d0 = res.get(o.get("res")) or {}
        cv = ((d0.get("capability") or {}).get("part_max_h") or {}).get("value")
        if isinstance(cv, (int, float)):
            cand.append((float(cv), o))
    op = min(cand, key=lambda c: c[0])[1] if cand else None
    if not op:
        _ROUTE["v"] = None
        return None
    d = res[op["res"]] or {}
    cap = ((d.get("capability") or {}).get("part_max_h") or {}).get("value")
    _ROUTE["v"] = (op, d, cap, d.get("res_margin", 5.0))
    return _ROUTE["v"]


def _b_max(lim):
    """Д-212 (R-6): наибольшая длина пакета B по маршруту .01 = cap − z_h(mono) − res_margin."""
    rr = _route_res()
    if not rr or not isinstance(rr[2], (int, float)):
        return None
    z_h = float(lim.ring_z_h) if getattr(lim, "ring_joint", "bolts") == "mono" else 0.0
    mg = float(rr[3]) if rr[3] is not None else 0.0
    return float(rr[2]) - z_h - mg, f"{rr[0]['res']} {rr[2]:g} − z_h {z_h:g} − запас {mg:g}"


def _route_apply(rows):
    """CP-141 (Д-161): сверка высоты .01 с ресурсом маршрута — после расчёта.
    Сравнивается длина венца .01: B, у mono — B + z_h (Д-189). M, ID, M_req не меняются;
    код «Р1» — в Статус (tech), жёсткий режим только при fixed: true (внешний ресурс)."""
    rr = _route_res()                              # у .01 это ЭЭО SE-1, а не токарная (400)
    if not rr:
        return rows
    op, d, cap, margin = rr                        # Д-161: res_margin по умолчанию 5.0
    fixed = bool(d.get("fixed"))
    for r in rows:
        g = getattr(r, "geom", None) or {}
        z_h = float((g.get("ring_joint") or {}).get("z_h") or 0.0)
        h = round(float(r.width) + z_h, 3)
        r.route = {"op": op.get("op"), "res": op["res"], "h": h, "cap": cap, "fixed": fixed,
                   "margin": (round(float(cap) - h, 3) if isinstance(cap, (int, float)) else None)}
        if cap is None:
            r.route["status"] = "требует подтверждения"
            r.warnings.append(f"Р1: высота реза {op['res']} не задана — {h:g} мм требует подтверждения")
            continue
        cap = float(cap)
        if h > cap + 1e-9:
            code = f"Р1: B {h:g} > высота реза {op['res']} {cap:g}"
            r.route["status"] = "требует расширения"
            r.tech.append(code)
            if fixed:
                r.excluded, r.ok = code, False
            r.warnings.append(code + (" — неисполнимо (ресурс внешний)" if fixed else ""))
        elif margin is None:
            r.route["status"] = "требует подтверждения"
            r.warnings.append(f"Р1: запас {cap - h:g} мм — res_margin не задан")
        elif cap - h < float(margin) - 1e-9:
            r.route["status"] = "запас тонкий"
            r.warnings.append(f"Р1: запас {cap - h:g} мм < res_margin {float(margin):g} "
                              f"(высота .01 {h:g}, ресурс {cap:g})")
        else:
            r.route["status"] = "в возможностях"
    return rows


def profile_table(rows):
    """Д-38: профиль и нагрузки по исполнениям (раздел SPEC-10)."""
    t = ["### Профиль и нагрузки по исполнениям (Д-38)", "",
         "R_о/R, R_в/R — (8), (9) при φ = 90° (α = α max), на 1 Н реакции генератора.", "",
         "| ID | $a_\\omega$ | $R_\\Sigma$ | $R_\\Sigma$ задан | $D_\\text{г}$ | α max, ° | "
         "$R_\\text{о}/R$ | $R_\\text{в}/R$ | r верш., мм | перемычка сеп., мм | "
         "M тела: генер. / венец / окно, Н·м (первый) | Статус |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        if not r["z"]:
            continue
        ro, rv = ptk_profile.contact_ratios(math.pi / 2, r["a_w"], r["R_sum"], r["z"])
        t.append(f"| {r['id']} | {r['a_w']} | {r['R_sum']} | {r['R_by']} | {r['Dgen']} | "
                 f"{r['alpha_max']} | {ro:.2f} | {rv:.2f} | {r['r_tip']} | {r['sep_web']} | "
                 f"{_body(r)} | {'OK' if r['ok'] else 'нет'}"
                 + (f"; {', '.join(r['tech'])}" if r.get('tech') else "") + " |")
    return "\n".join(t)


def phasing_table(lim, holes):
    """Таблица фазировки рядов и сдвигов сверловки для SPEC-10 (Д-19)."""
    order = pattern_order(holes)
    gaps = pin_gaps(holes)
    pins = (f", штифты Ø{holes.pin_d:g} в промежутках {gaps}" if gaps else ", без штифтов")
    head = (f"Сверловка венца: {holes.n}×{holes.bolt} через {360 / max(holes.n, 1):g}°{pins}; "
            f"порядок симметрии сверловки N = {order} (σ = {360 / order:g}°). "
            "Не зависит от тела качения, поэтому дана по u.")
    cols = ["u (z = u + 1)", "p, °", "g, °", "Венцов", "Ряд", "φ, °", "δ/p", "s, °",
            "Сепаратор, °", "Вариант"]
    rows = ["| " + " | ".join(cols) + " |",            # CP-106: разделитель — из шапки (было 11 на 10)
            "|" + "---|" * len(cols)]
    for u in lim.u_list:
        if not 2 <= u <= lim.u_max:
            continue
        ph = phasing(u + 1, u, holes, lim)
        for i, row in enumerate(ph["rows"]):
            lead = (f"| {u} | {ph['pitch']:g} | {ph['g']:g} | {ph['variants']} |"
                    if i == 0 else "| | | | |")
            rows.append(lead + f" {row['row']} | {row['phi']:g} | {row['delta_p']:g} | "
                        f"{row['s']:g} | {row['cage']:g} | {row['variant']} |")
    return head + "\n\n" + "\n".join(rows)


def to_rows(results, mounts):
    """Строки ptk_configs.yaml; M, M_by считаются в calc (Д-41); mounts — для совместимости."""
    return [asdict(r) for r in results]


def mreq_table(rows, lim, mark=None, cells=None):
    """CP-95, CP-99: решение под M_req по вариантам (u, M_req) — наименьший (D, B, −M) среди
    реализуемых строк; варианты — limits.u_calc → u → M_req."""
    pairs = sorted({(r["u"], round(float(r["M_req"]), 6)) for r in rows if r.get("M_req")})
    if not pairs:
        return ("не задано (`limits.u_calc` без вариантов `M_req`) — прямая постановка: M есть "
                "следствие габарита, а не вход.")
    t = ["| u | M_req, Н·м | ID | Тело | Генератор | Сепаратор | dR, мм | $R_\\Sigma$ | D | B | "
         "M, Н·м (огр.) | M_sep (огр. сепаратора) | M_ov, Н·м (огр. венца) |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for u, m in pairs:
        ok = [r for r in rows if r["u"] == u and r["ok"] and not r["excluded"]
              and abs(float(r["M_req"]) - m) < 1e-9]
        if not ok:
            t.append(f"| {u} | {m:g} | нет решения | — | — | — | — | — | — | — | — | — | — |")
            continue
        b = min(ok, key=lambda r: (r["d_out"], r["width"], -r["M"]))
        gen = (b["bearing"] + (" + обод" if b["gen"] == "rim" else "")
               if b["gen"] in ("bearing", "rim") else "эксцентрик")
        sep_c, ov_c = cells(b) if cells else ("—", "—")
        t.append(f"| {u} | {m:g} | `{b['id']}` | {b['roller']} | {gen} | {(b.get('sep_mat') or {}).get('ref') or '—'} | {b['dR']:g} | "
                 f"{b['R_sum']:g} | {b['d_out']:g} | {b['width']:g} | {b['M']:g} ({b['M_by']}) | "
                 f"{sep_c} | {ov_c} |")
    return "\n".join(t)


def tech_md():
    """Расшифровка техкодов (Д-45) для SPEC-10."""
    L = ["| Код | Пара | Следствие для расчёта | Обоснование |", "|---|---|---|---|"]
    L += [f"| {k} | {p} | {e} | {w} |" for k, (p, e, w) in TECH.items()]
    return "\n".join(L)


def self_test():
    """Проверки ПО на фиксированных параметрах (не зависят от ptk_input.yaml)."""
    lim, holes = PtkLimits(), RingHoles()
    fast = {"M4": {"d_clear": 4.5, "dk": 7.0, "F_M": 4.1}}
    bears = {f"T{d}": {"d": d - 12.0, "D": float(d), "B": 7.0, "C": 5.0, "C0": 5.0}
             for d in range(19, 121)}                      # шаг D 1 мм: R_Σ ≈ R_Σ min
    b = {"type": "roller", "d": 5.0, "l": 8.0}

    def c(u, h=holes, rol=b):
        return calc(u, "t", rol, lim, h, fast, bears)

    r = c(19)                                             # z = 20 кратно 4
    assert r.ok, r.errors
    assert r.z == 20 and r.n == 19 and r.a_w == 1.0       # Д-31, a_ω = 0.2·D_ш
    assert r.R_by == "подрез" and r.r_tip >= lim.r_tip_min - 1e-3, (r.R_by, r.r_tip)
    assert abs(r.d_root - r.d_tip - 4 * r.a_w) < 0.02
    assert 75.0 < r.d_out < 100.0 and r.d_out == int(r.d_out), r.d_out   # Д-35
    assert 25.0 < r.alpha_max < 40.0, r.alpha_max          # ≈ √(2·a_k)
    assert r.sep_web >= lim.sep_web_min - 1e-6
    assert r.bearing and r.Dgen == bears[r.bearing]["D"], (r.bearing, r.Dgen)   # Д-40
    assert abs(2 * r.R_sum - r.Dgen - r.Drol) < 1e-3
    assert r.width == 4 * 8.0 + 5 * lim.row_gap
    sp = [p for p in r.parts if ".05" in p["id"]]                 # Д-53: шаг = l — один вариант
    assert ([p["id"][-4:] for p in sp] == [".05A", ".05B"] and sp[0]["pos"] == [0, 4]
            and sp[1]["pos"] == [1, 2, 3]), sp   # Д-223: торцевые тоньше на sep_gap/2
    assert abs(sum(x["h"] for x in r.spacer["pos"]) + 4 * (8.0 + lim.sep_gap) - r.width) < 1e-6, r.spacer
    assert r.M > 0 and r.M_by in ("контакт", "подшипник", "крепление", "сепаратор"), (r.M, r.M_by)
    assert r.M <= min(r.M_H, r.M_B, r.t_hold / holes.safety, r.M_sep) + 0.1       # Д-41, Д-116
    assert r.M_sep > 0 and r.sep_chk["sig_b"] <= r.sep_chk["sig_allow"], r.sep_chk   # CP-94
    # CP-116 (Д-127): скан длины тела того же диаметра — максимум M_sep не ниже строки, длина
    # внутри сетки limits.sep_l_scan_*, при длине из каталога скан воспроизводит M_sep строки
    zo0 = copy.deepcopy(r.sep["band"].get("z_out"))          # Д-297 п. 5: z_out — по окончательным sep и M
    assert zo0 is None or (zo0["z0"] == r.sep["length"] and abs(zo0["r_out"] - r.sep["r_out"]) < 1e-3
                           and zo0["M_b"] == round(r.M, 1)), zo0
    assert zo0 is not None or r.sep["band"].get("z_out_why"), r.sep["band"]
    l_req, M_cap = sep_scan(r, lim, bears, b)
    assert r.sep["band"].get("z_out") == zo0, "l-скан изменил z_out строки"
    assert lim.sep_l_scan_min <= l_req <= lim.sep_l_scan_max and M_cap >= r.M_sep, (l_req, M_cap, r.M_sep)
    assert not [w for w in r.warnings if "скан длины" in w], r.warnings
    assert (l_req, M_cap) == sep_scan(r, lim, bears, b) and len(r.sep["rows"]) == lim.rows
    # CP-115 (Д-130): недостижение M_req перечисляет потолки по всем креплениям, а не только по
    # выбранному; в mount_mode: all каждая плита даёт свою строку
    t115 = solve(19, "t", b, "bearing", bears, lim, {"A": holes, "B": holes}, fast, 1e6)
    assert not t115.ok and "по креплениям наибольший M: A " in " ".join(t115.errors), t115.errors
    assert 12 < t115.M < 400, t115.M
    # CP-116 (Д-127): скан ограничен M_req категории — длина наращивается только до цели
    rc = calc(19, "t", b, lim, holes, fast, bears, "bearing", 0.0, 0.0, False, 300.0)
    l_c, M_c = sep_scan(rc, lim, bears, b)
    assert M_c <= 300.0 + 1e-9, (M_c, rc.M_sep)
    assert l_c <= l_req + 1e-9 or rc.M_sep >= 300.0, (l_c, l_req, rc.M_sep)
    # CP-98: шаг ряда = l (B 7 < l 8) — пояс 0.95 мм лимитирует; усиление пояса поднимает M_sep,
    # ID не меняется (sep_band_t не в GEOM_LIMITS до CAD пояса, OQ-46)
    rr = calc(19, "t", b, PtkLimits(sep_band_t=3.0), holes, fast, bears)
    assert r.sep_chk["lim_elem"] == "пояс" and rr.sep["band"]["t"] == 3.0, (r.sep_chk, rr.sep)
    assert rr.M_sep > 1.2 * r.M_sep and rr.id == r.id, (rr.M_sep, r.M_sep)
    rh = calc(19, "t", b, lim, holes, fast, bears, "bearing", 0.0, 2.0, True)   # CP-95b: пояс
    assert rh.width == r.width + 4 * 2.0, (rh.width, r.width)
    assert rh.sep["band"]["h_mid"] == round(r.sep["band"]["h_mid"] + 2.0, 3), rh.sep["band"]
    assert rh.sep["band"]["t"] == rh.sep["band"]["t_max"] and rh.id != r.id, rh.sep["band"]
    assert rh.M_sep > r.M_sep, (rh.M_sep, r.M_sep)
    assert not calc(19, "t", b, PtkLimits(M_min=1e6), holes, fast, bears).ok
    assert not calc(19, "t", b, lim, holes, fast, {}).ok                         # нет подшипника
    assert c(19, rol={**b, "a_w": 0.5}).alpha_max < r.alpha_max   # меньше a_ω — меньше α
    assert c(19, rol={**b, "wall_min": 8.0}).d_out > r.d_out       # wall_min тела
    e = calc(19, "t", b, lim, holes, fast, {}, "eccentric")      # Д-42: каталог не нужен
    assert e.ok and not e.bearing and e.gen == "eccentric", e.errors
    assert e.Dgen >= lim.shaft_d_min + 2 * (e.a_w + lim.ecc_wall_min) - 1e-9
    assert abs(2 * e.R_sum - e.Dgen - e.Drol) < 1e-3 and e.M_B == 0.0
    assert e.M_by in ("контакт", "крепление", "сепаратор") and e.id != r.id, (e.M_by, e.id)
    assert e.width == 4 * 8.0 + 5 * lim.row_gap
    assert "Т4" in e.tech and not r.tech, (e.tech, r.tech)
    m = calc(19, "t", b, lim, holes, fast, bears, "rim")             # CP-96: обод .18
    assert m.ok and m.bearing and m.gen == "rim" and m.rim, m.errors
    assert bears[m.bearing]["D"] <= m.Dgen - 2 * lim.rim_t_min + 1e-9
    assert m.Dgen >= e.Dgen - 1e-9 and m.id not in (e.id, r.id), (m.Dgen, e.Dgen)
    assert bears[m.bearing]["d"] >= lim.shaft_d_min + 2 * (m.a_w + lim.ecc_wall_min) - 1e-9
    assert m.M_B > 0 and m.rim["M_ov"] > 0 and m.M <= min(m.M_B, m.rim["M_ov"], m.M_H) + 0.1
    assert m.rim["s_fit"] <= lim.rim_sigma_fit and m.rim["b"] == b["l"]
    assert m.ecc["t"] == bears[m.bearing]["B"]            # эксцентрик несёт только подшипник
    assert any(p["id"] == m.id + ".18" for p in m.parts), m.parts
    assert calc(19, "t", {"type": "ball", "d": 3.0, "l": 3.0}, lim, holes, fast, bears,
                "rim").excluded == "Т5"                           # CP-96: жёлоба на ободе нет
    bb = c(10, rol={"type": "ball", "d": 2.0, "l": 2.0})          # Д-45: шарик на подшипнике
    assert not bb.ok and bb.excluded == "Т1" and not bb.errors, bb
    be = calc(10, "t", {"type": "ball", "d": 2.0, "l": 2.0}, lim, holes, fast, {}, "eccentric")
    assert not be.excluded and be.tech == ["Т2", "Т3", "Т4"], be.tech
    assert tech_md().count("| Т") == len(TECH)
    big = calc(100, "t", b, PtkLimits(d_out_max=None, u_list=(10, 100)), holes, fast, {},  # Д-119: u=100 — свой список
              "eccentric")
    assert big.ok and big.d_out > 110.0 and big.Drol_max == 0.0, big.errors   # Д-43
    try:
        load_config({"limits": {"gen_types": ["magnet"]}, "ring_mounts": {"x": {}}, "fasteners": {}})
        raise AssertionError("неизвестный gen_types принят")
    except ValueError:
        pass
    rb = c(10, rol={"type": "roller", "d": 2.0, "l": 2.0})
    assert bears[rb.bearing]["d"] >= lim.shaft_d_min + 2 * (rb.a_w + lim.ecc_wall_min) - 1e-9
    assert r.ring_variants == 1, r.phasing
    assert not c(5).ok and not c(100).ok
    r = c(120)
    assert not r.ok and "двухступенчат" in r.errors[0]
    assert two_stage(200, lim)["u"] == 200 and two_stage(200, lim)["exact"]
    assert c(63).Drol_max < 5.0
    assert (lim.u_min, lim.u_max) == (lim.u_list[0], lim.u_list[-1])   # Д-119: диапазон из u_list
    assert (PtkLimits(u_list=(12, 30, 45)).u_min, PtkLimits(u_list=(12, 30, 45)).u_max) == (12, 45)
    try:
        load_config({"limits": {"u_min": 10, "u_list": [10, 20]}, "ring_mounts": {"x": {}},
                     "fasteners": {}})
        raise AssertionError("явный u_min в limits принят — диапазон задаётся только u_list (Д-119)")
    except ValueError:
        pass
    try:
        load_config({"limits": {"u_list": [20, 10]}, "ring_mounts": {"x": {}}, "fasteners": {}})
        raise AssertionError("u_list не по возрастанию принят")
    except ValueError:
        pass
    assert c(20, RingHoles(n=6)).ok                       # кратность 4 не нужна (Д-19)
    assert not c(20, RingHoles(n=40)).ok
    assert not c(20, RingHoles(bolt="M99")).ok
    h8 = RingHoles(n=8, pins=0)
    assert pattern_order(h8) == 8 and pattern_order(holes) == 2
    assert pattern_order(RingHoles(n=8, pins=4)) == 4
    ph = phasing(63, 62, holes, lim)
    assert ph["variants"] == 2 and abs(ph["rows"][1]["s"] - 180 / 126) < 1e-3, ph
    assert phasing(63, 62, h8, lim)["variants"] == 1
    ph = phasing(25, 24, RingHoles(n=5, pins=0), lim)
    assert ph["variants"] == 4 and abs(ph["rows"][1]["s"] - 10.8) < 1e-3, ph
    r = c(20)
    assert r.id.startswith("PTK-020-R5X8-8M4P2-") and len(r.id.split("-")[-1]) == 6, r.id
    assert c(20).id == r.id
    assert c(20, RingHoles(safety=3.0, mu=0.2)).id == r.id
    assert c(20, RingHoles(pin_d=4)).id == r.id
    assert c(20, RingHoles(pin_d=5.0)).id != r.id
    assert calc(20, "t", b, PtkLimits(a_k=0.15), holes, fast, bears).id != r.id
    assert roller_code({"type": "ball", "d": 2.5}) == "B2_5"
    assert [p["id"] for p in c(62).parts if ".01" in p["id"]] == [c(62).id + ".01A", c(62).id + ".01B"]
    rows = [asdict(c(20)), asdict(c(62))]
    assert find(rows, c(62).id + ".01B")["u"] == 62
    # CP-94: K20 = PTK-063-R3X8-22M6P2-C068EC (SPEC-10: 61819, 22×M6+2×Ø6, D ≤ 200) —
    # сепаратор ограничивает M: σ перемычки ≤ [σ], M_sep < M_H, M_by «сепаратор» (Д-116)
    k20 = calc(63, "R_D3x8", {"type": "roller", "d": 3.0, "l": 8.0}, PtkLimits(d_out_max=200.0),
               RingHoles(bolt="M6", n=22, pins=2, pin_d=6.0),
               {"M6": {"d_clear": 6.6, "dk": 10.0, "F_M": 9.3}},
               {"61819": {"d": 95.0, "D": 120.0, "B": 13.0, "C": 19.9, "C0": 18.8}})
    assert k20.ok and k20.id == "PTK-063-R3X8-22M6P2-C068EC", (k20.id, k20.errors)
    assert abs(k20.t_hold - 1740.7) < 0.1 and k20.sep["web"] == 3.015, (k20.t_hold, k20.sep)
    assert k20.M_by == "сепаратор" and k20.M == k20.M_sep < k20.M_H, (k20.M, k20.M_sep, k20.M_H)
    s20 = k20.sep_chk
    assert 120.0 < k20.M_sep < 300.0 and s20["by"] == "изгиб", (k20.M_sep, s20)
    assert s20["sig_b"] <= s20["sig_allow"] and s20["sig_H"] < s20["sigH_allow"], s20
    # CP-98: пояс K20 5.95 мм не лимитирует — M_sep как в CP-94 (188.1), предел — перемычка ряда 1
    assert abs(k20.M_sep - 188.1) < 0.2 and s20["lim_elem"] == "перемычка", (k20.M_sep, s20)
    assert s20["n_row_lim"] == 1 and k20.sep["band"]["h_mid"] == 5.95, (s20, k20.sep["band"])
    # CP-111: M_by = сепаратор — max(u_b, u_H) = 1 по определению (обе загрузки линейны по M);
    # расхождение — только округление M сепаратора до 0.1 в sep_check
    assert abs(max(s20["u_b"], s20["u_H"]) - 1.0) < 1e-3, (s20["u_b"], s20["u_H"])
    assert 0 < k20.M_row < k20.M_sep < 4 * s20["M_row_b"], (k20.M_row, k20.M_sep, s20)
    b20 = (k20.M_body_gen, k20.M_body_ring, k20.M_body_win)
    assert min(b20) > 0 and k20.M_H == min(b20[:2]) and k20.M <= min(b20), (b20, k20.M)
    assert k20.M_by_body in ("генератор", "венец", "окно") and s20["M_pack"] == k20.M_sep
    assert 0 < s20["eta_pack"] < 1, s20
    # CP-95 (Д-121): обратная постановка — dR поднимает R_Σ, ID меняется только при dR > 0
    e2 = calc(19, "t", b, lim, holes, fast, {}, "eccentric", 5.0)
    assert abs(e2.R_sum - e.R_sum - 5.0) < 1e-9 and e2.R_by == "M_req", (e2.R_sum, e.R_sum)
    assert e2.id != e.id and e2.d_out >= e.d_out and e2.geom.get("dR") == 5.0, (e2.geom, e.id)
    assert calc(19, "t", b, lim, holes, fast, {}, "eccentric", 0.0).id == e.id   # dR = 0 — ID прежний
    tgt = round(min(1.3 * e.M, 0.95 * e.M_H), 1)
    lq = PtkLimits(d_out_max=None, u_calc={19: {tgt: {}}, 10: {}, 63: {}},
                   u_list=(10, 19, 63))                                  # CP-99: таблица по u
    mts = {"a": holes, "b": RingHoles(bolt="M4", n=12)}
    s = solve(19, "t", b, "eccentric", {}, lq, mts, fast, tgt)
    assert s.ok and s.M >= tgt - 1e-9 and s.M_req == tgt and s.mount in mts, (s.M, s.dR, s.errors)
    sx = solve(19, "t", b, "eccentric", {}, lq, {"a": holes}, fast, 1e6)
    assert not sx.ok and "M_req" in sx.errors[-1], sx.errors
    assert "нет решения" not in mreq_table([asdict(s)], lq) and "нет решения" in mreq_table(
        [asdict(sx)], lq)                                                   # CP-99: по вариантам
    # CP-101 (Д-124): слои ALL.ALL -> u.ALL -> вариант; перечни mounts/rollers/gen_types
    lb, mb, _, _ = load_config({"limits": {"u_calc": {
        "ALL": {"ALL": {"mounts": ["M6x24P2"], "r_step": 2.0}},
        10: {"ALL": {"rollers": ["R_D8x16"]}, 500: {}, 700: {"mounts": ["M5x12P2"], "r_step": 0.5}},
        20: {}}}, "ring_mounts": {"M6x24P2": {}, "M5x12P2": {}}, "fasteners": {}})
    assert lb.u_list == (10, 20) and lb.u_calc[10][500.0]["r_step"] == 2.0, (lb.u_list, lb.u_calc)
    assert lb.u_calc[10][500.0]["rollers"] == ("R_D8x16",), lb.u_calc[10]
    assert lb.u_calc[10][700.0]["mounts"] == ("M5x12P2",) and lb.u_calc[10][700.0]["r_step"] == 0.5
    assert lb.u_calc[10][700.0]["rollers"] == ("R_D8x16",)      # слой u.ALL унаследован вариантом
    assert lb.u_def[20] == {"mounts": ("M6x24P2",), "r_step": 2.0}, lb.u_def[20]   # только ALL.ALL
    for badc in ({},                                    # пустая таблица
                 {"ALL": {"ALL": {}}},                  # только ALL — нет ни одного u
                 {"ALL": {"10": {}}, 10: {}},           # лишний ключ под ALL
                 {10: {100: {"mounts": ["НЕТ"]}}},      # крепления нет в ring_mounts
                 {10: {100: {"gen_types": ["nosuch"]}}},
                 {10: {100: {"mounts": "M6x24P2"}}},    # не список
                 {10: {100: {"nosuch": 1}}},            # неизвестный параметр
                 {10: {0: {}}}):                        # M_req <= 0
        try:
            load_config({"limits": {"u_calc": badc}, "ring_mounts": {"M6x24P2": {}},
                         "fasteners": {}})
        except ValueError:
            continue
        raise AssertionError(f"u_calc принял {badc}")
    lm, _, _, _ = load_config({"limits": {"u_calc": {10: {100: {"materials": ["38Х2МЮА:nitr"]}}}},
                               "ring_mounts": {"M6x24P2": {}}, "fasteners": {}})
    assert _parse_params("t", {"materials": ["40Х"]})["materials"] == ("40Х",), \
        "materials теряется в _parse_params (A-1)"
    assert _mat_scope({"materials": ["38Х2МЮА:nitr"]}, lm) == ("38Х2МЮА:nitr",), "materials — не перечень"
    assert _mat_scope({}, lm) == ("",), "марки по умолчанию нет — ожидался пустой ref"
    assert _mat(lm, "40Х")["m1_core"] == 509.0 and _mat(lm, "40Х")["src_m1"] == "materials"
    # CP-103 (Д-126): пределы слоя/ядра раздельно; в хэше только ref; смена σ не меняет ID
    m40 = _mat(lm, "40Х")
    assert m40["m1_core"] == 509.0 and m40["m1_case"] is None and m40["Hlim_core"] == 640.0, m40
    mn = _mat(lm, "38Х2МЮА:nitr")
    assert (mn["m1_case"], mn["m1_core"], mn["Hlim_case"], mn["depth"]) == \
        (608.0, 392.0, 1050.0, 0.4), mn
    g1 = geom_params(10, {"d": 3.0}, lm, RingHoles(), {}, mat=mn)
    g2 = geom_params(10, {"d": 3.0}, lm, RingHoles(), {}, mat={**mn, "m1_case": 700.0})
    assert g1 == g2 and g1["material"] == {"ref": "38Х2МЮА:nitr"}, g1
    assert _mat(PtkLimits(), "")["src_m1"] == "limits"
    lr = replace(PtkLimits(u_list=(32,)), u_range=(10, 63))
    assert (lr.u_min, lr.u_max) == (10, 63)
    try:                                        # CP-102: марки/состояния нет — ошибка
        _mat(lm, "НетТакой")
    except ValueError:
        pass
    else:
        raise AssertionError("нет ошибки на неизвестную марку в materials (CP-102)")
    try:                                                # rollers вне каталога — ошибка sweep
        sweep({"R_D3x8": {"type": "roller", "d": 3.0, "l": 8.0}}, {}, lb, mb, fast)
    except ValueError as e:
        assert "rollers" in str(e), e
    else:
        raise AssertionError("rollers вне каталога принят")
    bb3 = calc(19, "t", b, lim, holes, fast, bears, "bearing", 3.0)   # bearing: dR -> больший подшипник
    assert bb3.R_sum >= r.R_sum - 1e-9 and bb3.dR == 3.0 and "dR" not in bb3.geom, bb3.R_sum
    # CP-130 (Д-140): овализация венца — образец F84938 (Д-147) руками: M_w ≈ 826, k_ov ≈ 0.016
    sa = lim.ring_sigma_m1 / (lim.ring_K * lim.ring_S)
    o = ring_ov(32, 33, 1.4, 82.55, 174.9, 202.0, 20.0, lim, sa)
    assert 740.0 < o["M_w"] < 910.0 and o["by"] == "жёсткость", o
    assert 0.012 < o["k_ov"] < 0.020 and o["M_s"] > 1.5 * o["M_w"], o
    assert ring_ov(32, 33, 1.4, 82.55, 174.9, 203.0, 20.0, lim, sa)["M_w"] > o["M_w"]
    op = ring_ov(32, 33, 1.4, 82.55, 174.9, 202.0, 20.0, replace(lim, ring_ov_mode="pack"), sa)
    assert op["M_w"] > 50 * o["M_w"] and op["M_ov"] > 10 * o["M_ov"], (op, o)   # m = 2 гасится
    # CP-139 1b (Д-171): k_m снижает M_w (free ≈ −2 %, pack ≈ −7…−11 %), M_s не трогает
    o0 = ring_ov(32, 33, 1.4, 82.55, 174.9, 202.0, 20.0, replace(lim, ring_kappa=0.0), sa)
    assert 1.012 < o0["M_w"] / o["M_w"] < 1.03 and o0["M_s"] == o["M_s"], (o0, o)
    assert o0["k2"] == 1.0 and 1.012 < o["k2"] < 1.02, (o0["k2"], o["k2"])
    op0 = ring_ov(32, 33, 1.4, 82.55, 174.9, 202.0, 20.0,
                  replace(lim, ring_ov_mode="pack", ring_kappa=0.0), sa)
    assert 1.04 < op0["M_w"] / op["M_w"] < 1.13 and op0["M_s"] == op["M_s"], (op0, op)
    # CP-136 (Д-176): mono — предельные случаи оболочки и порядок free < mono < pack
    sh = (13.55, 94.225, 20.0, 25.0, 1.0, 0)
    L4 = 4 * 25.0 + 5 * 1.0
    one = ptk_force.mono_infl(2, (13.55, 94.225, 20.0, 20.0, 0.0, 0), 1)
    assert abs(one[0][0] - 1.0) < 1e-6, one              # одна полоса на всю длину — кольцо
    m4 = ptk_force.mono_infl(4, sh, 4)
    assert all(0.9 < sum(m4[i]) / (4 * 20.0 / L4) < 1.1 for i in range(4)), m4   # ≈ кольцо ширины B
    assert ptk_force.mono_infl(4, sh[:5] + (8,), 4) == m4  # N = 8 пропускает m = 4 (Д-152)
    m0 = ptk_force.mono_infl(2, sh, 4, memb=1e-9, h_max=0.5)
    assert all(abs(m0[i][i] - 1) < 0.05 for i in range(4)), m0   # без мембраны — free
    m2, m2p = ptk_force.mono_infl(2, sh, 4), ptk_force.mono_infl(2, sh[:5] + (8,), 4)
    assert all(m2p[i][i] < m2[i][i] for i in range(4)), (m2, m2p)  # зубья держат m = 2
    om = ring_ov(32, 33, 1.4, 82.55, 174.9, 202.0, 20.0, replace(lim, ring_ov_mode="mono"), sa, 25.0)
    assert o["M_w"] < om["M_w"] < op["M_w"] and 1.5 < om["M_w"] / o["M_w"] < 6.0, (o, om, op)
    km_ = om["k_mono"]
    assert km_["2"] < km_["3"] < km_["4"] and 0.9 < km_["4"] / (4 * 20.0 / L4) < 1.1, km_
    o0t = ring_ov(32, 33, 1.4, 82.55, 174.9, 202.0, 20.0,
                  replace(lim, ring_ov_mode="mono", ring_teeth=0), sa, 25.0)
    assert o0t["k_mono"]["2"] > km_["2"] and o0t["M_w"] < om["M_w"], (o0t, om)
    assert om["M_s"] > o["M_s"] and om["teeth"] == 8 and om["L"] == L4, om
    assert joint_self_test()
    r0 = c(19)                                            # положительный: M_ov в строке, M ≤ M_ov
    assert r0.ring_ov and r0.M_ov > 0 and r0.M <= r0.M_ov + 0.1, r0.ring_ov
    assert r0.ring_ov["ring_up"] == 0 and "ring_up" not in r0.geom
    kw = lim.ring_k_w * 0.5 * r0.M / r0.M_ov              # отрицательный: M_ov = M/2 — венец лимитирует
    rk = calc(19, "t", b, replace(lim, ring_k_w=kw), holes, fast, bears)
    assert rk.M_by == "венец (овализация)" and abs(rk.M - rk.M_ov) < 0.11, (rk.M_by, rk.M, rk.M_ov)
    assert rk.id == r0.id, "k_w не в хэше: ID не меняется"
    rt = calc(19, "t", b, replace(lim, ring_k_w=kw, d_out_max=None), holes, fast, bears,
              "bearing", 0.0, 0.0, False, 0.8 * r0.M)     # подбор D под M_req (Д-140)
    assert rt.d_out > r0.d_out and rt.M_ov >= 0.8 * r0.M - 0.1, rt.ring_ov
    assert rt.id != r0.id and rt.geom["ring_up"] == rt.ring_ov["ring_up"] > 0, rt.geom
    rn = calc(19, "t", b, replace(lim, ring_k_w=kw, d_out_max=r0.d_out), holes, fast, bears,
              "bearing", 0.0, 0.0, False, 0.8 * r0.M)     # некуда расти — венец ограничивает
    assert rn.d_out == r0.d_out and rn.M_by == "венец (овализация)" and rn.id == r0.id, rn.ring_ov
    # CP-142 (Д-173): M_req = 2·M недостижим (держит не венец) — D только до M без венца
    lk = replace(lim, ring_k_w=kw, d_out_max=None)
    rc = calc(19, "t", b, lk, holes, fast, bears, "bearing", 0.0, 0.0, False, 2.0 * r0.M)
    ru = calc(19, "t", b, lk, holes, fast, bears, "bearing", 0.0, 0.0, False, 2.0 * r0.M,
              ring_cap=float("inf"))                    # прежнее правило: цель = M_req
    assert rc.ring_ov["ring_up"] > 0 and rc.d_out < ru.d_out, (rc.ring_ov, ru.ring_ov)
    assert abs(rc.M - ru.M) < 0.11 and rc.M_ov >= rc.M - 0.11, (rc.M, ru.M, rc.M_ov)
    assert rc.ring_ov["target"] < 2.0 * r0.M and rc.id != ru.id
    assert any("Д-173" in w for w in rc.warnings), rc.warnings
    assert rt.ring_ov["target"] == round(0.8 * r0.M, 1)  # достижимый M_req — правило прежнее
    return True


if __name__ == "__main__":
    print(self_test())
