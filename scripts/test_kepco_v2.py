#!/usr/bin/env python3
"""
GridScout 6.6kV KEPCO v2.0 出荷判定 自動テストスイート（回帰・変形・実データ整合テスト）
AI Studio 10項目 ＋ Claude 15項目チェックリストを機械的に検証し、1つでも違反すれば非ゼロ終了する。
"""
import json
import math
import sys
from array import array
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import kepco_ingest as ki
import grid_scoring as gs

LATEST_JSON = Path("data/kepco_latest.json")

# 既知の誤判定8箇所（絶対にPASSに出てはならない）
KNOWN_8_MUST_NOT_PASS = {
    "中之島変電所", "萩之茶屋変電所", "船場変電所", "高津変電所",
    "堺浜変電所", "木川変電所", "寺方変電所", "藤井寺変電所",
}

# Claude #10: 必ずPASSになるべきゴールデン正解例（専用線MW実測＋厳格収支計算）
GOLDEN_MUST_PASS_NOS = {
    "滋AO",  # 竜王変電所（専用線MW 3B/57MW）
    "北BW",  # 藤田変電所（専用線MW 2B/38MW）
    "神DO",  # 岩岡変電所（専用線MW 2B/36MW）
    "北EX",  # 中本変電所（厳格収支計算PASS）
    "南R",   # 永和変電所（厳格収支計算PASS）
    "奈AQ",  # 千代変電所（厳格収支計算PASS）
}
V1_ZERO_SUB_NOS = {
    "北R", "北AE", "北AF", "北DG", "北DK", "北DP", "北DV", "北FY",
    "南Q", "南AF", "南AL", "南BS", "京BN", "神BN", "神CA",
}


