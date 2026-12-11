#!/usr/bin/env python3
"""
GridScout 6.6kV KEPCO — 座標特定・OSM PBF抽出(osmium/pyogrio両対応)・府県PIP確定・市区町村＆関電増強マップ照合
"""
import json
import math
import os
import re
import sys
import threading
import time
import unicodedata
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import requests

from area_config import (
    ADJACENT_PREFS,
    BESS_REINFORCEMENT_ZONES_FILE,
    BRANCH_PREFIX_TO_PREFS,
    CHUBU_BORDER_BBOX,
    GSI_APPROX_CACHE_FILE,
    JST,
    KEPCO_PREFS,
    NON_KEPCO_SUB_KEYWORDS,
    OPERATOR_KEYWORDS,
    OPERATOR_PREFIX_PATTERN,
    OSM_SUB_COORDS_FILE,
    OUT_DIR,
    PREF_BOUNDARIES_FILE,
    PREF_META,
    SUB_OVERRIDES_FILE,
    TARGET_PREF_BOUNDARY_NAMES,
    USER_AGENT_PREFIX,
    VOLTAGE_TOKEN_PATTERN,
)

try:
    import osmium
    HAS_OSMIUM = True
except Exception:
    osmium = None
    HAS_OSMIUM = False

try:
    import pyogrio
    from shapely import from_wkb
    HAS_PYOGRIO = True
except Exception:
    pyogrio = None
    from_wkb = None
    HAS_PYOGRIO = False

JAPAN_PREF_GEOJSON_URL = "https://raw.githubusercontent.com/dataofjapan/land/master/japan.geojson"
GSI_ADDR_SEARCH_URL = "https://msearch.gsi.go.jp/address-search/AddressSearch"
GSI_REVGEO_URL = "https://mreversegeocoder.gsi.go.jp/reverse-geocoder/LonLatToAddress"
GSI_MUNI_JS_URL = "https://maps.gsi.go.jp/js/muni.js"
MUNI_CODE_CACHE_FILE = OUT_DIR / "gsi_muni_codes.json"
MUNI_LOOKUP_CACHE_FILE = OUT_DIR / "muni_cache.json"

SUB_PREFIX_RE = re.compile(OPERATOR_PREFIX_PATTERN, re.I)
SUB_SUFFIX_RE = re.compile(r"(?:配電用変電所|変電所|開閉所|S/S|SS|変電|変|開|局)$", re.I)
PAREN_CONTENT_RE = re.compile(r"[\(（\[［][^\)）\]］]*[\)）\]］]")
TRAILING_QUALIFIER_RE = re.compile(r"(?:局配|配電|配|局|開閉|仮|旧)$")
HSTORE_KV_RE = re.compile(r'"([^"]+)"=>"([^"]*)"')

_THREAD_LOCAL = threading.local()


def _get_session() -> requests.Session:
    sess = getattr(_THREAD_LOCAL, "session", None)
    if sess is None:
        sess = requests.Session()
        sess.headers.update({"User-Agent": USER_AGENT_PREFIX})
        _THREAD_LOCAL.session = sess
    return sess


def nfkc(s) -> str:
    return unicodedata.normalize("NFKC", str(s or ""))


def get_cell(row: list, idx: int) -> str:
    return row[idx].strip() if 0 <= idx < len(row) else ""


def parse_num(val, default: float = 0.0) -> float:
    if val is None:
        return default
    s = re.sub(r"[,，\s MWmw台バンク回線]", "", nfkc(val))
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    return float(m.group(0)) if m else default


