#!/usr/bin/env python3
"""
関西電力送配電（KEPCO）公式データ自動取得・有向トポロジーグラフ復元・厳格8,760h潮流実績解析エンジン (v2.0)
【v2.0 厳格監査仕様】
1. 欠測（空欄/"-"）は0埋めせず NaN を維持し、1L+2L合算・複数流入合算・収支計算のすべてで片側欠測時刻を無効化。
   年間欠測率 > 5% または回線不完全（2回線なのに1Lのみ等）は circuit_incomplete として UNKNOWN へ隔離。
2. 列単位の「19〜22時中央値による符号自動反転」を完全廃止。CSVの公式「潮流正方向（A→B）」のみで物理方向を決定。
   潮流正方向が「＊」（電流値ベースMVA）の列は ×0.95 縮小を完全廃止し abs(v) * 1.00（安全な上界）のまま保持。
3. 同一送電線に両端計測列（送電端/受電端）がある場合は二重計上を厳禁し、同時刻差分 p95(|A-B|) を検証。
   乖離 > 2.0MW の送電線は途中分岐/発電/特高負荷ありとみなし dedicated_line を禁止、保守上界 max(A,B) のみ使用。
4. 0MW予備線・極小負荷（木川型）・切替入れ替わり線を多層検知（max<1MW / 負荷率<10% / 非ゼロ率<80% / 入れ替わり）。
5. 収支計算（入−出）は「全線MW公式矢印列（＊禁止）」「通過潮流<=運用容量×2.0」「異常負値(<-1MW)なし」「構内上位Tr整合」
   の全4条件＋残差マージン上乗せで厳格判定。
6. 77kV送電線「運用容量値」は現物CSV検証済のとおり2回線以上で既にN-1（1回線定格）のため二重割り（N-2）を行わない。
"""
from array import array
import csv
import io
import math
import os
import re
import sys
import time
import unicodedata
import urllib.parse
from collections import defaultdict, deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import requests
from bs4 import BeautifulSoup

from area_config import (
    KEPCO_CAPACITY_URLS,
    KEPCO_DISCLOSURE_URL,
    MANUAL_OVERLAYS_CSV,
    OUT_DIR,
    RAW_DIR,
    USER_AGENT_PREFIX,
)

try:
    from curl_cffi import requests as cffi_requests
    HAS_CFFI = True
except Exception:
    HAS_CFFI = False

BROWSER_HEADERS = {
    "User-Agent": f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 {USER_AGENT_PREFIX}",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ja,en-US;q=0.9,en;q=0.8",
    "Referer": "https://www.kansai-td.co.jp/",
    "Connection": "keep-alive",
}

DATE_TIME_RE = re.compile(r"^\s*(20\d{2})[/\-年](\d{1,2})[/\-月](\d{1,2})日?(?:\s+(\d{1,2})[:：時])?")
ARROW_RE = re.compile(r"\s*(?:→|->|⇒|－＞)\s*")
PAREN_STATION_RE = re.compile(r"^([^\s(（]+?)\s*[\(（]([^\)）]+)[\)）]")
CIRCUIT_NUM_RE = re.compile(r"^(\d+)L$", re.I)
CIRCUIT_SUM_RE = re.compile(r"^(\d+)回線合計$")
STATION_SUFFIX_RE = re.compile(r"(?:配電用変電所|変電所|開閉所|発電所|変電|変|開|\(.*?\)|（.*?）)$")

NAN = float("nan")
MAX_MISSING_RATIO = 0.05
MIN_VALID_HOURS = 24
DUAL_END_DIVERGE_MW = 2.0
DC_LOAD_MVA = 2.1


def nfkc(s) -> str:
    return unicodedata.normalize("NFKC", str(s or ""))


