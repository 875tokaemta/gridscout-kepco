#!/usr/bin/env python3
"""
GridScout 6.6kV KEPCO（関西電力送配電版） 系統実データ自動取得・厳格評価司令塔 (v1.0)
- 関西電力送配電 空容量CSV 5種 ＋ 8,760h潮流実績CSV 4種 ＋ 複数年トレンド自動取得
- 変電所No・送電線Noによる有向トポロジーグラフ復元
- OSM PBF (osmium/pyogrio両対応) ＋ Overpass補完 ＋ 府県PIP真府県確定
- M3/M4立地インフラ先行評価 → ボロノイ/空間需要ウェイト按分によるM2実潮流評価（点数×確度バッジ分離）
- 関電公式「蓄電池大規模増強必要地域マップ」独立バッジ照合（案B）＋ ハザード(z=15) ＋ 都市計画(XKT001/002)
"""
import argparse
import csv
import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from area_config import (
    AREA_FULL_NAME,
    AREA_SHORT_NAME,
    BRANCH_PREFIX_TO_PREFS,
    JST,
    KEPCO_DISCLOSURE_URL,
    LATEST_CSV,
    LATEST_JSON,
    OUT_DIR,
    PREF_META,
)
from geo_coords import (
    HAS_OSMIUM,
    HAS_PYOGRIO,
    enrich_municipalities_and_bess_map,
    haversine_km,
    infer_seismic_risk,
    load_gsi_approx_cache,
    load_or_build_osm_coords,
    load_or_build_pref_boundaries,
    load_substation_overrides,
    lookup_gsi_approx_coord_for_branch,
    nfkc,
    normalize_sub_name,
    pick_best_osm_coord_for_branch,
    resolve_nearest_city,
    resolve_pref_by_pip,
    save_gsi_approx_cache,
)
from kepco_ingest import (
    HAS_CFFI,
    aggregate_signed_hourly,
    ingest_all_kepco,
    load_manual_overlays,
    pick_best_actual_for_dist,
)
from grid_scoring import (
    apply_infra_bottleneck,
    compute_module_scores,
    compute_spatial_demand_weight,
    run_hourly_2mw_simulation,
)
from site_infra import evaluate_site_infra_batch

try:
    from aerial_screen import screen_substations
    HAS_AERIAL_SCREEN = True
    AERIAL_IMPORT_ERR = ""
except Exception as _aerial_err:
    screen_substations = None
    HAS_AERIAL_SCREEN = False
    AERIAL_IMPORT_ERR = str(_aerial_err)

try:
    from urban_plan import enrich_urban_plan
    HAS_URBAN_PLAN = True
    URBAN_IMPORT_ERR = ""
except Exception as _urban_err:
    enrich_urban_plan = None
    HAS_URBAN_PLAN = False
    URBAN_IMPORT_ERR = str(_urban_err)

try:
    from hazard_check import enrich_hazard
    HAS_HAZARD_CHECK = True
    HAZARD_IMPORT_ERR = ""
except Exception as _haz_err:
    enrich_hazard = None
    HAS_HAZARD_CHECK = False
    HAZARD_IMPORT_ERR = str(_haz_err)

SCHEMA_VERSION = "2.0-kepco-v1"
MODEL_VERSION = "v1.0_kepco_topo_voronoi"