def run_mutation_unit_tests():
    """Claude #4: 変形テスト（1列削除 / 符号反転 / 1時間欠測 / MVA×0.95禁止 / スパイク隔離）"""
    print("[TEST 1/3] 変形ユニットテスト（欠測・1列削除・符号反転・MVA・スパイク）...")
    n = 100
    months = array("B", [8] * n)
    hours = array("B", [i % 24 for i in range(n)])

    # 1) 2回線送電線から 2L 列を削除（1Lのみ）→ isComplete=False (UNKNOWN)
    vals_1l = {1: array("f", [12.0] * n)}
    cols_only_1l = [{
        "col_idx": 1, "line_no": "TEST1", "raw_no": "TEST1(親)", "st_hint": "親",
        "line_name": "テスト線", "volt": "77", "cir": "1L", "dir_str": "親変電所→子変電所",
        "is_mva": False, "src_station": "親変電所", "dst_station": "子変電所",
    }]
    ep_1l = ki._combine_endpoint_group("TEST1", "親", cols_only_1l, 2, months, hours, vals_1l, False)
    assert ep_1l["isComplete"] is False, f"1Lのみなのに isComplete=True になった: {ep_1l}"

    # 2) 1L + 2L 揃っている状態で、1時間だけ 2L を欠測(NaN)にする → その時刻の合算値が必ず NaN（0埋めされない）
    arr1 = array("f", [10.0] * n)
    arr2 = array("f", [10.0] * n)
    arr2[50] = ki.NAN
    cols_both = [
        {**cols_only_1l[0], "col_idx": 1, "cir": "1L"},
        {**cols_only_1l[0], "col_idx": 2, "cir": "2L"},
    ]
    ep_both = ki._combine_endpoint_group("TEST1", "親", cols_both, 2, months, hours, {1: arr1, 2: arr2}, False)
    assert ep_both["isComplete"] is True, "1時間欠測(1%<=5%)は有効であるべき"
    assert math.isnan(ep_both["_hourly"][50]), "片側欠測時刻がNaNではなく0埋めされた！"
    assert abs(ep_both["_hourly"][49] - 20.0) < 1e-4, f"合算値が20.0ではない: {ep_both['_hourly'][49]}"
    assert ep_both["missingHours"] == 1, f"missingHours != 1: {ep_both['missingHours']}"

    # 3) 欠測率が 10% (>5%) なら isComplete=False
    arr2_bad = array("f", [ki.NAN if i < 10 else 10.0 for i in range(n)])
    ep_bad_miss = ki._combine_endpoint_group("TEST1", "親", cols_both, 2, months, hours, {1: arr1, 2: arr2_bad}, False)
    assert ep_bad_miss["isComplete"] is False, "欠測10%なのに isComplete=True になった！"

    # 4) MVA(＊)列は ×0.95 されず abs(v) * 1.00 のまま合算される
    arr_mva1 = array("f", [-10.0] * n)
    arr_mva2 = array("f", [10.0] * n)
    cols_mva = [
        {**cols_only_1l[0], "col_idx": 1, "cir": "1L", "dir_str": "＊", "is_mva": True, "src_station": "", "dst_station": ""},
        {**cols_only_1l[0], "col_idx": 2, "cir": "2L", "dir_str": "＊", "is_mva": True, "src_station": "", "dst_station": ""},
    ]
    ep_mva = ki._combine_endpoint_group("TEST1", "親", cols_mva, 2, months, hours, {1: arr_mva1, 2: arr_mva2}, False)
    assert ep_mva["isComplete"] is True and ep_mva["isCurrentMva"] is True
    assert abs(ep_mva["peakForwardMW"] - 20.0) < 1e-4, f"MVA列が×0.95縮小されている！ expected=20.0 got={ep_mva['peakForwardMW']}"

    # 5) 符号反転テスト: 「子→親」と逆向きラベルで正値(+15MW)が入っている場合、子変電所への流入は -15MW（順潮流0MW）となり、
    #    19-22時中央値で勝手に反転してPASSにされたりしない（0MW予備線ガードで UNKNOWN になる）
    ep_rev = {
        "isCurrentMva": False, "isComplete": True,
        "src_station": "子変電所", "dst_station": "親変電所",
        "st_hint": "親", "colLabel": "TEST_REV",
        "_months": months, "_hours": hours, "_hourly": array("f", [15.0] * n),
    }
    lrec = {"line_no": "TEST_REV", "src_id": "P1", "dst_id": "C1", "op_cap": 50.0, "circuits": 2}
    rl = ki.resolve_line_for_node(lrec, "C1", "子", {"TEST_REV": [ep_rev]}, {"P1": "親", "C1": "子"})
    assert rl["status"] == "ok"
    agg_rev = ki.aggregate_signed_hourly(rl["_months"], rl["_hours"], rl["_hourly"])
    assert agg_rev["peakForwardMW"] == 0.0, f"符号を勝手に反転した！ peakForward={agg_rev['peakForwardMW']}"
    vi_rev = gs.evaluate_kepco_verdict(
        bank=2, op_cap=40.0, unit_bank_cap=20.0, n1_firm_cap=20.0,
        flow_eval={"kind": "dedicated_mw", "agg": agg_rev, "isCurrentMva": False, "dualEndDivergent": False, "endDiffP95MW": 0.0, "altSwitchHours": 0, "residualPadMW": 0.0},
        upstream={"congested": False, "supplyLineN1Failed": False, "hasHeadroom": True},
        fc_flow_signed=None, is_downtown_core=False, is_downtown_underground=False, manual_overlay=None,
    )
    assert vi_rev["verdict"] != "PASS", f"符号反転データが PASS になった: {vi_rev}"

    # 6) 瞬間スパイク隔離テスト（Claude #2）: 年間ほぼ10MWだが1時間だけ35MWのスパイク → FAIL ではなく UNKNOWN (unk_spike_check)
    n_yr = 1000
    ms_yr = array("B", [(i % 12) + 1 for i in range(n_yr)])
    hs_yr = array("B", [i % 24 for i in range(n_yr)])
    vals_sp = array("f", [10.0] * n_yr)
    vals_sp[500] = 35.0
    agg_sp = ki.aggregate_signed_hourly(ms_yr, hs_yr, vals_sp)
    assert agg_sp["spikeAnomaly"] is True, f"スパイク異常が検知されなかった: {agg_sp}"
    vi_sp = gs.evaluate_kepco_verdict(
        bank=2, op_cap=38.0, unit_bank_cap=19.0, n1_firm_cap=19.0,
        flow_eval={"kind": "dedicated_mw", "agg": agg_sp, "isCurrentMva": False, "dualEndDivergent": False, "endDiffP95MW": 0.0, "altSwitchHours": 0, "residualPadMW": 0.0},
        upstream={"congested": False, "supplyLineN1Failed": False, "hasHeadroom": True},
        fc_flow_signed=None, is_downtown_core=False, is_downtown_underground=False, manual_overlay=None,
    )
    assert vi_sp["verdict"] == "UNKNOWN" and vi_sp["verdictReasonCode"] == "unk_spike_check", f"スパイクが要確認UNKNOWNにならなかった: {vi_sp}"

    # 7) N-1 切替テスト（Claude #5）: 1バンク専用線（負荷8MW / 容量20MW）は N-1必須=FAIL、N-1非必須=PASS
    vals_1b = array("f", [8.0] * n_yr)
    agg_1b = ki.aggregate_signed_hourly(ms_yr, hs_yr, vals_1b)
    vi_1b = gs.evaluate_kepco_verdict(
        bank=1, op_cap=20.0, unit_bank_cap=20.0, n1_firm_cap=0.0,
        flow_eval={"kind": "dedicated_mw", "agg": agg_1b, "isCurrentMva": False, "dualEndDivergent": False, "endDiffP95MW": 0.0, "altSwitchHours": 0, "residualPadMW": 0.0},
        upstream={"congested": False, "supplyLineN1Failed": False, "hasHeadroom": True},
        fc_flow_signed=None, is_downtown_core=False, is_downtown_underground=False, manual_overlay=None,
    )
    assert vi_1b["verdict"] == "FAIL" and vi_1b["verdictNoN1"] == "PASS", f"N-1切替判定不正: {vi_1b}"
    print("  -> 全7変形ユニットテスト PASS ✓")


