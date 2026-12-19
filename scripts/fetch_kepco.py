#!/usr/bin/env python3
"""
GridScout 6.6kV KEPCO（関西電力送配電版） 系統実データ自動取得・厳格3区分ゲート評価司令塔 (v2.0)
【v2.0_kepco_strict_fcfs 主要改修】
- 3区分厳格判定: PASS（専用線MW / 末端MVA上界 / 厳格収支計算 / 6条件上限保証）/ UNKNOWN（Tier2上位通過・Tier3未計測）/ FAIL（物理制約NG）
- ボロノイ空間按分・CSV決め打ちの「根拠なき空きMW」を完全撤廃（UNKNOWNは estForwardMarginMW=null / 点数=null）
- 欠測0埋め廃止（NaN伝播）・1L+2L完全合算・公式潮流正方向のみ使用（19-22h符号推測廃止）・両端乖離検証
- 年間最大(p100)基準＋瞬間スパイク(p99.9比較)要確認隔離・変圧器N-1の×1.05撤廃・77kV送電線N-1（二重割りなし）
- 先行先着（FCFS）完全統一＋全階層上流ハードゲート＋残り枠数/レース警告＋バンク偏り・発電相殺・大阪都心ガード
- N-1必須 / N-1非必須（1MW級・単機許容）の2モード判定を同時出力
"""
import argparse
import csv
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))

from area_config import (
    AREA_FULL_NAME,
    AREA_SHORT_NAME,
    BRANCH_PREFIX_TO_PREFS,
    JST,
    KEPCO_DISCLOSURE_URL,
    KEPCO_WELCOME_ZONE_JSON_URL,
    KEPCO_WELCOME_ZONE_PDF_URL,
    KEPCO_WELCOME_ZONE_URL,
    LATEST_CSV,
    LATEST_JSON,
    OUT_DIR,
    PREF_META,
    USER_AGENT_PREFIX,
    WELCOME_ZONES_FILE,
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
    normalize_sub_name,
    pick_best_osm_coord_for_branch,
    resolve_nearest_city,
    resolve_pref_by_pip,
    save_gsi_approx_cache,
)
from kepco_ingest import (
    DC_LOAD_MVA,
    evaluate_dist_flow_strict,
    evaluate_upstream_chain,
    ingest_all_kepco,
    load_manual_overlays,
)
from grid_scoring import (
    apply_infra_bottleneck,
    compute_module_scores_v2,
    evaluate_kepco_verdict,
    run_hourly_2mw_simulation,
)
from site_infra import evaluate_site_infra_batch

try:
    from aerial_screen import screen_substations
    HAS_AERIAL_SCREEN = True
except Exception:
    screen_substations = None
    HAS_AERIAL_SCREEN = False

try:
    from urban_plan import enrich_urban_plan
    HAS_URBAN_PLAN = True
except Exception:
    enrich_urban_plan = None
    HAS_URBAN_PLAN = False

try:
    from hazard_check import enrich_hazard
    HAS_HAZARD_CHECK = True
except Exception:
    enrich_hazard = None
    HAS_HAZARD_CHECK = False

SCHEMA_VERSION = "2.2-kepco-v2"
MODEL_VERSION = "v2.0.2_kepco_strict_fcfs"

OSAKA_CORE_WARDS = ("大阪市北区", "大阪市中央区", "大阪市西区", "大阪市浪速区", "大阪市福島区", "大阪市天王寺区")
UNDERGROUND_URBAN_WARDS = OSAKA_CORE_WARDS + (
    "大阪市阿倍野区", "大阪市都島区", "大阪市淀川区", "大阪市西淀川区", "大阪市大正区", "大阪市港区",
    "神戸市中央区", "神戸市兵庫区", "京都市中京区", "京都市下京区", "京都市上京区",
)
OSAKA_CORE_SUB_KEYWORDS = ("中之島", "船場", "高津", "曽根崎", "西扇町", "本町", "堂島", "北浜", "道頓堀", "難波", "心斎橋", "梅田", "天満", "福島", "阿波座", "堀江", "天王寺", "萩之茶屋")


def _detect_downtown_flags(pref: str, municipality: str, raw_name: str, lat: float, lng: float, coord_acc: str) -> tuple:
    """大阪都心コア(UNKNOWN固定対象)および都心部地中配電エリア(無償こう長150m/管路制約注意)を判定"""
    m_clean = re.sub(r"\s+", "", str(municipality or ""))
    nm = str(raw_name or "")
    is_core = any(w in m_clean for w in OSAKA_CORE_WARDS) or (pref == "大阪府" and any(k in nm for k in OSAKA_CORE_SUB_KEYWORDS))
    # 確定座標が大阪駅〜難波〜本町の中央ビジネス街BBOX内にある場合も大阪都心コアとみなす
    if not is_core and pref == "大阪府" and coord_acc in ("exact_osm", "manual_override"):
        if 34.652 <= lat <= 34.712 and 135.475 <= lng <= 135.535:
            is_core = True
    is_underground = is_core or any(w in m_clean for w in UNDERGROUND_URBAN_WARDS)
    return is_core, is_underground


