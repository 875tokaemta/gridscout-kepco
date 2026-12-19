#!/usr/bin/env python3
"""
GridScout 6.6kV KEPCO — v2.0 厳格3区分判定（PASS / UNKNOWN / FAIL）＆ +2.1MVA物理シミュ ＆ FCFS参考スコアエンジン
【v2.0 設計原則（AI Studio ＆ Claude 統合監査仕様）】
1. 根拠なき推計MW（ボロノイ按分・CSV決め打ち）を完全廃止。
   - PASS   : 見えていない流れがなく、年間最大(p100)+2.1MVAが通常容量・変圧器N-1・送電線N-1・バンク偏り・上流全ホップすべて収まる
   - UNKNOWN: 個別6.6kVの空きMWは null（未計測）。上流余裕あり(Tier2: 要事前相談) と 計測不完全/予備線/都心部/スパイク要確認(Tier3) に分離
   - FAIL   : 1バンク単独・N-1余力不足・容量超過・上流系統逼迫・送電線N-1超過など、物理的に無理
2. 先行先着（FCFS）統一: 兄弟変電所数による減点・キャップ・空きMW縮小を完全撤廃し、上流設備の実測逼迫ハードゲート＋「残り枠数/レース警告」へ統一。
3. N-1要件切替対応: N-1必須（初期ON）の判定 verdict に加え、N-1非必須（1MW級・単機許容）時の verdictNoN1 も同時算出。
4. 発電側「空容量」「N-1電制可否」は需要（順潮流）側のプラス評価・空きMW算出に一切混入させない。
5. 変圧器N-1の「×1.05（過負荷前提）」を完全撤廃（n1_firm = op_cap * (bank - 1) / bank）。
"""
import math

DC_LOAD_MVA = 2.1
DC_LOAD_MW = 2.0


def run_hourly_2mw_simulation(
    clean_hourly,
    op_cap: float,
    n1_firm_cap: float,
    bank: int,
    eff_peak_mw: float,
    p999_fwd: float = None,
    residual_pad_mw: float = 0.0,
) -> dict:
    """8,760hクリーンデータへの +2.1MVA（+2.0MW）/ +2.5MW 直接上乗せ物理シミュレーション（年間最大基準）"""
    if not clean_hourly or op_cap <= 0:
        return {k: None for k in (
            "sim2mw_normal_exceed_hours", "sim2mw_over70_hours", "sim2mw_over80_hours", "sim2mw_over90_hours",
            "sim2mw_n1_exceed_hours", "sim2mw_min_margin_mw", "sim2mw_min_margin_max_mw",
            "sim25mw_normal_exceed_hours", "sim25mw_over80_hours", "sim25mw_min_margin_mw",
        )} | {"simHours": 0}

    th70, th80, th90 = op_cap * 0.70, op_cap * 0.80, op_cap * 0.90
    exc2 = o70 = o80 = o90 = exc_n1 = exc25 = o80_25 = 0
    has_n1 = bank >= 2 and n1_firm_cap > 0

    for v in clean_hourly:
        load = (v if v > 0.0 else 0.0) + residual_pad_mw
        s2, s25 = load + DC_LOAD_MVA, load + 2.5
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

    min_m_max = round(op_cap - (eff_peak_mw + DC_LOAD_MVA), 2)
    ref_p999 = p999_fwd if p999_fwd is not None else eff_peak_mw
    return {
        "simHours": len(clean_hourly),
        "sim2mw_normal_exceed_hours": exc2,
        "sim2mw_over70_hours": o70,
        "sim2mw_over80_hours": o80,
        "sim2mw_over90_hours": o90,
        "sim2mw_n1_exceed_hours": exc_n1,
        # v2.0: 最小残余も年間最大(p100)+2.1MVA基準に統一
        "sim2mw_min_margin_mw": min_m_max,
        "sim2mw_min_margin_max_mw": min_m_max,
        "sim2mw_min_margin_p999_mw": round(op_cap - (ref_p999 + residual_pad_mw + DC_LOAD_MVA), 2),
        "sim25mw_normal_exceed_hours": exc25,
        "sim25mw_over80_hours": o80_25,
        "sim25mw_min_margin_mw": round(op_cap - (eff_peak_mw + 2.5), 2),
    }