def run_production_json_assertions():
    """実データ data/kepco_latest.json に対する全10+出荷アサーション"""
    print("[TEST 2/3] 実データ出荷アサーション（既知8件・0MW・1L・N-1・UNKNOWN無数値・発電空非混入）...")
    assert LATEST_JSON.exists(), f"{LATEST_JSON} が存在しません"
    payload = json.loads(LATEST_JSON.read_text(encoding="utf-8"))
    subs = payload["substations"]
    assert len(subs) >= 1200, f"変電所件数が異常: {len(subs)}"

    by_name = {s["name"]: s for s in subs}
    by_no = {s["substationNo"]: s for s in subs}

    # 1) 既知の誤判定8箇所が1件もPASSに出ていないこと
    for nm in sorted(KNOWN_8_MUST_NOT_PASS):
        s = by_name.get(nm)
        assert s is not None, f"既知変電所が見つからない: {nm}"
        assert s["verdict"] != "PASS", f"致命的回帰: {nm} が PASS になっている！ ({s['verdictReasonLabel']})"
        print(f"    [OK] {s['substationNo']} {nm}: verdict={s['verdict']} ({s['verdictReasonCode']} / {s['verdictReasonLabel']})")

    # 自己監査で抽出したv1.0 0MW/極小予備線27件（大阪都心・常時開点など）
    V1_ZERO_SUB_NOS_CHECK = V1_ZERO_SUB_NOS
    # 2b) ゴールデン正解例（必ずPASSであること・Claude #10）
    for sno in sorted(GOLDEN_MUST_PASS_NOS):
        s = by_no.get(sno)
        assert s is not None, f"ゴールデン変電所が見つからない: {sno}"
        assert s["verdict"] == "PASS", f"ゴールデン正解例がPASSから消滅！ {sno} {s['name']}: {s['verdict']} ({s['verdictReasonLabel']})"

    # 2c) FAIL根拠チェック: 上限値(shared_inflow_sum/parent_tr_upper)を根拠に個別変電所容量FAILにしていないこと（Claude #1）
    for s in [x for x in subs if x["verdict"] == "FAIL"]:
        if s["verdictReasonCode"] in ("fail_sub_capacity_exceed", "fail_sub_n1_insufficient", "fail_sub_n1_tight", "fail_sub_high_util"):
            assert s["flowEvalKind"] in ("dedicated_mw", "flow_balance"), f"上限値から個別変電所FAILを生成した: {s['name']} kind={s['flowEvalKind']}"
    for sno in sorted(V1_ZERO_SUB_NOS):
        s = by_no.get(sno)
        if s:
            assert s["verdict"] != "PASS", f"0MW/予備線変電所 {sno}({s['name']}) が PASS に混入！"

    # 3) 全PASS変電所の物理不変条件チェック
    pass_subs = [s for s in subs if s["verdict"] == "PASS"]
    unk_subs = [s for s in subs if s["verdict"] == "UNKNOWN"]
    fail_subs = [s for s in subs if s["verdict"] == "FAIL"]

    # 2d) Claude v2.0.2 #2: 既にN-1運用容量を超えている77kV 2回線送電線(115本)配下に PASS も Tier2 も出ないこと
    for s in pass_subs + [x for x in unk_subs if x.get("verdictTier") == "unknown_tier2_upstream_ok"]:
        assert not s.get("upstreamAnyLineOverOpCap"), f"77kV超過線配下にPASS/Tier2が混入: {s['substationNo']} {s['name']} ({s['verdict']})"
        for h in (s.get("upstreamHops") or []):
            if h.get("type") == "line":
                assert not h.get("lineOverOpCap"), f"超過送電線ホップ配下にPASS/Tier2混入: {s['name']} -> {h['name']}"

    assert len(pass_subs) >= 20, f"本物のPASSが過度に消滅している可能性あり: PASS={len(pass_subs)}件"

    for s in pass_subs:
        # 1バンク禁止
        assert s["bankCount"] >= 2, f"PASSに1バンク混入: {s['substationNo']} {s['name']}"
        # 1L単独（未合算）禁止
        mcol = s.get("matchedFlowCol") or ""
        assert "(77kV 1L)" not in mcol and "(77kV 2L)" not in mcol, f"PASSに単一回線(1L/2L)混入: {s['name']} {mcol}"
        # 0MW / 低負荷率禁止
        pk = s.get("actualPeakForwardMW")
        assert pk is not None and pk >= 1.0, f"PASSに<1MW予備線混入: {s['name']} pk={pk}"
        assert pk >= s["opCapacity"] * 0.10, f"PASSに<10%負荷率混入: {s['name']} pk={pk}/{s['opCapacity']}"
        # N-1完全保証（×1.05なし）
        expected_n1 = round(s["opCapacity"] * ((s["bankCount"] - 1) / s["bankCount"]), 1)
        assert abs(s["n1FirmCapMW"] - expected_n1) <= 0.11, f"n1FirmCapMWに×1.05残存疑い: {s['name']} got={s['n1FirmCapMW']} exp={expected_n1}"
        assert s["n1MarginMW"] is not None and s["n1MarginMW"] >= 2.0, f"PASSなのにN-1余力不足: {s['name']} n1M={s['n1MarginMW']}"
        # 77kV送電線N-1・上流逼迫なし
        assert not s["upstreamCongested"], f"PASSなのに上流逼迫: {s['name']}"
        assert s["upstreamSupplyLineN1Ok"] is not False, f"PASSなのに77kV送電線N-1超過: {s['name']}"
        # 大阪都心コア禁止
        assert not s["isDowntownCore"], f"PASSに大阪都心コア混入: {s['name']}"
        # MVA列は pass_dedicated_mw / pass_flow_balance に混入禁止
        if s["isCurrentMva"]:
            assert s["verdictTier"] in ("pass_mva_upper_bound", "pass_upper_bounded"), f"MVA列が専用線MWに混入: {s['name']}"
        # 欠測率 <= 1.0% かつ 夏冬高負荷期欠測 <= 24h（Claude #3）
        assert (s.get("missingRatio") or 0.0) <= 0.01, f"PASSに欠測>1%混入: {s['name']} mr={s.get('missingRatio')}"
        assert (s.get("peakSeasonMissingHours") or 0) <= 24, f"PASSに夏冬欠測>24h混入: {s['name']}"
        # 瞬間スパイクでp100を捨ててPASSにしていないこと（Claude #4）
        assert not s.get("spikeSuspected"), f"スパイク疑いがPASSに混入: {s['name']}"
        # 発電空ボーナス=0（FCFS＆発電空非混入）
        md1 = (s.get("moduleDetails") or {}).get("m1") or {}
        md2 = (s.get("moduleDetails") or {}).get("m2") or {}
        assert (md1.get("sibPenalty") or 0) == 0, f"兄弟減点が残存: {s['name']}"
        assert (md2.get("reverseBonus") or 0) == 0, f"発電側ボーナスが残存: {s['name']}"

    # 4) 全UNKNOWN変電所で偽空きMW・偽スコアが完全ゼロであること
    for s in unk_subs:
        assert s["estForwardMarginMW"] is None, f"UNKNOWNに偽空きMWが残存: {s['name']} est={s['estForwardMarginMW']}"
        assert s["bottleneckIndex"] is None, f"UNKNOWNに偽スコアが残存: {s['name']} bn={s['bottleneckIndex']}"
        assert s["gridBottleneckIndex"] is None, f"UNKNOWNに偽系統スコアが残存: {s['name']} gbn={s['gridBottleneckIndex']}"

    # 5) 座標未特定変電所のハザード・都計がPASS(安全)になっていないこと
    for s in subs:
        if s["coordAccuracy"] == "unlocated":
            assert (s.get("hazard") or {}).get("status") != "ok", f"座標未特定でハザードok: {s['name']}"
            assert (s.get("urbanPlan") or {}).get("category") is None, f"座標未特定で都計あり: {s['name']}"

    # 5b) Phase 2 座標確定カバレッジ＆ウェルカムゾーン6.6kVクロス照合スキーマ検証
    pass_exact_cnt = sum(1 for s in pass_subs if s.get("coordAccuracy") in ("exact_osm", "manual_override"))
    pass_unloc_cnt = sum(1 for s in pass_subs if s.get("coordAccuracy") == "unlocated")
    assert pass_exact_cnt >= 38, f"PASSの施設確定座標が38件未満: {pass_exact_cnt}/{len(pass_subs)}"
    assert pass_unloc_cnt == 0, f"PASSに座標未特定(unlocated)が残存: {pass_unloc_cnt}件"
    wzm = payload.get("welcomeZoneMeta") or {}
    assert wzm.get("zoneCount", 0) >= 1, f"関電ウェルカムゾーン(6.6kV)データが未読込: {wzm}"
    print(f"  -> Phase 2 座標確定={pass_exact_cnt}/{len(pass_subs)}件 (未特定=0) / 関電WZ={wzm.get('zoneCount')}拠点(5km一致:{wzm.get('matchedTotal')}件) ✓")

    print(f"  -> 全出荷アサーション PASS ✓ (PASS={len(pass_subs)} / UNKNOWN={len(unk_subs)} / FAIL={len(fail_subs)})")

    # 6) ゴールデン正解例＆詳細内訳サマリー出力
    print("\n[TEST 3/3] v2.0 集計サマリー＆ゴールデンPASS上位10件・収支計算ノード確認:")
    v2s = payload.get("v2Summary") or {}
    print(f"  モデル版: {payload.get('modelVersion')}")
    print(f"  総合3区分: {v2s.get('verdictCounts')}")
    print(f"  PASS内訳:    {v2s.get('passBreakdown')}")
    print(f"  UNKNOWN内訳: {v2s.get('unknownBreakdown')}")
    print(f"  FAIL内訳:    {v2s.get('failBreakdown')}")
    print(f"  N-1非必須モード時 3区分: {dict(Counter(s['verdictNoN1'] for s in subs))}")
    print(f"  UNKNOWN Tier内訳: {dict(Counter(s['verdictTier'] for s in unk_subs))}")
    fb_nodes = v2s.get("flowBalanceNodes") or []
    print(f"  収支計算成立ノード ({len(fb_nodes)}件):")
    for fn in fb_nodes:
        print(f"    {fn['subNo']} {fn['name']} [{fn['verdict']}]: op={fn['opCapMW']}MW peakNet={fn['peakNetMW']}MW inMax={fn['inMaxMW']} outMax={fn['outMaxMW']} minNet={fn['minNetMW']} pad=+{fn['residualPadMW']}MW")

    golden = sorted(
        [s for s in pass_subs if s["verdictTier"] == "pass_dedicated_mw" and s["coordAccuracy"] in ("exact_osm", "manual_override")],
        key=lambda x: -(x["gridBottleneckIndex"] or 0),
    )[:10]
    print(f"  ゴールデンPASS（確定座標・専用線MW実測 上位{len(golden)}件）:")
    for s in golden:
        print(
            f"    {s['substationNo']} {s['name']} ({s['pref']} {s['municipality']}) {s['bankCount']}B/{s['opCapacity']}MW "
            f"max={s['actualPeakForwardMW']}MW(p99.9={s['actualP999ForwardMW']}) 余力={s['estForwardMarginMW']}MW N-1残={s['n1MarginMW']}MW "
            f"band={s['marginBand']} 系統BN={s['gridBottleneckIndex']} M3/M4={s['modules']['m3']}/{s['modules']['m4']} "
            f"発電相殺={s['genOffsetWarning']} 上位残枠={s['upstreamRemainingSlots']}"
        )


