#!/usr/bin/env python3
"""
GridScout 6.6kV 関西電力送配電版 (KEPCO) — エリア固有設定マスタ (area_config.py)
将来の他電力エリア展開を見据え、エリア固有の定数・URL・府県メタ・座標系・除外ルールを一元管理する。
"""
from datetime import timezone, timedelta
from pathlib import Path

JST = timezone(timedelta(hours=9))
OUT_DIR = Path("data")
RAW_DIR = Path("raw_kepco")

AREA_KEY = "kepco"
AREA_SHORT_NAME = "関西"
AREA_FULL_NAME = "関西電力送配電"
APP_TITLE = "GridScout 6.6kV KEPCO v1.0"
USER_AGENT_PREFIX = "GridScout66kV-KEPCO/1.0"

# 出力ファイル
LATEST_JSON = OUT_DIR / "kepco_latest.json"
LATEST_CSV = OUT_DIR / "kepco_latest.csv"
OSM_SUB_COORDS_FILE = OUT_DIR / "osm_substation_coords.json"
PREF_BOUNDARIES_FILE = OUT_DIR / "kepco_pref_boundaries.json"
SUB_OVERRIDES_FILE = OUT_DIR / "substation_coord_overrides.json"
GSI_APPROX_CACHE_FILE = OUT_DIR / "gsi_approx_coords.json"
MANUAL_OVERLAYS_CSV = OUT_DIR / "grid_manual_overlays.csv"
BESS_REINFORCEMENT_ZONES_FILE = OUT_DIR / "kepco_bess_reinforcement_zones.json"
WELCOME_ZONES_FILE = OUT_DIR / "kepco_welcome_zones.json"
URBAN_PLAN_CACHE_FILE = OUT_DIR / "urban_plan_cache.json"
HAZARD_CACHE_FILE = OUT_DIR / "hazard_cache.json"
AERIAL_SCREEN_CACHE_FILE = OUT_DIR / "aerial_screen_cache.json"
LAND_CANDIDATES_FILE = OUT_DIR / "land_candidates.json"
LAND_ZONES_INDEX_FILE = OUT_DIR / "land_zones_index.json"
LAND_ZONES_DIR = OUT_DIR / "land_zones"

# 関西電力送配電 公開データURL
KEPCO_DISCLOSURE_URL = "https://www.kansai-td.co.jp/consignment/disclosure/distribution-equipment/"
KEPCO_MAPPING_URL = "https://www.kansai-td.co.jp/consignment/disclosure/distribution-equipment/mapping.html"
KEPCO_WELCOME_ZONE_URL = "https://www.kansai-td.co.jp/consignment/welcome-zone-map/"
KEPCO_WELCOME_ZONE_JSON_URL = "https://www.kansai-td.co.jp/consignment/welcome-zone-map/js/data.json"
KEPCO_WELCOME_ZONE_PDF_URL = "https://www.kansai-td.co.jp/consignment/welcome-zone-map/pdf/area_map.pdf"
KEPCO_BESS_MAP_PDF_URL = "https://www.kansai-td.co.jp/consignment/disclosure/distribution-equipment/pdf/map.pdf"

KEPCO_CAPACITY_URLS = {
    "less_trans": "https://www.kansai-td.co.jp/interchange/takusou/pdf/154kv_less_trans.csv",
    "less_line": "https://www.kansai-td.co.jp/interchange/takusou/pdf/154kv_less_line.csv",
    "more_trans": "https://www.kansai-td.co.jp/interchange/takusou/pdf/154kv_more_trans.csv",
    "more_line": "https://www.kansai-td.co.jp/interchange/takusou/pdf/154kv_more_line.csv",
    "more_fence": "https://www.kansai-td.co.jp/interchange/takusou/pdf/154kv_more_fence.csv",
}

# 距離圏起点（大阪駅・梅田）
ORIGIN_NAME = "大阪（大阪駅）"
ORIGIN_LAT = 34.702485
ORIGIN_LNG = 135.495951
DISTANCE_BANDS = (30, 60, 100)

