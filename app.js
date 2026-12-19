// === START: app.js ===
const FB_STORAGE_KEY = 'gridscout_kepco_feedback_db_v1';
const ZONE_FB_STORAGE_KEY = 'gridscout_kepco_zone_feedback_db_v1';
const ZONE_OWNER_LABELS = [
  { key: 'good',            label: '◎有望(即検討)', short: '◎有望',      onCls: 'bg-emerald-600 text-white border-emerald-700', offCls: 'bg-white text-emerald-900 border-emerald-300 hover:bg-emerald-50' },
  { key: 'hold',            label: '○保留',        short: '○保留',      onCls: 'bg-amber-500 text-white border-amber-600',     offCls: 'bg-white text-amber-900 border-amber-300 hover:bg-amber-50' },
  { key: 'ng_solar',        label: '×太陽光',      short: '×太陽光',    onCls: 'bg-rose-600 text-white border-rose-700',       offCls: 'bg-white text-rose-900 border-rose-300 hover:bg-rose-50' },
  { key: 'ng_parking',      label: '×駐車場',      short: '×駐車場',    onCls: 'bg-rose-600 text-white border-rose-700',       offCls: 'bg-white text-rose-900 border-rose-300 hover:bg-rose-50' },
  { key: 'ng_factory_yard', label: '×工場ヤード',  short: '×工場ﾔｰﾄﾞ',  onCls: 'bg-rose-600 text-white border-rose-700',       offCls: 'bg-white text-rose-900 border-rose-300 hover:bg-rose-50' },
  { key: 'ng_active_farm',  label: '×現役農地',    short: '×現役農地',  onCls: 'bg-orange-600 text-white border-orange-700',   offCls: 'bg-white text-orange-900 border-orange-300 hover:bg-orange-50' },
  { key: 'ng_forest_slope', label: '×森林/斜面',   short: '×森林斜面',  onCls: 'bg-purple-700 text-white border-purple-800',   offCls: 'bg-white text-purple-900 border-purple-300 hover:bg-purple-50' },
  { key: 'ng_road_access',  label: '×接道不可',    short: '×接道不可',  onCls: 'bg-slate-700 text-white border-slate-800',     offCls: 'bg-white text-slate-800 border-slate-300 hover:bg-slate-100' }
];
const VISION_LABEL_META = {
  UNUSED_LAND:       { labelJa: '◎ 未使用地',   badgeCls: 'bg-emerald-100 text-emerald-950 border-emerald-400', isNoise: false },
  ACTIVE_FARM:       { labelJa: '△ 現役農地',   badgeCls: 'bg-yellow-100 text-yellow-950 border-yellow-400',   isNoise: false },
  SOLAR_PLANT:       { labelJa: '× 太陽光',     badgeCls: 'bg-rose-600 text-white border-rose-700',            isNoise: true },
  ACTIVE_PARKING:    { labelJa: '× 駐車場',     badgeCls: 'bg-rose-600 text-white border-rose-700',            isNoise: true },
  FACTORY_YARD:      { labelJa: '× 工場ヤード', badgeCls: 'bg-rose-700 text-white border-rose-800',            isNoise: true },
  DENSE_FOREST:      { labelJa: '× 密林/竹林',  badgeCls: 'bg-purple-700 text-white border-purple-800',        isNoise: true },
  EXISTING_BUILDING: { labelJa: '× 既存施設',   badgeCls: 'bg-slate-700 text-white border-slate-800',          isNoise: true },
  AI_UNKNOWN:        { labelJa: '❓ AI未判定',  badgeCls: 'bg-slate-100 text-slate-600 border-slate-300',      isNoise: false }
};
const FB_REASON_TAGS = [
  'バンク容量不足', '引き出し口(遮断器)なし', '6.6kV専用線新設',
  '河川・鉄道・高速横断', '無電柱化(地中化)', '上位系統制約', '先行BESS競合', 'その他'
];
const TRANSPARENT_TILE = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=';
// 法務省登記所備付地図データ（AMX Project / 農研機構ホスト公式PMTiles）
const AMX_KOZU_PMTILES_URL = 'https://habs.rad.naro.go.jp/spatial_data/amx/a.pmtiles';
const TOKYO_ORIGIN = { lat: 34.702485, lng: 135.495951 }; // 大阪駅（梅田）
const TOKYO_BAND_DEFS = [
  { key: '0_30',     label: '〜30km',    cls: 'border-purple-300 text-purple-900', activeBg: 'bg-purple-100' },
  { key: '30_60',    label: '30〜60km',  cls: 'border-sky-300 text-sky-900',       activeBg: 'bg-sky-100' },
  { key: '60_100',   label: '60〜100km', cls: 'border-teal-300 text-teal-900',     activeBg: 'bg-teal-100' },
  { key: 'over_100', label: '100km超',   cls: 'border-slate-300 text-slate-700',   activeBg: 'bg-slate-200' }
];
const URBAN_PLAN_META = {
  non_line:          { label: '非線引き区域',   short: '非線引き', icon: '🟩', hex: '#10b981', badgeCls: 'bg-emerald-100 text-emerald-900 border-emerald-400' },
  urbanization_area: { label: '市街化区域',     short: '市街化',   icon: '🟦', hex: '#2563eb', badgeCls: 'bg-blue-100 text-blue-900 border-blue-400' },
  control_area:      { label: '市街化調整区域', short: '調整区域', icon: '🟥', hex: '#ef4444', badgeCls: 'bg-rose-100 text-rose-900 border-rose-400' },
  outside_area:      { label: '都市計画区域外', short: '区域外',   icon: '⬜', hex: '#64748b', badgeCls: 'bg-slate-200 text-slate-800 border-slate-400' }
};
const ZONING_GROUP_META = {
  ind:     { label: '工業系(準工･工業･工専)', short: '工業系', icon: '🏭', hex: '#4f46e5', badgeCls: 'bg-indigo-100 text-indigo-900 border-indigo-400' },
  comm:    { label: '商業系(近商･商業)',     short: '商業系', icon: '🏬', hex: '#d97706', badgeCls: 'bg-amber-100 text-amber-900 border-amber-400' },
  res:     { label: '住居系(住居･中高層)',   short: '住居系', icon: '🏠', hex: '#ec4899', badgeCls: 'bg-pink-100 text-pink-900 border-pink-400' },
  low_res: { label: '低層･田園住居',         short: '低層住', icon: '🚫', hex: '#9f1239', badgeCls: 'bg-rose-200 text-rose-950 border-rose-500' },
  white:   { label: '用途指定なし(白地)',    short: '白地',   icon: '🌿', hex: '#059669', badgeCls: 'bg-teal-100 text-teal-900 border-teal-400' }
};

let KEPCO_PREFS = ['大阪府','京都府','兵庫県','奈良県','滋賀県','和歌山県','福井県','三重県','岐阜県'];
let payloadMeta = { schemaVersion: '', snapshotDate: '', updatedAt: '', modelVersion: '', urbanPlanStats: null, hazardStats: null, welcomeZoneMeta: null };
let substations = [];
let selectedPrefs = new Set(KEPCO_PREFS);
let selectedTokyoBands = new Set(['0_30', '30_60', '60_100', 'over_100']);
let lastResults = [];
let selectedId = null;
let scoreMode = 'total';
let pinColorMode = 'rank';
let showUrbanPolygons = true;
let showZoningPolygons = true;
let showTokyoRings = true;
let showLandPins = false;
let showLandZones = true;
let zoneOutlineOnly = false;
let showExcludeMap = false;
// Phase 2/3 建設可能ゾーン表示フィルタ
let zoneShowNonAgri = true;
let zoneShowWhiteFarm = true;
let zoneShowAochiEdge = true;
let zoneStdRoadOnly = false;
let zoneHideAiNoise = true;

let landCandidatesByKey = {}, landCandidatesBySubId = {};
let landZonesIndexBySubId = {}, landZonesIndexByKey = {};
let landZonesCache = {};
let zoneFeedbackMap = {};
let currentZoneSubId = null, selectedZoneId = null;

let mapInstance = null, clusterLayer = null, overlayLayer = null, urbanPolyLayer = null, zoningPolyLayer = null, tokyoRingLayer = null, landPinsLayer = null, landZonesLayer = null, excludeMapLayer = null, kozuLayer = null;
let baseLayers = {}, hazardLayers = {}, diagFlowChart = null, flowChart = null;
let feedbackRecords = [];

function showToast(msg, isErr = false) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.className = `fixed bottom-5 right-5 z-[9999] px-4 py-2.5 rounded-lg shadow-xl text-sm font-semibold border ${isErr ? 'bg-rose-900 text-rose-50 border-rose-700' : 'bg-navy-900 text-white border-slate-700'}`;
  t.classList.remove('hidden');
  clearTimeout(window.__toastTimer);
  window.__toastTimer = setTimeout(() => t.classList.add('hidden'), 3600);
}

function esc(s) {
  return String(s ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

function haversineKm(lat1, lng1, lat2, lng2) {
  const R = 6371.0, toRad = d => d * Math.PI / 180;
  const dLat = toRad(lat2 - lat1), dLng = toRad(lng2 - lng1);
  const a = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(a)));
}

function getTokyoDistKm(s) {
  if (!s) return null;
  if (typeof s._tokyoDistKm === 'number') return s._tokyoDistKm;
  const lat = Number(s.lat), lng = Number(s.lng);
  if (isNaN(lat) || isNaN(lng)) return null;
  s._tokyoDistKm = Math.round(haversineKm(TOKYO_ORIGIN.lat, TOKYO_ORIGIN.lng, lat, lng) * 10) / 10;
  return s._tokyoDistKm;
}

function getTokyoBandKey(km) {
  if (km == null) return 'over_100';
  if (km <= 30) return '0_30';
  if (km <= 60) return '30_60';
  if (km <= 100) return '60_100';
  return 'over_100';
}

function getTokyoDistBadgeCls(km) {
  if (km == null) return 'bg-slate-100 text-slate-500 border-slate-300';
  if (km <= 30) return 'bg-purple-100 text-purple-900 border-purple-300';
  if (km <= 60) return 'bg-sky-100 text-sky-900 border-sky-300';
  if (km <= 100) return 'bg-teal-100 text-teal-900 border-teal-300';
  return 'bg-slate-100 text-slate-600 border-slate-300';
}

function getKepcoBessInfo(s) {
  const bz = s?.kepcoBessZone || {};
  const st = bz.status || 'unknown';
  if (st === 'large_reinforcement') {
    return { status: st, isLarge: true, isDelay: false, shortLabel: '🔴蓄電池増強(赤:要確認)', label: '関電マップ(赤): 蓄電池大規模増強地域（事前相談で要確認）', badgeCls: 'bg-red-600 text-white border-red-700' };
  }
  if (st === 'delayed_connection') {
    return { status: st, isLarge: false, isDelay: true, shortLabel: '🟩工事後年度(緑)', label: '関電マップ(緑): 系統工事により接続時期が後年度となる地域', badgeCls: 'bg-emerald-700 text-white border-emerald-800' };
  }
  if (st === 'clear') {
    return { status: st, isLarge: false, isDelay: false, shortLabel: '🟢増強マップ外', label: '関電マップ:大規模増強・工事後年度対象外', badgeCls: 'bg-emerald-50 text-emerald-900 border-emerald-300' };
  }
  return { status: 'unknown', isLarge: false, isDelay: false, shortLabel: '増強未照合', label: '関電マップ未照合', badgeCls: 'bg-slate-100 text-slate-600 border-slate-300' };
}

function isRequireN1Mode() {
  const el = document.getElementById('q-require-n1');
  return el ? Boolean(el.checked) : true;
}

function getVerdictInfo(s) {
  const reqN1 = isRequireN1Mode();
  const v = (reqN1 ? s?.verdict : (s?.verdictNoN1 || s?.verdict)) || 'UNKNOWN';
  const tier = (reqN1 ? s?.verdictTier : (s?.verdictNoN1Tier || s?.verdictTier)) || '';
  const code = (reqN1 ? s?.verdictReasonCode : (s?.verdictNoN1ReasonCode || s?.verdictReasonCode)) || '';
  const label = (reqN1 ? s?.verdictReasonLabel : (s?.verdictNoN1ReasonLabel || s?.verdictReasonLabel)) || '';
  const isPass = v === 'PASS';
  const isFail = v === 'FAIL';
  const isUnk2 = v === 'UNKNOWN' && tier === 'unknown_tier2_upstream_ok';
  const isUnk3 = v === 'UNKNOWN' && !isUnk2;
  const marginVal = isPass ? (reqN1 ? s?.estForwardMarginMW : (s?.estForwardMarginNoN1MW ?? s?.estForwardMarginMW)) : null;
  const band = isPass ? (s?.marginBand || (marginVal != null && marginVal >= 7.1 ? 'ample' : 'tight')) : (isFail ? 'ng' : 'unknown');

  if (isPass) {
    const tierShort = tier === 'pass_dedicated_mw' ? '専用線MW'
      : (tier === 'pass_mva_upper_bound' ? 'MVA上限'
      : (tier === 'pass_flow_balance' ? '収支計算' : '上限保証'));
    const isNoN1OnlyPass = !reqN1 && s?.verdict !== 'PASS';
    const bandLbl = isNoN1OnlyPass ? '非N-1(系統N-1否認懸念あり)' : (band === 'ample' ? '余裕(≥5MW)' : 'ギリギリ(0-5MW)');
    const bandCls = isNoN1OnlyPass
      ? 'bg-sky-100 text-sky-950 border-sky-400'
      : (band === 'ample' ? 'bg-emerald-100 text-emerald-950 border-emerald-400' : 'bg-amber-100 text-amber-950 border-amber-400');
    const marginDisplay = marginVal != null ? (Number(marginVal) >= 10.0 ? '10MW以上' : `${marginVal}MW`) : '—';
    return {
      verdict: 'PASS', tier, code, label, isPass: true, isNoN1OnlyPass, isUnk2: false, isUnk3: false, isFail: false,
      shortBadge: isNoN1OnlyPass ? `🔵非N-1候補(${tierShort})` : `🟢PASS(${tierShort})`,
      fullBadge: isNoN1OnlyPass
        ? `🔵 DC側がN-1を求めない場合の候補（${tierShort}・関電側の系統N-1基準で否定される可能性あり）`
        : `🟢 PASS（${tierShort}）`,
      badgeCls: isNoN1OnlyPass ? 'bg-sky-600 text-white border-sky-700' : 'bg-emerald-600 text-white border-emerald-700',
      pinHex: isNoN1OnlyPass ? '#0284c7' : '#10b981',
      marginVal, marginText: marginVal != null ? `${marginVal}MW` : '—', marginDisplay,
      band, bandLbl, bandCls
    };
  }
  if (isUnk2) {
    const slots = s?.upstreamRemainingSlots;
    const slotTxt = slots != null ? `・残${slots}枠` : '';
    return {
      verdict: 'UNKNOWN', tier, code, label, isPass: false, isUnk2: true, isUnk3: false, isFail: false,
      shortBadge: `🟡上位は通過(要事前相談${slotTxt})`,
      fullBadge: `🟡 UNKNOWN Tier2：上位系統は通過（個別6.6kV未計測・要事前相談）`,
      badgeCls: 'bg-amber-100 text-amber-950 border-amber-500',
      pinHex: '#d97706',
      marginVal: null, marginText: '未計測(UNKNOWN)',
      band: 'unknown', bandLbl: '上位通過/個別未計測', bandCls: 'bg-amber-50 text-amber-900 border-amber-300'
    };
  }
  if (isFail) {
    const shortNG = code === 'fail_single_bank' ? '1バンク'
      : (code === 'fail_tiny_substation' ? '極小設備'
      : (code === 'fail_upstream_congested' ? '上位逼迫'
      : (code === 'fail_line_n1_exceed' ? '送電線N-1'
      : (code === 'fail_sub_n1_insufficient' || code === 'fail_sub_n1_tight' ? 'N-1不足' : '容量超過'))));
    return {
      verdict: 'FAIL', tier, code, label, isPass: false, isUnk2: false, isUnk3: false, isFail: true,
      shortBadge: `🔴FAIL(${shortNG})`,
      fullBadge: `🔴 FAIL（${label || shortNG}）`,
      badgeCls: 'bg-rose-600 text-white border-rose-700',
      pinHex: '#dc2626',
      marginVal: null, marginText: `NG(${shortNG})`,
      band: 'ng', bandLbl: `NG:${shortNG}`, bandCls: 'bg-rose-100 text-rose-900 border-rose-400'
    };
  }
  const unkShort = code === 'unk_spike_check' ? 'スパイク要確認'
    : (code === 'unk_upstream_loop_check' ? 'ループ上位要確認'
    : (code === 'unk_borderline_tight' ? 'ぎりぎり帯'
    : (code === 'unk_downtown_core' ? '大阪都心'
    : (code === 'unk_circuit_incomplete' ? '回線不完全'
    : (code === 'unk_alternating_switch' ? '系統切替検知'
    : (code === 'unk_standby_zero' || code === 'unk_standby_zero_stuck' || code === 'unk_standby_low_lf' ? '予備線/0MW疑'
    : (code === 'unk_dual_end_diverge' ? '両端乖離' : '未計測')))))));
  return {
    verdict: 'UNKNOWN', tier, code, label, isPass: false, isUnk2: false, isUnk3: true, isFail: false,
    shortBadge: `⚪UNKNOWN(${unkShort})`,
    fullBadge: `⚪ UNKNOWN（${label || unkShort}）`,
    badgeCls: 'bg-slate-200 text-slate-800 border-slate-400',
    pinHex: '#64748b',
    marginVal: null, marginText: '未計測(UNKNOWN)',
    band: 'unknown', bandLbl: unkShort, bandCls: 'bg-slate-100 text-slate-700 border-slate-300'
  };
}

function getM2ConfMeta(s) {
  const c = s?.m2Confidence || s?.dataConfidence || 'unknown_unverified';
  if (c === 'dedicated_line') return { key: c, short: '🟢専用線MW実測', label: '🟢 専用引込線 8,760h MW直接実測', cls: 'bg-emerald-100 text-emerald-950 border-emerald-400' };
  if (c === 'mva_upper_bound') return { key: c, short: '🟢末端MVA上限保証', label: '🟢 末端MVA(＊)×1.00 安全上界保証', cls: 'bg-teal-100 text-teal-950 border-teal-400' };
  if (c === 'flow_balance') return { key: c, short: '🟢厳格収支計算', label: '🟢 厳格収支計算（入−出＋残差加算）', cls: 'bg-cyan-100 text-cyan-950 border-cyan-400' };
  if (c === 'upper_bounded') return { key: c, short: '🟢共有上限保証', label: '🟢 全流入厳格上限保証（6条件AND）', cls: 'bg-teal-100 text-teal-950 border-teal-400' };
  if (c === 'unknown_tier2') return { key: c, short: '🟡上位通過(個別不明)', label: '🟡 上位は通過（個別6.6kV未計測・要事前相談）', cls: 'bg-amber-100 text-amber-950 border-amber-400' };
  if (c && c.startsWith('fail')) return { key: c, short: '🔴物理制約NG', label: '🔴 物理制約NG（FAIL）', cls: 'bg-rose-100 text-rose-900 border-rose-400' };
  return { key: 'unknown_unverified', short: '⚪個別未計測', label: '⚪ 個別6.6kV未計測・不完全（UNKNOWN）', cls: 'bg-slate-100 text-slate-700 border-slate-300' };
}

function getTotalBN(s) { return s?.bottleneckIndex != null ? Number(s.bottleneckIndex) : null; }
function getGridBN(s) { return s?.gridBottleneckIndex != null ? Number(s.gridBottleneckIndex) : null; }
function getActiveBN(s) { return scoreMode === 'grid' ? getGridBN(s) : (getTotalBN(s) ?? getGridBN(s)); }
function getActiveBNNum(s) { const v = getActiveBN(s); return v != null ? v : -1; }
function getMod(s, key) { return s.modules && s.modules[key] != null ? Number(s.modules[key]) : null; }
function getUpperDisp(s) { return s.upperEquipDisplay || s.upperEquip || '記載なし'; }

function getHazardInfo(s) {
  const hz = (s && typeof s.hazard === 'object' && s.hazard) ? s.hazard : null;
  if (!hz || hz.status !== 'ok') {
    const st = hz?.status || 'none';
    const isApprox = s?.coordAccuracy === 'approx_geocoded';
    const sub = isApprox ? '⚠位置概算(ハザード参考未判定)' : (st === 'unknown' ? 'ハザード未取得' : (st === 'deferred' ? 'ハザード待機' : 'ハザード未判定'));
    return {
      hasData: false, status: st, directHazard: false, directReasons: [], around1kmFloodPct: null,
      shortLabel: sub, fullLabel: sub, badgeCls: isApprox ? 'bg-amber-50 text-amber-900 border-amber-300' : 'bg-slate-100 text-slate-500 border-slate-300'
    };
  }
  const ap = hz.around1kmFloodPct != null ? Number(hz.around1kmFloodPct) : null;
  if (hz.directHazard) {
    const rs = Array.isArray(hz.directReasons) && hz.directReasons.length ? hz.directReasons : ['直下ハザード'];
    return {
      hasData: true, status: 'ok', directHazard: true, directReasons: rs, around1kmFloodPct: ap,
      shortLabel: `🌊直下NG(${rs[0]})`,
      fullLabel: `変電所直下ハザードあり: ${rs.join('・')}${ap != null ? ` / 周囲1km浸水${ap}%` : ''}`,
      badgeCls: 'bg-rose-600 text-white border-rose-700'
    };
  }
  if (ap != null && ap >= 50) {
    return {
      hasData: true, status: 'ok', directHazard: false, directReasons: [], around1kmFloodPct: ap,
      shortLabel: `🌊直下安全･周囲浸水${ap}%`,
      fullLabel: `変電所直下は公開ハザード外（周囲1km洪水浸水想定 ${ap}%・残存対象）`,
      badgeCls: 'bg-amber-100 text-amber-950 border-amber-400'
    };
  }
  if (ap != null && ap >= 20) {
    return {
      hasData: true, status: 'ok', directHazard: false, directReasons: [], around1kmFloodPct: ap,
      shortLabel: `🛡直下安全(周囲浸水${ap}%)`,
      fullLabel: `変電所直下は公開ハザード外（周囲1km洪水浸水想定 ${ap}%）`,
      badgeCls: 'bg-sky-50 text-sky-900 border-sky-300'
    };
  }
  return {
    hasData: true, status: 'ok', directHazard: false, directReasons: [], around1kmFloodPct: ap,
    shortLabel: ap != null ? `🛡ハザード安全(周囲${ap}%)` : '🛡ハザード安全',
    fullLabel: `変電所直下は公開ハザード外（周囲1km洪水浸水想定 ${ap ?? '-'}%・自治体図で要最終確認）`,
    badgeCls: 'bg-teal-50 text-teal-900 border-teal-300'
  };
}

function getN1MarginInfo(s) {
  const bank = Number(s?.bankCount ?? 0);
  const raw = s?.n1MarginMW;
  const val = (raw !== null && raw !== undefined && raw !== '' && !isNaN(Number(raw))) ? Number(raw) : null;
  const isSingleBank = bank > 0 && bank <= 1;
  const isZero = isSingleBank || (val !== null && val <= 0);
  const isLow = !isZero && val !== null && val < 2.0;
  const n1Exc = s?.sim2mw_n1_exceed_hours;
  const excTxt = (n1Exc != null && n1Exc > 0) ? ` / +2MW時N-1超過:${n1Exc}h/年` : '';
  if (isSingleBank) {
    return {
      isZero: true, isLow: false, val: 0,
      shortLabel: '🚫N-1余力なし(1B)',
      cardLabel: '🚫 N-1の余力なし(1B)',
      tooltipHtml: ' / <b style="color:#dc2626;">🚫N-1余力なし(1B)</b>',
      csvLabel: 'N-1余力なし(1B)',
      fullLabel: `1バンク構成のためN-1冗長なし（変圧器故障時のバックアップ余力0MW${excTxt}）`,
      badgeCls: 'bg-rose-600 text-white border-rose-700'
    };
  }
  if (isZero) {
    return {
      isZero: true, isLow: false, val: val ?? 0,
      shortLabel: '🚫N-1余力なし',
      cardLabel: '🚫 N-1の余力なし(0MW)',
      tooltipHtml: ' / <b style="color:#dc2626;">🚫N-1余力なし(0MW)</b>',
      csvLabel: 'N-1余力なし(0MW)',
      fullLabel: `N-1実効空き容量が0MW（変圧器1台停止時の余力なし・N-1実効:${s?.n1FirmCapMW ?? '-'}MW${excTxt}）`,
      badgeCls: 'bg-rose-600 text-white border-rose-700'
    };
  }
  if (isLow) {
    return {
      isZero: false, isLow: true, val,
      shortLabel: `⚠N-1僅少(${val}MW)`,
      cardLabel: `⚠ N-1残:${val}MW`,
      tooltipHtml: ` / <b style="color:#d97706;">⚠N-1残:${val}MW</b>`,
      csvLabel: `N-1僅少(${val}MW)`,
      fullLabel: `N-1実効空き容量が2MW未満（残${val}MW / N-1実効:${s?.n1FirmCapMW ?? '-'}MW${excTxt}）`,
      badgeCls: 'bg-amber-100 text-amber-950 border-amber-400'
    };
  }
  return {
    isZero: false, isLow: false, val,
    shortLabel: val !== null ? `N-1残:${val}MW` : '',
    cardLabel: val !== null ? `N-1残:${val}MW` : '',
    tooltipHtml: val !== null ? ` / N-1残:${val}MW` : '',
    csvLabel: val !== null ? `余力あり(${val}MW)` : '',
    fullLabel: val !== null ? `N-1実効空き容量: ${val}MW（N-1実効:${s?.n1FirmCapMW ?? '-'}MW${excTxt}）` : '',
    badgeCls: 'bg-emerald-50 text-emerald-900 border-emerald-200'
  };
}

function getUrbanInfo(s) {
  const up = (s && typeof s.urbanPlan === 'object' && s.urbanPlan) ? s.urbanPlan : null;
  const cat = up && up.category && URBAN_PLAN_META[up.category] ? up.category : null;
  if (!cat) {
    const st = up?.status || 'none';
    const isApprox = s?.coordAccuracy === 'approx_geocoded';
    const sub = isApprox ? '位置概算(要確認)' : (st === 'deferred_limit' ? '次回取得待' : (st === 'skipped_no_api_key' ? 'キー未設定' : (st === 'not_eligible' ? '座標未確定' : '未取得')));
    return { hasData: false, category: null, label: `都計:${sub}`, short: sub, icon: isApprox ? '⚠' : '◽', hex: '#94a3b8', badgeCls: isApprox ? 'bg-amber-50 text-amber-900 border-amber-300' : 'bg-slate-100 text-slate-500 border-slate-300', zoneName: '', dcSuitability: '', polygons: [] };
  }
  const m = URBAN_PLAN_META[cat];
  return {
    hasData: true, category: cat, label: up.label || m.label, short: up.shortLabel || m.short,
    icon: m.icon, hex: up.color || m.hex, badgeCls: m.badgeCls,
    zoneName: up.zoneName || '', dcSuitability: up.dcSuitability || '',
    polygons: Array.isArray(up.polygons) ? up.polygons : []
  };
}

function getZoningInfo(s) {
  const zn = (s && s.urbanPlan && typeof s.urbanPlan.zoning === 'object' && s.urbanPlan.zoning) ? s.urbanPlan.zoning : null;
  const grp = zn && zn.group && ZONING_GROUP_META[zn.group] ? zn.group : null;
  if (!grp) {
    const sub = (zn?.status || 'none') === 'not_applicable' ? '調整/区域外' : '用途未取得';
    return { hasData: false, group: null, name: sub, short: sub, icon: '◽', hex: '#94a3b8', badgeCls: 'bg-slate-100 text-slate-500 border-slate-300', suitability: '', hasIndustrialNearby: false, nearbyIndustrialNames: [], polygons: [] };
  }
  const m = ZONING_GROUP_META[grp];
  return {
    hasData: true, group: grp, name: zn.name || m.label, short: zn.shortName || m.short,
    icon: m.icon, hex: zn.color || m.hex, badgeCls: m.badgeCls,
    suitability: zn.suitability || '',
    hasIndustrialNearby: Boolean(zn.hasIndustrialNearby),
    nearbyIndustrialNames: Array.isArray(zn.nearbyIndustrialNames) ? zn.nearbyIndustrialNames : [],
    polygons: Array.isArray(zn.polygons) ? zn.polygons : []
  };
}

function getRankFromBN(bn) { const v = Number(bn); return isNaN(v) ? 'C' : (v >= 80 ? 'S' : (v >= 70 ? 'A' : (v >= 60 ? 'B' : 'C'))); }
function rankHex(r) { return r === 'S' ? '#10b981' : (r === 'A' ? '#3b82f6' : (r === 'B' ? '#f59e0b' : '#94a3b8')); }
function rankBadgeCls(r) { return r === 'S' ? 'bg-emerald-600 text-white' : (r === 'A' ? 'bg-blue-600 text-white' : (r === 'B' ? 'bg-amber-500 text-white' : 'bg-slate-500 text-white')); }

