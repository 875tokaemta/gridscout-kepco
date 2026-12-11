#!/usr/bin/env python3
"""
関西電力送配電（KEPCO）公式データ自動取得・有向トポロジーグラフ復元・8,760h潮流実績解析エンジン
- 空容量CSV 5種（154kV未満/以上 変圧器・送電線・フェンス）を自動取得
- 送電線CSVの「潮流正方向（例: 北R→北V, BD→北A）」から変電所Noベースの有向系統グラフを復元
- 8,760h潮流実績CSV 4種（ローカル送電線・ローカル変圧器・基幹送電線・基幹変圧器）を解析し、
  各6.6kV配電用変電所へ「専用引込線(実測) / 共有ローカル線 / 直上変圧器」の階層で紐付け
"""
from array import array
import csv
import io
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
    """変電所No・送電線Noの正規化（全角英数→半角、空白除去、例: '北Ｑ' -> '北Q', 'Ａ' -> 'A'）"""
    t = re.sub(r"[\s　]+", "", nfkc(s)).strip()
    if t in ("", "-", "－", "ー", "―"):
        return ""
    return t


def extract_branch_prefix(sub_no: str) -> str:
    """変電所Noから関電支社・工務所エリア頭文字（北/南/京/神/姫/奈/滋/和）を抽出"""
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


def discover_kepco_links() -> dict:
    """関西電力送配電 情報公開ページから最新の空容量CSV・潮流実績CSVリンクを自動検出"""
    links = {
        "capacity": dict(KEPCO_CAPACITY_URLS),
        "actual_local_line": [],
        "actual_local_tr": [],
        "actual_kikan_line": [],
        "actual_kikan_tr": [],
    }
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

    # フォールバック既定（万一スクレイピング失敗時）
    if not links["actual_local_line"]:
        links["actual_local_line"] = [{"url": "https://www.kansai-td.co.jp/consignment/disclosure/csv/jisseki_local_line_2025_06.csv", "filename": "jisseki_local_line_2025_06.csv", "year": 2025}]
    if not links["actual_local_tr"]:
        links["actual_local_tr"] = [{"url": "https://www.kansai-td.co.jp/consignment/disclosure/csv/01_chouryu_Tr_2025.csv", "filename": "01_chouryu_Tr_2025.csv", "year": 2025}]
    if not links["actual_kikan_line"]:
        links["actual_kikan_line"] = [{"url": "https://www.kansai-td.co.jp/consignment/disclosure/csv/jisseki_kikan_line_2025_06.csv", "filename": "jisseki_kikan_line_2025_06.csv", "year": 2025}]
    if not links["actual_kikan_tr"]:
        links["actual_kikan_tr"] = [{"url": "https://www.kansai-td.co.jp/consignment/disclosure/csv/01_chouryu_Tr_2025_154more.csv", "filename": "01_chouryu_Tr_2025_154more.csv", "year": 2025}]
    return links