# OSM PBF リージョン設定
OSM_PBF_URLS = {
    "kansai": "https://download.geofabrik.de/asia/japan/kansai-latest.osm.pbf",
    "chubu": "https://download.geofabrik.de/asia/japan/chubu-latest.osm.pbf",
}
# 中部PBFから関西越境エリア（福井県嶺南・岐阜県関ケ原・三重県東紀州）のみ抽出するBBOX
# (min_lat, min_lng, max_lat, max_lng)
CHUBU_BORDER_BBOX = (33.70, 135.40, 35.75, 136.60)
# 関西エリア全体の外接BBOX（Overpass APIフォールバック用）
KANSAI_FULL_BBOX = (33.40, 134.20, 35.80, 136.60)

# 対象府県（2府4県 ＋ 越境供給3県の一部）
KEPCO_PREFS = [
    "大阪府",
    "京都府",
    "兵庫県",
    "奈良県",
    "滋賀県",
    "和歌山県",
    "福井県",
    "三重県",
    "岐阜県",
]

TARGET_PREF_BOUNDARY_NAMES = set(KEPCO_PREFS)

# JIS X 0401 都道府県コード（NARO筆ポリゴン・KSJ A12農振青地用）
PREF_TO_CODE = {
    "福井県": "18",
    "岐阜県": "21",
    "三重県": "24",
    "滋賀県": "25",
    "京都府": "26",
    "大阪府": "27",
    "兵庫県": "28",
    "奈良県": "29",
    "和歌山県": "30",
}

# 平面直角座標系 (JGD2011): 兵庫県は第5系(EPSG:6673)、その他関西エリアは第6系(EPSG:6674)
DEFAULT_PROJ_EPSG = "EPSG:6674"
PREF_TO_PROJ_EPSG = {
    "兵庫県": "EPSG:6673",
    "大阪府": "EPSG:6674",
    "京都府": "EPSG:6674",
    "奈良県": "EPSG:6674",
    "滋賀県": "EPSG:6674",
    "和歌山県": "EPSG:6674",
    "福井県": "EPSG:6674",
    "三重県": "EPSG:6674",
    "岐阜県": "EPSG:6674",
}

# 関西電力送配電 変電所No頭文字（支社・工務所エリア）→ 候補府県リスト（先頭が第一候補）
BRANCH_PREFIX_TO_PREFS = {
    "北": ["大阪府", "兵庫県", "京都府"],          # 大阪北（北摂・京阪・大阪市北部等）
    "南": ["大阪府", "奈良県", "和歌山県"],        # 大阪南（南大阪・河内・泉州等）
    "京": ["京都府", "福井県", "滋賀県", "大阪府"], # 京都（＋福井県嶺南）
    "神": ["兵庫県", "大阪府"],                    # 神戸（神戸・阪神・淡路・丹波等）
    "姫": ["兵庫県"],                              # 姫路（播磨・但馬等）
    "奈": ["奈良県", "京都府", "大阪府"],          # 奈良
    "滋": ["滋賀県", "岐阜県", "京都府"],          # 滋賀（＋岐阜県関ケ原町）
    "和": ["和歌山県", "三重県", "大阪府"],        # 和歌山（＋三重県熊野・御浜・紀宝）
}

