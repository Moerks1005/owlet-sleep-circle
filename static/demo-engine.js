(() => {
  'use strict';

  const APP_VERSION = '0.2.3';
  const STORAGE_KEY = 'owlet_schlafkreis_demo_v2';

  function pad2(n) {
    return String(Math.floor(Math.abs(n))).padStart(2, '0');
  }

  function formatIsoLocal(dt) {
    return `${dt.getFullYear()}-${pad2(dt.getMonth() + 1)}-${pad2(dt.getDate())}T${pad2(dt.getHours())}:${pad2(dt.getMinutes())}:${pad2(dt.getSeconds())}`;
  }

  function formatDateIso(dt) {
    return `${dt.getFullYear()}-${pad2(dt.getMonth() + 1)}-${pad2(dt.getDate())}`;
  }

  function parseDateIso(str) {
    const [y, m, d] = str.split('-').map(Number);
    return new Date(y, m - 1, d, 0, 0, 0, 0);
  }

  function parseIsoLocal(str) {
    if (!str) return null;
    const d = new Date(str);
    return Number.isNaN(d.getTime()) ? null : d;
  }

  function defaultBirthdateIso() {
    const dt = new Date();
    dt.setMonth(dt.getMonth() - 6);
    return formatDateIso(dt);
  }

  function mulberry32(seed) {
    let a = seed >>> 0;
    return function () {
      a |= 0;
      a = (a + 0x6d2b79f5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function defaultSettings() {
    return {
      owlet_email: '',
      owlet_region: 'europe',
      poll_interval_sec: 5,
      demo_mode: true,
      demo_cleared: false,
      night_start_hour: 18,
      night_end_hour: 9,
      wake_movement_threshold: 15,
      baby_birthdate: defaultBirthdateIso(),
      wake_min_duration_min: 5,
      wake_sensitivity: 'balanced',
      has_credentials: false
    };
  }

  const demoState = {
    seedOffset: 0,
    nextId: 100,
    demoCleared: false,
    settings: defaultSettings(),
    manual_naps: [],      // [{id, start, end, note, source: 'manual'}]
    wake_overrides: [],   // [{id, start, end, target_state: 'light'|'awake', override_state, note}]
    night_boundaries: {}, // { 'YYYY-MM-DD': { start: iso|null, end: iso|null } }
    readings: []          // [{epochMs, iso, state, hr, spo2, movement, battery, charging}]
  };

  function loadPersistedState() {
    try {
      if (typeof localStorage === 'undefined') return;
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return;
      const parsed = JSON.parse(raw);
      if (!parsed || typeof parsed !== 'object') return;
      if (typeof parsed.seedOffset === 'number') demoState.seedOffset = parsed.seedOffset;
      if (typeof parsed.nextId === 'number') demoState.nextId = parsed.nextId;
      if (typeof parsed.demoCleared === 'boolean') demoState.demoCleared = parsed.demoCleared;
      if (parsed.settings && typeof parsed.settings === 'object') {
        demoState.settings = { ...defaultSettings(), ...parsed.settings, demo_mode: true, demo_cleared: demoState.demoCleared };
      }
      if (Array.isArray(parsed.manual_naps)) {
        demoState.manual_naps = parsed.manual_naps;
      }
      if (Array.isArray(parsed.wake_overrides)) {
        demoState.wake_overrides = parsed.wake_overrides;
      }
      if (parsed.night_boundaries && typeof parsed.night_boundaries === 'object') {
        demoState.night_boundaries = parsed.night_boundaries;
      }
    } catch (_) {
      // Ignore storage errors (private mode / quota)
    }
  }

  function persistState() {
    try {
      if (typeof localStorage === 'undefined') return;
      demoState.settings.demo_cleared = demoState.demoCleared;
      localStorage.setItem(STORAGE_KEY, JSON.stringify({
        seedOffset: demoState.seedOffset,
        nextId: demoState.nextId,
        demoCleared: demoState.demoCleared,
        settings: demoState.settings,
        manual_naps: demoState.manual_naps,
        wake_overrides: demoState.wake_overrides,
        night_boundaries: demoState.night_boundaries
      }));
    } catch (_) {
      // Ignore storage errors
    }
  }

  function generateDemoReadings() {
    const now = new Date();
    now.setSeconds(0, 0);
    const start = new Date(now.getTime() - 4 * 24 * 60 * 60 * 1000);
    start.setHours(0, 0, 0, 0);

    const rng = mulberry32(42071 + demoState.seedOffset * 997);
    const list = [];

    // Pre-generate per-day schedule variations for 6 calendar days
    const dayConfigs = {};
    for (let d = -5; d <= 1; d++) {
      const ref = new Date(now.getFullYear(), now.getMonth(), now.getDate() + d);
      const key = formatDateIso(ref);
      dayConfigs[key] = {
        bedMin: 19 * 60 + 15 + Math.floor(rng() * 30),         // 19:15 - 19:45
        wake1Start: 1 * 60 + 15 + Math.floor(rng() * 50),      // 01:15 - 02:05
        wake1Dur: 12 + Math.floor(rng() * 14),                 // 12 - 25 min
        wake2Start: 4 * 60 + 15 + Math.floor(rng() * 55),      // 04:15 - 05:10
        wake2Dur: 10 + Math.floor(rng() * 16),                 // 10 - 25 min
        wake3Enabled: rng() > 0.45,
        wake3Start: 22 * 60 + 20 + Math.floor(rng() * 40),     // 22:20 - 23:00
        wake3Dur: 8 + Math.floor(rng() * 10),                  // 8 - 17 min
        // Brief restless stirring (3 min) to demonstrate smart wake filtering
        stirStart: 2 * 60 + 50 + Math.floor(rng() * 40),
        stirDur: 3,
        morningWake: 6 * 60 + 55 + Math.floor(rng() * 35),     // 06:55 - 07:30
        sockOffMorning: 7 * 60 + 40 + Math.floor(rng() * 25),  // 07:40 - 08:05
        nap1Start: 9 * 60 + 45 + Math.floor(rng() * 30),       // 09:45 - 10:15
        nap1Dur: 55 + Math.floor(rng() * 25),
        nap2Start: 13 * 60 + 45 + Math.floor(rng() * 30),      // 13:45 - 14:15
        nap2Dur: 70 + Math.floor(rng() * 25)
      };
    }

    let prevHr = 122;
    let prevSpo2 = 98;
    let battery = 96;

    for (let t = start.getTime(); t <= now.getTime(); t += 60 * 1000) {
      const dt = new Date(t);
      const key = formatDateIso(dt);
      const cfg = dayConfigs[key] || dayConfigs[formatDateIso(now)];
      const minOfDay = dt.getHours() * 60 + dt.getMinutes();

      let state = 'offline';
      let isStirring = false;
      if (minOfDay >= cfg.bedMin) {
        if (cfg.wake3Enabled && minOfDay >= cfg.wake3Start && minOfDay < cfg.wake3Start + cfg.wake3Dur) {
          state = 'awake';
        } else {
          const cycle = (minOfDay - cfg.bedMin) % 75;
          state = cycle < 46 ? 'deep' : 'light';
        }
      } else if (minOfDay < cfg.morningWake) {
        if (minOfDay >= cfg.wake1Start && minOfDay < cfg.wake1Start + cfg.wake1Dur) {
          state = 'awake';
        } else if (minOfDay >= cfg.wake2Start && minOfDay < cfg.wake2Start + cfg.wake2Dur) {
          state = 'awake';
        } else if (minOfDay >= cfg.stirStart && minOfDay < cfg.stirStart + cfg.stirDur) {
          state = 'awake';
          isStirring = true;
        } else {
          const cycle = (minOfDay + 30) % 80;
          state = cycle < 48 ? 'deep' : 'light';
        }
      } else if (minOfDay < cfg.sockOffMorning) {
        state = 'awake';
      } else if (minOfDay >= cfg.nap1Start && minOfDay < cfg.nap1Start + cfg.nap1Dur) {
        const cycle = (minOfDay - cfg.nap1Start) % 50;
        state = cycle < 26 ? 'deep' : 'light';
      } else if (minOfDay >= cfg.nap2Start && minOfDay < cfg.nap2Start + cfg.nap2Dur) {
        const cycle = (minOfDay - cfg.nap2Start) % 60;
        state = cycle < 34 ? 'deep' : 'light';
      } else {
        state = 'offline';
      }

      let hr = null;
      let spo2 = null;
      let movement = null;
      let charging = false;

      if (state === 'offline') {
        charging = true;
        battery = Math.min(100, battery + 0.4);
      } else {
        battery = Math.max(18, battery - 0.06);
        const targetHr = state === 'deep' ? 117 : state === 'light' ? 128 : (isStirring ? 134 : 146);
        const jitterHr = (rng() - 0.5) * (state === 'awake' ? 10 : 5);
        prevHr = Math.round(prevHr * 0.65 + (targetHr + jitterHr) * 0.35);
        hr = Math.max(105, Math.min(168, prevHr));

        const targetSpo2 = state === 'deep' ? 98.5 : state === 'light' ? 98 : 97.5;
        prevSpo2 = prevSpo2 * 0.7 + (targetSpo2 + (rng() - 0.5) * 1.4) * 0.3;
        spo2 = Math.max(95, Math.min(100, Math.round(prevSpo2)));

        if (state === 'deep') {
          movement = Math.floor(rng() * 4);
        } else if (state === 'light') {
          movement = 4 + Math.floor(rng() * 9);
        } else if (isStirring) {
          movement = 14 + Math.floor(rng() * 7);
        } else {
          movement = 21 + Math.floor(rng() * 26);
        }
      }

      list.push({
        epochMs: t,
        iso: formatIsoLocal(dt),
        state,
        hr,
        spo2,
        movement,
        battery: Math.round(battery),
        charging
      });
    }

    demoState.readings = list;
  }

  function resolveWindowBounds(mode, dateParam) {
    const now = new Date();
    const ns = Number(demoState.settings.night_start_hour ?? 18);
    const ne = Number(demoState.settings.night_end_hour ?? 9);

    let chosenDateStr = dateParam;
    if (!chosenDateStr) {
      if (mode === 'night') {
        const ref = new Date(now);
        if (ref.getHours() < ns) {
          ref.setDate(ref.getDate() - 1);
        }
        chosenDateStr = formatDateIso(ref);
      } else {
        chosenDateStr = formatDateIso(now);
      }
    }

    const baseDate = parseDateIso(chosenDateStr);
    let winStart;
    let winEnd;
    let label;

    if (mode === 'night') {
      winStart = new Date(baseDate.getFullYear(), baseDate.getMonth(), baseDate.getDate(), ns, 0, 0, 0);
      winEnd = new Date(baseDate.getFullYear(), baseDate.getMonth(), baseDate.getDate() + 1, ne, 0, 0, 0);
      label = `${pad2(winStart.getDate())}.${pad2(winStart.getMonth() + 1)}. – ${pad2(winEnd.getDate())}.${pad2(winEnd.getMonth() + 1)}.`;
    } else {
      winStart = new Date(baseDate.getFullYear(), baseDate.getMonth(), baseDate.getDate(), 0, 0, 0, 0);
      winEnd = new Date(baseDate.getFullYear(), baseDate.getMonth(), baseDate.getDate() + 1, 0, 0, 0, 0);
      label = `${pad2(winStart.getDate())}.${pad2(winStart.getMonth() + 1)}.${winStart.getFullYear()}`;
    }

    const windowHours = (winEnd.getTime() - winStart.getTime()) / (3600 * 1000);
    return { chosenDateStr, winStart, winEnd, windowHours, label, ns, ne };
  }

  function getSmartWakeParams() {
    const sensitivity = String(demoState.settings.wake_sensitivity || 'balanced').toLowerCase();
    const baseMinDur = Math.max(1, Number(demoState.settings.wake_min_duration_min ?? 5));
    if (sensitivity === 'sensitive') {
      return {
        minDur: Math.max(2, baseMinDur - 2),
        minMove: 10
      };
    }
    if (sensitivity === 'strict') {
      return {
        minDur: Math.max(baseMinDur + 3, 8),
        minMove: 24
      };
    }
    return {
      minDur: baseMinDur,
      minMove: 15
    };
  }

  function findMatchingOverride(segStartMs, segEndMs) {
    for (const ov of demoState.wake_overrides) {
      const ovStart = parseIsoLocal(ov.start);
      const ovEnd = parseIsoLocal(ov.end);
      if (!ovStart || !ovEnd) continue;
      if (ovStart.getTime() < segEndMs && ovEnd.getTime() > segStartMs) {
        return ov;
      }
    }
    return null;
  }

  function mergeAdjacentSegments(rawSegs) {
    if (!rawSegs.length) return [];
    const merged = [];
    for (const seg of rawSegs) {
      const prev = merged[merged.length - 1];
      const canMerge = prev &&
        prev.state === seg.state &&
        prev.source === seg.source &&
        Boolean(prev.sock_worn !== false) === Boolean(seg.sock_worn !== false) &&
        prev.source !== 'manual' &&
        Math.abs(prev.end_offset_min - seg.start_offset_min) <= 1.5;

      if (canMerge) {
        const w1 = Math.max(1, prev.duration_min);
        const w2 = Math.max(1, seg.duration_min);
        prev.end = seg.end;
        prev.end_offset_min = seg.end_offset_min;
        prev.duration_min = Math.max(1, Math.round(prev.end_offset_min - prev.start_offset_min));
        if (prev.avg_hr != null && seg.avg_hr != null) {
          prev.avg_hr = Math.round(((prev.avg_hr * w1 + seg.avg_hr * w2) / (w1 + w2)) * 10) / 10;
        } else if (seg.avg_hr != null) {
          prev.avg_hr = seg.avg_hr;
        }
        if (prev.min_hr != null && seg.min_hr != null) prev.min_hr = Math.min(prev.min_hr, seg.min_hr);
        if (prev.max_hr != null && seg.max_hr != null) prev.max_hr = Math.max(prev.max_hr, seg.max_hr);
        if (prev.min_spo2 != null && seg.min_spo2 != null) prev.min_spo2 = Math.min(prev.min_spo2, seg.min_spo2);
        else if (seg.min_spo2 != null) prev.min_spo2 = seg.min_spo2;
        if (prev.max_movement != null && seg.max_movement != null) prev.max_movement = Math.max(prev.max_movement, seg.max_movement);
      } else {
        merged.push({ ...seg });
      }
    }
    return merged;
  }

  function overlayManualNaps(segments, startMs, endMs, nowMs) {
    let result = segments.map((s) => ({ ...s }));

    for (const nap of demoState.manual_naps) {
      const nsDt = parseIsoLocal(nap.start);
      if (!nsDt) continue;
      const isActive = !nap.end;
      const neDt = isActive ? new Date(Math.max(nsDt.getTime() + 60000, nowMs)) : parseIsoLocal(nap.end);
      if (!neDt || neDt.getTime() <= nsDt.getTime()) continue;

      const clippedStart = Math.max(startMs, nsDt.getTime());
      const clippedEnd = Math.min(endMs, neDt.getTime());
      if (clippedEnd <= clippedStart) continue;

      const napStartOff = Math.round(((clippedStart - startMs) / 60000) * 10) / 10;
      const napEndOff = Math.round(((clippedEnd - startMs) / 60000) * 10) / 10;
      const napDur = Math.max(1, Math.round(napEndOff - napStartOff));

      const nextList = [];
      for (const seg of result) {
        if (seg.end_offset_min <= napStartOff || seg.start_offset_min >= napEndOff) {
          nextList.push(seg);
          continue;
        }
        // Keep left slice if any
        if (seg.start_offset_min < napStartOff) {
          const leftDur = Math.max(1, Math.round(napStartOff - seg.start_offset_min));
          nextList.push({
            ...seg,
            end: formatIsoLocal(new Date(startMs + napStartOff * 60000)),
            end_offset_min: napStartOff,
            duration_min: leftDur
          });
        }
        // Keep right slice if any
        if (seg.end_offset_min > napEndOff) {
          const rightDur = Math.max(1, Math.round(seg.end_offset_min - napEndOff));
          nextList.push({
            ...seg,
            start: formatIsoLocal(new Date(startMs + napEndOff * 60000)),
            start_offset_min: napEndOff,
            duration_min: rightDur
          });
        }
      }

      nextList.push({
        id: `nap-${nap.id}`,
        nap_id: nap.id,
        start: formatIsoLocal(new Date(clippedStart)),
        end: formatIsoLocal(new Date(clippedEnd)),
        start_offset_min: napStartOff,
        end_offset_min: napEndOff,
        duration_min: napDur,
        state: 'light',
        source: 'manual',
        note: nap.note || '',
        is_active: isActive,
        avg_hr: null,
        min_hr: null,
        max_hr: null,
        avg_spo2: null,
        min_spo2: null,
        avg_movement: null,
        max_movement: null
      });

      result = nextList.sort((a, b) => a.start_offset_min - b.start_offset_min);
    }

    return result;
  }

  function analyzeWindow(mode, dateParam) {
    const { chosenDateStr, winStart, winEnd, windowHours, label, ns, ne } = resolveWindowBounds(mode, dateParam);
    const startMs = winStart.getTime();
    const endMs = winEnd.getTime();
    const nowMs = Date.now();
    const nowOffsetMin = nowMs >= startMs && nowMs <= endMs ? (nowMs - startMs) / 60000 : null;

    const slice = demoState.readings.filter((r) => r.epochMs >= startMs && r.epochMs <= endMs);

    const rawSegments = [];
    let segId = 1;
    let cur = null;

    function finalizeSegment(s) {
      const dur = Math.max(1, Math.round(s.endOffset - s.startOffset));
      const hrs = s.hrs;
      const spo2s = s.spo2s;
      const moves = s.moves;
      rawSegments.push({
        id: segId++,
        start: s.startIso,
        end: s.endIso,
        start_offset_min: Math.round(s.startOffset * 10) / 10,
        end_offset_min: Math.round(s.endOffset * 10) / 10,
        duration_min: dur,
        state: s.state,
        source: 'sock',
        avg_hr: hrs.length ? Math.round((hrs.reduce((a, b) => a + b, 0) / hrs.length) * 10) / 10 : null,
        min_hr: hrs.length ? Math.min(...hrs) : null,
        max_hr: hrs.length ? Math.max(...hrs) : null,
        avg_spo2: spo2s.length ? Math.round((spo2s.reduce((a, b) => a + b, 0) / spo2s.length) * 10) / 10 : null,
        min_spo2: spo2s.length ? Math.min(...spo2s) : null,
        avg_movement: moves.length ? Math.round((moves.reduce((a, b) => a + b, 0) / moves.length) * 10) / 10 : null,
        max_movement: moves.length ? Math.max(...moves) : null
      });
    }

    for (const r of slice) {
      const offsetMin = (r.epochMs - startMs) / 60000;
      if (!cur || cur.state !== r.state) {
        if (cur) {
          cur.endOffset = offsetMin;
          cur.endIso = r.iso;
          finalizeSegment(cur);
        }
        cur = {
          state: r.state,
          startOffset: offsetMin,
          endOffset: offsetMin + 1,
          startIso: r.iso,
          endIso: r.iso,
          hrs: r.hr != null ? [r.hr] : [],
          spo2s: r.spo2 != null ? [r.spo2] : [],
          moves: r.movement != null ? [r.movement] : []
        };
      } else {
        cur.endOffset = offsetMin + 1;
        cur.endIso = r.iso;
        if (r.hr != null) cur.hrs.push(r.hr);
        if (r.spo2 != null) cur.spo2s.push(r.spo2);
        if (r.movement != null) cur.moves.push(r.movement);
      }
    }
    if (cur) {
      finalizeSegment(cur);
    }

    // 1. Smart wake duration & sensitivity filter on raw awake segments
    const { minDur, minMove } = getSmartWakeParams();
    for (const seg of rawSegments) {
      if (seg.state !== 'awake') continue;
      const tooShort = seg.duration_min < minDur;
      const lowMovement = seg.max_movement != null && seg.max_movement < minMove;
      if (tooShort || lowMovement) {
        seg.state = 'light';
      }
    }

    // 1b. Convert offline (sock not worn) segments to awake with sock_worn=false
    const NO_SOCK_NOTE = 'Socke nicht angelegt – keine weiteren Daten verfügbar';
    for (const seg of rawSegments) {
      if (seg.state === 'offline') {
        seg.state = 'awake';
        seg.sock_worn = false;
        seg.note = NO_SOCK_NOTE;
      } else {
        seg.sock_worn = true;
        seg.note = seg.note || '';
      }
    }

    // Merge after smart wake filter before applying user overrides
    let segments = mergeAdjacentSegments(rawSegments);

    // 2. Apply user phase overrides (wake->sleep and sleep->wake) with partial splitting
    const scopedOverrides = demoState.wake_overrides
      .map((ov) => ({
        ov,
        sDt: parseIsoLocal(ov.start),
        eDt: parseIsoLocal(ov.end)
      }))
      .filter(({ sDt, eDt }) => sDt && eDt && eDt.getTime() > sDt.getTime() && eDt.getTime() >= startMs && sDt.getTime() <= endMs)
      .sort((a, b) => (a.ov.id || 0) - (b.ov.id || 0));

    const ignoredWakes = scopedOverrides.map(({ ov, sDt, eDt }) => {
      const target = String(ov.target_state || ov.override_state || 'light').toLowerCase();
      return {
        id: ov.id,
        override_id: ov.id,
        start: ov.start,
        end: ov.end,
        duration_min: Math.max(1, Math.round((eDt.getTime() - sDt.getTime()) / 60000)),
        target_state: target,
        override_state: target,
        reason: ov.reason || (target === 'awake' ? 'missed_wake' : 'false_wake'),
        note: ov.note || ''
      };
    });

    for (const { ov, sDt, eDt } of scopedOverrides) {
      const target = String(ov.target_state || ov.override_state || 'light').toLowerCase();
      if (target !== 'light' && target !== 'awake') continue;

      const ovStartOff = Math.round(((Math.max(startMs, sDt.getTime()) - startMs) / 60000) * 10) / 10;
      const ovEndOff = Math.round(((Math.min(endMs, eDt.getTime()) - startMs) / 60000) * 10) / 10;
      if (ovEndOff <= ovStartOff) continue;

      const nextList = [];
      for (const seg of segments) {
        if (seg.end_offset_min <= ovStartOff || seg.start_offset_min >= ovEndOff) {
          nextList.push(seg);
          continue;
        }
        const canConvert =
          (target === 'light' && seg.state === 'awake') ||
          (target === 'awake' && (seg.state === 'deep' || seg.state === 'light'));
        if (!canConvert) {
          nextList.push(seg);
          continue;
        }

        const clipStart = Math.max(seg.start_offset_min, ovStartOff);
        const clipEnd = Math.min(seg.end_offset_min, ovEndOff);
        if (clipEnd <= clipStart) {
          nextList.push(seg);
          continue;
        }

        if (seg.start_offset_min < clipStart) {
          nextList.push({
            ...seg,
            end: formatIsoLocal(new Date(startMs + clipStart * 60000)),
            end_offset_min: clipStart,
            duration_min: Math.max(1, Math.round(clipStart - seg.start_offset_min))
          });
        }

        nextList.push({
          ...seg,
          state: target,
          note: target === 'light' ? '' : seg.note,
          start: formatIsoLocal(new Date(startMs + clipStart * 60000)),
          end: formatIsoLocal(new Date(startMs + clipEnd * 60000)),
          start_offset_min: clipStart,
          end_offset_min: clipEnd,
          duration_min: Math.max(1, Math.round(clipEnd - clipStart))
        });

        if (seg.end_offset_min > clipEnd) {
          nextList.push({
            ...seg,
            start: formatIsoLocal(new Date(startMs + clipEnd * 60000)),
            start_offset_min: clipEnd,
            duration_min: Math.max(1, Math.round(seg.end_offset_min - clipEnd))
          });
        }
      }
      segments = mergeAdjacentSegments(nextList);
    }

    // Overlay manual naps (including active live nap)
    segments = overlayManualNaps(segments, startMs, endMs, nowMs);

    // Resolve dynamic night sleep boundaries (first sleep >= 18:00, morning wake where no sleep resumes before 08:00)
    const sleepEpisodes = [];
    for (const seg of segments) {
      if (seg.state !== 'deep' && seg.state !== 'light') continue;
      const sDt = parseIsoLocal(seg.start);
      const eDt = parseIsoLocal(seg.end);
      if (!sDt || !eDt || eDt.getTime() <= sDt.getTime()) continue;
      const sMs = sDt.getTime();
      const eMs = eDt.getTime();
      if (sleepEpisodes.length && (sMs - sleepEpisodes[sleepEpisodes.length - 1].endMs) <= 60000) {
        sleepEpisodes[sleepEpisodes.length - 1].endMs = Math.max(sleepEpisodes[sleepEpisodes.length - 1].endMs, eMs);
      } else {
        sleepEpisodes.push({ startMs: sMs, endMs: eMs });
      }
    }

    function detectNightBounds(nightDateStr) {
      const nd = parseDateIso(nightDateStr);
      const ev1800 = new Date(nd.getFullYear(), nd.getMonth(), nd.getDate(), 18, 0, 0).getTime();
      const m0400 = new Date(nd.getFullYear(), nd.getMonth(), nd.getDate() + 1, 4, 0, 0).getTime();
      const m0600 = new Date(nd.getFullYear(), nd.getMonth(), nd.getDate() + 1, 6, 0, 0).getTime();
      const m0800 = new Date(nd.getFullYear(), nd.getMonth(), nd.getDate() + 1, 8, 0, 0).getTime();

      const evCands = sleepEpisodes.filter((ep) => ep.startMs >= ev1800 && ep.startMs < m0600);
      const autoStartMs = evCands.length ? evCands[0].startMs : null;

      const custom = demoState.night_boundaries[nightDateStr] || {};
      const customStartDt = custom.start ? parseIsoLocal(custom.start) : null;
      const startIsManual = Boolean(customStartDt);
      const startBMs = startIsManual ? customStartDt.getTime() : autoStartMs;

      const floorMs = startBMs != null ? startBMs : (m0400 - 12 * 3600000);
      const mCands = sleepEpisodes.filter((ep) => ep.startMs >= floorMs - 60000 && ep.startMs < m0800 && ep.endMs >= m0400);
      let autoEndMs = null;
      if (mCands.length) {
        const last = mCands[mCands.length - 1];
        const hasAwakeAfter = segments.some((s) => s.state === 'awake' && parseIsoLocal(s.start) && parseIsoLocal(s.start).getTime() >= last.endMs - 60000);
        if (hasAwakeAfter || Math.abs(nowMs - last.endMs) > 300000) {
          autoEndMs = last.endMs;
        }
      }
      const customEndDt = custom.end ? parseIsoLocal(custom.end) : null;
      const endIsManual = Boolean(customEndDt);
      const endBMs = endIsManual ? customEndDt.getTime() : autoEndMs;

      return {
        night_date: nightDateStr,
        startMs: startBMs,
        endMs: endBMs,
        start: startBMs != null ? formatIsoLocal(new Date(startBMs)) : null,
        end: endBMs != null ? formatIsoLocal(new Date(endBMs)) : null,
        start_is_manual: startIsManual,
        end_is_manual: endIsManual
      };
    }

    const nightIntervals = [];
    let nightBoundaryInfo;
    if (mode === 'night') {
      const nb = detectNightBounds(chosenDateStr);
      if (nb.startMs != null) {
        const nEnd = nb.endMs != null ? nb.endMs : endMs;
        if (nEnd > nb.startMs) nightIntervals.push([nb.startMs, nEnd]);
      }
      const startCandidates = sleepEpisodes.map((ep) => {
        const dt = new Date(ep.startMs);
        return { iso: formatIsoLocal(dt), label: `${pad2(dt.getHours())}:${pad2(dt.getMinutes())}`, duration_min: Math.round((ep.endMs - ep.startMs) / 60000) };
      });
      const endCandidates = segments
        .filter((s) => s.state === 'awake' && s.duration_min >= 1 && (nb.startMs == null || (parseIsoLocal(s.start) && parseIsoLocal(s.start).getTime() > nb.startMs)))
        .map((s) => {
          const dt = parseIsoLocal(s.start);
          return { iso: s.start, label: `${pad2(dt.getHours())}:${pad2(dt.getMinutes())}`, duration_min: s.duration_min };
        });
      nightBoundaryInfo = {
        night_date: chosenDateStr,
        start: nb.start,
        end: nb.end,
        start_is_manual: nb.start_is_manual,
        end_is_manual: nb.end_is_manual,
        start_candidates: startCandidates,
        end_candidates: endCandidates
      };
    } else {
      const refDt = parseDateIso(chosenDateStr);
      const prevStr = formatDateIso(new Date(refDt.getFullYear(), refDt.getMonth(), refDt.getDate() - 1));
      const prevNb = detectNightBounds(prevStr);
      const tonightNb = detectNightBounds(chosenDateStr);
      if (prevNb.endMs != null && prevNb.endMs > startMs) {
        nightIntervals.push([startMs, Math.min(endMs, prevNb.endMs)]);
      }
      if (tonightNb.startMs != null && tonightNb.startMs < endMs) {
        nightIntervals.push([Math.max(startMs, tonightNb.startMs), endMs]);
      }
      const d1600 = new Date(refDt.getFullYear(), refDt.getMonth(), refDt.getDate(), 16, 0, 0).getTime();
      const d0400 = new Date(refDt.getFullYear(), refDt.getMonth(), refDt.getDate(), 4, 0, 0).getTime();
      const d1200 = new Date(refDt.getFullYear(), refDt.getMonth(), refDt.getDate(), 12, 0, 0).getTime();
      nightBoundaryInfo = {
        night_date: chosenDateStr,
        morning_night_date: prevStr,
        evening_night_date: chosenDateStr,
        start: tonightNb.start,
        end: prevNb.end,
        start_is_manual: tonightNb.start_is_manual,
        end_is_manual: prevNb.end_is_manual,
        start_candidates: sleepEpisodes.filter((ep) => ep.startMs >= d1600).map((ep) => {
          const dt = new Date(ep.startMs);
          return { iso: formatIsoLocal(dt), label: `${pad2(dt.getHours())}:${pad2(dt.getMinutes())}`, duration_min: Math.round((ep.endMs - ep.startMs) / 60000) };
        }),
        end_candidates: segments.filter((s) => {
          if (s.state !== 'awake' || s.duration_min < 1) return false;
          const dt = parseIsoLocal(s.start);
          return dt && dt.getTime() >= d0400 && dt.getTime() <= d1200;
        }).map((s) => {
          const dt = parseIsoLocal(s.start);
          return { iso: s.start, label: `${pad2(dt.getHours())}:${pad2(dt.getMinutes())}`, duration_min: s.duration_min };
        })
      };
    }

    const splitPoints = new Set();
    for (const [nsMs, neMs] of nightIntervals) {
      splitPoints.add(nsMs);
      splitPoints.add(neMs);
    }

    const splitSegments = [];
    for (const seg of segments) {
      if (seg.state !== 'awake') {
        seg.wake_period = null;
        splitSegments.push(seg);
        continue;
      }
      const sDt = parseIsoLocal(seg.start);
      const eDt = parseIsoLocal(seg.end);
      if (!sDt || !eDt || eDt.getTime() <= sDt.getTime()) {
        splitSegments.push(seg);
        continue;
      }
      const boundaries = [...splitPoints].filter((bMs) => bMs > sDt.getTime() && bMs < eDt.getTime()).sort((a, b) => a - b);
      const pts = [sDt.getTime(), ...boundaries, eDt.getTime()];
      for (let i = 0; i < pts.length - 1; i++) {
        const pStart = pts[i];
        const pEnd = pts[i + 1];
        if (pEnd <= pStart) continue;
        const pStartDt = new Date(pStart);
        const midMs = (pStart + pEnd) / 2;
        const isNight = nightIntervals.some(([nsMs, neMs]) => midMs >= nsMs && midMs < neMs);
        const period = isNight ? 'night' : 'day';
        const sOff = Math.round(((pStart - startMs) / 60000) * 10) / 10;
        const eOff = Math.round(((pEnd - startMs) / 60000) * 10) / 10;
        splitSegments.push({
          ...seg,
          start: formatIsoLocal(pStartDt),
          end: formatIsoLocal(new Date(pEnd)),
          start_offset_min: sOff,
          end_offset_min: eOff,
          duration_min: Math.max(1, Math.round(eOff - sOff)),
          wake_period: period,
          sock_worn: seg.sock_worn !== false,
          note: seg.sock_worn === false ? (seg.note || NO_SOCK_NOTE) : (seg.note || '')
        });
      }
    }
    segments = splitSegments;

    // Re-assign clean IDs (preserving nap-IDs for manual naps)
    let autoId = 1;
    for (const s of segments) {
      if (s.source !== 'manual') {
        s.id = autoId++;
      }
    }

    const wakeEvents = segments
      .filter((s) => s.state === 'awake' && s.duration_min >= 1)
      .map((s) => ({
        id: s.id,
        start: s.start,
        end: s.end,
        duration_min: s.duration_min,
        sock_worn: s.sock_worn !== false,
        wake_period: s.wake_period || 'night',
        note: s.note || '',
        avg_hr: s.avg_hr,
        min_spo2: s.min_spo2,
        max_movement: s.max_movement,
        start_offset_min: s.start_offset_min,
        end_offset_min: s.end_offset_min
      }));

    // Downsample timeseries to 2-min buckets for snappy mobile rendering
    const timeseries = [];
    for (let i = 0; i < slice.length; i += 2) {
      const r = slice[i];
      timeseries.push({
        t: r.iso,
        offset_min: Math.round(((r.epochMs - startMs) / 60000) * 10) / 10,
        hr: r.hr,
        spo2: r.spo2,
        movement: r.movement,
        state: r.state
      });
    }

    let deepMin = 0;
    let lightMin = 0;
    let awakeMin = 0;
    let awakeSockMin = 0;
    let awakeNoSockMin = 0;
    let nightAwakeMin = 0;
    let dayAwakeMin = 0;
    let offlineMin = 0;
    let longestStretch = 0;
    let curStretch = 0;

    for (const s of segments) {
      if (s.state === 'deep') {
        deepMin += s.duration_min;
        curStretch += s.duration_min;
      } else if (s.state === 'light') {
        lightMin += s.duration_min;
        curStretch += s.duration_min;
      } else {
        if (s.state === 'awake') {
          awakeMin += s.duration_min;
          if (s.sock_worn === false) awakeNoSockMin += s.duration_min;
          else awakeSockMin += s.duration_min;
          if (s.wake_period === 'day') dayAwakeMin += s.duration_min;
          else nightAwakeMin += s.duration_min;
        } else {
          offlineMin += s.duration_min;
        }
        longestStretch = Math.max(longestStretch, curStretch);
        curStretch = 0;
      }
    }
    longestStretch = Math.max(longestStretch, curStretch);

    const nightWakeCount = wakeEvents.filter((w) => w.wake_period === 'night').length;
    const dayWakeCount = wakeEvents.filter((w) => w.wake_period === 'day').length;

    const validHrs = slice.filter((r) => r.hr != null).map((r) => r.hr);
    const validSpo2 = slice.filter((r) => r.spo2 != null).map((r) => r.spo2);

    return {
      mode,
      date: chosenDateStr,
      label,
      window_start: formatIsoLocal(winStart),
      window_end: formatIsoLocal(winEnd),
      window_hours: windowHours,
      night_start_hour: ns,
      night_end_hour: ne,
      now_offset_min: nowOffsetMin != null ? Math.round(nowOffsetMin * 10) / 10 : null,
      night_boundary: nightBoundaryInfo,
      segments,
      wake_events: wakeEvents,
      ignored_wakes: ignoredWakes,
      timeseries,
      summary: {
        total_sleep_min: deepMin + lightMin,
        deep_sleep_min: deepMin,
        light_sleep_min: lightMin,
        awake_min: awakeMin,
        awake_sock_min: awakeSockMin,
        awake_no_sock_min: awakeNoSockMin,
        night_awake_min: nightAwakeMin,
        day_awake_min: dayAwakeMin,
        offline_min: offlineMin,
        wake_count: wakeEvents.length,
        night_wake_count: nightWakeCount,
        day_wake_count: dayWakeCount,
        longest_stretch_min: longestStretch,
        avg_hr: validHrs.length ? Math.round((validHrs.reduce((a, b) => a + b, 0) / validHrs.length) * 10) / 10 : null,
        avg_spo2: validSpo2.length ? Math.round((validSpo2.reduce((a, b) => a + b, 0) / validSpo2.length) * 10) / 10 : null,
        min_spo2: validSpo2.length ? Math.min(...validSpo2) : null
      }
    };
  }

  // =========================================================================
  // Hybrid Nap & Bedtime Prediction Engine
  // =========================================================================

  function computeBabyAgeMonths(birthdateStr, refDateStr) {
    const birth = parseDateIso(birthdateStr || defaultBirthdateIso());
    const ref = parseDateIso(refDateStr || formatDateIso(new Date()));
    const diffDays = Math.max(0, (ref.getTime() - birth.getTime()) / (86400 * 1000));
    return Math.round((diffDays / 30.4375) * 10) / 10;
  }

  function getAgeBasedSchedule(ageMonths) {
    if (ageMonths < 2.5) {
      return { napCount: 4, wakeWindows: [65, 75, 80, 85, 90], napDurations: [55, 60, 50, 40] };
    }
    if (ageMonths < 4.5) {
      return { napCount: 3, wakeWindows: [95, 110, 120, 130], napDurations: [60, 70, 45] };
    }
    if (ageMonths < 7.0) {
      return { napCount: 3, wakeWindows: [120, 140, 150, 165], napDurations: [60, 70, 40] };
    }
    if (ageMonths < 10.0) {
      return { napCount: 2, wakeWindows: [165, 190, 215], napDurations: [65, 75] };
    }
    if (ageMonths < 14.5) {
      return { napCount: 2, wakeWindows: [185, 210, 240], napDurations: [70, 75] };
    }
    return { napCount: 1, wakeWindows: [300, 330], napDurations: [105] };
  }

  function extractDaySleepFacts(dateStr) {
    const win = analyzeWindow('day24', dateStr);
    const segs = win.segments || [];

    // 1. Morning wake: end of overnight sleep (deep/light) ending between 04:30 and 10:00
    let morningWakeMin = null;
    for (const s of segs) {
      if ((s.state === 'deep' || s.state === 'light') && s.start_offset_min < 360 && s.end_offset_min >= 270 && s.end_offset_min <= 600) {
        morningWakeMin = s.end_offset_min;
      }
    }

    // 2. Daytime naps: contiguous sleep blocks (merging deep+light) between morningWake+30 and 17:45
    const napStartFloor = morningWakeMin != null ? morningWakeMin + 30 : 480;
    const rawNaps = [];
    let curNap = null;
    for (const s of segs) {
      const isSleep = s.state === 'deep' || s.state === 'light';
      if (isSleep && s.start_offset_min >= napStartFloor && s.start_offset_min < 1065) {
        if (curNap && s.source !== 'manual' && curNap.source !== 'manual' && (s.start_offset_min - curNap.end_offset_min) <= 5) {
          curNap.end = s.end;
          curNap.end_offset_min = s.end_offset_min;
          curNap.duration_min = Math.round(curNap.end_offset_min - curNap.start_offset_min);
        } else {
          if (curNap) rawNaps.push(curNap);
          curNap = {
            id: s.id,
            nap_id: s.nap_id ?? null,
            start: s.start,
            end: s.is_active ? null : s.end,
            start_offset_min: s.start_offset_min,
            end_offset_min: s.end_offset_min,
            duration_min: s.duration_min,
            source: s.source || 'sock',
            note: s.note || '',
            is_active: Boolean(s.is_active)
          };
        }
      } else {
        if (curNap) {
          rawNaps.push(curNap);
          curNap = null;
        }
      }
    }
    if (curNap) rawNaps.push(curNap);

    // Filter out tiny < 15 min blips unless manual or active
    const naps = rawNaps.filter((n) => n.source === 'manual' || n.is_active || n.duration_min >= 15);
    return { morningWakeMin, naps };
  }

  function buildPredictions(dateParam) {
    const now = new Date();
    const todayStr = formatDateIso(now);
    const targetDateStr = dateParam || todayStr;
    const targetMidnight = parseDateIso(targetDateStr);
    const isToday = targetDateStr === todayStr;
    const nowMinOfDay = now.getHours() * 60 + now.getMinutes();

    const ageMonths = computeBabyAgeMonths(demoState.settings.baby_birthdate, targetDateStr);
    const ageCfg = getAgeBasedSchedule(ageMonths);

    // Learn wake windows and nap durations from up to 4 prior days
    const learnedWW = [];
    const learnedDurs = [];
    let learnedDays = 0;

    for (let d = 1; d <= 4; d++) {
      const prevDt = new Date(targetMidnight.getFullYear(), targetMidnight.getMonth(), targetMidnight.getDate() - d);
      const prevKey = formatDateIso(prevDt);
      const facts = extractDaySleepFacts(prevKey);
      if (facts.morningWakeMin != null && facts.naps.length > 0) {
        learnedDays += 1;
        let prevEnd = facts.morningWakeMin;
        facts.naps.forEach((n, idx) => {
          const ww = n.start_offset_min - prevEnd;
          if (ww >= 45 && ww <= 360) {
            if (!learnedWW[idx]) learnedWW[idx] = [];
            learnedWW[idx].push(ww);
          }
          if (n.duration_min >= 20 && n.duration_min <= 180) {
            if (!learnedDurs[idx]) learnedDurs[idx] = [];
            learnedDurs[idx].push(n.duration_min);
          }
          prevEnd = n.end_offset_min;
        });
      }
    }

    const blend = (ageVal, samples) => {
      if (!samples || samples.length === 0) return ageVal;
      const avg = samples.reduce((a, b) => a + b, 0) / samples.length;
      const weight = Math.min(0.65, samples.length * 0.2);
      return Math.round(ageVal * (1 - weight) + avg * weight);
    };

    const wakeWindows = ageCfg.wakeWindows.map((w, i) => blend(w, learnedWW[i]));
    const napDurations = ageCfg.napDurations.map((d, i) => blend(d, learnedDurs[i]));

    // Extract target day's actual morning wake, completed naps, and active nap
    const todayFacts = extractDaySleepFacts(targetDateStr);
    const morningWakeMin = todayFacts.morningWakeMin != null ? todayFacts.morningWakeMin : 7 * 60 + 10;
    const morningWakeIso = formatIsoLocal(new Date(targetMidnight.getTime() + morningWakeMin * 60000));

    let activeNap = null;
    const completedNaps = [];

    for (const n of todayFacts.naps) {
      if (n.is_active) {
        activeNap = n;
      } else {
        completedNaps.push(n);
      }
    }

    // Also check if any manual active nap exists for target date
    if (!activeNap) {
      for (const mn of demoState.manual_naps) {
        if (!mn.end) {
          const st = parseIsoLocal(mn.start);
          if (st && formatDateIso(st) === targetDateStr) {
            const stOff = Math.round(((st.getTime() - targetMidnight.getTime()) / 60000) * 10) / 10;
            const dur = Math.max(1, Math.round((now.getTime() - st.getTime()) / 60000));
            activeNap = {
              id: `nap-${mn.id}`,
              nap_id: mn.id,
              start: mn.start,
              end: null,
              start_offset_min: stOff,
              end_offset_min: null,
              duration_min: dur,
              source: 'manual',
              note: mn.note || '',
              is_active: true
            };
          }
        }
      }
    }

    // Determine anchor time for next predicted nap
    const doneCount = completedNaps.length + (activeNap ? 1 : 0);
    let cursorMin = morningWakeMin;
    if (activeNap) {
      const expectedDur = napDurations[Math.min(completedNaps.length, napDurations.length - 1)] || 60;
      const elapsed = activeNap.duration_min || 1;
      cursorMin = activeNap.start_offset_min + Math.max(expectedDur, elapsed + 10);
    } else if (completedNaps.length > 0) {
      cursorMin = completedNaps[completedNaps.length - 1].end_offset_min;
    }

    const predictedNaps = [];
    const targetNapCount = Math.max(ageCfg.napCount, doneCount);
    const latestNapStartMin = 16 * 60 + 45; // 16:45 cutoff
    const latestNapEndMin = 17 * 60 + 45;   // 17:45 cutoff

    for (let idx = doneCount; idx < targetNapCount; idx++) {
      const ww = wakeWindows[Math.min(idx, wakeWindows.length - 1)] || 150;
      const dur = napDurations[Math.min(idx, napDurations.length - 1)] || 55;

      let predStart = Math.round(cursorMin + ww);
      if (isToday && predStart < nowMinOfDay - 5) {
        predStart = Math.round(nowMinOfDay + 10);
      }
      const predEnd = Math.min(latestNapEndMin, predStart + dur);
      if (predStart > latestNapStartMin || predEnd - predStart < 20) {
        break;
      }

      predictedNaps.push({
        nap_number: idx + 1,
        start: formatIsoLocal(new Date(targetMidnight.getTime() + predStart * 60000)),
        end: formatIsoLocal(new Date(targetMidnight.getTime() + predEnd * 60000)),
        start_offset_min: predStart,
        end_offset_min: predEnd,
        duration_min: predEnd - predStart,
        confidence: learnedDays >= 2 ? 'high' : 'medium'
      });

      cursorMin = predEnd;
    }

    // Compute predicted bedtime
    const lastWW = wakeWindows[wakeWindows.length - 1] || 180;
    let bedtimeMin = Math.round(cursorMin + lastWW);
    bedtimeMin = Math.max(18 * 60 + 30, Math.min(21 * 60 + 15, bedtimeMin));
    const bedtimeIso = formatIsoLocal(new Date(targetMidnight.getTime() + bedtimeMin * 60000));

    return {
      date: targetDateStr,
      baby_age_months: ageMonths,
      morning_wake: morningWakeIso,
      morning_wake_offset_min: Math.round(morningWakeMin),
      source: learnedDays >= 2 ? 'hybrid' : 'age_based',
      learned_days: learnedDays,
      active_nap: activeNap,
      completed_naps: completedNaps,
      predicted_naps: predictedNaps,
      predicted_bedtime: {
        time: bedtimeIso,
        start: bedtimeIso,
        offset_min: bedtimeMin,
        start_offset_min: bedtimeMin,
        earliest: formatIsoLocal(new Date(targetMidnight.getTime() + Math.max(18 * 60, bedtimeMin - 15) * 60000)),
        latest: formatIsoLocal(new Date(targetMidnight.getTime() + Math.min(22 * 60, bedtimeMin + 15) * 60000))
      }
    };
  }

  function getLivePayload() {
    const latest = demoState.readings[demoState.readings.length - 1];
    const now = new Date();

    // If an active manual nap is running, reflect sleeping state gently
    const activeManual = demoState.manual_naps.find((n) => !n.end);

    if (!latest) {
      return {
        timestamp: formatIsoLocal(now),
        state: activeManual ? 'light' : 'offline',
        state_since: activeManual ? activeManual.start : formatIsoLocal(now),
        state_duration_sec: activeManual ? Math.max(0, Math.round((now.getTime() - parseIsoLocal(activeManual.start).getTime()) / 1000)) : 0,
        heart_rate: null,
        oxygen: null,
        movement: null,
        battery: 90,
        charging: true,
        signal_strength: 0,
        skin_temp: null,
        base_station_on: true,
        sock_disconnected: false,
        alerts: [],
        demo_mode: true,
        connected: true,
        last_error: null
      };
    }

    let sinceIso = latest.iso;
    for (let i = demoState.readings.length - 1; i >= 0; i--) {
      if (demoState.readings[i].state === latest.state) {
        sinceIso = demoState.readings[i].iso;
      } else {
        break;
      }
    }

    const jitter = Math.round((Math.random() - 0.5) * 2);
    const liveHr = latest.hr != null ? Math.max(105, Math.min(168, latest.hr + jitter)) : null;

    return {
      timestamp: formatIsoLocal(now),
      state: latest.state,
      state_since: sinceIso,
      state_duration_sec: Math.max(0, Math.round((now.getTime() - new Date(sinceIso).getTime()) / 1000)),
      heart_rate: liveHr,
      oxygen: latest.spo2,
      movement: latest.movement,
      battery: latest.battery,
      charging: latest.charging,
      signal_strength: latest.state === 'offline' ? 0 : 4,
      skin_temp: latest.state === 'offline' ? null : 36.4,
      base_station_on: true,
      sock_disconnected: latest.state === 'offline',
      alerts: [],
      demo_mode: true,
      connected: true,
      last_error: null
    };
  }

  function getAvailableDays(mode) {
    const now = new Date();
    const out = [];
    for (let d = 0; d >= -4; d--) {
      const dt = new Date(now.getFullYear(), now.getMonth(), now.getDate() + d);
      const dateStr = formatDateIso(dt);
      const w = analyzeWindow(mode, dateStr);
      if (w.segments.length > 0) {
        out.push({
          date: dateStr,
          label: w.label,
          total_sleep_min: w.summary.total_sleep_min,
          wake_count: w.summary.wake_count
        });
      }
    }
    return out;
  }

  function formatNapResponse(nap) {
    const st = parseIsoLocal(nap.start);
    const en = nap.end ? parseIsoLocal(nap.end) : null;
    const durMin = st && en
      ? Math.max(1, Math.round((en.getTime() - st.getTime()) / 60000))
      : (st ? Math.max(1, Math.round((Date.now() - st.getTime()) / 60000)) : 0);
    return {
      id: nap.id,
      nap_id: nap.id,
      start: nap.start,
      end: nap.end || null,
      duration_min: durMin,
      note: nap.note || '',
      source: 'manual',
      is_active: !nap.end
    };
  }

  // Initialize from localStorage + generate deterministic demo readings unless cleared
  loadPersistedState();
  if (!demoState.demoCleared) {
    generateDemoReadings();
  }

  const DemoEngine = {
    version: APP_VERSION,
    isStaticHost() {
      if (typeof window === 'undefined' || !window.location) return true;
      return (
        window.location.hostname.endsWith('github.io') ||
        window.location.protocol === 'file:'
      );
    },
    async handle(url, options = {}) {
      const origin = (typeof window !== 'undefined' && window.location && window.location.origin && window.location.origin !== 'null')
        ? window.location.origin
        : 'http://localhost';
      const parsed = new URL(url, origin);
      const path = parsed.pathname;
      const method = (options.method || 'GET').toUpperCase();
      const body = options.body ? JSON.parse(options.body) : {};

      if (path === '/api/health') {
        return {
          status: 'ok',
          version: APP_VERSION,
          mode: 'demo',
          connected: !demoState.demoCleared,
          last_poll: formatIsoLocal(new Date()),
          last_error: null
        };
      }

      if (path === '/api/live') {
        return getLivePayload();
      }

      if (path === '/api/window') {
        const mode = parsed.searchParams.get('mode') || 'night';
        const dateParam = parsed.searchParams.get('date') || null;
        return analyzeWindow(mode, dateParam);
      }

      if (path === '/api/days') {
        const mode = parsed.searchParams.get('mode') || 'night';
        return getAvailableDays(mode);
      }

      if (path === '/api/predictions' && method === 'GET') {
        const dateParam = parsed.searchParams.get('date') || null;
        return buildPredictions(dateParam);
      }

      // ── Manual Naps CRUD ──
      if (path === '/api/naps' && method === 'GET') {
        const dateFilter = parsed.searchParams.get('date');
        let list = demoState.manual_naps;
        if (dateFilter) {
          list = list.filter((n) => (n.start || '').startsWith(dateFilter));
        }
        return list.map(formatNapResponse);
      }

      if (path === '/api/naps' && method === 'POST') {
        const start = body.start || formatIsoLocal(new Date());
        const end = body.end || null;
        if (end && parseIsoLocal(end) <= parseIsoLocal(start)) {
          throw new Error('Endzeit muss nach der Startzeit liegen.');
        }
        // If starting a new live timer, auto-close any previously running live timer
        if (!end) {
          const nowIso = formatIsoLocal(new Date());
          for (const existing of demoState.manual_naps) {
            if (!existing.end) {
              existing.end = nowIso;
            }
          }
        }
        const nap = {
          id: ++demoState.nextId,
          start,
          end,
          note: String(body.note || '').trim(),
          source: 'manual'
        };
        demoState.manual_naps.push(nap);
        persistState();
        return formatNapResponse(nap);
      }

      const napMatch = path.match(/^\/api\/naps\/(\d+)$/);
      if (napMatch) {
        const id = Number(napMatch[1]);
        const idx = demoState.manual_naps.findIndex((n) => n.id === id);
        if (idx === -1) {
          throw new Error('Nickerchen nicht gefunden.');
        }
        if (method === 'PUT') {
          const nap = demoState.manual_naps[idx];
          if (body.start !== undefined) nap.start = body.start;
          if (body.end !== undefined) nap.end = body.end;
          if (body.note !== undefined) nap.note = String(body.note || '').trim();
          if (nap.end && parseIsoLocal(nap.end) <= parseIsoLocal(nap.start)) {
            const st = parseIsoLocal(nap.start);
            nap.end = formatIsoLocal(new Date(st.getTime() + 60000));
          }
          persistState();
          return formatNapResponse(nap);
        }
        if (method === 'DELETE') {
          demoState.manual_naps.splice(idx, 1);
          persistState();
          return { status: 'ok', deleted: id };
        }
      }

      // ── Wake Overrides CRUD ──
      if (path === '/api/wake-overrides' && method === 'GET') {
        const dateFilter = parsed.searchParams.get('date');
        let list = demoState.wake_overrides;
        if (dateFilter) {
          list = list.filter((ov) => (ov.start || '').startsWith(dateFilter));
        }
        return list.map((ov) => ({ ...ov }));
      }

      if (path === '/api/wake-overrides' && method === 'POST') {
        if (!body.start || !body.end) {
          throw new Error('Start- und Endzeit für Korrektur erforderlich.');
        }
        const sDt = parseIsoLocal(body.start);
        const eDt = parseIsoLocal(body.end);
        if (!sDt || !eDt || eDt.getTime() <= sDt.getTime()) {
          throw new Error('Endzeit muss nach der Startzeit liegen.');
        }
        const target = String(body.target_state || body.override_state || 'light').toLowerCase();
        if (target !== 'light' && target !== 'awake') {
          throw new Error("target_state muss 'light' oder 'awake' sein.");
        }
        const ov = {
          id: ++demoState.nextId,
          start: body.start,
          end: body.end,
          target_state: target,
          override_state: target,
          reason: body.reason || (target === 'awake' ? 'missed_wake' : 'false_wake'),
          note: String(body.note || '').trim()
        };
        demoState.wake_overrides.push(ov);
        persistState();
        return { ...ov };
      }

      const ovMatch = path.match(/^\/api\/wake-overrides\/(\d+)$/);
      if (ovMatch && method === 'DELETE') {
        const id = Number(ovMatch[1]);
        const idx = demoState.wake_overrides.findIndex((ov) => ov.id === id);
        if (idx === -1) {
          throw new Error('Eintrag nicht gefunden.');
        }
        demoState.wake_overrides.splice(idx, 1);
        persistState();
        return { status: 'ok', deleted: id };
      }

      // ── Settings ──
      if (path === '/api/settings' && method === 'GET') {
        return { ...demoState.settings, demo_cleared: demoState.demoCleared };
      }

      if (path === '/api/settings' && method === 'POST') {
        if (body.night_start_hour != null) demoState.settings.night_start_hour = Number(body.night_start_hour);
        if (body.night_end_hour != null) demoState.settings.night_end_hour = Number(body.night_end_hour);
        if (body.poll_interval_sec != null) demoState.settings.poll_interval_sec = Number(body.poll_interval_sec);
        if (body.wake_movement_threshold != null) demoState.settings.wake_movement_threshold = Number(body.wake_movement_threshold);
        if (body.baby_birthdate !== undefined) demoState.settings.baby_birthdate = body.baby_birthdate || defaultBirthdateIso();
        if (body.wake_min_duration_min != null) demoState.settings.wake_min_duration_min = Math.max(1, Math.min(30, Number(body.wake_min_duration_min)));
        if (body.wake_sensitivity != null) {
          const s = String(body.wake_sensitivity).toLowerCase();
          if (['sensitive', 'balanced', 'strict'].includes(s)) {
            demoState.settings.wake_sensitivity = s;
          }
        }
        if (body.demo_mode === false) {
          throw new Error('Im GitHub-Pages-Vorschaumodus ist kein Python-Backend aktiv. Für Live-Daten bitte auf dem Tablet in Termux starten.');
        }
        persistState();
        return { ...demoState.settings, demo_cleared: demoState.demoCleared };
      }

      if (path === '/api/demo/reset' && method === 'POST') {
        demoState.seedOffset += 1;
        demoState.demoCleared = false;
        demoState.manual_naps = [];
        demoState.wake_overrides = [];
        generateDemoReadings();
        persistState();
        return { status: 'ok', seeded: demoState.readings.length };
      }

      if (path === '/api/export/llm' && method === 'GET') {
        const reqDays = Number(parsed.searchParams.get('days') || 14);
        const includeNotes = parsed.searchParams.get('include_notes') !== 'false';
        const now = new Date();
        const todayStr = formatDateIso(now);
        const numDays = reqDays <= 0 ? 7 : Math.max(1, Math.min(30, reqDays));
        const ageMonths = computeBabyAgeMonths(demoState.settings.baby_birthdate, todayStr);
        const ageWeeks = Math.round(ageMonths * 4.345);
        const weekdays = ['So', 'Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa'];

        const days = [];
        let totalNaps = 0;
        let totalNightWakes = 0;
        for (let i = numDays - 1; i >= 0; i--) {
          const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() - i);
          const dStr = formatDateIso(d);
          const day24 = analyzeWindow('day24', dStr);
          const nightW = analyzeWindow('night', dStr);
          if (!day24.segments.length && !nightW.segments.length) continue;
          const facts = extractDaySleepFacts(dStr);
          const naps = facts.naps.map((n) => {
            const item = {
              start: (n.start || '').slice(11, 16),
              end: (n.end || '').slice(11, 16),
              duration_min: n.duration_min,
              is_manual: n.source === 'manual'
            };
            if (includeNotes && n.note) item.note = n.note;
            return item;
          });
          const nightWakes = (nightW.wake_events || [])
            .filter((w) => w.wake_period === 'night')
            .map((w) => ({
              start: (w.start || '').slice(11, 16),
              end: (w.end || '').slice(11, 16),
              duration_min: w.duration_min,
              sock_worn: w.sock_worn !== false
            }));
          totalNaps += naps.length;
          totalNightWakes += nightWakes.length;
          days.push({
            date: dStr,
            weekday: weekdays[d.getDay()],
            total_sleep_24h_min: day24.summary.total_sleep_min,
            night_sleep_min: nightW.summary.total_sleep_min,
            longest_night_stretch_min: nightW.summary.longest_stretch_min,
            naps,
            night_wakes: nightWakes,
            avg_hr: day24.summary.avg_hr,
            min_spo2: day24.summary.min_spo2
          });
        }

        const anonymizedData = {
          schema: 'owlet-schlafkreis-llm-export-v1',
          anonymized: true,
          generated_date: todayStr,
          baby_profile: {
            age_months: ageMonths,
            age_weeks: ageWeeks,
            age_label: `ca. ${ageMonths} Monate (${ageWeeks} Wochen)`
          },
          period: {
            days_requested: numDays,
            days_with_data: days.length,
            from_date: days.length ? days[0].date : todayStr,
            to_date: days.length ? days[days.length - 1].date : todayStr
          },
          days
        };
        const promptMarkdown = [
          '# Baby-Schlafanalyse (anonymisierte Demo-Daten)',
          '',
          `Alter des Babys: ca. ${ageMonths} Monate (${ageWeeks} Wochen)`,
          `Zeitraum: ${anonymizedData.period.from_date} bis ${anonymizedData.period.to_date} (${days.length} Tage)`,
          '',
          'Bitte analysiere diese anonymisierten Schlafdaten hinsichtlich optimaler Wachfenster, Nickerchen-Zeiten, Bettzeit und möglicher Entwicklungsschübe oder Auffälligkeiten:',
          '',
          '```json',
          JSON.stringify(anonymizedData),
          '```'
        ].join('\n');

        return {
          anonymized: true,
          prompt_markdown: promptMarkdown,
          anonymized_data: anonymizedData,
          stats: {
            days_requested: numDays,
            days_with_data: days.length,
            total_naps: totalNaps,
            total_night_wakes: totalNightWakes,
            prompt_chars: promptMarkdown.length,
            approx_tokens: Math.max(1, Math.floor(promptMarkdown.length / 4)),
            include_notes: includeNotes
          }
        };
      }

      const nbMatch = path.match(/^\/api\/night-boundaries\/(\d{4}-\d{2}-\d{2})$/);
      if (nbMatch) {
        const nd = nbMatch[1];
        if (method === 'GET') {
          const cur = demoState.night_boundaries[nd] || {};
          return { night_date: nd, start: cur.start || null, end: cur.end || null };
        }
        if (method === 'PUT') {
          const cur = { ...(demoState.night_boundaries[nd] || {}) };
          if (Object.prototype.hasOwnProperty.call(body, 'start')) {
            cur.start = body.start || null;
          }
          if (Object.prototype.hasOwnProperty.call(body, 'end')) {
            cur.end = body.end || null;
          }
          if (!cur.start && !cur.end) {
            delete demoState.night_boundaries[nd];
          } else {
            demoState.night_boundaries[nd] = cur;
          }
          persistState();
          return { night_date: nd, start: cur.start || null, end: cur.end || null };
        }
        if (method === 'DELETE') {
          delete demoState.night_boundaries[nd];
          persistState();
          return { status: 'ok', night_date: nd };
        }
      }

      if (path === '/api/demo/clear' && method === 'POST') {
        demoState.demoCleared = true;
        demoState.readings = [];
        persistState();
        return { status: 'ok', cleared: true };
      }

      throw new Error(`Unbekannter Demo-Endpunkt: ${method} ${path}`);
    }
  };

  if (typeof window !== 'undefined') {
    window.OwletDemoEngine = DemoEngine;
  } else if (typeof globalThis !== 'undefined') {
    globalThis.OwletDemoEngine = DemoEngine;
  }
})();
