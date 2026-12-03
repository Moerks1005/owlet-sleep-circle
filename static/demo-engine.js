(() => {
  'use strict';

  const APP_VERSION = '0.1.0';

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

  const demoState = {
    seedOffset: 0,
    settings: {
      owlet_email: '',
      owlet_region: 'europe',
      poll_interval_sec: 5,
      demo_mode: true,
      night_start_hour: 18,
      night_end_hour: 9,
      wake_movement_threshold: 15,
      has_credentials: false
    },
    readings: [] // [{epochMs, iso, state, hr, spo2, movement, battery, charging}]
  };

  function generateDemoReadings() {
    const now = new Date();
    now.setSeconds(0, 0);
    const start = new Date(now.getTime() - 3 * 24 * 60 * 60 * 1000);
    start.setHours(0, 0, 0, 0);

    const rng = mulberry32(42071 + demoState.seedOffset * 997);
    const list = [];

    // Pre-generate per-day schedule variations for 4 calendar days
    const dayConfigs = {};
    for (let d = -4; d <= 1; d++) {
      const ref = new Date(now.getFullYear(), now.getMonth(), now.getDate() + d);
      const key = formatDateIso(ref);
      dayConfigs[key] = {
        bedMin: 19 * 60 + Math.floor(rng() * 35) + 10,         // 19:10 - 19:45
        wake1Start: 1 * 60 + 15 + Math.floor(rng() * 50),      // 01:15 - 02:05
        wake1Dur: 12 + Math.floor(rng() * 14),                 // 12 - 25 min
        wake2Start: 4 * 60 + 15 + Math.floor(rng() * 55),      // 04:15 - 05:10
        wake2Dur: 10 + Math.floor(rng() * 16),                 // 10 - 25 min
        wake3Enabled: rng() > 0.45,
        wake3Start: 22 * 60 + 20 + Math.floor(rng() * 40),     // 22:20 - 23:00
        wake3Dur: 8 + Math.floor(rng() * 10),                  // 8 - 17 min
        morningWake: 6 * 60 + 55 + Math.floor(rng() * 40),     // 06:55 - 07:35
        sockOffMorning: 7 * 60 + 45 + Math.floor(rng() * 25),  // 07:45 - 08:10
        nap1Start: 10 * 60 + 10 + Math.floor(rng() * 25),      // 10:10 - 10:35
        nap1Dur: 55 + Math.floor(rng() * 25),
        nap2Start: 14 * 60 + Math.floor(rng() * 30),           // 14:00 - 14:30
        nap2Dur: 75 + Math.floor(rng() * 30)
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
      if (minOfDay >= cfg.bedMin) {
        // Evening sleep
        if (cfg.wake3Enabled && minOfDay >= cfg.wake3Start && minOfDay < cfg.wake3Start + cfg.wake3Dur) {
          state = 'awake';
        } else {
          const cycle = (minOfDay - cfg.bedMin) % 75;
          state = cycle < 46 ? 'deep' : 'light';
        }
      } else if (minOfDay < cfg.morningWake) {
        // Overnight sleep
        if (minOfDay >= cfg.wake1Start && minOfDay < cfg.wake1Start + cfg.wake1Dur) {
          state = 'awake';
        } else if (minOfDay >= cfg.wake2Start && minOfDay < cfg.wake2Start + cfg.wake2Dur) {
          state = 'awake';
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
        const targetHr = state === 'deep' ? 117 : state === 'light' ? 128 : 146;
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
        } else {
          movement = 19 + Math.floor(rng() * 27);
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

  function analyzeWindow(mode, dateParam) {
    const { chosenDateStr, winStart, winEnd, windowHours, label, ns, ne } = resolveWindowBounds(mode, dateParam);
    const startMs = winStart.getTime();
    const endMs = winEnd.getTime();
    const nowMs = Date.now();
    const nowOffsetMin = nowMs >= startMs && nowMs <= endMs ? (nowMs - startMs) / 60000 : null;

    const slice = demoState.readings.filter((r) => r.epochMs >= startMs && r.epochMs <= endMs);

    const segments = [];
    let segId = 1;
    let cur = null;

    function finalizeSegment(s) {
      const dur = Math.max(1, Math.round(s.endOffset - s.startOffset));
      const hrs = s.hrs;
      const spo2s = s.spo2s;
      const moves = s.moves;
      segments.push({
        id: segId++,
        start: s.startIso,
        end: s.endIso,
        start_offset_min: Math.round(s.startOffset * 10) / 10,
        end_offset_min: Math.round(s.endOffset * 10) / 10,
        duration_min: dur,
        state: s.state,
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

    const wakeEvents = segments
      .filter((s) => s.state === 'awake')
      .map((s) => ({
        id: s.id,
        start: s.start,
        end: s.end,
        duration_min: s.duration_min,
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
        if (s.state === 'awake') awakeMin += s.duration_min;
        else offlineMin += s.duration_min;
        longestStretch = Math.max(longestStretch, curStretch);
        curStretch = 0;
      }
    }
    longestStretch = Math.max(longestStretch, curStretch);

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
      segments,
      wake_events: wakeEvents,
      timeseries,
      summary: {
        total_sleep_min: deepMin + lightMin,
        deep_sleep_min: deepMin,
        light_sleep_min: lightMin,
        awake_min: awakeMin,
        offline_min: offlineMin,
        wake_count: wakeEvents.length,
        longest_stretch_min: longestStretch,
        avg_hr: validHrs.length ? Math.round((validHrs.reduce((a, b) => a + b, 0) / validHrs.length) * 10) / 10 : null,
        avg_spo2: validSpo2.length ? Math.round((validSpo2.reduce((a, b) => a + b, 0) / validSpo2.length) * 10) / 10 : null,
        min_spo2: validSpo2.length ? Math.min(...validSpo2) : null
      }
    };
  }

  function getLivePayload() {
    const latest = demoState.readings[demoState.readings.length - 1];
    const now = new Date();
    if (!latest) {
      return {
        timestamp: formatIsoLocal(now),
        state: 'offline',
        state_since: formatIsoLocal(now),
        state_duration_sec: 0,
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

    // Find start of current contiguous state
    let sinceIso = latest.iso;
    for (let i = demoState.readings.length - 1; i >= 0; i--) {
      if (demoState.readings[i].state === latest.state) {
        sinceIso = demoState.readings[i].iso;
      } else {
        break;
      }
    }

    // Subtle live jitter on HR so the live card feels alive every 5s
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
    for (let d = 0; d >= -3; d--) {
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

  generateDemoReadings();

  window.OwletDemoEngine = {
    version: APP_VERSION,
    isStaticHost() {
      return (
        window.location.hostname.endsWith('github.io') ||
        window.location.protocol === 'file:'
      );
    },
    async handle(url, options = {}) {
      const parsed = new URL(url, window.location.origin);
      const path = parsed.pathname;
      const method = (options.method || 'GET').toUpperCase();

      if (path === '/api/health') {
        return {
          status: 'ok',
          version: APP_VERSION,
          mode: 'demo',
          connected: true,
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

      if (path === '/api/settings' && method === 'GET') {
        return { ...demoState.settings };
      }

      if (path === '/api/settings' && method === 'POST') {
        const body = options.body ? JSON.parse(options.body) : {};
        if (body.night_start_hour != null) demoState.settings.night_start_hour = Number(body.night_start_hour);
        if (body.night_end_hour != null) demoState.settings.night_end_hour = Number(body.night_end_hour);
        if (body.poll_interval_sec != null) demoState.settings.poll_interval_sec = Number(body.poll_interval_sec);
        if (body.demo_mode === false) {
          throw new Error('Im GitHub-Pages-Vorschaumodus ist kein Python-Backend aktiv. Für Live-Daten bitte auf dem Tablet in Termux starten.');
        }
        return { ...demoState.settings };
      }

      if (path === '/api/demo/reset' && method === 'POST') {
        demoState.seedOffset += 1;
        generateDemoReadings();
        return { status: 'ok', seeded: demoState.readings.length };
      }

      throw new Error(`Unbekannter Demo-Endpunkt: ${path}`);
    }
  };
})();