# 府県メタデータ（中心座標・最大探索距離・需要トレンド・都市度・配線種別・PV傾向・地震リスク既定）
PREF_META = {
    "大阪府":   {"center": (34.6937, 135.5023), "maxKm": 65,  "trend": "growing",   "urban": True,  "bess": "one",      "route": "partial",  "pvPot": "low",    "seismic": "caution"},
    "京都府":   {"center": (35.0116, 135.7681), "maxKm": 105, "trend": "flat",      "urban": False, "bess": "one",      "route": "overhead", "pvPot": "medium", "seismic": "moderate"},
    "兵庫県":   {"center": (34.6913, 135.1830), "maxKm": 120, "trend": "flat",      "urban": False, "bess": "one",      "route": "overhead", "pvPot": "high",   "seismic": "moderate"},
    "奈良県":   {"center": (34.6851, 135.8048), "maxKm": 95,  "trend": "declining", "urban": False, "bess": "none",     "route": "overhead", "pvPot": "medium", "seismic": "moderate"},
    "滋賀県":   {"center": (35.0045, 135.8686), "maxKm": 85,  "trend": "flat",      "urban": False, "bess": "one",      "route": "overhead", "pvPot": "high",   "seismic": "moderate"},
    "和歌山県": {"center": (34.2260, 135.1675), "maxKm": 125, "trend": "declining", "urban": False, "bess": "one",      "route": "overhead", "pvPot": "high",   "seismic": "high_risk"},
    "福井県":   {"center": (35.4958, 135.7465), "maxKm": 70,  "trend": "declining", "urban": False, "bess": "none",     "route": "overhead", "pvPot": "medium", "seismic": "moderate"},
    "三重県":   {"center": (33.8886, 136.0987), "maxKm": 65,  "trend": "declining", "urban": False, "bess": "none",     "route": "overhead", "pvPot": "high",   "seismic": "high_risk"},
    "岐阜県":   {"center": (35.3636, 136.4694), "maxKm": 40,  "trend": "declining", "urban": False, "bess": "none",     "route": "overhead", "pvPot": "medium", "seismic": "moderate"},
}

# 隣接府県ペア（県境またぎ判定用）
ADJACENT_PREFS = {
    frozenset(pair) for pair in (
        ("大阪府", "京都府"), ("大阪府", "兵庫県"), ("大阪府", "奈良県"), ("大阪府", "和歌山県"),
        ("京都府", "兵庫県"), ("京都府", "奈良県"), ("京都府", "滋賀県"), ("京都府", "福井県"),
        ("滋賀県", "福井県"), ("滋賀県", "岐阜県"), ("滋賀県", "三重県"),
        ("奈良県", "和歌山県"), ("奈良県", "三重県"),
        ("和歌山県", "三重県"),
    )
}

# 関西電力送配電 事業者名パターン
OPERATOR_PREFIX_PATTERN = (
    r"^(?:関西電力送配電|関西電力ホールディングス|関西電力|関電送配電|関電|KEPCO|KANSAI(?:\s*TD)?)"
    r"(?:株式会社|\(株\)|（株）)?"
)
OPERATOR_KEYWORDS = ("関西電力送配電", "関西電力", "関電", "KEPCO", "Kansai")

# OSMから除外する非関電変電所キーワード（関西私鉄・JR西・他電力会社・交通局等）
NON_KEPCO_SUB_KEYWORDS = (
    "鉄道", "旅客", "JR", "西日本旅客", "東海旅客", "阪急", "阪神", "京阪", "近鉄", "近畿日本",
    "南海", "山陽電鉄", "山陽電気", "神戸電鉄", "大阪メトロ", "Osaka Metro", "大阪市高速",
    "地下鉄", "市営", "交通局", "モノレール", "大阪モノレール", "北大阪急行", "泉北高速",
    "能勢電鉄", "阪堺", "水間鉄道", "ポートライナー", "六甲ライナー", "神戸新交通",
    "ニュートラム", "京福", "嵐電", "叡山電鉄", "嵯峨野観光", "京都丹後", "北条鉄道",
    "近江鉄道", "信楽高原", "和歌山電鐵", "紀州鉄道", "伊賀鉄道", "養老鉄道", "三岐鉄道",
    "東京電力", "中部電力", "北陸電力", "中国電力", "四国電力", "J-POWER", "電源開発",
)

# 電圧表記正規表現（関西60Hz系統: 500/275/154/77/33/22/6.6kV）
VOLTAGE_TOKEN_PATTERN = r"(?:6\.6kV|22kV|33kV|77kV|154kV|275kV|500kV)"