def evaluate_kepco_verdict(
    *,
    bank: int,
    op_cap: float,
    unit_bank_cap: float,
    n1_firm_cap: float,
    flow_eval: dict,
    upstream: dict,
    fc_flow_signed,
    is_downtown_core: bool,
    is_downtown_underground: bool,
    manual_overlay,
) -> dict:
    """
    関電6.6kV変電所1件の厳格3区分判定（PASS / UNKNOWN / FAIL）を算出。
    N-1必須(標準) と N-1非必須(1MW級・単機許容) の両判定を同時に返す。
    """
    kind = flow_eval["kind"]
    agg = flow_eval.get("agg")
    res_pad = float(flow_eval.get("residualPadMW") or 0.0)
    alt_hrs = int(flow_eval.get("altSwitchHours") or 0)
    is_mva = bool(flow_eval.get("isCurrentMva"))

    peak_mw = float(agg["peakForwardMW"]) if agg else None
    p999_mw = float(agg["p999ForwardMW"]) if agg else None
    min_signed = float(agg["minSignedMW"]) if agg else None
    nonzero_ratio = float(agg["nonzeroRatio"]) if agg else None
    missing_ratio = float(agg.get("missingRatio") or 0.0) if agg else 1.0
    peak_season_miss_h = int(agg.get("peakSeasonMissingHours") or 0) if agg else 9999
    spike_anom = bool(agg.get("spikeAnomaly")) if agg else False
    # Claude #3: PASSには「欠測率<=1.0%」かつ「夏冬高負荷期の欠測<=24h」を必須化
    pass_missing_ok = (missing_ratio <= 0.01) and (peak_season_miss_h <= 24)

    # 発電相殺リスク（AI Studio 落とし穴4）: 年間最小が-1.0MW未満、またはCSV予想潮流が負
    gen_offset_warn = (
        (min_signed is not None and min_signed < -1.0)
        or (fc_flow_signed is not None and fc_flow_signed < -1.0)
    )
    reverse_offset_abs = abs(min(0.0, min_signed)) if (min_signed is not None and min_signed < -1.0) else 0.0

    # バンク間偏りチェック（Claude 論点2: 最悪バンク ≒ 全体最大×1.3÷バンク数）
    eff_peak = (peak_mw + res_pad) if peak_mw is not None else None
    worst_bank_load = round((eff_peak * 1.3) / max(1, bank), 2) if eff_peak is not None else None
    bank_imbalance_ok = (worst_bank_load + DC_LOAD_MVA <= unit_bank_cap * 0.85) if (worst_bank_load is not None and unit_bank_cap > 0) else None

    # 予備線 / 0MW / 低負荷率 / 切替入れ替わりガード（Claude 穴8）
    standby_code = ""
    standby_label = ""
    if agg is not None and kind in ("dedicated_mw", "mva_terminal", "flow_balance", "shared_inflow_sum"):
        if peak_mw < 1.0:
            standby_code = "unk_standby_zero"
            standby_label = f"予備線/0MW疑い(年間最大{peak_mw}MW<1MW)"
        elif nonzero_ratio < 0.80:
            standby_code = "unk_standby_zero_stuck"
            standby_label = f"常時開放/ゼロ張り付き(稼働率{nonzero_ratio*100:.0f}%<80%)"
        elif kind != "shared_inflow_sum" and peak_mw < op_cap * 0.10:
            standby_code = "unk_standby_low_lf"
            standby_label = f"異常低負荷率({peak_mw}/{op_cap}MW<10%・切替線疑い)"
        elif kind == "shared_inflow_sum" and peak_mw < op_cap * 0.10:
            standby_code = "unk_standby_low_lf"
            standby_label = f"共有線異常低負荷({peak_mw}/{op_cap}MW<10%・常時開点疑い)"
        elif alt_hrs >= 10:
            standby_code = "unk_alternating_switch"
            standby_label = f"系統切替/入れ替わり検知({alt_hrs}h)"

    def _run_with_n1_mode(require_n1: bool) -> dict:
        # --- Step 1: 物理的に明確な FAIL（上流逼迫・極小設備・1バンク・送電線N-1超過） ---
        if op_cap < 3.0:
            return {
                "verdict": "FAIL", "tier": "fail_hard", "code": "fail_tiny_substation",
                "label": f"極小変電所(運用{op_cap}MW<3MW)",
                "m2Confidence": "fail_physical",
            }
        if require_n1 and bank <= 1:
            return {
                "verdict": "FAIL", "tier": "fail_hard", "code": "fail_single_bank",
                "label": "1バンク単独(N-1冗長なし)",
                "m2Confidence": "fail_physical",
            }
        if require_n1 and bank >= 2 and n1_firm_cap < DC_LOAD_MVA:
            return {
                "verdict": "FAIL", "tier": "fail_hard", "code": "fail_n1_cap_too_small",
                "label": f"N-1実効容量不足({n1_firm_cap}MW<2.1MVA)",
                "m2Confidence": "fail_physical",
            }
        if require_n1:
            if upstream.get("congested"):
                return {
                    "verdict": "FAIL", "tier": "fail_hard", "code": "fail_upstream_congested",
                    "label": f"上位系統逼迫・1本道({upstream.get('congestedReason')})",
                    "m2Confidence": "fail_upstream",
                }
            if upstream.get("congestedLoopOnly"):
                return {
                    "verdict": "UNKNOWN", "tier": "unknown_tier3_unverified", "code": "unk_upstream_loop_check",
                    "label": f"上位逼迫・ループ系統要確認(別ルートあり: {upstream.get('congestedReason')})",
                    "m2Confidence": "unknown_unverified",
                }
            if upstream.get("congestedBorderlineOnly"):
                return {
                    "verdict": "UNKNOWN", "tier": "unknown_tier3_unverified", "code": "unk_borderline_tight",
                    "label": f"ぎりぎり帯・上位残余僅少({upstream.get('congestedReason')}・要事前相談)",
                    "m2Confidence": "unknown_unverified",
                }
            if upstream.get("supplyLineN1Failed"):
                return {
                    "verdict": "FAIL", "tier": "fail_hard", "code": "fail_line_n1_exceed",
                    "label": f"77kV供給送電線N-1不足({upstream.get('bottleneckName')})",
                    "m2Confidence": "fail_upstream",
                }
        else:
            # Claude #2: N-1非必須モードでは2回線合計定格(rated)基準の逼迫のみFAIL
            if upstream.get("congestedNoN1"):
                return {
                    "verdict": "FAIL", "tier": "fail_hard", "code": "fail_upstream_congested",
                    "label": f"上位系統定格超過・1本道({upstream.get('congestedReason')})",
                    "m2Confidence": "fail_upstream",
                }
            if upstream.get("congestedLoopOnly"):
                return {
                    "verdict": "UNKNOWN", "tier": "unknown_tier3_unverified", "code": "unk_upstream_loop_check",
                    "label": f"上位高負荷・ループ系統要確認({upstream.get('congestedReason')})",
                    "m2Confidence": "unknown_unverified",
                }
        if manual_overlay and manual_overlay.get("welcomeZoneStatus") == "tight":
            return {
                "verdict": "FAIL", "tier": "fail_hard", "code": "fail_manual_tight",
                "label": "手動登録: 系統逼迫(tight)",
                "m2Confidence": "fail_upstream",
            }

        # --- Step 2: 予備線・計測不完全・都心部コアの UNKNOWN 隔離 ---
        if kind == "unmeasurable":
            inc = flow_eval.get("incompleteCode") or "no_actual_data"
            code_map = {
                "incomplete": "unk_circuit_incomplete",
                "sign_undefined": "unk_sign_undefined",
                "missing": "unk_no_line_actual",
                "no_actual_data": "unk_no_actual_22_33kv",
            }
            c = code_map.get(inc, "unk_no_actual_data")
            tier = "unknown_tier2_upstream_ok" if upstream.get("hasHeadroom") else "unknown_tier3_unverified"
            lbl = (
                f"上位は通過(個別未計測: {flow_eval.get('failReason')})"
                if tier == "unknown_tier2_upstream_ok"
                else f"計測不完全/未紐付({flow_eval.get('failReason')})"
            )
            return {"verdict": "UNKNOWN", "tier": tier, "code": c, "label": lbl, "m2Confidence": "unknown_tier2" if tier == "unknown_tier2_upstream_ok" else "unknown_unverified"}

        if standby_code:
            return {
                "verdict": "UNKNOWN", "tier": "unknown_tier3_unverified",
                "code": standby_code, "label": standby_label, "m2Confidence": "unknown_unverified",
            }

        # --- Step 3: 直接実測（dedicated_mw / flow_balance）の厳格判定 ---
        if kind in ("dedicated_mw", "flow_balance"):
            # 異常大（>105%運用容量）は未掲載の特高分岐負荷・計測異常疑いとして FAIL ではなく UNKNOWN 隔離（Claude #1）
            if eff_peak > op_cap * 1.05:
                return {
                    "verdict": "UNKNOWN", "tier": "unknown_tier3_unverified",
                    "code": "unk_over_rated_mismatch",
                    "label": f"計測値が変電所容量を超過({eff_peak:.1f}>{op_cap}MW・途中特高分岐/データ異常疑い)",
                    "m2Confidence": "unknown_unverified",
                }
            # 通常容量・N-1容量チェック（年間最大 p100 基準）
            normal_ok = (eff_peak + DC_LOAD_MVA) <= (op_cap * 0.85)
            normal_hard_exceed = (eff_peak + DC_LOAD_MVA) > op_cap
            n1_ok = (not require_n1) or ((eff_peak + DC_LOAD_MVA) <= (n1_firm_cap * 0.90))
            n1_hard_exceed = require_n1 and ((eff_peak + DC_LOAD_MVA) > n1_firm_cap)

            # Claude #2: 瞬間スパイク/切替疑いガード（p100だけNGでp99.9なら収まる場合はFAILにせず要確認UNKNOWNへ）
            if spike_anom and (not normal_ok or not n1_ok):
                p999_eff = (p999_mw or 0.0) + res_pad
                p999_normal_ok = (p999_eff + DC_LOAD_MVA) <= (op_cap * 0.85)
                p999_n1_ok = (not require_n1) or ((p999_eff + DC_LOAD_MVA) <= (n1_firm_cap * 0.90))
                if p999_normal_ok and p999_n1_ok:
                    return {
                        "verdict": "UNKNOWN", "tier": "unknown_tier3_unverified",
                        "code": "unk_spike_check",
                        "label": f"要確認(瞬間スパイク疑い: 最大{peak_mw}MW / p99.9={p999_mw}MW)",
                        "m2Confidence": "unknown_unverified",
                    }

            # Claude #1: 境界「ぎりぎり帯」（現状は容量未満だが+2.1MVAで1.0MW未満だけ不足 → FAILにせずUNKNOWN要相談）
            sub_cap_deficit = (eff_peak + DC_LOAD_MVA) - op_cap
            sub_n1_deficit = ((eff_peak + DC_LOAD_MVA) - n1_firm_cap) if require_n1 else -999.0
            if normal_hard_exceed:
                if eff_peak < op_cap and 0.0 < sub_cap_deficit < 1.0:
                    return {
                        "verdict": "UNKNOWN", "tier": "unknown_tier3_unverified", "code": "unk_borderline_tight",
                        "label": f"ぎりぎり帯・変電所容量境界(最大{eff_peak:.1f}+2.1 vs {op_cap}MW・不足{sub_cap_deficit:.1f}MW)",
                        "m2Confidence": "unknown_unverified",
                    }
                return {
                    "verdict": "FAIL", "tier": "fail_hard", "code": "fail_sub_capacity_exceed",
                    "label": f"変電所容量超過(最大{eff_peak:.1f}+2.1>{op_cap}MW ※途中特高需要家混在の可能性あり)",
                    "m2Confidence": "fail_capacity",
                }
            if n1_hard_exceed:
                if eff_peak < n1_firm_cap and 0.0 < sub_n1_deficit < 1.0:
                    return {
                        "verdict": "UNKNOWN", "tier": "unknown_tier3_unverified", "code": "unk_borderline_tight",
                        "label": f"ぎりぎり帯・N-1境界(最大{eff_peak:.1f}+2.1 vs N-1:{n1_firm_cap}MW・不足{sub_n1_deficit:.1f}MW)",
                        "m2Confidence": "unknown_unverified",
                    }
                return {
                    "verdict": "FAIL", "tier": "fail_hard", "code": "fail_sub_n1_insufficient",
                    "label": f"変電所N-1余力不足(最大{eff_peak:.1f}+2.1>{n1_firm_cap}MW ※途中特高混在/異容量B要確認)",
                    "m2Confidence": "fail_capacity",
                }
            if not normal_ok:
                # 85%〜100%の間で1.0MW未満の境界はぎりぎり帯UNKNOWN
                if (eff_peak + DC_LOAD_MVA) - (op_cap * 0.85) < 1.0:
                    return {
                        "verdict": "UNKNOWN", "tier": "unknown_tier3_unverified", "code": "unk_borderline_tight",
                        "label": f"ぎりぎり帯・運用85%境界(最大{eff_peak:.1f}/{op_cap}MW・要事前相談)",
                        "m2Confidence": "unknown_unverified",
                    }
                return {
                    "verdict": "FAIL", "tier": "fail_hard", "code": "fail_sub_high_util",
                    "label": f"変電所高負荷(最大+2.1が運用85%超: {eff_peak:.1f}/{op_cap}MW ※途中特高混在の可能性あり)",
                    "m2Confidence": "fail_capacity",
                }
            if not n1_ok:
                if (eff_peak + DC_LOAD_MVA) - (n1_firm_cap * 0.90) < 1.0:
                    return {
                        "verdict": "UNKNOWN", "tier": "unknown_tier3_unverified", "code": "unk_borderline_tight",
                        "label": f"ぎりぎり帯・N-1 90%境界(最大{eff_peak:.1f}/{n1_firm_cap}MW・要事前相談)",
                        "m2Confidence": "unknown_unverified",
                    }
                return {
                    "verdict": "FAIL", "tier": "fail_hard", "code": "fail_sub_n1_tight",
                    "label": f"変電所N-1余裕狭小(最大+2.1がN-1の90%超: {eff_peak:.1f}/{n1_firm_cap}MW)",
                    "m2Confidence": "fail_capacity",
                }
            # Claude #3: PASS前の厳格欠測チェック（欠測>1% または 夏冬欠測>24h は UNKNOWN へ）
            if not pass_missing_ok:
                return {
                    "verdict": "UNKNOWN", "tier": "unknown_tier2_upstream_ok" if upstream.get("hasHeadroom") else "unknown_tier3_unverified",
                    "code": "unk_pass_missing_strict",
                    "label": f"欠測基準超過(欠測{missing_ratio*100:.2f}% / 夏冬欠測{peak_season_miss_h}h・PASS不可)",
                    "m2Confidence": "unknown_tier2" if upstream.get("hasHeadroom") else "unknown_unverified",
                }
            # 大阪都心コアは PASS にせず UNKNOWN 隔離（Claude 穴9）
            if is_downtown_core:
                return {
                    "verdict": "UNKNOWN", "tier": "unknown_tier2_upstream_ok",
                    "code": "unk_downtown_core",
                    "label": "大阪都心・地中/ネットワーク系統(要事前相談)",
                    "m2Confidence": "unknown_tier2",
                }
            # PASS 認定！
            if kind == "dedicated_mw":
                return {
                    "verdict": "PASS", "tier": "pass_dedicated_mw", "code": "pass_dedicated_mw",
                    "label": "専用引込線MW実測PASS（N-1・送電線N-1・上流すべて通過）" if require_n1 else "専用引込線MW実測PASS（N-1非必須モード）",
                    "m2Confidence": "dedicated_line",
                }
            return {
                "verdict": "PASS", "tier": "pass_flow_balance", "code": "pass_flow_balance",
                "label": f"収支計算PASS（残差+{res_pad}MW上乗せ後も余裕あり）",
                "m2Confidence": "flow_balance",
            }

        # --- Step 4: 末端MVA上界（AI Studio 落とし穴3） ---
        if kind == "mva_terminal":
            normal_ok = (eff_peak + DC_LOAD_MVA) <= (op_cap * 0.75)
            n1_ok = (not require_n1) or ((eff_peak + DC_LOAD_MVA) <= (n1_firm_cap * 0.80))
            if normal_ok and n1_ok:
                if not pass_missing_ok:
                    return {
                        "verdict": "UNKNOWN", "tier": "unknown_tier2_upstream_ok" if upstream.get("hasHeadroom") else "unknown_tier3_unverified",
                        "code": "unk_pass_missing_strict",
                        "label": f"欠測基準超過(欠測{missing_ratio*100:.2f}% / 夏冬欠測{peak_season_miss_h}h・PASS不可)",
                        "m2Confidence": "unknown_tier2" if upstream.get("hasHeadroom") else "unknown_unverified",
                    }
                if is_downtown_core:
                    return {
                        "verdict": "UNKNOWN", "tier": "unknown_tier2_upstream_ok",
                        "code": "unk_downtown_core",
                        "label": "大阪都心・地中/ネットワーク系統(要事前相談)",
                        "m2Confidence": "unknown_tier2",
                    }
                return {
                    "verdict": "PASS", "tier": "pass_mva_upper_bound", "code": "pass_mva_upper_bound",
                    "label": f"末端MVA上限保証PASS（×1.00上界 {eff_peak:.1f}MVA・通常75%/N-1 80%以内）",
                    "m2Confidence": "mva_upper_bound",
                }
            # MVA列は方向不明＋充電電流を含むため、超えても即FAILにはせずUNKNOWNへ
            tier = "unknown_tier2_upstream_ok" if upstream.get("hasHeadroom") else "unknown_tier3_unverified"
            return {
                "verdict": "UNKNOWN", "tier": tier,
                "code": "unk_mva_exceed_upper_bound",
                "label": f"{'上位は通過(' if tier == 'unknown_tier2_upstream_ok' else ''}MVA上界値{eff_peak:.1f}MVAが上限保証基準超・要事前相談{')' if tier == 'unknown_tier2_upstream_ok' else ''}",
                "m2Confidence": "unknown_tier2" if tier == "unknown_tier2_upstream_ok" else "unknown_unverified",
            }

        # --- Step 5: 共有全流入合算 / 親変圧器実績による厳格上限保証（6条件AND） ---
        if kind in ("shared_inflow_sum", "parent_tr_upper"):
            # 逆潮流（発電相殺）がある場合、最悪相殺加算しても収まる場合のみ上限保証認定（AI Studio 論点3 #6）
            worst_upper = eff_peak + reverse_offset_abs
            normal_ok = (worst_upper + DC_LOAD_MVA) <= (op_cap * 0.75)
            n1_ok = (not require_n1) or ((worst_upper + DC_LOAD_MVA) <= (n1_firm_cap * 0.80))
            bank_ok = (bank_imbalance_ok is not False)
            if normal_ok and n1_ok and bank_ok:
                if not pass_missing_ok:
                    return {
                        "verdict": "UNKNOWN", "tier": "unknown_tier2_upstream_ok" if upstream.get("hasHeadroom") else "unknown_tier3_unverified",
                        "code": "unk_pass_missing_strict",
                        "label": f"欠測基準超過(欠測{missing_ratio*100:.2f}% / 夏冬欠測{peak_season_miss_h}h・PASS不可)",
                        "m2Confidence": "unknown_tier2" if upstream.get("hasHeadroom") else "unknown_unverified",
                    }
                if is_downtown_core:
                    return {
                        "verdict": "UNKNOWN", "tier": "unknown_tier2_upstream_ok",
                        "code": "unk_downtown_core",
                        "label": "大阪都心・地中/ネットワーク系統(要事前相談)",
                        "m2Confidence": "unknown_tier2",
                    }
                src_tag = "親変圧器上限保証" if kind == "parent_tr_upper" else "共有全流入上限保証"
                return {
                    "verdict": "PASS", "tier": "pass_upper_bounded", "code": "pass_upper_bounded",
                    "label": f"{src_tag}PASS（全流最大{worst_upper:.1f}+2.1が通常75%/N-1 80%以内）",
                    "m2Confidence": "upper_bounded",
                }
            # 上限保証は満たさない → ボロノイ按分せず誠実に UNKNOWN（上位通過ならTier2、そうでなければTier3）
            tier = "unknown_tier2_upstream_ok" if upstream.get("hasHeadroom") else "unknown_tier3_unverified"
            if flow_eval.get("dualEndDivergent"):
                c = "unk_dual_end_diverge"
                lbl = f"上位は通過(両端乖離Δp95={flow_eval['endDiffP95MW']}MW・個別未計測)" if tier == "unknown_tier2_upstream_ok" else f"両端乖離/共有線(個別未計測・要事前相談)"
            elif kind == "parent_tr_upper":
                c = "unk_parent_tr_shared"
                lbl = "上位は通過(親77/22-33Tr余裕あり・個別6.6kV未計測)" if tier == "unknown_tier2_upstream_ok" else "親77/22-33Tr共有(個別6.6kV未計測・要事前相談)"
            else:
                c = "unk_shared_unproven"
                lbl = "上位は通過(共有77kV線余裕あり・個別6.6kV未計測)" if tier == "unknown_tier2_upstream_ok" else "共有77kV線(個別6.6kV未計測・要事前相談)"
            return {
                "verdict": "UNKNOWN", "tier": tier, "code": c, "label": lbl,
                "m2Confidence": "unknown_tier2" if tier == "unknown_tier2_upstream_ok" else "unknown_unverified",
            }

        return {
            "verdict": "UNKNOWN", "tier": "unknown_tier3_unverified",
            "code": "unk_other", "label": "判定保留(要事前相談)", "m2Confidence": "unknown_unverified",
        }

    v_std = _run_with_n1_mode(require_n1=True)
    v_non1 = _run_with_n1_mode(require_n1=False)

    # PASS のみ実績ベース余力を算出（UNKNOWNは絶対にnull！ N-1非必須時の余力は別フィールドで保持）
    est_fwd_margin = None
    n1_margin = None
    est_fwd_margin_non1 = None
    margin_band = "unknown"
    if v_non1["verdict"] == "PASS" and eff_peak is not None:
        est_fwd_margin_non1 = round(max(0.0, op_cap - eff_peak), 1)

    if v_std["verdict"] == "PASS":
        raw_rem = op_cap - eff_peak
        est_fwd_margin = round(max(0.0, raw_rem), 1)
        n1_margin = 0.0 if bank <= 1 else round(max(0.0, min(est_fwd_margin, n1_firm_cap - eff_peak)), 1)
        # 2.1MVA差し引き後の実余力で3段階（Claude 論点3: >=5MW 余裕 / 0〜5MW ギリギリ / <0 NG）
        post_2mw_rem = min(op_cap - (eff_peak + DC_LOAD_MVA), (n1_firm_cap - (eff_peak + DC_LOAD_MVA)) if bank >= 2 else (op_cap - (eff_peak + DC_LOAD_MVA)))
        margin_band = "ample" if post_2mw_rem >= 5.0 else ("tight" if post_2mw_rem >= 0.0 else "ng")
    elif v_std["verdict"] == "FAIL":
        margin_band = "ng"
        if kind in ("dedicated_mw", "flow_balance") and eff_peak is not None:
            est_fwd_margin = round(max(0.0, op_cap - eff_peak), 1)
            n1_margin = 0.0 if bank <= 1 else round(max(0.0, min(est_fwd_margin, n1_firm_cap - eff_peak)), 1)
        elif bank <= 1:
            n1_margin = 0.0

    return {
        "verdict": v_std["verdict"],
        "verdictTier": v_std["tier"],
        "verdictReasonCode": v_std["code"],
        "verdictReasonLabel": v_std["label"],
        "m2Confidence": v_std["m2Confidence"],
        "verdictNoN1": v_non1["verdict"],
        "verdictNoN1Tier": v_non1["tier"],
        "verdictNoN1ReasonCode": v_non1["code"],
        "verdictNoN1ReasonLabel": v_non1["label"],
        "estForwardMarginMW": est_fwd_margin,
        "estForwardMarginNoN1MW": est_fwd_margin_non1,
        "n1MarginMW": n1_margin,
        "marginBand": margin_band,
        "genOffsetWarning": gen_offset_warn,
        "worstBankLoadMW": worst_bank_load,
        "bankImbalanceOk": bank_imbalance_ok,
        "isDowntownCore": is_downtown_core,
        "isDowntownUnderground": is_downtown_underground,
        "isSmallSubstation": op_cap < 10.0,
        "isCurrentMva": is_mva,
    }