def aggregate_signed_hourly(months, hours, signed_vals, scale: float = 1.0, phys_limit_mw=None):
    """符号確定済み8,760h配列を物理上限ガード(|v|<=phys_limit_mw)でクリーン集計"""
    fwd, rev, ev, summer, winter = [], [], [], [], []
    m_fwd, m_rev, m_sum, m_cnt = [0.0] * 12, [0.0] * 12, [0.0] * 12, [0] * 12
    sum_day_max = win_night_max = sh_rev_max = out_max = 0.0
    sh_rev_hrs = out_cnt = 0
    clean = array("f")
    total_cnt = len(signed_vals)

    for i in range(total_cnt):
        m, h, v = months[i], hours[i], float(signed_vals[i]) * scale
        av = abs(v)
        if phys_limit_mw is not None and av > phys_limit_mw:
            out_cnt += 1
            out_max = max(out_max, av)
            continue
        clean.append(v)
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

    if len(clean) < 24 or (not fwd and not rev):
        return None
    fs = sorted(fwd) if fwd else [0.0]
    nf = len(fs)
    p99 = fs[min(nf - 1, int(nf * 0.99))] if nf > 50 else fs[-1]
    p95 = fs[min(nf - 1, int(nf * 0.95))] if nf > 20 else fs[-1]
    es = sorted(ev) if ev else fs
    ne = len(es)
    ev_p99 = es[min(ne - 1, int(ne * 0.99))] if ne > 30 else es[-1]
    peak_rev = max(rev) if rev else 0.0
    sh_pks = [m_fwd[i] for i in (3, 4, 9, 10) if m_fwd[i] > 0.1]
    stress = round(min(1.60, max(1.00, p99 / (sum(sh_pks) / len(sh_pks)))), 2) if (len(sh_pks) >= 2 and p99 > 0) else 1.15
    prof = (
        "day_summer"
        if (sum_day_max > win_night_max * 1.12 and sum_day_max > 0)
        else ("night_winter" if (win_night_max > sum_day_max * 1.12 and win_night_max > 0) else "balanced")
    )

    return {
        "hours": len(clean), "totalRawHours": total_cnt, "outlierCount": out_cnt, "outlierMaxAbsMW": round(out_max, 2),
        "peakForwardMW": round(fs[-1], 2), "p99ForwardMW": round(p99, 2), "p95ForwardMW": round(p95, 2), "p50ForwardMW": round(fs[nf // 2], 2),
        "eveningPeakMW": round(es[-1], 2), "eveningP99MW": round(ev_p99, 2), "peakReverseMW": round(peak_rev, 2),
        "seasonalStress": stress, "peakProfile": prof, "reverseHeavy": peak_rev >= max(1.0, p99 * 0.65),
        "monthlyForwardMax": [round(x, 2) for x in m_fwd], "monthlyReverseMax": [round(x, 2) for x in m_rev],
        "monthlyAvgMW": [round(m_sum[i] / m_cnt[i], 2) if m_cnt[i] else 0.0 for i in range(12)],
        "seasonalSummary": {
            "summerPeakMW": round(max(summer), 2) if summer else 0.0, "summerAvgMW": round(sum(summer) / len(summer), 2) if summer else 0.0,
            "winterPeakMW": round(max(winter), 2) if winter else 0.0, "winterAvgMW": round(sum(winter) / len(winter), 2) if winter else 0.0,
            "shoulderDayMaxReverseMW": round(sh_rev_max, 2), "shoulderDayReverseHours": sh_rev_hrs,
        },
        "cleanHourly": clean,
    }


def _summarize_kepco_series(months: array, hours: array, raw_vals: array, col_label: str, *, is_current_mva: bool = False, force_sign: float = None):
    if len(raw_vals) < 24:
        return None
    if is_current_mva:
        # 潮流正方向「＊」（電流値ベースMVA）は符号特定不可のため絶対値×力率0.95で順潮流扱い
        svals = array("f", (abs(v) * 0.95 for v in raw_vals))
        sign = 1.0
    else:
        if force_sign is not None:
            sign = float(force_sign)
        else:
            nv = [raw_vals[i] for i in range(len(raw_vals)) if 19 <= hours[i] <= 22]
            if not nv:
                nv = [raw_vals[i] for i in range(len(raw_vals)) if hours[i] >= 19 or hours[i] <= 4]
            sign = -1.0 if (nv and sorted(nv)[len(nv) // 2] < -0.05) else 1.0
        svals = array("f", (v * sign for v in raw_vals))

    agg = aggregate_signed_hourly(months, hours, svals, scale=1.0, phys_limit_mw=6000.0)
    if not agg:
        return None
    agg.pop("cleanHourly", None)
    return {
        **agg,
        "colLabel": nfkc(col_label),
        "signDetected": "MVA" if is_current_mva else ("+" if sign > 0 else "-"),
        "isCurrentMva": is_current_mva,
        "_months": months,
        "_hours": hours,
        "_hourly": svals,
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
    update_note = ""
    if rows and rows[0]:
        update_note = nfkc(rows[0][0]).strip()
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
    """154kv_less_line.csv / 154kv_more_line.csv をパース（潮流正方向の有向エッジ含む）"""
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
    """01_chouryu_Tr_2025.csv / 01_chouryu_Tr_2025_154more.csv を高速パース"""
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
        # AI-1 / AI-2 のようなバンク枝番を保持しつつ基本Noも記録
        base_no = re.sub(r"-\d+$", "", sno)
        sname = nfkc(get_cell(name_row, c)) if name_row else ""
        v1 = nfkc(get_cell(v1_row, c)) if v1_row else ""
        v2 = nfkc(get_cell(v2_row, c)) if v2_row else ""
        col_meta[c] = {"sub_no": sno, "base_no": base_no, "name": sname, "v1": v1, "v2": v2}

    months = array("B")
    hours = array("B")
    col_vals = {c: array("f") for c in col_meta}
    col_valid_idx = {c: array("I") for c in col_meta}

    for r in rows[data_start:]:
        if not r:
            continue
        m_dt = DATE_TIME_RE.match(nfkc(get_cell(r, 0)))
        if not m_dt:
            continue
        row_idx = len(months)
        months.append(min(12, max(1, int(m_dt.group(2)))))
        hours.append(min(23, max(0, int(m_dt.group(4) or 0))))
        rlen = len(r)
        for c in col_meta:
            if c < rlen:
                s = r[c].strip()
                if s and s not in ("-", "－", "ー", "―"):
                    try:
                        col_vals[c].append(float(s))
                        col_valid_idx[c].append(row_idx)
                    except ValueError:
                        pass

    # 同一 (base_no, v1, v2) が複数列（例: AI-1, AI-2）に分かれている場合は合算も生成
    grouped_cols = defaultdict(list)
    for c, meta in col_meta.items():
        grouped_cols[(meta["base_no"], meta["v1"], meta["v2"])].append(c)

    out = {}
    for (base_no, v1, v2), clist in grouped_cols.items():
        meta0 = col_meta[clist[0]]
        if len(clist) == 1:
            c = clist[0]
            idxs = col_valid_idx[c]
            ms = array("B", (months[i] for i in idxs))
            hs = array("B", (hours[i] for i in idxs))
            vs = col_vals[c]
            lbl = f"{base_no} {meta0['name']} ({v1}/{v2}kV)"
        else:
            # 複数バンク枝番の同時刻合算
            row_sum = defaultdict(float)
            row_cnt = defaultdict(int)
            for c in clist:
                idxs = col_valid_idx[c]
                vals = col_vals[c]
                for k in range(len(idxs)):
                    ri = idxs[k]
                    row_sum[ri] += vals[k]
                    row_cnt[ri] += 1
            valid_ris = sorted(ri for ri, cnt in row_cnt.items() if cnt == len(clist))
            ms = array("B", (months[i] for i in valid_ris))
            hs = array("B", (hours[i] for i in valid_ris))
            vs = array("f", (row_sum[i] for i in valid_ris))
            lbl = f"{base_no} {meta0['name']} ({v1}/{v2}kV 合算{len(clist)}列)"

        # 関電変圧器実績は「高電圧側→低電圧側が正」と公式明記されているため force_sign=+1.0
        st = _summarize_kepco_series(ms, hs, vs, lbl, is_current_mva=False, force_sign=1.0)
        if st:
            st.update({"sub_no": base_no, "name": meta0["name"], "v1_kv": v1, "v2_kv": v2, "is_trunk": is_trunk})
            out[(base_no, v1, v2)] = st
            # 電圧省略キーも代表登録（より低い二次電圧＝配電に近い方を優先）
            prev = out.get((base_no, "", ""))
            if not prev or parse_num(v2, 999) < parse_num(prev.get("v2_kv"), 999):
                out[(base_no, "", "")] = st
    return out


def _parse_line_actual_csv(raw_bytes: bytes, is_trunk: bool) -> dict:
    """jisseki_local_line / jisseki_kikan_line の8,760h CSVを高速パース"""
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
        return {"by_line_no": {}, "by_station_name": {}}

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
        # 潮流正方向から受信側変電所名を抽出（例: '北3→小野原変電所' -> '小野原'）
        dst_station = ""
        src_station = ""
        if dir_str and not is_mva:
            pts = ARROW_RE.split(dir_str.replace("\n", " "))
            if len(pts) >= 2:
                src_station = pts[0].strip()
                dst_station = pts[-1].strip()
        col_meta[c] = {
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
    col_valid_idx = {c: array("I") for c in col_meta}

    for r in rows[data_start:]:
        if not r:
            continue
        m_dt = DATE_TIME_RE.match(nfkc(get_cell(r, 0)))
        if not m_dt:
            continue
        row_idx = len(months)
        months.append(min(12, max(1, int(m_dt.group(2)))))
        hours.append(min(23, max(0, int(m_dt.group(4) or 0))))
        rlen = len(r)
        for c in col_meta:
            if c < rlen:
                s = r[c].strip()
                if s and s not in ("-", "－", "ー", "―"):
                    try:
                        col_vals[c].append(float(s))
                        col_valid_idx[c].append(row_idx)
                    except ValueError:
                        pass

    by_line_no = defaultdict(list)
    by_dst_station = defaultdict(list)

    for c, meta in col_meta.items():
        idxs = col_valid_idx[c]
        if len(idxs) < 24:
            continue
        ms = array("B", (months[i] for i in idxs))
        hs = array("B", (hours[i] for i in idxs))
        vs = col_vals[c]
        lbl = f"{meta['raw_no']} {meta['line_name']} ({meta['volt']}kV {meta['cir']})"
        st = _summarize_kepco_series(ms, hs, vs, lbl, is_current_mva=meta["is_mva"])
        if not st:
            continue
        st.update({
            "line_no": meta["line_no"],
            "raw_no": meta["raw_no"],
            "st_hint": meta["st_hint"],
            "line_name": meta["line_name"],
            "volt_kv": meta["volt"],
            "dir_str": meta["dir_str"],
            "src_station": meta["src_station"],
            "dst_station": meta["dst_station"],
            "is_trunk": is_trunk,
        })
        by_line_no[meta["line_no"]].append(st)
        if meta["dst_station"]:
            clean_dst = re.sub(r"(?:変電所|開閉所|発電所|\(.*?\))$", "", meta["dst_station"]).strip()
            if clean_dst:
                by_dst_station[clean_dst].append(st)
        if meta["st_hint"]:
            by_dst_station[meta["st_hint"]].append(st)

    return {"by_line_no": dict(by_line_no), "by_dst_station": dict(by_dst_station)}


def compute_multiyear_line_trend(links: dict, use_cache: bool = False) -> dict:
    """過去年度（最古2022 vs 最新2025等）のローカル送電線p99比較で負荷急増トレンドを検知"""
    hist = links.get("actual_local_line") or []
    if len(hist) < 2:
        return {}
    # 最新と3年前の2点比較で通信量を最小化
    oldest = hist[-1]
    if oldest["year"] >= hist[0]["year"]:
        return {}
    try:
        print(f"[INFO] 複数年トレンド比較用 過去ローカル送電線取得 ({oldest['year']}年): {oldest['filename']}")
        raw_old = fetch_or_read_csv_bytes(oldest["url"], oldest["filename"], use_cache=use_cache, timeout=120)
        parsed_old = _parse_line_actual_csv(raw_old, is_trunk=False)
        old_p99 = {}
        for lno, slist in parsed_old["by_line_no"].items():
            # 各送電線の最大p99を代表値として記録
            old_p99[lno] = max(s["p99ForwardMW"] for s in slist)
        return {"baseYear": oldest["year"], "p99ByLineNo": old_p99}
    except Exception as e:
        print(f"  [WARN] 過去年度トレンド比較スキップ: {e}")
        return {}


def build_kepco_topology(dist_rows: list, upper_rows: list, local_lines: list, trunk_lines: list) -> dict:
    """
    変電所No・送電線Noベースの有向トポロジーグラフを構築し、
    各6.6kV配電用変電所の「直近引込送電線・専用/共有判定・直上変圧器・上位系統パス・兄弟グループ」を復元する。
    """
    # 全変電所No -> レコード群（同一Noに 77/6.6 と 77/22 がある場合を区別）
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

    # 全送電線辞書＆隣接グラフ
    lines_by_no = {}
    # incident_lines[sub_no] = list of (line_rec, role 'dst'|'src', peer_id)
    incident_lines = defaultdict(list)
    # 枝分かれ線（北1→北A のように src_id が別送電線Noになっているケース）も記録
    branch_parent_line = {}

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

    # 各送電線が「どの6.6kV変電所群を供給しているか」をカウント
    # 末端専用線判定の厳格化: 送電線の両端のうち、下流側（dst_id）にある6.6kV変電所と、
    # その下流ノードからさらに先に伸びる別送電線（中継ノード）の有無を調べる
    line_to_dist_subs = defaultdict(set)
    for sno in dist_by_no:
        for ln, role, peer in incident_lines.get(sno, []):
            line_to_dist_subs[ln["line_no"]].add(sno)

    # 各変電所Noの「下流への送出線本数」（中継変電所かどうか）
    outgoing_lines_by_no = defaultdict(list)
    for ln in local_lines:
        if ln["src_id"]:
            outgoing_lines_by_no[ln["src_id"]].append(ln)

    topo_by_dist_key = {}
    for rec in dist_rows:
        sno = rec["sub_no"]
        v1 = rec["v1_kv"]
        key = (sno, v1, rec["v2_kv"])

        # 同一電圧(一次kV)で接続する送電線を優先抽出
        inc_all = incident_lines.get(sno, [])
        inc_same_v = [x for x in inc_all if x[0]["volt_kv"] == v1]
        inc = inc_same_v if inc_same_v else inc_all

        # 流入（dst）を優先、なければ流出（src）も含める
        in_lines = [x for x in inc if x[1] == "dst"]
        cand_lines = in_lines if in_lines else inc

        # 同一構内に上位変圧器（77/22kV, 77/33kV等）があるか？
        co_located_upper = [u for u in upper_by_no.get(sno, []) if u["v1_kv"] == v1]
        has_co_upper = bool(co_located_upper)

        # この変電所がさらに他の送電線の中継点（src）になっているか？
        same_v_out = [ln for ln in outgoing_lines_by_no.get(sno, []) if ln["volt_kv"] == v1]
        is_transit_node = len(same_v_out) > 0

        # 専用引込線（放射状末端）候補の判定
        # 条件: 1) この変電所への流入線が1本（または並列2回線1系統）
        #       2) その送電線のもう一方の端が配電用変電所のみでない（上流から来ている）
        #       3) この変電所自体が中継点でない（さらに先の変電所へ同じ電圧で送出していない）
        #       4) その送電線に紐づく6.6kV変電所がこの1箇所だけ（または支線として独立）
        dedicated_line = None
        if len(in_lines) == 1 and not is_transit_node:
            ln0, _, peer0 = in_lines[0]
            # この送電線にぶら下がる他の中継支線（branch_parent_line == ln0）がないことも確認
            has_child_branch = any(p == ln0["line_no"] for p in branch_parent_line.values())
            other_dist_on_line = line_to_dist_subs[ln0["line_no"]] - {sno}
            if not has_child_branch and not other_dist_on_line:
                dedicated_line = ln0

        # 上流BFS探索（最大5ホップ）で親変圧器（77/22, 77/33, 154/77, 275/77等）と経路を復元
        visited_nodes = {sno}
        visited_lines = set()
        queue = deque()
        for ln, role, peer in cand_lines:
            queue.append((peer, [ln], 1))
            visited_lines.add(ln["line_no"])

        parent_upper_tr = None
        parent_line = cand_lines[0][0] if cand_lines else None
        path_lines = [parent_line] if parent_line else []
        path_nodes = [sno]

        # 構内に一次電圧が同じ変圧器がある場合、または22/6.6が構内77/22から受電している場合
        co_feed_tr = [u for u in upper_by_no.get(sno, []) if u["v2_kv"] == v1]
        if co_feed_tr:
            parent_upper_tr = co_feed_tr[0]
            path_nodes = [sno]
            path_lines = []

        while queue and parent_upper_tr is None:
            curr_id, l_chain, depth = queue.popleft()
            if not curr_id or depth > 5:
                continue
            # curr_id が送電線No（分岐元送電線）の場合、その送電線の src_id へ遡る
            if curr_id in lines_by_no:
                bln = lines_by_no[curr_id]
                if bln["line_no"] not in visited_lines:
                    visited_lines.add(bln["line_no"])
                    queue.append((bln["src_id"], l_chain + [bln], depth + 1))
                continue
            if curr_id in visited_nodes:
                continue
            visited_nodes.add(curr_id)

            # curr_id に二次電圧 == v1（例: 275/77, 154/77, 77/22, 77/33）の上位変圧器があるか？
            u_cands = [u for u in upper_by_no.get(curr_id, []) if u["v2_kv"] == v1]
            if not u_cands:
                # 500/275や275/154などさらに上位の変圧器でも可
                u_cands = upper_by_no.get(curr_id, [])
            if u_cands:
                parent_upper_tr = u_cands[0]
                path_lines = l_chain
                path_nodes = [sno, curr_id]
                break

            # さらに上流の送電線を辿る
            for nln, nrole, npeer in incident_lines.get(curr_id, []):
                if nln["line_no"] in visited_lines:
                    continue
                if nrole == "dst" and nln["volt_kv"] == v1:
                    visited_lines.add(nln["line_no"])
                    queue.append((npeer, l_chain + [nln], depth + 1))

        # 経路表示文字列を作成
        if parent_upper_tr:
            p_nm = f"{parent_upper_tr['raw_name']}({parent_upper_tr['sub_no']} {parent_upper_tr['volt']})"
            if path_lines:
                l_str = " → ".join(f"{ln['line_name']}({ln['line_no']})" for ln in reversed(path_lines))
                topo_path = f"{p_nm} → {l_str} → {rec['raw_name']}({sno})"
            else:
                topo_path = f"{p_nm} → 構内直結 {rec['raw_name']}({sno})"
        elif parent_line:
            topo_path = f"{parent_line['dir_raw']} [{parent_line['line_name']}({parent_line['line_no']})]"
        else:
            topo_path = ""

        # 兄弟グループキー（同じ共有送電線 or 同じ直上変圧器にぶら下がる配電用変電所群）
        if dedicated_line and parent_upper_tr:
            # 専用線があっても上位変圧器は兄弟共有する
            upper_group_key = f"tr:{parent_upper_tr['sub_no']}:{parent_upper_tr['v1_kv']}/{parent_upper_tr['v2_kv']}"
        elif parent_line and len(line_to_dist_subs[parent_line["line_no"]]) >= 2:
            upper_group_key = f"line:{parent_line['line_no']}"
        elif parent_upper_tr:
            upper_group_key = f"tr:{parent_upper_tr['sub_no']}:{parent_upper_tr['v1_kv']}/{parent_upper_tr['v2_kv']}"
        elif parent_line:
            upper_group_key = f"line:{parent_line['line_no']}"
        else:
            upper_group_key = ""

        # 共有母線キー（空間需要按分用のグループキー：実際に潮流を分け合う仲間）
        if dedicated_line and not has_co_upper:
            share_group_key = f"ded:{dedicated_line['line_no']}"
        elif parent_line:
            share_group_key = f"line:{parent_line['line_no']}"
        elif parent_upper_tr:
            share_group_key = f"tr:{parent_upper_tr['sub_no']}:{parent_upper_tr['v1_kv']}/{parent_upper_tr['v2_kv']}"
        else:
            share_group_key = ""

        topo_by_dist_key[key] = {
            "dedicated_line": dedicated_line,
            "parent_line": parent_line,
            "all_in_lines": [x[0] for x in cand_lines],
            "parent_upper_tr": parent_upper_tr,
            "co_located_upper": co_located_upper,
            "has_co_upper": has_co_upper,
            "is_transit_node": is_transit_node,
            "path_lines": path_lines,
            "topo_path": topo_path,
            "upper_group_key": upper_group_key,
            "share_group_key": share_group_key,
        }

    return {
        "by_dist_key": topo_by_dist_key,
        "lines_by_no": lines_by_no,
        "upper_by_no": dict(upper_by_no),
        "dist_by_no": dict(dist_by_no),
        "all_sub_names": all_sub_names,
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
    """関西電力送配電の全公開CSVを取得・解析・トポロジー結合して返すメインエントリ"""
    t0 = time.time()
    links = discover_kepco_links()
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

    # 最新年度の8,760h潮流実績4ファイルを取得・解析
    ll_meta = links["actual_local_line"][0]
    lt_meta = links["actual_local_tr"][0]
    kl_meta = links["actual_kikan_line"][0]
    kt_meta = links["actual_kikan_tr"][0]

    print(f"[INFO] 8,760h潮流実績CSV取得・解析中 ({ll_meta['year']}年度)...")
    b_act_ll = fetch_or_read_csv_bytes(ll_meta["url"], ll_meta["filename"], use_cache=use_cache, timeout=150)
    b_act_lt = fetch_or_read_csv_bytes(lt_meta["url"], lt_meta["filename"], use_cache=use_cache, timeout=120)
    b_act_kl = fetch_or_read_csv_bytes(kl_meta["url"], kl_meta["filename"], use_cache=use_cache, timeout=120)
    b_act_kt = fetch_or_read_csv_bytes(kt_meta["url"], kt_meta["filename"], use_cache=use_cache, timeout=120)

    act_local_line = _parse_line_actual_csv(b_act_ll, is_trunk=False)
    act_kikan_line = _parse_line_actual_csv(b_act_kl, is_trunk=True)
    act_local_tr = _parse_tr_actual_csv(b_act_lt, is_trunk=False)
    act_kikan_tr = _parse_tr_actual_csv(b_act_kt, is_trunk=True)

    # 統合インデックス
    line_actual_by_no = {}
    for src_d in (act_kikan_line["by_line_no"], act_local_line["by_line_no"]):
        for k, v in src_d.items():
            line_actual_by_no.setdefault(k, []).extend(v)

    tr_actual = {}
    tr_actual.update(act_kikan_tr)
    tr_actual.update(act_local_tr)

    trend_info = compute_multiyear_line_trend(links, use_cache=use_cache) if include_trend else {}

    meta = {
        "capacityUpdateNote": cap_update_note,
        "actualFlowYear": ll_meta["year"],
        "localLineSeries": sum(len(v) for v in act_local_line["by_line_no"].values()),
        "kikanLineSeries": sum(len(v) for v in act_kikan_line["by_line_no"].values()),
        "localTrSeries": len(act_local_tr) // 2,
        "kikanTrSeries": len(act_kikan_tr) // 2,
        "trendBaseYear": trend_info.get("baseYear"),
        "elapsedSec": round(time.time() - t0, 1),
    }
    print(
        f"[INFO] 8,760h潮流実績解析完了 ({meta['elapsedSec']}秒): "
        f"ローカル線={meta['localLineSeries']}列 / 基幹線={meta['kikanLineSeries']}列 / "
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


def pick_best_line_series(line_no: str, sub_name: str, line_actual_by_no: dict):
    """同一送電線Noに複数列（送電端/受電端）がある場合、対象変電所に近い列を最適選択"""
    cands = line_actual_by_no.get(line_no) or []
    if not cands:
        return None
    if len(cands) == 1:
        return cands[0]
    sn = nfkc(sub_name).replace("変電所", "").strip()
    # 1) st_hint（括弧内電気所名）が対象変電所名と一致
    for st in cands:
        if sn and (st.get("st_hint") == sn or sn in (st.get("dst_station") or "")):
            return st
    # 2) MVA(符号不明)よりMW(符号付き)を優先、ピーク値が安定した列を選択
    return min(cands, key=lambda s: (1 if s.get("isCurrentMva") else 0, -s.get("hours", 0), s.get("p99ForwardMW", 0.0)))


def pick_best_actual_for_dist(rec: dict, tp: dict, line_actual_by_no: dict, line_actual_by_dst: dict, tr_actual: dict) -> tuple:
    """
    配電用変電所1件に対し最適な8,760h潮流実績を探索する。
    戻り値: (match_kind, flow_series, equip_rec)
      match_kind: 'dedicated_line' | 'shared_line' | 'upper_tr' | 'none'
    """
    raw_name = rec["raw_name"]
    ded = tp.get("dedicated_line")
    if ded and not tp.get("has_co_upper"):
        st = pick_best_line_series(ded["line_no"], raw_name, line_actual_by_no)
        if st:
            return ("dedicated_line", st, ded)

    # 流入線・経路上の送電線をすべて探索
    seen_ln = set()
    for ln in ([tp.get("parent_line")] + list(tp.get("all_in_lines") or []) + list(tp.get("path_lines") or [])):
        if not ln or ln["line_no"] in seen_ln:
            continue
        seen_ln.add(ln["line_no"])
        st = pick_best_line_series(ln["line_no"], raw_name, line_actual_by_no)
        if st:
            return ("shared_line", st, ln)

    # 変電所名での直接dst照合（77kV/33kV/22kVで潮流正方向が当該変電所名になっている列）
    sn = nfkc(raw_name).replace("変電所", "").strip()
    for st in (line_actual_by_dst.get(sn) or []):
        if st.get("volt_kv") == rec["v1_kv"]:
            return ("shared_line", st, None)

    # 直上変圧器（77/22kV, 77/33kV, 154/77kV, 275/77kV等）の8,760h実績
    ptr = tp.get("parent_upper_tr")
    if ptr:
        tst = tr_actual.get((ptr["sub_no"], ptr["v1_kv"], ptr["v2_kv"])) or tr_actual.get((ptr["sub_no"], "", ""))
        if tst:
            return ("upper_tr", tst, ptr)

    # 同一構内の77/22 or 77/33変圧器実績（同じ変電所敷地）
    for cu in (tp.get("co_located_upper") or []):
        tst = tr_actual.get((cu["sub_no"], cu["v1_kv"], cu["v2_kv"])) or tr_actual.get((cu["sub_no"], "", ""))
        if tst:
            return ("upper_tr", tst, cu)

    return ("none", None, None)


if __name__ == "__main__":
    res = ingest_all_kepco(use_cache=True, include_trend=False)
    topo_map = res["topo"]["by_dist_key"]
    l_act = res["line_actual_by_no"]
    t_act = res["tr_actual"]
    cnt = defaultdict(int)
    for r in res["dist_rows"]:
        key = (r["sub_no"], r["v1_kv"], r["v2_kv"])
        tp = topo_map.get(key, {})
        ded = tp.get("dedicated_line")
        pln = tp.get("parent_line")
        ptr = tp.get("parent_upper_tr")
        if ded and pick_best_line_series(ded["line_no"], r["raw_name"], l_act) and not tp.get("has_co_upper"):
            cnt["dedicated_line_actual"] += 1
        elif pln and pick_best_line_series(pln["line_no"], r["raw_name"], l_act):
            cnt["shared_line_actual"] += 1
        elif ptr and (t_act.get((ptr["sub_no"], ptr["v1_kv"], ptr["v2_kv"])) or t_act.get((ptr["sub_no"], "", ""))):
            cnt["upper_tr_actual"] += 1
        else:
            cnt["csv_only"] += 1
    print("[SELF-TEST] 6.6kV配電用変電所の8,760h実績紐付け内訳:", dict(cnt))
