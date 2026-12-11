#!/usr/bin/env python3
"""
GridScout 6.6kV KEPCO — +2.0MW直接シミュレーション ＆ M1/M2厳格スコアリング ＆ ボロノイ空間需要推計エンジン
【設計原則】
1. M2スコア（純粋な空き余裕度: 0〜100点）とデータ確度バッジ（実測 / 上限保証 / 空間推計 / CSV推計）を完全分離。
   不確かさによる一律キャップは行わず、確度は独立バッジ＆UIフィルタで明示する。
2. 共有送電線・直上変圧器に複数変電所が連なる場合:
   - 最悪ケース上限チェック（共有全体ピーク+2MW < 当該容量×0.70）で数学的安全を自動証明（上限保証）
   - 上限保証に該当しない場合、ボロノイ配電圏（OSM建物・工場/商業/住宅・用途地域等）で需要ウェイトを
     空間按分して8,760hプロファイルを推計し、局所混雑リスクを検知する。
3. 関電公式「大規模上位系統増強必要地域マップ」はM1点数には混ぜず、独立バッジ＋除外フィルタで制御（案B確定）。
"""
from array import array
import math


def run_hourly_2mw_simulation(clean_hourly_scaled, op_cap: float, n1_firm_cap: float, bank: int, scaled_p99_fwd: float, scaled_peak_fwd: float) -> dict:
    """外れ値除外済み8,760hクリーンデータへの +2.0MW / +2.5MW 直接上乗せ物理シミュレーション"""
    if not clean_hourly_scaled or op_cap <= 0:
        return {k: None for k in (
            "sim2mw_normal_exceed_hours", "sim2mw_over70_hours", "sim2mw_over80_hours", "sim2mw_over90_hours",
            "sim2mw_n1_exceed_hours", "sim2mw_min_margin_mw", "sim2mw_min_margin_max_mw",
            "sim25mw_normal_exceed_hours", "sim25mw_over80_hours", "sim25mw_min_margin_mw",
        )} | {"simHours": 0}

    th70, th80, th90 = op_cap * 0.70, op_cap * 0.80, op_cap * 0.90
    exc2 = o70 = o80 = o90 = exc_n1 = exc25 = o80_25 = 0
    has_n1 = bank >= 2 and n1_firm_cap > 0

    for v in clean_hourly_scaled:
        load = v if v > 0.0 else 0.0
        s2, s25 = load + 2.0, load + 2.5
        if s2 > op_cap:
            exc2 += 1
        if s2 > th70:
            o70 += 1
        if s2 > th80:
            o80 += 1
        if s2 > th90:
            o90 += 1
        if (not has_n1) or (s2 > n1_firm_cap):
            exc_n1 += 1
        if s25 > op_cap:
            exc25 += 1
        if s25 > th80:
            o80_25 += 1

    return {
        "simHours": len(clean_hourly_scaled),
        "sim2mw_normal_exceed_hours": exc2, "sim2mw_over70_hours": o70,
        "sim2mw_over80_hours": o80, "sim2mw_over90_hours": o90,
        "sim2mw_n1_exceed_hours": exc_n1,
        "sim2mw_min_margin_mw": round(op_cap - (scaled_p99_fwd + 2.0), 2),
        "sim2mw_min_margin_max_mw": round(op_cap - (scaled_peak_fwd + 2.0), 2),
        "sim25mw_normal_exceed_hours": exc25, "sim25mw_over80_hours": o80_25,
        "sim25mw_min_margin_mw": round(op_cap - (scaled_p99_fwd + 2.5), 2),
    }