function getM2StatusMeta(st) {
  if (st === 'measured') return { label: '📊 直接実測(80%+)', short: '実測', cls: 'bg-emerald-100 text-emerald-900 border-emerald-400' };
  if (st === 'upper_only') return { label: '📈 上位実測のみ(上限55)', short: '上位のみ', cls: 'bg-cyan-100 text-cyan-900 border-cyan-400' };
  return { label: '📄 未実測CSV(上限45)', short: '未実測', cls: 'bg-slate-100 text-slate-700 border-slate-300' };
}
function getCoordAccMeta(acc) {
  if (acc === 'manual_override') return { label: '🎯 手動確定', short: '手動確定', cls: 'bg-purple-100 text-purple-900 border-purple-400', exact: true };
  if (acc === 'exact_osm') return { label: '📍 OSM実在', short: 'OSM実在', cls: 'bg-emerald-50 text-emerald-800 border-emerald-300', exact: true };
  if (acc === 'approx_geocoded') return { label: '⚠ 地名推定', short: '地名推定', cls: 'bg-amber-100 text-amber-900 border-amber-300', exact: false };
  return { label: '❓ 位置未特定', short: '未特定', cls: 'bg-rose-100 text-rose-800 border-rose-300', exact: false };
}
function getSeismicMeta(sr) {
  return ({
    very_safe: { label: '🛡 BCP高安全', cls: 'bg-teal-50 text-teal-800 border-teal-300' },
    moderate:  { label: '🛡 BCP標準', cls: 'bg-sky-50 text-sky-800 border-sky-200' },
    caution:   { label: '🌊 沿岸/直下注意', cls: 'bg-amber-50 text-amber-800 border-amber-300' },
    high_risk: { label: '⚠ 南海トラフ/火山', cls: 'bg-rose-50 text-rose-800 border-rose-300' }
  })[sr] || { label: '🛡 BCP標準', cls: 'bg-sky-50 text-sky-800 border-sky-200' };
}

function renderTokyoDistControls() {
  const box = document.getElementById('tokyo-band-checks');
  if (!box) return;
  const counts = { '0_30': 0, '30_60': 0, '60_100': 0, 'over_100': 0 };
  substations.forEach(s => {
    if (s.coordAccuracy === 'unlocated') return;
    const k = getTokyoBandKey(getTokyoDistKm(s));
    counts[k] = (counts[k] || 0) + 1;
  });
  box.innerHTML = TOKYO_BAND_DEFS.map(d => {
    const chk = selectedTokyoBands.has(d.key);
    return `<label class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border cursor-pointer select-none font-bold transition ${chk ? `${d.activeBg} ${d.cls} shadow-sm` : 'bg-white text-slate-400 border-slate-200'}">
      <input type="checkbox" ${chk ? 'checked' : ''} onchange="toggleTokyoBand('${d.key}')" class="accent-sky-700" />
      <span>${d.label}</span>
      <span class="text-[10px] font-mono px-1.5 rounded-full bg-white/80 text-slate-700">${counts[d.key] || 0}</span>
    </label>`;
  }).join('');
  const eq = (a, arr) => a.size === arr.length && arr.every(x => a.has(x));
  const setBtn = (id, act) => {
    const el = document.getElementById(id);
    if (el) el.className = act ? 'px-2.5 py-1 rounded-lg border font-extrabold transition bg-sky-700 text-white border-sky-700 shadow-sm' : 'px-2.5 py-1 rounded-lg border font-extrabold transition bg-white text-sky-900 border-sky-300 hover:bg-sky-100';
  };
  setBtn('tok-q-30', eq(selectedTokyoBands, ['0_30']));
  setBtn('tok-q-60', eq(selectedTokyoBands, ['0_30', '30_60']));
  setBtn('tok-q-100', eq(selectedTokyoBands, ['0_30', '30_60', '60_100']));
  setBtn('tok-q-all', selectedTokyoBands.size === 4);
}

function toggleTokyoBand(key) {
  selectedTokyoBands.has(key) ? selectedTokyoBands.delete(key) : selectedTokyoBands.add(key);
  renderTokyoDistControls(); renderTokyoRings(); executeSearch(true);
}
function selectOriginRadius(maxKm) {
  if (maxKm === 30) selectedTokyoBands = new Set(['0_30']);
  else if (maxKm === 60) selectedTokyoBands = new Set(['0_30', '30_60']);
  else if (maxKm === 100) selectedTokyoBands = new Set(['0_30', '30_60', '60_100']);
  else selectedTokyoBands = new Set(['0_30', '30_60', '60_100', 'over_100']);
  renderTokyoDistControls(); renderTokyoRings(); executeSearch(true);
}
const selectTokyoRadius = selectOriginRadius;

function setScoreMode(mode) {
  scoreMode = mode;
  const bt = document.getElementById('mode-btn-total'), bg = document.getElementById('mode-btn-grid');
  if (mode === 'total') {
    bt.className = 'px-2.5 py-1 rounded-md font-extrabold bg-emerald-600 text-white';
    bg.className = 'px-2.5 py-1 rounded-md font-bold text-slate-300 hover:text-white';
    document.getElementById('score-mode-badge').textContent = '総合BN(M1〜M4)';
    document.getElementById('ranking-title').textContent = '変電所ランキング（総合順 M1〜M4）';
  } else {
    bt.className = 'px-2.5 py-1 rounded-md font-bold text-slate-300 hover:text-white';
    bg.className = 'px-2.5 py-1 rounded-md font-extrabold bg-blue-600 text-white';
    document.getElementById('score-mode-badge').textContent = '純粋系統(M1〜M2)';
    document.getElementById('ranking-title').textContent = '変電所ランキング（純粋系統空き順 M1〜M2）';
  }
  updateTopDistributionBadge(); executeSearch(false);
}

function syncScoreSlider(v) { document.getElementById('q-min-score-slider').value = Math.min(90, Math.max(0, parseInt(v, 10) || 0)); }
function syncScoreInput(v) { document.getElementById('q-min-score').value = v; }
function setMinScore(v) { document.getElementById('q-min-score').value = v; document.getElementById('q-min-score-slider').value = Math.min(90, v); executeSearch(false); }

async function loadLandCandidatesJson() {
  try {
    const res = await fetch(`./data/land_candidates.json?t=${Date.now()}`, { cache: 'no-store' });
    if (!res.ok) return;
    const json = await res.json();
    landCandidatesByKey = json.byKey || {};
    landCandidatesBySubId = {};
    Object.values(landCandidatesByKey).forEach(e => { if (e.subId) landCandidatesBySubId[e.subId] = e; });
  } catch {}
}
function getCandidatesForSub(s) { return !s ? [] : ((landCandidatesByKey[`${s.pref || ''}::${s.name || ''}`] || landCandidatesBySubId[s.id])?.candidates || []); }

async function loadLandZonesIndexJson() {
  try {
    const res = await fetch(`./data/land_zones_index.json?t=${Date.now()}`, { cache: 'no-store' });
    if (!res.ok) return;
    const json = await res.json();
    landZonesIndexBySubId = json.bySubId || {};
    landZonesIndexByKey = json.byKey || {};
  } catch {}
}
function getZoneMetaForSub(s) {
  if (!s) return null;
  return landZonesIndexBySubId[s.id] || landZonesIndexByKey[`${s.pref || ''}::${s.name || ''}`] || null;
}

function updateVerdictBarCounts() {
  let cPass = 0, cUnk2 = 0, cUnk3 = 0, cFail = 0;
  substations.forEach(s => {
    const vi = getVerdictInfo(s);
    if (vi.isPass) cPass++;
    else if (vi.isUnk2) cUnk2++;
    else if (vi.isFail) cFail++;
    else cUnk3++;
  });
  const setT = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = String(v); };
  setT('cnt-v-pass', cPass); setT('cnt-v-unk2', cUnk2); setT('cnt-v-unk3', cUnk3); setT('cnt-v-fail', cFail);
  const noteEl = document.getElementById('n1-mode-note');
  if (noteEl) noteEl.textContent = isRequireN1Mode() ? '(ON:標準)' : '(OFF:DC非N-1候補･系統N-1否認懸念あり)';
}

function onToggleRequireN1() {
  updateVerdictBarCounts();
  executeSearch(false);
  showToast(isRequireN1Mode() ? '🛡 N-1必須モード(ON)に切り替えました' : '🔵 N-1非必須モード(OFF: DC側がN-1を求めない場合の候補・関電側の系統N-1基準で否定される可能性あり)');
}

function updateTopDistributionBadge() {
  if (!substations.length) return;
  updateVerdictBarCounts();
  const passCnt = substations.filter(x => getVerdictInfo(x).isPass && !x.hazard?.directHazard).length;
  const unk2Cnt = substations.filter(x => getVerdictInfo(x).isUnk2 && !x.hazard?.directHazard).length;
  const hzNg = substations.filter(x => x.hazard?.directHazard).length;
  const uNL = substations.filter(x => x.urbanPlan?.category === 'non_line').length;
  const uUA = substations.filter(x => x.urbanPlan?.category === 'urbanization_area').length;
  const uCA = substations.filter(x => x.urbanPlan?.category === 'control_area').length;
  const zInd = substations.filter(x => x.urbanPlan?.zoning?.hasIndustrialNearby).length;
  const uTot = substations.filter(x => x.urbanPlan?.category).length;
  const zScCnt = Object.keys(landZonesIndexBySubId).length;
  const hStr = hzNg > 0 ? ` ｜ 🌊直下ハザードNG:${hzNg}件` : '';
  const uStr = uTot > 0 ? ` ｜ 都計済${uTot}件(非線${uNL}/市街${uUA}/調整${uCA}・工業圏${zInd})` : '';
  const zStr = zScCnt > 0 ? ` ｜ 🟩ゾーン解析済${zScCnt}件` : '';
  document.getElementById('dist-stats-badge').textContent = `🟢安全PASS:${passCnt}件 ｜ 🟡上位通過:${unk2Cnt}件${hStr}${uStr}${zStr}`;
}

async function reloadLatestJson(manual = false) {
  await Promise.all([loadLandCandidatesJson(), loadLandZonesIndexJson(), mergeRepoZoneFeedbackJson()]);
  landZonesCache = {};
  try {
    const res = await fetch(`./data/kepco_latest.json?t=${Date.now()}`, { cache: 'no-store' });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const json = await res.json();
    const arr = Array.isArray(json) ? json : (json.substations || []);
    if (!arr.length) throw new Error('変電所データが空です');
    arr.forEach(s => getTokyoDistKm(s));
    substations = arr;
    payloadMeta = {
      schemaVersion: json.schemaVersion || '', snapshotDate: json.snapshotDate || '',
      updatedAt: json.updatedAt || '', modelVersion: json.modelVersion || '',
      urbanPlanStats: json.urbanPlanStats || null, hazardStats: json.hazardStats || null,
      welcomeZoneMeta: json.welcomeZoneMeta || null
    };
    arr.forEach(s => { if (s.pref && !KEPCO_PREFS.includes(s.pref)) { KEPCO_PREFS.push(s.pref); selectedPrefs.add(s.pref); } });
    const hzOk = arr.filter(x => x.hazard?.status === 'ok').length;
    const hzNg = arr.filter(x => x.hazard?.directHazard).length;
    const infraCnt = arr.filter(x => x.infraEvaluated).length;
    const pCnt = arr.filter(x => x.verdict === 'PASS').length;
    const u2Cnt = arr.filter(x => x.verdict === 'UNKNOWN' && x.verdictTier === 'unknown_tier2_upstream_ok').length;
    const u3Cnt = arr.filter(x => x.verdict === 'UNKNOWN' && x.verdictTier !== 'unknown_tier2_upstream_ok').length;
    const fCnt = arr.filter(x => x.verdict === 'FAIL').length;
    const bDelay = arr.filter(x => x.kepcoBessZone?.status === 'delayed_connection').length;
    const bLarge = arr.filter(x => x.kepcoBessZone?.status === 'large_reinforcement').length;
    document.getElementById('live-sync-badge').textContent = `${payloadMeta.updatedAt} (${arr.length}件)`;
    document.getElementById('data-meta-line').textContent = `関西電力送配電 公式データ同期済 (${payloadMeta.updatedAt} / ${payloadMeta.modelVersion} / PASS:${pCnt}・上位通過:${u2Cnt}・直下ハザードNG:${hzNg})`;
    document.getElementById('actual-stats-text').innerHTML =
      `<span class="px-2 py-0.5 rounded bg-emerald-600 font-extrabold text-[11px]">${esc(payloadMeta.modelVersion || 'v2.0')}</span>` +
      `<span>全<b>${arr.length}</b>変電所 ｜ 🟢PASS <b>${pCnt}</b>件 / 🟡上位通過 <b>${u2Cnt}</b>件 / ⚪未計測 <b>${u3Cnt}</b>件 / 🔴FAIL <b>${fCnt}</b>件 ｜ 増強赤:${bLarge}･工事緑:${bDelay} ｜ 立地審査済<b>${infraCnt}</b>件 ｜ ハザード済<b>${hzOk}</b>件(NG:${hzNg})</span>`;
    updateTopDistributionBadge();
    if (manual) showToast(`最新データ（${arr.length}変電所 / PASS:${pCnt}件 / 上位通過:${u2Cnt}件）を再取得しました`);
  } catch (e) {
    showToast(`data/kepco_latest.json の取得に失敗しました: ${e.message}`, true);
  }
  renderTokyoDistControls(); renderPrefSelector(); executeSearch(false); populateFeedbackSubSelect();
}

function renderPrefSelector() {
  document.getElementById('pref-selector-grid').innerHTML = KEPCO_PREFS.map(p => {
    const cnt = substations.filter(s => s.pref === p).length, act = selectedPrefs.has(p), warn = (p === '和歌山県' || p === '三重県');
    return `<button type="button" onclick="togglePref('${p}')" class="pref-chip px-2.5 py-1 rounded-lg border text-xs font-bold transition flex items-center gap-1 ${act ? 'active shadow-sm' : (warn ? 'bg-rose-50 text-rose-700 border-rose-200' : 'bg-white text-slate-600 border-slate-300')}"><span>${warn ? '⚠' : ''}${p}</span><span class="text-[10px] px-1.5 rounded-full ${act ? 'bg-emerald-500 text-white' : 'bg-slate-100 text-slate-500'}">${cnt}</span></button>`;
  }).join('');
}
function togglePref(p) { selectedPrefs.has(p) ? selectedPrefs.delete(p) : selectedPrefs.add(p); renderPrefSelector(); executeSearch(false); }
function selectAllPrefs(all) { selectedPrefs = all ? new Set(KEPCO_PREFS) : new Set(); renderPrefSelector(); executeSearch(false); }
function selectFocusPrefs() { selectedPrefs = new Set(['滋賀県', '京都府', '奈良県', '兵庫県']); renderPrefSelector(); executeSearch(false); }

function applyPreset(mode) {
  selectAllPrefs(true);
  document.getElementById('q-reverse-gem').checked = false;
  document.getElementById('q-sleeping-only').checked = false;
  const hzEl = document.getElementById('q-exclude-direct-hazard');
  if (hzEl) hzEl.checked = (mode !== 'all');
  const n1El = document.getElementById('q-exclude-n1-le2');
  if (n1El) n1El.checked = false;
  const blEl = document.getElementById('q-exclude-bess-large');
  if (blEl) blEl.checked = false; // 赤エリアは初期OFF（バッジ警告）
  const bdEl = document.getElementById('q-exclude-bess-delay');
  if (bdEl) bdEl.checked = (mode !== 'all'); // 緑エリアは初期ON（1クリック解除可）
  const wzEl = document.getElementById('q-wz-only');
  if (wzEl) wzEl.checked = false;
  const vp = document.getElementById('q-verdict-pass');
  const vu2 = document.getElementById('q-verdict-unk2');
  const vu3 = document.getElementById('q-verdict-unk3');
  const vf = document.getElementById('q-verdict-fail');
  if (vp) vp.checked = true;
  if (vu2) vu2.checked = (mode !== 'high_conf' && mode !== 's_rank');
  if (vu3) vu3.checked = (mode === 'all');
  if (vf) vf.checked = (mode === 'all');
  document.getElementById('q-urbanplan').value = 'all';
  document.getElementById('q-zoning').value = 'all';
  document.getElementById('q-m2status').value = 'all';
  document.getElementById('q-coordacc').value = 'exact_only';
  document.getElementById('q-bank').value = 'any';
  document.getElementById('q-seismic').value = 'all';
  const vEl = document.getElementById('q-voltage');
  if (vEl) vEl.value = 'all';
  document.getElementById('q-sort').value = 'active_bn';
  document.getElementById('q-keyword').value = '';
  if (mode === 's_rank') { setScoreMode('total'); document.getElementById('q-coordacc').value = 'exact_only'; setMinScore(70); }
  else if (mode === 'high_conf') { setScoreMode('grid'); document.getElementById('q-m2status').value = 'high_conf'; document.getElementById('q-coordacc').value = 'all'; setMinScore(0); }
  else if (mode === 'kv77') { if (vEl) vEl.value = '77/6.6kV'; setMinScore(0); }
  else if (mode === 'non_line') { setScoreMode('total'); document.getElementById('q-urbanplan').value = 'non_line'; document.getElementById('q-coordacc').value = 'exact_only'; setMinScore(0); }
  else if (mode === 'ind_zone') { setScoreMode('total'); document.getElementById('q-zoning').value = 'ind_or_nearby'; document.getElementById('q-coordacc').value = 'exact_only'; setMinScore(0); }
  else if (mode === 'reverse_gem') { document.getElementById('q-reverse-gem').checked = true; setMinScore(0); }
  else if (mode === 'sleeping') { document.getElementById('q-sleeping-only').checked = true; document.getElementById('q-coordacc').value = 'exact_only'; setMinScore(0); }
  else if (mode === 'kansaifocus') { selectedPrefs = new Set(['滋賀県', '京都府', '奈良県', '兵庫県']); renderPrefSelector(); setMinScore(0); }
  else {
    selectedTokyoBands = new Set(['0_30', '30_60', '60_100', 'over_100']);
    renderTokyoDistControls(); renderTokyoRings();
    document.getElementById('q-coordacc').value = 'all'; setMinScore(0);
  }
}

function getQuery() {
  const hzEl = document.getElementById('q-exclude-direct-hazard');
  const n1El = document.getElementById('q-exclude-n1-le2');
  const blEl = document.getElementById('q-exclude-bess-large');
  const bdEl = document.getElementById('q-exclude-bess-delay');
  return {
    prefs: new Set(selectedPrefs), tokyoBands: new Set(selectedTokyoBands),
    showPass: document.getElementById('q-verdict-pass')?.checked ?? true,
    showUnk2: document.getElementById('q-verdict-unk2')?.checked ?? true,
    showUnk3: document.getElementById('q-verdict-unk3')?.checked ?? false,
    showFail: document.getElementById('q-verdict-fail')?.checked ?? false,
    minScore: Math.max(0, parseInt(document.getElementById('q-min-score')?.value || '0', 10) || 0),
    excludeDirectHazard: hzEl ? Boolean(hzEl.checked) : true,
    excludeN1Le2: n1El ? Boolean(n1El.checked) : false,
    excludeBessLarge: blEl ? Boolean(blEl.checked) : false,
    excludeBessDelay: bdEl ? Boolean(bdEl.checked) : true,
    reverseGem: Boolean(document.getElementById('q-reverse-gem')?.checked),
    sleepingOnly: Boolean(document.getElementById('q-sleeping-only')?.checked),
    wzOnly: Boolean(document.getElementById('q-wz-only')?.checked),
    urbanPlan: document.getElementById('q-urbanplan')?.value || 'all',
    zoning: document.getElementById('q-zoning')?.value || 'all',
    m2Status: document.getElementById('q-m2status')?.value || 'all',
    coordAcc: document.getElementById('q-coordacc')?.value || 'exact_only',
    bank: document.getElementById('q-bank')?.value || 'any',
    seismic: document.getElementById('q-seismic')?.value || 'all',
    voltage: document.getElementById('q-voltage')?.value || 'all',
    sibling: document.getElementById('q-sibling')?.value || 'any',
    sort: document.getElementById('q-sort')?.value || 'active_bn',
    keyword: (document.getElementById('q-keyword')?.value || '').trim().toLowerCase()
  };
}

function passesFilters(s, q) {
  if (!q.prefs.has(s.pref)) return false;
  const vi = getVerdictInfo(s);
  if (vi.isPass && !q.showPass) return false;
  if (vi.isUnk2 && !q.showUnk2) return false;
  if (vi.isUnk3 && !q.showUnk3) return false;
  if (vi.isFail && !q.showFail) return false;
  if (q.excludeBessLarge && s.kepcoBessZone?.status === 'large_reinforcement') return false;
  if (q.excludeBessDelay && s.kepcoBessZone?.status === 'delayed_connection') return false;
  if (q.excludeDirectHazard && s.hazard?.directHazard) return false;
  if (q.excludeN1Le2) {
    const n1i = getN1MarginInfo(s);
    if (n1i.isZero || n1i.val === null || n1i.val <= 2.0) return false;
  }
  if (q.tokyoBands.size < 4) {
    if (s.coordAccuracy === 'unlocated' || !q.tokyoBands.has(getTokyoBandKey(getTokyoDistKm(s)))) return false;
  }
  if (q.minScore > 0) {
    const abn = getActiveBN(s);
    if (abn === null || abn < q.minScore) return false;
  }
  if (q.reverseGem && !(vi.isPass && Number(s.genAvailable ?? 999) <= 3.0 && Number(vi.marginVal ?? 0) >= 10.0)) return false;
  if (q.sleepingOnly && !(s.infraMetrics && s.infraMetrics.sleepingCapacitySignal)) return false;
  if (q.wzOnly && !(s.welcomeZoneRef && s.welcomeZoneRef.matched)) return false;
  const uCat = s.urbanPlan?.category || null;
  if (q.urbanPlan === 'exclude_control' && uCat === 'control_area') return false;
  if (q.urbanPlan === 'non_line' && uCat !== 'non_line') return false;
  if (q.urbanPlan === 'non_line_outside' && uCat !== 'non_line' && uCat !== 'outside_area') return false;
  if (q.urbanPlan === 'urbanization_area' && uCat !== 'urbanization_area') return false;
  if (q.urbanPlan === 'control_area' && uCat !== 'control_area') return false;
  if (q.urbanPlan === 'outside_area' && uCat !== 'outside_area') return false;
  const zn = s.urbanPlan?.zoning || {}, zGrp = zn.group || null;
  if (q.zoning === 'ind_or_nearby' && !(zGrp === 'ind' || zn.hasIndustrialNearby)) return false;
  if (q.zoning === 'ind' && zGrp !== 'ind') return false;
  if (q.zoning === 'ind_white' && zGrp !== 'ind' && zGrp !== 'white') return false;
  if (q.zoning === 'exclude_res' && (zGrp === 'res' || zGrp === 'low_res')) return false;
  if (q.zoning === 'white' && zGrp !== 'white') return false;
  if (q.zoning === 'res_all' && zGrp !== 'res' && zGrp !== 'low_res') return false;
  const m2c = s.m2Confidence || s.dataConfidence || 'unknown_unverified';
  if (q.m2Status === 'high_conf' && !vi.isPass) return false;
  if (q.m2Status === 'dedicated_line' && m2c !== 'dedicated_line') return false;
  if (q.m2Status === 'mva_upper_bound' && m2c !== 'mva_upper_bound') return false;
  if (q.m2Status === 'flow_balance' && m2c !== 'flow_balance') return false;
  if (q.m2Status === 'upper_bounded' && m2c !== 'upper_bounded') return false;
  if (q.m2Status === 'has_hourly' && !vi.isPass && !vi.isUnk2) return false;
  if (q.voltage && q.voltage !== 'all' && s.voltageClass !== q.voltage) return false;
  if (q.coordAcc === 'exact_only' && !s.infraEvaluated) return false;
  if (q.coordAcc === 'unverified_only' && s.infraEvaluated) return false;
  if (q.bank === '2plus' && (Number(s.bankCount) || 1) < 2) return false;
  if (q.bank === '3plus' && (Number(s.bankCount) || 1) < 3) return false;
  if (q.seismic === 'exclude_high' && s.seismicRisk === 'high_risk') return false;
  if (q.seismic === 'inland_safe' && (s.seismicRisk === 'high_risk' || s.seismicRisk === 'caution')) return false;
  const sib = Number(s.upperSiblingCount || 1);
  if (q.sibling === 'le4' && sib > 4) return false;
  if (q.sibling === 'eq1' && sib !== 1) return false;
  if (q.keyword) {
    const spStr = Array.isArray(s.servedPrefs) ? s.servedPrefs.join(' ') : '';
    const upStr = `${s.urbanPlan?.label || ''} ${s.urbanPlan?.zoneName || ''} ${zn.name || ''} ${(zn.nearbyIndustrialNames || []).join(' ')}`;
    const hzStr = (s.hazard?.directReasons || []).join(' ');
    const hay = `${s.substationNo || ''} ${s.name} ${s.pref} ${s.municipality || ''} ${s.voltageClass || ''} ${spStr} ${s.nearestCity || ''} ${s.topologyPath || ''} ${upStr} ${hzStr} ${s.upperEquipDisplay || ''} ${s.matchedFlowCol || ''} ${s.verdictReasonLabel || ''} ${s.bottleneckReason || ''} ${s.officialMemo || ''}`.toLowerCase();
    if (!hay.includes(q.keyword)) return false;
  }
  return true;
}

function initMap() {
  if (mapInstance || typeof L === 'undefined') return;
  const gPale = L.tileLayer('https://cyberjapandata.gsi.go.jp/xyz/pale/{z}/{x}/{y}.png', { attribution: '地理院(淡色)', maxNativeZoom: 18, maxZoom: 19 });
  const gStd = L.tileLayer('https://cyberjapandata.gsi.go.jp/xyz/std/{z}/{x}/{y}.png', { attribution: '地理院(標準)', maxNativeZoom: 18, maxZoom: 19 });
  const gPho = L.tileLayer('https://cyberjapandata.gsi.go.jp/xyz/seamlessphoto/{z}/{x}/{y}.jpg', { attribution: '地理院 航空写真', maxNativeZoom: 18, maxZoom: 19 });
  const esriSat = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', { attribution: 'Esri World Imagery (撮影時期は地点別･参考画像)', maxNativeZoom: 18, maxZoom: 19 });
  baseLayers = { pale: gPale, std: gStd, photo: gPho, esri: esriSat };

  const hazOpts = { opacity: 0.72, maxNativeZoom: 17, maxZoom: 19, errorTileUrl: TRANSPARENT_TILE, attribution: 'ハザードマップポータルサイト' };
  const hFlood = L.tileLayer('https://disaportaldata.gsi.go.jp/raster/01_flood_l2_shinsuishin_data/{z}/{x}/{y}.png', hazOpts);
  const hLandslide = L.layerGroup([
    L.tileLayer('https://disaportaldata.gsi.go.jp/raster/05_dosekiryukeikaikuiki/{z}/{x}/{y}.png', hazOpts),
    L.tileLayer('https://disaportaldata.gsi.go.jp/raster/05_kyukeishakeikaikuiki/{z}/{x}/{y}.png', hazOpts),
    L.tileLayer('https://disaportaldata.gsi.go.jp/raster/05_jisuberikeikaikuiki/{z}/{x}/{y}.png', hazOpts)
  ]);
  const hTsunami = L.tileLayer('https://disaportaldata.gsi.go.jp/raster/04_tsunami_newlegend_data/{z}/{x}/{y}.png', hazOpts);
  hazardLayers = { flood: hFlood, landslide: hLandslide, tsunami: hTsunami };

  mapInstance = L.map('map', { center: [34.78, 135.50], zoom: 9, layers: [gPale], maxZoom: 19 });
  mapInstance.createPane('excludePane');
  const ep = mapInstance.getPane('excludePane');
  ep.style.zIndex = 380;
  ep.style.pointerEvents = 'none';
  mapInstance.createPane('kozuPane');
  const kp = mapInstance.getPane('kozuPane');
  kp.style.zIndex = 430;
  kp.style.pointerEvents = 'none';

  const overlayControlMap = { '🌊 洪水浸水想定(L2)': hFlood, '⛰ 土砂災害警戒区域': hLandslide, '🌊 津波浸水想定': hTsunami };
  if (typeof protomapsL !== 'undefined' && typeof protomapsL.leafletLayer === 'function') {
    try {
      const labelRules = [];
      if (typeof protomapsL.CenteredTextSymbolizer === 'function') {
        labelRules.push({
          dataLayer: 'fude',
          minzoom: 16,
          symbolizer: new protomapsL.CenteredTextSymbolizer({
            labelProps: ['地番'],
            fill: '#991b1b',
            stroke: '#ffffff',
            width: 2.5,
            font: '700 10px sans-serif'
          })
        });
      }
      kozuLayer = protomapsL.leafletLayer({
        url: AMX_KOZU_PMTILES_URL,
        pane: 'kozuPane',
        maxDataZoom: 16,
        minZoom: 14,
        maxZoom: 19,
        attribution: '法務省登記所備付地図データ(AMX Project / NARO)',
        paintRules: [{
          dataLayer: 'fude',
          minzoom: 14,
          symbolizer: new protomapsL.PolygonSymbolizer({
            fill: 'rgba(220, 38, 38, 0.04)',
            stroke: '#dc2626',
            width: (z) => (z >= 16 ? 1.45 : (z >= 15 ? 1.05 : 0.7))
          })
        }],
        labelRules
      });
      overlayControlMap['📜 公図(筆界･地番)'] = kozuLayer;
    } catch (e) {
      console.warn('Kozu PMTiles init failed:', e);
    }
  }

  L.control.layers(
    { '地理院 淡色': gPale, '地理院 標準': gStd, '🛰 地理院 航空写真': gPho, '🛰 ESRI衛星(参考)': esriSat },
    overlayControlMap,
    { position: 'topright' }
  ).addTo(mapInstance);
  tokyoRingLayer = L.layerGroup().addTo(mapInstance);
  urbanPolyLayer = L.layerGroup().addTo(mapInstance);
  zoningPolyLayer = L.layerGroup().addTo(mapInstance);
  excludeMapLayer = L.layerGroup().addTo(mapInstance);
  landZonesLayer = L.layerGroup().addTo(mapInstance);
  overlayLayer = L.layerGroup().addTo(mapInstance);
  clusterLayer = (typeof L.markerClusterGroup === 'function') ? L.markerClusterGroup({ maxClusterRadius: 40 }) : L.layerGroup();
  clusterLayer.addTo(mapInstance);
  landPinsLayer = L.layerGroup().addTo(mapInstance);
  mapInstance.on('baselayerchange', syncPhotoBtn);
  mapInstance.on('overlayadd overlayremove', () => { syncHazardBtns(); syncKozuBtn(); });
  renderTokyoRings();
  syncHazardBtns();
  syncKozuBtn();
  syncZoneBtns();
  initMapPenLayer();
}