def run_zero_leak_and_provenance_tests():
    print("\n[TEST 4/4] 公開サイト ゼロリーク検査 ＆ 手動座標根拠メタデータ検査...")
    root = Path(__file__).resolve().parent.parent
    forbidden_ui = [
        "東京電力", "東電PG", "東電版", "中部電力", "中電", "名古屋駅", "東京駅", "🗼東京",
        "TEPCO", "CHUBU", "Owner専用", "地権者", "交渉メモ", "TSE", "AIzaSy",
    ]
    for fn in ("index.html", "app.js"):
        p = root / fn
        assert p.exists(), f"公開ファイル欠損: {p}"
        txt = p.read_text(encoding="utf-8")
        for w in forbidden_ui:
            assert w not in txt, f"ゼロリーク違反 ({fn} に '{w}' が混入)"
    # 一次スクリーニング注記の存在確認
    idx_txt = (root / "index.html").read_text(encoding="utf-8")
    assert "一次スクリーニング" in idx_txt and "事前相談" in idx_txt, "一次スクリーニング注記がindex.htmlに欠落"
    # 手動座標補正辞書の全件根拠・確認日・確認元メタデータ確認
    ov_path = root / "data" / "substation_coord_overrides.json"
    ov = json.loads(ov_path.read_text(encoding="utf-8"))
    ov_entries = {k: v for k, v in ov.items() if not str(k).startswith(("_", "#"))}
    assert len(ov_entries) >= 23, f"手動座標補正件数不足: {len(ov_entries)}"
    for k, v in ov_entries.items():
        assert isinstance(v, dict), f"座標根拠がdict形式でない: {k}"
        for req_k in ("lat", "lng", "sourceType", "revGeoCheck", "verifiedBy", "verifiedAt", "note"):
            assert v.get(req_k), f"手動座標 {k} に必須根拠フィールド {req_k} が欠落"
        assert isinstance(v.get("humanVerified"), bool), f"手動座標 {k} に humanVerified(bool) が欠落"
    print(f"  -> 公開ファイル ゼロリーク確認 PASS ✓ (index.html, app.js: 他エリア/機密語句 0件)")
    print(f"  -> 手動座標根拠メタデータ確認 PASS ✓ ({len(ov_entries)}件すべて sourceType/revGeoCheck/verifiedAt/humanVerified 完備)")


if __name__ == "__main__":
    run_mutation_unit_tests()
    run_production_json_assertions()
    run_zero_leak_and_provenance_tests()
    print("\n=== ALL KEPCO v2.0 TESTS PASSED ===")