def compute_spatial_demand_weight(item_meta: dict, op_cap: float, infra_metrics: dict = None, pref_urban: bool = False) -> float:
    """
    ボロノイ配電圏／周辺1km立地指標から変電所ごとの相対需要ウェイトを算出する。
    共有パイプ（77kV送電線・直上変圧器）の8,760h潮流を配下変電所へ空間按分するための重み。
    - 建物数・工業面積・商業面積・住宅地率・生活道路延長が取得済なら実空間需要ウェイトを計算
    - 座標未確定・立地未評価の場合は運用容量×都市度係数をフォールバック利用
    """
    base_cap = max(5.0, float(op_cap or 20.0))
    if not infra_metrics:
        urban_mul = 1.25 if pref_urban else 0.95
        return round(base_cap * urban_mul, 2)

    tot_bldg = float(infra_metrics.get("totalBldgCount1km") or 0)
    ind_ha = float(infra_metrics.get("industrialAreaHa") or 0.0)
    comm_ha = float(infra_metrics.get("commercialAreaHa") or 0.0)
    res_pct = float(infra_metrics.get("residentialPct") or 0.0)
    res_road_km = float(infra_metrics.get("resRoad1kmKm") or 0.0)
    ind_bldg = float(infra_metrics.get("industrialBldgCount") or 0)
    forest_pct = float(infra_metrics.get("forestRatioPct") or 0.0)

    # 空間需要指数（工業・商業は単位面積あたり負荷が高く、森林優占・低開発地は低い）
    spatial_raw = (
        1.0
        + min(18.0, ind_ha * 0.45 + ind_bldg * 0.25)
        + min(16.0, comm_ha * 0.85)
        + min(14.0, res_pct * 0.22 + res_road_km * 0.25)
        + min(12.0, math.log1p(tot_bldg) * 1.4)
    )
    if forest_pct >= 55.0 and ind_ha < 3.0:
        spatial_raw *= 0.65

    # 容量ベース(50%)と実空間需要(50%)のハイブリッド（極端な過大・過小按分を防止）
    cap_factor = math.sqrt(base_cap / 25.0)
    return round(max(2.0, spatial_raw * (0.55 + 0.45 * cap_factor)), 2)