def decode_bytes(b: bytes) -> str:
    for enc in ("cp932", "shift_jis", "utf-8-sig", "utf-8"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    return b.decode("utf-8", errors="ignore")


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 12742.0 * math.asin(min(1.0, math.sqrt(a)))


def pref_to_boundary_key(pref: str) -> str:
    return pref


def are_adjacent_prefs(p1: str, p2: str) -> bool:
    return (p1 == p2) or (frozenset((p1, p2)) in ADJACENT_PREFS)


def normalize_sub_name(name: str) -> str:
    s = nfkc(name).strip()
    if not s:
        return ""
    s = SUB_PREFIX_RE.sub("", s).strip()
    s = re.sub(r"^(?:株式会社|\(株\)|（株）)", "", s).strip()
    s = re.sub(r"[\s　（）()［］\[\]・･\-ー−_]", "", s)
    s = SUB_PREFIX_RE.sub("", s)
    for _ in range(3):
        ns = SUB_SUFFIX_RE.sub("", s)
        if ns == s:
            break
        s = ns
    s = re.sub(r"(?:第?[0-9]+号?|[0-9]+B)$", "", s, flags=re.I)
    for _ in range(2):
        ns = SUB_SUFFIX_RE.sub("", s)
        if ns == s:
            break
        s = ns
    return s


def strip_paren_sub_name(name: str, norm_key: str = "") -> str:
    candidates = []
    if name:
        no_paren = PAREN_CONTENT_RE.sub("", nfkc(name)).strip()
        k1 = normalize_sub_name(no_paren)
        if k1 and k1 != norm_key:
            candidates.append(k1)
    if norm_key:
        k2 = TRAILING_QUALIFIER_RE.sub("", norm_key)
        if k2 and k2 != norm_key and len(k2) >= 2:
            candidates.append(k2)
    return candidates[0] if candidates else ""


def normalize_line_name(name: str) -> str:
    s = re.sub(r"[\s　（）()［］\[\]・･\-ー−_]", "", nfkc(name))
    s = re.sub(r"[0-9・、,]+L$", "", s)
    return re.sub(rf"^{VOLTAGE_TOKEN_PATTERN}", "", s, flags=re.I)


def normalize_equip_id(s: str) -> str:
    return re.sub(r"[\s　]+", "", nfkc(s))


def infer_seismic_risk(pref: str, text: str) -> str:
    """関西エリア向け地震・津波リスク概算（南海トラフ・主要活断層・内陸安定地盤）"""
    t = nfkc(text)
    if pref == "三重県":
        return "high_risk"
    if pref == "和歌山県":
        if re.search(r"橋本|かつらぎ|九度山|高野|紀の川|岩出", t):
            return "moderate"
        return "high_risk"
    if pref == "兵庫県":
        if re.search(r"南あわじ|洲本|淡路", t):
            return "high_risk"
        if re.search(r"丹波|篠山|朝来|養父|豊岡|西脇|加西|加東|多可|三木|小野|宍粟|佐用|神河|市川|福崎|香美|新温泉", t):
            return "very_safe"
        if re.search(r"神戸|尼崎|西宮|芦屋|明石|加古川|高砂|姫路|相生|赤穂", t):
            return "caution"
        return "moderate"
    if pref == "大阪府":
        if re.search(r"大阪市|堺|岸和田|泉大津|貝塚|泉佐野|泉南|阪南|高石|忠岡|岬|南港|舞洲|夢洲|西大阪", t):
            return "caution"
        return "moderate"
    if pref == "京都府":
        if re.search(r"福知山|綾部|南丹|京丹波|舞鶴|宮津|京丹後|与謝野|伊根|亀岡", t):
            return "very_safe"
        return "moderate"
    if pref == "滋賀県":
        if re.search(r"長浜|米原|高島|彦根|甲賀|日野|多賀|東近江", t):
            return "very_safe"
        return "moderate"
    if pref == "福井県":
        return "moderate"
    return "moderate"


def is_non_kepco_substation(tags: dict, raw_name: str) -> bool:
    if nfkc(tags.get("substation", "")).lower() == "traction":
        return True
    op, nm = nfkc(tags.get("operator", "")), nfkc(raw_name)
    return any(k in op for k in NON_KEPCO_SUB_KEYWORDS) or any(k in nm for k in NON_KEPCO_SUB_KEYWORDS)


def is_kepco_operator(operator_str: str, raw_name: str) -> bool:
    txt = nfkc(f"{operator_str} {raw_name}")
    return any(k in txt for k in OPERATOR_KEYWORDS)


def _is_substation_tags(tags: dict) -> bool:
    pwr = nfkc(tags.get("power", "")).lower()
    if pwr == "substation":
        return True
    if nfkc(tags.get("substation", "")).lower() in ("distribution", "minor_distribution", "transmission", "industrial", "converter", "switching"):
        return True
    return pwr == "transformer" and any("変電所" in nfkc(tags.get(tk, "")) for tk in ("name", "name:ja", "alt_name", "official_name"))


def _parse_other_tags(s) -> dict:
    if not s or not isinstance(s, str):
        return {}
    return {k: v for k, v in HSTORE_KV_RE.findall(s)}


def _centroid(pts: list):
    if not pts:
        return None
    if len(pts) < 3:
        return (round(sum(p[0] for p in pts) / len(pts), 5), round(sum(p[1] for p in pts) / len(pts), 5))
    area2 = cx = cy = 0.0
    n = len(pts)
    for i in range(n):
        y0, x0 = pts[i]
        y1, x1 = pts[(i + 1) % n]
        c = x0 * y1 - x1 * y0
        area2 += c
        cx += (x0 + x1) * c
        cy += (y0 + y1) * c
    if abs(area2) > 1e-12:
        lng, lat = cx / (3.0 * area2), cy / (3.0 * area2)
        if -90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0:
            return (round(lat, 5), round(lng, 5))
    return (round(sum(p[0] for p in pts) / n, 5), round(sum(p[1] for p in pts) / n, 5))


def _simplify_ring(pts: list, step_km: float = 0.25) -> list:
    if len(pts) <= 12:
        return [[round(p[0], 4), round(p[1], 4)] for p in pts]
    out = [[round(pts[0][0], 4), round(pts[0][1], 4)]]
    ly, lx = pts[0]
    for y, x in pts[1:-1]:
        if abs(y - ly) * 111.32 + abs(x - lx) * 90.0 >= step_km:
            out.append([round(y, 4), round(x, 4)])
            ly, lx = y, x
    out.append([round(pts[-1][0], 4), round(pts[-1][1], 4)])
    if len(out) >= 3 and out[0] != out[-1]:
        out.append(out[0])
    return out


def _find_pbfs() -> dict:
    res = {"kansai": None, "chubu": None}
    env_p = os.environ.get("OSM_PBF_PATH", "").strip()
    if env_p and Path(env_p).is_file():
        res["chubu" if "chubu" in env_p.lower() else "kansai"] = Path(env_p)
    for d in (Path(".osm_cache"), Path("."), OUT_DIR):
        if not d.exists():
            continue
        for reg in ("kansai", "chubu"):
            cand = d / f"{reg}-latest.osm.pbf"
            if res[reg] is None and cand.is_file():
                res[reg] = cand
    return res


def _extract_names_from_tags(tags: dict) -> list:
    names = []
    for tk in ("name", "name:ja", "official_name", "alt_name", "short_name", "loc_name", "old_name"):
        val = tags.get(tk) or ""
        for p in re.split(r"[;；/／]+", str(val)):
            if p.strip():
                names.append(p.strip())
    if not names:
        for tk in ("description", "note"):
            names.extend(re.findall(r"([^\s、。,()（）]{2,15}(?:変電所|開閉所))", nfkc(tags.get(tk, ""))))
    return names


def _extract_pbf_osmium(pbf_path: Path, bbox=None) -> dict:
    class Handler(osmium.SimpleHandler):
        def __init__(self, target_bbox):
            super().__init__()
            self.bbox = target_bbox
            self.nodes, self.areas, self.raw_ways, self.places = [], [], [], []
            self.area_way_ids = set()
            self.admin_polys = defaultdict(list)

        def _in_bbox(self, lat, lng):
            return not self.bbox or (self.bbox[0] <= lat <= self.bbox[2] and self.bbox[1] <= lng <= self.bbox[3])

        def _tags_dict(self, t):
            return {k: v for k, v in t}

        def node(self, n):
            if not n.location.valid():
                return
            lat, lng = round(n.location.lat, 5), round(n.location.lon, 5)
            if not self._in_bbox(lat, lng):
                return
            if n.tags.get("place", "") in ("city", "town", "village") and n.tags.get("name", ""):
                self.places.append([lat, lng, n.tags.get("name", "")])
            td = self._tags_dict(n.tags)
            if _is_substation_tags(td):
                names = _extract_names_from_tags(td)
                if names and not is_non_kepco_substation(td, names[0]):
                    op = td.get("operator", "")
                    self.nodes.append({"lat": lat, "lng": lng, "names": names, "operator": op, "isKepco": is_kepco_operator(op, names[0]), "geomType": "node"})

        def way(self, w):
            td = self._tags_dict(w.tags)
            if not _is_substation_tags(td):
                return
            names = _extract_names_from_tags(td)
            if not names or is_non_kepco_substation(td, names[0]):
                return
            c = _centroid([(nd.lat, nd.lon) for nd in w.nodes if nd.location.valid()])
            if c and self._in_bbox(c[0], c[1]):
                op = td.get("operator", "")
                self.raw_ways.append({"wayId": w.id, "lat": c[0], "lng": c[1], "names": names, "operator": op, "isKepco": is_kepco_operator(op, names[0]), "geomType": "way"})

        def area(self, a):
            if not self.bbox and a.tags.get("boundary") == "administrative" and a.tags.get("admin_level") == "4":
                nm = nfkc(a.tags.get("name", ""))
                if nm in TARGET_PREF_BOUNDARY_NAMES:
                    for outer in a.outer_rings():
                        pts = [(nd.lat, nd.lon) for nd in outer]
                        if len(pts) >= 4:
                            holes = [_simplify_ring([(nd.lat, nd.lon) for nd in hr], 0.35) for hr in a.inner_rings(outer)]
                            self.admin_polys[nm].append({"outer": _simplify_ring(pts, 0.35), "holes": [h for h in holes if len(h) >= 4]})
                return
            td = self._tags_dict(a.tags)
            if not _is_substation_tags(td):
                return
            names = _extract_names_from_tags(td)
            if not names or is_non_kepco_substation(td, names[0]):
                return
            if a.from_way():
                self.area_way_ids.add(a.orig_id())
            pts = []
            for outer in a.outer_rings():
                pts.extend((nd.lat, nd.lon) for nd in outer)
                break
            c = _centroid(pts)
            if c and self._in_bbox(c[0], c[1]):
                op = td.get("operator", "")
                self.areas.append({"lat": c[0], "lng": c[1], "names": names, "operator": op, "isKepco": is_kepco_operator(op, names[0]), "geomType": "area_way" if a.from_way() else "area_rel"})

    print(f"[INFO] ローカルPBF解析中 (osmium): {pbf_path} ({pbf_path.stat().st_size / (1024*1024):.1f} MB, bbox={bbox or '全域'})")
    h = Handler(bbox)
    h.apply_file(str(pbf_path), locations=True, idx="flex_mem")
    return {"records": list(h.areas) + [w for w in h.raw_ways if w["wayId"] not in h.area_way_ids] + list(h.nodes), "places": h.places, "admin_polys": dict(h.admin_polys)}


def _extract_pbf_pyogrio(pbf_path: Path, bbox=None) -> dict:
    """osmium未利用環境（Windows AppControl等）向け pyogrio GDAL OSMドライバ抽出フォールバック"""
    print(f"[INFO] ローカルPBF解析中 (pyogrio/GDAL): {pbf_path} ({pbf_path.stat().st_size / (1024*1024):.1f} MB, bbox={bbox or '全域'})")
    gdal_bbox = (bbox[1], bbox[0], bbox[3], bbox[2]) if bbox else None
    records, places = [], []

    def _in_bbox(lat, lng):
        return not bbox or (bbox[0] <= lat <= bbox[2] and bbox[1] <= lng <= bbox[3])

    # 1) points レイヤ（変電所ノード ＋ 市町村place）
    try:
        _, _, wkbs, fields = pyogrio.raw.read(
            str(pbf_path),
            layer="points",
            columns=["name", "place", "other_tags"],
            where="place IN ('city','town','village') OR other_tags LIKE '%\"power\"=>\"substation\"%' OR other_tags LIKE '%\"substation\"=>%' OR other_tags LIKE '%\"power\"=>\"transformer\"%'",
            bbox=gdal_bbox,
        )
        names_col, place_col, otags_col = fields[0], fields[1], fields[2]
        geoms = from_wkb(wkbs)
        for i, g in enumerate(geoms):
            if g is None or g.is_empty:
                continue
            lat, lng = round(float(g.y), 5), round(float(g.x), 5)
            if not _in_bbox(lat, lng):
                continue
            nm = str(names_col[i] or "").strip()
            pl = str(place_col[i] or "").strip()
            if pl in ("city", "town", "village") and nm:
                places.append([lat, lng, nm])
            ot = _parse_other_tags(otags_col[i])
            if nm:
                ot.setdefault("name", nm)
            if _is_substation_tags(ot):
                nms = _extract_names_from_tags(ot)
                if nms and not is_non_kepco_substation(ot, nms[0]):
                    op = ot.get("operator", "")
                    records.append({"lat": lat, "lng": lng, "names": nms, "operator": op, "isKepco": is_kepco_operator(op, nms[0]), "geomType": "node"})
    except Exception as e:
        print(f"  [WARN] pyogrio points抽出警告: {e}")

    # 2) multipolygons レイヤ（変電所エリア）
    try:
        _, _, wkbs, fields = pyogrio.raw.read(
            str(pbf_path),
            layer="multipolygons",
            columns=["name", "other_tags"],
            where="other_tags LIKE '%\"power\"=>\"substation\"%' OR other_tags LIKE '%\"substation\"=>%' OR other_tags LIKE '%\"power\"=>\"transformer\"%'",
            bbox=gdal_bbox,
        )
        names_col, otags_col = fields[0], fields[1]
        geoms = from_wkb(wkbs)
        for i, g in enumerate(geoms):
            if g is None or g.is_empty:
                continue
            c = g.centroid
            lat, lng = round(float(c.y), 5), round(float(c.x), 5)
            if not _in_bbox(lat, lng):
                continue
            ot = _parse_other_tags(otags_col[i])
            nm = str(names_col[i] or "").strip()
            if nm:
                ot.setdefault("name", nm)
            if _is_substation_tags(ot):
                nms = _extract_names_from_tags(ot)
                if nms and not is_non_kepco_substation(ot, nms[0]):
                    op = ot.get("operator", "")
                    records.append({"lat": lat, "lng": lng, "names": nms, "operator": op, "isKepco": is_kepco_operator(op, nms[0]), "geomType": "area_way"})
    except Exception as e:
        print(f"  [WARN] pyogrio multipolygons抽出警告: {e}")

    # 3) lines レイヤ（GDAL OSMドライバでは building/landuse無しの power=substation 閉ウェイが lines に入る）
    try:
        _, _, wkbs, fields = pyogrio.raw.read(
            str(pbf_path),
            layer="lines",
            columns=["name", "other_tags"],
            where="other_tags LIKE '%\"power\"=>\"substation\"%' OR other_tags LIKE '%\"substation\"=>%' OR other_tags LIKE '%\"power\"=>\"transformer\"%'",
            bbox=gdal_bbox,
        )
        names_col, otags_col = fields[0], fields[1]
        geoms = from_wkb(wkbs)
        for i, g in enumerate(geoms):
            if g is None or g.is_empty:
                continue
            c = g.centroid
            lat, lng = round(float(c.y), 5), round(float(c.x), 5)
            if not _in_bbox(lat, lng):
                continue
            ot = _parse_other_tags(otags_col[i])
            nm = str(names_col[i] or "").strip()
            if nm:
                ot.setdefault("name", nm)
            if _is_substation_tags(ot):
                nms = _extract_names_from_tags(ot)
                if nms and not is_non_kepco_substation(ot, nms[0]):
                    op = ot.get("operator", "")
                    records.append({"lat": lat, "lng": lng, "names": nms, "operator": op, "isKepco": is_kepco_operator(op, nms[0]), "geomType": "way"})
    except Exception as e:
        print(f"  [WARN] pyogrio lines抽出警告: {e}")

    print(f"  [INFO] pyogrio抽出完了: 変電所候補={len(records)}件 / 地名={len(places)}件")
    return {"records": records, "places": places, "admin_polys": {}}


def _fetch_overpass_substations() -> list:
    """osmium未利用環境向け: Overpass APIで関西全域の変電所(node/way/relation)を一括補完取得"""
    from area_config import KANSAI_FULL_BBOX
    b = KANSAI_FULL_BBOX
    q = (
        f'[out:json][timeout:60];('
        f'nwr["power"="substation"]({b[0]},{b[1]},{b[2]},{b[3]});'
        f'nwr["substation"]({b[0]},{b[1]},{b[2]},{b[3]});'
        f');out center tags;'
    )
    print(f"[INFO] Overpass API 変電所一括補完クエリ実行中 (bbox={b})...")
    recs = []
    try:
        r = requests.post(
            "https://overpass-api.de/api/interpreter",
            data={"data": q},
            timeout=90,
            headers={"User-Agent": USER_AGENT_PREFIX},
        )
        r.raise_for_status()
        for el in r.json().get("elements", []):
            tags = el.get("tags") or {}
            if not _is_substation_tags(tags):
                continue
            nms = _extract_names_from_tags(tags)
            if not nms or is_non_kepco_substation(tags, nms[0]):
                continue
            ctr = el.get("center") or {}
            la = el.get("lat") if el.get("lat") is not None else ctr.get("lat")
            lo = el.get("lon") if el.get("lon") is not None else ctr.get("lon")
            if la is None or lo is None:
                continue
            op = tags.get("operator", "")
            gtype = "area_way" if el.get("type") == "way" else ("area_rel" if el.get("type") == "relation" else "node")
            recs.append({
                "lat": round(float(la), 5), "lng": round(float(lo), 5),
                "names": nms, "operator": op,
                "isKepco": is_kepco_operator(op, nms[0]), "geomType": gtype,
            })
        print(f"  [INFO] Overpass API 補完完了: 有効関電系変電所候補={len(recs)}件")
    except Exception as e:
        print(f"  [WARN] Overpass API 補完スキップ: {e}")
    return recs


def _extract_pbf(pbf_path: Path, bbox=None) -> dict:
    if not pbf_path or not pbf_path.exists():
        return {"records": [], "places": [], "admin_polys": {}}
    if HAS_OSMIUM:
        return _extract_pbf_osmium(pbf_path, bbox=bbox)
    if HAS_PYOGRIO:
        return _extract_pbf_pyogrio(pbf_path, bbox=bbox)
    return {"records": [], "places": [], "admin_polys": {}}


def load_or_build_osm_coords(force_rebuild: bool = False) -> tuple:
    cached_subs, cached_places = {}, []
    if OSM_SUB_COORDS_FILE.exists() and not force_rebuild:
        try:
            raw = json.loads(OSM_SUB_COORDS_FILE.read_text(encoding="utf-8"))
            cached_subs = raw.get("substations", raw) if isinstance(raw, dict) else {}
            cached_places = raw.get("places", []) if isinstance(raw, dict) else []
            if len(cached_subs) >= 300:
                print(f"[INFO] 既存OSM座標キャッシュ読込: {len(cached_subs)}キー / 地名={len(cached_places)}件")
                return cached_subs, cached_places, {}, {"cached": True, "keyCount": len(cached_subs)}
        except Exception:
            pass

    pbfs = _find_pbfs()
    merged = defaultdict(list)
    places = list(cached_places)
    admin_polys = {}
    stats = {"kansai_keys": 0, "kansai_pts": 0, "chubu_keys": 0, "chubu_pts": 0, "reader": "osmium" if HAS_OSMIUM else ("pyogrio" if HAS_PYOGRIO else "none")}
    prio = {"area_rel": 3, "area_way": 3, "way": 2, "node": 1}

    def add_cand(nk, item):
        lst = merged[nk]
        for idx, ex in enumerate(lst):
            if haversine_km(ex["lat"], ex["lng"], item["lat"], item["lng"]) <= 0.5:
                if (10 if item.get("isKepco") else 0) + prio.get(item.get("geomType", "node"), 1) > (10 if ex.get("isKepco") else 0) + prio.get(ex.get("geomType", "node"), 1):
                    lst[idx] = item
                return
        lst.append(item)

    can_read = HAS_OSMIUM or HAS_PYOGRIO
    if not can_read:
        for k, lst in cached_subs.items():
            nk = normalize_sub_name(k)
            if nk and isinstance(lst, list):
                for it in lst:
                    if isinstance(it, dict) and "lat" in it and "lng" in it:
                        add_cand(nk, it)

    raw_places = []
    for reg, bbox in (("kansai", None), ("chubu", CHUBU_BORDER_BBOX)):
        if pbfs[reg] and can_read:
            ext = _extract_pbf(pbfs[reg], bbox=bbox)
            keys = set()
            for rec in ext["records"]:
                for nm in rec["names"]:
                    nk = normalize_sub_name(nm)
                    if nk:
                        keys.add(nk)
                        item_obj = {
                            "lat": rec["lat"], "lng": rec["lng"], "rawName": nm,
                            "operator": rec["operator"], "isKepco": rec["isKepco"], "geomType": rec["geomType"],
                        }
                        add_cand(nk, item_obj)
                        pk_alt = strip_paren_sub_name(nm, nk)
                        if pk_alt:
                            add_cand(pk_alt, item_obj)
            stats[f"{reg}_keys"], stats[f"{reg}_pts"] = len(keys), len(ext["records"])
            raw_places.extend(ext["places"])
            if reg == "kansai" and ext["admin_polys"]:
                admin_polys = ext["admin_polys"]

    # osmium未利用時は Overpass API でも補完して 100% 網羅（node/way/relation完全取得）
    if not HAS_OSMIUM:
        ov_recs = _fetch_overpass_substations()
        ov_keys = set()
        for rec in ov_recs:
            for nm in rec["names"]:
                nk = normalize_sub_name(nm)
                if nk:
                    ov_keys.add(nk)
                    item_obj = {
                        "lat": rec["lat"], "lng": rec["lng"], "rawName": nm,
                        "operator": rec["operator"], "isKepco": rec["isKepco"], "geomType": rec["geomType"],
                    }
                    add_cand(nk, item_obj)
                    pk_alt = strip_paren_sub_name(nm, nk)
                    if pk_alt:
                        add_cand(pk_alt, item_obj)
        stats["overpass_keys"] = len(ov_keys)
        stats["overpass_pts"] = len(ov_recs)

    if raw_places:
        seen, uniq = set(), []
        for lat, lng, nm in raw_places:
            pk = (nm, round(lat, 2), round(lng, 2))
            if pk not in seen:
                seen.add(pk)
                uniq.append([lat, lng, nm])
        places = uniq

    final_subs = dict(merged)
    if final_subs:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        OSM_SUB_COORDS_FILE.write_text(json.dumps({
            "updatedAt": datetime.now(JST).strftime("%Y-%m-%d %H:%M JST"),
            "pbfSources": [p.name for p in pbfs.values() if p],
            "reader": stats["reader"],
            "keyCount": len(final_subs), "places": places, "substations": final_subs,
        }, ensure_ascii=False), encoding="utf-8")
    return final_subs, places, admin_polys, stats


def load_or_build_pref_boundaries(pbf_admin_polys: dict) -> dict:
    if PREF_BOUNDARIES_FILE.exists():
        try:
            data = json.loads(PREF_BOUNDARIES_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict) and len(data) >= 6:
                print(f"[INFO] 府県境界ポリゴンキャッシュ読込: {len(data)}府県")
                return data
        except Exception:
            pass
    boundaries = {}
    try:
        r = requests.get(JAPAN_PREF_GEOJSON_URL, timeout=60)
        r.raise_for_status()
        for ft in r.json().get("features", []):
            props = ft.get("properties", {})
            nm = nfkc(props.get("nam_ja") or props.get("name_ja") or props.get("name") or "").strip()
            if nm not in TARGET_PREF_BOUNDARY_NAMES:
                continue
            geom = ft.get("geometry", {})
            coords = geom.get("coordinates", [])
            polys = [coords] if geom.get("type") == "Polygon" else (coords if geom.get("type") == "MultiPolygon" else [])
            plist = []
            for poly in polys:
                if not poly or len(poly[0]) < 4:
                    continue
                so = _simplify_ring([(pt[1], pt[0]) for pt in poly[0]], 0.25)
                holes = [_simplify_ring([(pt[1], pt[0]) for pt in hr], 0.25) for hr in poly[1:] if len(hr) >= 4]
                lats, lngs = [p[0] for p in so], [p[1] for p in so]
                plist.append({"bbox": [min(lats), min(lngs), max(lats), max(lngs)], "outer": so, "holes": holes})
            if plist:
                boundaries[nm] = plist
    except Exception as e:
        print(f"  [WARN] GeoJSON境界取得失敗: {e}")
    for nm, plist in (pbf_admin_polys or {}).items():
        if nm not in boundaries and plist:
            boundaries[nm] = [{"bbox": [min(p[0] for p in x["outer"]), min(p[1] for p in x["outer"]), max(p[0] for p in x["outer"]), max(p[1] for p in x["outer"])], "outer": x["outer"], "holes": x.get("holes", [])} for x in plist]
    if boundaries:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        PREF_BOUNDARIES_FILE.write_text(json.dumps(boundaries, ensure_ascii=False), encoding="utf-8")
    return boundaries


def _pt_in_ring(lat: float, lng: float, ring: list) -> bool:
    inside, j = False, len(ring) - 1
    for i in range(len(ring)):
        yi, xi, yj, xj = ring[i][0], ring[i][1], ring[j][0], ring[j][1]
        if ((yi > lat) != (yj > lat)) and (lng < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _pt_to_ring_km(lat: float, lng: float, ring: list) -> float:
    cos_lat, min_d2 = max(0.2, math.cos(math.radians(lat))), 1e18
    for i in range(len(ring) - 1):
        ax, ay = (ring[i][1] - lng) * 111.32 * cos_lat, (ring[i][0] - lat) * 111.32
        bx, by = (ring[i + 1][1] - lng) * 111.32 * cos_lat, (ring[i + 1][0] - lat) * 111.32
        dx, dy = bx - ax, by - ay
        seg2 = dx * dx + dy * dy
        t = 0.0 if seg2 <= 1e-12 else max(0.0, min(1.0, -(ax * dx + ay * dy) / seg2))
        px, py = ax + t * dx, ay + t * dy
        d2 = px * px + py * py
        if d2 < min_d2:
            min_d2 = d2
    return math.sqrt(min_d2)


def _pt_in_polys(lat: float, lng: float, plist: list) -> tuple:
    min_d = 9999.0
    for poly in plist or []:
        b0, b1, b2, b3 = poly["bbox"]
        if (b0 - 0.1) <= lat <= (b2 + 0.1) and (b1 - 0.1) <= lng <= (b3 + 0.1):
            outer = poly["outer"]
            if _pt_in_ring(lat, lng, outer) and not any(_pt_in_ring(lat, lng, hr) for hr in poly.get("holes", [])):
                return True, round(_pt_to_ring_km(lat, lng, outer), 2)
            min_d = min(min_d, _pt_to_ring_km(lat, lng, outer))
    return False, round(min_d, 2)


def resolve_pref_by_pip(lat: float, lng: float, boundaries: dict, fallback_pref: str = "大阪府") -> str:
    """座標からPoint-in-Polygonで真の府県（大阪府/京都府/兵庫県/奈良県/滋賀県/和歌山県/福井県/三重県/岐阜県）を確定"""
    best_pref = fallback_pref
    best_dist = 9999.0
    for pf in KEPCO_PREFS:
        polys = boundaries.get(pf)
        if not polys:
            continue
        is_in, d_km = _pt_in_polys(lat, lng, polys)
        if is_in:
            return pf
        if d_km < best_dist:
            best_dist = d_km
            best_pref = pf
    return best_pref if best_dist <= 8.0 else fallback_pref


def evaluate_pref_guardrail(lat: float, lng: float, target_pref: str, boundaries: dict) -> tuple:
    polys = boundaries.get(target_pref)
    if not polys:
        meta = PREF_META.get(target_pref, PREF_META["大阪府"])
        d = haversine_km(meta["center"][0], meta["center"][1], lat, lng)
        return ("inside" if d <= meta["maxKm"] else "rejected_outside", round(d, 2))
    is_in, d_km = _pt_in_polys(lat, lng, polys)
    if is_in:
        return ("inside", 0.0)
    if d_km > 6.0:
        return ("rejected_outside", d_km)
    return ("border_buffer", d_km)


def pick_best_osm_coord_for_branch(norm_key: str, branch_prefix: str, osm_coords: dict, boundaries: dict, raw_name: str = "") -> tuple:
    """
    関電の支社プレフィックス（北/南/京/神/姫/奈/滋/和）の候補府県群を横断して最適なOSM座標を探索し、
    確定後にPIPで真の府県を返す。
    """
    cand_prefs = BRANCH_PREFIX_TO_PREFS.get(branch_prefix) or KEPCO_PREFS

    def filt(cands):
        ins, buf, rej = [], [], 0
        for it in cands:
            if is_non_kepco_substation({"operator": it.get("operator", "")}, it.get("rawName", "")):
                continue
            la, lo = float(it["lat"]), float(it["lng"])
            matched_pref = None
            matched_st = None
            for idx_p, pf in enumerate(cand_prefs):
                st, _ = evaluate_pref_guardrail(la, lo, pf, boundaries)
                if st == "inside":
                    matched_pref, matched_st = pf, "inside"
                    break
                if st == "border_buffer" and matched_st is None:
                    matched_pref, matched_st = pf, "border_buffer"
            if matched_st == "inside":
                ins.append((cand_prefs.index(matched_pref), matched_pref, it))
            elif matched_st == "border_buffer":
                buf.append((cand_prefs.index(matched_pref), matched_pref, it))
            else:
                rej += 1
        return ins, buf, rej

    ins, buf, rej = filt(osm_coords.get(norm_key, []))
    mkind = "exact"

    if not ins and not buf:
        alt_key = strip_paren_sub_name(raw_name, norm_key)
        if alt_key:
            ci, cb, cr = filt(osm_coords.get(alt_key, []))
            rej += cr
            if ci or cb:
                ins, buf, mkind = ci, cb, "paren_base"

    if not ins and not buf and len(norm_key) >= 2:
        search_keys = [norm_key]
        ak = strip_paren_sub_name(raw_name, norm_key)
        if ak and len(ak) >= 2:
            search_keys.append(ak)
        sub_c = []
        for sk in search_keys:
            for ck, lst in osm_coords.items():
                if ck == sk + "原" or ck == "新" + sk or (ck.endswith(sk) and len(ck) <= len(sk) + 3):
                    ci, cb, cr = filt(lst)
                    rej += cr
                    sub_c.extend(ci or cb)
        uniq = []
        for sc in sub_c:
            if all(haversine_km(float(sc[2]["lat"]), float(sc[2]["lng"]), float(u[2]["lat"]), float(u[2]["lng"])) > 0.5 for u in uniq):
                uniq.append(sc)
        if len(uniq) == 1:
            ins, mkind = sub_c, "alias"

    pool = ins or buf
    if not pool:
        return None, None, ("rejected_all" if rej > 0 else "no_candidate"), rej, mkind

    primary_pref = cand_prefs[0]
    clat, clng = PREF_META.get(primary_pref, PREF_META["大阪府"])["center"]
    _, mp, best = min(pool, key=lambda tup: (
        -(1 if tup[2].get("isKepco") else 0),
        tup[0],
        -(3 if tup[2].get("geomType") in ("area_rel", "area_way") else (2 if tup[2].get("geomType") == "way" else 1)),
        haversine_km(clat, clng, float(tup[2]["lat"]), float(tup[2]["lng"])),
    ))
    true_pref = resolve_pref_by_pip(float(best["lat"]), float(best["lng"]), boundaries, fallback_pref=mp)
    return best, true_pref, ("inside" if ins else "border_buffer"), rej, mkind


def load_substation_overrides() -> dict:
    if not SUB_OVERRIDES_FILE.exists():
        return {}
    try:
        raw = json.loads(SUB_OVERRIDES_FILE.read_text(encoding="utf-8"))
        out = {}
        for k, v in (raw.items() if isinstance(raw, dict) else []):
            if str(k).startswith(("_", "#")) or ":" not in str(k):
                continue
            pp, np = [x.strip() for x in str(k).split(":", 1)]
            if isinstance(v, dict) and v.get("lat") is not None and v.get("lng") is not None:
                pt = (round(float(v["lat"]), 5), round(float(v["lng"]), 5))
            elif isinstance(v, (list, tuple)) and len(v) >= 2 and v[0] is not None and v[1] is not None:
                pt = (round(float(v[0]), 5), round(float(v[1]), 5))
            else:
                continue
            out[(pp, np)] = pt
            if normalize_sub_name(np):
                out[(pp, normalize_sub_name(np))] = pt
        return out
    except Exception:
        return {}


def load_gsi_approx_cache() -> dict:
    if not GSI_APPROX_CACHE_FILE.exists():
        return {}
    try:
        raw = json.loads(GSI_APPROX_CACHE_FILE.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def save_gsi_approx_cache(cache: dict):
    if cache is not None:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        GSI_APPROX_CACHE_FILE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")


def lookup_gsi_approx_coord_for_branch(branch_prefix: str, norm_key: str, boundaries: dict, gsi_cache: dict, budget: list):
    cand_prefs = BRANCH_PREFIX_TO_PREFS.get(branch_prefix) or ["大阪府"]
    ck = f"{branch_prefix}:{norm_key}"
    if ck in gsi_cache:
        e = gsi_cache[ck]
        if not e:
            return None
        return (float(e["lat"]), float(e["lng"]), e.get("title", ""), e.get("pref", cand_prefs[0]))

    if budget[0] <= 0 or len(norm_key) < 2:
        return None
    budget[0] -= 1
    sess = _get_session()
    for pf in cand_prefs[:2]:
        try:
            r = sess.get(GSI_ADDR_SEARCH_URL, params={"q": f"{pf} {norm_key}"}, timeout=6)
            r.raise_for_status()
            time.sleep(0.08)
            feats = r.json()
            valid = []
            if isinstance(feats, list):
                for ft in feats:
                    coords = ft.get("geometry", {}).get("coordinates", [])
                    title = nfkc(ft.get("properties", {}).get("title", ""))
                    if len(coords) >= 2 and title.startswith(pf) and norm_key in title[len(pf):]:
                        lng, lat = round(float(coords[0]), 5), round(float(coords[1]), 5)
                        st, _ = evaluate_pref_guardrail(lat, lng, pf, boundaries)
                        if st in ("inside", "border_buffer"):
                            valid.append((0 if st == "inside" else 1, len(title), lat, lng, title, pf))
            if valid:
                valid.sort(key=lambda x: (x[0], x[1]))
                _, _, lat, lng, title, mpf = valid[0]
                true_pf = resolve_pref_by_pip(lat, lng, boundaries, fallback_pref=mpf)
                gsi_cache[ck] = {"lat": lat, "lng": lng, "title": title, "pref": true_pf}
                return (lat, lng, title, true_pf)
        except Exception:
            pass
    gsi_cache[ck] = None
    return None


def resolve_nearest_city(lat: float, lng: float, pref: str, places: list) -> str:
    best_nm, best_d = "", 25.0
    for plat, plng, nm in places:
        d = haversine_km(lat, lng, plat, plng)
        if d < best_d:
            best_d, best_nm = d, nm
    return f"{best_nm}付近" if best_nm else f"{pref}内"


def _load_gsi_muni_codes() -> dict:
    """国土地理院 muni.js から 5桁市区町村コード -> (府県名, 市区町村名) 辞書を取得・キャッシュ"""
    if MUNI_CODE_CACHE_FILE.exists():
        try:
            d = json.loads(MUNI_CODE_CACHE_FILE.read_text(encoding="utf-8"))
            if isinstance(d, dict) and len(d) > 1000:
                return d
        except Exception:
            pass
    muni_map = {}
    try:
        r = requests.get(GSI_MUNI_JS_URL, timeout=20)
        r.raise_for_status()
        js_text = r.content.decode("utf-8", errors="replace")
        # GSI.MUNI_ARRAY["27127"] = '27,大阪府,27127,大阪市北区';
        for m in re.finditer(r'MUNI_ARRAY\["(\d+)"\]\s*=\s*\'([^\']+)\'', js_text):
            code = m.group(1).zfill(5)
            parts = m.group(2).split(",")
            if len(parts) >= 4:
                pref_nm = nfkc(parts[1]).strip()
                muni_nm = re.sub(r"[\s　]+", "", nfkc(parts[3]).strip())
                muni_map[code] = {"pref": pref_nm, "muni": muni_nm}
        if muni_map:
            OUT_DIR.mkdir(parents=True, exist_ok=True)
            MUNI_CODE_CACHE_FILE.write_text(json.dumps(muni_map, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        print(f"  [WARN] 地理院muni.js取得失敗: {e}")
    return muni_map


def enrich_municipalities_and_bess_map(items: list) -> dict:
    """
    座標確定変電所に対して地理院逆ジオコーダで市区町村（政令市区含む）を確定し、
    関電公式「蓄電池連系に伴い大規模な上位系統増強が必要となる地域マップ」と照合する（案B: 独立バッジ＆除外用）。
    """
    t0 = time.time()
    muni_codes = _load_gsi_muni_codes()
    bess_cfg = {}
    if BESS_REINFORCEMENT_ZONES_FILE.exists():
        try:
            bess_cfg = json.loads(BESS_REINFORCEMENT_ZONES_FILE.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"  [WARN] 関電増強マップJSON読込失敗: {e}")

    # 正規化済み照合セット
    large_set = set()
    for pf, mlist in (bess_cfg.get("large_reinforcement") or {}).items():
        for m in mlist:
            large_set.add((pf, re.sub(r"[\s　]+", "", nfkc(m))))
    delay_set = set()
    for pf, mlist in (bess_cfg.get("delayed_connection") or {}).items():
        for m in mlist:
            delay_set.add((pf, re.sub(r"[\s　]+", "", nfkc(m))))

    muni_cache = {}
    if MUNI_LOOKUP_CACHE_FILE.exists():
        try:
            muni_cache = json.loads(MUNI_LOOKUP_CACHE_FILE.read_text(encoding="utf-8"))
        except Exception:
            muni_cache = {}

    todo = []
    for it in items:
        if it.get("coordAccuracy") == "unlocated":
            continue
        ck = f"{round(float(it['lat']), 5)},{round(float(it['lng']), 5)}"
        if ck not in muni_cache:
            todo.append((ck, float(it["lat"]), float(it["lng"])))

    def _revgeo(tup):
        ck, la, lo = tup
        try:
            r = _get_session().get(GSI_REVGEO_URL, params={"lat": la, "lon": lo}, timeout=8)
            if r.status_code == 200:
                res = r.json().get("results") or {}
                mcode = str(res.get("muniCd") or "").zfill(5)
                lv01 = nfkc(res.get("lv01Nm") or "").strip()
                info = muni_codes.get(mcode) or {}
                return ck, {"muniCd": mcode, "pref": info.get("pref", ""), "muni": info.get("muni", ""), "lv01": lv01}
        except Exception:
            pass
        return ck, None

    if todo:
        print(f"[INFO] 地理院逆ジオコーダで市区町村確定中: 新規{len(todo)}件...")
        with ThreadPoolExecutor(max_workers=10) as ex:
            for ck, val in ex.map(_revgeo, todo):
                if val is not None:
                    muni_cache[ck] = val
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        MUNI_LOOKUP_CACHE_FILE.write_text(json.dumps(muni_cache, ensure_ascii=False), encoding="utf-8")

    cnt_large = cnt_delay = cnt_clear = cnt_unknown = 0
    for it in items:
        ck = f"{round(float(it['lat']), 5)},{round(float(it['lng']), 5)}"
        minfo = muni_cache.get(ck) if it.get("coordAccuracy") != "unlocated" else None
        if minfo and minfo.get("muni"):
            muni_nm = minfo["muni"]
            # 郡名プレフィックスを除去した純粋町村名でも照合（例: 船井郡京丹波町 -> 京丹波町）
            muni_clean = re.sub(r"^.+?郡", "", muni_nm)
            pf = minfo.get("pref") or it["pref"]
            if pf in TARGET_PREF_BOUNDARY_NAMES and pf != it["pref"]:
                it["pref"] = pf
                if pf not in it.get("servedPrefs", []):
                    it["servedPrefs"] = [pf] + [p for p in it.get("servedPrefs", []) if p != pf]
            it["municipality"] = muni_nm
            it["nearestCity"] = muni_nm
            if minfo.get("lv01"):
                it["address"] = f"{pf} {muni_nm}{minfo['lv01']}（座標:{it['coordAccuracy']} / {it['coordNote']}）"
            else:
                it["address"] = f"{pf} {muni_nm}（座標:{it['coordAccuracy']} / {it['coordNote']}）"

            if (pf, muni_nm) in large_set or (pf, muni_clean) in large_set:
                it["kepcoBessZone"] = {
                    "status": "large_reinforcement",
                    "label": "大規模な増強要（工期4〜10年以上）",
                    "shortLabel": "大規模増強要",
                    "municipality": muni_nm,
                    "mapVersion": bess_cfg.get("version", "2026-10"),
                }
                cnt_large += 1
            elif (pf, muni_nm) in delay_set or (pf, muni_clean) in delay_set:
                it["kepcoBessZone"] = {
                    "status": "delayed_connection",
                    "label": "大規模工事等により後年度接続の可能性",
                    "shortLabel": "後年度接続懸念",
                    "municipality": muni_nm,
                    "mapVersion": bess_cfg.get("version", "2026-10"),
                }
                cnt_delay += 1
            else:
                it["kepcoBessZone"] = {
                    "status": "clear",
                    "label": "大規模増強マップ対象外",
                    "shortLabel": "対象外",
                    "municipality": muni_nm,
                    "mapVersion": bess_cfg.get("version", "2026-10"),
                }
                cnt_clear += 1
        else:
            it["municipality"] = ""
            it["kepcoBessZone"] = {
                "status": "unknown",
                "label": "市区町村未確定",
                "shortLabel": "未確定",
                "municipality": "",
                "mapVersion": bess_cfg.get("version", "2026-10"),
            }
            cnt_unknown += 1

    stats = {
        "largeReinforcementCount": cnt_large,
        "delayedConnectionCount": cnt_delay,
        "clearCount": cnt_clear,
        "unknownCount": cnt_unknown,
        "mapVersion": bess_cfg.get("version", "2026-10"),
        "elapsedSec": round(time.time() - t0, 1),
    }
    print(
        f"[INFO] 関電公式・蓄電池増強マップ照合完了 ({stats['elapsedSec']}秒): "
        f"大規模増強要={cnt_large}件 / 後年度接続懸念={cnt_delay}件 / 対象外(有望)={cnt_clear}件 / 未確定={cnt_unknown}件"
    )
    return stats