function toggleKozuLayer() {
  initMap();
  if (!mapInstance) return;
  if (!kozuLayer) return showToast('公図レイヤーの読込ライブラリが利用できません', true);
  if (mapInstance.hasLayer(kozuLayer)) {
    mapInstance.removeLayer(kozuLayer);
  } else {
    mapInstance.addLayer(kozuLayer);
    if (mapInstance.getZoom() < 14) showToast('📜 公図ON：ズーム14以上で赤色の筆界線、16以上で地番が表示されます');
  }
  syncKozuBtn();
}

function syncKozuBtn() {
  if (!mapInstance) return;
  const b = document.getElementById('btn-toggle-kozu');
  const on = Boolean(kozuLayer && mapInstance.hasLayer(kozuLayer));
  if (b) {
    b.textContent = on ? '📜 公図(筆界): ON' : '📜 公図(筆界): OFF';
    b.className = on
      ? 'text-[11px] px-2.5 py-1 rounded bg-red-600 hover:bg-red-500 border border-red-400 font-bold text-white'
      : 'text-[11px] px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 border border-slate-600 font-bold text-slate-300';
  }
  const leg = document.getElementById('kozu-legend-row');
  if (leg) leg.classList.toggle('hidden', !on);
}

function toggleLandZonesOverlay() {
  showLandZones = !showLandZones;
  syncZoneBtns();
  renderLandZonesForSelected();
}

function toggleZoneFillMode() {
  zoneOutlineOnly = !zoneOutlineOnly;
  syncZoneBtns();
  renderLandZonesForSelected();
}

function toggleExcludeMapOverlay() {
  showExcludeMap = !showExcludeMap;
  syncZoneBtns();
  renderLandZonesForSelected();
}

function toggleZoneFilter(kind) {
  if (kind === 'non_agri_only') {
    zoneShowNonAgri = true; zoneShowWhiteFarm = false; zoneShowAochiEdge = false;
  } else if (kind === 'all') {
    zoneShowNonAgri = true; zoneShowWhiteFarm = true; zoneShowAochiEdge = true;
  } else if (kind === 'non_agri') {
    zoneShowNonAgri = !zoneShowNonAgri;
  } else if (kind === 'white_farm') {
    zoneShowWhiteFarm = !zoneShowWhiteFarm;
  } else if (kind === 'aochi_edge') {
    zoneShowAochiEdge = !zoneShowAochiEdge;
  } else if (kind === 'std_road') {
    zoneStdRoadOnly = !zoneStdRoadOnly;
  } else if (kind === 'ai_noise') {
    zoneHideAiNoise = !zoneHideAiNoise;
  }
  renderLandZonesForSelected();
}

function syncZoneBtns() {
  const b = document.getElementById('btn-toggle-zones');
  if (b) {
    b.textContent = showLandZones ? '🟩 建設可能ゾーン: ON' : '🟩 建設可能ゾーン: OFF';
    b.className = showLandZones
      ? 'text-[11px] px-2.5 py-1 rounded bg-lime-600 hover:bg-lime-500 border border-lime-400 font-bold text-white'
      : 'text-[11px] px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 border border-slate-600 font-bold text-slate-300';
  }
  const bo = document.getElementById('btn-zone-outline');
  if (bo) {
    bo.textContent = zoneOutlineOnly ? '🔲 ゾーン: 枠線のみ' : '🔲 ゾーン: 薄塗り';
    bo.className = zoneOutlineOnly
      ? 'text-[11px] px-2.5 py-1 rounded bg-amber-600 hover:bg-amber-500 border border-amber-400 font-bold text-white'
      : 'text-[11px] px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 border border-slate-600 font-bold text-slate-300';
  }
  const be = document.getElementById('btn-toggle-exclude-map');
  if (be) {
    be.textContent = showExcludeMap ? '🔍 除外理由: ON' : '🔍 除外理由: OFF';
    be.className = showExcludeMap
      ? 'text-[11px] px-2.5 py-1 rounded bg-fuchsia-600 hover:bg-fuchsia-500 border border-fuchsia-400 font-bold text-white'
      : 'text-[11px] px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 border border-slate-600 font-bold text-slate-300';
  }
  const leg = document.getElementById('zones-legend-row');
  if (leg) leg.classList.toggle('hidden', !showLandZones);
  const eleg = document.getElementById('exclude-legend-row');
  if (eleg) eleg.classList.toggle('hidden', !showExcludeMap);
}

function toggleHazardLayer(kind) {
  initMap();
  if (!mapInstance || !hazardLayers[kind]) return;
  const lyr = hazardLayers[kind];
  if (mapInstance.hasLayer(lyr)) mapInstance.removeLayer(lyr);
  else mapInstance.addLayer(lyr);
  syncHazardBtns();
}

function syncHazardBtns() {
  if (!mapInstance) return;
  const defs = [
    { key: 'flood',     id: 'btn-hazard-flood',     icon: '🌊', name: '洪水', onCls: 'bg-rose-600 hover:bg-rose-500 border-rose-400 text-white' },
    { key: 'landslide', id: 'btn-hazard-landslide', icon: '⛰', name: '土砂', onCls: 'bg-amber-600 hover:bg-amber-500 border-amber-400 text-white' },
    { key: 'tsunami',   id: 'btn-hazard-tsunami',   icon: '🌊', name: '津波', onCls: 'bg-cyan-600 hover:bg-cyan-500 border-cyan-400 text-white' }
  ];
  let anyOn = false;
  defs.forEach(d => {
    const b = document.getElementById(d.id), lyr = hazardLayers[d.key];
    const on = Boolean(lyr && mapInstance.hasLayer(lyr));
    if (on) anyOn = true;
    if (!b) return;
    b.textContent = `${d.icon} ${d.name}: ${on ? 'ON' : 'OFF'}`;
    b.className = on
      ? `text-[11px] px-2.5 py-1 rounded border font-bold ${d.onCls}`
      : 'text-[11px] px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 border border-slate-600 font-bold text-slate-300';
  });
  const leg = document.getElementById('hazard-legend-row');
  if (leg) leg.classList.toggle('hidden', !anyOn);
}

function renderTokyoRings() {
  if (!tokyoRingLayer) return;
  tokyoRingLayer.clearLayers();
  if (!showTokyoRings) return;
  const rings = [
    { km: 30,  band: '0_30',   color: '#9333ea', label: '大阪30km' },
    { km: 60,  band: '30_60',  color: '#0284c7', label: '大阪60km' },
    { km: 100, band: '60_100', color: '#0d9488', label: '大阪100km' }
  ];
  const restrict = selectedTokyoBands.size < 4;
  rings.forEach(r => {
    const isActive = !restrict || selectedTokyoBands.has(r.band);
    L.circle([TOKYO_ORIGIN.lat, TOKYO_ORIGIN.lng], {
      radius: r.km * 1000, color: r.color, weight: isActive ? 2.2 : 1.1,
      dashArray: isActive ? '8,6' : '4,8', opacity: isActive ? 0.85 : 0.35, fill: false, interactive: false
    }).addTo(tokyoRingLayer);
    const lblIcon = L.divIcon({
      className: '',
      html: `<div style="display:inline-block;padding:1px 6px;border-radius:9999px;background:rgba(255,255,255,0.9);border:1.5px solid ${r.color};color:${r.color};font-size:10px;font-weight:900;white-space:nowrap;opacity:${isActive ? 1 : 0.45};pointer-events:none;">${r.label}</div>`,
      iconSize: [0, 0], iconAnchor: [28, 8]
    });
    L.marker([TOKYO_ORIGIN.lat + (r.km / 111.0), TOKYO_ORIGIN.lng], { icon: lblIcon, interactive: false, zIndexOffset: 200 }).addTo(tokyoRingLayer);
  });
  const originIcon = L.divIcon({
    className: '',
    html: `<div style="padding:1px 5px;border-radius:6px;background:#0f172a;color:#fff;font-size:9px;font-weight:900;white-space:nowrap;border:1px solid #fff;box-shadow:0 1px 4px rgba(0,0,0,0.4);">🏯大阪駅</div>`,
    iconSize: [0, 0], iconAnchor: [22, 8]
  });
  L.marker([TOKYO_ORIGIN.lat, TOKYO_ORIGIN.lng], { icon: originIcon, interactive: false, zIndexOffset: 210 }).addTo(tokyoRingLayer);
}

function toggleTokyoRings() {
  showTokyoRings = !showTokyoRings;
  const b = document.getElementById('btn-toggle-tokyo-rings');
  b.textContent = showTokyoRings ? '⭕ 大阪円: ON' : '⭕ 大阪円: OFF';
  b.className = showTokyoRings ? 'text-[11px] px-2.5 py-1 rounded bg-sky-700 hover:bg-sky-600 border border-sky-400 font-bold text-white' : 'text-[11px] px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 border border-slate-600 font-bold text-slate-300';
  renderTokyoRings();
}

function togglePinColorMode() {
  pinColorMode = (pinColorMode === 'rank') ? 'urban' : 'rank';
  const b = document.getElementById('btn-pin-color-mode');
  b.textContent = pinColorMode === 'urban' ? '🎨 ピン: 都計4色' : '🎨 ピン: ランク';
  b.className = pinColorMode === 'urban' ? 'text-[11px] px-2.5 py-1 rounded bg-emerald-600 border border-emerald-400 text-white font-bold' : 'text-[11px] px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 border border-slate-600 font-bold text-white';
  renderMapMarkers();
}

function toggleUrbanPolyOverlay() {
  showUrbanPolygons = !showUrbanPolygons;
  const b = document.getElementById('btn-toggle-urban-poly');
  b.textContent = showUrbanPolygons ? '🗺 都計4分類: ON' : '🗺 都計4分類: OFF';
  b.className = showUrbanPolygons ? 'text-[11px] px-2.5 py-1 rounded bg-emerald-700 hover:bg-emerald-600 border border-emerald-500 font-bold text-white' : 'text-[11px] px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 border border-slate-600 font-bold text-slate-300';
  renderOverlayAndLandPins();
}

function toggleZoningPolyOverlay() {
  showZoningPolygons = !showZoningPolygons;
  const b = document.getElementById('btn-toggle-zoning-poly');
  b.textContent = showZoningPolygons ? '🏭 用途地域: ON' : '🏭 用途地域: OFF';
  b.className = showZoningPolygons ? 'text-[11px] px-2.5 py-1 rounded bg-indigo-600 hover:bg-indigo-500 border border-indigo-400 font-bold text-white' : 'text-[11px] px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 border border-slate-600 font-bold text-slate-300';
  renderOverlayAndLandPins();
}

function toggleQuickPhoto() {
  initMap();
  if (!mapInstance) return;
  if (mapInstance.hasLayer(baseLayers.photo)) {
    mapInstance.removeLayer(baseLayers.photo); mapInstance.addLayer(baseLayers.esri);
  } else if (mapInstance.hasLayer(baseLayers.esri)) {
    mapInstance.removeLayer(baseLayers.esri); mapInstance.addLayer(baseLayers.pale);
  } else {
    mapInstance.removeLayer(baseLayers.pale); mapInstance.removeLayer(baseLayers.std); mapInstance.addLayer(baseLayers.photo);
  }
  syncPhotoBtn();
}
function syncPhotoBtn() {
  const b = document.getElementById('btn-base-photo');
  if (!b || !mapInstance) return;
  if (mapInstance.hasLayer(baseLayers.esri)) {
    b.textContent = '🛰 ESRI衛星(参考)';
    b.className = 'text-[11px] px-2.5 py-1 rounded bg-teal-600 border border-teal-400 text-white font-bold';
  } else if (mapInstance.hasLayer(baseLayers.photo)) {
    b.textContent = '🛰 地理院写真';
    b.className = 'text-[11px] px-2.5 py-1 rounded bg-blue-600 border border-blue-400 text-white font-bold';
  } else {
    b.textContent = '🛰 航空写真';
    b.className = 'text-[11px] px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 border border-slate-600 font-bold text-white';
  }
}

function toggleLandPinsOverlay() {
  showLandPins = !showLandPins;
  const b = document.getElementById('btn-toggle-land');
  b.textContent = showLandPins ? '📍 土地ピン: ON' : '📍 土地ピン: OFF';
  b.className = showLandPins ? 'text-[11px] px-2.5 py-1 rounded bg-rose-600 border border-rose-400 text-white font-bold' : 'text-[11px] px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 border border-slate-600 font-bold text-slate-300';
  renderOverlayAndLandPins();
}

function getVerdictSortOrder(s) {
  const vi = getVerdictInfo(s);
  if (vi.isPass) return 0;
  if (vi.isUnk2) return 1;
  if (vi.isUnk3) return 2;
  return 3;
}

function executeSearch(user = false) {
  initMap();
  const q = getQuery();
  if (!q.prefs.size || !q.tokyoBands.size) {
    lastResults = [];
    renderMapMarkers(); renderRankingList(); renderQuickInspectDock();
    document.getElementById('search-summary-status').textContent = !q.tokyoBands.size ? '大阪距離圏を1つ以上チェックしてください' : '府県を1つ以上選択してください';
    document.getElementById('map-hit-badge').textContent = '0件';
    return;
  }
  const matched = substations.filter(s => passesFilters(s, q));
  matched.sort((a, b) => {
    if (q.sort === 'tokyo_asc') return ((getTokyoDistKm(a) ?? 9999) - (getTokyoDistKm(b) ?? 9999)) || (getVerdictSortOrder(a) - getVerdictSortOrder(b));
    if (q.sort === 'margin') return (getVerdictSortOrder(a) - getVerdictSortOrder(b)) || (Number(getVerdictInfo(b).marginVal ?? -999) - Number(getVerdictInfo(a).marginVal ?? -999)) || (getActiveBNNum(b) - getActiveBNNum(a));
    if (q.sort === 'sim_min') return (getVerdictSortOrder(a) - getVerdictSortOrder(b)) || (Number(b.sim2mw_min_margin_mw ?? -999) - Number(a.sim2mw_min_margin_mw ?? -999)) || (getActiveBNNum(b) - getActiveBNNum(a));
    if (q.sort === 'upstream_rem') return (Number(b.upstreamMinRemMW ?? -999) - Number(a.upstreamMinRemMW ?? -999)) || (Number(a.upstreamMaxUtilPct ?? 999) - Number(b.upstreamMaxUtilPct ?? 999));
    if (q.sort === 'gen_asc') return (Number(a.genAvailable ?? 999) - Number(b.genAvailable ?? 999)) || (getVerdictSortOrder(a) - getVerdictSortOrder(b));
    // 既定: 判定区分（PASS → UNKNOWN上位通過 → UNKNOWN未計測 → FAIL）順
    // PASS内は参考スコア順、UNKNOWN内は「上位系統の余裕度（根拠ある基準のみ）」順
    const vo = getVerdictSortOrder(a) - getVerdictSortOrder(b);
    if (vo !== 0) return vo;
    if (getVerdictInfo(a).isPass) {
      if (scoreMode === 'total') return ((b.infraEvaluated ? 1 : 0) - (a.infraEvaluated ? 1 : 0)) || (getActiveBNNum(b) - getActiveBNNum(a)) || (Number(getVerdictInfo(b).marginVal ?? -1) - Number(getVerdictInfo(a).marginVal ?? -1));
      return (Number(getGridBN(b) ?? -1) - Number(getGridBN(a) ?? -1)) || (Number(getVerdictInfo(b).marginVal ?? -1) - Number(getVerdictInfo(a).marginVal ?? -1));
    }
    // UNKNOWN / FAIL: 上位系統の残余MW降順 → 上位負荷率昇順 → 運用容量降順
    return (Number(b.upstreamMinRemMW ?? -999) - Number(a.upstreamMinRemMW ?? -999)) || (Number(a.upstreamMaxUtilPct ?? 999) - Number(b.upstreamMaxUtilPct ?? 999)) || (Number(b.opCapacity || 0) - Number(a.opCapacity || 0));
  });
  lastResults = matched;
  if (!matched.some(x => x.id === selectedId)) selectedId = matched[0]?.id || null;
  const passCnt = matched.filter(x => getVerdictInfo(x).isPass).length;
  const unk2Cnt = matched.filter(x => getVerdictInfo(x).isUnk2).length;
  const nlCnt = matched.filter(x => x.urbanPlan?.category === 'non_line').length;
  const indCnt = matched.filter(x => x.urbanPlan?.zoning?.hasIndustrialNearby).length;
  const hzExcludedTxt = q.excludeDirectHazard ? '🌊直下ハザード自動除外ON' : '⚠直下ハザード含む';
  const bandLbl = q.tokyoBands.size === 4 ? '全域' : TOKYO_BAND_DEFS.filter(d => q.tokyoBands.has(d.key)).map(d => d.label).join('＋');
  const totalPassAll = substations.filter(x => getVerdictInfo(x).isPass).length;
  const hiddenPassCnt = Math.max(0, totalPassAll - passCnt);
  const hiddenPassGreen = q.excludeBessDelay ? substations.filter(x => getVerdictInfo(x).isPass && x.kepcoBessZone?.status === 'delayed_connection').length : 0;
  const hiddenPassUnloc = q.coordAcc === 'exact_only' ? substations.filter(x => getVerdictInfo(x).isPass && !x.infraEvaluated).length : 0;
  const hiddenPassHtml = hiddenPassCnt > 0
    ? ` ｜ <span class="text-amber-700 font-extrabold" title="緑マップ除外・座標未確定・ハザード・距離圏等のフィルタにより現在の画面から隠れているPASS件数">⚠除外中のPASS:<b>${hiddenPassCnt}</b>件${hiddenPassGreen > 0 || hiddenPassUnloc > 0 ? `(うち緑マップ:${hiddenPassGreen}･位置未確定:${hiddenPassUnloc})` : ''}</span>`
    : '';
  document.getElementById('search-summary-status').innerHTML = `全${substations.length}件中 <span class="text-emerald-700 font-extrabold text-sm">${matched.length}件ヒット</span>（🟢PASS:<b>${passCnt}</b>${hiddenPassHtml} ｜ 🟡上位通過:<b>${unk2Cnt}</b> ｜ ${hzExcludedTxt} ｜ 🏯${esc(bandLbl)} ｜ 🟩非線引き:<b>${nlCnt}</b> ｜ 🏭工業圏:<b>${indCnt}</b>）`;
  document.getElementById('map-hit-badge').textContent = `${matched.length}件`;
  document.getElementById('ranking-subtitle').textContent = `条件一致 ${matched.length}件中 上位${Math.min(120, matched.length)}件を表示（PASS→上位通過順）`;
  renderMapMarkers(); renderRankingList(); renderQuickInspectDock();
  if (mapInstance) setTimeout(() => { mapInstance.invalidateSize(); if (user) fitSearchMarkers(); }, 60);
  if (user) showToast(`${matched.length}変電所を抽出しました（PASS ${passCnt}件 / 上位通過 ${unk2Cnt}件）`);
}

function getSelectedSubstation() { return lastResults.find(x => x.id === selectedId) || substations.find(x => x.id === selectedId) || null; }

function renderMapMarkers() {
  if (!clusterLayer) return;
  clusterLayer.clearLayers();
  lastResults.forEach((it, idx) => {
    const lat = Number(it.lat), lng = Number(it.lng);
    if (isNaN(lat) || isNaN(lng)) return;
    const vi = getVerdictInfo(it), abn = getActiveBN(it), rk = abn != null ? getRankFromBN(abn) : '—', ca = getCoordAccMeta(it.coordAccuracy);
    const ui = getUrbanInfo(it), zi = getZoningInfo(it), hi = getHazardInfo(it), n1i = getN1MarginInfo(it), tkm = getTokyoDistKm(it);
    const pinBg = hi.directHazard ? '#dc2626' : (pinColorMode === 'urban' ? (ui.hasData ? ui.hex : '#94a3b8') : vi.pinHex);
    const pinBottom = vi.isPass ? (abn != null ? String(abn) : 'OK') : (vi.isUnk2 ? 'T2' : (vi.isFail ? 'NG' : '?'));
    const icon = L.divIcon({
      className: '',
      html: `<div class="custom-pin ${it.id === selectedId ? 'selected' : ''}" style="width:32px;height:32px;background:${pinBg};border:${ca.exact ? '2px solid #fff' : '2px dashed #fef08a'};"><span style="font-size:9px;">#${idx + 1}</span><span style="font-size:10px;">${pinBottom}</span></div>`,
      iconSize: [32, 32], iconAnchor: [16, 16]
    });
    const im = it.infraMetrics || {};
    const infLine = it.infraEvaluated ? `土地M3:${getMod(it,'m3')} (光${im.nearestFiberBackboneKm ?? '-'}km) / M4:${getMod(it,'m4')} (生活道${im.resRoad1kmKm ?? '-'}km/工業${im.industrialAreaHa}ha)` : '⚠ M3/M4未審査（座標確定待ち）';
    const urbanLine = `都計: <b>${ui.icon}${esc(ui.short)}</b> / 用途: <b>${zi.icon}${esc(zi.short)}</b>${zi.hasIndustrialNearby && zi.group !== 'ind' ? ' (周辺工業あり)' : ''}`;
    const hazLine = `ハザード: <b>${esc(hi.shortLabel)}</b>`;
    const scoreStr = vi.isPass ? `PASS(参考:${abn ?? '-'} / ${vi.bandLbl})` : esc(vi.shortBadge);
    const marginLine = vi.isPass
      ? `実績ベース余力:${vi.marginText} (先約未反映) / 発電空:${it.genAvailable}MW${n1i.tooltipHtml}`
      : `実績ベース余力:<b>${esc(vi.marginText)}</b>${it.upstreamRemainingSlots != null ? ` / 上位残枠:${it.upstreamRemainingSlots}件` : ''}`;
    L.marker([lat, lng], { icon })
      .bindTooltip(`<b>#${idx + 1} ${esc(it.name)}</b> (${esc(it.pref)} / 🏯大阪${tkm ?? '-'}km)<br><b>${scoreStr}</b> | ${hazLine}<br>${urbanLine}<br>${marginLine}<br>${infLine}`, { direction: 'top', offset: [0, -14] })
      .on('click', (e) => { if (e && e.originalEvent) L.DomEvent.stopPropagation(e); handleSubstationClick(it.id, true); })
      .on('dblclick', (e) => { if (e && e.originalEvent) L.DomEvent.stopPropagation(e); clearTimeout(__pendingFocusZoomTimer); openDiagnose(it.id); })
      .addTo(clusterLayer);
  });
  renderOverlayAndLandPins();
}

function renderOverlayAndLandPins() {
  if (overlayLayer) overlayLayer.clearLayers();
  if (urbanPolyLayer) urbanPolyLayer.clearLayers();
  if (zoningPolyLayer) zoningPolyLayer.clearLayers();
  if (landPinsLayer) landPinsLayer.clearLayers();
  const s = getSelectedSubstation();
  if (!s || !mapInstance || isNaN(Number(s.lat))) {
    if (landZonesLayer) landZonesLayer.clearLayers();
    if (excludeMapLayer) excludeMapLayer.clearLayers();
    renderZoneInspectDock(null);
    return;
  }
  const placedLabels = [];

  if (showUrbanPolygons && urbanPolyLayer) {
    const ui = getUrbanInfo(s);
    const order = { outside_area: 0, non_line: 1, control_area: 2, urbanization_area: 3 };
    [...ui.polygons].sort((a, b) => (order[a.category] || 0) - (order[b.category] || 0)).forEach(p => {
      const shape = Array.isArray(p.rings) && p.rings.length ? p.rings : (Array.isArray(p.coords) && p.coords.length >= 3 ? p.coords : null);
      if (!shape) return;
      const cat = p.category || ui.category, meta = URBAN_PLAN_META[cat] || ui, col = p.color || meta.hex || '#10b981';
      const fillOp = showZoningPolygons ? 0.14 : 0.28;
      const style = cat === 'control_area'
        ? { color: '#dc2626', weight: 2.2, dashArray: '6,4', opacity: 0.95, fillColor: '#ef4444', fillOpacity: fillOp }
        : (cat === 'urbanization_area' ? { color: '#1d4ed8', weight: 2.4, opacity: 0.98, fillColor: '#2563eb', fillOpacity: fillOp + 0.04 } : { color: '#047857', weight: 2.2, opacity: 0.95, fillColor: '#10b981', fillOpacity: fillOp });
      L.polygon(shape, style).bindTooltip(`<b>${meta.icon || ''} ${esc(p.label || meta.label)}</b>${ui.zoneName ? `<br>${esc(ui.zoneName)}` : ''}`, { sticky: true }).addTo(urbanPolyLayer);
      if (Array.isArray(p.labelPos) && p.labelPos.length === 2) {
        const [la, ln] = p.labelPos;
        if (!placedLabels.some(pl => Math.hypot(pl.la - la, pl.ln - ln) < 0.0042)) {
          placedLabels.push({ la, ln });
          const lblIcon = L.divIcon({ className: '', html: `<div style="display:inline-flex;align-items:center;gap:2px;padding:1.5px 6px;border-radius:9999px;background:rgba(255,255,255,0.92);border:1.5px solid ${col};color:${col};font-size:10px;font-weight:900;white-space:nowrap;box-shadow:0 1px 4px rgba(15,23,42,0.28);pointer-events:none;">${meta.icon || ''}${esc(p.label || meta.label || '')}</div>`, iconSize: [0, 0], iconAnchor: [36, 10] });
          L.marker([la, ln], { icon: lblIcon, interactive: false, zIndexOffset: 290 }).addTo(urbanPolyLayer);
        }
      }
    });
  }

  if (showZoningPolygons && zoningPolyLayer) {
    const zi = getZoningInfo(s);
    const zOrder = { low_res: 1, res: 2, comm: 3, ind: 4 };
    [...zi.polygons].sort((a, b) => (zOrder[a.group] || 0) - (zOrder[b.group] || 0)).forEach(p => {
      const shape = Array.isArray(p.rings) && p.rings.length ? p.rings : null;
      if (!shape) return;
      const grp = p.group || zi.group, meta = ZONING_GROUP_META[grp] || zi, col = p.color || meta.hex || '#4f46e5';
      const style = grp === 'ind' ? { color: '#3730a3', weight: 2.6, opacity: 1.0, fillColor: '#4f46e5', fillOpacity: 0.36 }
        : (grp === 'comm' ? { color: '#b45309', weight: 2.0, opacity: 0.95, fillColor: '#f59e0b', fillOpacity: 0.28 }
        : (grp === 'low_res' ? { color: '#881337', weight: 2.0, dashArray: '3,3', opacity: 0.95, fillColor: '#9f1239', fillOpacity: 0.30 } : { color: '#be185d', weight: 1.8, opacity: 0.9, fillColor: '#ec4899', fillOpacity: 0.24 }));
      L.polygon(shape, style).bindTooltip(`<b>${meta.icon || ''} 用途地域：${esc(p.name || meta.label)}</b><br><span style="font-size:11px;">${esc(meta.suitability || '')}</span>`, { sticky: true }).addTo(zoningPolyLayer);
      if (Array.isArray(p.labelPos) && p.labelPos.length === 2) {
        const [la, ln] = p.labelPos;
        if (!placedLabels.some(pl => Math.hypot(pl.la - la, pl.ln - ln) < 0.0038)) {
          placedLabels.push({ la, ln });
          const lblIcon = L.divIcon({ className: '', html: `<div style="display:inline-flex;align-items:center;gap:2px;padding:1.5px 6px;border-radius:6px;background:${col};color:#fff;border:1.5px solid #fff;font-size:10px;font-weight:900;white-space:nowrap;box-shadow:0 2px 5px rgba(15,23,42,0.38);pointer-events:none;">${meta.icon || ''}${esc(p.shortName || p.name || meta.short || '')}</div>`, iconSize: [0, 0], iconAnchor: [30, 10] });
          L.marker([la, ln], { icon: lblIcon, interactive: false, zIndexOffset: 320 }).addTo(zoningPolyLayer);
        }
      }
    });
  }

  L.circle([Number(s.lat), Number(s.lng)], { radius: 1000, color: '#0ea5e9', weight: 1.8, dashArray: '5,5', fill: false, interactive: false }).addTo(overlayLayer);
  L.circle([Number(s.lat), Number(s.lng)], { radius: 1500, color: '#0f172a', weight: 1.4, dashArray: '6,6', fill: false, interactive: false }).addTo(overlayLayer);

  if (showLandPins) {
    getCandidatesForSub(s).forEach((c, idx) => {
      const icon = L.divIcon({ className: '', html: `<div class="land-pin" style="width:26px;height:26px;"><span style="font-size:10px;">${idx + 1}</span></div>`, iconSize: [26, 26], iconAnchor: [13, 13] });
      const rm = c.routeMetrics || {};
      L.marker([c.lat, c.lng], { icon, zIndexOffset: 600 }).bindTooltip(`<b>📍補助土地#${idx + 1}</b> ${esc(c.title)}<br>実道路:${rm.roadDistM ?? '-'}m / M6:${c.modules?.m6 ?? '-'} / 最終BN:${c.finalBottleneckIndex ?? '-'}`, { direction: 'top' }).addTo(landPinsLayer);
    });
  }

  renderLandZonesForSelected();
}