def compute_module_scores(
    *,
    bank: int, op_cap: float, unit_bank_cap: float, n1_firm_cap: float, n1_margin: float,
    est_fwd_margin: float, upper_status: str, upper_actual_util_pct, upper_sim2_exceed_hours: int,
    upper_inferred_by_distance: bool, inferred_upper_util_pct, sibling_count: int, upper_allocated_margin,
    m2_confidence: str, scaled_p99_fwd: float, scaled_evening_max: float,
    scaled_evening_p99: float, scaled_p50_fwd: float, actual_peak_rev, seasonal_stress: float,
    avail_self: float, avail_up: float, curtail: str, curtail_upper: str,
    sim_res: dict, manual_overlay, trend_ratio=None,
) -> dict:
    """
    M1（一次系統・供給余力: 0〜100点）と M2（8,760h実潮流・空き余裕度: 0〜100点）を算出。
    m2_confidence は 'dedicated_line' | 'upper_bounded' | 'voronoi_disagg' | 'csv_only' で
    独立バッジとして保持し、確度の違いによる不当な一律上限キャップは行わない。
    """
    sim2_exc = sim_res.get("sim2mw_normal_exceed_hours")
    sim2_o80 = sim_res.get("sim2mw_over80_hours")
    sim2_o70 = sim_res.get("sim2mw_over70_hours")
    sim2_n1 = sim_res.get("sim2mw_n1_exceed_hours")
    sim2_min_m = sim_res.get("sim2mw_min_margin_mw")

    # === M1：一次系統・供給余力（0〜100点 連続→1点刻み） ===
    if est_fwd_margin <= 0.0:
        m1_margin = 0.0
    elif est_fwd_margin < 2.0:
        m1_margin = (est_fwd_margin / 2.0) * 6.0
    elif est_fwd_margin < 10.0:
        m1_margin = 6.0 + (((est_fwd_margin - 2.0) / 8.0) ** 0.82) * 14.0
    else:
        m1_margin = 20.0 + 12.0 * min(1.0, math.log1p(est_fwd_margin - 10.0) / math.log1p(35.0))

    margin_ratio_2mw = (sim2_min_m / op_cap) if (sim2_min_m is not None and op_cap > 0) else max(0.0, est_fwd_margin - 2.0) / max(1.0, op_cap)
    m1_ratio = 14.0 * max(0.0, min(1.0, (margin_ratio_2mw - 0.08) / 0.48))

    if bank <= 1:
        m1_n1 = 0.0
    else:
        b_base = 8.0 if bank >= 4 else (7.0 if bank == 3 else 3.5)
        n1_pts = 0.0 if n1_margin <= 0.0 else ((n1_margin / 5.0) * 5.5 if n1_margin < 5.0 else 5.5 + 4.5 * min(1.0, math.log1p(n1_margin - 5.0) / math.log1p(25.0)))
        m1_n1 = b_base + n1_pts

    m1_unit = 10.0 * max(0.0, min(1.0, 1.0 - max(0.0, (2.0 / max(1.0, unit_bank_cap) - 0.08) / 0.28)))

    if upper_actual_util_pct is not None:
        up_base = 26.0 if upper_actual_util_pct <= 38.0 else (0.0 if upper_actual_util_pct >= 88.0 else 26.0 * (1.0 - (upper_actual_util_pct - 38.0) / 50.0))
        if upper_sim2_exceed_hours > 0:
            up_base = max(0.0, up_base - min(10.0, 3.0 + math.log1p(upper_sim2_exceed_hours) * 1.6))
    elif upper_inferred_by_distance and inferred_upper_util_pct is not None:
        raw_inf = 26.0 if inferred_upper_util_pct <= 38.0 else (0.0 if inferred_upper_util_pct >= 88.0 else 26.0 * (1.0 - (inferred_upper_util_pct - 38.0) / 50.0))
        up_base = min(22.0, 18.0 * 0.35 + raw_inf * 0.65)
    else:
        up_base = 20.0 if upper_status == "ample" else (14.0 if upper_status == "moderate" else 0.0)

    # 関電固有の上位系制約シグナル（当該空容量>0なのに上位考慮空容量=0、または上位系出力制御対象）
    upper_csv_pen = 0.0
    if avail_self > 0.0 and avail_up <= 0.0:
        upper_csv_pen += 4.0
    if "対象" in (curtail_upper or ""):
        upper_csv_pen += 3.0

    sib_pen = 0.0 if sibling_count <= 1 else ((sibling_count - 1) * 2.5 if sibling_count <= 4 else (9.0 + (sibling_count - 4) * 1.1 if sibling_count <= 9 else (15.0 + min(6.0, (sibling_count - 9) * 0.3) if sibling_count <= 29 else 22.0)))
    if upper_allocated_margin is not None and upper_allocated_margin < 3.0:
        sib_pen += 6.0
    m1_upper = max(0.0, up_base - sib_pen - upper_csv_pen)
    m1_raw = m1_margin + m1_ratio + m1_n1 + m1_unit + m1_upper

    ov_bonus, ov_pen, ov_warn = 0.0, 0.0, ""
    if manual_overlay:
        wz = manual_overlay.get("welcomeZoneStatus", "unknown")
        bess = int(manual_overlay.get("competingBessCount", 0) or 0)
        if wz == "early":
            ov_bonus = 2.0
            m1_raw += ov_bonus
        elif wz == "conditional":
            ov_pen += 6.0
        elif wz == "tight":
            ov_warn = "需要側公式情報:tight(余力逼迫)"
        if bess >= 1:
            ov_pen += min(24.0, bess * 8.0)
            ov_warn = f"{ov_warn} / " * bool(ov_warn) + f"先行BESS競合({bess}件)"
        if manual_overlay.get("competingDcNote"):
            ov_pen += 5.0
            ov_warn = f"{ov_warn} / " * bool(ov_warn) + "周辺DC競合あり"
        m1_raw = max(0.0, m1_raw - ov_pen)
    m1_before_cap = min(100.0, m1_raw)
    m1_raw = m1_before_cap

    m1_cap_reason = ""
    def cap_m1(lim, reason):
        nonlocal m1_raw, m1_cap_reason
        if m1_raw > lim:
            m1_raw = lim
            if not m1_cap_reason:
                m1_cap_reason = reason

    if bank <= 1: cap_m1(35.0, "1バンク構成(N-1冗長なし)")
    if est_fwd_margin < 2.0: cap_m1(35.0, f"厳格順潮流空き不足({est_fwd_margin}MW)")
    if upper_status == "tight": cap_m1(35.0, "上位系統逼迫または兄弟按分限界")
    if manual_overlay and manual_overlay.get("welcomeZoneStatus") == "tight": cap_m1(35.0, "需要側公式情報(ウェルカムゾーンtight)")
    if n1_margin < 1.0: cap_m1(42.0, f"N-1実効空き不足({n1_margin}MW)")
    if upper_allocated_margin is not None and upper_allocated_margin < 1.5: cap_m1(50.0, f"上位按分上限逼迫({upper_allocated_margin}MW)")
    if manual_overlay and int(manual_overlay.get("competingBessCount", 0) or 0) >= 2: cap_m1(55.0, f"先行BESS複数競合({manual_overlay['competingBessCount']}件)")
    if sibling_count >= 30: cap_m1(64.0, f"上位系統大規模相乗り(兄弟{sibling_count}件・上限64点)")
    elif upper_allocated_margin is not None and upper_allocated_margin < 3.0: cap_m1(68.0, f"上位按分上限狭小({upper_allocated_margin}MW)")
    elif sibling_count >= 10: cap_m1(74.0, f"上位系統多数相乗り(兄弟{sibling_count}件・Sランク不可)")
    elif sibling_count >= 5: cap_m1(79.0, f"上位系統相乗り注意(兄弟{sibling_count}件・上限79点)")
    m1 = int(round(max(0.0, min(100.0, m1_raw))))

    # === M2：8,760h直接/空間推計シミュ ＆ 実潮流ダイナミクス（0〜100点・確度と分離） ===
    m2_detail, n_max_pct, n_p99_pct, n_n1_pct = {}, None, None, None
    spike, cap35, n1_flag = False, False, ("ok" if bank >= 2 else "single_bank")
    has_hourly = (m2_confidence in ("dedicated_line", "upper_bounded", "voronoi_disagg")) and (sim_res.get("simHours", 0) >= 24)

    if has_hourly:
        m2_status = "measured" if m2_confidence in ("dedicated_line", "upper_bounded") else "spatial_est"
        a_u = scaled_p99_fwd / max(1.0, op_cap)
        n_u = scaled_evening_p99 / max(1.0, op_cap)
        nm_u = scaled_evening_max / max(1.0, op_cap)
        nn1_u = (scaled_evening_p99 / max(1.0, n1_firm_cap)) if (bank >= 2 and n1_firm_cap > 0) else 1.20
        p50_u = scaled_p50_fwd / max(1.0, op_cap)
        n_max_pct, n_p99_pct, n_n1_pct = round(nm_u * 100, 1), round(n_u * 100, 1), round(nn1_u * 100, 1)
        spike = (nm_u - n_u) >= 0.15

        annual_pts = 30.0 if a_u <= 0.25 else (0.0 if a_u >= 0.88 else 30.0 * (1.0 - (a_u - 0.25) / 0.63))
        night_pts = 25.0 if n_u <= 0.22 else (0.0 if n_u >= 0.85 else 25.0 * (1.0 - (n_u - 0.22) / 0.63))

        sim_pts, eh, o80, o70 = 22.0, int(sim2_exc or 0), int(sim2_o80 or 0), int(sim2_o70 or 0)
        if eh > 0: sim_pts -= min(22.0, 10.0 + math.log1p(eh) * 4.0)
        if o80 > 0: sim_pts -= min(20.0, ((o80 / 400.0) ** 0.65) * 18.0)
        if o70 > 200: sim_pts -= min(5.0, ((o70 - 200) / 1000.0) * 5.0)
        if sim2_min_m is not None and sim2_min_m < 4.0: sim_pts -= min(8.0, max(0.0, (4.0 - sim2_min_m) * 2.0))
        sim_pts = max(0.0, sim_pts)

        p50_pts = 7.0 * max(0.0, min(1.0, (0.68 - p50_u) / 0.48))
        sea_pts = 6.0 * max(0.0, min(1.0, (1.55 - seasonal_stress) / 0.50))

        if n_u > 0.70 or eh > 0 or o80 >= 100:
            rev_bonus = 0.0
        else:
            rev_bonus = min(10.0, min(6.5, (float(actual_peak_rev or 0.0) / max(1.0, op_cap)) * 12.0) + 2.5 * max(0.0, min(1.0, (10.0 - avail_self) / 10.0)) + (1.0 if "有" in curtail else 0.0))

        m2_raw = annual_pts + night_pts + sim_pts + p50_pts + sea_pts + rev_bonus
        m2_cap_reason = ""

        # 上位送電線自体が+2MWで超過している場合は物理的に減点（空間推計でも上流詰まりは確実に反映）
        if upper_sim2_exceed_hours > 0:
            up_pen = min(18.0, 6.0 + math.log1p(upper_sim2_exceed_hours) * 2.5)
            m2_raw = max(0.0, m2_raw - up_pen)

        # 過去複数年トレンドで急成長（+20%超）している共有送電線は軽微な注意減点
        trend_pen = 0.0
        if trend_ratio is not None and trend_ratio >= 1.20:
            trend_pen = min(6.0, (trend_ratio - 1.20) * 20.0)
            m2_raw = max(0.0, m2_raw - trend_pen)

        n1_pen, n1_eh = 0.0, int(sim2_n1 or 0)
        if bank <= 1:
            n1_pen, n1_flag = 15.0, "single_bank"
            m2_raw = max(0.0, m2_raw - 15.0)
        elif n1_eh > 200 or nn1_u > 1.10:
            n1_pen, n1_flag = 10.0, "overload"
            m2_raw = max(0.0, m2_raw - 10.0)
        elif n1_eh > 30 or nn1_u > 1.00:
            n1_pen, n1_flag = 6.0, "caution"
            m2_raw = max(0.0, m2_raw - 6.0)
        elif n1_eh > 0 or nn1_u > 0.95:
            n1_pen, n1_flag = 3.0, "caution"
            m2_raw = max(0.0, m2_raw - 3.0)

        m2_before_cap = min(100.0, m2_raw)
        if bank <= 1 and m2_raw > 45.0:
            m2_raw, m2_cap_reason = 45.0, "1バンク構成(上限45点)"
        if eh >= 5 and m2_raw > 40.0:
            m2_raw, m2_cap_reason = 40.0, f"+2MW通常超過{eh}h(上限40点)"
        elif eh >= 1 and m2_raw > 55.0:
            m2_raw, m2_cap_reason = 55.0, f"+2MW通常超過{eh}h(上限55点)"
        if o80 >= 500 and m2_raw > 45.0:
            m2_raw, m2_cap_reason = 45.0, f"慢性混雑80%超{o80}h(上限45点)"
        elif o80 >= 100 and m2_raw > 68.0:
            m2_raw, m2_cap_reason = 68.0, f"慢性混雑80%超{o80}h(上限68点)"
        if n_u > 0.85:
            m2_raw, cap35 = min(m2_raw, 35.0), True
            m2_cap_reason = f"夜間負荷{n_p99_pct}%>85%(上限35点)"

        m2 = int(round(max(0.0, min(100.0, m2_raw))))
        m2_detail = {
            "annualP99UtilPct": round(a_u * 100, 1), "nightP99UtilPct": n_p99_pct,
            "nightPeakMaxUtilPct": n_max_pct, "nightN1UtilPct": n_n1_pct,
            "spikeSuspected": spike, "n1RiskFlag": n1_flag, "n1Penalty": n1_pen,
            "trendPenalty": round(trend_pen, 1), "trendRatio": trend_ratio,
            "m2Capped35": cap35, "p50UtilPct": round(p50_u * 100, 1),
            "annualPts": round(annual_pts, 1), "nightPts": round(night_pts, 1),
            "sim2mwPts": round(sim_pts, 1), "baseSeasonPts": round(p50_pts + sea_pts, 1),
            "reverseBonus": round(rev_bonus, 1), "rawSum": round(m2_before_cap, 1), "capReason": m2_cap_reason,
        }
    else:
        # CSV推計（トポロジー上8,760h紐付け不可の例外: 確度バッジ 'csv_only' で明確に分離しつつ空き率ベースで評価）
        m2_status = "csv_only"
        mr = est_fwd_margin / max(1.0, op_cap)
        base_est = 25.0 + min(55.0, mr * 165.0)
        if bank <= 1 or est_fwd_margin < 2.0:
            base_est = min(base_est, 35.0)
        elif upper_actual_util_pct is not None:
            # 近傍77/22 or 77/33の負荷率を参考反映
            up_adj = 85.0 - max(0.0, upper_actual_util_pct - 35.0) * 1.1
            base_est = base_est * 0.5 + max(20.0, min(85.0, up_adj)) * 0.5
        m2 = int(round(max(15.0, min(80.0, base_est))))
        m2_detail = {"estMarginRatioPct": round(mr * 100, 1), "upperRefUtilPct": upper_actual_util_pct}

    if m1 <= m2:
        bn_idx, bn_mod = m1, "M1"
        if m1_cap_reason: bn_reason = f"M1(一次系統): {m1_cap_reason}"
        elif ov_warn: bn_reason = f"M1(一次系統): {ov_warn}"
        elif sibling_count >= 4: bn_reason = f"M1(一次系統): 上位系統の兄弟相乗り競合({sibling_count}件)"
        elif upper_inferred_by_distance and (inferred_upper_util_pct or 0) >= 80.0: bn_reason = f"M1(一次系統): 最寄り上位変電所負荷高({inferred_upper_util_pct}%・距離参考)"
        else: bn_reason = f"M1(一次系統): 空き({est_fwd_margin}MW)・単機({unit_bank_cap}MW)・上位制約"
    else:
        bn_idx, bn_mod = m2, "M2"
        if m2_status == "csv_only": bn_reason = "M2(実潮流): CSV容量推計（8,760h紐付けなし・確度低）"
        elif cap35: bn_reason = f"M2(実潮流): 夜間実質ピーク負荷率超過({n_p99_pct}%>85%・上限35点)"
        elif (sim2_exc or 0) > 0: bn_reason = f"M2(実潮流): +2MW上乗せで通常運用容量超過({sim2_exc}時間/年)"
        elif (sim2_o80 or 0) >= 100: bn_reason = f"M2(実潮流): +2MW上乗せで慢性混雑80%超({sim2_o80}時間/年)"
        else: bn_reason = f"M2(実潮流): 年間/夜間実質ピーク負荷({n_p99_pct}%)・慢性混雑・季節制約"

    return {
        "modules": {"m1": m1, "m2": m2, "m3": None, "m4": None, "m5": None, "m6": None},
        "m2Status": m2_status, "m2Confidence": m2_confidence,
        "nightPeakMaxUtil": n_max_pct, "nightP99Util": n_p99_pct, "nightN1Util": n_n1_pct,
        "spikeSuspected": spike, "m2Capped35": cap35, "n1RiskFlag": n1_flag,
        "gridBottleneckIndex": bn_idx, "gridBottleneckModule": bn_mod, "gridBottleneckReason": bn_reason,
        "bottleneckIndex": bn_idx, "bottleneckModule": bn_mod, "bottleneckReason": bn_reason,
        "infraEvaluated": False, "infraMetrics": None,
        "opportunityIndex": None, "potentialIndex": round((m1 + m2) / 2.0, 1),
        "moduleDetails": {
            "m1": {
                "marginPts": round(m1_margin, 1), "marginRatioPts": round(m1_ratio, 1),
                "n1Pts": round(m1_n1, 1), "unitBankPts": round(m1_unit, 1),
                "upperBasePts": round(up_base, 1), "sibPenalty": round(sib_pen, 1),
                "upperCsvPenalty": round(upper_csv_pen, 1),
                "upperPts": round(m1_upper, 1),
                "overlayBonus": round(ov_bonus, 1), "overlayPenalty": round(ov_pen, 1),
                "rawSum": round(m1_before_cap, 1), "capReason": m1_cap_reason,
            },
            "m2": m2_detail,
            "m3": None,
            "m4": None,
        },
    }