def resolve_coord_for_row(rec: dict, osm_coords: dict, boundaries: dict, overrides: dict, gsi_cache: dict, gsi_budget: list) -> dict:
    bp = rec["branch_prefix"]
    rname, nk, sno = rec["raw_name"], rec["_nk"], rec["sub_no"]
    dname = rname if rname.endswith(("変電所", "局", "変")) else f"{rname}変電所"
    cand_prefs = BRANCH_PREFIX_TO_PREFS.get(bp) or ["大阪府"]
    default_pref = cand_prefs[0]
    meta = PREF_META.get(default_pref, PREF_META["大阪府"])

    # 1) 手動補正辞書（変電所No優先）
    ov_pt = overrides.get(("NO", sno))
    if not ov_pt:
        for pf in cand_prefs:
            ov_pt = overrides.get((pf, dname)) or overrides.get((pf, rname)) or overrides.get((pf, nk))
            if ov_pt:
                break
    if ov_pt:
        t_pref = resolve_pref_by_pip(ov_pt[0], ov_pt[1], boundaries, fallback_pref=default_pref)
        return {"lat": ov_pt[0], "lng": ov_pt[1], "pref": t_pref, "c_acc": "manual_override", "c_src": "manual_override", "c_note": "手動補正辞書確定", "rej": 0}

    # 2) OSM実在変電所（支社候補府県横断探索 -> PIP真府県確定）
    bosm, t_pref, gst, rej, mk = pick_best_osm_coord_for_branch(nk, bp, osm_coords, boundaries, raw_name=rname)
    if bosm:
        mk_tag = "/括弧除去一致" if mk == "paren_base" else ("/表記揺れ" if mk == "alias" else "")
        return {
            "lat": float(bosm["lat"]), "lng": float(bosm["lng"]), "pref": t_pref or default_pref,
            "c_acc": "exact_osm", "c_src": "osm",
            "c_note": f"OSM実在({bosm.get('geomType', 'osm')}/{gst}{mk_tag})", "rej": rej,
        }

    # 3) 国土地理院 地名推定
    gpt = lookup_gsi_approx_coord_for_branch(bp, nk, boundaries, gsi_cache, gsi_budget)
    if gpt:
        return {"lat": gpt[0], "lng": gpt[1], "pref": gpt[3], "c_acc": "approx_geocoded", "c_src": "gsi_approx", "c_note": f"地理院地名推定({gpt[2]})", "rej": rej}

    # 4) 座標特定不可（支社代表府県の中心付近へ仮配置）
    h = abs(hash(sno + rname))
    return {
        "lat": round(meta["center"][0] + ((h % 120) - 60) * 0.0012, 5),
        "lng": round(meta["center"][1] + (((h // 120) % 120) - 60) * 0.0014, 5),
        "pref": default_pref,
        "c_acc": "unlocated", "c_src": "unlocated",
        "c_note": "座標特定不可(越境除外含む)" if rej else "座標特定不可(OSM未登録)", "rej": rej,
    }


def build_primary_upper_index(upper_rows: list, tr_actual: dict, osm_coords: dict, boundaries: dict) -> dict:
    """77/22kV・77/33kV・154/77kV・275/77kV 上位変電所の距離参照インデックスを構築"""
    by_v2 = defaultdict(list)
    seen = set()
    for u in upper_rows:
        nk = normalize_sub_name(u["raw_name"])
        op = float(u.get("op_cap") or 0.0)
        if not nk or op <= 0:
            continue
        bp = u["branch_prefix"]
        best, t_pref, _, _, _ = pick_best_osm_coord_for_branch(nk, bp, osm_coords, boundaries, raw_name=u["raw_name"])
        if not best:
            continue
        ukey = (u["sub_no"], u["v1_kv"], u["v2_kv"])
        if ukey in seen:
            continue
        seen.add(ukey)
        st = tr_actual.get((u["sub_no"], u["v1_kv"], u["v2_kv"])) or tr_actual.get((u["sub_no"], "", ""))
        util, exc = None, 0
        if st and st.get("p99ForwardMW") is not None:
            util = round(min(100.0, (st["p99ForwardMW"] / op) * 100.0), 1)
            if st.get("_hourly"):
                exc = sum(1 for v in st["_hourly"] if abs(v) <= op * 2.0 and max(0.0, v) + 2.0 > op)
        elif u.get("fc_flow") is not None:
            util = round(min(100.0, (u["fc_flow"] / op) * 100.0), 1)
        by_v2[u["v2_kv"]].append({
            "subNo": u["sub_no"],
            "name": u["raw_name"] if u["raw_name"].endswith(("変電所", "開閉所")) else f"{u['raw_name']}変電所",
            "pref": t_pref or "大阪府",
            "volt": u["volt"],
            "lat": float(best["lat"]), "lng": float(best["lng"]),
            "opCapacity": round(op, 1), "utilPct": util, "sim2mwExceedHours": exc,
            "_st": st,
        })
    print(f"[INFO] 上位変電所距離参照インデックス構築完了: 計{sum(len(v) for v in by_v2.values())}件 (22kV={len(by_v2['22'])}, 33kV={len(by_v2['33'])}, 77kV={len(by_v2['77'])})")
    return dict(by_v2)


def _apply_diff(items: list, old_items: list) -> dict:
    old_map = {x.get("id"): x for x in (old_items or []) if x.get("id")}
    added = improved = worsened = unchanged = 0
    for it in items:
        prev = old_map.get(it["id"])
        if not prev:
            it["diffStatus"], it["diffDetail"] = "new", "新規登録"
            added += 1
            continue
        d_bn = int(it["bottleneckIndex"]) - int(prev.get("bottleneckIndex", it["bottleneckIndex"]))
        if d_bn >= 2:
            it["diffStatus"], it["diffDetail"] = "improved", f"総合BN +{d_bn}"
            improved += 1
        elif d_bn <= -2:
            it["diffStatus"], it["diffDetail"] = "worsened", f"総合BN {d_bn}"
            worsened += 1
        else:
            it["diffStatus"], it["diffDetail"] = "unchanged", ""
            unchanged += 1
    return {"new": added, "improved": improved, "worsened": worsened, "unchanged": unchanged}


def build_kepco_records(ingested: dict, osm_coords: dict, places: list, boundaries: dict, overrides: dict, gsi_cache: dict, manual_overlays: dict, skip_infra: bool = False):
    stats = defaultdict(int)
    gsi_budget = [500]
    dist_rows = ingested["dist_rows"]
    topo_map = ingested["topo"]["by_dist_key"]
    line_actual_by_no = ingested["line_actual_by_no"]
    line_actual_by_dst = ingested["line_actual_by_dst"]
    tr_actual = ingested["tr_actual"]
    trend_p99_old = (ingested.get("trend") or {}).get("p99ByLineNo") or {}
    primary_idx = build_primary_upper_index(ingested["upper_rows"], tr_actual, osm_coords, boundaries)

    # 1) 全1,295件の座標特定＆真の府県PIP確定
    unique = []
    seen_keys = set()
    for rec in dist_rows:
        k = (rec["sub_no"], rec["v1_kv"], rec["v2_kv"])
        if k in seen_keys:
            continue
        seen_keys.add(k)
        rec["_nk"] = normalize_sub_name(rec["raw_name"])
        cd = resolve_coord_for_row(rec, osm_coords, boundaries, overrides, gsi_cache, gsi_budget)
        rec["_coord"] = cd
        rec["pref"] = cd["pref"]
        rec["served_prefs"] = [cd["pref"]]
        rec["_id"] = f"kepco-{rec['sub_no']}-{rec['v1_kv'].replace('.', '')}"
        rec["_osm_reg"] = "chubu" if rec["pref"] in ("福井県", "岐阜県", "三重県") else "kansai"
        stats[f"coord_{cd['c_acc']}"] += 1
        if cd["c_acc"] in ("exact_osm", "manual_override"):
            stats["osm_coords"] += 1
        stats["border_rejected_count"] += cd["rej"]
        unique.append(rec)

    print(
        f"[INFO] 座標特定結果 ({len(unique)}件): "
        f"OSM実在={stats['coord_exact_osm']} / 手動補正={stats['coord_manual_override']} / "
        f"地理院推定={stats['coord_approx_geocoded']} / 未特定={stats['coord_unlocated']}"
    )

    # 2) 先行して確定座標変電所の M3/M4 立地インフラ指標を取得（ボロノイ空間需要ウェイトにも活用！）
    infra_results = {}
    if not skip_infra:
        infra_targets = [
            {
                "id": r["_id"], "lat": r["_coord"]["lat"], "lng": r["_coord"]["lng"],
                "pref": r["pref"], "osmRegion": r["_osm_reg"],
                "m2Status": "spatial_est", "actualUtilPct": None,
            }
            for r in unique if r["_coord"]["c_acc"] in ("exact_osm", "manual_override")
        ]
        infra_results = evaluate_site_infra_batch(infra_targets)

    # 3) 兄弟グループ＆共有パイプ空間需要ウェイトを集計
    upper_groups = defaultdict(lambda: {"count": 0, "op_sum": 0.0, "urban": 0})
    share_groups = defaultdict(lambda: {"count": 0, "weight_sum": 0.0, "op_sum": 0.0})

    for rec in unique:
        k = (rec["sub_no"], rec["v1_kv"], rec["v2_kv"])
        tp = topo_map.get(k, {})
        rec["_tp"] = tp
        meta = PREF_META.get(rec["pref"], PREF_META["大阪府"])
        inf_m = (infra_results.get(rec["_id"]) or {}).get("infraMetrics")
        sw = compute_spatial_demand_weight(rec, rec["op_cap"], infra_metrics=inf_m, pref_urban=meta["urban"])
        rec["_spatial_w"] = sw

        ugk = tp.get("upper_group_key") or ""
        if ugk:
            g = upper_groups[ugk]
            g["count"] += 1
            g["op_sum"] += rec["op_cap"]
            g["urban"] += bool(meta["urban"] or meta["trend"] == "growing")
        sgk = tp.get("share_group_key") or ""
        if sgk:
            sg = share_groups[sgk]
            sg["count"] += 1
            sg["weight_sum"] += sw
            sg["op_sum"] += rec["op_cap"]

    # 4) 各変電所の M1/M2 計算＆M3/M4 統合
    items = []
    for rec in unique:
        pref, rname, nk, sno = rec["pref"], rec["raw_name"], rec["_nk"], rec["sub_no"]
        dname = rname if rname.endswith(("変電所", "局", "変")) else f"{rname}変電所"
        meta = PREF_META.get(pref, PREF_META["大阪府"])
        bank, op_cap = rec["bank"], rec["op_cap"]
        rated = rec["rated"] if rec["rated"] > 0 else op_cap
        av_s, av_u = rec["avail_self"], rec["avail_up"]
        curtail, curtail_u = rec["curtail"], rec["curtail_upper"]
        cd = rec["_coord"]
        lat, lng, c_acc, c_src, c_note = cd["lat"], cd["lng"], cd["c_acc"], cd["c_src"], cd["c_note"]
        ncity = resolve_nearest_city(lat, lng, pref, places) if c_acc != "unlocated" else "特定不可"
        unit_cap = round(rated / bank, 1)
        n1_firm = 0.0 if bank <= 1 else round(min(op_cap, unit_cap * (bank - 1) * 1.05), 1)

        tp = rec["_tp"]
        ugk = tp.get("upper_group_key") or ""
        sgk = tp.get("share_group_key") or ""
        ugrp = upper_groups.get(ugk) if ugk else None
        sgrp = share_groups.get(sgk) if sgk else None
        sib_cnt = ugrp["count"] if ugrp else 1
        sib_op = round(ugrp["op_sum"], 1) if ugrp else round(op_cap, 1)

        match_kind, flow_st, equip_rec = pick_best_actual_for_dist(rec, tp, line_actual_by_no, line_actual_by_dst, tr_actual)

        # 上位系統の実績負荷率・+2MW超過時間・按分余力・複数年トレンド
        ptr = tp.get("parent_upper_tr")
        pln = tp.get("parent_line")
        up_util = up_alloc = None
        up_sim2 = 0
        trend_ratio = None

        if pln and pln["line_no"] in trend_p99_old and flow_st and flow_st.get("line_no") == pln["line_no"]:
            old_v = trend_p99_old[pln["line_no"]]
            if old_v >= 2.0:
                trend_ratio = round(flow_st["p99ForwardMW"] / old_v, 2)

        # 上位設備（親変圧器または共有親送電線）の実績から上流負荷率を算出
        up_ref_st = None
        up_ref_op = 0.0
        if ptr:
            up_ref_st = tr_actual.get((ptr["sub_no"], ptr["v1_kv"], ptr["v2_kv"])) or tr_actual.get((ptr["sub_no"], "", ""))
            up_ref_op = float(ptr.get("op_cap") or 0.0)
        if not up_ref_st and match_kind in ("shared_line", "upper_tr") and flow_st and equip_rec:
            up_ref_st = flow_st
            up_ref_op = float(equip_rec.get("op_cap") or 0.0)

        if up_ref_st and up_ref_op > 0:
            uflow = up_ref_st["p99ForwardMW"]
            up_util = round(min(100.0, (uflow / up_ref_op) * 100.0), 1)
            if up_ref_st.get("_hourly"):
                up_sim2 = sum(1 for v in up_ref_st["_hourly"] if abs(v) <= up_ref_op * 2.0 and max(0.0, v) + 2.0 > up_ref_op)
            uraw = max(0.0, up_ref_op - uflow * 1.10)
            cf = (
                (1.0 if sib_cnt <= 1 else (0.85 if sib_cnt == 2 else (0.70 if sib_cnt <= 4 else 0.55)))
                * (1.0 - 0.15 * ((ugrp["urban"] / sib_cnt) if ugrp and sib_cnt >= 2 else 0.0))
            )
            up_alloc = round(uraw * (op_cap / max(op_cap, sib_op)) * cf, 1)

        # 距離ベースの最寄り上位変電所参照（特に22/6.6・33/6.6でCSV送電線未記載の場合）
        up_inf_dist, inf_sub = False, None
        if up_util is None and c_acc != "unlocated":
            cands = primary_idx.get(rec["v1_kv"]) or primary_idx.get("77") or []
            near = min(((haversine_km(lat, lng, c["lat"], c["lng"]), c) for c in cands), key=lambda x: x[0], default=(99.0, None))
            if near[1] and near[0] <= 15.0:
                up_inf_dist = True
                inf_sub = {k: v for k, v in near[1].items() if k != "_st"} | {"distKm": round(near[0], 1)}
                stats["upper_inferred_by_dist_count"] += 1

        # === M2 実潮流／上限保証／ボロノイ空間推計 ===
        m2_conf = "csv_only"
        clean_agg = None
        share_weight = 1.0
        s_pk = s_p99 = s_p95 = s_p50 = s_ev_max = s_ev_p99 = 0.0
        out_cnt, out_max = 0, 0.0
        mcol = ""

        if match_kind == "dedicated_line" and flow_st and flow_st.get("_hourly") is not None:
            plim = min(op_cap * 2.0, rated * 1.5) if rated > 0 else op_cap * 2.0
            agg = aggregate_signed_hourly(flow_st["_months"], flow_st["_hours"], flow_st["_hourly"], scale=1.0, phys_limit_mw=plim)
            if agg and (agg["outlierCount"] / max(1, agg["totalRawHours"])) <= 0.15 and agg["p99ForwardMW"] <= op_cap * 1.15:
                clean_agg = agg
                m2_conf = "dedicated_line"
                mcol = f"[専用引込線実測] {flow_st['colLabel']}"
                stats["m2_conf_dedicated_line"] += 1

        if clean_agg is None and match_kind in ("dedicated_line", "shared_line", "upper_tr") and flow_st and flow_st.get("_hourly") is not None:
            raw_p99 = float(flow_st["p99ForwardMW"] or 0.0)
            equip_op = float((equip_rec or {}).get("op_cap") or 0.0)

            # 最悪ケース上限チェック：共有パイプ全体が100%この変電所1箇所に入っても70%未満なら数学的に安全確定！
            is_upper_bounded = (
                raw_p99 > 0.0
                and (raw_p99 + 2.0) <= (op_cap * 0.70)
                and (up_util is None or up_util <= 70.0)
            )
            if is_upper_bounded:
                m2_conf = "upper_bounded"
                share_weight = 1.0
                stats["m2_conf_upper_bounded"] += 1
            else:
                m2_conf = "voronoi_disagg"
                if sgrp and sgrp["count"] >= 2 and sgrp["weight_sum"] > 0:
                    w_ratio = rec["_spatial_w"] / sgrp["weight_sum"]
                    # 共有設備に他にも需要家・77/22kV変圧器等がぶら下がる場合の物理補正
                    cap_share_cap = op_cap / max(op_cap, sgrp["op_sum"], equip_op * 0.65)
                    share_weight = round(min(0.95, max(0.08, w_ratio * 0.75 + cap_share_cap * 0.25)), 3)
                else:
                    # 6.6kVテーブル上は1件だが共有線・構内77/22併設等でraw_p99が大きい場合の安全按分
                    if raw_p99 > op_cap * 0.95:
                        co_cap = sum(u.get("op_cap", 0.0) for u in (tp.get("co_located_upper") or []))
                        denom = max(op_cap + co_cap, equip_op * 0.75, raw_p99 * 1.15)
                        share_weight = round(min(0.90, max(0.15, op_cap / denom)), 3)
                    else:
                        share_weight = 1.0
                stats["m2_conf_voronoi_disagg"] += 1

            plim = max(op_cap * 2.0, 200.0)
            agg = aggregate_signed_hourly(flow_st["_months"], flow_st["_hours"], flow_st["_hourly"], scale=share_weight, phys_limit_mw=plim)
            if agg:
                clean_agg = agg
                tag = "上限保証(全流<70%)" if m2_conf == "upper_bounded" else f"空間按分×{share_weight:.2f}"
                mcol = f"[{tag}] {flow_st['colLabel']}"

        if clean_agg is None:
            m2_conf = "csv_only"
            stats["m2_conf_csv_only"] += 1

        if clean_agg:
            out_cnt, out_max = clean_agg["outlierCount"], clean_agg["outlierMaxAbsMW"]
            s_pk, s_p99, s_p95, s_p50, s_ev_max, s_ev_p99 = (
                clean_agg["peakForwardMW"], clean_agg["p99ForwardMW"], clean_agg["p95ForwardMW"],
                clean_agg["p50ForwardMW"], clean_agg["eveningPeakMW"], clean_agg["eveningP99MW"],
            )

        sim_res = run_hourly_2mw_simulation(clean_agg["cleanHourly"] if clean_agg else None, op_cap, n1_firm, bank, s_p99, s_pk)
        if clean_agg:
            stats["sim2mw_exceed_sub_count"] += bool((sim_res["sim2mw_normal_exceed_hours"] or 0) > 0)
            stats["sim2mw_chronic80_100h_count"] += bool((sim_res["sim2mw_over80_hours"] or 0) >= 100)
            stats["sim2mw_n1_exceed_sub_count"] += bool((sim_res["sim2mw_n1_exceed_hours"] or 0) > 0)

        a_pk = a_p99 = a_p95 = a_p50 = a_ev_m = a_ev_p99 = a_rev = a_util = m_fwd = m_rev = m_avg = s_sum = None
        prof, rev_h, stress, sf = "day_summer", False, 1.15, 1.12
        if clean_agg:
            a_pk, a_p99, a_p95, a_p50, a_ev_m, a_ev_p99, a_rev = s_pk, s_p99, s_p95, s_p50, s_ev_max, s_ev_p99, clean_agg["peakReverseMW"]
            stress, m_fwd, m_rev, m_avg, s_sum, prof, rev_h = (
                clean_agg["seasonalStress"], clean_agg["monthlyForwardMax"], clean_agg["monthlyReverseMax"],
                clean_agg["monthlyAvgMW"], clean_agg["seasonalSummary"], clean_agg["peakProfile"], clean_agg["reverseHeavy"],
            )
            sf = round(1.10 + (0.04 if stress >= 1.25 else 0.0), 2)
            a_util = round(min(100.0, (s_p99 / max(1.0, op_cap)) * 100.0), 1)
            mn = max(0.0, min(op_cap, op_cap - max(s_p99 * 1.04, s_ev_p99 * 1.05) * sf))
            est_m = round(min(mn, 2.0) if bank <= 1 else mn, 1)
            if up_alloc is not None and ((up_util or 0) >= 75.0 or up_alloc < est_m):
                est_m = round(min(est_m, min(1.5, up_alloc) if (up_util or 0) >= 85.0 else up_alloc), 1)
            elif sib_cnt >= 4:
                est_m = round(est_m * (0.85 if sib_cnt == 4 else 0.75), 1)
        else:
            sf = 1.15
            # CSV推計: 発電空容量・運用容量・近傍上位負荷率・都市度から保守推計
            ref_u = (inf_sub["utilPct"] / 100.0) if (inf_sub and inf_sub.get("utilPct") is not None) else (0.78 if meta["urban"] else 0.68)
            est_m = max(0.0, op_cap * (1.0 - min(0.92, max(0.50, ref_u + 0.08))))
            est_m = min(est_m, op_cap * 0.30, 8.0)
            if bank <= 1:
                est_m = min(est_m, 1.0)
            if av_s > 0 and av_u == 0:
                est_m = min(est_m, 2.5)
            est_m = round(max(0.0, min(op_cap, est_m)), 1)

        n1_m = 0.0 if bank <= 1 else round(max(0.0, min(est_m, n1_firm - (max(s_p99, s_ev_p99) * 1.05 if clean_agg else (op_cap - est_m)))), 1)
        up_st = (
            ("tight" if (up_util >= 80.0 or (up_alloc is not None and up_alloc < 2.0)) else ("ample" if (up_util <= 65.0 and sib_cnt <= 3 and (up_alloc is None or up_alloc >= 4.0)) else "moderate"))
            if up_util is not None
            else (("tight" if a_util >= 85.0 else ("ample" if a_util <= 65.0 and sib_cnt <= 3 else "moderate")) if a_util is not None else ("tight" if (av_s > 0 and av_u == 0) else "moderate"))
        )

        man_ov = manual_overlays.get(("NO", sno)) or manual_overlays.get((pref, rname)) or manual_overlays.get((pref, dname))
        wz = (
            man_ov["welcomeZoneStatus"]
            if (man_ov and man_ov.get("welcomeZoneStatus") in ("early", "conditional", "tight"))
            else (
                "early"
                if (
                    m2_conf in ("dedicated_line", "upper_bounded", "voronoi_disagg")
                    and est_m >= 4.0 and n1_m >= 1.5
                    and (sim_res["sim2mw_normal_exceed_hours"] or 0) == 0
                    and (sim_res["sim2mw_over80_hours"] or 0) < 100 and up_st != "tight" and sib_cnt <= 4
                )
                else ("tight" if (up_st == "tight" or est_m < 2.0 or bank <= 1 or (sim_res["sim2mw_normal_exceed_hours"] or 0) >= 5 or sib_cnt >= 30) else "conditional")
            )
        )
        stats[f"{wz}_count"] += 1

        mres = compute_module_scores(
            bank=bank, op_cap=op_cap, unit_bank_cap=unit_cap, n1_firm_cap=n1_firm, n1_margin=n1_m,
            est_fwd_margin=est_m, upper_status=up_st, upper_actual_util_pct=up_util, upper_sim2_exceed_hours=up_sim2,
            upper_inferred_by_distance=up_inf_dist, inferred_upper_util_pct=inf_sub["utilPct"] if inf_sub else None,
            sibling_count=sib_cnt, upper_allocated_margin=up_alloc, m2_confidence=m2_conf,
            scaled_p99_fwd=s_p99, scaled_evening_max=s_ev_max, scaled_evening_p99=s_ev_p99, scaled_p50_fwd=s_p50,
            actual_peak_rev=a_rev, seasonal_stress=stress, avail_self=av_s, avail_up=av_u,
            curtail=curtail, curtail_upper=curtail_u, sim_res=sim_res, manual_overlay=man_ov, trend_ratio=trend_ratio,
        )

        # 立地インフラ(M3/M4)を統合（実測負荷率が確定したので眠れる容量シグナルも最終反映）
        inf_res = infra_results.get(rec["_id"])
        if inf_res:
            im = inf_res["infraMetrics"]
            has_ind = (im["industrialAreaHa"] >= 5.0) or (im["industrialBldgCount"] >= 5)
            im["sleepingCapacitySignal"] = bool(has_ind and a_util is not None and a_util <= 55.0)
            inf_res["m4Detail"]["sleepingCapacitySignal"] = im["sleepingCapacitySignal"]
            if inf_res["m4Detail"]["urbanCapLevel"] == "high":
                stats["urban_high_cap_count"] += 1
            elif inf_res["m4Detail"]["urbanCapLevel"] == "mid":
                stats["urban_mid_cap_count"] += 1

        seismic = infer_seismic_risk(pref, f"{dname} {ncity} {tp.get('topo_path', '')}")
        ueq_disp = tp.get("topo_path") or (f"{ptr['raw_name']}({ptr['sub_no']} {ptr['volt']})" if ptr else (f"{pln['line_name']}({pln['line_no']})" if pln else ""))

        item = {
            "id": rec["_id"],
            "substationNo": sno,
            "name": dname,
            "voltageClass": rec["volt"],
            "primaryKv": rec["v1_kv"],
            "secondaryKv": rec["v2_kv"],
            "branchPrefix": rec["branch_prefix"],
            "pref": pref,
            "servedPrefs": [pref],
            "area": AREA_SHORT_NAME,
            "osmRegion": rec["_osm_reg"],
            "municipality": "",
            "address": f"{pref} {ncity}（座標:{c_acc} / {c_note}）",
            "nearestCity": ncity,
            "lat": lat, "lng": lng,
            "coordAccuracy": c_acc, "coordSource": c_src, "coordNote": c_note,
            "seismicRisk": seismic, "welcomeZone": wz,
            "bankCount": bank, "ratedCapacity": round(rated, 1),
            "opCapacity": round(op_cap, 1), "unitBankCapMW": unit_cap,
            "n1FirmCapMW": n1_firm, "n1MarginMW": n1_m,
            "n1Status": "none" if bank <= 1 else ("strong" if bank >= 3 else "standard"),
            "n1CurtailOk": rec["n1_curtail_ok"],
            "genAvailable": round(av_s, 1), "genAvailableUpper": round(av_u, 1),
            "curtailmentRisk": curtail, "curtailmentUpper": curtail_u,
            "upperEquip": ueq_disp, "upperEquipNames": ueq_disp, "upperEquipDisplay": ueq_disp,
            "topologyPath": tp.get("topo_path", ""),
            "spatialShareWeight": share_weight,
            "trendRatio": trend_ratio,
            "upperInferredByDistance": up_inf_dist, "inferredUpperSub": inf_sub,
            "upperSim2mwExceedHours": up_sim2, "manualOverlay": man_ov,
            "dataConfidence": m2_conf,
            "matchedFlowCol": mcol,
            "outlierRemovedCount": out_cnt, "outlierMaxAbsMW": out_max if out_cnt else None,
            "actualPeakForwardMW": a_pk, "actualP99ForwardMW": a_p99, "actualP95ForwardMW": a_p95, "actualP50ForwardMW": a_p50,
            "actualEveningPeakMW": a_ev_p99, "actualEveningMaxMW": a_ev_m, "actualPeakReverseMW": a_rev,
            "actualUtilPct": a_util, "upperActualUtilPct": up_util,
            "seasonalStressRatio": stress, "safetyFactorUsed": sf,
            "bankCoverageRatio": 1.0,
            "upperSiblingCount": sib_cnt, "upperSiblingOpCapMW": sib_op,
            "upperAllocatedMarginMW": up_alloc, "estForwardMarginMW": est_m,
            **{k: sim_res[k] for k in sim_res if k != "simHours"},
            "monthlyForwardMax": m_fwd, "monthlyReverseMax": m_rev, "monthlyAvgMW": m_avg, "seasonalSummary": s_sum,
            "upperGridStatus": up_st, "feederSpace": "open" if bank >= 3 else ("check" if bank == 2 else "tight"),
            "bessCompetition": ("multiple" if man_ov and man_ov["competingBessCount"] >= 2 else ("one" if man_ov and man_ov["competingBessCount"] == 1 else meta["bess"])),
            "closureSignal": "no",
            "pvCongestion": "urban" if meta["urban"] else ("high" if (rev_h or av_s <= 3.0 or av_u == 0 or "有" in curtail) else "standard"),
            "demandTrend": meta["trend"], "peakProfile": prof, "roadDistance": 1.5, "lineRouteType": meta["route"],
            "hvReinforcementNeed": "minor", "zoning": "industrial",
            "hazardFiber": "good" if seismic == "very_safe" else "check",
            "pvPotential": meta["pvPot"], "modelVersion": MODEL_VERSION, **mres,
            "officialMemo": f"【{m2_conf} {rec['volt']} No.{sno}】実質ピーク:{a_p99}MW / +2MW超過:{sim_res['sim2mw_normal_exceed_hours']}h / 厳格空き:{est_m}MW / 発電空:{av_s}MW(上位:{av_u}MW) / 経路:{ueq_disp or '-'}",
            "diffStatus": "unchanged", "diffDetail": "",
        }
        if inf_res:
            apply_infra_bottleneck(item, inf_res)
            if item["gridBottleneckIndex"] >= 80 and item["bottleneckIndex"] < 80:
                stats["infra_demoted_from_s_count"] += 1
        elif item["gridBottleneckIndex"] >= 80:
            stats["unverified_grid_s_count"] += 1
        items.append(item)

    return items, dict(stats)


def main():
    parser = argparse.ArgumentParser(description="GridScout 6.6kV KEPCO データ自動取得・評価司令塔")
    parser.add_argument("--use-cache", action="store_true", help="raw_kepco/ キャッシュCSVを使用")
    parser.add_argument("--skip-trend", action="store_true", help="過去年度トレンド比較をスキップ")
    parser.add_argument("--skip-infra", action="store_true", help="M3/M4 PBFスキャンをスキップ")
    parser.add_argument("--skip-hazard", action="store_true", help="ハザードタイル判定をスキップ")
    parser.add_argument("--skip-urban", action="store_true", help="都市計画API(XKT001/002)をスキップ")
    parser.add_argument("--skip-muni", action="store_true", help="逆ジオコーダ＆関電増強マップ照合をスキップ")
    args = parser.parse_args()

    use_cache = args.use_cache or (os.environ.get("KEPCO_USE_RAW_CACHE", "0") == "1")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now(JST)
    print(f"[INFO] 関西電力送配電 自動取得開始 {MODEL_VERSION} (osmium={HAS_OSMIUM}, pyogrio={HAS_PYOGRIO}, cache={use_cache})")

    osm_coords, places, pbf_polys, pbf_stats = load_or_build_osm_coords()
    boundaries = load_or_build_pref_boundaries(pbf_polys)
    overrides, overlays, gsi_cache = load_substation_overrides(), load_manual_overlays(), load_gsi_approx_cache()

    ingested = ingest_all_kepco(use_cache=use_cache, include_trend=(not args.skip_trend))
    if not ingested["dist_rows"]:
        raise RuntimeError("関西電力送配電 6.6kV配電用変電所の抽出件数が0件でした。")

    items, stats = build_kepco_records(
        ingested, osm_coords, places, boundaries, overrides, gsi_cache, overlays, skip_infra=args.skip_infra
    )
    save_gsi_approx_cache(gsi_cache)

    # 関電公式「蓄電池大規模増強必要地域マップ」独立照合（案B: 点数外）
    if not args.skip_muni:
        bess_map_stats = enrich_municipalities_and_bess_map(items)
    else:
        for it in items:
            it.setdefault("kepcoBessZone", {"status": "unknown", "label": "未照合", "shortLabel": "未照合", "municipality": ""})
        bess_map_stats = {"skipped": True}

    # 軸②：航空写真AI（デフォルト停止、AERIAL_MAX_CALLS > 0 時のみ実行）
    if HAS_AERIAL_SCREEN and screen_substations is not None and int(os.environ.get("AERIAL_MAX_CALLS", "0") or "0") > 0:
        aerial_summary = screen_substations(items)
    else:
        for it in items:
            it["aerialScreen"] = {
                "status": "paused", "landTier": None, "badgeLabel": None,
                "bestCandidate": None, "hasNonAgri": False, "urbanSummary": "",
                "candidates": [], "checkedZoomStages": [], "fromCache": False,
            }
        aerial_summary = {"eligible": 0, "cacheHits": 0, "apiExecuted": 0, "apiKeyConfigured": False}

    # 軸③：都市計画4分類＆用途地域（国交省 XKT001/XKT002・点数外）
    if not args.skip_urban and HAS_URBAN_PLAN and enrich_urban_plan is not None:
        urban_summary = enrich_urban_plan(items)
    else:
        for it in items:
            it["urbanPlan"] = {
                "status": "skipped", "category": None, "label": None, "shortLabel": None,
                "color": None, "dcSuitability": "", "zoneName": "", "polygons": [], "fromCache": False,
            }
        urban_summary = {"eligible": 0, "completed": 0, "apiKeyConfigured": bool(os.environ.get("MLIT_API_KEY"))}

    # 軸④：変電所直下ハザード（洪水L2/土砂/津波）＆周囲1km浸水率
    if not args.skip_hazard and HAS_HAZARD_CHECK and enrich_hazard is not None:
        hazard_summary = enrich_hazard(items)
    else:
        for it in items:
            it["hazard"] = {
                "status": "skipped", "directHazard": False, "directFlood": False,
                "directFloodDepth": "", "directLandslide": False, "directLandslideType": "",
                "directTsunami": False, "directReasons": [], "around1kmFloodPct": None,
                "source": "gsi_disaportal_z15_z13",
            }
        hazard_summary = {"eligible": 0, "completed": 0, "directHazardCount": 0}

    old_items = json.loads(LATEST_JSON.read_text(encoding="utf-8")).get("substations", []) if LATEST_JSON.exists() else []
    diff = _apply_diff(items, old_items)

    payload = {
        "schemaVersion": SCHEMA_VERSION,
        "snapshotDate": now.strftime("%Y-%m-%d"),
        "updatedAt": now.strftime("%Y-%m-%d %H:%M JST"),
        "sourceUrl": KEPCO_DISCLOSURE_URL,
        "area": AREA_FULL_NAME,
        "modelVersion": MODEL_VERSION,
        "totalCount": len(items),
        "pbfStats": pbf_stats,
        "actualFlowStats": stats,
        "actualFlowMeta": ingested["meta"],
        "kepcoBessMapStats": bess_map_stats,
        "aerialScreenStats": aerial_summary,
        "urbanPlanStats": urban_summary,
        "hazardStats": hazard_summary,
        "diffSummary": diff,
        "substations": items,
    }
    LATEST_JSON.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    with LATEST_CSV.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow([
            "変電所No", "府県", "市区町村", "変電所名", "電圧", "関電増強マップ", "連系判定",
            "直下ハザード", "直下ハザード詳細", "周囲1km浸水率%", "都市計画区分",
            "総合BN(M1-4)", "系統BN(M1-2)", "BN要因", "M1", "M2", "M3通信道路", "M4工業平地",
            "M2確度", "空間按分係数", "過去年トレンド比", "立地評価済",
            "+2MW超過h", "+2MW_80%超h", "+2MW最小残MW", "バンク数", "運用MW", "実質ピークMW",
            "厳格空きMW", "発電空MW", "上位考慮空MW", "上位兄弟数", "トポロジー経路", "緯度", "経度", "座標確度",
        ])
        for x in items:
            hz = x.get("hazard") or {}
            up = x.get("urbanPlan") or {}
            bz = x.get("kepcoBessZone") or {}
            hz_flag = "NG(直下ハザード)" if hz.get("directHazard") else ("安全" if hz.get("status") == "ok" else (hz.get("status") or ""))
            w.writerow([
                x["substationNo"], x["pref"], x["municipality"], x["name"], x["voltageClass"],
                bz.get("shortLabel", ""), x["welcomeZone"],
                hz_flag, "・".join(hz.get("directReasons") or []),
                hz.get("around1kmFloodPct") if hz.get("around1kmFloodPct") is not None else "",
                up.get("label") or "",
                x["bottleneckIndex"], x["gridBottleneckIndex"], x["bottleneckReason"],
                x["modules"]["m1"], x["modules"]["m2"],
                x["modules"]["m3"] if x["modules"]["m3"] is not None else "",
                x["modules"]["m4"] if x["modules"]["m4"] is not None else "",
                x["m2Confidence"], x["spatialShareWeight"], x["trendRatio"] or "",
                "YES" if x["infraEvaluated"] else "NO",
                x["sim2mw_normal_exceed_hours"], x["sim2mw_over80_hours"], x["sim2mw_min_margin_mw"],
                x["bankCount"], x["opCapacity"], x["actualP99ForwardMW"],
                x["estForwardMarginMW"], x["genAvailable"], x["genAvailableUpper"],
                x["upperSiblingCount"], x["topologyPath"], x["lat"], x["lng"], x["coordAccuracy"],
            ])

    eval_items = [x for x in items if x["infraEvaluated"]]
    safe_clear_top15 = sorted(
        [
            x for x in (eval_items or items)
            if not (x.get("hazard") or {}).get("directHazard")
            and (x.get("kepcoBessZone") or {}).get("status") == "clear"
        ],
        key=lambda x: (-x["bottleneckIndex"], -x["gridBottleneckIndex"], -x["potentialIndex"]),
    )[:15]

    print("=" * 98)
    print(
        f"[SUMMARY] 全{len(items)}件 | M2確度内訳: 実測={stats.get('m2_conf_dedicated_line',0)} / "
        f"上限保証={stats.get('m2_conf_upper_bounded',0)} / 空間推計={stats.get('m2_conf_voronoi_disagg',0)} / "
        f"CSV推計={stats.get('m2_conf_csv_only',0)} | 立地評価済={len(eval_items)}件"
    )
    print("[VERIFY] 直下ハザードなし ＆ 関電増強マップ対象外(有望) 上位15変電所:")
    for i, it in enumerate(safe_clear_top15, 1):
        print(
            f"  #{i:02d} [{it['substationNo']}] {it['name']} ({it['pref']} {it['municipality']}) {it['voltageClass']} {it['bankCount']}B×{it['unitBankCapMW']}MW | "
            f"M1:{it['modules']['m1']}/M2:{it['modules']['m2']}({it['m2Confidence']})/M3:{it['modules']['m3']}/M4:{it['modules']['m4']} -> 総合BN:{it['bottleneckIndex']}"
        )
    print("=" * 98)
    print(f"[DONE] 合計 {len(items)} 変電所を保存しました -> {LATEST_JSON}")


if __name__ == "__main__":
    main()