/* ==================== Phase 3-B ゾーン1クリック◯✕評価DB ==================== */
function makeZoneFbKey(subId, zoneId) { return `${subId}::${zoneId}`; }
function getZoneOwnerLabelMeta(key) { return ZONE_OWNER_LABELS.find(x => x.key === key) || null; }

function loadZoneFeedbackDB() {
  try {
    const raw = localStorage.getItem(ZONE_FB_STORAGE_KEY);
    const parsed = raw ? JSON.parse(raw) : {};
    zoneFeedbackMap = (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) ? parsed : {};
  } catch {
    zoneFeedbackMap = {};
  }
}

async function mergeRepoZoneFeedbackJson() {
  try {
    const res = await fetch(`./data/zone_feedback.json?t=${Date.now()}`, { cache: 'no-store' });
    if (!res.ok) return;
    const json = await res.json();
    const arr = Array.isArray(json) ? json : (json.records || []);
    arr.forEach(r => {
      if (!r || !r.zoneKey || !r.ownerLabel) return;
      if (!zoneFeedbackMap[r.zoneKey]) zoneFeedbackMap[r.zoneKey] = r;
    });
  } catch {}
}

function saveZoneFeedbackDB() {
  try { localStorage.setItem(ZONE_FB_STORAGE_KEY, JSON.stringify(zoneFeedbackMap)); } catch (e) { showToast('ゾーン評価の保存エラー: ' + e.message, true); }
}

function setZoneOwnerFeedback(subId, zoneId, ownerLabelKey) {
  const gj = landZonesCache[subId];
  const ft = gj ? (gj.features || []).find(f => f.properties?.featureType === 'land_zone' && f.properties?.zoneId === zoneId) : null;
  const p = ft?.properties;
  if (!p) return;
  const zkey = makeZoneFbKey(subId, zoneId);
  const memoVal = (document.getElementById('zone-fb-memo')?.value || '').trim();
  const prev = zoneFeedbackMap[zkey];
  zoneFeedbackMap[zkey] = {
    zoneKey: zkey,
    subId,
    subName: p.subName || '',
    pref: p.pref || '',
    zoneId,
    rank: p.rank,
    ownerLabel: ownerLabelKey,
    memo: memoVal || (prev?.memo || ''),
    centerLat: p.centerLat,
    centerLng: p.centerLng,
    snapshot: {
      subId, areaM2: p.areaM2, maxInscribedDiamM: p.maxInscribedDiamM, rectRatio: p.rectRatio,
      routeDistM: p.routeDistM, roadAccess: p.roadAccess, footprintRoadDistM: p.footprintRoadDistM,
      slopeMedianDeg: p.slopeMedianDeg, elevDiffM: p.elevDiffM, bldgCount50m: p.bldgCount50m,
      nearestLargeBldgDistM: p.nearestLargeBldgDistM ?? null, largeBldgPavedFlag: Boolean(p.largeBldgPavedFlag),
      winterNdviMedian: p.winterNdviMedian, forestOsmPct: p.forestOsmPct, farmOsmPct: p.farmOsmPct,
      solarAdjacent: Boolean(p.solarAdjacent), agriClass: p.agriClass, gisScore: p.gisScore ?? p.score, score: p.score,
      visionLabel: p.visionAI?.label || 'AI_UNKNOWN', visionConfidence: p.visionAI?.confidence ?? null,
      visionAI: p.visionAI || null
    },
    updatedAt: new Date().toISOString()
  };
  saveZoneFeedbackDB();
  const meta = getZoneOwnerLabelMeta(ownerLabelKey);
  showToast(`候補 #${p.rank} を「${meta ? meta.label : ownerLabelKey}」として保存しました（累計 ${Object.keys(zoneFeedbackMap).length}件）`);
  renderLandZonesForSelected();
}

function saveZoneFeedbackMemoOnly(subId, zoneId) {
  const zkey = makeZoneFbKey(subId, zoneId);
  const memoVal = (document.getElementById('zone-fb-memo')?.value || '').trim();
  if (!zoneFeedbackMap[zkey]) return showToast('先に上の◯✕評価ボタンを1つ押してください', true);
  zoneFeedbackMap[zkey].memo = memoVal;
  zoneFeedbackMap[zkey].updatedAt = new Date().toISOString();
  saveZoneFeedbackDB();
  showToast('評価メモを更新しました');
}

function clearZoneOwnerFeedback(subId, zoneId) {
  const zkey = makeZoneFbKey(subId, zoneId);
  if (!zoneFeedbackMap[zkey]) return;
  delete zoneFeedbackMap[zkey];
  saveZoneFeedbackDB();
  showToast('この候補の評価をクリアしました');
  renderLandZonesForSelected();
}

function exportZoneFeedbackJSON() {
  const stripMemo = Boolean(document.getElementById('zone-fb-strip-memo')?.checked);
  const recs = Object.values(zoneFeedbackMap).map(r => stripMemo ? { ...r, memo: '' } : r);
  const payload = {
    version: 'v3.0',
    updatedAt: new Date().toISOString(),
    count: recs.length,
    memoStripped: stripMemo,
    records: recs
  };
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'zone_feedback.json';
  a.click();
  showToast(`学習用ゾーン評価DB（${recs.length}件${stripMemo ? '・メモ除外済' : ''}）を出力しました`);
}

function importZoneFeedbackJSON(ev) {
  const f = ev.target.files?.[0];
  if (!f) return;
  const rd = new FileReader();
  rd.onload = e => {
    try {
      const parsed = JSON.parse(e.target.result);
      const arr = Array.isArray(parsed) ? parsed : (parsed.records || []);
      if (!Array.isArray(arr)) throw new Error('配列形式ではありません');
      let added = 0;
      arr.forEach(r => {
        if (!r || !r.zoneKey || !r.ownerLabel) return;
        if (!zoneFeedbackMap[r.zoneKey]) added++;
        zoneFeedbackMap[r.zoneKey] = r;
      });
      saveZoneFeedbackDB();
      renderLandZonesForSelected();
      showToast(`ゾーン評価JSONを取込みました（新規${added}件 / 合計${Object.keys(zoneFeedbackMap).length}件）`);
    } catch (err) {
      showToast('ゾーン評価JSON読込エラー: ' + err.message, true);
    }
  };
  rd.readAsText(f, 'utf-8');
  ev.target.value = '';
}

function getZoneVisionInfo(p) {
  const v = (p && typeof p.visionAI === 'object' && p.visionAI) ? p.visionAI : null;
  const lbl = (v && v.label && VISION_LABEL_META[v.label]) ? v.label : 'AI_UNKNOWN';
  const m = VISION_LABEL_META[lbl];
  return {
    hasData: Boolean(v && v.status === 'ok'),
    label: lbl,
    labelJa: v?.labelJa || m.labelJa,
    shortJa: v?.shortJa || m.labelJa,
    badgeCls: m.badgeCls,
    confidence: v?.confidence != null ? Number(v.confidence) : null,
    reason: v?.reason || '未判定（Phase 3 Vision AI未実行）',
    autoExclude: Boolean(v?.autoExclude),
    model: v?.model || ''
  };
}

function getRoadAccessText(ra) {
  if (ra === 'standard') return '公道標準';
  if (ra === 'semi_access') return '🟡準接道(10-25m)';
  return '⚠狭隘路/農道';
}

/* ==================== 建設可能ゾーン (Phase 3 3色クロス＋Vision AI＋◯✕評価) 描画＆検品ドック ==================== */
function getZoneAgriBucket(p) {
  const ac = p?.agriClass || '';
  if (ac === 'non_agri') return 'non_agri';
  if (ac === 'white_farm_hatake' || ac === 'white_farm_ta' || ac === 'white_farm') return 'white_farm';
  if (ac === 'aochi_edge') return 'aochi_edge';
  return 'non_agri'; // Phase 1 互換
}

function getZoneColors(p) {
  if (p?.visionAI?.autoExclude) {
    return { stroke: '#e11d48', fill: '#f43f5e', badgeBg: '#be123c', chipCls: 'border-rose-400 text-rose-900 bg-rose-50' };
  }
  const ac = p?.agriClass || '';
  if (ac === 'non_agri') return { stroke: '#15803d', fill: '#22c55e', badgeBg: '#15803d', chipCls: 'border-emerald-400 text-emerald-950 bg-emerald-50' };
  if (ac === 'white_farm_hatake' || ac === 'white_farm_ta' || ac === 'white_farm') return { stroke: '#a16207', fill: '#eab308', badgeBg: '#ca8a04', chipCls: 'border-yellow-400 text-yellow-950 bg-yellow-50' };
  if (ac === 'aochi_edge') return { stroke: '#c2410c', fill: '#f97316', badgeBg: '#ea580c', chipCls: 'border-orange-400 text-orange-950 bg-orange-50' };
  // Phase 1 互換配色
  const t = p?.tier;
  return t === 'tier1'
    ? { stroke: '#16a34a', fill: '#22c55e', badgeBg: '#16a34a', chipCls: 'border-emerald-400 text-emerald-950 bg-emerald-50' }
    : (t === 'tier2' ? { stroke: '#d97706', fill: '#f59e0b', badgeBg: '#d97706', chipCls: 'border-amber-400 text-amber-950 bg-amber-50' } : { stroke: '#64748b', fill: '#94a3b8', badgeBg: '#64748b', chipCls: 'border-slate-300 text-slate-700 bg-slate-50' });
}

function zonePassesUiFilter(p) {
  if (zoneHideAiNoise && p?.visionAI?.autoExclude) return false;
  const bk = getZoneAgriBucket(p);
  if (bk === 'non_agri' && !zoneShowNonAgri) return false;
  if (bk === 'white_farm' && !zoneShowWhiteFarm) return false;
  if (bk === 'aochi_edge' && !zoneShowAochiEdge) return false;
  if (zoneStdRoadOnly && p.roadAccess !== 'standard') return false;
  return true;
}

async function renderLandZonesForSelected() {
  if (!landZonesLayer) return;
  landZonesLayer.clearLayers();
  if (excludeMapLayer) excludeMapLayer.clearLayers();
  const s = getSelectedSubstation();
  const meta = getZoneMetaForSub(s);
  if (!s || !meta) {
    currentZoneSubId = null; selectedZoneId = null;
    renderZoneInspectDock(null);
    return;
  }
  const subId = s.id;
  if (currentZoneSubId !== subId) {
    currentZoneSubId = subId;
    selectedZoneId = null;
  }
  let gj = landZonesCache[subId];
  if (!gj) {
    try {
      const url = `./${meta.file || `data/land_zones/${subId}.geojson`}?t=${Date.now()}`;
      const res = await fetch(url, { cache: 'no-store' });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      gj = await res.json();
      landZonesCache[subId] = gj;
    } catch (e) {
      console.warn('land_zones fetch failed:', e);
      renderZoneInspectDock(null);
      return;
    }
  }
  if (getSelectedSubstation()?.id !== subId) return;

  // Phase 2.2 除外理由マップオーバーレイ描画
  const exMap = gj.metadata?.excludeMap || meta.excludeMap || null;
  if (showExcludeMap && excludeMapLayer && exMap && exMap.file && Array.isArray(exMap.bounds)) {
    L.imageOverlay(`./${exMap.file}?t=${Date.now()}`, exMap.bounds, {
      opacity: 0.72, pane: 'excludePane', interactive: false
    }).addTo(excludeMapLayer);
  }

  const allZoneFeatures = (gj.features || []).filter(f => f.properties?.featureType === 'land_zone');
  const visibleZones = allZoneFeatures.filter(f => zonePassesUiFilter(f.properties));
  const visibleIds = new Set(visibleZones.map(f => f.properties.zoneId));
  const fpFeatures = (gj.features || []).filter(f => f.properties?.featureType === 'dc_footprint' && visibleIds.has(f.properties?.zoneId));

  if (!selectedZoneId || !visibleIds.has(selectedZoneId)) {
    selectedZoneId = visibleZones[0]?.properties?.zoneId || null;
  }

  if (showLandZones) {
    visibleZones.forEach(ft => {
      const p = ft.properties;
      const isSel = p.zoneId === selectedZoneId;
      const cc = getZoneColors(p);
      const vi = getZoneVisionInfo(p);
      const fb = zoneFeedbackMap[makeZoneFbKey(subId, p.zoneId)];
      const fbMeta = fb ? getZoneOwnerLabelMeta(fb.ownerLabel) : null;
      const lyr = L.geoJSON(ft, {
        style: {
          color: isSel ? '#0f172a' : cc.stroke,
          weight: isSel ? 3.5 : 2.3,
          dashArray: vi.autoExclude ? '4,4' : null,
          opacity: 1.0,
          fillColor: cc.fill,
          fillOpacity: zoneOutlineOnly ? 0.0 : (isSel ? 0.30 : (vi.autoExclude ? 0.14 : 0.18))
        }
      });
      const agriTxt = p.agriLabel ? `${esc(p.agriLabel)}<br>` : '';
      const ndviTxt = p.winterNdviMedian != null ? ` / 冬期NDVI:${p.winterNdviMedian}` : '';
      const aiTxt = vi.hasData ? `衛星AI: <b>${esc(vi.labelJa)}</b> (${Math.round((vi.confidence ?? 0) * 100)}%)<br>` : '';
      const fbTxt = fbMeta ? `オーナー評価: <b>${esc(fbMeta.label)}</b><br>` : '';
      lyr.bindTooltip(
        `<b>候補#${p.rank} [${p.sizeClass}] ${p.areaM2.toLocaleString()}㎡ (${p.areaTsubo}坪)</b><br>${agriTxt}${aiTxt}${fbTxt}` +
        `実道路: <b>${p.routeDistM}m</b> (${esc(getRoadAccessText(p.roadAccess))}) / 傾斜: ${p.slopeMedianDeg ?? '-'}°${ndviTxt}<br>` +
        `DC配置枠(${p.footprintGrade}): ${esc(p.footprintLabel)} / 周囲50m建物: ${p.bldgCount50m}棟 / 点数: <b>${p.score}</b>`,
        { sticky: true }
      );
      lyr.on('click', () => selectLandZone(p.zoneId, true));
      lyr.addTo(landZonesLayer);

      const badgeTxt = fbMeta ? `#${p.rank}${fbMeta.short.slice(0, 1)}` : (vi.autoExclude ? `×#${p.rank}` : `#${p.rank}`);
      const badgeIcon = L.divIcon({
        className: '',
        html: `<div style="display:inline-flex;align-items:center;justify-content:center;padding:1px 5px;border-radius:6px;background:${isSel ? '#0f172a' : cc.badgeBg};color:#fff;border:1.5px solid #fff;font-size:10px;font-weight:900;box-shadow:0 2px 5px rgba(0,0,0,0.45);cursor:pointer;white-space:nowrap;">${esc(badgeTxt)}</div>`,
        iconSize: [28, 18], iconAnchor: [14, 9]
      });
      L.marker([p.centerLat, p.centerLng], { icon: badgeIcon, zIndexOffset: isSel ? 520 : 460 })
        .on('click', () => selectLandZone(p.zoneId, true))
        .addTo(landZonesLayer);
    });

    fpFeatures.forEach(ft => {
      const p = ft.properties;
      const isSel = p.zoneId === selectedZoneId;
      L.geoJSON(ft, {
        interactive: false,
        style: {
          color: isSel ? '#facc15' : '#0f172a',
          weight: isSel ? 2.6 : 1.6,
          dashArray: '5,4',
          opacity: 0.95,
          fillColor: '#facc15',
          fillOpacity: isSel ? 0.25 : 0.08
        }
      }).addTo(landZonesLayer);
    });
  }

  renderZoneInspectDock(gj);
}

function selectLandZone(zoneId, pan = false) {
  selectedZoneId = zoneId;
  renderLandZonesForSelected();
  const s = getSelectedSubstation();
  const gj = s ? landZonesCache[s.id] : null;
  if (pan && gj && mapInstance) {
    const ft = (gj.features || []).find(f => f.properties?.featureType === 'land_zone' && f.properties?.zoneId === zoneId);
    if (ft) {
      mapInstance.setView([ft.properties.centerLat, ft.properties.centerLng], Math.max(mapInstance.getZoom(), 16));
    }
  }
}

function renderZoneInspectDock(gj) {
  const dock = document.getElementById('zone-inspect-dock');
  if (!dock) return;
  if (!gj || !gj.features) {
    dock.classList.add('hidden');
    dock.innerHTML = '';
    return;
  }
  const meta = gj.metadata || {};
  const subId = meta.subId || currentZoneSubId || '';
  const allZones = gj.features.filter(f => f.properties?.featureType === 'land_zone').map(f => f.properties);
  const visZones = allZones.filter(z => zonePassesUiFilter(z));
  const sel = visZones.find(z => z.zoneId === selectedZoneId) || visZones[0] || null;
  dock.classList.remove('hidden');

  const cntNonAgri = allZones.filter(z => getZoneAgriBucket(z) === 'non_agri' && (!zoneHideAiNoise || !z.visionAI?.autoExclude)).length;
  const cntWhiteFarm = allZones.filter(z => getZoneAgriBucket(z) === 'white_farm' && (!zoneHideAiNoise || !z.visionAI?.autoExclude)).length;
  const cntAochiEdge = allZones.filter(z => getZoneAgriBucket(z) === 'aochi_edge' && (!zoneHideAiNoise || !z.visionAI?.autoExclude)).length;
  const cntAiNoise = allZones.filter(z => z.visionAI?.autoExclude).length;
  const totalFbCnt = Object.keys(zoneFeedbackMap).length;
  const hasExcludeMap = Boolean(meta.excludeMap && meta.excludeMap.file);

  const dc = meta.dataCoverage || {};
  const unkHtml = (dc.unknownFlags || []).length
    ? `<span class="px-2 py-0.5 rounded bg-amber-100 text-amber-900 border border-amber-400 font-bold text-[10px]">⚠ 未確認: ${esc(dc.unknownFlags.join(' / '))}</span>`
    : `<span class="px-2 py-0.5 rounded bg-emerald-100 text-emerald-900 border border-emerald-400 font-bold text-[10px]">✓ 全レイヤー取得済</span>`;

  const fBtn = (act, onCls, txt, arg) => `<button type="button" onclick="toggleZoneFilter('${arg}')" class="px-2 py-1 rounded-lg border text-[11px] font-bold transition ${act ? onCls : 'bg-white text-slate-400 border-slate-200 hover:bg-slate-50'}">${txt}</button>`;
  const filterBarHtml = `
    <div class="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-slate-200">
      <div class="flex flex-wrap items-center gap-1.5">
        <span class="text-[11px] font-extrabold text-slate-600">ゾーン絞込:</span>
        ${fBtn(zoneHideAiNoise, 'bg-rose-600 text-white border-rose-700 shadow-sm', `🤖 AIノイズ除外: ${zoneHideAiNoise ? 'ON' : 'OFF'} (${cntAiNoise}件)`, 'ai_noise')}
        ${fBtn(zoneShowNonAgri, 'bg-emerald-600 text-white border-emerald-700 shadow-sm', `🟢 非農地(雑種･更地) ${cntNonAgri}件`, 'non_agri')}
        ${fBtn(zoneShowWhiteFarm, 'bg-yellow-500 text-white border-yellow-600 shadow-sm', `🟡 白地農地 ${cntWhiteFarm}件`, 'white_farm')}
        ${fBtn(zoneShowAochiEdge, 'bg-orange-500 text-white border-orange-600 shadow-sm', `🟠 青地際要確認 ${cntAochiEdge}件`, 'aochi_edge')}
        ${fBtn(zoneStdRoadOnly, 'bg-sky-600 text-white border-sky-700 shadow-sm', '🛣 公道標準のみ', 'std_road')}
        ${hasExcludeMap ? `<button type="button" onclick="toggleExcludeMapOverlay()" class="px-2 py-1 rounded-lg border text-[11px] font-bold transition ${showExcludeMap ? 'bg-fuchsia-600 text-white border-fuchsia-700 shadow-sm' : 'bg-white text-fuchsia-800 border-fuchsia-300 hover:bg-fuchsia-50'}">🔍 除外理由マップ: ${showExcludeMap ? 'ON' : 'OFF'}</button>` : ''}
      </div>
      <div class="flex items-center gap-1.5 text-[11px]">
        <button type="button" onclick="toggleZoneFilter('non_agri_only')" class="px-2 py-0.5 rounded bg-emerald-100 hover:bg-emerald-200 text-emerald-900 border border-emerald-400 font-bold">🟢非農地だけ表示</button>
        <button type="button" onclick="toggleZoneFilter('all')" class="px-2 py-0.5 rounded bg-slate-100 hover:bg-slate-200 text-slate-700 border border-slate-300 font-bold">全色表示</button>
      </div>
    </div>`;

  const chipsHtml = visZones.length ? visZones.map(z => {
    const act = sel && z.zoneId === sel.zoneId;
    const cc = getZoneColors(z);
    const bk = getZoneAgriBucket(z);
    const vi = getZoneVisionInfo(z);
    const fb = zoneFeedbackMap[makeZoneFbKey(subId, z.zoneId)];
    const fbMeta = fb ? getZoneOwnerLabelMeta(fb.ownerLabel) : null;
    const dot = vi.autoExclude ? '🤖×' : (bk === 'non_agri' ? '🟢' : (bk === 'white_farm' ? '🟡' : '🟠'));
    const fbBadge = fbMeta ? ` [${fbMeta.short}]` : '';
    return `<button type="button" onclick="selectLandZone('${esc(z.zoneId)}', true)" class="px-2 py-1 rounded-lg border text-[11px] font-bold transition ${act ? 'bg-navy-900 text-white border-navy-900 shadow' : `${cc.chipCls} hover:opacity-85`}">
      ${dot}#${z.rank} [${z.sizeClass}] ${z.areaM2.toLocaleString()}㎡ (${z.routeDistM}m / ${z.score}点)${esc(fbBadge)}
    </button>`;
  }).join('') : '<div class="text-xs text-slate-500 py-1">選択中の絞込条件に一致する候補ゾーンがありません（上の「AIノイズ除外」や色ボタンで切替できます）。</div>';

  let detailHtml = '';
  if (sel) {
    const vi = getZoneVisionInfo(sel);
    const selFbKey = makeZoneFbKey(subId, sel.zoneId);
    const curFb = zoneFeedbackMap[selFbKey] || null;
    const roadCls = sel.roadAccess === 'standard' ? 'bg-sky-100 text-sky-900 border-sky-300' : (sel.roadAccess === 'semi_access' ? 'bg-yellow-100 text-yellow-950 border-yellow-400' : 'bg-amber-100 text-amber-900 border-amber-400');
    const lbTxt = sel.nearestLargeBldgDistM != null ? `${sel.nearestLargeBldgDistM}m${sel.largeBldgPavedFlag ? ' (⚠舗装帯)' : ''}` : '周囲なし';
    const fbBtnsHtml = ZONE_OWNER_LABELS.map(item => {
      const isAct = curFb && curFb.ownerLabel === item.key;
      return `<button type="button" onclick="setZoneOwnerFeedback('${esc(subId)}', '${esc(sel.zoneId)}', '${item.key}')" class="px-2 py-1 rounded-lg border text-[11px] font-extrabold transition ${isAct ? item.onCls + ' shadow-sm ring-2 ring-offset-1 ring-slate-400' : item.offCls}">${esc(item.label)}</button>`;
    }).join('');

    detailHtml = `
    <div class="bg-emerald-50/70 border border-emerald-200 rounded-xl p-3 space-y-2.5">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2 flex-wrap">
          <span class="px-2.5 py-0.5 rounded-lg bg-emerald-700 text-white font-black text-xs">候補 #${sel.rank} (${sel.score}点${sel.gisScore != null && sel.gisScore !== sel.score ? ` / GIS:${sel.gisScore}` : ''})</span>
          ${sel.agriLabel ? `<span class="px-2 py-0.5 rounded border font-extrabold text-xs ${getZoneColors(sel).chipCls}">${esc(sel.agriLabel)}</span>` : ''}
          <span class="px-2 py-0.5 rounded border font-extrabold text-xs ${vi.badgeCls}">🤖 ${esc(vi.labelJa)}${vi.confidence != null ? ` (${Math.round(vi.confidence * 100)}%)` : ''}</span>
          <span class="px-2 py-0.5 rounded bg-white border border-emerald-400 text-emerald-900 font-extrabold text-xs">サイズ${sel.sizeClass}：${sel.areaM2.toLocaleString()}㎡（約${sel.areaTsubo.toLocaleString()}坪）</span>
          <span class="px-2 py-0.5 rounded bg-white border border-slate-300 text-slate-800 font-mono font-bold text-xs">最大幅: ${sel.maxInscribedDiamM}m</span>
          <span class="px-2 py-0.5 rounded ${roadCls} border font-bold text-xs">実道路: ${sel.routeDistM}m (${esc(getRoadAccessText(sel.roadAccess))})</span>
        </div>
        <div class="flex items-center gap-1.5 flex-wrap text-xs">
          <button type="button" onclick="openGoogleMapsAt(${sel.centerLat}, ${sel.centerLng})" class="px-2.5 py-1 rounded bg-blue-600 hover:bg-blue-500 text-white font-bold">🗺 Googleマップ衛星</button>
          <button type="button" onclick="openStreetViewAt(${sel.centerLat}, ${sel.centerLng})" class="px-2.5 py-1 rounded bg-sky-600 hover:bg-sky-500 text-white font-bold">🚶 ストリートビュー</button>
          <button type="button" onclick="openChibanMapAt(${sel.centerLat}, ${sel.centerLng})" class="px-2.5 py-1 rounded bg-red-600 hover:bg-red-500 text-white font-bold">📜 全国地番マップ</button>
          <button type="button" onclick="window.open('https://map.maff.go.jp/','_blank','noopener')" class="px-2.5 py-1 rounded bg-amber-600 hover:bg-amber-500 text-white font-bold">🌾 eMAFF農地ナビ</button>
        </div>
      </div>
      <div class="bg-white border border-slate-200 rounded-lg px-3 py-2 text-[11px] flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2 flex-wrap">
          <span class="font-extrabold text-navy-900">🛰 衛星画像AI判定 (Phase 3-A):</span>
          <span class="px-2 py-0.5 rounded border font-extrabold ${vi.badgeCls}">${esc(vi.labelJa)}${vi.confidence != null ? ` 確信度${Math.round(vi.confidence * 100)}%` : ''}</span>
          <span class="text-slate-700 font-semibold">${esc(vi.reason)}</span>
        </div>
        <span class="text-[10px] font-mono text-slate-500">大型建物外壁距離: ${esc(lbTxt)}${vi.model ? ` / ${esc(vi.model)}` : ''}</span>
      </div>
      <div class="grid grid-cols-2 sm:grid-cols-4 gap-2 text-[11px]">
        <div class="bg-white border rounded-lg p-2"><div class="text-[10px] text-slate-500 font-bold">想定DC配置枠(破線枠)</div><div class="font-mono font-black text-navy-900">枠${sel.footprintGrade}: ${esc(sel.footprintLabel)}</div><div class="text-[10px] text-slate-500">内包率${sel.footprintCoveragePct}% / 道路際${sel.footprintRoadDistM}m</div></div>
        <div class="bg-white border rounded-lg p-2"><div class="text-[10px] text-slate-500 font-bold">傾斜・高低差 (DEM:${esc(dc.demSource || '-')})</div><div class="font-mono font-black text-navy-900">中央${sel.slopeMedianDeg ?? '-'}° / 90%点${sel.slopeP90Deg ?? '-'}°</div><div class="text-[10px] text-slate-500">枠内高低差: ${sel.elevDiffM ?? '-'}m</div></div>
        <div class="bg-white border rounded-lg p-2"><div class="text-[10px] text-slate-500 font-bold">周囲50m建物 / 冬期NDVI</div><div class="font-mono font-black text-navy-900">${sel.bldgCount50m}棟 / NDVI:${sel.winterNdviMedian ?? '-'}</div><div class="text-[10px] text-slate-500">${esc(sel.crossingLabels?.length ? '⚠ ' + sel.crossingLabels.join('･') : '横断障害(河川/鉄道/高速)なし')}</div></div>
        <div class="bg-white border rounded-lg p-2"><div class="text-[10px] text-slate-500 font-bold">法規・ハザード注記(参考)</div><div class="font-bold text-slate-800 leading-tight">${esc(sel.sizeNote || '')}</div><div class="text-[10px] text-slate-500 leading-tight mt-0.5">${esc(sel.hazardNote || '')}</div></div>
      </div>
      ${(sel.warnings && sel.warnings.length) ? `<div class="flex flex-wrap gap-1 text-[10px]">${sel.warnings.map(w => `<span class="px-2 py-0.5 rounded bg-amber-100 text-amber-950 border border-amber-300 font-bold">⚠ ${esc(w)}</span>`).join('')}</div>` : '<div class="text-[11px] font-bold text-emerald-800">✓ 機械判定上の特段の注意フラグなし（Google衛星・全国地番マップ・自治体図で現況最終確認してください）</div>'}
      <div class="bg-slate-900/5 border border-slate-300 rounded-xl p-2.5 space-y-2">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2 flex-wrap">
            <span class="text-[11px] font-extrabold text-navy-900">🎯 オーナー1クリック評価（Phase 3-B 学習用）</span>
            <span class="text-[10px] font-mono px-2 py-0.5 rounded bg-white border border-slate-300 font-bold text-slate-700">累計評価: ${totalFbCnt}件 ${totalFbCnt >= 50 ? '(ML学習推奨達成!)' : `(ML推奨50件まであと${50 - totalFbCnt}件)`}</span>
          </div>
          <div class="flex items-center gap-1.5 flex-wrap text-[11px]">
            <label class="inline-flex items-center gap-1 text-[10px] font-bold text-slate-700 bg-white px-2 py-0.5 rounded border border-slate-300 cursor-pointer"><input id="zone-fb-strip-memo" type="checkbox" checked class="accent-navy-900" /><span>出力時メモ除外(機密保護)</span></label>
            <button type="button" onclick="exportZoneFeedbackJSON()" class="px-2 py-0.5 rounded bg-indigo-600 hover:bg-indigo-500 text-white font-bold">📤 学習用JSON出力</button>
            <label class="px-2 py-0.5 rounded bg-slate-700 hover:bg-slate-600 text-white font-bold cursor-pointer">📥 取込<input type="file" accept=".json" onchange="importZoneFeedbackJSON(event)" class="hidden" /></label>
            ${curFb ? `<button type="button" onclick="clearZoneOwnerFeedback('${esc(subId)}', '${esc(sel.zoneId)}')" class="px-2 py-0.5 rounded bg-white hover:bg-rose-50 text-rose-700 border border-rose-300 font-bold">評価クリア</button>` : ''}
          </div>
        </div>
        <div class="flex flex-wrap gap-1.5">${fbBtnsHtml}</div>
        <div class="flex items-center gap-1.5">
          <input id="zone-fb-memo" type="text" value="${esc(curFb?.memo || '')}" placeholder="検品メモ（例：北側が工場搬入口、東側に未利用草地あり等 ※出力時に自動除外可）" class="flex-1 px-2.5 py-1 rounded-lg border border-slate-300 bg-white text-xs" />
          <button type="button" onclick="saveZoneFeedbackMemoOnly('${esc(subId)}', '${esc(sel.zoneId)}')" class="px-2.5 py-1 rounded-lg bg-navy-900 hover:bg-slate-700 text-white text-[11px] font-bold shrink-0">メモ保存</button>
        </div>
      </div>
    </div>`;
  }

  const s2Info = dc.sentinel2Date && dc.sentinel2Date !== 'none' ? ` / S2冬期:${dc.sentinel2Date}` : '';
  const fudeInfo = dc.fudeTaCount != null ? ` / 筆(田${dc.fudeTaCount}･畑${dc.fudeHatakeCount})` : '';
  const aiSummaryTxt = cntAiNoise > 0 ? ` ｜ 🤖AIノイズ除外:${cntAiNoise}件` : '';
  dock.innerHTML = `
    <div class="px-4 py-2.5 bg-emerald-900 text-white flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2 flex-wrap">
        <span class="text-xs font-extrabold">🟩 引き算GIS＋衛星AI 建設可能ゾーン検品（${esc(meta.phase || 'Phase 3')}）— ${esc(meta.subName || '')}</span>
        <span class="text-[11px] px-2 py-0.5 rounded bg-emerald-700 font-mono font-bold">表示${visZones.length}/${allZones.length}件 (面積削減率${meta.areaReductionPct ?? '-'}%${aiSummaryTxt})</span>
        ${unkHtml}
      </div>
      <div class="text-[10px] text-emerald-200 font-mono">BldA:${dc.bvmapBldACount ?? '-'}棟${fudeInfo}${s2Info} / 更新:${esc(meta.generatedAt || '-')}</div>
    </div>
    <div class="p-3.5 space-y-2.5">
      ${filterBarHtml}
      <div class="flex flex-wrap gap-1.5 max-h-24 overflow-y-auto">${chipsHtml}</div>
      ${detailHtml}
    </div>
  `;
}