def compute_module_scores_v2(
    *,
    verdict_info: dict,
    bank: int,
    op_cap: float,
    unit_bank_cap: float,
    n1_firm_cap: float,
    upstream: dict,
    sibling_count: int,
    agg: dict,
    residual_pad_mw: float,
    sim_res: dict,
    manual_overlay,
    trend_ratio=None,
) -> dict:
    """
    v2.0 参考スコア算出（PASSのみ参考スコアを算出、UNKNOWN/FAILは None）。
    ・FCFS統一: 兄弟数による減点・キャップ・縮小を完全廃止！
    ・発電側空容量・N-1電制可否をプラス評価に一切使わない！
    ・年間最大(p100)ベースで一貫計算。
    """
    verdict = verdict_info["verdict"]
    m2_conf = verdict_info["m2Confidence"]
    est_m = verdict_info["estForwardMarginMW"]
    n1_m = verdict_info["n1MarginMW"]
    v_label = verdict_info["verdictReasonLabel"]

    # UNKNOWN / FAIL はスコアを None に統一（偽の精度印象を防止・Claude & AI Studio 確定仕様）
    if verdict != "PASS" or agg is None or est_m is None:
        m2_status = "fail" if verdict == "FAIL" else ("upper_pass" if verdict_info["verdictTier"] == "unknown_tier2_upstream_ok" else "unknown")
        return {
            "modules": {"m1": None, "m2": None, "m3": None, "m4": None, "m5": None, "m6": None},
            "m2Status": m2_status,
            "m2Confidence": m2_conf,
            "nightPeakMaxUtil": None,
            "nightP99Util": None,
            "nightN1Util": None,
            "spikeSuspected": bool(agg.get("spikeAnomaly")) if agg else False,
            "m2Capped35": False,
            "n1RiskFlag": "single_bank" if bank <= 1 else ("ng" if verdict == "FAIL" else "unknown"),
            "gridBottleneckIndex": None,
            "gridBottleneckModule": verdict,
            "gridBottleneckReason": v_label,
            "bottleneckIndex": None,
            "bottleneckModule": verdict,
            "bottleneckReason": v_label,
            "infraEvaluated": False,
            "infraMetrics": None,
            "opportunityIndex": None,
            "potentialIndex": None,
            "moduleDetails": {"m1": None, "m2": None, "m3": None, "m4": None},
        }

    # === PASS のみ参考スコア（並べ替え用の便宜指標） ===
    eff_peak = float(agg["peakForwardMW"]) + residual_pad_mw
    night_max = float(agg["nightMax19to23MW"]) + residual_pad_mw
    p50_fwd = float(agg["p50ForwardMW"]) + residual_pad_mw
    stress = float(agg["seasonalStress"])
    sim2_exc = int(sim_res.get("sim2mw_normal_exceed_hours") or 0)
    sim2_o80 = int(sim_res.get("sim2mw_over80_hours") or 0)
    sim2_o70 = int(sim_res.get("sim2mw_over70_hours") or 0)
    sim2_n1 = int(sim_res.get("sim2mw_n1_exceed_hours") or 0)
    sim2_min_m = sim_res.get("sim2mw_min_margin_mw")

    # M1: 一次系統・供給余力（FCFS統一: 兄弟減点ゼロ・発電空ボーナスゼロ）
    if est_m <= 2.1:
        m1_margin = 4.0
    elif est_m < 10.0:
        m1_margin = 6.0 + (((est_m - 2.1) / 7.9) ** 0.85) * 16.0
    else:
        m1_margin = 22.0 + 14.0 * min(1.0, math.log1p(est_m - 10.0) / math.log1p(35.0))

    margin_ratio = (sim2_min_m / op_cap) if (sim2_min_m is not None and op_cap > 0) else max(0.0, est_m - DC_LOAD_MVA) / max(1.0, op_cap)
    m1_ratio = 16.0 * max(0.0, min(1.0, (margin_ratio - 0.08) / 0.45))

    b_base = 8.0 if bank >= 4 else (7.0 if bank == 3 else 4.0)
    n1_val = float(n1_m or 0.0)
    n1_pts = (n1_val / 5.0) * 6.0 if n1_val < 5.0 else 6.0 + 5.0 * min(1.0, math.log1p(n1_val - 5.0) / math.log1p(25.0))
    m1_n1 = b_base + n1_pts

    m1_unit = 10.0 * max(0.0, min(1.0, 1.0 - max(0.0, (DC_LOAD_MVA / max(1.0, unit_bank_cap) - 0.08) / 0.28)))

    up_util = upstream.get("maxUtilPct")
    if up_util is not None:
        m1_upper = 19.0 if up_util <= 38.0 else (0.0 if up_util >= 85.0 else 19.0 * (1.0 - (up_util - 38.0) / 47.0))
    else:
        m1_upper = 14.0

    m1_raw = m1_margin + m1_ratio + m1_n1 + m1_unit + m1_upper
    ov_bonus = ov_pen = 0.0
    if manual_overlay:
        if manual_overlay.get("welcomeZoneStatus") == "early":
            ov_bonus = 2.0
            m1_raw += ov_bonus
        elif manual_overlay.get("welcomeZoneStatus") == "conditional":
            ov_pen += 6.0
        bess = int(manual_overlay.get("competingBessCount", 0) or 0)
        if bess >= 1:
            ov_pen += min(24.0, bess * 8.0)
        m1_raw = max(0.0, m1_raw - ov_pen)

    m1_before_cap = min(100.0, m1_raw)
    m1_cap_reason = ""
    if verdict_info["isSmallSubstation"] and m1_raw > 72.0:
        m1_raw, m1_cap_reason = 72.0, f"小規模変電所(運用{op_cap}MW<10MW)"
    if verdict_info["bankImbalanceOk"] is False and m1_raw > 74.0:
        m1_raw, m1_cap_reason = 74.0, f"バンク偏り警戒(最悪バンク{verdict_info['worstBankLoadMW']}MW)"
    m1 = int(round(max(0.0, min(100.0, m1_raw))))

    # M2: 8,760h実測ダイナミクス（年間最大ベース・発電空ボーナスゼロ）
    a_u = eff_peak / max(1.0, op_cap)
    n_u = night_max / max(1.0, op_cap)
    nn1_u = (night_max / max(1.0, n1_firm_cap)) if (bank >= 2 and n1_firm_cap > 0) else 1.20
    p50_u = p50_fwd / max(1.0, op_cap)

    annual_pts = 36.0 if a_u <= 0.25 else (0.0 if a_u >= 0.85 else 36.0 * (1.0 - (a_u - 0.25) / 0.60))
    night_pts = 26.0 if n_u <= 0.22 else (0.0 if n_u >= 0.85 else 26.0 * (1.0 - (n_u - 0.22) / 0.63))

    sim_pts = 24.0
    if sim2_exc > 0:
        sim_pts -= min(24.0, 12.0 + math.log1p(sim2_exc) * 4.0)
    if sim2_o80 > 0:
        sim_pts -= min(18.0, ((sim2_o80 / 400.0) ** 0.65) * 16.0)
    if sim2_o70 > 200:
        sim_pts -= min(4.0, ((sim2_o70 - 200) / 1000.0) * 4.0)
    if sim2_min_m is not None and sim2_min_m < 5.0:
        sim_pts -= min(8.0, max(0.0, (5.0 - sim2_min_m) * 1.6))
    sim_pts = max(0.0, sim_pts)

    p50_pts = 8.0 * max(0.0, min(1.0, (0.68 - p50_u) / 0.48))
    sea_pts = 6.0 * max(0.0, min(1.0, (1.55 - stress) / 0.50))

    m2_raw = annual_pts + night_pts + sim_pts + p50_pts + sea_pts
    trend_pen = 0.0
    if trend_ratio is not None and trend_ratio >= 1.20:
        trend_pen = min(6.0, (trend_ratio - 1.20) * 20.0)
        m2_raw = max(0.0, m2_raw - trend_pen)
    n1_pen = 0.0
    n1_flag = "ok"
    if sim2_n1 > 0:
        n1_pen, n1_flag = min(10.0, 3.0 + math.log1p(sim2_n1) * 1.5), "caution"
        m2_raw = max(0.0, m2_raw - n1_pen)

    m2_before_cap = min(100.0, m2_raw)
    m2_cap_reason = ""
    if verdict_info["genOffsetWarning"] and m2_raw > 78.0:
        m2_raw, m2_cap_reason = 78.0, "発電相殺注意(夜間ピーク要確認)"
    m2 = int(round(max(0.0, min(100.0, m2_raw))))

    bn_idx = min(m1, m2)
    bn_mod = "M1" if m1 <= m2 else "M2"
    bn_reason = (
        f"M1(一次系統): {m1_cap_reason}" if (bn_mod == "M1" and m1_cap_reason)
        else (f"M2(実潮流): {m2_cap_reason}" if (bn_mod == "M2" and m2_cap_reason) else v_label)
    )

    return {
        "modules": {"m1": m1, "m2": m2, "m3": None, "m4": None, "m5": None, "m6": None},
        "m2Status": "measured",
        "m2Confidence": m2_conf,
        "nightPeakMaxUtil": round(n_u * 100, 1),
        "nightP99Util": round((float(agg["eveningP99MW"]) + residual_pad_mw) / max(1.0, op_cap) * 100, 1),
        "nightN1Util": round(nn1_u * 100, 1),
        "spikeSuspected": bool(agg.get("spikeAnomaly")),
        "m2Capped35": False,
        "n1RiskFlag": n1_flag,
        "gridBottleneckIndex": bn_idx,
        "gridBottleneckModule": bn_mod,
        "gridBottleneckReason": bn_reason,
        "bottleneckIndex": bn_idx,
        "bottleneckModule": bn_mod,
        "bottleneckReason": bn_reason,
        "infraEvaluated": False,
        "infraMetrics": None,
        "opportunityIndex": None,
        "potentialIndex": round((m1 + m2) / 2.0, 1),
        "moduleDetails": {
            "m1": {
                "marginPts": round(m1_margin, 1),
                "marginRatioPts": round(m1_ratio, 1),
                "n1Pts": round(m1_n1, 1),
                "unitBankPts": round(m1_unit, 1),
                "upperBasePts": round(m1_upper, 1),
                "sibPenalty": 0.0,
                "upperCsvPenalty": 0.0,
                "upperPts": round(m1_upper, 1),
                "overlayBonus": round(ov_bonus, 1),
                "overlayPenalty": round(ov_pen, 1),
                "rawSum": round(m1_before_cap, 1),
                "capReason": m1_cap_reason,
            },
            "m2": {
                "annualMaxUtilPct": round(a_u * 100, 1),
                "annualP99UtilPct": round((float(agg["p99ForwardMW"]) + residual_pad_mw) / max(1.0, op_cap) * 100, 1),
                "nightMax19to23UtilPct": round(n_u * 100, 1),
                "nightN1UtilPct": round(nn1_u * 100, 1),
                "spikeSuspected": bool(agg.get("spikeAnomaly")),
                "n1RiskFlag": n1_flag,
                "n1Penalty": round(n1_pen, 1),
                "trendPenalty": round(trend_pen, 1),
                "trendRatio": trend_ratio,
                "p50UtilPct": round(p50_u * 100, 1),
                "annualPts": round(annual_pts, 1),
                "nightPts": round(night_pts, 1),
                "sim2mwPts": round(sim_pts, 1),
                "baseSeasonPts": round(p50_pts + sea_pts, 1),
                "reverseBonus": 0.0,
                "rawSum": round(m2_before_cap, 1),
                "capReason": m2_cap_reason,
            },
            "m3": None,
            "m4": None,
        },
    }


def apply_infra_bottleneck(item: dict, infra_res: dict):
    """確定座標変電所に対し、M3(通信・道路冗長)とM4(工業・平地適性)を統合（PASSのみ総合BNを算出、UNKNOWN/FAILは土地指標を独立併記）"""
    if not infra_res:
        item["infraEvaluated"] = False
        return
    m3 = int(infra_res["m3"])
    m4 = int(infra_res["m4"])

    item["infraEvaluated"] = True
    item["modules"]["m3"] = m3
    item["modules"]["m4"] = m4
    item["moduleDetails"]["m3"] = infra_res["m3Detail"]
    item["moduleDetails"]["m4"] = infra_res["m4Detail"]
    item["infraMetrics"] = infra_res["infraMetrics"]
    item["landBottleneckIndex"] = min(m3, m4)

    # UNKNOWN / FAIL は点数を作らず、土地スコア(M3/M4)のみ独立保持（Claude 確認2）
    if item.get("verdict") != "PASS" or item["modules"].get("m1") is None or item["modules"].get("m2") is None:
        return

    m1 = int(item["modules"]["m1"])
    m2 = int(item["modules"]["m2"])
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