def apply_infra_bottleneck(item: dict, infra_res: dict):
    """確定座標変電所に対し、M3(通信・道路冗長)とM4(工業・平地適性)を統合し総合bottleneckIndexを確定"""
    if not infra_res:
        item["infraEvaluated"] = False
        return
    m1 = int(item["modules"]["m1"])
    m2 = int(item["modules"]["m2"])
    m3 = int(infra_res["m3"])
    m4 = int(infra_res["m4"])

    item["infraEvaluated"] = True
    item["modules"]["m3"] = m3
    item["modules"]["m4"] = m4
    item["moduleDetails"]["m3"] = infra_res["m3Detail"]
    item["moduleDetails"]["m4"] = infra_res["m4Detail"]
    item["infraMetrics"] = infra_res["infraMetrics"]

    grid_bn = int(item["gridBottleneckIndex"])
    final_bn = min(m1, m2, m3, m4)
    item["bottleneckIndex"] = final_bn
    item["potentialIndex"] = round((m1 + m2 + m3 + m4) / 4.0, 1)

    if final_bn < grid_bn:
        if m3 <= m4:
            item["bottleneckModule"] = "M3"
            cap_r = infra_res.get("m3CapReason")
            im = infra_res["infraMetrics"]
            item["bottleneckReason"] = (
                f"M3(通信・道路冗長): {cap_r}" if cap_r
                else f"M3(通信・道路冗長): 光幹線距離{im['nearestFiberBackboneKm']}km / 抜け方位{im['roadDirections8']}/8"
            )
        else:
            item["bottleneckModule"] = "M4"
            cap_r = infra_res.get("m4CapReason")
            im = infra_res["infraMetrics"]
            item["bottleneckReason"] = (
                f"M4(工業・平地適性): {cap_r}" if cap_r
                else f"M4(工業・平地適性): 森林率{im['forestRatioPct']}% / 工業建物{im['industrialBldgCount']}棟 / 総建物{im['totalBldgCount1km']}棟"
            )