function fitSearchMarkers() {
  if (!mapInstance) return;
  const pts = lastResults.filter(s => !isNaN(Number(s.lat))).map(s => [Number(s.lat), Number(s.lng)]);
  if (pts.length === 1) mapInstance.setView(pts[0], 13);
  else if (pts.length > 1) mapInstance.fitBounds(L.latLngBounds(pts).pad(0.15), { maxZoom: 12 });
}

function renderRankingList() {
  const el = document.getElementById('ranking-list');
  if (!lastResults.length) {
    el.innerHTML = `<div class="p-8 text-center text-xs text-slate-500 space-y-2"><div class="font-bold text-slate-700 text-sm">条件を満たす変電所がありません</div><button onclick="applyPreset('all')" class="px-3 py-1.5 rounded bg-emerald-600 text-white font-bold">フィルタをリセット</button></div>`;
    return;
  }
  el.innerHTML = lastResults.slice(0, 120).map((it, idx) => {
    const vi = getVerdictInfo(it), activeBn = getActiveBN(it), sel = it.id === selectedId;
    const gBn = getGridBN(it);
    const boxStyle = vi.isNoN1OnlyPass
      ? 'bg-sky-600 text-white'
      : (vi.isPass
        ? (activeBn != null ? rankBadgeCls(getRankFromBN(activeBn)) : 'bg-emerald-600 text-white')
        : (vi.isUnk2 ? 'bg-amber-500 text-white' : (vi.isFail ? 'bg-rose-600 text-white' : 'bg-slate-500 text-white')));
    const boxTop = vi.isNoN1OnlyPass ? '非N-1' : (vi.isPass ? 'PASS' : (vi.isUnk2 ? '上位OK' : (vi.isFail ? 'FAIL' : 'UNK')));
    const boxNum = vi.isPass ? (activeBn != null ? `${activeBn}点` : 'OK') : '—';
    const m2m = getM2ConfMeta(it), cam = getCoordAccMeta(it.coordAccuracy), bz = getKepcoBessInfo(it);
    const ui = getUrbanInfo(it), zi = getZoningInfo(it), hi = getHazardInfo(it), n1i = getN1MarginInfo(it), tkm = getTokyoDistKm(it), im = it.infraMetrics || {};
    const zm = getZoneMetaForSub(it);
    const sib = Number(it.upperSiblingCount || 1);
    const fbCnt = feedbackRecords.filter(r => r.substationId === it.id || (r.pref === it.pref && r.substationName === it.name)).length;
    const upSlotsTxt = it.upstreamRemainingSlots != null ? `上位残${it.upstreamRemainingSlots}枠(${it.upstreamMaxUtilPct ?? '-'}%)` : '';
    return `<div onclick="handleSubstationClick('${esc(it.id)}', true)" ondblclick="openDiagnose('${esc(it.id)}')" title="クリックで地図表示 / ダブルクリックで詳細検算を開く" class="rounded-xl p-3 border cursor-pointer transition ${sel ? 'border-navy-900 bg-slate-50 ring-2 ring-navy-900/15' : 'border-slate-200 bg-white hover:border-slate-300'}">
      <div class="flex items-start justify-between gap-2">
        <div class="flex items-start gap-2.5 min-w-0">
          <div class="w-12 h-11 rounded-xl ${boxStyle} flex flex-col items-center justify-center shrink-0 shadow-sm"><span class="text-[9px] font-black leading-none">${boxTop}</span><span class="text-xs font-mono font-bold leading-none mt-0.5">${boxNum}</span></div>
          <div class="min-w-0">
            <div class="flex items-center gap-1.5 flex-wrap">
              <span class="text-[10px] font-bold text-slate-400">#${idx + 1}</span>
              <span class="text-[10px] font-extrabold px-1.5 py-0.5 rounded border ${vi.badgeCls}">${esc(vi.shortBadge)}</span>
              <span class="text-[10px] font-bold px-1.5 py-0.5 rounded bg-navy-900 text-white">${esc(it.pref)}</span>
              <span class="text-[10px] font-mono font-bold px-1.5 py-0.5 rounded bg-slate-200 text-slate-800">${esc(it.substationNo || "-")}</span><h3 class="text-sm font-bold text-navy-900 truncate">${esc(it.name)}</h3><span class="text-[10px] font-mono font-bold px-1 py-0.5 rounded bg-sky-100 text-sky-900">${esc(it.voltageClass || "6.6kV")}</span>
              <span class="text-[10px] font-extrabold px-1.5 py-0.5 rounded border ${bz.badgeCls}">${esc(bz.shortLabel)}</span>
              <span class="text-[10px] font-mono font-extrabold px-1.5 py-0.5 rounded border ${getTokyoDistBadgeCls(tkm)}">🏯${tkm != null ? `${tkm}km` : '-'}</span>
              ${hi.hasData ? `<span class="text-[10px] font-extrabold px-1.5 py-0.5 rounded border ${hi.badgeCls}">${esc(hi.shortLabel)}</span>` : ''}
              <span class="text-[10px] font-extrabold px-1.5 py-0.5 rounded border ${ui.badgeCls}">${ui.icon} ${esc(ui.short)}</span>
              ${zi.hasData ? `<span class="text-[10px] font-extrabold px-1.5 py-0.5 rounded border ${zi.badgeCls}">${zi.icon} ${esc(zi.short)}</span>` : ''}
              ${(zi.hasIndustrialNearby && zi.group !== 'ind') ? `<span class="text-[10px] font-extrabold px-1.5 py-0.5 rounded bg-indigo-50 text-indigo-900 border border-indigo-300">🏭周辺工業あり</span>` : ''}
              ${zm ? `<span class="text-[10px] font-extrabold px-1.5 py-0.5 rounded bg-lime-100 text-lime-900 border border-lime-500">🟩ゾーン${zm.candidateCount}件</span>` : ''}
            </div>
            <!-- 電気面の余力と土地評価(M3/M4)を混ぜずに並べて表示 -->
            <div class="text-[11px] font-mono font-bold text-slate-700 mt-0.5 flex flex-wrap items-center gap-x-2">
              <span>⚡電気: <span class="px-1 py-0.2 rounded border text-[10px] ${vi.bandCls}">${esc(vi.bandLbl)}</span>${vi.isPass && gBn != null ? ` (参考:${gBn})` : ''}</span>
              <span>🗺土地 M3:<span class="${getMod(it,'m3') != null && getMod(it,'m3') < 65 ? 'text-rose-700' : 'text-navy-900'}">${getMod(it,'m3') ?? '—'}</span> / M4:<span class="${getMod(it,'m4') != null && getMod(it,'m4') < 65 ? 'text-rose-700' : 'text-navy-900'}">${getMod(it,'m4') ?? '—'}</span></span>
            </div>
          </div>
        </div>
        <button onclick="event.stopPropagation();openDiagnose('${esc(it.id)}')" class="shrink-0 text-[11px] font-bold px-2.5 py-1.5 rounded-lg bg-navy-900 hover:bg-emerald-600 text-white transition">検算・グラフ</button>
      </div>
      <div class="mt-2 flex flex-wrap gap-1 text-[10px]">
        <span class="px-1.5 py-0.5 rounded border font-bold ${cam.cls}">${cam.short}</span>
        ${vi.isPass
          ? `<span class="px-1.5 py-0.5 rounded ${vi.isNoN1OnlyPass ? 'bg-sky-50 text-sky-900 border-sky-300' : 'bg-emerald-50 text-emerald-900 border-emerald-200'} border font-mono font-bold" title="通常時実測余力(参考生値): ${vi.marginText} ※申込済・先約BESS/DC未反映">${n1i.val != null && !vi.isNoN1OnlyPass ? `N-1残:${n1i.val}MW(基準2.1MVA) / ` : ''}通常余力:${vi.marginDisplay || vi.marginText} / 最大:${it.actualPeakForwardMW ?? '-'}MW</span>`
          : `<span class="px-1.5 py-0.5 rounded bg-slate-50 text-slate-700 border border-slate-300 font-mono font-bold">実績ベース余力:${esc(vi.marginText)}${upSlotsTxt ? ` / ${esc(upSlotsTxt)}` : ''}</span>`}
        ${(vi.isPass && !vi.isNoN1OnlyPass && n1i.val != null && n1i.val < 3.1) ? `<span class="px-1.5 py-0.5 rounded bg-amber-100 text-amber-950 border border-amber-500 font-extrabold" title="N-1残が2.1+1.0MW未満のため計測誤差による逆転リスクに注意">⚠N-1余裕小(&lt;3.1MW)</span>` : ''}
        ${it.welcomeZoneRef?.matched ? `<span class="px-1.5 py-0.5 rounded bg-amber-100 text-amber-950 border border-amber-500 font-extrabold" title="関電公式ウェルカムゾーン(6.6kV)クロス照合・参考表示(取得日:${esc(payloadMeta.welcomeZoneMeta?.fetchedAt || '-')}): ${esc(it.welcomeZoneRef.address || '')}">🌟関電WZ:${esc(it.welcomeZoneRef.zoneName)}(${it.welcomeZoneRef.distKm}km/6.6kV:${esc(it.welcomeZoneRef.leadText66kV)})</span>` : ''}
        ${it.genOffsetWarning ? `<span class="px-1.5 py-0.5 rounded bg-amber-100 text-amber-950 border border-amber-400 font-bold" title="配下に発電設備があり昼間需要が相殺されている可能性">⚠発電相殺注意${it.actualNightMax19to23MW != null ? `(夜${it.actualNightMax19to23MW}MW)` : ''}</span>` : ''}
        ${it.isDowntownUnderground ? `<span class="px-1.5 py-0.5 rounded bg-purple-100 text-purple-950 border border-purple-400 font-bold" title="都心部地中配電エリア：無償こう長目安150m（超過目安26,840円/m・2026年12月託送約款確認・要最新確認）">🏙都心･地中配電(目安150m)</span>` : ''}
        ${it.upstreamRaceWarning ? `<span class="px-1.5 py-0.5 rounded bg-rose-100 text-rose-900 border border-rose-400 font-bold">⚠上位枠枯渇レース(残${it.upstreamRemainingSlots}枠/兄弟${sib})</span>` : (sib >= 5 ? `<span class="px-1.5 py-0.5 rounded bg-slate-100 text-slate-700 border border-slate-300 font-bold">上位兄弟${sib}件${upSlotsTxt ? '･' + upSlotsTxt : ''}</span>` : '')}
        ${it.bankImbalanceOk === false ? `<span class="px-1.5 py-0.5 rounded bg-amber-100 text-amber-950 border border-amber-400 font-bold">⚠バンク偏り注意</span>` : ''}
        ${it.verdictReasonCode === 'unk_spike_check' ? `<span class="px-1.5 py-0.5 rounded bg-amber-100 text-amber-950 border border-amber-400 font-bold">⚠瞬間スパイク要確認</span>` : ''}
        ${it.infraEvaluated ? `<span class="px-1.5 py-0.5 rounded bg-sky-50 text-sky-900 border border-sky-200 font-mono">光:${im.nearestFiberBackboneKm ?? '-'}km/生活道:${im.resRoad1kmKm ?? '-'}km/森${im.forestRatioPct}%</span>` : `<span class="px-1.5 py-0.5 rounded bg-amber-100 text-amber-900 border border-amber-300 font-bold">⚠座標確定待ち</span>`}
        ${im.sleepingCapacitySignal ? `<span class="px-1.5 py-0.5 rounded bg-purple-100 text-purple-900 border border-purple-300 font-bold">💤眠れる容量★</span>` : ''}
        ${fbCnt > 0 ? `<span class="px-1.5 py-0.5 rounded bg-sky-100 text-sky-900 border border-sky-300 font-bold">📝相談${fbCnt}件</span>` : ''}
      </div>
      <div class="mt-1 text-[10px] text-slate-500 truncate">判定理由: ${esc(vi.label || it.bottleneckReason || '-')}</div>
    </div>`;
  }).join('');
}

let __lastSubClickId = null;
let __lastSubClickAt = 0;
let __pendingFocusZoomTimer = null;

function handleSubstationClick(id, zoom) {
  const now = Date.now();
  if (__lastSubClickId === id && (now - __lastSubClickAt) <= 450) {
    __lastSubClickId = null;
    __lastSubClickAt = 0;
    clearTimeout(__pendingFocusZoomTimer);
    openDiagnose(id);
    return;
  }
  __lastSubClickId = id;
  __lastSubClickAt = now;
  selectedId = id;
  renderMapMarkers(); renderRankingList(); renderQuickInspectDock();
  clearTimeout(__pendingFocusZoomTimer);
  if (zoom) {
    __pendingFocusZoomTimer = setTimeout(() => {
      const s = getSelectedSubstation();
      if (mapInstance && s && s.id === id && !isNaN(Number(s.lat))) {
        mapInstance.setView([Number(s.lat), Number(s.lng)], Math.max(mapInstance.getZoom(), 14));
      }
    }, 240);
  }
}

function focusSubstation(id, zoom) {
  clearTimeout(__pendingFocusZoomTimer);
  selectedId = id;
  renderMapMarkers(); renderRankingList(); renderQuickInspectDock();
  const s = getSelectedSubstation();
  if (zoom && mapInstance && s && !isNaN(Number(s.lat))) mapInstance.setView([Number(s.lat), Number(s.lng)], Math.max(mapInstance.getZoom(), 14));
}

function renderQuickInspectDock() {
  const dock = document.getElementById('quick-inspect-dock'), s = getSelectedSubstation();
  if (!s) { dock.innerHTML = `<div class="p-4 text-xs text-slate-500 text-center">変電所を選択するとここにクイック検算サマリーが表示されます。</div>`; return; }
  const vi = getVerdictInfo(s), tBn = getTotalBN(s), gBn = getGridBN(s);
  const cam = getCoordAccMeta(s.coordAccuracy), ui = getUrbanInfo(s), zi = getZoningInfo(s), hi = getHazardInfo(s), n1i = getN1MarginInfo(s), bz = getKepcoBessInfo(s), m2m = getM2ConfMeta(s), zm = getZoneMetaForSub(s), tkm = getTokyoDistKm(s);
  dock.innerHTML = `
    <div class="px-4 py-2.5 bg-navy-900 text-white flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2 flex-wrap">
        <span class="px-2 py-0.5 rounded font-black text-xs border ${vi.badgeCls}">${esc(vi.shortBadge)}</span>
        ${vi.isPass && gBn != null ? `<span class="px-2 py-0.5 rounded bg-blue-700 text-white font-bold text-xs">参考系統 ${gBn}点</span>` : ''}
        <span class="px-2 py-0.5 rounded font-mono font-extrabold text-xs border ${getTokyoDistBadgeCls(tkm)}">🏯大阪${tkm ?? '-'}km</span>
        <span class="px-2 py-0.5 rounded font-extrabold text-xs border ${bz.badgeCls}">${esc(bz.shortLabel)}</span>
        ${s.welcomeZoneRef?.matched ? `<a href="${esc(s.welcomeZoneRef.detailUrl)}" target="_blank" rel="noopener" class="px-2 py-0.5 rounded font-extrabold text-xs border bg-amber-400 text-navy-900 border-amber-500 hover:bg-amber-300">🌟関電WZ:${esc(s.welcomeZoneRef.zoneName)} (${s.welcomeZoneRef.distKm}km / 6.6kV:${esc(s.welcomeZoneRef.leadText66kV)}) ↗</a>` : ''}
        <span class="px-2 py-0.5 rounded font-extrabold text-xs border ${hi.badgeCls}">${esc(hi.shortLabel)}</span>
        <span class="px-2 py-0.5 rounded font-extrabold text-xs border ${ui.badgeCls}">${ui.icon} ${esc(ui.label)}</span>
        ${zi.hasData ? `<span class="px-2 py-0.5 rounded font-extrabold text-xs border ${zi.badgeCls}">${zi.icon} ${esc(zi.name)}</span>` : ''}
        <span class="font-bold text-sm">${esc(s.name)}（${esc(s.pref)} / ${esc(s.municipality || s.nearestCity || '-')}）</span>
      </div>
      <div class="flex items-center gap-1.5 flex-wrap text-xs">
        <button onclick="openPinpointScoutModal('${esc(s.id)}')" class="px-2.5 py-1 rounded ${zm ? 'bg-lime-700 hover:bg-lime-600' : 'bg-lime-600 hover:bg-lime-500 ring-1 ring-lime-300'} text-white font-extrabold">${zm ? '🔄 ゾーン再解析/キュー' : '🛰 非農地ゾーン解析'}</button>
        <button onclick="openGoogleMapsForCurrent()" class="px-2.5 py-1 rounded bg-blue-600 hover:bg-blue-500 font-bold">🗺 Googleマップ</button>
        <button onclick="openChibanForCurrent()" class="px-2.5 py-1 rounded bg-red-600 hover:bg-red-500 font-bold">📜 全国地番マップ</button>
        ${!cam.exact ? `<button onclick="copyCoordOverrideKey()" class="px-2.5 py-1 rounded bg-amber-600 hover:bg-amber-500 font-bold">📋 座標補正キー</button>` : ''}
        <button onclick="copyInquiryMemo()" class="px-2.5 py-1 rounded bg-emerald-600 hover:bg-emerald-500 font-bold">✉ 事前相談メモ</button>
        <button onclick="openFeedbackForCurrent()" class="px-2.5 py-1 rounded bg-indigo-600 hover:bg-indigo-500 font-bold">📝 相談結果記録</button>
        <button onclick="openDiagnose('${esc(s.id)}')" class="px-3 py-1 rounded bg-white text-navy-900 hover:bg-slate-200 font-extrabold">詳細検算＆+2MWグラフ →</button>
      </div>
    </div>
    <div class="p-3.5 grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5 text-xs">
      <div class="bg-slate-50 border rounded-lg p-2"><div class="text-[10px] text-slate-500 font-bold">厳格判定 / 土地M3･M4</div><div class="font-mono font-black text-navy-900">${esc(vi.verdict)} / M3:${getMod(s,'m3')??'—'} M4:${getMod(s,'m4')??'—'}</div><div class="text-[10px] text-slate-500 truncate">${esc(vi.bandLbl)}</div></div>
      <div class="${vi.isFail ? 'bg-rose-50 border-rose-300' : (vi.isNoN1OnlyPass ? 'bg-sky-50 border-sky-300' : (vi.isPass ? 'bg-emerald-50 border-emerald-200' : 'bg-amber-50 border-amber-200'))} border rounded-lg p-2"><div class="text-[10px] font-bold">N-1残(基準2.1MVA) / 通常余力</div><div class="font-mono font-black">${vi.isPass && n1i.val != null && !vi.isNoN1OnlyPass ? `N-1残:${n1i.val}MW / ` : ''}${esc(vi.marginDisplay || vi.marginText)}</div><div class="text-[10px] opacity-80">${s.bankCount}B×${s.unitBankCapMW}MW (運用${s.opCapacity}MW / N-1:${s.n1FirmCapMW}MW・先約未反映)</div></div>
      <div class="bg-slate-50 border rounded-lg p-2"><div class="text-[10px] text-slate-500 font-bold">上位系統 残枠 / 負荷率</div><div class="font-mono font-black ${s.upstreamCongested ? 'text-rose-700' : 'text-navy-900'}">${s.upstreamRemainingSlots != null ? `残${s.upstreamRemainingSlots}枠` : '未計測'} / ${s.upstreamMaxUtilPct != null ? s.upstreamMaxUtilPct + '%' : '—'}</div><div class="text-[10px] text-slate-500 truncate">${esc(s.upstreamBottleneckName || '上流ホップ未計測')}</div></div>
      <div class="border rounded-lg p-2 ${hi.badgeCls}"><div class="text-[10px] font-bold">変電所ハザード (z=15)</div><div class="text-[12px] font-black truncate">${esc(hi.shortLabel)}</div><div class="text-[10px] truncate opacity-85">${hi.around1kmFloodPct != null ? `周囲1km洪水浸水: ${hi.around1kmFloodPct}%` : '要自治体図確認'}</div></div>
      <div class="border rounded-lg p-2 ${ui.badgeCls}"><div class="text-[10px] font-bold">都市計画4分類 (XKT001)</div><div class="text-[12px] font-black truncate">${ui.icon} ${esc(ui.label)}</div><div class="text-[10px] truncate opacity-85">${esc(ui.zoneName || '自治体都市計画図で最終確認')}</div></div>
      <div class="border rounded-lg p-2 ${zi.badgeCls}"><div class="text-[10px] font-bold">用途地域 (XKT002)</div><div class="text-[12px] font-black truncate">${zi.icon} ${esc(zi.name)}</div><div class="text-[10px] truncate opacity-85">${zi.nearbyIndustrialNames.length ? `周辺工業:${esc(zi.nearbyIndustrialNames.join('･'))}` : esc(zi.suitability || '調整区域/区域外は用途なし')}</div></div>
    </div>`;
}

function openDiagnose(id) { selectedId = id; switchTab('diagnose'); }
function selectSubstationFromDropdown(id) { selectedId = id; renderDiagnose(); }