def decode_bytes(b: bytes) -> str:
    for enc in ("cp932", "shift_jis", "utf-8-sig", "utf-8"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    return b.decode("utf-8", errors="ignore")


def get_cell(row: list, idx: int) -> str:
    return row[idx].strip() if 0 <= idx < len(row) else ""


def parse_num(val, default: float = 0.0) -> float:
    if val is None:
        return default
    s = nfkc(val).strip()
    if not s or s in ("-", "－", "ー", "―", "※", "*"):
        return default
    s = re.sub(r"[,，\s MWmwMVAkV台バンク回線]", "", s)
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    return float(m.group(0)) if m else default


def normalize_kepco_id(s: str) -> str:
    t = re.sub(r"[\s　]+", "", nfkc(s)).strip()
    if t in ("", "-", "－", "ー", "―"):
        return ""
    return t


def clean_station_label(s: str) -> str:
    t = re.sub(r"[\s　]+", "", nfkc(s)).strip()
    for _ in range(3):
        nt = STATION_SUFFIX_RE.sub("", t).strip()
        if nt == t:
            break
        t = nt
    return t


def station_label_matches(label: str, sub_no: str, sub_name: str) -> bool:
    if not label:
        return False
    cl = clean_station_label(label)
    if not cl:
        return False
    if sub_no and normalize_kepco_id(label) == normalize_kepco_id(sub_no):
        return True
    cn = clean_station_label(sub_name)
    if not cn:
        return False
    return cl == cn


def extract_branch_prefix(sub_no: str) -> str:
    t = normalize_kepco_id(sub_no)
    m = re.match(r"^([^\x00-\x7F]+)", t)
    return m.group(1) if m else ""


def smart_get(url: str, timeout: int = 90):
    if HAS_CFFI:
        for imp in ("chrome124", "chrome120", "chrome"):
            try:
                r = cffi_requests.get(url, headers=BROWSER_HEADERS, impersonate=imp, timeout=timeout)
                if r.status_code == 200:
                    return r
            except Exception:
                pass
    s = requests.Session()
    s.headers.update(BROWSER_HEADERS)
    r = s.get(url, timeout=timeout)
    r.raise_for_status()
    return r


def fetch_or_read_csv_bytes(url: str, cache_name: str, use_cache: bool = False, timeout: int = 90) -> bytes:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    cp = RAW_DIR / cache_name
    if use_cache and cp.exists() and cp.stat().st_size > 100:
        return cp.read_bytes()
    data = smart_get(url, timeout=timeout).content
    if use_cache:
        try:
            cp.write_bytes(data)
        except Exception:
            pass
    return data


def discover_kepco_links(skip_network: bool = False) -> dict:
    links = {
        "capacity": dict(KEPCO_CAPACITY_URLS),
        "actual_local_line": [],
        "actual_local_tr": [],
        "actual_kikan_line": [],
        "actual_kikan_tr": [],
    }
    if not skip_network:
        try:
            html = decode_bytes(smart_get(KEPCO_DISCLOSURE_URL, timeout=45).content)
            soup = BeautifulSoup(html, "html.parser")
            seen = set()
            for a in soup.find_all("a", href=True):
                full_url = urllib.parse.urljoin(KEPCO_DISCLOSURE_URL, a["href"].strip())
                low = full_url.lower()
                if full_url in seen or not low.endswith(".csv"):
                    continue
                seen.add(full_url)
                fn = Path(urllib.parse.urlparse(full_url).path).name.lower()
                ym = re.search(r"(20\d{2})", fn)
                yr = int(ym.group(1)) if ym else 0
                rec = {"url": full_url, "filename": Path(urllib.parse.urlparse(full_url).path).name, "year": yr}
                if "154kv_less_trans.csv" in fn:
                    links["capacity"]["less_trans"] = full_url
                elif "154kv_less_line.csv" in fn:
                    links["capacity"]["less_line"] = full_url
                elif "154kv_more_trans.csv" in fn:
                    links["capacity"]["more_trans"] = full_url
                elif "154kv_more_line.csv" in fn:
                    links["capacity"]["more_line"] = full_url
                elif "154kv_more_fence.csv" in fn:
                    links["capacity"]["more_fence"] = full_url
                elif "jisseki_local_line" in fn:
                    links["actual_local_line"].append(rec)
                elif "jisseki_kikan_line" in fn:
                    links["actual_kikan_line"].append(rec)
                elif "chouryu_tr" in fn and "154more" in fn:
                    links["actual_kikan_tr"].append(rec)
                elif "chouryu_tr" in fn:
                    links["actual_local_tr"].append(rec)

            for k in ("actual_local_line", "actual_local_tr", "actual_kikan_line", "actual_kikan_tr"):
                links[k].sort(key=lambda x: -x["year"])
        except Exception as e:
            print(f"  [WARN] 関電リンク自動検出失敗（既定URL使用）: {e}")

    if not links["actual_local_line"]:
        links["actual_local_line"] = [
            {"url": "https://www.kansai-td.co.jp/consignment/disclosure/csv/jisseki_local_line_2025_06.csv", "filename": "jisseki_local_line_2025_06.csv", "year": 2025},
            {"url": "https://www.kansai-td.co.jp/consignment/disclosure/csv/jisseki_local_line_2022_06.csv", "filename": "jisseki_local_line_2022_06.csv", "year": 2022},
        ]
    if not links["actual_local_tr"]:
        links["actual_local_tr"] = [{"url": "https://www.kansai-td.co.jp/consignment/disclosure/csv/01_chouryu_Tr_2025.csv", "filename": "01_chouryu_Tr_2025.csv", "year": 2025}]
    if not links["actual_kikan_line"]:
        links["actual_kikan_line"] = [{"url": "https://www.kansai-td.co.jp/consignment/disclosure/csv/jisseki_kikan_line_2025_06.csv", "filename": "jisseki_kikan_line_2025_06.csv", "year": 2025}]
    if not links["actual_kikan_tr"]:
        links["actual_kikan_tr"] = [{"url": "https://www.kansai-td.co.jp/consignment/disclosure/csv/01_chouryu_Tr_2025_154more.csv", "filename": "01_chouryu_Tr_2025_154more.csv", "year": 2025}]
    return links


def aggregate_signed_hourly(months, hours, signed_vals, scale: float = 1.0, phys_limit_mw=None):
    """
    符号確定済み（またはMVA上界）8,760h配列を集計（NaNは欠測として厳密カウントし0埋めしない）。
    年間最大(p100)・p99.9・p99・夜間(19-23時)最大・最小値・非ゼロ率をすべて算出。
    """
    fwd, rev, ev, night_19_23, summer, winter = [], [], [], [], [], []
    m_fwd, m_rev, m_sum, m_cnt = [0.0] * 12, [0.0] * 12, [0.0] * 12, [0] * 12
    sum_day_max = win_night_max = sh_rev_max = out_max = 0.0
    sh_rev_hrs = out_cnt = nan_cnt = nonzero_cnt = peak_season_nan_cnt = 0
    min_signed = None
    clean = array("f")
    total_cnt = len(signed_vals)

    for i in range(total_cnt):
        raw_v = signed_vals[i]
        if math.isnan(raw_v):
            nan_cnt += 1
            if months[i] in (7, 8, 9, 12, 1, 2):
                peak_season_nan_cnt += 1
            continue
        m, h, v = months[i], hours[i], float(raw_v) * scale
        av = abs(v)
        if phys_limit_mw is not None and av > phys_limit_mw:
            out_cnt += 1
            out_max = max(out_max, av)
            continue
        clean.append(v)
        if min_signed is None or v < min_signed:
            min_signed = v
        if av >= 0.5:
            nonzero_cnt += 1
        mi = min(11, max(0, m - 1))
        m_sum[mi] += v
        m_cnt[mi] += 1
        if m in (7, 8, 9):
            summer.append(max(0.0, v))
        elif m in (12, 1, 2):
            winter.append(max(0.0, v))
        if v >= 0.0:
            fwd.append(v)
            if v > m_fwd[mi]:
                m_fwd[mi] = v
            if h >= 18 or h <= 5:
                ev.append(v)
            if 19 <= h <= 23:
                night_19_23.append(v)
            if m in (7, 8, 9) and 10 <= h <= 16 and v > sum_day_max:
                sum_day_max = v
            if m in (12, 1, 2) and 17 <= h <= 22 and v > win_night_max:
                win_night_max = v
        else:
            rv = -v
            rev.append(rv)
            if rv > m_rev[mi]:
                m_rev[mi] = rv
            if m in (3, 4, 5, 9, 10, 11) and 9 <= h <= 15:
                sh_rev_hrs += 1
                sh_rev_max = max(sh_rev_max, rv)

    valid_cnt = len(clean)
    if valid_cnt < MIN_VALID_HOURS:
        return None

    fs = sorted(fwd) if fwd else [0.0]
    nf = len(fs)
    p100 = fs[-1]
    p999_idx = max(0, nf - max(2, int(math.ceil(nf * 0.001)))) if nf >= 200 else (nf - 1)
    p999 = fs[p999_idx]
    p99 = fs[min(nf - 1, int((nf - 1) * 0.99))] if nf > 50 else p100
    p95 = fs[min(nf - 1, int((nf - 1) * 0.95))] if nf > 20 else p100
    es = sorted(ev) if ev else fs
    ne = len(es)
    ev_p99 = es[min(ne - 1, int(ne * 0.99))] if ne > 30 else es[-1]
    night_max_19_23 = max(night_19_23) if night_19_23 else (es[-1] if es else 0.0)
    peak_rev = max(rev) if rev else 0.0
    sh_pks = [m_fwd[i] for i in (3, 4, 9, 10) if m_fwd[i] > 0.1]
    stress = round(min(1.60, max(1.00, p99 / (sum(sh_pks) / len(sh_pks)))), 2) if (len(sh_pks) >= 2 and p99 > 0) else 1.15
    prof = (
        "day_summer"
        if (sum_day_max > win_night_max * 1.12 and sum_day_max > 0)
        else ("night_winter" if (win_night_max > sum_day_max * 1.12 and win_night_max > 0) else "balanced")
    )
    missing_ratio = round(nan_cnt / max(1, total_cnt), 4)
    nonzero_ratio = round(nonzero_cnt / max(1, valid_cnt), 4)
    # 瞬間スパイク/系統切替疑い（p100がp99.9を大きく上回る場合）
    spike_anomaly = (p100 > max(p999 * 1.35, p999 + 3.0)) and (p100 - p999 >= 3.0)

    return {
        "hours": valid_cnt,
        "totalRawHours": total_cnt,
        "missingHours": nan_cnt,
        "missingRatio": missing_ratio,
        "peakSeasonMissingHours": peak_season_nan_cnt,
        "nonzeroRatio": nonzero_ratio,
        "zeroStuckRatio": round(1.0 - nonzero_ratio, 4),
        "outlierCount": out_cnt,
        "outlierMaxAbsMW": round(out_max, 2),
        "peakForwardMW": round(p100, 2),
        "p999ForwardMW": round(p999, 2),
        "p99ForwardMW": round(p99, 2),
        "p95ForwardMW": round(p95, 2),
        "p50ForwardMW": round(fs[nf // 2], 2),
        "minSignedMW": round(min_signed, 2) if min_signed is not None else 0.0,
        "eveningPeakMW": round(es[-1], 2),
        "eveningP99MW": round(ev_p99, 2),
        "nightMax19to23MW": round(night_max_19_23, 2),
        "peakReverseMW": round(peak_rev, 2),
        "spikeAnomaly": spike_anomaly,
        "seasonalStress": stress,
        "peakProfile": prof,
        "reverseHeavy": peak_rev >= max(1.0, p99 * 0.65),
        "monthlyForwardMax": [round(x, 2) for x in m_fwd],
        "monthlyReverseMax": [round(x, 2) for x in m_rev],
        "monthlyAvgMW": [round(m_sum[i] / m_cnt[i], 2) if m_cnt[i] else 0.0 for i in range(12)],
        "seasonalSummary": {
            "summerPeakMW": round(max(summer), 2) if summer else 0.0,
            "summerAvgMW": round(sum(summer) / len(summer), 2) if summer else 0.0,
            "winterPeakMW": round(max(winter), 2) if winter else 0.0,
            "winterAvgMW": round(sum(winter) / len(winter), 2) if winter else 0.0,
            "shoulderDayMaxReverseMW": round(sh_rev_max, 2),
            "shoulderDayReverseHours": sh_rev_hrs,
        },
        "cleanHourly": clean,
    }


def _find_header_row(rows: list, required_words: tuple) -> int:
    for i, r in enumerate(rows[:20]):
        joined = "".join(nfkc(c) for c in r)
        if all(w in joined for w in required_words):
            return i
    return -1


def parse_kepco_trans_csv(raw_bytes: bytes, is_trunk: bool) -> tuple:
    """154kv_less_trans.csv / 154kv_more_trans.csv をパース"""
    text = decode_bytes(raw_bytes)
    rows = list(csv.reader(io.StringIO(text)))
    update_note = nfkc(rows[0][0]).strip() if (rows and rows[0]) else ""
    hidx = _find_header_row(rows, ("変電所No", "変電所名"))
    if hidx < 0:
        return [], [], update_note

    headers = [re.sub(r"\s+", "", nfkc(c)) for c in rows[hidx]]
    def fcol(pats, ex=()):
        for p in pats:
            for ci, h in enumerate(headers):
                if re.search(p, h) and not any(re.search(e, h) for e in ex):
                    return ci
        return -1

    c_no = fcol([r"変電所No"])
    c_name = fcol([r"変電所名"])
    c_v1 = fcol([r"一次電圧"])
    c_v2 = fcol([r"二次電圧"])
    c_bank = fcol([r"台数"])
    c_rated = fcol([r"設備容量"])
    c_op = fcol([r"運用容量値", r"運用容量"], ex=(r"制約要因",))
    c_factor = fcol([r"制約要因"])
    c_fc = fcol([r"予想潮流"])
    c_av_s = fcol([r"当該設備空容量"])
    c_av_u = fcol([r"上位系等考慮空容量"])
    c_n1_ok = fcol([r"N-1電制適用可否"])
    c_n1_mw = fcol([r"N-1電制適用可能量"])
    c_curt = fcol([r"平常時出力制御の可能性"])
    c_curt_s = fcol([r"当該設備平常時出力制御"])
    c_curt_u = fcol([r"上位系設備平常時出力制御"])
    c_note = fcol([r"備考"])

    dist_rows, upper_rows = [], []
    for row_i, row in enumerate(rows[hidx + 1:]):
        sub_no = normalize_kepco_id(get_cell(row, c_no))
        raw_name = nfkc(get_cell(row, c_name)).strip()
        if not sub_no or not raw_name or raw_name == "変電所名":
            continue
        v1_s = nfkc(get_cell(row, c_v1)).strip()
        v2_s = nfkc(get_cell(row, c_v2)).strip()
        bank = max(1, int(parse_num(get_cell(row, c_bank), 2)))
        rated = parse_num(get_cell(row, c_rated), 0.0)
        op_cap = parse_num(get_cell(row, c_op), 0.0) or rated
        if rated > 0 and op_cap > rated * 1.5:
            op_cap = rated
        fc_raw = get_cell(row, c_fc)
        fc_val = parse_num(fc_raw, -9999.0) if nfkc(fc_raw) not in ("", "-", "－", "ー", "―") else -9999.0
        av_s_raw = get_cell(row, c_av_s)
        av_s = parse_num(av_s_raw, -1.0) if nfkc(av_s_raw) not in ("", "-", "－", "ー", "―") else -1.0
        av_u_raw = get_cell(row, c_av_u)
        av_u = parse_num(av_u_raw, av_s) if nfkc(av_u_raw) not in ("", "-", "－", "ー", "―") else av_s

        rec = {
            "row_i": row_i,
            "sub_no": sub_no,
            "raw_name": raw_name,
            "branch_prefix": extract_branch_prefix(sub_no),
            "v1_kv": v1_s,
            "v2_kv": v2_s,
            "volt": f"{v1_s}/{v2_s}kV",
            "bank": bank,
            "rated": rated,
            "op_cap": op_cap or 20.0,
            "constraint_factor": nfkc(get_cell(row, c_factor)),
            "fc_flow": abs(fc_val) if fc_val != -9999.0 else None,
            "fc_flow_signed": fc_val if fc_val != -9999.0 else None,
            "avail_self": max(0.0, av_s) if av_s >= 0 else 0.0,
            "avail_up": max(0.0, av_u) if av_u >= 0 else 0.0,
            "avail_self_known": av_s >= 0,
            "avail_up_known": nfkc(av_u_raw) not in ("", "-", "－", "ー", "―"),
            "n1_curtail_ok": nfkc(get_cell(row, c_n1_ok)),
            "n1_curtail_mw": parse_num(get_cell(row, c_n1_mw), 0.0),
            "curtail": nfkc(get_cell(row, c_curt)),
            "curtail_self": nfkc(get_cell(row, c_curt_s)),
            "curtail_upper": nfkc(get_cell(row, c_curt_u)),
            "note": nfkc(get_cell(row, c_note)),
            "is_trunk": is_trunk,
        }
        if not is_trunk and v2_s in ("6.6", "6.6kV"):
            dist_rows.append(rec)
        else:
            upper_rows.append(rec)
    return dist_rows, upper_rows, update_note


def parse_kepco_line_csv(raw_bytes: bytes, is_trunk: bool) -> list:
    """154kv_less_line.csv / 154kv_more_line.csv をパース"""
    text = decode_bytes(raw_bytes)
    rows = list(csv.reader(io.StringIO(text)))
    hidx = _find_header_row(rows, ("送電線No", "送電線名"))
    if hidx < 0:
        return []
    headers = [re.sub(r"\s+", "", nfkc(c)) for c in rows[hidx]]
    def fcol(pats, ex=()):
        for p in pats:
            for ci, h in enumerate(headers):
                if re.search(p, h) and not any(re.search(e, h) for e in ex):
                    return ci
        return -1

    c_no = fcol([r"送電線No"])
    c_name = fcol([r"送電線名"])
    c_volt = fcol([r"電圧"])
    c_cir = fcol([r"回線数"])
    c_rated = fcol([r"設備容量"])
    c_op = fcol([r"運用容量値", r"運用容量"], ex=(r"制約要因",))
    c_dir = fcol([r"潮流正方向"])
    c_fc = fcol([r"予想潮流"])
    c_av_s = fcol([r"当該設備空容量"])
    c_av_u = fcol([r"上位系等考慮空容量"])
    c_curt = fcol([r"平常時出力制御の可能性"])
    c_curt_s = fcol([r"当該設備平常時出力制御"])
    c_curt_u = fcol([r"上位系設備平常時出力制御"])

    lines = []
    for row in rows[hidx + 1:]:
        line_no = normalize_kepco_id(get_cell(row, c_no))
        line_name = nfkc(get_cell(row, c_name)).strip()
        if not line_no or not line_name or line_name == "送電線名":
            continue
        dir_str = nfkc(get_cell(row, c_dir)).strip()
        parts = ARROW_RE.split(dir_str) if dir_str else []
        src_id = normalize_kepco_id(parts[0]) if len(parts) >= 2 else ""
        dst_id = normalize_kepco_id(parts[1]) if len(parts) >= 2 else ""

        rated = parse_num(get_cell(row, c_rated), 0.0)
        op_cap = parse_num(get_cell(row, c_op), 0.0) or rated
        fc_raw = get_cell(row, c_fc)
        fc_val = parse_num(fc_raw, -9999.0) if nfkc(fc_raw) not in ("", "-", "－", "ー", "―") else -9999.0

        lines.append({
            "line_no": line_no,
            "line_name": line_name,
            "volt_kv": nfkc(get_cell(row, c_volt)).strip(),
            "circuits": max(1, int(parse_num(get_cell(row, c_cir), 1))),
            "rated": rated,
            "op_cap": op_cap,
            "dir_raw": dir_str,
            "src_id": src_id,
            "dst_id": dst_id,
            "fc_flow": abs(fc_val) if fc_val != -9999.0 else None,
            "avail_self": parse_num(get_cell(row, c_av_s), -1.0),
            "avail_up": parse_num(get_cell(row, c_av_u), -1.0),
            "curtail": nfkc(get_cell(row, c_curt)),
            "curtail_self": nfkc(get_cell(row, c_curt_s)),
            "curtail_upper": nfkc(get_cell(row, c_curt_u)),
            "is_trunk": is_trunk,
        })
    return lines


def _parse_tr_actual_csv(raw_bytes: bytes, is_trunk: bool) -> dict:
    """
    01_chouryu_Tr_2025.csv / 01_chouryu_Tr_2025_154more.csv を厳格パース。
    ・高電圧側→低電圧側が正（公式明記）のため符号推測は一切行わない。
    ・複数バンク列(AI-1, AI-2等)の合算時、片側欠測時刻は NaN を維持（0埋め厳禁）。
    """
    text = decode_bytes(raw_bytes)
    rows = list(csv.reader(io.StringIO(text)))
    no_row = name_row = v1_row = v2_row = None
    data_start = -1
    for i, r in enumerate(rows[:15]):
        c0 = nfkc(get_cell(r, 0))
        if c0 in ("変電所No", "略号", "変電所No."):
            no_row = r
        elif c0 == "変電所名":
            name_row = r
        elif "一次電圧" in c0:
            v1_row = r
        elif "二次電圧" in c0:
            v2_row = r
        elif DATE_TIME_RE.match(c0):
            data_start = i
            break
    if data_start < 0 or no_row is None:
        return {}

    ncols = len(no_row)
    col_meta = {}
    for c in range(1, ncols):
        sno = normalize_kepco_id(get_cell(no_row, c))
        if not sno:
            continue
        base_no = re.sub(r"-\d+$", "", sno)
        sname = nfkc(get_cell(name_row, c)) if name_row else ""
        v1 = nfkc(get_cell(v1_row, c)) if v1_row else ""
        v2 = nfkc(get_cell(v2_row, c)) if v2_row else ""
        col_meta[c] = {"sub_no": sno, "base_no": base_no, "name": sname, "v1": v1, "v2": v2}

    months = array("B")
    hours = array("B")
    col_vals = {c: array("f") for c in col_meta}

    for r in rows[data_start:]:
        if not r:
            continue
        m_dt = DATE_TIME_RE.match(nfkc(get_cell(r, 0)))
        if not m_dt:
            continue
        months.append(min(12, max(1, int(m_dt.group(2)))))
        hours.append(min(23, max(0, int(m_dt.group(4) or 0))))
        rlen = len(r)
        for c in col_meta:
            val = NAN
            if c < rlen:
                s = r[c].strip()
                if s and s not in ("-", "－", "ー", "―"):
                    try:
                        val = float(s)
                    except ValueError:
                        val = NAN
            col_vals[c].append(val)

    total_n = len(months)
    if total_n < MIN_VALID_HOURS:
        return {}

    grouped_cols = defaultdict(list)
    for c, meta in col_meta.items():
        grouped_cols[(meta["base_no"], meta["v1"], meta["v2"])].append(c)

    out = {}
    for (base_no, v1, v2), clist in grouped_cols.items():
        meta0 = col_meta[clist[0]]
        if len(clist) == 1:
            vs = col_vals[clist[0]]
            lbl = f"{base_no} {meta0['name']} ({v1}/{v2}kV)"
        else:
            # 1列でもNaNなら合算値もNaN（0埋め厳禁）
            vs = array("f")
            arrs = [col_vals[c] for c in clist]
            for i in range(total_n):
                s_val = 0.0
                any_nan = False
                for a in arrs:
                    v = a[i]
                    if math.isnan(v):
                        any_nan = True
                        break
                    s_val += v
                vs.append(NAN if any_nan else s_val)
            lbl = f"{base_no} {meta0['name']} ({v1}/{v2}kV 合算{len(clist)}列)"

        agg = aggregate_signed_hourly(months, hours, vs, scale=1.0, phys_limit_mw=6000.0)
        if not agg:
            continue
        agg.pop("cleanHourly", None)
        is_complete = agg["missingRatio"] <= MAX_MISSING_RATIO
        st = {
            **agg,
            "colLabel": nfkc(lbl),
            "sub_no": base_no,
            "name": meta0["name"],
            "v1_kv": v1,
            "v2_kv": v2,
            "is_trunk": is_trunk,
            "isCurrentMva": False,
            "isComplete": is_complete,
            "incompleteReason": "" if is_complete else f"欠測率{agg['missingRatio']*100:.1f}%",
            "_months": months,
            "_hours": hours,
            "_hourly": vs,
        }
        out[(base_no, v1, v2)] = st
        prev = out.get((base_no, "", ""))
        if not prev or parse_num(v2, 999) < parse_num(prev.get("v2_kv"), 999):
            out[(base_no, "", "")] = st
    return out


def _align_dir_sign(dir_src: str, dir_dst: str, ref_src: str, ref_dst: str):
    """2つの潮流正方向(src→dst)が同一方向なら+1.0、逆方向なら-1.0、判定不能ならNoneを返す"""
    c_s, c_d = clean_station_label(dir_src), clean_station_label(dir_dst)
    r_s, r_d = clean_station_label(ref_src), clean_station_label(ref_dst)
    if not c_s or not c_d or not r_s or not r_d:
        return None
    if c_s == r_s and c_d == r_d:
        return 1.0
    if c_s == r_d and c_d == r_s:
        return -1.0
    return None


def _combine_endpoint_group(
    line_no: str,
    st_hint: str,
    cols: list,
    expected_circuits: int,
    months: array,
    hours: array,
    col_vals: dict,
    is_trunk: bool,
) -> dict:
    """
    同一 (line_no, st_hint) 計測端の全列を検証し、完全な合計系列を構築する。
    ・2回線送電線に対して「2回線合計」または「1L+2L両方」が揃っている場合のみ isComplete=True。
    ・1Lのみ、回線数不一致、MWと＊混在、符号定義なし、欠測率>5% はすべて isComplete=False。
    ・＊（MVA）は ×0.95 縮小を完全廃止し abs(v) * 1.00 の上界合算。
    """
    total_n = len(months)
    exp_c = max(1, int(expected_circuits or 1))
    meta0 = cols[0]

    def _incomplete(reason: str, is_mva_flag: bool = False):
        return {
            "line_no": line_no,
            "st_hint": st_hint,
            "line_name": meta0["line_name"],
            "volt_kv": meta0["volt"],
            "is_trunk": is_trunk,
            "isCurrentMva": is_mva_flag,
            "isComplete": False,
            "incompleteReason": reason,
            "circuitMode": "incomplete",
            "colLabel": f"{meta0['raw_no']} {meta0['line_name']} ({meta0['volt']}kV 不完全:{reason})",
            "dir_str": meta0["dir_str"],
            "src_station": meta0["src_station"],
            "dst_station": meta0["dst_station"],
            "_months": months,
            "_hours": hours,
            "_hourly": None,
        }

    # 1) 「N回線合計」列を優先探索（expected_circuitsと一致するもの）
    sum_cols = []
    indiv_by_num = {}
    dash_cols = []
    for m in cols:
        cir = nfkc(m["cir"]).strip()
        msum = CIRCUIT_SUM_RE.match(cir)
        mnum = CIRCUIT_NUM_RE.match(cir)
        if msum:
            sum_cols.append((int(msum.group(1)), m))
        elif mnum:
            indiv_by_num[int(mnum.group(1))] = m
        elif cir in ("", "-", "－", "ー", "―"):
            dash_cols.append(m)

    selected_cols = None
    circuit_mode = ""

    # Case A: 明示的な「N回線合計」列が expected_circuits と一致（優先: MW > MVA）
    matching_sums = [m for n, m in sum_cols if n == exp_c]
    if matching_sums:
        matching_sums.sort(key=lambda x: (1 if x["is_mva"] else 0))
        selected_cols = [matching_sums[0]]
        circuit_mode = f"{exp_c}回線合計"
    # Case B: 1回線送電線で単一列（－ または 1L）
    elif exp_c == 1 and (len(dash_cols) == 1 or (1 in indiv_by_num and len(indiv_by_num) == 1)):
        c0 = dash_cols[0] if len(dash_cols) == 1 else indiv_by_num[1]
        selected_cols = [c0]
        circuit_mode = "1回線単独"
    # Case C: 1L..exp_c L の全回線が完全に揃っている（同時刻合算）
    elif all(k in indiv_by_num for k in range(1, exp_c + 1)) and len(indiv_by_num) == exp_c:
        selected_cols = [indiv_by_num[k] for k in range(1, exp_c + 1)]
        circuit_mode = f"{exp_c}回線合算(1L-{exp_c}L)"
    else:
        have_labels = ",".join(sorted({nfkc(m["cir"]) or "－" for m in cols}))
        return _incomplete(f"回線不完全(要{exp_c}回線/実:{have_labels})", is_mva_flag=all(m["is_mva"] for m in cols))

    # 2) MVA(＊) と MW(→) の整合チェック
    any_mva = any(m["is_mva"] for m in selected_cols)
    all_mva = all(m["is_mva"] for m in selected_cols)
    if any_mva and not all_mva:
        return _incomplete("MW列とMVA(＊)列が混在", is_mva_flag=True)

    if all_mva:
        # 電流ベースMVA: 方向特定不可のため abs(v) * 1.00 で上界合算（×0.95禁止、片側NaNはNaN維持）
        arrs = [col_vals[m["col_idx"]] for m in selected_cols]
        combined = array("f")
        for i in range(total_n):
            s_val = 0.0
            has_nan = False
            for a in arrs:
                v = a[i]
                if math.isnan(v):
                    has_nan = True
                    break
                s_val += abs(v)
            combined.append(NAN if has_nan else s_val)
        dir_src = dir_dst = ""
        dir_str = "＊"
    else:
        # 全列が有効電力(MW)かつ公式「潮流正方向(A→B)」必須
        ref = selected_cols[0]
        if not ref["src_station"] or not ref["dst_station"]:
            return _incomplete("潮流正方向未定義", is_mva_flag=False)
        signs = []
        for m in selected_cols:
            if not m["src_station"] or not m["dst_station"]:
                return _incomplete("潮流正方向未定義", is_mva_flag=False)
            sg = _align_dir_sign(m["src_station"], m["dst_station"], ref["src_station"], ref["dst_station"])
            if sg is None:
                return _incomplete("回線間で潮流正方向が不整合", is_mva_flag=False)
            signs.append(sg)

        arrs = [col_vals[m["col_idx"]] for m in selected_cols]
        combined = array("f")
        for i in range(total_n):
            s_val = 0.0
            has_nan = False
            for a, sg in zip(arrs, signs):
                v = a[i]
                if math.isnan(v):
                    has_nan = True
                    break
                s_val += v * sg
            combined.append(NAN if has_nan else s_val)
        dir_src, dir_dst, dir_str = ref["src_station"], ref["dst_station"], ref["dir_str"]

    agg = aggregate_signed_hourly(months, hours, combined, scale=1.0, phys_limit_mw=6000.0)
    if not agg:
        return _incomplete("有効時間不足", is_mva_flag=all_mva)
    agg.pop("cleanHourly", None)

    is_complete = agg["missingRatio"] <= MAX_MISSING_RATIO
    inc_reason = "" if is_complete else f"欠測率{agg['missingRatio']*100:.1f}%(上限5%)"
    lbl = f"{selected_cols[0]['raw_no']} {selected_cols[0]['line_name']} ({selected_cols[0]['volt']}kV {circuit_mode}{'・MVA上界' if all_mva else ''})"
    return {
        **agg,
        "line_no": line_no,
        "raw_no": selected_cols[0]["raw_no"],
        "st_hint": st_hint,
        "line_name": selected_cols[0]["line_name"],
        "volt_kv": selected_cols[0]["volt"],
        "dir_str": dir_str,
        "src_station": dir_src,
        "dst_station": dir_dst,
        "is_trunk": is_trunk,
        "isCurrentMva": all_mva,
        "isComplete": is_complete,
        "incompleteReason": inc_reason,
        "circuitMode": circuit_mode,
        "expectedCircuits": exp_c,
        "colLabel": nfkc(lbl),
        "_months": months,
        "_hours": hours,
        "_hourly": combined,
    }


def _parse_line_actual_csv(raw_bytes: bytes, is_trunk: bool, lines_by_no: dict = None) -> dict:
    """
    jisseki_local_line / jisseki_kikan_line の8,760h CSVを厳格パース。
    ・同一 (line_no, st_hint) 内で 1L+2L..NL を完全性チェックの上で同時刻合算。
    ・欠測は NaN を維持し、0埋めを行わない。
    """
    text = decode_bytes(raw_bytes)
    rows = list(csv.reader(io.StringIO(text)))
    no_row = volt_row = name_row = cir_row = dir_row = None
    data_start = -1
    for i, r in enumerate(rows[:15]):
        c0 = nfkc(get_cell(r, 0))
        if c0 in ("送電線No.", "送電線No", "No.", "No"):
            no_row = r
        elif "電圧" in c0:
            volt_row = r
        elif "線路名" in c0 or "送電線名" in c0:
            name_row = r
        elif "回線" in c0:
            cir_row = r
        elif "潮流正方向" in c0:
            dir_row = r
        elif DATE_TIME_RE.match(c0):
            data_start = i
            break
    if data_start < 0 or no_row is None:
        return {"by_line_no": {}, "by_dst_station": {}}

    ncols = len(no_row)
    col_meta = {}
    for c in range(1, ncols):
        raw_no = nfkc(get_cell(no_row, c)).strip()
        if not raw_no:
            continue
        m_p = PAREN_STATION_RE.match(raw_no)
        if m_p:
            lno = normalize_kepco_id(m_p.group(1))
            st_hint = nfkc(m_p.group(2)).strip()
        else:
            lno = normalize_kepco_id(raw_no)
            st_hint = ""
        if not lno:
            continue
        lname = nfkc(get_cell(name_row, c)).strip() if name_row else ""
        volt = nfkc(get_cell(volt_row, c)).strip() if volt_row else ""
        cir = nfkc(get_cell(cir_row, c)).strip() if cir_row else ""
        dir_str = nfkc(get_cell(dir_row, c)).strip() if dir_row else ""
        is_mva = (dir_str == "*" or dir_str == "＊")
        src_station = dst_station = ""
        if dir_str and not is_mva:
            pts = ARROW_RE.split(dir_str.replace("\n", " "))
            if len(pts) >= 2:
                src_station = pts[0].strip()
                dst_station = pts[-1].strip()
        col_meta[c] = {
            "col_idx": c,
            "line_no": lno,
            "raw_no": raw_no,
            "st_hint": st_hint,
            "line_name": lname,
            "volt": volt,
            "cir": cir,
            "dir_str": dir_str,
            "is_mva": is_mva,
            "src_station": src_station,
            "dst_station": dst_station,
        }

    months = array("B")
    hours = array("B")
    col_vals = {c: array("f") for c in col_meta}

    for r in rows[data_start:]:
        if not r:
            continue
        m_dt = DATE_TIME_RE.match(nfkc(get_cell(r, 0)))
        if not m_dt:
            continue
        months.append(min(12, max(1, int(m_dt.group(2)))))
        hours.append(min(23, max(0, int(m_dt.group(4) or 0))))
        rlen = len(r)
        for c in col_meta:
            val = NAN
            if c < rlen:
                s = r[c].strip()
                if s and s not in ("-", "－", "ー", "―"):
                    try:
                        val = float(s)
                    except ValueError:
                        val = NAN
            col_vals[c].append(val)

    if len(months) < MIN_VALID_HOURS:
        return {"by_line_no": {}, "by_dst_station": {}}

    # 同一 (line_no, st_hint) でグルーピングして回線合算・完全性チェック
    ep_groups = defaultdict(list)
    for c, meta in col_meta.items():
        ep_groups[(meta["line_no"], meta["st_hint"])].append(meta)

    by_line_no = defaultdict(list)
    by_dst_station = defaultdict(list)
    lmap = lines_by_no or {}

    for (lno, st_hint), cols in ep_groups.items():
        lrec = lmap.get(lno)
        # lines_by_no がない場合（過去年比較等）は列から回線数を推定
        if lrec:
            exp_c = lrec["circuits"]
        else:
            exp_c = 1
            for m in cols:
                ms = CIRCUIT_SUM_RE.match(nfkc(m["cir"]).strip())
                mn = CIRCUIT_NUM_RE.match(nfkc(m["cir"]).strip())
                if ms:
                    exp_c = max(exp_c, int(ms.group(1)))
                elif mn:
                    exp_c = max(exp_c, int(mn.group(1)))

        ep = _combine_endpoint_group(lno, st_hint, cols, exp_c, months, hours, col_vals, is_trunk)
        by_line_no[lno].append(ep)
        if ep.get("isComplete"):
            if ep.get("dst_station"):
                cd = clean_station_label(ep["dst_station"])
                if cd:
                    by_dst_station[cd].append(ep)
            if st_hint:
                by_dst_station[clean_station_label(st_hint)].append(ep)

    return {"by_line_no": dict(by_line_no), "by_dst_station": dict(by_dst_station)}


def compute_multiyear_line_trend(links: dict, lines_by_no: dict = None, use_cache: bool = False) -> dict:
    """過去年度（2022等）のローカル送電線p99比較で負荷急増トレンドを検知"""
    hist = links.get("actual_local_line") or []
    if len(hist) < 2:
        return {}
    oldest = hist[-1]
    if oldest["year"] >= hist[0]["year"]:
        return {}
    try:
        print(f"[INFO] 複数年トレンド比較用 過去ローカル送電線取得 ({oldest['year']}年): {oldest['filename']}")
        raw_old = fetch_or_read_csv_bytes(oldest["url"], oldest["filename"], use_cache=use_cache, timeout=120)
        parsed_old = _parse_line_actual_csv(raw_old, is_trunk=False, lines_by_no=lines_by_no)
        old_max = {}
        for lno, slist in parsed_old["by_line_no"].items():
            comp = [s for s in slist if s.get("isComplete") and s.get("p99ForwardMW") is not None]
            if comp:
                old_max[lno] = max(s["p99ForwardMW"] for s in comp)
        return {"baseYear": oldest["year"], "p99ByLineNo": old_max}
    except Exception as e:
        print(f"  [WARN] 過去年度トレンド比較スキップ: {e}")
        return {}


def build_kepco_topology(dist_rows: list, upper_rows: list, local_lines: list, trunk_lines: list) -> dict:
    """
    変電所No・送電線Noベースの有向トポロジーグラフを構築し、
    各6.6kV配電用変電所の「全流入線・全流出線・専用引込線・構内上位変圧器・多段上流パス・兄弟グループ」を復元する。
    """
    dist_by_no = defaultdict(list)
    for r in dist_rows:
        dist_by_no[r["sub_no"]].append(r)

    upper_by_no = defaultdict(list)
    for r in upper_rows:
        upper_by_no[r["sub_no"]].append(r)

    all_sub_names = {}
    for r in upper_rows:
        all_sub_names[r["sub_no"]] = r["raw_name"]
    for r in dist_rows:
        all_sub_names.setdefault(r["sub_no"], r["raw_name"])

    lines_by_no = {}
    incident_lines = defaultdict(list)
    branch_parent_line = {}
    child_branches_of_line = defaultdict(list)

    all_lines = local_lines + trunk_lines
    for ln in all_lines:
        lines_by_no[ln["line_no"]] = ln
    for ln in all_lines:
        s_id, d_id = ln["src_id"], ln["dst_id"]
        if d_id:
            incident_lines[d_id].append((ln, "dst", s_id))
        if s_id:
            incident_lines[s_id].append((ln, "src", d_id))
            if s_id in lines_by_no:
                branch_parent_line[ln["line_no"]] = s_id
                child_branches_of_line[s_id].append(ln["line_no"])

    line_to_dist_subs = defaultdict(set)
    for sno in dist_by_no:
        for ln, role, peer in incident_lines.get(sno, []):
            line_to_dist_subs[ln["line_no"]].add(sno)

    outgoing_lines_by_no = defaultdict(list)
    for ln in local_lines:
        if ln["src_id"]:
            outgoing_lines_by_no[ln["src_id"]].append(ln)

    def _trace_upstream_chain(start_sno: str, start_v1: str, max_depth: int = 7):
        """start_sno の一次電圧 start_v1 から上流の全ホップ（送電線＋変圧器）を順に辿る"""
        hops_lines = []
        hops_trs = []
        seen_l = set()
        seen_t = set()
        curr_sno = start_sno
        curr_v = start_v1
        for _stage in range(3):  # 最大3電圧段（例: 22kV -> 77/22Tr -> 77kV -> 154/77Tr -> 154kV）
            # 構内に二次電圧 == curr_v の上位変圧器があるか
            co_feed = [u for u in upper_by_no.get(curr_sno, []) if u["v2_kv"] == curr_v and (u["sub_no"], u["v1_kv"], u["v2_kv"]) not in seen_t]
            if co_feed:
                u0 = co_feed[0]
                seen_t.add((u0["sub_no"], u0["v1_kv"], u0["v2_kv"]))
                hops_trs.append(u0)
                curr_v = u0["v1_kv"]
                continue

            # 同電圧の流入送電線をBFSで遡って次の変圧器を探す
            inc_v = [x for x in incident_lines.get(curr_sno, []) if x[0]["volt_kv"] == curr_v and x[1] == "dst"]
            if not inc_v:
                inc_v = [x for x in incident_lines.get(curr_sno, []) if x[0]["volt_kv"] == curr_v]
            if not inc_v:
                break
            visited_n = {curr_sno}
            visited_l = set(seen_l)
            q = deque()
            for ln, role, peer in inc_v:
                if ln["line_no"] not in visited_l:
                    visited_l.add(ln["line_no"])
                    q.append((peer, [ln], 1))
            found_tr = None
            found_chain = None
            while q:
                cid, chain, d = q.popleft()
                if not cid or d > max_depth:
                    continue
                if cid in lines_by_no:
                    bln = lines_by_no[cid]
                    if bln["line_no"] not in visited_l:
                        visited_l.add(bln["line_no"])
                        q.append((bln["src_id"], chain + [bln], d + 1))
                    continue
                if cid in visited_n:
                    continue
                visited_n.add(cid)
                u_cands = [u for u in upper_by_no.get(cid, []) if u["v2_kv"] == curr_v and (u["sub_no"], u["v1_kv"], u["v2_kv"]) not in seen_t]
                if u_cands:
                    found_tr = u_cands[0]
                    found_chain = chain
                    break
                for nln, nrole, npeer in incident_lines.get(cid, []):
                    if nln["line_no"] not in visited_l and nrole == "dst" and nln["volt_kv"] == curr_v:
                        visited_l.add(nln["line_no"])
                        q.append((npeer, chain + [nln], d + 1))
            if found_chain:
                for ln in found_chain:
                    if ln["line_no"] not in seen_l:
                        seen_l.add(ln["line_no"])
                        hops_lines.append(ln)
            elif inc_v:
                ln0 = inc_v[0][0]
                if ln0["line_no"] not in seen_l:
                    seen_l.add(ln0["line_no"])
                    hops_lines.append(ln0)
            if found_tr:
                seen_t.add((found_tr["sub_no"], found_tr["v1_kv"], found_tr["v2_kv"]))
                hops_trs.append(found_tr)
                curr_sno = found_tr["sub_no"]
                curr_v = found_tr["v1_kv"]
            else:
                break
        return hops_lines, hops_trs

    topo_by_dist_key = {}
    for rec in dist_rows:
        sno = rec["sub_no"]
        v1 = rec["v1_kv"]
        key = (sno, v1, rec["v2_kv"])

        inc_all = incident_lines.get(sno, [])
        inc_same_v = [x for x in inc_all if x[0]["volt_kv"] == v1]
        in_lines = [x[0] for x in inc_same_v if x[1] == "dst"]
        out_lines = [x[0] for x in inc_same_v if x[1] == "src"]
        # 同一送電線が重複登録されないようユニーク化
        def _uniq(ll):
            s, out = set(), []
            for x in ll:
                if x["line_no"] not in s:
                    s.add(x["line_no"])
                    out.append(x)
            return out
        in_lines = _uniq(in_lines)
        out_lines = _uniq(out_lines)
        all_same_v_lines = _uniq([x[0] for x in inc_same_v])

        co_located_upper = [u for u in upper_by_no.get(sno, []) if u["v1_kv"] == v1]
        has_co_upper = bool(co_located_upper)
        is_transit_node = len(out_lines) > 0

        # 末端専用引込線（放射状単独）の厳格判定
        dedicated_line = None
        if len(in_lines) == 1 and not is_transit_node and not has_co_upper:
            ln0 = in_lines[0]
            has_child_branch = bool(child_branches_of_line.get(ln0["line_no"]))
            other_dist_on_line = line_to_dist_subs[ln0["line_no"]] - {sno}
            if not has_child_branch and not other_dist_on_line:
                dedicated_line = ln0

        hops_lines, hops_trs = _trace_upstream_chain(sno, v1)
        parent_upper_tr = hops_trs[0] if hops_trs else None
        parent_line = in_lines[0] if in_lines else (all_same_v_lines[0] if all_same_v_lines else None)

        if parent_upper_tr:
            p_nm = f"{parent_upper_tr['raw_name']}({parent_upper_tr['sub_no']} {parent_upper_tr['volt']})"
            first_stage_lines = [ln for ln in hops_lines if ln["volt_kv"] == v1]
            if first_stage_lines:
                l_str = " → ".join(f"{ln['line_name']}({ln['line_no']})" for ln in reversed(first_stage_lines))
                topo_path = f"{p_nm} → {l_str} → {rec['raw_name']}({sno})"
            else:
                topo_path = f"{p_nm} → 構内直結 {rec['raw_name']}({sno})"
        elif parent_line:
            topo_path = f"{parent_line['dir_raw']} [{parent_line['line_name']}({parent_line['line_no']})]"
        else:
            topo_path = ""

        if dedicated_line and parent_upper_tr:
            upper_group_key = f"tr:{parent_upper_tr['sub_no']}:{parent_upper_tr['v1_kv']}/{parent_upper_tr['v2_kv']}"
        elif parent_line and len(line_to_dist_subs[parent_line["line_no"]]) >= 2:
            upper_group_key = f"line:{parent_line['line_no']}"
        elif parent_upper_tr:
            upper_group_key = f"tr:{parent_upper_tr['sub_no']}:{parent_upper_tr['v1_kv']}/{parent_upper_tr['v2_kv']}"
        elif parent_line:
            upper_group_key = f"line:{parent_line['line_no']}"
        else:
            upper_group_key = ""

        topo_by_dist_key[key] = {
            "dedicated_line": dedicated_line,
            "parent_line": parent_line,
            "all_in_lines": in_lines,
            "all_out_lines": out_lines,
            "all_same_v_lines": all_same_v_lines,
            "parent_upper_tr": parent_upper_tr,
            "co_located_upper": co_located_upper,
            "has_co_upper": has_co_upper,
            "is_transit_node": is_transit_node,
            "path_lines": hops_lines,
            "upstream_trs": hops_trs,
            "topo_path": topo_path,
            "upper_group_key": upper_group_key,
        }

    return {
        "by_dist_key": topo_by_dist_key,
        "lines_by_no": lines_by_no,
        "upper_by_no": dict(upper_by_no),
        "dist_by_no": dict(dist_by_no),
        "all_sub_names": all_sub_names,
        "line_to_dist_subs": {k: sorted(v) for k, v in line_to_dist_subs.items()},
        "child_branches_of_line": dict(child_branches_of_line),
    }


def _infer_inflow_sign_for_endpoint(ep: dict, target_sno: str, target_name: str, line_rec: dict, all_sub_names: dict):
    """
    ep（MW公式矢印列）について、target_sno へ流入する方向を正(+1.0)とする符号を厳格決定。
    判定できない場合は None を返す（19-22時中央値等のヒューリスティック推測は一切禁止）。
    """
    if ep.get("isCurrentMva"):
        return 1.0  # MVAは常に abs(v) * 1.00
    d_src, d_dst = ep.get("src_station") or "", ep.get("dst_station") or ""
    if not d_src or not d_dst:
        return None

    # 1) 潮流正方向の終点/始点が対象変電所名・Noと直接一致
    if station_label_matches(d_dst, target_sno, target_name):
        return 1.0
    if station_label_matches(d_src, target_sno, target_name):
        return -1.0

    # 2) line_rec の公式 src_id -> dst_id と照合
    if line_rec:
        ls_id, ld_id = line_rec.get("src_id") or "", line_rec.get("dst_id") or ""
        ls_nm, ld_nm = all_sub_names.get(ls_id, ""), all_sub_names.get(ld_id, "")
        matches_forward = (
            (station_label_matches(d_src, ls_id, ls_nm) or normalize_kepco_id(d_src) == ls_id)
            and (station_label_matches(d_dst, ld_id, ld_nm) or normalize_kepco_id(d_dst) == ld_id)
        )
        matches_reverse = (
            (station_label_matches(d_src, ld_id, ld_nm) or normalize_kepco_id(d_src) == ld_id)
            and (station_label_matches(d_dst, ls_id, ls_nm) or normalize_kepco_id(d_dst) == ls_id)
        )
        if matches_forward:
            if target_sno == ld_id:
                return 1.0
            if target_sno == ls_id:
                return -1.0
        if matches_reverse:
            if target_sno == ld_id:
                return -1.0
            if target_sno == ls_id:
                return 1.0
    return None


def resolve_line_for_node(
    line_rec: dict,
    target_sno: str,
    target_name: str,
    line_actual_by_no: dict,
    all_sub_names: dict,
    prefer_local_end: bool = False,
) -> dict:
    """
    1本の送電線（line_rec）に対する完全・物理方向整合済みの8,760h系列を返す。
    ・両端計測列（送電端/受電端）がある場合は二重計上を厳禁し、同時刻差分 p95(|A-B|) を検証。
    ・乖離 > 2.0MW の場合は dualEndDivergent=True とし、保守上界 max(A,B) を生成（専用線認定は不可）。
    ・prefer_local_end=True（収支計算用）の場合、target_sno の括弧内計測端に一致する完全MW列を厳密選択。
    """
    lno = line_rec["line_no"]
    eps = line_actual_by_no.get(lno) or []
    if not eps:
        return {"status": "missing", "reason": f"実績列なし({lno})"}

    comp_eps = [e for e in eps if e.get("isComplete") and e.get("_hourly") is not None]
    if not comp_eps:
        reasons = "; ".join(sorted({e.get("incompleteReason") or "不完全" for e in eps}))
        return {"status": "incomplete", "reason": f"回線/欠測不完全({lno}: {reasons})"}

    # 各計測端に対して target_sno 流入方向の符号を確定
    oriented = []
    for e in comp_eps:
        sg = _infer_inflow_sign_for_endpoint(e, target_sno, target_name, line_rec, all_sub_names)
        if sg is None:
            continue
        oriented.append((e, sg))
    if not oriented:
        return {"status": "sign_undefined", "reason": f"潮流正方向が対象変電所と整合せず({lno})"}

    # 収支計算用: 対象変電所の構内端（st_hint == target_name）の完全MW列のみ厳密抽出
    if prefer_local_end:
        mw_local = [(e, sg) for e, sg in oriented if not e.get("isCurrentMva") and station_label_matches(e.get("st_hint", ""), target_sno, target_name)]
        if mw_local:
            e0, sg0 = mw_local[0]
            h_arr = array("f", (NAN if math.isnan(v) else (v * sg0) for v in e0["_hourly"]))
            return {
                "status": "ok",
                "isCurrentMva": False,
                "dualEndDivergent": False,
                "endDiffP95MW": 0.0,
                "colLabel": e0["colLabel"],
                "_months": e0["_months"],
                "_hours": e0["_hours"],
                "_hourly": h_arr,
                "endpointCount": len(oriented),
            }
        # 端が1つだけでMWなら採用可
        mw_only = [(e, sg) for e, sg in oriented if not e.get("isCurrentMva")]
        if len(oriented) == 1 and len(mw_only) == 1:
            e0, sg0 = mw_only[0]
            h_arr = array("f", (NAN if math.isnan(v) else (v * sg0) for v in e0["_hourly"]))
            return {
                "status": "ok",
                "isCurrentMva": False,
                "dualEndDivergent": False,
                "endDiffP95MW": 0.0,
                "colLabel": e0["colLabel"],
                "_months": e0["_months"],
                "_hours": e0["_hours"],
                "_hourly": h_arr,
                "endpointCount": 1,
            }
        return {"status": "incomplete", "reason": f"収支用MW計測端不足({lno})"}

    # 単一計測端
    if len(oriented) == 1:
        e0, sg0 = oriented[0]
        is_mva = bool(e0.get("isCurrentMva"))
        h_arr = e0["_hourly"] if is_mva else array("f", (NAN if math.isnan(v) else (v * sg0) for v in e0["_hourly"]))
        return {
            "status": "ok",
            "isCurrentMva": is_mva,
            "dualEndDivergent": False,
            "endDiffP95MW": 0.0,
            "colLabel": e0["colLabel"],
            "_months": e0["_months"],
            "_hours": e0["_hours"],
            "_hourly": h_arr,
            "endpointCount": 1,
        }

    # 複数計測端（送電端 vs 受電端）: 同時刻差分検証（AI Studio 落とし穴2 ＋ Claude 穴6）
    mw_eps = [(e, sg) for e, sg in oriented if not e.get("isCurrentMva")]
    pair = mw_eps[:2] if len(mw_eps) >= 2 else oriented[:2]
    (eA, sgA), (eB, sgB) = pair[0], pair[1]
    n = min(len(eA["_hourly"]), len(eB["_hourly"]))
    diffs = []
    for i in range(n):
        va, vb = eA["_hourly"][i], eB["_hourly"][i]
        if math.isnan(va) or math.isnan(vb):
            continue
        fa = abs(va) if eA.get("isCurrentMva") else (va * sgA)
        fb = abs(vb) if eB.get("isCurrentMva") else (vb * sgB)
        diffs.append(abs(fa - fb))
    diffs.sort()
    p95_diff = round(diffs[int(len(diffs) * 0.95)], 2) if diffs else 999.0
    divergent = p95_diff > DUAL_END_DIVERGE_MW

    if not divergent:
        # 両端が送電ロス範囲内で一致 → MWかつ送電側(上流src_id)を優先選択
        src_id = line_rec.get("src_id") or ""
        src_nm = all_sub_names.get(src_id, "")
        def _ep_rank(item):
            e, _ = item
            is_send = station_label_matches(e.get("st_hint", ""), src_id, src_nm)
            return (1 if e.get("isCurrentMva") else 0, 0 if is_send else 1)
        e0, sg0 = sorted(oriented, key=_ep_rank)[0]
        is_mva = bool(e0.get("isCurrentMva"))
        h_arr = e0["_hourly"] if is_mva else array("f", (NAN if math.isnan(v) else (v * sg0) for v in e0["_hourly"]))
        return {
            "status": "ok",
            "isCurrentMva": is_mva,
            "dualEndDivergent": False,
            "endDiffP95MW": p95_diff,
            "colLabel": f"{e0['colLabel']} (両端一致Δp95={p95_diff}MW)",
            "_months": e0["_months"],
            "_hours": e0["_hours"],
            "_hourly": h_arr,
            "endpointCount": len(oriented),
        }

    # 両端が大きく乖離（途中分岐/発電/特高あり）→ 保守上界 max(endA, endB) を生成、専用線は禁止
    all_mva_or_mixed = any(e.get("isCurrentMva") for e, _ in pair)
    h_max = array("f")
    for i in range(n):
        va, vb = eA["_hourly"][i], eB["_hourly"][i]
        if math.isnan(va) or math.isnan(vb):
            h_max.append(NAN)
        else:
            fa = abs(va) if eA.get("isCurrentMva") else (va * sgA)
            fb = abs(vb) if eB.get("isCurrentMva") else (vb * sgB)
            h_max.append(max(fa, fb))
    return {
        "status": "ok",
        "isCurrentMva": all_mva_or_mixed,
        "dualEndDivergent": True,
        "endDiffP95MW": p95_diff,
        "colLabel": f"保守両端MAX({eA['st_hint']}/{eB['st_hint']} Δp95={p95_diff}MW) {eA['line_name']}",
        "_months": eA["_months"],
        "_hours": eA["_hours"],
        "_hourly": h_max,
        "endpointCount": len(oriented),
    }


def resolve_line_total_magnitude(line_rec: dict, line_actual_by_no: dict) -> dict:
    """
    上位送電線ゲート・77kV送電線N-1チェック用：送電線1本の総潮流（最大側）を取得。
    """
    lno = line_rec["line_no"]
    eps = [e for e in (line_actual_by_no.get(lno) or []) if e.get("isComplete") and e.get("_hourly") is not None]
    if not eps:
        return None
    # 複数端がある場合は、各時刻で最大絶対値（安全側）を採用（二重計上は絶対禁止）
    if len(eps) == 1:
        e0 = eps[0]
        return {
            "peakMW": max(e0["peakForwardMW"], e0["peakReverseMW"]),
            "p999MW": e0["p999ForwardMW"],
            "p99MW": e0["p99ForwardMW"],
            "isCurrentMva": e0["isCurrentMva"],
            "colLabel": e0["colLabel"],
            "_hourly": e0["_hourly"],
            "op_cap": float(line_rec.get("op_cap") or 0.0),
            "circuits": int(line_rec.get("circuits") or 1),
        }
    n = min(len(e["_hourly"]) for e in eps)
    h_abs = array("f")
    for i in range(n):
        mx = 0.0
        any_nan = False
        for e in eps:
            v = e["_hourly"][i]
            if math.isnan(v):
                any_nan = True
                break
            av = abs(v)
            if av > mx:
                mx = av
        h_abs.append(NAN if any_nan else mx)
    agg = aggregate_signed_hourly(eps[0]["_months"], eps[0]["_hours"], h_abs, scale=1.0, phys_limit_mw=6000.0)
    if not agg:
        return None
    return {
        "peakMW": agg["peakForwardMW"],
        "p999MW": agg["p999ForwardMW"],
        "p99MW": agg["p99ForwardMW"],
        "isCurrentMva": any(e["isCurrentMva"] for e in eps),
        "colLabel": f"両端最大({lno} {line_rec['line_name']})",
        "_hourly": h_abs,
        "op_cap": float(line_rec.get("op_cap") or 0.0),
        "circuits": int(line_rec.get("circuits") or 1),
    }


def sum_hourly_series_strict(series_list: list) -> tuple:
    """
    複数系列を同時刻合算（1本でもNaNの時刻は必ずNaN）。
    また、複数線間の切替・入れ替わりパターン（片方が0MWの時に他方が>=2MW）を検知する。
    """
    n = min(len(s["_hourly"]) for s in series_list)
    out = array("f")
    alt_hours = 0
    for i in range(n):
        tot = 0.0
        any_nan = False
        has_zero = False
        has_active = False
        for s in series_list:
            v = s["_hourly"][i]
            if math.isnan(v):
                any_nan = True
                break
            av = abs(v)
            if av < 0.5:
                has_zero = True
            if av >= 2.0:
                has_active = True
            tot += v
        if any_nan:
            out.append(NAN)
        else:
            out.append(tot)
            if len(series_list) >= 2 and has_zero and has_active:
                alt_hours += 1
    return series_list[0]["_months"][:n], series_list[0]["_hours"][:n], out, alt_hours


def evaluate_dist_flow_strict(rec: dict, tp: dict, line_actual_by_no: dict, tr_actual: dict, all_sub_names: dict) -> dict:
    """
    配電用変電所1件の8,760h潮流を厳格4階層で評価する（ボロノイ按分・CSV決め打ちは完全廃止）。
    戻り値の kind:
      - 'dedicated_mw'      : 真の放射状末端専用線（MW公式矢印・両端一致・完全合算）
      - 'mva_terminal'      : 末端専用線のMVA(＊)上界系列（abs(v)*1.00）
      - 'flow_balance'      : 収支計算（入−出）全4条件＋残差パッド成立
      - 'shared_inflow_sum' : 全流入線同時刻合算（上限保証チェック用 or 上位参考）
      - 'parent_tr_upper'   : 直上77/22・77/33変圧器実績（22/6.6・33/6.6用）
      - 'unmeasurable'      : 欠測・回線不完全・符号不明・実績なし
    """
    sno, rname, op_cap = rec["sub_no"], rec["raw_name"], float(rec["op_cap"])
    in_lines = tp.get("all_in_lines") or []
    out_lines = tp.get("all_out_lines") or []
    co_upper = tp.get("co_located_upper") or []
    ded_ln = tp.get("dedicated_line")

    # 1) 真の放射状末端専用線チェック
    if ded_ln and not tp.get("has_co_upper"):
        rl = resolve_line_for_node(ded_ln, sno, rname, line_actual_by_no, all_sub_names, prefer_local_end=False)
        if rl["status"] == "ok":
            agg = aggregate_signed_hourly(rl["_months"], rl["_hours"], rl["_hourly"], scale=1.0, phys_limit_mw=max(op_cap * 3.0, 200.0))
            if agg:
                if not rl["isCurrentMva"] and not rl["dualEndDivergent"]:
                    return {
                        "kind": "dedicated_mw", "agg": agg, "isCurrentMva": False,
                        "dualEndDivergent": False, "endDiffP95MW": rl["endDiffP95MW"],
                        "colLabel": f"[専用線実測MW] {rl['colLabel']}",
                        "altSwitchHours": 0, "residualPadMW": 0.0, "failReason": "",
                        "supplyLines": [ded_ln],
                    }
                if rl["isCurrentMva"] and not rl["dualEndDivergent"]:
                    return {
                        "kind": "mva_terminal", "agg": agg, "isCurrentMva": True,
                        "dualEndDivergent": False, "endDiffP95MW": rl["endDiffP95MW"],
                        "colLabel": f"[末端MVA上界×1.00] {rl['colLabel']}",
                        "altSwitchHours": 0, "residualPadMW": 0.0, "failReason": "",
                        "supplyLines": [ded_ln],
                    }
                # 両端乖離がある場合は専用線にせず shared_inflow_sum（上限保証候補）へ落とす
                return {
                    "kind": "shared_inflow_sum", "agg": agg, "isCurrentMva": rl["isCurrentMva"],
                    "dualEndDivergent": True, "endDiffP95MW": rl["endDiffP95MW"],
                    "colLabel": f"[両端乖離・上限参照] {rl['colLabel']}",
                    "altSwitchHours": 0, "residualPadMW": 0.0,
                    "failReason": f"両端乖離Δp95={rl['endDiffP95MW']}MW",
                    "supplyLines": [ded_ln],
                }
        else:
            return {
                "kind": "unmeasurable", "agg": None, "isCurrentMva": False,
                "dualEndDivergent": False, "endDiffP95MW": 0.0,
                "colLabel": "", "altSwitchHours": 0, "residualPadMW": 0.0,
                "failReason": rl["reason"], "incompleteCode": rl["status"],
                "supplyLines": [ded_ln],
            }

    # 2) 中継ノードの厳格収支計算（入 − 出 − 構内上位Tr）
    #    条件: 全流入・全流出が完全MW列（＊禁止）＋ 構内上位Trがあれば全計測済 ＋ 通過潮流 <= 2.0*op_cap ＋ min >= -1.0MW
    if in_lines and out_lines:
        fb_ok = True
        in_res, out_res, co_tr_res = [], [], []
        for ln in in_lines:
            r = resolve_line_for_node(ln, sno, rname, line_actual_by_no, all_sub_names, prefer_local_end=True)
            if r["status"] != "ok" or r["isCurrentMva"]:
                fb_ok = False
                break
            in_res.append(r)
        if fb_ok:
            for ln in out_lines:
                # 流出線は target_sno への流入方向で取ると負になる → そのまま足せば (入 - 出) になる！
                r = resolve_line_for_node(ln, sno, rname, line_actual_by_no, all_sub_names, prefer_local_end=True)
                if r["status"] != "ok" or r["isCurrentMva"]:
                    fb_ok = False
                    break
                out_res.append(r)
        if fb_ok and co_upper:
            for cu in co_upper:
                tst = tr_actual.get((cu["sub_no"], cu["v1_kv"], cu["v2_kv"])) or tr_actual.get((cu["sub_no"], "", ""))
                if not tst or not tst.get("isComplete") or tst.get("_hourly") is None:
                    fb_ok = False
                    break
                co_tr_res.append(tst)

        if fb_ok:
            all_parts = in_res + out_res
            n = min([len(x["_hourly"]) for x in all_parts] + ([len(t["_hourly"]) for t in co_tr_res] if co_tr_res else [999999]))
            net_arr = array("f")
            in_max = out_max = 0.0
            for i in range(n):
                s_in = s_out = s_co = 0.0
                any_nan = False
                for r in in_res:
                    v = r["_hourly"][i]
                    if math.isnan(v):
                        any_nan = True
                        break
                    s_in += v
                if not any_nan:
                    for r in out_res:
                        v = r["_hourly"][i]
                        if math.isnan(v):
                            any_nan = True
                            break
                        # r["_hourly"] は target_sno への流入方向なので、流出量は -v
                        s_out += (-v)
                if not any_nan:
                    for t in co_tr_res:
                        v = t["_hourly"][i]
                        if math.isnan(v):
                            any_nan = True
                            break
                        s_co += v
                if any_nan:
                    net_arr.append(NAN)
                else:
                    if abs(s_in) > in_max:
                        in_max = abs(s_in)
                    if abs(s_out) > out_max:
                        out_max = abs(s_out)
                    net_arr.append(s_in - s_out - s_co)

            fb_agg = aggregate_signed_hourly(in_res[0]["_months"][:n], in_res[0]["_hours"][:n], net_arr, scale=1.0, phys_limit_mw=max(op_cap * 3.0, 200.0))
            if (
                fb_agg
                and fb_agg["missingRatio"] <= MAX_MISSING_RATIO
                and out_max <= op_cap * 2.0
                and fb_agg["minSignedMW"] >= -1.0
                and (op_cap * 0.10) <= fb_agg["peakForwardMW"] <= (op_cap * 1.15)
            ):
                # Claude #1: 残差（計測誤差 2%×(入+出)＋負側残差）を安全マージンへ上乗せ
                neg_res = abs(min(0.0, fb_agg["minSignedMW"]))
                res_pad = round(max(1.0, 0.02 * (in_max + out_max) + neg_res), 2)
                return {
                    "kind": "flow_balance", "agg": fb_agg, "isCurrentMva": False,
                    "dualEndDivergent": False, "endDiffP95MW": 0.0,
                    "colLabel": f"[収支計算 入{len(in_res)}−出{len(out_res)} / 通過{out_max:.1f}MW / 誤差加算+{res_pad}MW]",
                    "altSwitchHours": 0, "residualPadMW": res_pad,
                    "flowBalanceInfo": {
                        "inLines": len(in_res), "outLines": len(out_res), "coTrs": len(co_tr_res),
                        "inMaxMW": round(in_max, 2), "outMaxMW": round(out_max, 2),
                        "minNetMW": fb_agg["minSignedMW"], "residualPadMW": res_pad,
                    },
                    "failReason": "", "supplyLines": in_lines,
                }

    # 3) 全流入線の同時刻合算（共有線・複数流入線・上限保証判定用）
    if in_lines:
        resolved_ins = []
        any_inc_reason = ""
        any_inc_code = ""
        for ln in in_lines:
            r = resolve_line_for_node(ln, sno, rname, line_actual_by_no, all_sub_names, prefer_local_end=False)
            if r["status"] != "ok":
                any_inc_reason = r["reason"]
                any_inc_code = r["status"]
                resolved_ins = []
                break
            resolved_ins.append(r)

        if resolved_ins:
            ms, hs, summed, alt_hrs = sum_hourly_series_strict(resolved_ins)
            agg = aggregate_signed_hourly(ms, hs, summed, scale=1.0, phys_limit_mw=6000.0)
            if agg and agg["missingRatio"] <= MAX_MISSING_RATIO:
                is_mva = any(r["isCurrentMva"] for r in resolved_ins)
                div_any = any(r["dualEndDivergent"] for r in resolved_ins)
                max_diff = max(r["endDiffP95MW"] for r in resolved_ins)
                lbls = " + ".join(r["colLabel"] for r in resolved_ins)
                return {
                    "kind": "shared_inflow_sum", "agg": agg, "isCurrentMva": is_mva,
                    "dualEndDivergent": div_any, "endDiffP95MW": max_diff,
                    "colLabel": f"[流入{len(resolved_ins)}線合算] {lbls}",
                    "altSwitchHours": alt_hrs, "residualPadMW": 0.0, "failReason": "",
                    "supplyLines": in_lines,
                }
            return {
                "kind": "unmeasurable", "agg": None, "isCurrentMva": False,
                "dualEndDivergent": False, "endDiffP95MW": 0.0,
                "colLabel": "", "altSwitchHours": alt_hrs, "residualPadMW": 0.0,
                "failReason": "複数流入線合算で欠測率5%超", "incompleteCode": "incomplete",
                "supplyLines": in_lines,
            }
        else:
            # 流入線が1本でも欠けたら合算不能（UNKNOWN）
            return {
                "kind": "unmeasurable", "agg": None, "isCurrentMva": False,
                "dualEndDivergent": False, "endDiffP95MW": 0.0,
                "colLabel": "", "altSwitchHours": 0, "residualPadMW": 0.0,
                "failReason": any_inc_reason, "incompleteCode": any_inc_code or "incomplete",
                "supplyLines": in_lines,
            }

    # 4) 22/6.6kV・33/6.6kV の親変圧器（77/22kV・77/33kV）実績参照
    ptr = tp.get("parent_upper_tr")
    if ptr and ptr.get("v2_kv") == rec["v1_kv"]:
        tst = tr_actual.get((ptr["sub_no"], ptr["v1_kv"], ptr["v2_kv"])) or tr_actual.get((ptr["sub_no"], "", ""))
        if tst and tst.get("isComplete") and tst.get("_hourly") is not None:
            agg = aggregate_signed_hourly(tst["_months"], tst["_hours"], tst["_hourly"], scale=1.0, phys_limit_mw=6000.0)
            if agg:
                return {
                    "kind": "parent_tr_upper", "agg": agg, "isCurrentMva": False,
                    "dualEndDivergent": False, "endDiffP95MW": 0.0,
                    "colLabel": f"[親変圧器実績] {tst['colLabel']}",
                    "altSwitchHours": 0, "residualPadMW": 0.0, "failReason": "",
                    "parentTrRec": ptr, "supplyLines": [],
                }

    return {
        "kind": "unmeasurable", "agg": None, "isCurrentMva": False,
        "dualEndDivergent": False, "endDiffP95MW": 0.0,
        "colLabel": "", "altSwitchHours": 0, "residualPadMW": 0.0,
        "failReason": f"{rec['volt']}送電線・親変圧器の実績紐付なし",
        "incompleteCode": "no_actual_data",
        "supplyLines": [],
    }


def _has_alternate_upstream_route(
    start_sno: str,
    start_v1: str,
    blocked_line_no: str,
    blocked_tr_no: str,
    local_lines: list,
    upper_by_no: dict,
) -> bool:
    """
    Claude v2.0.2 #3: blocked_line_no（または blocked_tr_no）を除外した同電圧無向グラフで、
    start_sno から別の上位変圧器（v2_kv == start_v1）へ到達できる迂回ルート（ループ系統）が存在するか判定。
    True = ループ系統（別ルートあり） / False = 1本道（必須ボトルネック）
    """
    adj = defaultdict(set)
    for ln in local_lines:
        if ln.get("volt_kv") != start_v1:
            continue
        if blocked_line_no and ln.get("line_no") == blocked_line_no:
            continue
        s_id, d_id = ln.get("src_id") or "", ln.get("dst_id") or ""
        if s_id and d_id:
            adj[s_id].add(d_id)
            adj[d_id].add(s_id)
            # 支線元(src_idが別送電線No)の場合、分岐元送電線の両端へ接続
    # 分岐元送電線経由のエッジも無向接続として補完
    lmap = {ln["line_no"]: ln for ln in local_lines if ln.get("volt_kv") == start_v1}
    for ln in local_lines:
        if ln.get("volt_kv") != start_v1 or (blocked_line_no and ln.get("line_no") == blocked_line_no):
            continue
        s_id, d_id = ln.get("src_id") or "", ln.get("dst_id") or ""
        if s_id in lmap and (not blocked_line_no or s_id != blocked_line_no) and d_id:
            pln = lmap[s_id]
            for ep in (pln.get("src_id"), pln.get("dst_id")):
                if ep:
                    adj[ep].add(d_id)
                    adj[d_id].add(ep)

    source_nodes = {
        sno for sno, ulist in upper_by_no.items()
        if sno != blocked_tr_no and any(u.get("v2_kv") == start_v1 for u in ulist)
    }
    if not source_nodes:
        return False

    vis = {start_sno}
    if blocked_tr_no:
        vis.add(blocked_tr_no)
    q = deque([start_sno])
    while q:
        u = q.popleft()
        if u in source_nodes and u != start_sno:
            return True
        if u in source_nodes and u == start_sno and u != blocked_tr_no:
            return True
        for nxt in adj.get(u, ()):
            if nxt not in vis:
                vis.add(nxt)
                q.append(nxt)
    return False


def evaluate_upstream_chain(
    rec: dict,
    tp: dict,
    line_actual_by_no: dict,
    tr_actual: dict,
    local_lines: list = None,
    upper_by_no: dict = None,
) -> dict:
    """
    全上流ホップ（77kV送電線・77/22,33kV変圧器・154/77,275/77kV変圧器・154kV線）の
    実績逼迫度・77kV送電線N-1・残り+2.1MVA枠数・ループ迂回有無・ぎりぎり帯を統一式で判定する。
    ※ 154kv_less_line.csv の運用容量は2回線以上で既にN-1(1回線定格)のため二重割りしない。
    ※ N-1非必須モードでは2回線送電線の定格(rated)で再評価する（Claude #2）。
    """
    sno = rec["sub_no"]
    v1 = rec["v1_kv"]
    llist = local_lines or []
    umap = upper_by_no or {}
    hops = []
    # 1) 経路上の送電線すべて（供給線含む）
    seen_l = set()
    for ln in list(tp.get("all_in_lines") or []) + list(tp.get("path_lines") or []):
        if not ln or ln["line_no"] in seen_l:
            continue
        seen_l.add(ln["line_no"])
        op = float(ln.get("op_cap") or 0.0)
        rated = float(ln.get("rated") or op)
        if op <= 0:
            continue
        lm = resolve_line_total_magnitude(ln, line_actual_by_no)
        if not lm:
            continue
        pk = lm["peakMW"]
        # 基幹線(154kV以上)でCSVが複数回線束ねており peak > op_cap*1.5 のように定義不整合な列は誤爆防止のためスキップ
        if ln.get("is_trunk") and pk > op * 1.50:
            continue
        util = round((pk / op) * 100.0, 1)
        rem = round(op - pk, 2)
        deficit = round((pk + DC_LOAD_MVA) - op, 2)
        # ぎりぎり帯（Claude #1）: 現状はop未満（rem>0）だが+2.1MVA足すと1.0MW未満だけ不足する境界
        is_borderline = (rem > 0.0) and (0.0 < deficit < 1.0)
        # 真の逼迫（N-1必須）: 既に満杯(rem<=0)、または不足>=1.0MW、または負荷率>=92%かつ残余<5MW
        congested_raw = (pk + DC_LOAD_MVA > op) or (util >= 92.0 and rem < 5.0)
        congested_hard = congested_raw and not is_borderline
        # N-1非必須モード（Claude #2）: 2回線以上は2回線合計定格(rated)で評価
        cap_non1 = rated if (int(ln.get("circuits") or 1) >= 2 and rated > op) else op
        congested_non1 = (pk + DC_LOAD_MVA > cap_non1)
        line_n1_ok = (pk + DC_LOAD_MVA <= op * 0.95)
        is_loop = False
        if congested_hard and llist and umap and not ln.get("is_trunk"):
            is_loop = _has_alternate_upstream_route(sno, v1, ln["line_no"], "", llist, umap)
        hops.append({
            "type": "line",
            "id": ln["line_no"],
            "name": f"{ln['line_name']}({ln['line_no']} {ln['volt_kv']}kV {ln['circuits']}回線)",
            "peakMW": round(pk, 2),
            "opCapMW": round(op, 1),
            "ratedCapMW": round(rated, 1),
            "utilPct": util,
            "remMW": rem,
            "n1FirmMW": round(op, 1),
            "n1RemMW": rem,
            "congested": congested_hard,
            "congestedBorderline": is_borderline,
            "congestedLoop": is_loop,
            "congestedNoN1": congested_non1,
            "lineN1Ok": line_n1_ok,
            "lineOverOpCap": pk > op,
            "isSupplyLine": ln["line_no"] in {x["line_no"] for x in (tp.get("all_in_lines") or [])},
        })

    # 2) 上流変圧器すべて（77/22, 77/33, 154/77, 275/77）
    seen_t = set()
    for tr in (tp.get("upstream_trs") or []):
        tk = (tr["sub_no"], tr["v1_kv"], tr["v2_kv"])
        if tk in seen_t:
            continue
        seen_t.add(tk)
        if parse_num(tr.get("v1_kv"), 0) >= 500:
            continue
        op = float(tr.get("op_cap") or 0.0)
        rated = float(tr.get("rated") or op)
        bank = int(tr.get("bank") or 1)
        if op <= 0:
            continue
        tst = tr_actual.get(tk) or tr_actual.get((tr["sub_no"], "", ""))
        if not tst or not tst.get("isComplete"):
            continue
        pk = float(tst["peakForwardMW"] or 0.0)
        util = round((pk / op) * 100.0, 1)
        rem = round(op - pk, 2)
        deficit = round((pk + DC_LOAD_MVA) - op, 2)
        is_borderline = (rem > 0.0) and (0.0 < deficit < 1.0)
        congested_raw = (pk + DC_LOAD_MVA > op) or (util >= 90.0 and rem < 5.0)
        congested_hard = congested_raw and not is_borderline
        cap_non1 = rated if rated > op else op
        congested_non1 = (pk + DC_LOAD_MVA > cap_non1)
        is_loop = False
        if congested_hard and llist and umap and tr.get("v2_kv") == v1:
            is_loop = _has_alternate_upstream_route(sno, v1, "", tr["sub_no"], llist, umap)
        hops.append({
            "type": "transformer",
            "id": tr["sub_no"],
            "name": f"{tr['raw_name']}({tr['sub_no']} {tr['volt']} {bank}B)",
            "peakMW": round(pk, 2),
            "opCapMW": round(op, 1),
            "ratedCapMW": round(rated, 1),
            "utilPct": util,
            "remMW": rem,
            "n1FirmMW": round(op, 1),
            "n1RemMW": rem,
            "congested": congested_hard,
            "congestedBorderline": is_borderline,
            "congestedLoop": is_loop,
            "congestedNoN1": congested_non1,
            "lineN1Ok": True,
            "lineOverOpCap": False,
            "isSupplyLine": False,
        })

    if not hops:
        return {
            "hops": [],
            "measuredCount": 0,
            "congested": False,
            "congestedRadial": False,
            "congestedLoopOnly": False,
            "congestedBorderlineOnly": False,
            "congestedNoN1": False,
            "anyLineOverOpCap": False,
            "supplyLineN1Failed": False,
            "supplyLineN1Ok": None,
            "hasHeadroom": False,
            "maxUtilPct": None,
            "minRemMW": None,
            "remainingSlots": None,
            "bottleneckName": "",
            "congestedReason": "",
        }

    worst_rem_hop = min(hops, key=lambda h: h["remMW"])
    worst_util_hop = max(hops, key=lambda h: h["utilPct"])
    eff_min_rem = min(h["remMW"] for h in hops)
    radial_congested_hops = [h for h in hops if h["congested"] and not h["congestedLoop"]]
    loop_congested_hops = [h for h in hops if h["congested"] and h["congestedLoop"]]
    borderline_hops = [h for h in hops if h["congestedBorderline"]]
    non1_congested_hops = [h for h in hops if h["congestedNoN1"] and not h["congestedLoop"]]
    any_line_over = any(h["lineOverOpCap"] for h in hops)
    supply_lines = [h for h in hops if h["isSupplyLine"]]
    supply_line_n1_failed = any(not h["lineN1Ok"] for h in supply_lines)
    supply_line_n1_ok = (not supply_line_n1_failed) if supply_lines else None
    has_headroom = (
        (not radial_congested_hops)
        and (not loop_congested_hops)
        and (not borderline_hops)
        and (not any_line_over)
        and (worst_util_hop["utilPct"] < 70.0)
        and (eff_min_rem >= 5.0)
    )
    first_c = (radial_congested_hops or loop_congested_hops or borderline_hops or [None])[0]

    return {
        "hops": hops,
        "measuredCount": len(hops),
        "congested": bool(radial_congested_hops),
        "congestedRadial": bool(radial_congested_hops),
        "congestedLoopOnly": (not radial_congested_hops) and bool(loop_congested_hops),
        "congestedBorderlineOnly": (not radial_congested_hops) and (not loop_congested_hops) and bool(borderline_hops),
        "congestedNoN1": bool(non1_congested_hops),
        "anyLineOverOpCap": any_line_over,
        "supplyLineN1Failed": supply_line_n1_failed,
        "supplyLineN1Ok": supply_line_n1_ok,
        "hasHeadroom": has_headroom,
        "maxUtilPct": worst_util_hop["utilPct"],
        "minRemMW": round(eff_min_rem, 2),
        "remainingSlots": max(0, int(eff_min_rem // DC_LOAD_MVA)),
        "bottleneckName": worst_rem_hop["name"],
        "congestedReason": f"{first_c['name']} 負荷{first_c['utilPct']}%/残{first_c['remMW']}MW" if first_c else "",
    }


def load_manual_overlays() -> dict:
    if not MANUAL_OVERLAYS_CSV.exists():
        return {}
    try:
        txt = decode_bytes(MANUAL_OVERLAYS_CSV.read_bytes()).strip()
        if not txt:
            return {}
        overlays, cnt = {}, 0
        for row in csv.DictReader(io.StringIO(txt)):
            nr = {str(k or "").strip().lower(): str(v or "").strip() for k, v in row.items()}
            pref_r, sub_r = nr.get("prefecture", ""), nr.get("substation_name", "")
            sub_no = normalize_kepco_id(nr.get("substation_no", ""))
            if (not pref_r and not sub_no) or pref_r.startswith("#"):
                continue
            wz = nr.get("welcome_zone_status", "unknown").lower()
            rec = {
                "welcomeZoneStatus": wz if wz in ("early", "conditional", "tight", "unknown") else "unknown",
                "expansionPlanNote": nr.get("expansion_plan_note", ""),
                "competingBessCount": max(0, int(parse_num(nr.get("competing_bess_count", "0"), 0))),
                "competingDcNote": nr.get("competing_dc_note", ""),
                "manualPenaltyNote": nr.get("manual_penalty_note", ""),
            }
            if sub_no:
                overlays[("NO", sub_no)] = rec
            if pref_r and sub_r:
                overlays[(pref_r, nfkc(sub_r))] = rec
            cnt += 1
        if cnt:
            print(f"[INFO] 手動オーバーレイCSV読込: {cnt}件 ({MANUAL_OVERLAYS_CSV})")
        return overlays
    except Exception as e:
        print(f"  [WARN] 手動オーバーレイCSV読込警告: {e}")
        return {}


def ingest_all_kepco(use_cache: bool = False, include_trend: bool = True) -> dict:
    """関西電力送配電の全公開CSVを取得・厳格解析・トポロジー結合して返すメインエントリ"""
    t0 = time.time()
    links = discover_kepco_links(skip_network=use_cache)
    cap_urls = links["capacity"]

    print("[INFO] 関西電力送配電 空容量CSV取得中...")
    b_lt = fetch_or_read_csv_bytes(cap_urls["less_trans"], "154kv_less_trans.csv", use_cache=use_cache)
    b_ll = fetch_or_read_csv_bytes(cap_urls["less_line"], "154kv_less_line.csv", use_cache=use_cache)
    b_mt = fetch_or_read_csv_bytes(cap_urls["more_trans"], "154kv_more_trans.csv", use_cache=use_cache)
    b_ml = fetch_or_read_csv_bytes(cap_urls["more_line"], "154kv_more_line.csv", use_cache=use_cache)

    dist_rows, less_upper_rows, cap_update_note = parse_kepco_trans_csv(b_lt, is_trunk=False)
    _, more_upper_rows, _ = parse_kepco_trans_csv(b_mt, is_trunk=True)
    local_lines = parse_kepco_line_csv(b_ll, is_trunk=False)
    trunk_lines = parse_kepco_line_csv(b_ml, is_trunk=True)
    upper_rows = less_upper_rows + more_upper_rows

    print(
        f"[INFO] 空容量CSV解析完了 ({cap_update_note}): "
        f"6.6kV配電用変電所={len(dist_rows)}件 / 上位変圧器={len(upper_rows)}件 / "
        f"ローカル送電線={len(local_lines)}本 / 基幹送電線={len(trunk_lines)}本"
    )

    topo = build_kepco_topology(dist_rows, upper_rows, local_lines, trunk_lines)
    lines_by_no = topo["lines_by_no"]

    ll_meta = links["actual_local_line"][0]
    lt_meta = links["actual_local_tr"][0]
    kl_meta = links["actual_kikan_line"][0]
    kt_meta = links["actual_kikan_tr"][0]

    print(f"[INFO] 8,760h潮流実績CSV取得・厳格合算解析中 ({ll_meta['year']}年度)...")
    b_act_ll = fetch_or_read_csv_bytes(ll_meta["url"], ll_meta["filename"], use_cache=use_cache, timeout=150)
    b_act_lt = fetch_or_read_csv_bytes(lt_meta["url"], lt_meta["filename"], use_cache=use_cache, timeout=120)
    b_act_kl = fetch_or_read_csv_bytes(kl_meta["url"], kl_meta["filename"], use_cache=use_cache, timeout=120)
    b_act_kt = fetch_or_read_csv_bytes(kt_meta["url"], kt_meta["filename"], use_cache=use_cache, timeout=120)

    act_local_line = _parse_line_actual_csv(b_act_ll, is_trunk=False, lines_by_no=lines_by_no)
    act_kikan_line = _parse_line_actual_csv(b_act_kl, is_trunk=True, lines_by_no=lines_by_no)
    act_local_tr = _parse_tr_actual_csv(b_act_lt, is_trunk=False)
    act_kikan_tr = _parse_tr_actual_csv(b_act_kt, is_trunk=True)

    line_actual_by_no = {}
    for src_d in (act_kikan_line["by_line_no"], act_local_line["by_line_no"]):
        for k, v in src_d.items():
            line_actual_by_no.setdefault(k, []).extend(v)

    tr_actual = {}
    tr_actual.update(act_kikan_tr)
    tr_actual.update(act_local_tr)

    trend_info = compute_multiyear_line_trend(links, lines_by_no=lines_by_no, use_cache=use_cache) if include_trend else {}

    comp_local = sum(1 for v in act_local_line["by_line_no"].values() for e in v if e.get("isComplete"))
    incomp_local = sum(1 for v in act_local_line["by_line_no"].values() for e in v if not e.get("isComplete"))
    meta = {
        "capacityUpdateNote": cap_update_note,
        "actualFlowYear": ll_meta["year"],
        "localLineSeriesComplete": comp_local,
        "localLineSeriesIncomplete": incomp_local,
        "kikanLineSeries": sum(len(v) for v in act_kikan_line["by_line_no"].values()),
        "localTrSeries": len(act_local_tr) // 2,
        "kikanTrSeries": len(act_kikan_tr) // 2,
        "trendBaseYear": trend_info.get("baseYear"),
        "elapsedSec": round(time.time() - t0, 1),
    }
    print(
        f"[INFO] 8,760h潮流実績 厳格解析完了 ({meta['elapsedSec']}秒): "
        f"ローカル線計測端 完全={comp_local} / 不完全隔離={incomp_local} / "
        f"ローカル変圧器={meta['localTrSeries']}件 / 基幹変圧器={meta['kikanTrSeries']}件"
    )
    return {
        "dist_rows": dist_rows,
        "upper_rows": upper_rows,
        "local_lines": local_lines,
        "trunk_lines": trunk_lines,
        "topo": topo,
        "line_actual_by_no": line_actual_by_no,
        "line_actual_by_dst": act_local_line["by_dst_station"],
        "tr_actual": tr_actual,
        "trend": trend_info,
        "meta": meta,
        "links": links,
    }


if __name__ == "__main__":
    res = ingest_all_kepco(use_cache=True, include_trend=False)
    topo_map = res["topo"]["by_dist_key"]
    l_act = res["line_actual_by_no"]
    t_act = res["tr_actual"]
    names = res["topo"]["all_sub_names"]
    cnt = defaultdict(int)
    for r in res["dist_rows"]:
        key = (r["sub_no"], r["v1_kv"], r["v2_kv"])
        tp = topo_map.get(key, {})
        ev = evaluate_dist_flow_strict(r, tp, l_act, t_act, names)
        cnt[ev["kind"]] += 1
    print("[SELF-TEST v2.0] 6.6kV配電用変電所の厳格潮流評価内訳:", dict(cnt))