def resolve_coord_for_row(rec: dict, osm_coords: dict, boundaries: dict, overrides: dict, gsi_cache: dict, gsi_budget: list) -> dict:
    bp = rec["branch_prefix"]
    rname, nk, sno = rec["raw_name"], rec["_nk"], rec["sub_no"]
    dname = rname if rname.endswith(("変電所", "局", "変")) else f"{rname}変電所"
    cand_prefs = BRANCH_PREFIX_TO_PREFS.get(bp) or ["大阪府"]
    default_pref = cand_prefs[0]
    meta = PREF_META.get(default_pref, PREF_META["大阪府"])

    ov_pt = overrides.get(("NO", sno))
    if not ov_pt:
        for pf in cand_prefs:
            ov_pt = overrides.get((pf, dname)) or overrides.get((pf, rname)) or overrides.get((pf, nk))
            if ov_pt:
                break
    if ov_pt:
        t_pref = resolve_pref_by_pip(ov_pt[0], ov_pt[1], boundaries, fallback_pref=default_pref)
        return {"lat": ov_pt[0], "lng": ov_pt[1], "pref": t_pref, "c_acc": "manual_override", "c_src": "manual_override", "c_note": "手動補正辞書確定", "rej": 0}

    bosm, t_pref, gst, rej, mk = pick_best_osm_coord_for_branch(nk, bp, osm_coords, boundaries, raw_name=rname)
    if bosm:
        mk_tag = "/括弧除去一致" if mk == "paren_base" else ("/表記揺れ" if mk == "alias" else "")
        return {
            "lat": float(bosm["lat"]), "lng": float(bosm["lng"]), "pref": t_pref or default_pref,
            "c_acc": "exact_osm", "c_src": "osm",
            "c_note": f"OSM実在({bosm.get('geomType', 'osm')}/{gst}{mk_tag})", "rej": rej,
        }

    gpt = lookup_gsi_approx_coord_for_branch(bp, nk, boundaries, gsi_cache, gsi_budget)
    if gpt:
        return {"lat": gpt[0], "lng": gpt[1], "pref": gpt[3], "c_acc": "approx_geocoded", "c_src": "gsi_approx", "c_note": f"地理院地名推定({gpt[2]})", "rej": rej}

    h = abs(hash(sno + rname))
    return {
        "lat": round(meta["center"][0] + ((h % 120) - 60) * 0.0012, 5),
        "lng": round(meta["center"][1] + (((h // 120) % 120) - 60) * 0.0014, 5),
        "pref": default_pref,
        "c_acc": "unlocated", "c_src": "unlocated",
        "c_note": "座標特定不可(越境除外含む)" if rej else "座標特定不可(OSM未登録)", "rej": rej,
    }


def load_kepco_welcome_zones(use_cache: bool = False) -> dict:
    """関西電力送配電公式ウェルカムゾーンマップ(js/data.json)を取得・キャッシュ（クロス照合専用・点数非関与）"""
    cached = None
    if WELCOME_ZONES_FILE.exists():
        try:
            cached = json.loads(WELCOME_ZONES_FILE.read_text(encoding="utf-8"))
        except Exception:
            cached = None
    if use_cache and cached and isinstance(cached.get("zones"), list):
        return cached
    try:
        r = requests.get(KEPCO_WELCOME_ZONE_JSON_URL, timeout=20, headers={"User-Agent": USER_AGENT_PREFIX})
        r.raise_for_status()
        raw_wz = r.json()
        zones = []
        for it in (raw_wz if isinstance(raw_wz, list) else []):
            def _parse_m(val, txt):
                if val is None:
                    return None, ""
                try:
                    iv = int(val)
                except Exception:
                    return None, ""
                if iv >= 99999999:
                    return None, ""
                return iv, (str(txt or "").strip() or f"{iv}ヶ月")
            m66, t66 = _parse_m(it.get("supply_voltage1"), it.get("supply_voltage_text1"))
            m22, t22 = _parse_m(it.get("supply_voltage2"), it.get("supply_voltage_text2"))
            m77, t77 = _parse_m(it.get("supply_voltage3"), it.get("supply_voltage_text3"))
            zid = str(it.get("id") or "").strip()
            zones.append({
                "id": zid,
                "name": str(it.get("location_name") or "").strip(),
                "address": str(it.get("address") or "").strip(),
                "area": str(it.get("area") or "").strip(),
                "lat": round(float(it["lat"]), 6),
                "lng": round(float(it["lng"]), 6),
                "leadMonths66kV": m66,
                "leadText66kV": t66,
                "leadMonths2233kV": m22,
                "leadText2233kV": t22,
                "leadMonths77kV": m77,
                "leadText77kV": t77,
                "areaTotalHa": float(it["area_total"]) if it.get("area_total") not in (None, "", 99999999) else None,
                "detailUrl": f"{KEPCO_WELCOME_ZONE_URL}detail/{zid}.html" if zid else KEPCO_WELCOME_ZONE_URL,
                "preferentialTitle": str(it.get("preferential_system_ttl") or "").strip(),
                "preferentialUrl": str(it.get("preferential_system_url") or "").strip(),
            })
        doc = {
            "sourceUrl": KEPCO_WELCOME_ZONE_JSON_URL,
            "pageUrl": KEPCO_WELCOME_ZONE_URL,
            "areaMapPdfUrl": KEPCO_WELCOME_ZONE_PDF_URL,
            "fetchedAt": datetime.now(JST).strftime("%Y-%m-%d %H:%M JST"),
            "zoneCount": len(zones),
            "zones": zones,
        }
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        WELCOME_ZONES_FILE.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        return doc
    except Exception:
        if cached and isinstance(cached.get("zones"), list):
            return cached
        return {
            "sourceUrl": KEPCO_WELCOME_ZONE_JSON_URL,
            "pageUrl": KEPCO_WELCOME_ZONE_URL,
            "areaMapPdfUrl": KEPCO_WELCOME_ZONE_PDF_URL,
            "fetchedAt": "",
            "zoneCount": 0,
            "zones": [],
        }


def enrich_welcome_zone_refs(items: list, wz_doc: dict, max_km: float = 5.0) -> dict:
    """各変電所と関電公式ウェルカムゾーン(6.6kV対象)の距離クロス照合（判定・スコアには一切影響させない）"""
    zones_66 = [z for z in (wz_doc.get("zones") or []) if z.get("leadMonths66kV") is not None]
    matched_total = matched_pass = matched_tier2 = 0
    for it in items:
        it["welcomeZoneRef"] = None
        if it.get("coordAccuracy") == "unlocated" or not zones_66:
            continue
        la, lo = it.get("lat"), it.get("lng")
        if la is None or lo is None:
            continue
        best = None
        for z in zones_66:
            dk = haversine_km(float(la), float(lo), float(z["lat"]), float(z["lng"]))
            if dk <= max_km and (best is None or dk < best[0]):
                best = (dk, z)
        if best:
            dk, z = best
            it["welcomeZoneRef"] = {
                "matched": True,
                "level": "direct" if dk <= 3.0 else "nearby",
                "zoneId": z["id"],
                "zoneName": z["name"],
                "area": z["area"],
                "address": z["address"],
                "distKm": round(dk, 2),
                "leadMonths66kV": z["leadMonths66kV"],
                "leadText66kV": z["leadText66kV"],
                "areaTotalHa": z.get("areaTotalHa"),
                "detailUrl": z.get("detailUrl") or KEPCO_WELCOME_ZONE_URL,
            }
            matched_total += 1
            if it.get("verdict") == "PASS":
                matched_pass += 1
            elif it.get("verdictTier") == "unknown_tier2_upstream_ok":
                matched_tier2 += 1
    return {
        "sourceUrl": wz_doc.get("sourceUrl", KEPCO_WELCOME_ZONE_JSON_URL),
        "pageUrl": wz_doc.get("pageUrl", KEPCO_WELCOME_ZONE_URL),
        "areaMapPdfUrl": wz_doc.get("areaMapPdfUrl", KEPCO_WELCOME_ZONE_PDF_URL),
        "fetchedAt": wz_doc.get("fetchedAt", ""),
        "zoneCount": len(wz_doc.get("zones") or []),
        "zone66kVCount": len(zones_66),
        "matchRadiusKm": max_km,
        "matchedTotal": matched_total,
        "matchedPass": matched_pass,
        "matchedTier2": matched_tier2,
        "zones": wz_doc.get("zones") or [],
    }


def _apply_diff(items: list, old_items: list) -> dict:
    old_map = {x.get("id"): x for x in (old_items or []) if x.get("id")}
    added = improved = worsened = unchanged = 0
    for it in items:
        prev = old_map.get(it["id"])
        if not prev:
            it["diffStatus"], it["diffDetail"] = "new", "新規登録"
            added += 1
            continue
        old_v = prev.get("verdict")
        new_v = it.get("verdict")
        if old_v and old_v != new_v:
            if new_v == "PASS":
                it["diffStatus"], it["diffDetail"] = "improved", f"{old_v}→PASS"
                improved += 1
            elif new_v == "FAIL":
                it["diffStatus"], it["diffDetail"] = "worsened", f"{old_v}→FAIL"
                worsened += 1
            else:
                it["diffStatus"], it["diffDetail"] = "unchanged", f"{old_v}→{new_v}"
                unchanged += 1
            continue
        cur_bn = it.get("bottleneckIndex")
        prev_bn = prev.get("bottleneckIndex")
        if cur_bn is not None and prev_bn is not None:
            d_bn = int(cur_bn) - int(prev_bn)
            if d_bn >= 2:
                it["diffStatus"], it["diffDetail"] = "improved", f"総合BN +{d_bn}"
                improved += 1
            elif d_bn <= -2:
                it["diffStatus"], it["diffDetail"] = "worsened", f"総合BN {d_bn}"
                worsened += 1
            else:
                it["diffStatus"], it["diffDetail"] = "unchanged", ""
                unchanged += 1
        else:
            it["diffStatus"], it["diffDetail"] = "unchanged", ""
            unchanged += 1
    return {"new": added, "improved": improved, "worsened": worsened, "unchanged": unchanged}


def build_kepco_records(
    ingested: dict,
    osm_coords: dict,
    places: list,
    boundaries: dict,
    overrides: dict,
    gsi_cache: dict,
    manual_overlays: dict,
    skip_infra: bool = False,
    prev_muni_by_id: dict = None,
):
    stats = defaultdict(int)
    gsi_budget = [500]
    dist_rows = ingested["dist_rows"]
    topo_map = ingested["topo"]["by_dist_key"]
    all_sub_names = ingested["topo"]["all_sub_names"]
    line_actual_by_no = ingested["line_actual_by_no"]
    tr_actual = ingested["tr_actual"]
    trend_p99_old = (ingested.get("trend") or {}).get("p99ByLineNo") or {}
    muni_hint = prev_muni_by_id or {}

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

    # 2) 確定座標変電所の M3/M4 立地インフラ指標を取得
    infra_results = {}
    if not skip_infra:
        infra_targets = [
            {
                "id": r["_id"], "lat": r["_coord"]["lat"], "lng": r["_coord"]["lng"],
                "pref": r["pref"], "osmRegion": r["_osm_reg"],
                "m2Status": "measured", "actualUtilPct": None,
            }
            for r in unique if r["_coord"]["c_acc"] in ("exact_osm", "manual_override")
        ]
        infra_results = evaluate_site_infra_batch(infra_targets)

    # 3) 兄弟グループ集計（FCFS情報表示＆上位枠枯渇レース警告用：減点には一切使わない！）
    upper_groups = defaultdict(lambda: {"count": 0, "op_sum": 0.0})
    for rec in unique:
        k = (rec["sub_no"], rec["v1_kv"], rec["v2_kv"])
        tp = topo_map.get(k, {})
        rec["_tp"] = tp
        ugk = tp.get("upper_group_key") or ""
        if ugk:
            upper_groups[ugk]["count"] += 1
            upper_groups[ugk]["op_sum"] += rec["op_cap"]

    # 4) 各変電所の厳格判定（PASS / UNKNOWN / FAIL）＋ 実績ベース余力 ＋ M3/M4統合
    items = []
    verdict_counts = Counter()
    pass_breakdown = Counter()
    unknown_breakdown = Counter()
    fail_breakdown = Counter()
    flow_balance_nodes = []

    for rec in unique:
        pref, rname, sno = rec["pref"], rec["raw_name"], rec["sub_no"]
        dname = rname if rname.endswith(("変電所", "局", "変")) else f"{rname}変電所"
        meta = PREF_META.get(pref, PREF_META["大阪府"])
        bank, op_cap = rec["bank"], float(rec["op_cap"])
        rated = float(rec["rated"]) if rec["rated"] > 0 else op_cap
        av_s, av_u = rec["avail_self"], rec["avail_up"]
        curtail, curtail_u = rec["curtail"], rec["curtail_upper"]
        cd = rec["_coord"]
        lat, lng, c_acc, c_src, c_note = cd["lat"], cd["lng"], cd["c_acc"], cd["c_src"], cd["c_note"]
        ncity = resolve_nearest_city(lat, lng, pref, places) if c_acc != "unlocated" else "特定不可"
        muni_pre = muni_hint.get(rec["_id"], "")

        # v2.0 厳格N-1式: ×1.05（過負荷前提）を完全撤廃！（op_capは既にMW＝MVA×0.95確認済）
        unit_cap = round(op_cap / bank, 1)
        n1_firm = 0.0 if bank <= 1 else round(op_cap * ((bank - 1) / bank), 1)

        tp = rec["_tp"]
        ugk = tp.get("upper_group_key") or ""
        ugrp = upper_groups.get(ugk) if ugk else None
        sib_cnt = ugrp["count"] if ugrp else 1
        sib_op = round(ugrp["op_sum"], 1) if ugrp else round(op_cap, 1)

        # 8,760h 厳格潮流評価 ＆ 全階層上流ゲート（ループ迂回・ぎりぎり帯・N-1非必須定格対応）
        flow_eval = evaluate_dist_flow_strict(rec, tp, line_actual_by_no, tr_actual, all_sub_names)
        upstream = evaluate_upstream_chain(
            rec, tp, line_actual_by_no, tr_actual,
            local_lines=ingested["local_lines"],
            upper_by_no=ingested["topo"]["upper_by_no"],
        )

        # 上位枠枯渇レース警告（AI Studio 論点6: 上位残余<10MW かつ 兄弟>=5）
        up_min_rem = upstream.get("minRemMW")
        up_race_warn = bool(up_min_rem is not None and up_min_rem < 10.0 and sib_cnt >= 5)

        is_core, is_underground = _detect_downtown_flags(pref, muni_pre, rname, lat, lng, c_acc)
        man_ov = manual_overlays.get(("NO", sno)) or manual_overlays.get((pref, rname)) or manual_overlays.get((pref, dname))

        verdict_info = evaluate_kepco_verdict(
            bank=bank, op_cap=op_cap, unit_bank_cap=unit_cap, n1_firm_cap=n1_firm,
            flow_eval=flow_eval, upstream=upstream, fc_flow_signed=rec.get("fc_flow_signed"),
            is_downtown_core=is_core, is_downtown_underground=is_underground, manual_overlay=man_ov,
        )

        # 複数年トレンド比（2022 vs 2025）
        pln = tp.get("parent_line")
        agg = flow_eval.get("agg")
        trend_ratio = None
        if pln and pln["line_no"] in trend_p99_old and agg and agg.get("p99ForwardMW") is not None:
            old_v = trend_p99_old[pln["line_no"]]
            if old_v >= 2.0:
                trend_ratio = round(agg["p99ForwardMW"] / old_v, 2)

        # 8,760h +2.1MVA シミュレーション（PASSおよび直接実測のみ）
        res_pad = float(flow_eval.get("residualPadMW") or 0.0)
        is_direct_series = flow_eval["kind"] in ("dedicated_mw", "flow_balance", "mva_terminal") or verdict_info["verdict"] == "PASS"
        sim_hourly = agg["cleanHourly"] if (agg and is_direct_series) else None
        eff_peak = (float(agg["peakForwardMW"]) + res_pad) if agg else 0.0
        sim_res = run_hourly_2mw_simulation(
            sim_hourly, op_cap, n1_firm, bank, eff_peak,
            p999_fwd=float(agg["p999ForwardMW"]) if agg else None,
            residual_pad_mw=res_pad,
        )

        mres = compute_module_scores_v2(
            verdict_info=verdict_info, bank=bank, op_cap=op_cap, unit_bank_cap=unit_cap,
            n1_firm_cap=n1_firm, upstream=upstream, sibling_count=sib_cnt, agg=agg,
            residual_pad_mw=res_pad, sim_res=sim_res, manual_overlay=man_ov, trend_ratio=trend_ratio,
        )

        # 統計集計
        v = verdict_info["verdict"]
        verdict_counts[v] += 1
        stats[f"verdict_{v.lower()}"] += 1
        stats[f"m2_conf_{verdict_info['m2Confidence']}"] += 1
        if v == "PASS":
            pass_breakdown[verdict_info["verdictTier"]] += 1
        elif v == "UNKNOWN":
            unknown_breakdown[verdict_info["verdictReasonCode"]] += 1
            stats[f"unk_tier_{verdict_info['verdictTier']}"] += 1
        else:
            fail_breakdown[verdict_info["verdictReasonCode"]] += 1

        if flow_eval["kind"] == "flow_balance" and flow_eval.get("flowBalanceInfo"):
            flow_balance_nodes.append({
                "subNo": sno, "name": dname, "verdict": v,
                "opCapMW": op_cap, "peakNetMW": agg["peakForwardMW"],
                **flow_eval["flowBalanceInfo"],
            })

        # 実測値の格納（UNKNOWN の共有線/親Trでも、波形グラフの参考参照用として月別値は保持しつつ個別空きMWは絶対にnull）
        a_pk = agg["peakForwardMW"] if (agg and is_direct_series) else None
        a_p999 = agg["p999ForwardMW"] if (agg and is_direct_series) else None
        a_p99 = agg["p99ForwardMW"] if (agg and is_direct_series) else None
        a_p95 = agg["p95ForwardMW"] if (agg and is_direct_series) else None
        a_p50 = agg["p50ForwardMW"] if (agg and is_direct_series) else None
        a_ev_m = agg["eveningPeakMW"] if (agg and is_direct_series) else None
        a_ev_p99 = agg["eveningP99MW"] if (agg and is_direct_series) else None
        a_night1923 = agg["nightMax19to23MW"] if (agg and is_direct_series) else None
        a_rev = agg["peakReverseMW"] if agg else None
        a_util = round(min(150.0, (eff_peak / max(1.0, op_cap)) * 100.0), 1) if (agg and is_direct_series) else None
        m_fwd = agg["monthlyForwardMax"] if agg else None
        m_rev = agg["monthlyReverseMax"] if agg else None
        m_avg = agg["monthlyAvgMW"] if agg else None
        s_sum = agg["seasonalSummary"] if agg else None
        prof = agg["peakProfile"] if agg else "day_summer"
        stress = agg["seasonalStress"] if agg else 1.15
        out_cnt = agg["outlierCount"] if agg else 0
        out_max = agg["outlierMaxAbsMW"] if (agg and out_cnt) else None

        # 立地インフラ(M3/M4)
        inf_res = infra_results.get(rec["_id"])
        if inf_res:
            im = inf_res["infraMetrics"]
            has_ind = (im["industrialAreaHa"] >= 5.0) or (im["industrialBldgCount"] >= 5)
            im["sleepingCapacitySignal"] = bool(v == "PASS" and has_ind and a_util is not None and a_util <= 55.0)
            inf_res["m4Detail"]["sleepingCapacitySignal"] = im["sleepingCapacitySignal"]

        ptr = tp.get("parent_upper_tr")
        ueq_disp = tp.get("topo_path") or (f"{ptr['raw_name']}({ptr['sub_no']} {ptr['volt']})" if ptr else (f"{pln['line_name']}({pln['line_no']})" if pln else ""))
        up_st = "tight" if upstream.get("congested") else ("ample" if upstream.get("hasHeadroom") else "moderate")
        wz = "early" if (v == "PASS" and verdict_info["marginBand"] == "ample") else ("tight" if v == "FAIL" else "conditional")
        seismic = infer_seismic_risk(pref, f"{dname} {ncity} {ueq_disp}")

        est_m = verdict_info["estForwardMarginMW"]
        n1_m = verdict_info["n1MarginMW"]
        memo_margin = f"{est_m}MW(実績ベース・先約未反映)" if est_m is not None else "未計測(UNKNOWN)"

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
            "municipality": muni_pre,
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
            "spatialShareWeight": None,
            "trendRatio": trend_ratio,
            "upperInferredByDistance": False, "inferredUpperSub": None,
            "upperSim2mwExceedHours": 0,
            "manualOverlay": man_ov,
            # v2.0 厳格3区分判定フィールド
            "verdict": v,
            "verdictTier": verdict_info["verdictTier"],
            "verdictReasonCode": verdict_info["verdictReasonCode"],
            "verdictReasonLabel": verdict_info["verdictReasonLabel"],
            "verdictNoN1": verdict_info["verdictNoN1"],
            "verdictNoN1Tier": verdict_info["verdictNoN1Tier"],
            "verdictNoN1ReasonCode": verdict_info["verdictNoN1ReasonCode"],
            "verdictNoN1ReasonLabel": verdict_info["verdictNoN1ReasonLabel"],
            "marginBand": verdict_info["marginBand"],
            "genOffsetWarning": verdict_info["genOffsetWarning"],
            "worstBankLoadMW": verdict_info["worstBankLoadMW"],
            "bankImbalanceOk": verdict_info["bankImbalanceOk"],
            "isDowntownCore": is_core,
            "isDowntownUnderground": is_underground,
            "isSmallSubstation": verdict_info["isSmallSubstation"],
            "isCurrentMva": verdict_info["isCurrentMva"],
            "dualEndDivergent": flow_eval.get("dualEndDivergent", False),
            "endDiffP95MW": flow_eval.get("endDiffP95MW", 0.0),
            "residualPadMW": res_pad,
            "flowBalanceInfo": flow_eval.get("flowBalanceInfo"),
            # 上流全階層ゲート情報（FCFS統一）
            "upstreamMeasuredCount": upstream["measuredCount"],
            "upstreamCongested": upstream["congested"],
            "upstreamCongestedLoopOnly": upstream.get("congestedLoopOnly", False),
            "upstreamAnyLineOverOpCap": upstream.get("anyLineOverOpCap", False),
            "upstreamHasHeadroom": upstream["hasHeadroom"],
            "upstreamSupplyLineN1Ok": upstream["supplyLineN1Ok"],
            "upstreamMaxUtilPct": upstream["maxUtilPct"],
            "upstreamMinRemMW": upstream["minRemMW"],
            "upstreamRemainingSlots": upstream["remainingSlots"],
            "upstreamBottleneckName": upstream["bottleneckName"],
            "upstreamRaceWarning": up_race_warn,
            "upstreamHops": upstream["hops"],
            "dataConfidence": verdict_info["m2Confidence"],
            "flowEvalKind": flow_eval["kind"],
            "matchedFlowCol": flow_eval["colLabel"],
            "outlierRemovedCount": out_cnt, "outlierMaxAbsMW": out_max,
            "missingHours": agg["missingHours"] if agg else None,
            "missingRatio": agg["missingRatio"] if agg else None,
            "peakSeasonMissingHours": agg.get("peakSeasonMissingHours") if agg else None,
            "actualPeakForwardMW": a_pk, "actualP999ForwardMW": a_p999,
            "actualP99ForwardMW": a_p99, "actualP95ForwardMW": a_p95, "actualP50ForwardMW": a_p50,
            "actualEveningPeakMW": a_ev_p99, "actualEveningMaxMW": a_ev_m,
            "actualNightMax19to23MW": a_night1923, "actualPeakReverseMW": a_rev,
            "actualUtilPct": a_util, "upperActualUtilPct": upstream["maxUtilPct"],
            "seasonalStressRatio": stress, "safetyFactorUsed": 1.0,
            "bankCoverageRatio": 1.0 if is_direct_series else 0.0,
            "upperSiblingCount": sib_cnt, "upperSiblingOpCapMW": sib_op,
            "upperAllocatedMarginMW": None,
            "estForwardMarginMW": est_m,
            "estForwardMarginNoN1MW": verdict_info.get("estForwardMarginNoN1MW"),
            **{k: sim_res[k] for k in sim_res if k != "simHours"},
            "monthlyForwardMax": m_fwd, "monthlyReverseMax": m_rev, "monthlyAvgMW": m_avg, "seasonalSummary": s_sum,
            "upperGridStatus": up_st, "feederSpace": "open" if bank >= 3 else ("check" if bank == 2 else "tight"),
            "bessCompetition": ("multiple" if man_ov and man_ov["competingBessCount"] >= 2 else ("one" if man_ov and man_ov["competingBessCount"] == 1 else meta["bess"])),
            "closureSignal": "no",
            "pvCongestion": "urban" if meta["urban"] else "standard",
            "demandTrend": meta["trend"], "peakProfile": prof, "roadDistance": 1.5, "lineRouteType": meta["route"],
            "hvReinforcementNeed": "minor", "zoning": "industrial",
            "hazardFiber": "good" if seismic == "very_safe" else "check",
            "pvPotential": meta["pvPot"], "modelVersion": MODEL_VERSION, **mres,
            "landBottleneckIndex": None,
            "officialMemo": f"【{v} / {verdict_info['verdictReasonLabel']}】{rec['volt']} No.{sno} | 最大負荷:{a_pk if a_pk is not None else '未計測'}MW (p99.9:{a_p999 if a_p999 is not None else '-'}MW) | 実績ベース余力:{memo_margin} | 上位残枠:{upstream['remainingSlots'] if upstream['remainingSlots'] is not None else '-'}件 | 経路:{ueq_disp or '-'}",
            "diffStatus": "unchanged", "diffDetail": "",
        }
        if inf_res:
            apply_infra_bottleneck(item, inf_res)
        items.append(item)

    v2_summary = {
        "modelVersion": MODEL_VERSION,
        "verdictCounts": dict(verdict_counts),
        "passBreakdown": dict(pass_breakdown),
        "unknownBreakdown": dict(unknown_breakdown),
        "failBreakdown": dict(fail_breakdown),
        "flowBalanceNodes": flow_balance_nodes,
    }
    return items, dict(stats), v2_summary


def _post_muni_downtown_enforce(items: list, v2_summary: dict):
    """自治体名確定後に大阪都心コア判定を再徹底（PASS→UNKNOWN強制隔離）"""
    demoted = 0
    for it in items:
        is_core, is_ug = _detect_downtown_flags(
            it.get("pref", ""), it.get("municipality", ""), it.get("name", ""),
            float(it.get("lat") or 0), float(it.get("lng") or 0), it.get("coordAccuracy", ""),
        )
        it["isDowntownCore"] = is_core
        it["isDowntownUnderground"] = is_ug
        if is_core and it.get("verdict") == "PASS":
            old_tier = it["verdictTier"]
            it["verdict"] = "UNKNOWN"
            it["verdictTier"] = "unknown_tier2_upstream_ok"
            it["verdictReasonCode"] = "unk_downtown_core"
            it["verdictReasonLabel"] = "大阪都心・地中/ネットワーク系統(要事前相談)"
            it["m2Confidence"] = "unknown_tier2"
            it["dataConfidence"] = "unknown_tier2"
            it["m2Status"] = "upper_pass"
            it["estForwardMarginMW"] = None
            it["n1MarginMW"] = None
            it["marginBand"] = "unknown"
            it["modules"]["m1"] = None
            it["modules"]["m2"] = None
            it["gridBottleneckIndex"] = None
            it["bottleneckIndex"] = None
            it["potentialIndex"] = None
            it["bottleneckModule"] = "UNKNOWN"
            it["bottleneckReason"] = it["verdictReasonLabel"]
            it["gridBottleneckModule"] = "UNKNOWN"
            it["gridBottleneckReason"] = it["verdictReasonLabel"]
            v2_summary["verdictCounts"]["PASS"] = max(0, v2_summary["verdictCounts"].get("PASS", 0) - 1)
            v2_summary["verdictCounts"]["UNKNOWN"] = v2_summary["verdictCounts"].get("UNKNOWN", 0) + 1
            v2_summary["passBreakdown"][old_tier] = max(0, v2_summary["passBreakdown"].get(old_tier, 0) - 1)
            v2_summary["unknownBreakdown"]["unk_downtown_core"] = v2_summary["unknownBreakdown"].get("unk_downtown_core", 0) + 1
            demoted += 1
    if demoted:
        print(f"[INFO] 自治体名確定後の大阪都心コア隔離: {demoted}件をPASS→UNKNOWNへ変更")


def main():
    parser = argparse.ArgumentParser(description="GridScout 6.6kV KEPCO v2.0 データ自動取得・厳格評価司令塔")
    parser.add_argument("--use-cache", action="store_true", help="raw_kepco/ キャッシュCSVを使用")
    parser.add_argument("--skip-trend", action="store_true", help="過去年度トレンド比較をスキップ")
    parser.add_argument("--skip-infra", action="store_true", help="M3/M4 PBFスキャンをスキップ")
    parser.add_argument("--skip-hazard", action="store_true", help="ハザードタイル判定をスキップ")
    parser.add_argument("--skip-urban", action="store_true", help="都市計画API(XKT001/002)をスキップ")
    parser.add_argument("--skip-muni", action="store_true", help="逆ジオコーダ＆関電増強マップ照合をスキップ")
    parser.add_argument("--preserve-cached-enrichment", action="store_true", help="skip時に既存JSONのM3/M4・ハザード・都市計画・増強マップを引き継ぐ")
    args = parser.parse_args()

    use_cache = args.use_cache or (os.environ.get("KEPCO_USE_RAW_CACHE", "0") == "1")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now(JST)
    print(f"[INFO] 関西電力送配電 自動取得開始 {MODEL_VERSION} (osmium={HAS_OSMIUM}, pyogrio={HAS_PYOGRIO}, cache={use_cache})")

    old_payload = json.loads(LATEST_JSON.read_text(encoding="utf-8")) if LATEST_JSON.exists() else {}
    old_items = old_payload.get("substations", []) if isinstance(old_payload, dict) else []
    old_by_id = {x.get("id"): x for x in old_items if x.get("id")}
    prev_muni_by_id = {x["id"]: x.get("municipality", "") for x in old_items if x.get("id") and x.get("municipality")}

    osm_coords, places, pbf_polys, pbf_stats = load_or_build_osm_coords()
    boundaries = load_or_build_pref_boundaries(pbf_polys)
    overrides, overlays, gsi_cache = load_substation_overrides(), load_manual_overlays(), load_gsi_approx_cache()

    ingested = ingest_all_kepco(use_cache=use_cache, include_trend=(not args.skip_trend))
    if not ingested["dist_rows"]:
        raise RuntimeError("関西電力送配電 6.6kV配電用変電所の抽出件数が0件でした。")

    items, stats, v2_summary = build_kepco_records(
        ingested, osm_coords, places, boundaries, overrides, gsi_cache, overlays,
        skip_infra=args.skip_infra, prev_muni_by_id=prev_muni_by_id,
    )
    save_gsi_approx_cache(gsi_cache)

    # 既存M3/M4の引継ぎ（ローカルテスト用 --preserve-cached-enrichment 指定時のみ）
    if args.skip_infra and args.preserve_cached_enrichment:
        for it in items:
            prev = old_by_id.get(it["id"])
            if prev and prev.get("infraEvaluated") and prev.get("infraMetrics"):
                inf_res = {
                    "m3": prev["modules"]["m3"], "m4": prev["modules"]["m4"],
                    "m3Detail": (prev.get("moduleDetails") or {}).get("m3"),
                    "m4Detail": (prev.get("moduleDetails") or {}).get("m4"),
                    "infraMetrics": prev["infraMetrics"],
                }
                apply_infra_bottleneck(it, inf_res)

    if not args.skip_muni:
        bess_map_stats = enrich_municipalities_and_bess_map(items)
    else:
        for it in items:
            prev = old_by_id.get(it["id"]) if args.preserve_cached_enrichment else None
            if prev and prev.get("kepcoBessZone"):
                it["kepcoBessZone"] = prev["kepcoBessZone"]
                if prev.get("municipality"):
                    it["municipality"] = prev["municipality"]
            else:
                it.setdefault("kepcoBessZone", {"status": "unknown", "label": "未照合", "shortLabel": "未照合", "municipality": ""})
        bess_map_stats = old_payload.get("kepcoBessMapStats", {"skipped": True}) if args.preserve_cached_enrichment else {"skipped": True}

    _post_muni_downtown_enforce(items, v2_summary)

    # 関電公式ウェルカムゾーンマップ(6.6kV)クロス照合（参考レイヤー・判定/スコア非関与）
    wz_doc = load_kepco_welcome_zones(use_cache=use_cache)
    wz_meta = enrich_welcome_zone_refs(items, wz_doc, max_km=5.0)

    # 座標未特定変電所のハザード・都計・増強マップは厳格に UNKNOWN（PASS扱いゼロ）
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

    if not args.skip_urban and HAS_URBAN_PLAN and enrich_urban_plan is not None:
        urban_summary = enrich_urban_plan(items)
    else:
        for it in items:
            prev = old_by_id.get(it["id"]) if args.preserve_cached_enrichment else None
            if prev and prev.get("urbanPlan") and it.get("coordAccuracy") in ("exact_osm", "manual_override"):
                it["urbanPlan"] = prev["urbanPlan"]
            else:
                it["urbanPlan"] = {
                    "status": "not_eligible" if it.get("coordAccuracy") not in ("exact_osm", "manual_override") else "skipped",
                    "category": None, "label": None, "shortLabel": None,
                    "color": None, "dcSuitability": "", "zoneName": "", "polygons": [], "fromCache": False,
                }
        urban_summary = old_payload.get("urbanPlanStats", {"eligible": 0, "completed": 0}) if args.preserve_cached_enrichment else {"eligible": 0, "completed": 0}

    if not args.skip_hazard and HAS_HAZARD_CHECK and enrich_hazard is not None:
        hazard_summary = enrich_hazard(items)
    else:
        for it in items:
            prev = old_by_id.get(it["id"]) if args.preserve_cached_enrichment else None
            if prev and prev.get("hazard") and it.get("coordAccuracy") in ("exact_osm", "manual_override"):
                it["hazard"] = prev["hazard"]
            else:
                it["hazard"] = {
                    "status": "not_eligible" if it.get("coordAccuracy") not in ("exact_osm", "manual_override") else "skipped",
                    "directHazard": False, "directFlood": False, "directFloodDepth": "",
                    "directLandslide": False, "directLandslideType": "", "directTsunami": False,
                    "directReasons": [], "around1kmFloodPct": None, "source": "gsi_disaportal_z15_z13",
                }
        hazard_summary = old_payload.get("hazardStats", {"eligible": 0, "completed": 0, "directHazardCount": 0}) if args.preserve_cached_enrichment else {"eligible": 0, "completed": 0, "directHazardCount": 0}

    diff = _apply_diff(items, old_items)

    payload = {
        "schemaVersion": SCHEMA_VERSION,
        "snapshotDate": now.strftime("%Y-%m-%d"),
        "updatedAt": now.strftime("%Y-%m-%d %H:%M JST"),
        "sourceUrl": KEPCO_DISCLOSURE_URL,
        "area": AREA_FULL_NAME,
        "modelVersion": MODEL_VERSION,
        "totalCount": len(items),
        "v2Summary": v2_summary,
        "pbfStats": pbf_stats,
        "actualFlowStats": stats,
        "actualFlowMeta": ingested["meta"],
        "kepcoBessMapStats": bess_map_stats,
        "welcomeZoneMeta": wz_meta,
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
            "変電所No", "府県", "市区町村", "変電所名", "電圧", "厳格判定(v2.0)", "判定詳細区分", "判定理由",
            "N-1非必須判定", "余力段階", "関電増強マップ", "関電ウェルカムゾーン6.6kV(5km圏)", "直下ハザード", "周囲1km浸水率%", "都市計画区分",
            "参考総合BN(PASSのみ)", "参考系統BN(PASSのみ)", "M1", "M2", "M3通信道路", "M4工業平地",
            "年間最大負荷MW", "p99.9負荷MW", "夜間19-23時最大MW", "実績ベース余力MW(先約未反映)", "N-1残MW",
            "発電相殺注意", "都心部地中注意", "バンク数", "運用MW", "N-1実効MW",
            "上位負荷率%", "上位残余MW", "上位残り枠数", "上位兄弟数", "トポロジー経路", "緯度", "経度", "座標確度",
        ])
        for x in items:
            hz = x.get("hazard") or {}
            up = x.get("urbanPlan") or {}
            bz = x.get("kepcoBessZone") or {}
            wzr = x.get("welcomeZoneRef") or {}
            wz_txt = f"{wzr['zoneName']}({wzr['distKm']}km/6.6kV:{wzr['leadText66kV']})" if wzr.get("matched") else ""
            hz_flag = "NG(直下ハザード)" if hz.get("directHazard") else ("安全" if hz.get("status") == "ok" else (hz.get("status") or ""))
            w.writerow([
                x["substationNo"], x["pref"], x["municipality"], x["name"], x["voltageClass"],
                x["verdict"], x["verdictTier"], x["verdictReasonLabel"],
                x["verdictNoN1"], x["marginBand"], bz.get("shortLabel", ""), wz_txt,
                hz_flag, hz.get("around1kmFloodPct") if hz.get("around1kmFloodPct") is not None else "",
                up.get("label") or "",
                x["bottleneckIndex"] if x["bottleneckIndex"] is not None else "",
                x["gridBottleneckIndex"] if x["gridBottleneckIndex"] is not None else "",
                x["modules"]["m1"] if x["modules"]["m1"] is not None else "",
                x["modules"]["m2"] if x["modules"]["m2"] is not None else "",
                x["modules"]["m3"] if x["modules"]["m3"] is not None else "",
                x["modules"]["m4"] if x["modules"]["m4"] is not None else "",
                x["actualPeakForwardMW"] if x["actualPeakForwardMW"] is not None else "",
                x["actualP999ForwardMW"] if x["actualP999ForwardMW"] is not None else "",
                x["actualNightMax19to23MW"] if x["actualNightMax19to23MW"] is not None else "",
                x["estForwardMarginMW"] if x["estForwardMarginMW"] is not None else "",
                x["n1MarginMW"] if x["n1MarginMW"] is not None else "",
                "YES" if x["genOffsetWarning"] else "",
                "YES" if x["isDowntownUnderground"] else "",
                x["bankCount"], x["opCapacity"], x["n1FirmCapMW"],
                x["upstreamMaxUtilPct"] if x["upstreamMaxUtilPct"] is not None else "",
                x["upstreamMinRemMW"] if x["upstreamMinRemMW"] is not None else "",
                x["upstreamRemainingSlots"] if x["upstreamRemainingSlots"] is not None else "",
                x["upperSiblingCount"], x["topologyPath"], x["lat"], x["lng"], x["coordAccuracy"],
            ])

    print("=" * 98)
    print(f"[SUMMARY v2.0] 全{len(items)}件 | 厳格判定: {v2_summary['verdictCounts']}")
    print(f"  PASS内訳:    {v2_summary['passBreakdown']}")
    print(f"  UNKNOWN内訳: {v2_summary['unknownBreakdown']}")
    print(f"  FAIL内訳:    {v2_summary['failBreakdown']}")
    print(f"  収支計算成立ノード: {len(v2_summary['flowBalanceNodes'])}件")
    print("=" * 98)
    print(f"[DONE] 合計 {len(items)} 変電所を保存しました -> {LATEST_JSON}")


if __name__ == "__main__":
    main()