function renderDiagnose() {
  if (!substations.length) return;
  if (!substations.some(s => s.id === selectedId)) selectedId = substations[0].id;
  const sorted = [...substations].sort((a, b) => (getVerdictSortOrder(a) - getVerdictSortOrder(b)) || (getActiveBNNum(b) - getActiveBNNum(a)));
  const opts = sorted.slice(0, 350);
  if (!opts.some(x => x.id === selectedId)) { const cur = substations.find(x => x.id === selectedId); if (cur) opts.unshift(cur); }
  document.getElementById('diag-selector').innerHTML = opts.map(s => {
    const vi = getVerdictInfo(s), ui = getUrbanInfo(s), zi = getZoningInfo(s), hi = getHazardInfo(s), tkm = getTokyoDistKm(s);
    const hzTag = hi.directHazard ? '🌊直下NG|' : '';
    const vTag = vi.isPass ? `PASS(${getActiveBN(s) ?? 'OK'})` : (vi.isUnk2 ? '上位OK' : (vi.isFail ? 'FAIL' : 'UNK'));
    return `<option value="${esc(s.id)}" ${s.id === selectedId ? 'selected' : ''}>[${hzTag}${vTag}|大阪${tkm ?? '-'}km|${ui.short}${zi.hasData ? '/' + zi.short : ''}] ${esc(s.name)}（${esc(s.pref)}）</option>`;
  }).join('');
  const s = substations.find(x => x.id === selectedId);
  if (!s) return;
  const vi = getVerdictInfo(s), tBn = getTotalBN(s), gBn = getGridBN(s);
  const m2m = getM2ConfMeta(s), cam = getCoordAccMeta(s.coordAccuracy), sm = getSeismicMeta(s.seismicRisk), ui = getUrbanInfo(s), zi = getZoningInfo(s), hi = getHazardInfo(s), n1i = getN1MarginInfo(s), bz = getKepcoBessInfo(s);
  const tkm = getTokyoDistKm(s), isUpperOnly = !vi.isPass && (s.monthlyForwardMax != null);
  document.getElementById('diag-badges-top').innerHTML =
    `<span class="px-2 py-0.5 rounded border font-extrabold ${vi.badgeCls}">${esc(vi.fullBadge)}</span>` +
    `<span class="px-2 py-0.5 rounded border font-mono font-extrabold ${getTokyoDistBadgeCls(tkm)}">🏯 大阪駅 ${tkm ?? '-'}km</span>` +
    `<span class="px-2 py-0.5 rounded border font-extrabold ${bz.badgeCls}">${esc(bz.label)}</span>` +
    (s.welcomeZoneRef?.matched ? `<a href="${esc(s.welcomeZoneRef.detailUrl)}" target="_blank" rel="noopener" class="px-2 py-0.5 rounded border bg-amber-100 text-amber-950 border-amber-500 font-extrabold hover:bg-amber-200">🌟 関電公式WZ一致: ${esc(s.welcomeZoneRef.zoneName)}（${s.welcomeZoneRef.distKm}km / 6.6kV工期:${esc(s.welcomeZoneRef.leadText66kV)}）↗</a>` : '') +
    `<span class="px-2 py-0.5 rounded border font-extrabold ${hi.badgeCls}">${esc(hi.shortLabel)}</span>` +
    `<span class="px-2 py-0.5 rounded border font-extrabold ${ui.badgeCls}">${ui.icon} ${esc(ui.label)}</span>` +
    (zi.hasData ? `<span class="px-2 py-0.5 rounded border font-extrabold ${zi.badgeCls}">${zi.icon} ${esc(zi.name)}</span>` : '') +
    `<span class="px-2 py-0.5 rounded border font-bold ${cam.cls}">${cam.label}</span><span class="px-2 py-0.5 rounded border font-bold ${sm.cls}">${sm.label}</span>` +
    (s.genOffsetWarning ? `<span class="px-2 py-0.5 rounded border bg-amber-100 text-amber-950 border-amber-500 font-extrabold">⚠ 発電相殺注意（夜間19-23時最大: ${s.actualNightMax19to23MW ?? '-'}MW）</span>` : '') +
    (s.isDowntownUnderground ? `<span class="px-2 py-0.5 rounded border bg-purple-100 text-purple-950 border-purple-500 font-extrabold">🏙 都心部・地中配電注意（無償こう長150m）</span>` : '') +
    (s.upstreamRaceWarning ? `<span class="px-2 py-0.5 rounded border bg-rose-100 text-rose-900 border-rose-500 font-extrabold">⚠ 上位枠枯渇レース危険（残${s.upstreamRemainingSlots}枠 / 兄弟${s.upperSiblingCount}件）</span>` : '');
  document.getElementById('diag-sub-name').textContent = `[${s.substationNo || '-'}] ${s.name}（${s.pref} ${s.municipality || ''} / ${s.voltageClass || '6.6kV'}）`;
  document.getElementById('diag-sub-meta').textContent = `${s.nearestCity || '-'} ｜ 大阪駅直線${tkm ?? '-'}km ｜ ${s.bankCount}B×${s.unitBankCapMW}MW (運用${s.opCapacity}MW / N-1実効${s.n1FirmCapMW}MW・過負荷係数なし) ｜ 発電空(参考):${s.genAvailable}MW`;
  if (vi.isNoN1OnlyPass) {
    document.getElementById('diag-rank-box').className = 'px-4 py-2 rounded-2xl text-center shadow-md shrink-0 bg-sky-600 text-white';
    document.getElementById('diag-rank-caption').textContent = '非N-1候補(系統N-1否認懸念)'; document.getElementById('diag-rank-letter').textContent = '非N-1'; document.getElementById('diag-bn-num').textContent = `${tBn ?? gBn ?? '—'}点`;
  } else if (vi.isPass) {
    const rk = getRankFromBN(tBn ?? gBn ?? 70);
    document.getElementById('diag-rank-box').className = `px-4 py-2 rounded-2xl text-center shadow-md shrink-0 ${rankBadgeCls(rk)}`;
    document.getElementById('diag-rank-caption').textContent = 'PASS(参考)'; document.getElementById('diag-rank-letter').textContent = 'PASS'; document.getElementById('diag-bn-num').textContent = `${tBn ?? gBn ?? '—'}点`;
  } else if (vi.isUnk2) {
    document.getElementById('diag-rank-box').className = 'px-4 py-2 rounded-2xl text-center shadow-md shrink-0 bg-amber-500 text-white';
    document.getElementById('diag-rank-caption').textContent = '上位は通過'; document.getElementById('diag-rank-letter').textContent = 'UNK'; document.getElementById('diag-bn-num').textContent = '要事前相談';
  } else if (vi.isFail) {
    document.getElementById('diag-rank-box').className = 'px-4 py-2 rounded-2xl text-center shadow-md shrink-0 bg-rose-600 text-white';
    document.getElementById('diag-rank-caption').textContent = '物理制約NG'; document.getElementById('diag-rank-letter').textContent = 'FAIL'; document.getElementById('diag-bn-num').textContent = '—';
  } else {
    document.getElementById('diag-rank-box').className = 'px-4 py-2 rounded-2xl text-center shadow-md shrink-0 bg-slate-600 text-white';
    document.getElementById('diag-rank-caption').textContent = '未計測'; document.getElementById('diag-rank-letter').textContent = 'UNK'; document.getElementById('diag-bn-num').textContent = '—';
  }
  document.getElementById('diag-idx-bn').textContent = vi.isPass ? (tBn ?? '未審査') : '—';
  document.getElementById('diag-idx-bn-mod').textContent = vi.isPass ? (s.infraEvaluated ? `律速軸: ${s.bottleneckModule || '-'}` : '座標確定待ち') : `判定: ${vi.verdict} (点数非表示)`;
  document.getElementById('diag-idx-grid-bn').textContent = vi.isPass ? (gBn ?? '—') : vi.bandLbl;
  document.getElementById('diag-idx-grid-mod').textContent = vi.isPass ? `電気余力: ${vi.bandLbl}` : `N-1非必須時: ${s.verdictNoN1 || '-'}`;
  document.getElementById('diag-idx-pot').textContent = s.infraEvaluated ? `${getMod(s,'m3') ?? '-'} / ${getMod(s,'m4') ?? '-'}` : '未審査';
  document.getElementById('diag-idx-eval-flag').textContent = s.infraEvaluated ? '土地評価 M3(通信道路) / M4(工業平地)' : '座標確定待ち';
  document.getElementById('diag-bn-reason').textContent = `${hi.directHazard ? '【⚠変電所直下ハザードNG】' : ''}判定根拠（${vi.verdict}）：${vi.label || s.bottleneckReason || '-'}`;
  document.getElementById('btn-copy-override').className = cam.exact ? 'text-xs font-bold px-3 py-1.5 rounded-lg bg-slate-200 hover:bg-slate-300 text-slate-700' : 'text-xs font-bold px-3 py-1.5 rounded-lg bg-amber-600 hover:bg-amber-500 text-white shadow';

  const mods = s.modules || {};
  document.getElementById('diag-six-modules').innerHTML = [
    ['M1','一次系統',mods.m1, vi.isPass ? '参考' : '—'], ['M2','8760h実測',mods.m2, vi.isPass ? '参考' : '—'],
    ['M3','通信･道路',mods.m3,s.infraEvaluated?'独立評価':'未確定'], ['M4','工業･平地',mods.m4,s.infraEvaluated?'独立評価':'未確定'],
    ['M5','隣接地PV',mods.m5,'任意'], ['M6','土地選定',mods.m6,'別工程']
  ].map(([code, nm, val, tag]) => {
    const active = val != null, isBn = active && s.bottleneckModule === code;
    return `<div class="rounded-lg p-2 border ${isBn ? 'border-emerald-600 bg-emerald-50 ring-2 ring-emerald-200' : (active ? 'border-slate-300 bg-white' : 'border-dashed border-slate-200 bg-slate-50 text-slate-400')}"><div class="font-extrabold ${isBn ? 'text-emerald-800' : ''}">${code}</div><div class="text-[9px] truncate">${nm}</div><div class="text-base font-black font-mono mt-0.5 ${active ? 'text-navy-900' : 'text-slate-300'}">${active ? val : '—'}</div><div class="text-[9px] truncate">${isBn ? '★律速' : tag}</div></div>`;
  }).join('');

  document.getElementById('diag-flow-source-badge').textContent = `${m2m.label}${s.matchedFlowCol ? '：' + s.matchedFlowCol : ''}`;
  document.getElementById('diag-upper-actual-warn').classList.toggle('hidden', !isUpperOnly);
  const exc2 = s.sim2mw_normal_exceed_hours, o80 = s.sim2mw_over80_hours, o70 = s.sim2mw_over70_hours, min2 = s.sim2mw_min_margin_mw, n1Exc = s.sim2mw_n1_exceed_hours;
  document.getElementById('diag-sim2mw-cards').innerHTML = [
    ['+2.1MVA 通常超過時間', exc2 != null ? `${exc2} h/年` : '個別直接実測なし', s.actualPeakForwardMW != null ? `年間最大:${s.actualPeakForwardMW}MW / p99.9:${s.actualP999ForwardMW ?? '-'}MW` : '共有線・親Tr参考のみ', exc2 > 0 ? 'bg-rose-50 border-rose-300 text-rose-800' : 'bg-emerald-50 border-emerald-200 text-emerald-900'],
    ['実績ベース余力(先約未反映)', esc(vi.marginText), vi.isPass ? `N-1残:${s.n1MarginMW ?? '-'}MW / バンク偏り:${s.bankImbalanceOk === false ? '⚠注意' : 'OK'}` : `上位残枠:${s.upstreamRemainingSlots != null ? s.upstreamRemainingSlots + '件' : '未計測'}`, vi.isPass ? 'bg-emerald-50 border-emerald-200 text-emerald-900' : (vi.isFail ? 'bg-rose-50 border-rose-300 text-rose-800' : 'bg-amber-50 border-amber-300 text-amber-950')],
    ['+2.1MVA 最小残余(年間最大)', min2 != null ? `${min2} MW` : '未計測(UNKNOWN)', s.actualNightMax19to23MW != null ? `夜間19-23時最大:${s.actualNightMax19to23MW}MW` : '個別6.6kV実測なし', (min2 != null && min2 < 2) ? 'bg-rose-50 border-rose-300 text-rose-800' : 'bg-slate-50 border-slate-200 text-navy-900'],
    ['N-1超過時間 / 上位ゲート', n1Exc != null ? `${n1Exc} h/年` : (s.upstreamMaxUtilPct != null ? `上位${s.upstreamMaxUtilPct}%` : '—'), `N-1実効:${s.n1FirmCapMW}MW / 上位:${s.upstreamCongested ? '逼迫NG' : (s.upstreamHasHeadroom ? '余裕あり' : '確認要')}`, (n1Exc || 0) > 0 || s.upstreamCongested ? 'bg-rose-50 border-rose-300 text-rose-800' : 'bg-slate-50 border-slate-200 text-slate-800']
  ].map(([title, val, sub, cls]) => `<div class="border rounded-xl p-2.5 ${cls}"><div class="text-[10px] font-bold opacity-80">${title}</div><div class="text-base font-black font-mono mt-0.5">${val}</div><div class="text-[10px] opacity-75 mt-0.5 truncate">${sub}</div></div>`).join('');

  renderDiagFlowChart(s); renderTraceAndBreakdowns(s);
  document.getElementById('inquiry-output').value = buildInquiryText(s);
  renderSubFeedbackMiniList(s);
}

function renderDiagFlowChart(s) {
  const hasMonthly = Array.isArray(s.monthlyForwardMax) && s.monthlyForwardMax.length === 12;
  document.getElementById('diag-flow-chart-wrap').classList.toggle('hidden', !hasMonthly);
  document.getElementById('diag-flow-empty').classList.toggle('hidden', hasMonthly);
  if (diagFlowChart) { diagFlowChart.destroy(); diagFlowChart = null; }
  if (!hasMonthly) return;
  const isDirect = s.verdict === 'PASS' || ['dedicated_mw', 'flow_balance', 'mva_terminal'].includes(s.flowEvalKind);
  const fwdMax = s.monthlyForwardMax.map(v => Number(v || 0));
  const revNeg = (s.monthlyReverseMax || Array(12).fill(0)).map(v => -Math.abs(Number(v || 0)));
  const avgArr = Array.isArray(s.monthlyAvgMW) && s.monthlyAvgMW.length === 12 ? s.monthlyAvgMW.map(v => Number(v || 0)) : null;
  const datasets = [
    { type: 'bar', label: isDirect ? '最大順潮流(需要MW)' : '上位参考 最大順潮流(MW)', data: fwdMax, backgroundColor: 'rgba(239,68,68,0.75)', borderRadius: 3, order: 4 },
    { type: 'bar', label: '最大逆潮流(太陽光MW・下向)', data: revNeg, backgroundColor: 'rgba(59,130,246,0.7)', borderRadius: 3, order: 5 }
  ];
  if (avgArr) datasets.push({ type: 'line', label: '月平均潮流(MW)', data: avgArr, borderColor: '#10b981', backgroundColor: '#10b981', borderWidth: 2, pointRadius: 2.5, tension: 0.25, order: 3 });
  if (isDirect) {
    const op = Number(s.opCapacity) || 0;
    datasets.push({ type: 'line', label: '最大順潮流 + 2.0MW(仮想)', data: fwdMax.map(v => Number((v + 2.0).toFixed(2))), borderColor: '#ea580c', borderWidth: 2, borderDash: [3, 3], pointRadius: 2, tension: 0.2, order: 2 });
    if (op > 0) {
      datasets.push({ type: 'line', label: `運用容量 (${op}MW)`, data: Array(12).fill(op), borderColor: '#dc2626', borderWidth: 2, borderDash: [6, 4], pointRadius: 0, order: 1 });
      datasets.push({ type: 'line', label: `80%警戒 (${(op * 0.8).toFixed(1)}MW)`, data: Array(12).fill(Number((op * 0.8).toFixed(1))), borderColor: '#eab308', borderWidth: 1.8, borderDash: [4, 4], pointRadius: 0, order: 1 });
    }
    document.getElementById('diag-chart-legend-note').textContent = '※上側＝需要(順潮流) ＋ 2MW仮想 / 赤破線＝運用容量 / 黄破線＝80%警戒 / 下側青棒＝逆潮流';
  } else {
    document.getElementById('diag-chart-legend-note').textContent = '※上位系統の参考実測値のため、配変運用容量線および+2MW仮想線は非表示にしています';
  }
  diagFlowChart = new Chart(document.getElementById('diagFlowChart'), {
    data: { labels: ['1月','2月','3月','4月','5月','6月','7月','8月','9月','10月','11月','12月'], datasets },
    options: {
      responsive: true, maintainAspectRatio: false, interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: { labels: { boxWidth: 11, font: { size: 10 } } },
        tooltip: { callbacks: { label: ctx => `${ctx.dataset.label}: ${(ctx.dataset.label.includes('逆潮流') ? Math.abs(ctx.parsed.y) : ctx.parsed.y).toFixed(2)} MW` } }
      },
      scales: { y: { grid: { color: '#e2e8f0' }, ticks: { font: { size: 10 }, callback: v => `${v}MW` } }, x: { ticks: { font: { size: 10 } } } }
    }
  });
}

function renderTraceAndBreakdowns(s) {
  const md1 = s.moduleDetails?.m1 || {}, md2 = s.moduleDetails?.m2 || {}, md3 = s.moduleDetails?.m3 || null, md4 = s.moduleDetails?.m4 || null;
  const im = s.infraMetrics || null, ui = getUrbanInfo(s), zi = getZoningInfo(s), hi = getHazardInfo(s);
  const upBase = md1.upperBasePts != null ? md1.upperBasePts : (Number(md1.upperPts || 0) + Number(md1.sibPenalty || 0));
  const m1Rows = [
    ['厳格空き容量 (満点32)', md1.marginPts], ['+2MW最小残余率 (満点14)', md1.marginRatioPts],
    ['N-1冗長構成＆残余 (満点18)', md1.n1Pts], ['単機バンク規模の余裕 (満点10)', md1.unitBankPts],
    [' (内訳) 上位系統 素点 (満点26)', `<span class="text-slate-500">${upBase}</span>`],
    [' (内訳) 上位兄弟相乗り減点', `<span class="text-rose-600">${md1.sibPenalty ? '-' + md1.sibPenalty : '0'}</span>`],
    ['→ 上位系統 小計 (素点−減点)', `<b>${md1.upperPts ?? '-'}</b>`]
  ];
  if (md1.overlayBonus) m1Rows.push(['手動オーバーレイ加点', `+${md1.overlayBonus}`]);
  if (md1.overlayPenalty) m1Rows.push(['手動オーバーレイ減点(BESS等)', `<span class="text-rose-600">-${md1.overlayPenalty}</span>`]);
  if (md1.rawSum != null && md1.capReason) { m1Rows.push(['キャップ前合計', `${md1.rawSum}`], ['上限キャップ適用', `<span class="text-rose-700 font-bold">${esc(md1.capReason)}</span>`]); }
  m1Rows.push(['M1 最終スコア', `<b class="text-navy-900">${getMod(s,'m1') ?? '-'} / 100</b>`]);
  document.getElementById('diag-m1-breakdown').innerHTML = m1Rows.map(([k, v]) => `<div class="flex justify-between gap-2"><span>${k}</span><span>${v ?? '-'}</span></div>`).join('');

  if (s.m2Status === 'measured') {
    const m2Rows = [
      [`年間実質ピーク負荷率 ${md2.annualP99UtilPct ?? '-'}% (満点30)`, md2.annualPts],
      [`夜間実質ピーク負荷率 ${md2.nightP99UtilPct ?? '-'}% (満点25)`, md2.nightPts],
      ['+2MW耐性・慢性混雑(80%超時間) (満点22)', md2.sim2mwPts],
      [`普段の中央値負荷 ${md2.p50UtilPct ?? '-'}%＆夏冬ピーク倍率 ${s.seasonalStressRatio}倍 (満点13)`, md2.baseSeasonPts],
      ['昼間逆潮流の吸収メリット (満点10)', md2.reverseBonus],
      [`N-1超過 補助減点 (${md2.n1RiskFlag || '-'})`, `<span class="text-amber-700">${md2.n1Penalty ? '-' + md2.n1Penalty : '0'}</span>`]
    ];
    if (md2.rawSum != null && md2.capReason) { m2Rows.push(['キャップ前合計', `${md2.rawSum}`], ['上限キャップ適用', `<span class="text-rose-700 font-bold">${esc(md2.capReason)}</span>`]); }
    m2Rows.push(['M2 最終スコア', `<b class="text-navy-900">${getMod(s,'m2') ?? '-'} / 100</b>`]);
    document.getElementById('diag-m2-breakdown').innerHTML = m2Rows.map(([k, v]) => `<div class="flex justify-between gap-2"><span>${k}</span><span>${v ?? '-'}</span></div>`).join('');
  } else {
    document.getElementById('diag-m2-breakdown').innerHTML = `<div class="text-slate-600">状態: <b>${esc(getM2StatusMeta(s.m2Status).label)}</b></div><div class="flex justify-between mt-1"><span>M2 最終スコア</span><span><b>${getMod(s,'m2') ?? '-'} / 100</b></span></div>`;
  }

  if (s.infraEvaluated && md3 && im) {
    const m3Rows = [
      [`光ファイバ幹線近接 (${im.nearestFiberBackboneKm ?? '>1.8'}km) (満点50)`, md3.fiberPts],
      [`外周抜け方位 (主要${im.majorRoadDirections8}/8・全公道${im.allRoadDirections8}/8・${im.roadQuadrants4}/4象限) (満点50)`, md3.routePts],
      [' (参考) 幹線道 / 鉄道 最短距離', `${im.nearestMajorRoadKm ?? '-'}km / ${im.nearestRailKm ?? '-'}km`]
    ];
    if (md3.capReason) m3Rows.push(['上限キャップ適用', `<span class="text-rose-700 font-bold">${esc(md3.capReason)}</span>`]);
    m3Rows.push(['M3 最終スコア', `<b class="text-navy-900">${getMod(s,'m3')} / 100</b>`]);
    document.getElementById('diag-m3-breakdown').innerHTML = m3Rows.map(([k, v]) => `<div class="flex justify-between gap-2"><span>${k}</span><span>${v ?? '-'}</span></div>`).join('');
  } else {
    document.getElementById('diag-m3-breakdown').innerHTML = `<div class="text-slate-500">座標未確定（${esc(s.coordAccuracy)}）のため未審査です。上の「座標補正キーコピー」から座標を確定すると自動評価されます。</div>`;
  }

  if (s.infraEvaluated && md4 && im) {
    const m4Rows = [
      ['工業・倉庫適性＆眠れる容量 (満点50)', md4.industrialPts],
      [` (根拠) 純工業地${im.industrialAreaHa}ha / 工業建物${im.industrialBldgCount}棟`, im.sleepingCapacitySignal ? '<span class="text-purple-700 font-bold">★眠れる容量検知</span>' : '通常'],
      ['騒音離隔・住工混在回避 (満点30)', md4.noiseBufferPts],
      [' (市街地指標) 生活道1km / 500m / 住宅地率', `${im.resRoad1kmKm ?? '-'}km / ${im.resRoad500mKm ?? '-'}km / ${im.residentialPct ?? '-'}%`],
      [`平地・開発余地 (森林率${im.forestRatioPct}% / 開発度${im.flatDevIndex}) (満点20)`, md4.flatDevPts]
    ];
    if (md4.capReason) m4Rows.push(['上限キャップ適用', `<span class="text-rose-700 font-bold">${esc(md4.capReason)}</span>`]);
    m4Rows.push(['M4 最終スコア', `<b class="text-navy-900">${getMod(s,'m4')} / 100</b>`]);
    document.getElementById('diag-m4-breakdown').innerHTML = m4Rows.map(([k, v]) => `<div class="flex justify-between gap-2"><span>${k}</span><span>${v ?? '-'}</span></div>`).join('');
  } else {
    document.getElementById('diag-m4-breakdown').innerHTML = `<div class="text-slate-500">座標未確定（${esc(s.coordAccuracy)}）のため未審査です。座標を確定すると自動評価されます。</div>`;
  }

  const ss = s.seasonalSummary || null, mov = s.manualOverlay || null;
  const hopsHtml = Array.isArray(s.upstreamHops) && s.upstreamHops.length
    ? s.upstreamHops.map(h => `<div class="font-mono text-[10px] ${h.congested ? 'text-rose-700 font-bold' : 'text-slate-700'}">・${esc(h.name)}: 最大${h.peakMW}/${h.opCapMW}MW (${h.utilPct}% / 残${h.remMW}MW)${h.congested ? ' [逼迫NG]' : ''}</div>`).join('')
    : '<div class="text-slate-500">上流ホップ8,760h実績なし</div>';
  const fbInfo = s.flowBalanceInfo ? `<br>収支計算残差: <b>入${s.flowBalanceInfo.inMaxMW} / 出${s.flowBalanceInfo.outMaxMW}MW / 最小純負荷${s.flowBalanceInfo.minNetMW}MW / 誤差加算+${s.flowBalanceInfo.residualPadMW}MW</b>` : '';
  document.getElementById('diag-trace-grid').innerHTML = [
    { title: '変電所ハザード判定（重ねるハザードマップ z=15）＆ 都市計画', body: `ハザード判定: <span class="px-1.5 py-0.5 rounded border font-extrabold ${hi.badgeCls}">${esc(hi.shortLabel)}</span><br><span class="text-slate-600">${esc(hi.fullLabel)}</span><br>都市計画: <span class="px-1.5 py-0.5 rounded border font-extrabold ${ui.badgeCls}">${ui.icon} ${esc(ui.label)}</span> / 用途: <span class="px-1.5 py-0.5 rounded border font-extrabold ${zi.badgeCls}">${zi.icon} ${esc(zi.name)}</span>` },
    { title: '全階層 上位系統ハードゲート（FCFS統一・兄弟減点なし）', body: `経路: <b>${esc(getUpperDisp(s))}</b><br>上位兄弟数: <b>${s.upperSiblingCount || 1}件</b> ｜ 上位残枠目安: <b>${s.upstreamRemainingSlots != null ? s.upstreamRemainingSlots + '件分' : '未計測'}</b>${s.upstreamRaceWarning ? ' <span class="text-rose-700 font-bold">⚠上位枠枯渇レース危険</span>' : ''}<div class="mt-1 space-y-0.5">${hopsHtml}</div>` },
    { title: '8,760hデータ品質・年間最大(p100)・p99.9・夜間・バンク偏り', body: `年間最大負荷(p100): <b>${s.actualPeakForwardMW ?? '未計測'}MW</b> / p99.9: <b>${s.actualP999ForwardMW ?? '-'}MW</b> / 夜間19-23時最大: <b>${s.actualNightMax19to23MW ?? '-'}MW</b><br>最悪バンク偏り試算(×1.3/台数): <b>${s.worstBankLoadMW ?? '-'}MW</b> (${s.bankImbalanceOk === false ? '<span class="text-amber-700 font-bold">⚠偏り注意</span>' : (s.bankImbalanceOk === true ? 'OK' : '—')}) ｜ 発電相殺注意: <b>${s.genOffsetWarning ? 'あり(逆潮流<-1MW)' : 'なし'}</b><br>瞬間スパイク疑い: <b>${s.spikeSuspected ? 'あり(p100>p99.9×1.35)' : 'なし'}</b>${fbInfo}` },
    { title: '季節別サマリー・N-1非必須判定・手動オーバーレイ', body: (ss ? `夏(7-9月): 最大<b>${ss.summerPeakMW}MW</b> / 冬(12-2月): 最大<b>${ss.winterPeakMW}MW</b><br>春秋昼間逆潮流: 最大<b>${ss.shoulderDayMaxReverseMW}MW</b> (${ss.shoulderDayReverseHours}h)<br>` : '8,760h直接実測なし<br>') + `N-1非必須(1MW級･単機許容)時判定: <b>${esc(s.verdictNoN1 || '-')}</b> (${esc(s.verdictNoN1ReasonLabel || '-')})<br>` + (mov ? `手動OV: <b>${esc(mov.welcomeZoneStatus)}</b> / BESS:<b>${mov.competingBessCount}件</b>` : `手動OV: 未登録（<code>data/grid_manual_overlays.csv</code>）`) }
  ].map(c => `<div class="bg-slate-50 border border-slate-200 rounded-lg p-3 space-y-1"><div class="font-extrabold text-navy-900">${c.title}</div><div class="text-[11px] text-slate-700 leading-relaxed">${c.body}</div></div>`).join('');
  document.getElementById('diag-official-memo').textContent = s.officialMemo || '-';
}

function buildInquiryText(s) {
  const vi = getVerdictInfo(s), ui = getUrbanInfo(s), zi = getZoningInfo(s), tkm = getTokyoDistKm(s);
  const peakLine = vi.isPass
    ? `貴社公表8,760h実績・年間最大負荷${s.actualPeakForwardMW}MW（p99.9:${s.actualP999ForwardMW ?? '-'}MW / N-1残:${s.n1MarginMW ?? '-'}MW / 通常余力:${vi.marginDisplay || vi.marginText} ※申込済・先約案件未反映）`
    : `貴社公表8,760h上位系統実績ベース（配変運用容量${s.opCapacity}MW / 個別6.6kV実績未公開のため要確認）`;
  const wzLine = s.welcomeZoneRef?.matched
    ? `\n・関電公式ウェルカムゾーン参考：${s.welcomeZoneRef.zoneName}（約${s.welcomeZoneRef.distKm}km／公式6.6kV工期目安：${s.welcomeZoneRef.leadText66kV} ※希望供給開始時期の参考）`
    : '';
  return `件名：【事前相談】高圧受電設備（6.6kV・1,990kW／2MW未満）の系統連系余力確認（${s.name}）\n\n関西電力送配電株式会社 系統連系・配電計画 ご担当者様\n\nお世話になっております。${s.pref}・${s.name}（${s.municipality || s.nearestCity || '周辺'}／大阪駅直線約${tkm ?? '-'}km）にて高圧受電設備（6.6kV・契約電力1,990kW・24時間連続負荷）の設置を検討しており、下記ご確認をお願い申し上げます。\n\n【対象変電所サマリー（自社事前試算・v2.0）】\n・変電所：${s.pref} ${s.name}（${s.voltageClass} / ${s.bankCount}バンク×${s.unitBankCapMW}MW / 運用${s.opCapacity}MW / N-1実効${s.n1FirmCapMW}MW）\n・周辺都市計画参考：${ui.label}${ui.zoneName ? `（${ui.zoneName}）` : ''}／用途地域：${zi.name}\n・潮流状況：${peakLine}\n・上位系統：${getUpperDisp(s)}${s.upstreamRemainingSlots != null ? `（上流実績ベース残枠目安：約${s.upstreamRemainingSlots}件分）` : ''}${wzLine}\n\n【ご確認事項（必須4点）】\n1. ${s.name}および上位系統における需要側（順潮流）1,990kWの最新空き枠（申込済・先約BESS/DC案件を含む）と上位増強要否\n2. 変電所構内6.6kV引き出し口（空きCB・遮断器／出口管路）の空き状況、および専用フィーダー新設時の概算工事費負担金（架空/地中区分）・工期目安\n3. バンク間負荷偏りおよびN-1（変圧器1台停止・点検時・隣接変電所融通）における24時間連続供給可否\n4. 将来的な2,000kW超過リスクがある場合の特高（22kV/33kV）切替要否`;
}

async function copyTextSafe(txt, okMsg) {
  try { await navigator.clipboard.writeText(txt); } catch {
    const ta = document.createElement('textarea'); ta.value = txt; document.body.appendChild(ta); ta.select(); document.execCommand('copy'); ta.remove();
  }
  showToast(okMsg);
}
function openGoogleMapsAt(lat, lng, zoom = 18) {
  window.open(`https://www.google.com/maps/@?api=1&map_action=map&center=${Number(lat).toFixed(6)},${Number(lng).toFixed(6)}&zoom=${zoom}&basemap=satellite`, '_blank', 'noopener');
}
function openStreetViewAt(lat, lng) {
  window.open(`https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=${Number(lat).toFixed(6)},${Number(lng).toFixed(6)}`, '_blank', 'noopener');
}
function openChibanMapAt(lat, lng, zoom = 16.5) {
  window.open(`https://chiban.koaza.net/#${zoom}/${Number(lat).toFixed(6)}/${Number(lng).toFixed(6)}`, '_blank', 'noopener');
}
function openGoogleMapsForCurrent() {
  const s = getSelectedSubstation();
  if (!s) return showToast('変電所を選択してください', true);
  openGoogleMapsAt(s.lat, s.lng, 17);
}
function openChibanForCurrent() {
  const s = getSelectedSubstation();
  if (!s) return showToast('変電所を選択してください', true);
  openChibanMapAt(s.lat, s.lng, 16.0);
}
function copyCoordOverrideKey() {
  const s = getSelectedSubstation();
  if (!s) return showToast('変電所を選択してください', true);
  copyTextSafe(`"${s.pref}:${s.name}": { "lat": null, "lng": null, "note": "要手動確認 (系統BN:${getGridBN(s)}, 空き:${s.estForwardMarginMW}MW, 現行:${s.coordAccuracy})" }`, `substation_coord_overrides.json 用キーをコピーしました（${s.name}）`);
}
function copyInquiryMemo() {
  const s = getSelectedSubstation();
  if (!s) return showToast('変電所を選択してください', true);
  copyTextSafe(buildInquiryText(s), `関西電力送配電事前相談メモをコピーしました（${s.name}）`);
}

function loadFeedbackDB() {
  try { const raw = localStorage.getItem(FB_STORAGE_KEY); feedbackRecords = raw ? JSON.parse(raw) : []; if (!Array.isArray(feedbackRecords)) feedbackRecords = []; } catch { feedbackRecords = []; }
  updateFeedbackNavBadge();
}
function saveFeedbackDB() {
  try { localStorage.setItem(FB_STORAGE_KEY, JSON.stringify(feedbackRecords)); } catch (e) { showToast('保存領域エラー: ' + e.message, true); }
  updateFeedbackNavBadge();
}
function updateFeedbackNavBadge() { const el = document.getElementById('nav-fb-cnt'); if (el) el.textContent = String(feedbackRecords.length); }
function initFeedbackTagCheckboxes() {
  document.getElementById('fb-tags-box').innerHTML = FB_REASON_TAGS.map(tag => `<label class="cursor-pointer select-none"><input type="checkbox" name="fb-tag" value="${esc(tag)}" class="hidden tag-chk" /><span class="inline-block px-2.5 py-1 rounded-lg border border-slate-300 bg-white text-[11px] font-bold text-slate-700 hover:border-navy-900 transition">${esc(tag)}</span></label>`).join('');
}
function populateFeedbackSubSelect(forceSubId = null) {
  const sel = document.getElementById('fb-sub-select'); if (!sel) return;
  const kw = (document.getElementById('fb-sub-filter')?.value || '').trim().toLowerCase();
  const sorted = [...substations].sort((a, b) => getGridBN(b) - getGridBN(a));
  const filtered = kw ? sorted.filter(s => `${s.name} ${s.pref} ${s.nearestCity || ''}`.toLowerCase().includes(kw)) : sorted.slice(0, 250);
  const targetId = forceSubId || sel.value || selectedId || filtered[0]?.id;
  if (targetId && !filtered.some(s => s.id === targetId)) { const ex = substations.find(s => s.id === targetId); if (ex) filtered.unshift(ex); }
  sel.innerHTML = filtered.map(s => `<option value="${esc(s.id)}" ${s.id === targetId ? 'selected' : ''}>[系統:${getGridBN(s)}|総合:${s.infraEvaluated ? getTotalBN(s) : '未審査'}|${s.pref}] ${esc(s.name)}</option>`).join('');
  updateFeedbackSnapshotPreview();
}
function updateFeedbackSnapshotPreview() {
  const s = substations.find(x => x.id === document.getElementById('fb-sub-select')?.value), box = document.getElementById('fb-snapshot-preview');
  if (!s) { box.textContent = '自動スナップショット：変電所を選択してください'; return; }
  box.innerHTML = `<b>自動スナップショット：</b>${esc(s.pref)} ${esc(s.name)} (🏯大阪${getTokyoDistKm(s) ?? '-'}km)<br>総合BN:<b>${s.infraEvaluated ? getTotalBN(s) : '未審査'}</b> / 系統BN:<b>${getGridBN(s)}</b> (M1:${getMod(s,'m1')??'-'}/M2:${getMod(s,'m2')??'-'}/M3:${getMod(s,'m3')??'-'}/M4:${getMod(s,'m4')??'-'})<br>N-1残:${s.n1MarginMW ?? '—'}MW / 通常余力:${s.estForwardMarginMW ?? '—'}MW | ハザード:${esc(getHazardInfo(s).shortLabel)} | 都計:${esc(getUrbanInfo(s).label)}`;
}
function openFeedbackForCurrent() {
  const s = getSelectedSubstation(); resetFeedbackForm();
  if (s) { document.getElementById('fb-sub-filter').value = ''; populateFeedbackSubSelect(s.id); }
  switchTab('feedback');
}
function resetFeedbackForm() {
  document.getElementById('fb-edit-id').value = '';
  document.getElementById('fb-form-title').textContent = '新規 事前相談結果の記録';
  document.getElementById('fb-date').value = new Date().toISOString().slice(0, 10);
  document.getElementById('fb-kw').value = '1990'; document.getElementById('fb-status').value = '検討中';
  document.getElementById('fb-road-m').value = ''; document.getElementById('fb-cost').value = '';
  document.getElementById('fb-months').value = ''; document.getElementById('fb-memo').value = '';
  document.querySelectorAll('input[name="fb-tag"]').forEach(cb => cb.checked = false);
  updateFeedbackSnapshotPreview();
}
function saveFeedbackRecord() {
  const s = substations.find(x => x.id === document.getElementById('fb-sub-select').value);
  if (!s) return showToast('対象変電所を選択してください', true);
  const editId = document.getElementById('fb-edit-id').value;
  const tags = [...document.querySelectorAll('input[name="fb-tag"]:checked')].map(cb => cb.value);
  const existing = editId ? feedbackRecords.find(r => r.recordId === editId) : null;
  const snapshot = existing ? existing.snapshot : {
    bottleneckIndex: getTotalBN(s), gridBottleneckIndex: getGridBN(s),
    m1: getMod(s,'m1'), m2: getMod(s,'m2'), m3: getMod(s,'m3'), m4: getMod(s,'m4'), m6: null,
    infraEvaluated: Boolean(s.infraEvaluated), directHazard: Boolean(s.hazard?.directHazard),
    around1kmFloodPct: s.hazard?.around1kmFloodPct ?? null,
    urbanPlan: s.urbanPlan?.label || '', zoning: s.urbanPlan?.zoning?.name || '', tokyoDistKm: getTokyoDistKm(s),
    m2Status: s.m2Status || '', estForwardMarginMW: s.estForwardMarginMW, upperSiblingCount: s.upperSiblingCount || 1,
    sim2mwNormalExceedHours: s.sim2mw_normal_exceed_hours, modelVersion: payloadMeta.modelVersion || s.modelVersion || '',
    schemaVersion: payloadMeta.schemaVersion || '', snapshotDate: payloadMeta.snapshotDate || new Date().toISOString().slice(0, 10)
  };
  const roadV = document.getElementById('fb-road-m').value, costV = document.getElementById('fb-cost').value, monV = document.getElementById('fb-months').value;
  const rec = {
    recordId: editId || `fb-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
    substationId: s.id, substationName: s.name, pref: s.pref, lat: s.lat, lng: s.lng, coordAccuracy: s.coordAccuracy || '',
    consultDate: document.getElementById('fb-date').value || new Date().toISOString().slice(0, 10),
    requestKw: Number(document.getElementById('fb-kw').value) || 1990, status: document.getElementById('fb-status').value,
    actualRoadDistM: roadV !== '' ? Number(roadV) : null, estCostManYen: costV !== '' ? Number(costV) : null, estLeadMonths: monV !== '' ? Number(monV) : null,
    reasonTags: tags, memo: document.getElementById('fb-memo').value.trim(), snapshot, updatedAt: new Date().toISOString()
  };
  if (existing) { feedbackRecords[feedbackRecords.findIndex(r => r.recordId === editId)] = rec; showToast(`事前相談記録を更新しました（${s.name}）`); }
  else { feedbackRecords.unshift(rec); showToast(`スナップショット付きで保存しました（${s.name}）`); }
  saveFeedbackDB(); resetFeedbackForm(); renderFeedbackView(); renderRankingList();
}
function editFeedbackRecord(recId) {
  const r = feedbackRecords.find(x => x.recordId === recId); if (!r) return;
  document.getElementById('fb-edit-id').value = r.recordId;
  document.getElementById('fb-form-title').textContent = `記録編集：${r.substationName}`;
  document.getElementById('fb-sub-filter').value = ''; populateFeedbackSubSelect(r.substationId);
  document.getElementById('fb-date').value = r.consultDate || ''; document.getElementById('fb-kw').value = r.requestKw ?? 1990;
  document.getElementById('fb-status').value = r.status || '検討中'; document.getElementById('fb-road-m').value = r.actualRoadDistM ?? '';
  document.getElementById('fb-cost').value = r.estCostManYen ?? ''; document.getElementById('fb-months').value = r.estLeadMonths ?? '';
  document.getElementById('fb-memo').value = r.memo || '';
  const tset = new Set(r.reasonTags || []);
  document.querySelectorAll('input[name="fb-tag"]').forEach(cb => cb.checked = tset.has(cb.value));
}
function deleteFeedbackRecord(recId) {
  if (!confirm('この事前相談記録を削除しますか？')) return;
  feedbackRecords = feedbackRecords.filter(x => x.recordId !== recId);
  saveFeedbackDB(); renderFeedbackView(); renderRankingList(); showToast('記録を削除しました');
}
function renderFeedbackView() {
  document.getElementById('fb-cnt-ok').textContent = feedbackRecords.filter(r => r.status === '連系可').length;
  document.getElementById('fb-cnt-cond').textContent = feedbackRecords.filter(r => r.status === '条件付可').length;
  document.getElementById('fb-cnt-ng').textContent = feedbackRecords.filter(r => r.status === '不可').length;
  document.getElementById('fb-cnt-pend').textContent = feedbackRecords.filter(r => r.status === '検討中').length;
  const tagCnt = {};
  feedbackRecords.forEach(r => (r.reasonTags || []).forEach(t => { tagCnt[t] = (tagCnt[t] || 0) + 1; }));
  const tagPairs = Object.entries(tagCnt).sort((a, b) => b[1] - a[1]);
  document.getElementById('fb-tag-summary').innerHTML = tagPairs.length ? tagPairs.map(([t, c]) => `<span class="px-2 py-0.5 rounded bg-white border border-slate-300 font-bold text-navy-900">${esc(t)}: <span class="text-rose-700">${c}件</span></span>`).join('') : '<span class="text-slate-400">まだ真因タグの記録がありません</span>';
  const fSt = document.getElementById('fb-filter-status')?.value || 'all';
  const list = fSt === 'all' ? feedbackRecords : feedbackRecords.filter(r => r.status === fSt);
  const box = document.getElementById('fb-list-container');
  if (!list.length) { box.innerHTML = `<div class="p-8 text-center text-xs text-slate-400 border border-dashed rounded-xl">該当する事前相談記録がありません。</div>`; return; }
  const stCls = st => st === '連系可' ? 'bg-emerald-600 text-white' : (st === '条件付可' ? 'bg-blue-600 text-white' : (st === '不可' ? 'bg-rose-600 text-white' : 'bg-amber-500 text-white'));
  box.innerHTML = list.map(r => {
    const sn = r.snapshot || {};
    return `<div class="bg-white border border-slate-200 rounded-xl p-3 text-xs space-y-1.5 shadow-sm">
      <div class="flex items-start justify-between gap-2">
        <div class="flex items-center gap-1.5 flex-wrap"><span class="px-2 py-0.5 rounded font-extrabold text-[10px] ${stCls(r.status)}">${esc(r.status)}</span><span class="font-mono text-slate-500">${esc(r.consultDate)}</span><span class="font-extrabold text-navy-900">${esc(r.pref)} ${esc(r.substationName)}</span><span class="font-mono text-slate-600">(${r.requestKw}kW)</span></div>
        <div class="flex items-center gap-1 shrink-0"><button onclick="openDiagnose('${esc(r.substationId)}')" class="px-2 py-0.5 rounded bg-slate-100 hover:bg-navy-900 hover:text-white border text-[10px] font-bold">変電所</button><button onclick="editFeedbackRecord('${esc(r.recordId)}')" class="px-2 py-0.5 rounded bg-slate-100 hover:bg-blue-600 hover:text-white border text-[10px] font-bold">編集</button><button onclick="deleteFeedbackRecord('${esc(r.recordId)}')" class="px-2 py-0.5 rounded bg-slate-100 hover:bg-rose-600 hover:text-white border text-[10px] font-bold">削除</button></div>
      </div>
      <div class="flex flex-wrap gap-2 font-mono text-[11px] text-slate-700"><span>工事費: <b>${r.estCostManYen != null ? r.estCostManYen.toLocaleString() + '万円' : '-'}</b></span><span>工期: <b>${r.estLeadMonths != null ? r.estLeadMonths + 'ヶ月' : '-'}</b></span><span>実道路: <b>${r.actualRoadDistM != null ? r.actualRoadDistM + 'm' : '-'}</b></span></div>
      <div class="bg-slate-50 border rounded p-1.5 font-mono text-[10px] text-slate-600">相談時スナップショット: 総合BN=<b>${sn.infraEvaluated === false ? '未審査' : (sn.bottleneckIndex ?? '-')}</b> / 系統BN=<b>${sn.gridBottleneckIndex ?? '-'}</b> (M1:${sn.m1 ?? '-'}/M2:${sn.m2 ?? '-'}/M3:${sn.m3 ?? '-'}/M4:${sn.m4 ?? '-'}) | 空き:${sn.estForwardMarginMW ?? '-'}MW | 版:${esc(sn.modelVersion || '-')}</div>
      ${(r.reasonTags && r.reasonTags.length) ? `<div class="flex flex-wrap gap-1">${r.reasonTags.map(t => `<span class="px-1.5 py-0.5 rounded bg-rose-50 text-rose-800 border border-rose-200 text-[10px] font-bold">${esc(t)}</span>`).join('')}</div>` : ''}
      ${r.memo ? `<div class="text-slate-700 whitespace-pre-wrap">${esc(r.memo)}</div>` : ''}
    </div>`;
  }).join('');
}
function renderSubFeedbackMiniList(s) {
  const box = document.getElementById('diag-sub-fb-list');
  const hits = feedbackRecords.filter(r => r.substationId === s.id || (r.pref === s.pref && r.substationName === s.name));
  if (!hits.length) { box.innerHTML = '<div class="text-slate-400">この変電所の事前相談記録はまだありません。</div>'; return; }
  box.innerHTML = hits.map(r => `<div class="p-2 rounded bg-slate-50 border text-[11px] space-y-0.5"><div class="flex justify-between font-bold"><span>${esc(r.consultDate)} / ${esc(r.status)} (${r.requestKw}kW)</span><span>${r.estCostManYen != null ? r.estCostManYen + '万円' : '-'} / ${r.estLeadMonths != null ? r.estLeadMonths + 'ヶ月' : '-'}</span></div><div class="text-slate-600">${esc((r.reasonTags || []).join('・') || '真因タグなし')} ${esc(r.memo || '')}</div></div>`).join('');
}
function exportFeedbackJSON() {
  const blob = new Blob([JSON.stringify({ exportedAt: new Date().toISOString(), count: feedbackRecords.length, records: feedbackRecords }, null, 2)], { type: 'application/json' });
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = `gridscout_feedback_${new Date().toISOString().slice(0, 10)}.json`; a.click();
  showToast(`フィードバックDB（${feedbackRecords.length}件）をJSON出力しました`);
}
function importFeedbackJSON(ev) {
  const f = ev.target.files?.[0]; if (!f) return;
  const rd = new FileReader();
  rd.onload = e => {
    try {
      const parsed = JSON.parse(e.target.result), arr = Array.isArray(parsed) ? parsed : (parsed.records || []);
      if (!Array.isArray(arr)) throw new Error('配列形式ではありません');
      const byId = new Map(feedbackRecords.map(r => [r.recordId, r])); let added = 0;
      arr.forEach(item => {
        if (!item || !item.substationName) return;
        const rid = item.recordId || `fb-imp-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
        item.recordId = rid; if (!byId.has(rid)) added++; byId.set(rid, item);
      });
      feedbackRecords = [...byId.values()].sort((a, b) => String(b.consultDate || '').localeCompare(String(a.consultDate || '')));
      saveFeedbackDB(); renderFeedbackView(); renderRankingList();
      showToast(`JSONインポート完了（新規追加 ${added}件 / 合計 ${feedbackRecords.length}件）`);
    } catch (err) { showToast('JSON読込エラー: ' + err.message, true); }
  };
  rd.readAsText(f, 'utf-8'); ev.target.value = '';
}
function exportFeedbackCSV() {
  const hd = ['相談日','都県','変電所名','申込kW','結果','概算工事費(万円)','工期(ヶ月)','実道路(m)','NG真因タグ','メモ','総合BN','系統BN','M1','M2','M3','M4','厳格空きMW','モデル版','スナップショット日'];
  const rows = feedbackRecords.map(r => {
    const sn = r.snapshot || {};
    return [r.consultDate, r.pref, r.substationName, r.requestKw, r.status, r.estCostManYen ?? '', r.estLeadMonths ?? '', r.actualRoadDistM ?? '', (r.reasonTags || []).join('|'), (r.memo || '').replace(/\n/g, ' '), sn.bottleneckIndex ?? '', sn.gridBottleneckIndex ?? '', sn.m1 ?? '', sn.m2 ?? '', sn.m3 ?? '', sn.m4 ?? '', sn.estForwardMarginMW ?? '', sn.modelVersion ?? '', sn.snapshotDate ?? ''].map(v => `"${String(v ?? '').replace(/"/g, '""')}"`).join(',');
  });
  const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob(['\uFEFF' + [hd.join(','), ...rows].join('\n')], { type: 'text/csv;charset=utf-8;' })); a.download = `gridscout_feedback_${new Date().toISOString().slice(0, 10)}.csv`; a.click();
}
function exportFilteredCSV() {
  const hd = ['順位','厳格判定(v2.0)','判定理由','N-1非必須判定','余力段階','大阪駅距離km','関電増強マップ','関電ウェルカムゾーン6.6kV(5km圏)','直下ハザード','直下ハザード詳細','周囲1km浸水率%','都市計画区分','都市計画区域名','用途地域','周辺1.6km工業系','参考総合BN(PASSのみ)','参考系統BN(PASSのみ)','立地審査済','M1','M2','M3通信道路','M4工業平地','座標確度','府県','変電所No','変電所名','市区町村','バンク','単機MW','運用MW','N-1実効MW','年間最大負荷MW','p99.9負荷MW','夜間19-23時最大MW','実績ベース余力MW(先約未反映)','N-1残MW','発電相殺注意','都心部地中注意','上位負荷率%','上位残枠数','上位兄弟数','上位設備','緯度','経度'];
  const rows = lastResults.map((s, i) => {
    const vi = getVerdictInfo(s), im = s.infraMetrics || {}, ui = getUrbanInfo(s), zi = getZoningInfo(s), hi = getHazardInfo(s), bz = getKepcoBessInfo(s);
    const wzTxt = s.welcomeZoneRef?.matched ? `${s.welcomeZoneRef.zoneName}(${s.welcomeZoneRef.distKm}km/6.6kV:${s.welcomeZoneRef.leadText66kV})` : '';
    return [i + 1, vi.verdict, vi.label, s.verdictNoN1 || '', vi.bandLbl, getTokyoDistKm(s) ?? '', bz.shortLabel, wzTxt, hi.directHazard ? 'NG' : (hi.hasData ? '安全' : ''), hi.directReasons.join('･'), hi.around1kmFloodPct ?? '', ui.hasData ? ui.label : '', ui.zoneName, zi.hasData ? zi.name : '', zi.nearbyIndustrialNames.join('･'), getTotalBN(s) ?? '', getGridBN(s) ?? '', s.infraEvaluated ? 'YES' : 'NO', getMod(s,'m1') ?? '', getMod(s,'m2') ?? '', getMod(s,'m3') ?? '', getMod(s,'m4') ?? '', s.coordAccuracy || '', s.pref, s.substationNo || '', s.name, s.municipality || s.nearestCity || '', s.bankCount, s.unitBankCapMW, s.opCapacity, s.n1FirmCapMW, s.actualPeakForwardMW ?? '', s.actualP999ForwardMW ?? '', s.actualNightMax19to23MW ?? '', vi.marginVal ?? '', s.n1MarginMW ?? '', s.genOffsetWarning ? 'YES' : '', s.isDowntownUnderground ? 'YES' : '', s.upstreamMaxUtilPct ?? '', s.upstreamRemainingSlots ?? '', s.upperSiblingCount ?? 1, getUpperDisp(s), s.lat, s.lng].map(v => `"${String(v ?? '').replace(/"/g, '""')}"`).join(',');
  });
  const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob(['\uFEFF' + [hd.join(','), ...rows].join('\n')], { type: 'text/csv;charset=utf-8;' })); a.download = `kepco_v2_strict_${new Date().toISOString().slice(0, 10)}.csv`; a.click();
}

function loadSampleFlowCSV() {
  document.getElementById('flow-op-cap').value = 59;
  const rows = ['日時,潮流実績(MW)'];
  for (let m = 1; m <= 12; m++) {
    const mm = String(m).padStart(2, '0');
    rows.push(`2025/${mm}/15 03:00,${(18.5 + (m <= 2 || m === 12 ? 3 : 0)).toFixed(1)}`, `2025/${mm}/15 12:00,${(-(m >= 4 && m <= 5 ? 49.5 : 38)).toFixed(1)}`, `2025/${mm}/15 15:00,${(m >= 7 && m <= 9 ? 34.2 : 25).toFixed(1)}`);
  }
  document.getElementById('flow-csv-text').value = rows.join('\n');
  analyzeFlowCSV();
}
function analyzeFlowCSV() {
  const raw = document.getElementById('flow-csv-text').value.trim(); if (!raw) return;
  const op = parseFloat(document.getElementById('flow-op-cap').value) || 59, mul = document.getElementById('flow-sign').value === 'positive' ? 1 : -1;
  let maxF = 0, maxR = 0; const mF = Array(12).fill(0), mR = Array(12).fill(0);
  raw.split(/\r?\n/).forEach(l => {
    const c = l.split(/[,\t]/); if (c.length < 2) return;
    const v = parseFloat(c[c.length - 1]) * mul; if (isNaN(v)) return;
    const mm = c[0].match(/[\/\-](\d{1,2})[\/\-]/), mo = mm ? Math.min(12, Math.max(1, parseInt(mm[1], 10))) : 1;
    if (v > maxF) maxF = v; if (v < 0 && -v > maxR) maxR = -v;
    if (v > mF[mo - 1]) mF[mo - 1] = v; if (v < 0 && -v > mR[mo - 1]) mR[mo - 1] = -v;
  });
  document.getElementById('res-max-forward').textContent = `${maxF.toFixed(1)} MW`;
  document.getElementById('res-forward-margin').textContent = `${Math.max(0, op - maxF).toFixed(1)} MW`;
  document.getElementById('res-max-reverse').textContent = `${maxR.toFixed(1)} MW`;
  if (flowChart) flowChart.destroy();
  flowChart = new Chart(document.getElementById('flowChart'), {
    type: 'bar',
    data: { labels: ['1月','2月','3月','4月','5月','6月','7月','8月','9月','10月','11月','12月'], datasets: [{ label: '最大順潮流(MW)', data: mF, backgroundColor: '#ef4444' }, { label: '最大逆潮流(MW・下向)', data: mR.map(v => -v), backgroundColor: '#3b82f6' }, { label: '運用容量(MW)', data: Array(12).fill(op), type: 'line', borderColor: '#dc2626', borderDash: [5, 5], pointRadius: 0 }] },
    options: { responsive: true, maintainAspectRatio: false }
  });
}

function switchTab(t) {
  ['search', 'diagnose', 'feedback', 'flow'].forEach(k => {
    document.getElementById(`view-${k}`).classList.toggle('hidden', k !== t);
    const b = document.getElementById(`nav-${k}`);
    if (k === t) { b.classList.add('bg-emerald-600', 'text-white'); b.classList.remove('text-slate-300'); }
    else { b.classList.remove('bg-emerald-600', 'text-white'); b.classList.add('text-slate-300'); }
  });
  if (t === 'search') { executeSearch(false); setTimeout(() => mapInstance && mapInstance.invalidateSize(), 60); }
  if (t === 'diagnose') renderDiagnose();
  if (t === 'feedback') { populateFeedbackSubSelect(); renderFeedbackView(); }
}

document.addEventListener('DOMContentLoaded', () => {
  loadFeedbackDB(); loadZoneFeedbackDB(); initFeedbackTagCheckboxes(); resetFeedbackForm();
  renderTokyoDistControls(); switchTab('search'); reloadLatestJson(false);
});
// === END: app.js ===

/* ==================== 変電所名ダイレクト検索（全件・フィルタ貫通ジャンプ） ==================== */
let directSearchHits = [];

function onDirectSubSearchInput(rawVal) {
  const box = document.getElementById('direct-sub-results');
  if (!box) return;
  const q = String(rawVal || '').trim().toLowerCase();
  if (!q) {
    directSearchHits = [];
    box.classList.add('hidden');
    box.innerHTML = '';
    return;
  }
  const tokens = q.split(/\s+/).filter(Boolean);
  const scored = [];
  for (const s of substations) {
    const noStr = String(s.substationNo || '').toLowerCase();
    const nmStr = String(s.name || '').toLowerCase();
    const prefStr = String(s.pref || '').toLowerCase();
    const muniStr = String(s.municipality || s.nearestCity || '').toLowerCase();
    const hay = `${noStr} ${nmStr} ${prefStr} ${muniStr}`;
    if (!tokens.every(tk => hay.includes(tk))) continue;
    let prio = 3;
    if (nmStr === q || nmStr === q + '変電所' || noStr === q) prio = 0;
    else if (nmStr.startsWith(q) || noStr.startsWith(q)) prio = 1;
    else if (nmStr.includes(q)) prio = 2;
    scored.push({ s, prio });
  }
  scored.sort((a, b) => a.prio - b.prio || (getVerdictSortOrder(a.s) - getVerdictSortOrder(b.s)) || (getActiveBNNum(b.s) - getActiveBNNum(a.s)));
  directSearchHits = scored.slice(0, 25).map(x => x.s);

  if (!directSearchHits.length) {
    box.innerHTML = `<div class="p-3 text-xs text-slate-500 text-center">「${esc(rawVal)}」に一致する変電所が見つかりませんでした（全${substations.length}件検索）</div>`;
    box.classList.remove('hidden');
    return;
  }
  box.innerHTML = directSearchHits.map(s => {
    const vi = getVerdictInfo(s);
    const hi = typeof getHazardInfo === 'function' ? getHazardInfo(s) : null;
    const bz = typeof getKepcoBessInfo === 'function' ? getKepcoBessInfo(s) : null;
    const inCur = lastResults.some(x => x.id === s.id);
    return `<div onclick="jumpToSubstationDirect('${esc(s.id)}', false)" class="px-3 py-2 hover:bg-emerald-50 cursor-pointer flex items-center justify-between gap-2 text-xs">
      <div class="flex items-center gap-1.5 flex-wrap min-w-0">
        <span class="px-1.5 py-0.5 rounded font-mono font-extrabold text-[10px] border ${vi.badgeCls}">${esc(vi.shortBadge)}</span>
        ${s.substationNo ? `<span class="px-1.5 py-0.5 rounded bg-slate-200 text-slate-800 font-mono text-[10px] font-bold">${esc(s.substationNo)}</span>` : ''}
        <span class="font-bold text-navy-900">${esc(s.name)}</span>
        <span class="text-[11px] text-slate-600">${esc(s.pref)} ${esc(s.municipality || s.nearestCity || '')}</span>
        ${bz && bz.status !== 'unknown' ? `<span class="px-1.5 py-0.5 rounded border text-[10px] font-bold ${bz.badgeCls}">${esc(bz.shortLabel)}</span>` : ''}
        ${hi && hi.directHazard ? `<span class="px-1.5 py-0.5 rounded border text-[10px] font-bold ${hi.badgeCls}">🌊直下ハザード</span>` : ''}
        ${!inCur ? `<span class="px-1.5 py-0.5 rounded bg-slate-100 text-slate-500 text-[10px]">フィルタ外</span>` : ''}
      </div>
      <div class="flex items-center gap-1 shrink-0">
        <button type="button" onclick="event.stopPropagation();jumpToSubstationDirect('${esc(s.id)}', false)" class="px-2 py-1 rounded bg-emerald-600 hover:bg-emerald-500 text-white text-[10px] font-bold">地図へ</button>
        <button type="button" onclick="event.stopPropagation();jumpToSubstationDirect('${esc(s.id)}', true)" class="px-2 py-1 rounded bg-navy-900 hover:bg-slate-700 text-white text-[10px] font-bold">詳細検算</button>
      </div>
    </div>`;
  }).join('');
  box.classList.remove('hidden');
}

function onDirectSubSearchKeydown(ev) {
  if (ev.key === 'Enter' && directSearchHits.length > 0) {
    ev.preventDefault();
    jumpToSubstationDirect(directSearchHits[0].id, false);
  } else if (ev.key === 'Escape') {
    clearDirectSubSearch();
  }
}

function clearDirectSubSearch() {
  const inp = document.getElementById('direct-sub-search');
  const box = document.getElementById('direct-sub-results');
  if (inp) inp.value = '';
  if (box) { box.classList.add('hidden'); box.innerHTML = ''; }
  directSearchHits = [];
}

function jumpToSubstationDirect(subId, goDiagnose = false) {
  const s = substations.find(x => x.id === subId);
  if (!s) return;
  const box = document.getElementById('direct-sub-results');
  if (box) box.classList.add('hidden');
  const inp = document.getElementById('direct-sub-search');
  if (inp) inp.value = s.name;

  // 検索した変電所を先頭へ配置（フィルタ除外・120件以降にある場合も地図＆右リスト先頭に必ず表示）
  lastResults = [s, ...lastResults.filter(x => x.id !== subId)];
  const badge = document.getElementById('map-hit-badge');
  if (badge) badge.textContent = `${lastResults.length}件`;
  selectedId = subId;
  if (goDiagnose) {
    openDiagnose(subId);
  } else {
    switchTab('search');
    focusSubstation(subId, true);
    const rankBox = document.getElementById('ranking-list');
    if (rankBox) rankBox.scrollTop = 0;
    const anchor = document.getElementById('results-anchor');
    if (anchor) anchor.scrollIntoView({ behavior: 'smooth', block: 'start' });
    showToast(`🔍 ${s.name}（${s.pref}）へジャンプしました`);
  }
}

document.addEventListener('click', (e) => {
  const inp = document.getElementById('direct-sub-search');
  const box = document.getElementById('direct-sub-results');
  if (!inp || !box) return;
  if (!inp.contains(e.target) && !box.contains(e.target)) box.classList.add('hidden');
});

/* ==================== ピンポイント非農地ゾーン解析（クラウド直接投入・Antigravityトークン0消費） ==================== */
const PINPOINT_GH_REPO = '875tokaemta/gridscout-kepco';
const PINPOINT_GH_WF = 'scout_zones.yml';
const PINPOINT_PAT_KEY = 'gridscout_gh_actions_pat_v1';
let pinpointScoutQueue = [];

function addSubToPinpointQueue(name) {
  const nm = String(name || '').trim();
  if (nm && !pinpointScoutQueue.includes(nm)) pinpointScoutQueue.push(nm);
}
function removeSubFromPinpointQueue(name) {
  pinpointScoutQueue = pinpointScoutQueue.filter(x => x !== name);
  renderPinpointScoutModalBody();
}
function clearPinpointQueue() {
  pinpointScoutQueue = [];
  renderPinpointScoutModalBody();
}
function ensurePinpointModal() {
  let m = document.getElementById('pinpoint-scout-modal');
  if (m) return m;
  m = document.createElement('div');
  m.id = 'pinpoint-scout-modal';
  m.className = 'hidden fixed inset-0 z-[9990] bg-slate-900/60 backdrop-blur-[1px] flex items-center justify-center p-4';
  m.addEventListener('click', (e) => { if (e.target === m) closePinpointScoutModal(); });
  m.innerHTML = `<div class="bg-white rounded-2xl shadow-2xl border border-slate-200 max-w-xl w-full overflow-hidden">
    <div class="px-4 py-3 bg-navy-900 text-white flex items-center justify-between gap-2">
      <div class="font-extrabold text-sm">🛰 ピンポイント非農地ゾーン解析（GitHubクラウド＋AI Studio API）</div>
      <button type="button" onclick="closePinpointScoutModal()" class="text-slate-300 hover:text-white text-lg font-bold leading-none px-1">&times;</button>
    </div>
    <div id="pinpoint-scout-body" class="p-4 space-y-3 text-xs"></div>
  </div>`;
  document.body.appendChild(m);
  return m;
}
function openPinpointScoutModal(subId) {
  const s = substations.find(x => x.id === subId) || getSelectedSubstation();
  if (s && s.name) addSubToPinpointQueue(s.name);
  const m = ensurePinpointModal();
  renderPinpointScoutModalBody();
  m.classList.remove('hidden');
}
function closePinpointScoutModal() {
  const m = document.getElementById('pinpoint-scout-modal');
  if (m) m.classList.add('hidden');
}
function renderPinpointScoutModalBody() {
  const body = document.getElementById('pinpoint-scout-body');
  if (!body) return;
  const savedPat = localStorage.getItem(PINPOINT_PAT_KEY) || '';
  const listStr = pinpointScoutQueue.join(',');
  const chips = pinpointScoutQueue.length
    ? pinpointScoutQueue.map(nm => `<span class="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-lime-100 text-lime-950 border border-lime-400 font-bold">${esc(nm)}<button type="button" onclick="removeSubFromPinpointQueue('${esc(nm)}')" class="text-rose-700 hover:text-rose-900 font-black ml-0.5">&times;</button></span>`).join('')
    : '<span class="text-slate-400">変電所が選択されていません</span>';
  body.innerHTML = `
    <div class="bg-emerald-50 border border-emerald-200 rounded-xl p-2.5 text-[11px] text-emerald-950 leading-relaxed">
      <b>Antigravityトークン0消費：</b>GitHub Actions上の無料クラウド＋登録済AI Studioキー(<code>GEMINI_API_KEY</code>)だけで、非線引き/工業域の🟢非農地抽出＆衛星AI判定を実行し自動反映します（1変電所あたり約3〜5分）。
    </div>
    <div class="space-y-1.5">
      <div class="flex items-center justify-between">
        <span class="font-bold text-navy-900">解析対象キュー（${pinpointScoutQueue.length}件・複数まとめて投入可）</span>
        ${pinpointScoutQueue.length ? `<button type="button" onclick="clearPinpointQueue()" class="text-[11px] text-rose-600 hover:underline font-bold">全クリア</button>` : ''}
      </div>
      <div class="flex flex-wrap gap-1.5 p-2 rounded-lg bg-slate-50 border border-slate-200 min-h-[38px]">${chips}</div>
      <input id="pinpoint-targets-input" type="text" value="${esc(listStr)}" oninput="pinpointScoutQueue=this.value.split(',').map(x=>x.trim()).filter(Boolean)" placeholder="変電所名をカンマ区切りで入力（例: 高槻変電所,草津変電所）" class="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 font-mono text-xs" />
    </div>
    <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
      <button type="button" onclick="copyAndOpenGitHubScout()" class="px-3 py-2 rounded-xl bg-navy-900 hover:bg-slate-700 text-white font-extrabold text-xs">📋 名前コピー＆GitHub実行画面を開く</button>
      <button type="button" onclick="dispatchPinpointScoutDirect(false)" class="px-3 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white font-extrabold text-xs">🚀 画面から1クリック直接起動</button>
    </div>
    <div class="flex items-center justify-between gap-2 pt-1 border-t border-slate-200">
      <button type="button" onclick="dispatchPinpointScoutDirect(true)" class="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white font-bold text-[11px]">⚡ 未解析の上位12件を自動解析(AUTO)</button>
      <a href="https://github.com/${PINPOINT_GH_REPO}/actions/workflows/${PINPOINT_GH_WF}" target="_blank" rel="noopener" class="text-[11px] text-blue-700 hover:underline font-bold">実行履歴(Actions)を見る →</a>
    </div>
    <details class="bg-slate-50 border border-slate-200 rounded-xl p-2.5">
      <summary class="cursor-pointer font-bold text-slate-700 text-[11px]">🔑 1クリック直接起動用のGitHubトークン設定（${savedPat ? '設定済 ✓' : '未設定・任意'}）</summary>
      <div class="mt-2 space-y-1.5 text-[11px] text-slate-600">
        <div>GitHubの Fine-grained PAT（<code>Actions: Read and write</code> のみ付与）をこのブラウザに保存すると、「🚀直接起動」ボタンだけで実行できます（外部送信やリポジトリ保存は一切されません）。</div>
        <div class="flex items-center gap-1.5">
          <input id="pinpoint-pat-input" type="password" value="${esc(savedPat)}" placeholder="github_pat_..." class="flex-1 px-2 py-1 rounded border border-slate-300 bg-white font-mono text-xs" />
          <button type="button" onclick="savePinpointPat()" class="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-white font-bold">保存</button>
          ${savedPat ? `<button type="button" onclick="clearPinpointPat()" class="px-2 py-1 rounded bg-rose-100 text-rose-800 border border-rose-300 font-bold">削除</button>` : ''}
        </div>
      </div>
    </details>
    <div id="pinpoint-dispatch-status" class="text-[11px] font-bold text-slate-700"></div>`;
}
function savePinpointPat() {
  const v = (document.getElementById('pinpoint-pat-input')?.value || '').trim();
  if (!v) return showToast('トークンを入力してください', true);
  localStorage.setItem(PINPOINT_PAT_KEY, v);
  showToast('GitHubトークンをこのブラウザに保存しました');
  renderPinpointScoutModalBody();
}
function clearPinpointPat() {
  localStorage.removeItem(PINPOINT_PAT_KEY);
  showToast('保存済みトークンを削除しました');
  renderPinpointScoutModalBody();
}
function copyAndOpenGitHubScout() {
  const val = (document.getElementById('pinpoint-targets-input')?.value || '').trim() || 'AUTO';
  copyTextSafe(val, `「${val}」をコピーしました。開いたGitHub画面で Run workflow に貼り付けて実行してください`);
  window.open(`https://github.com/${PINPOINT_GH_REPO}/actions/workflows/${PINPOINT_GH_WF}`, '_blank', 'noopener');
}
async function dispatchPinpointScoutDirect(isAuto) {
  const st = document.getElementById('pinpoint-dispatch-status');
  const pat = (localStorage.getItem(PINPOINT_PAT_KEY) || '').trim();
  const targets = isAuto ? 'AUTO' : ((document.getElementById('pinpoint-targets-input')?.value || '').trim());
  if (!targets) return showToast('解析する変電所名を入れてください', true);
  if (!pat) {
    if (st) st.innerHTML = '<span class="text-amber-800">※1クリック直接起動には下の「🔑トークン設定」が必要です（未設定でも左の「📋コピー＆GitHub画面を開く」からすぐ実行できます）。</span>';
    return;
  }
  if (st) st.textContent = 'GitHub Actionsへ起動リクエスト送信中...';
  try {
    const res = await fetch(`https://api.github.com/repos/${PINPOINT_GH_REPO}/actions/workflows/${PINPOINT_GH_WF}/dispatches`, {
      method: 'POST',
      headers: { 'Accept': 'application/vnd.github+json', 'Authorization': `Bearer ${pat}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({ ref: 'main', inputs: { target_substations: targets, auto_next_count: '12', batch_size: '4', enable_vision: true, force_refresh_vision: false } })
    });
    if (!res.ok) {
      const errTxt = await res.text();
      throw new Error(`HTTP ${res.status}: ${errTxt.slice(0, 120)}`);
    }
    if (st) st.innerHTML = `<span class="text-emerald-700">✅ クラウド解析を起動しました！（対象: ${esc(targets)}）完了後（約5分〜）に画面をリロードしてください。</span>`;
    showToast(`🚀 クラウド解析を起動しました（${targets}）`);
    if (!isAuto) pinpointScoutQueue = [];
  } catch (e) {
    if (st) st.innerHTML = `<span class="text-rose-700">起動エラー: ${esc(e.message)}</span>`;
    showToast('クラウド起動エラー: ' + e.message, true);
  }
}

/* ==================== 地図上ペン書込＆メモ付箋ツール（地理座標連動・ローカル保存） ==================== */
const MAP_DRAW_STORAGE_KEY = 'gridscout_map_drawings_kepco_v1';
let mapPenActive = false;
let mapPenTool = 'pen'; // 'pen' | 'memo'
let mapPenColor = '#ef4444';
let mapPenWeight = 5;
let mapDrawVisible = true;
let mapDrawLayer = null;
let mapDrawItems = [];
let __penDrawing = false;
let __penActivePts = [];
let __penLiveShadow = null;
let __penLiveLine = null;
let __penPointerBound = false;

function loadMapDrawings() {
  try {
    const raw = localStorage.getItem(MAP_DRAW_STORAGE_KEY);
    const arr = raw ? JSON.parse(raw) : [];
    mapDrawItems = Array.isArray(arr) ? arr : [];
  } catch {
    mapDrawItems = [];
  }
}
function saveMapDrawings() {
  try { localStorage.setItem(MAP_DRAW_STORAGE_KEY, JSON.stringify(mapDrawItems)); } catch {}
}
function initMapPenLayer() {
  if (!mapInstance) return;
  if (!mapInstance.getPane('drawPane')) {
    mapInstance.createPane('drawPane');
    const dp = mapInstance.getPane('drawPane');
    dp.style.zIndex = 650;
  }
  if (!mapDrawLayer) {
    mapDrawLayer = L.layerGroup().addTo(mapInstance);
  }
  loadMapDrawings();
  bindMapPenPointerEvents();
  renderMapDrawings();
  renderMapPenToolbar();
}
function bindMapPenPointerEvents() {
  if (__penPointerBound || !mapInstance) return;
  const container = mapInstance.getContainer();
  if (!container) return;
  __penPointerBound = true;

  const isControlTarget = (ev) => Boolean(ev.target && ev.target.closest && ev.target.closest('.leaflet-control, #map-pen-floating-bar, button, input, a'));

  container.addEventListener('pointerdown', (ev) => {
    if (!mapPenActive || ev.button === 2 || isControlTarget(ev)) return;
    ev.preventDefault();
    ev.stopPropagation();
    const ll = mapInstance.mouseEventToLatLng(ev);
    if (!ll) return;
    if (mapPenTool === 'memo') {
      const txt = window.prompt('地図に貼るメモを入力（例：ここ進入路OK / 道路幅確認要 / AI見逃し土地）', '');
      if (txt && txt.trim()) {
        mapDrawItems.push({ type: 'memo', color: mapPenColor, lat: Number(ll.lat.toFixed(6)), lng: Number(ll.lng.toFixed(6)), text: txt.trim() });
        saveMapDrawings();
        mapDrawVisible = true;
        renderMapDrawings();
        renderMapPenToolbar();
        showToast(`📌 メモ「${txt.trim()}」を配置しました`);
      }
      return;
    }
    __penDrawing = true;
    __penActivePts = [[Number(ll.lat.toFixed(6)), Number(ll.lng.toFixed(6))]];
    try { container.setPointerCapture(ev.pointerId); } catch {}
    if (__penLiveShadow) mapDrawLayer.removeLayer(__penLiveShadow);
    if (__penLiveLine) mapDrawLayer.removeLayer(__penLiveLine);
    __penLiveShadow = L.polyline(__penActivePts, { color: '#0f172a', weight: mapPenWeight + 3, opacity: 0.45, lineCap: 'round', lineJoin: 'round', pane: 'drawPane', interactive: false }).addTo(mapDrawLayer);
    __penLiveLine = L.polyline(__penActivePts, { color: mapPenColor, weight: mapPenWeight, opacity: 0.96, lineCap: 'round', lineJoin: 'round', pane: 'drawPane', interactive: false }).addTo(mapDrawLayer);
  }, { passive: false });

  container.addEventListener('pointermove', (ev) => {
    if (!__penDrawing || !mapPenActive) return;
    ev.preventDefault();
    const ll = mapInstance.mouseEventToLatLng(ev);
    if (!ll) return;
    const pt = [Number(ll.lat.toFixed(6)), Number(ll.lng.toFixed(6))];
    const prev = __penActivePts[__penActivePts.length - 1];
    if (prev && Math.abs(prev[0] - pt[0]) < 0.00001 && Math.abs(prev[1] - pt[1]) < 0.00001) return;
    __penActivePts.push(pt);
    if (__penLiveShadow) __penLiveShadow.setLatLngs(__penActivePts);
    if (__penLiveLine) __penLiveLine.setLatLngs(__penActivePts);
  }, { passive: false });

  const finishStroke = () => {
    if (!__penDrawing) return;
    __penDrawing = false;
    if (__penActivePts.length === 1) {
      const p = __penActivePts[0];
      __penActivePts.push([p[0] + 0.00001, p[1] + 0.00001]);
    }
    if (__penActivePts.length >= 2) {
      mapDrawItems.push({ type: 'stroke', color: mapPenColor, weight: mapPenWeight, pts: __penActivePts });
      saveMapDrawings();
      mapDrawVisible = true;
    }
    __penActivePts = [];
    __penLiveShadow = null;
    __penLiveLine = null;
    renderMapDrawings();
    renderMapPenToolbar();
  };
  container.addEventListener('pointerup', finishStroke);
  container.addEventListener('pointercancel', finishStroke);

  document.addEventListener('keydown', (ev) => {
    if (!mapPenActive) return;
    if (ev.key === 'Escape') {
      toggleMapPenMode(false);
    } else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'z') {
      ev.preventDefault();
      undoMapDrawing();
    }
  });
}
function renderMapDrawings() {
  if (!mapDrawLayer) return;
  mapDrawLayer.clearLayers();
  if (!mapDrawVisible) return;
  mapDrawItems.forEach((it, idx) => {
    if (it.type === 'stroke' && Array.isArray(it.pts) && it.pts.length >= 2) {
      L.polyline(it.pts, { color: '#0f172a', weight: (it.weight || 5) + 3, opacity: 0.45, lineCap: 'round', lineJoin: 'round', pane: 'drawPane', interactive: false }).addTo(mapDrawLayer);
      L.polyline(it.pts, { color: it.color || '#ef4444', weight: it.weight || 5, opacity: 0.96, lineCap: 'round', lineJoin: 'round', pane: 'drawPane', interactive: false }).addTo(mapDrawLayer);
    } else if (it.type === 'memo' && it.lat != null && it.lng != null) {
      const col = it.color || '#ef4444';
      const txtCol = (col === '#facc15' || col === '#ffffff') ? '#0f172a' : '#ffffff';
      const icon = L.divIcon({
        className: '',
        html: `<div style="display:inline-flex;align-items:center;gap:3px;padding:2px 7px;border-radius:8px;background:${col};color:${txtCol};border:2px solid #0f172a;font-size:11px;font-weight:900;white-space:nowrap;box-shadow:0 2px 6px rgba(0,0,0,0.45);">📌 ${esc(it.text)}</div>`,
        iconSize: [0, 0], iconAnchor: [12, 12]
      });
      L.marker([it.lat, it.lng], { icon, pane: 'drawPane' })
        .bindTooltip(`<b>📌 ${esc(it.text)}</b><br>座標: ${it.lat}, ${it.lng}<br><span style="font-size:10px;color:#64748b;">右クリックでこのメモを削除</span>`, { direction: 'top' })
        .on('contextmenu', () => {
          mapDrawItems.splice(idx, 1);
          saveMapDrawings();
          renderMapDrawings();
          renderMapPenToolbar();
          showToast('メモを削除しました');
        })
        .addTo(mapDrawLayer);
    }
  });
}
function toggleMapPenMode(forceState = null) {
  initMap();
  initMapPenLayer();
  mapPenActive = (forceState !== null) ? Boolean(forceState) : !mapPenActive;
  const container = mapInstance ? mapInstance.getContainer() : null;
  if (mapInstance) {
    if (mapPenActive) {
      mapInstance.dragging.disable();
      mapInstance.doubleClickZoom.disable();
      if (container) { container.style.cursor = 'crosshair'; container.style.touchAction = 'none'; }
      mapDrawVisible = true;
      renderMapDrawings();
      showToast('✏ ペン書込ON：地図上をドラッグでマークを描けます（終了時は「ペン: ON」を押すかEsc）');
    } else {
      __penDrawing = false;
      mapInstance.dragging.enable();
      mapInstance.doubleClickZoom.enable();
      if (container) { container.style.cursor = ''; container.style.touchAction = ''; }
    }
  }
  syncMapPenBtn();
  renderMapPenToolbar();
}
function syncMapPenBtn() {
  const b = document.getElementById('btn-map-pen');
  if (!b) return;
  const cnt = mapDrawItems.length;
  b.textContent = mapPenActive ? `✏ ペン: ON${cnt ? ` (${cnt})` : ''}` : `✏ ペン: OFF${cnt ? ` (${cnt})` : ''}`;
  b.className = mapPenActive
    ? 'text-[11px] px-2.5 py-1 rounded bg-rose-600 hover:bg-rose-500 border border-rose-300 font-extrabold text-white shadow'
    : 'text-[11px] px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 border border-slate-600 font-bold text-amber-200';
}
function setMapPenTool(t) { mapPenTool = t; renderMapPenToolbar(); }
function setMapPenColor(c) { mapPenColor = c; renderMapPenToolbar(); }
function setMapPenWeight(w) { mapPenWeight = w; renderMapPenToolbar(); }
function toggleMapDrawVisibility() {
  mapDrawVisible = !mapDrawVisible;
  renderMapDrawings();
  renderMapPenToolbar();
}
function undoMapDrawing() {
  if (!mapDrawItems.length) return;
  mapDrawItems.pop();
  saveMapDrawings();
  renderMapDrawings();
  syncMapPenBtn();
  renderMapPenToolbar();
}
function clearMapDrawings() {
  if (!mapDrawItems.length) return;
  if (!confirm(`地図上のペン書込・メモ（計${mapDrawItems.length}件）をすべて消去しますか？`)) return;
  mapDrawItems = [];
  saveMapDrawings();
  renderMapDrawings();
  syncMapPenBtn();
  renderMapPenToolbar();
  showToast('地図上の書込をすべて消去しました');
}
function copyLastMapDrawingCoord() {
  if (!mapDrawItems.length) return showToast('まだ書込がありません', true);
  const last = mapDrawItems[mapDrawItems.length - 1];
  let lat, lng;
  if (last.type === 'memo') {
    lat = last.lat; lng = last.lng;
  } else if (Array.isArray(last.pts) && last.pts.length) {
    lat = last.pts.reduce((a, p) => a + p[0], 0) / last.pts.length;
    lng = last.pts.reduce((a, p) => a + p[1], 0) / last.pts.length;
  } else return;
  const s = getSelectedSubstation();
  const label = s ? `${s.name}周辺 ` : '';
  const txt = `${label}${lat.toFixed(6)}, ${lng.toFixed(6)}`;
  copyTextSafe(txt, `直近マークの中心座標をコピーしました：${txt}`);
}
function renderMapPenToolbar() {
  syncMapPenBtn();
  const mapEl = document.getElementById('map');
  const wrap = mapEl ? mapEl.parentElement : null;
  if (!wrap) return;
  let bar = document.getElementById('map-pen-floating-bar');
  if (!bar) {
    bar = document.createElement('div');
    bar.id = 'map-pen-floating-bar';
    bar.className = 'absolute top-3 left-14 z-[500] max-w-[78%]';
    wrap.appendChild(bar);
  }
  if (!mapPenActive && !mapDrawItems.length) {
    bar.classList.add('hidden');
    bar.innerHTML = '';
    return;
  }
  bar.classList.remove('hidden');
  if (!mapPenActive) {
    bar.innerHTML = `<div class="inline-flex items-center gap-1.5 flex-wrap bg-slate-900/90 text-white px-2.5 py-1.5 rounded-xl shadow-lg border border-slate-600 text-[11px] font-bold">
      <span class="text-amber-300">✏ 書込 ${mapDrawItems.length}件</span>
      <button type="button" onclick="toggleMapPenMode(true)" class="px-2 py-0.5 rounded bg-rose-600 hover:bg-rose-500 text-white">続きを描く</button>
      <button type="button" onclick="toggleMapDrawVisibility()" class="px-2 py-0.5 rounded bg-slate-700 hover:bg-slate-600">${mapDrawVisible ? '👁 表示中' : '🙈 非表示'}</button>
      <button type="button" onclick="copyLastMapDrawingCoord()" class="px-2 py-0.5 rounded bg-sky-700 hover:bg-sky-600">📋 座標コピー</button>
      <button type="button" onclick="undoMapDrawing()" class="px-2 py-0.5 rounded bg-slate-700 hover:bg-slate-600">↩ 戻す</button>
      <button type="button" onclick="clearMapDrawings()" class="px-2 py-0.5 rounded bg-slate-700 hover:bg-rose-700">🗑 消去</button>
    </div>`;
    return;
  }
  const colors = [
    { hex: '#ef4444', name: '赤' },
    { hex: '#facc15', name: '黄' },
    { hex: '#38bdf8', name: '青' },
    { hex: '#ffffff', name: '白' }
  ];
  const colorBtns = colors.map(c => `<button type="button" onclick="setMapPenColor('${c.hex}')" title="${c.name}" class="w-5 h-5 rounded-full border-2 transition ${mapPenColor === c.hex ? 'border-white scale-110 ring-2 ring-amber-300' : 'border-slate-500 opacity-80'}" style="background:${c.hex}"></button>`).join('');
  const wBtns = [[3,'細'],[5,'中'],[8,'太']].map(([w, lbl]) => `<button type="button" onclick="setMapPenWeight(${w})" class="px-1.5 py-0.5 rounded text-[10px] font-bold ${mapPenWeight === w ? 'bg-amber-400 text-slate-950' : 'bg-slate-700 text-slate-200 hover:bg-slate-600'}">${lbl}</button>`).join('');
  bar.innerHTML = `<div class="inline-flex items-center gap-1.5 flex-wrap bg-slate-900/95 text-white px-2.5 py-1.5 rounded-xl shadow-xl border-2 border-rose-400 text-[11px] font-bold">
    <button type="button" onclick="setMapPenTool('pen')" class="px-2 py-0.5 rounded ${mapPenTool === 'pen' ? 'bg-rose-600 text-white' : 'bg-slate-700 text-slate-300 hover:bg-slate-600'}">✏ フリーハンド</button>
    <button type="button" onclick="setMapPenTool('memo')" class="px-2 py-0.5 rounded ${mapPenTool === 'memo' ? 'bg-amber-500 text-slate-950' : 'bg-slate-700 text-slate-300 hover:bg-slate-600'}">📌 メモ付箋</button>
    <span class="flex items-center gap-1 px-1 border-l border-slate-600">${colorBtns}</span>
    <span class="flex items-center gap-1 px-1 border-l border-slate-600">${wBtns}</span>
    <span class="flex items-center gap-1 pl-1 border-l border-slate-600">
      <button type="button" onclick="undoMapDrawing()" class="px-1.5 py-0.5 rounded bg-slate-700 hover:bg-slate-600" title="1つ戻す (Ctrl+Z)">↩</button>
      <button type="button" onclick="copyLastMapDrawingCoord()" class="px-1.5 py-0.5 rounded bg-sky-700 hover:bg-sky-600" title="直近マークの中心緯度経度をコピー">📋座標</button>
      <button type="button" onclick="clearMapDrawings()" class="px-1.5 py-0.5 rounded bg-slate-700 hover:bg-rose-700" title="全消去">🗑</button>
      <button type="button" onclick="toggleMapPenMode(false)" class="px-2 py-0.5 rounded bg-emerald-600 hover:bg-emerald-500 text-white">✓ 終了</button>
    </span>
  </div>`;
}

