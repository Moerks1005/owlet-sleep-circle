(() => {
  'use strict';

  const SVG_NS = 'http://www.w3.org/2000/svg';

  const STATE_META = {
    deep: { label: 'Tiefschlaf', colorVar: 'var(--state-deep-hi)', tagClass: 'tag-deep' },
    light: { label: 'Leichter Schlaf', colorVar: 'var(--state-light-hi)', tagClass: 'tag-light' },
    awake: { label: 'Wachphase', colorVar: 'var(--state-awake-hi)', tagClass: 'tag-awake' },
    offline: { label: 'Socke aus', colorVar: 'var(--state-offline)', tagClass: 'tag-offline' }
  };

  const MONTHS_DE = ['Jan.', 'Feb.', 'März', 'Apr.', 'Mai', 'Juni', 'Juli', 'Aug.', 'Sep.', 'Okt.', 'Nov.', 'Dez.'];
  const WEEKDAYS_DE = ['So.', 'Mo.', 'Di.', 'Mi.', 'Do.', 'Fr.', 'Sa.'];

  const appState = {
    mode: 'night',          // 'night' | 'day24'
    date: null,             // YYYY-MM-DD or null for latest
    days: [],               // [{date, label, total_sleep_min, wake_count}]
    windowData: null,       // response from /api/window
    liveData: null,         // response from /api/live
    settings: null,         // response from /api/settings
    selectedSegId: null,    // id of selected segment (or wake event id)
    chartZoom: 'all',       // 'all' | 'selected' | 'recent3h'
    scrubOffsetMin: null,   // active scrubber X position in minutes
    chartBounds: { start: 0, end: 900 },
    liveTimer: null,
    windowTimer: null,
    isLoadingWindow: false
  };

  // =========================================================================
  // DOM References
  // =========================================================================

  const dom = {
    html: document.documentElement,
    metaThemeColor: document.getElementById('meta-theme-color'),
    demoBadge: document.getElementById('demo-badge'),
    connectionBadge: document.getElementById('connection-badge'),
    refreshBtn: document.getElementById('refresh-btn'),
    themeToggle: document.getElementById('theme-toggle'),
    iconSun: document.getElementById('icon-sun'),
    iconMoon: document.getElementById('icon-moon'),
    settingsBtn: document.getElementById('settings-btn'),

    alertBanner: document.getElementById('alert-banner'),
    alertBannerText: document.getElementById('alert-banner-text'),

    liveStateDot: document.getElementById('live-state-dot'),
    liveStateLabel: document.getElementById('live-state-label'),
    liveStateDuration: document.getElementById('live-state-duration'),
    livePulseIndicator: document.getElementById('live-pulse-indicator'),
    liveUpdatedText: document.getElementById('live-updated-text'),
    liveHr: document.getElementById('live-hr'),
    liveSpo2: document.getElementById('live-spo2'),
    liveBattery: document.getElementById('live-battery'),
    liveChargingIcon: document.getElementById('live-charging-icon'),

    modeSwitch: document.getElementById('mode-switch'),
    prevDayBtn: document.getElementById('prev-day-btn'),
    nextDayBtn: document.getElementById('next-day-btn'),
    dateLabelBtn: document.getElementById('date-label-btn'),
    dateLabel: document.getElementById('date-label'),
    todayBtn: document.getElementById('today-btn'),
    dayPickerPopover: document.getElementById('day-picker-popover'),

    sleepCircleSvg: document.getElementById('sleep-circle-svg'),
    centerDefault: document.getElementById('center-default'),
    centerTotalSleep: document.getElementById('center-total-sleep'),
    centerWakeCount: document.getElementById('center-wake-count'),
    centerLongestStretch: document.getElementById('center-longest-stretch'),

    centerSelected: document.getElementById('center-selected'),
    selectedStateBadge: document.getElementById('selected-state-badge'),
    selectedTimeRange: document.getElementById('selected-time-range'),
    selectedDuration: document.getElementById('selected-duration'),
    selectedVitals: document.getElementById('selected-vitals'),
    clearSelectionBtn: document.getElementById('clear-selection-btn'),

    summaryWindowRange: document.getElementById('summary-window-range'),
    kpiDeepSleep: document.getElementById('kpi-deep-sleep'),
    kpiLightSleep: document.getElementById('kpi-light-sleep'),
    kpiAvgHr: document.getElementById('kpi-avg-hr'),
    kpiMinSpo2: document.getElementById('kpi-min-spo2'),
    barDeep: document.getElementById('bar-deep'),
    barLight: document.getElementById('bar-light'),
    barAwake: document.getElementById('bar-awake'),
    barOffline: document.getElementById('bar-offline'),

    wakeCountBadge: document.getElementById('wake-count-badge'),
    wakeEventsList: document.getElementById('wake-events-list'),

    chartZoomControls: document.getElementById('chart-zoom-controls'),
    zoomSelectedBtn: document.getElementById('zoom-selected-btn'),
    chartReadout: document.getElementById('chart-readout'),
    chartsStage: document.getElementById('charts-stage'),
    chartHrSvg: document.getElementById('chart-hr-svg'),
    chartSpo2Svg: document.getElementById('chart-spo2-svg'),
    chartMoveSvg: document.getElementById('chart-move-svg'),
    trackHrRange: document.getElementById('track-hr-range'),
    trackSpo2Range: document.getElementById('track-spo2-range'),
    trackMoveRange: document.getElementById('track-move-range'),
    chartTimeAxis: document.getElementById('chart-time-axis'),

    settingsModal: document.getElementById('settings-modal'),
    closeSettingsBtn: document.getElementById('close-settings-btn'),
    cancelSettingsBtn: document.getElementById('cancel-settings-btn'),
    settingsForm: document.getElementById('settings-form'),
    settingsModeSwitch: document.getElementById('settings-mode-switch'),
    liveAccountFields: document.getElementById('live-account-fields'),
    demoActionsSection: document.getElementById('demo-actions-section'),
    settingEmail: document.getElementById('setting-email'),
    settingPassword: document.getElementById('setting-password'),
    settingRegion: document.getElementById('setting-region'),
    settingPollInterval: document.getElementById('setting-poll-interval'),
    settingNightStart: document.getElementById('setting-night-start'),
    settingNightEnd: document.getElementById('setting-night-end'),
    resetDemoBtn: document.getElementById('reset-demo-btn'),
    saveSettingsBtn: document.getElementById('save-settings-btn'),
    settingsStatus: document.getElementById('settings-status')
  };

  // =========================================================================
  // Formatting & Utility Helpers
  // =========================================================================

  function pad2(n) {
    return String(Math.floor(Math.abs(n))).padStart(2, '0');
  }

  function formatDurationMin(totalMinutes) {
    if (totalMinutes == null || Number.isNaN(Number(totalMinutes))) return '--';
    const mins = Math.max(0, Math.round(Number(totalMinutes)));
    const h = Math.floor(mins / 60);
    const m = mins % 60;
    if (h === 0) return `${m} Min.`;
    if (m === 0) return `${h} Std.`;
    return `${h} Std. ${m} Min.`;
  }

  function formatDurationSec(totalSeconds) {
    if (totalSeconds == null || Number.isNaN(Number(totalSeconds))) return '';
    const sec = Math.max(0, Math.round(Number(totalSeconds)));
    if (sec < 60) return '< 1 Min.';
    return formatDurationMin(Math.floor(sec / 60));
  }

  function formatTimeHHMM(isoStr) {
    if (!isoStr) return '--:--';
    const d = new Date(isoStr);
    if (Number.isNaN(d.getTime())) return '--:--';
    return `${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
  }

  function formatOffsetAsClock(offsetMin, windowData) {
    if (!windowData) return '--:--';
    if (windowData.window_start) {
      const startMs = new Date(windowData.window_start).getTime();
      if (!Number.isNaN(startMs)) {
        const dt = new Date(startMs + offsetMin * 60000);
        return `${pad2(dt.getHours())}:${pad2(dt.getMinutes())}`;
      }
    }
    const baseHour = windowData.mode === 'night' ? (windowData.night_start_hour ?? 18) : 0;
    const total = Math.round(baseHour * 60 + offsetMin);
    const wrapped = ((total % 1440) + 1440) % 1440;
    return `${pad2(Math.floor(wrapped / 60))}:${pad2(wrapped % 60)}`;
  }

  function formatDateLabelFallback(mode, dateStr) {
    if (!dateStr) return 'Aktueller Zeitraum';
    const parts = dateStr.split('-').map(Number);
    if (parts.length !== 3) return dateStr;
    const d1 = new Date(parts[0], parts[1] - 1, parts[2]);
    if (Number.isNaN(d1.getTime())) return dateStr;

    if (mode === 'night') {
      const d2 = new Date(d1.getTime() + 86400000);
      if (d1.getMonth() === d2.getMonth()) {
        return `Nacht ${pad2(d1.getDate())}./${pad2(d2.getDate())}. ${MONTHS_DE[d2.getMonth()]}`;
      }
      return `Nacht ${pad2(d1.getDate())}. ${MONTHS_DE[d1.getMonth()]} / ${pad2(d2.getDate())}. ${MONTHS_DE[d2.getMonth()]}`;
    }
    return `${WEEKDAYS_DE[d1.getDay()]} ${pad2(d1.getDate())}. ${MONTHS_DE[d1.getMonth()]}`;
  }

  function getStateMeta(state) {
    return STATE_META[state] || STATE_META.offline;
  }

  function createSvgEl(tag, attrs = {}) {
    const el = document.createElementNS(SVG_NS, tag);
    for (const [key, val] of Object.entries(attrs)) {
      el.setAttribute(key, String(val));
    }
    return el;
  }

  function polarToCartesian(cx, cy, r, angleDeg) {
    const rad = ((angleDeg - 90) * Math.PI) / 180;
    return {
      x: cx + r * Math.cos(rad),
      y: cy + r * Math.sin(rad)
    };
  }

  function describeArc(cx, cy, r, startAngle, endAngle) {
    const sweep = Math.min(359.85, Math.max(0.15, endAngle - startAngle));
    const start = polarToCartesian(cx, cy, r, startAngle);
    const end = polarToCartesian(cx, cy, r, startAngle + sweep);
    const largeArc = sweep > 180 ? 1 : 0;
    return `M ${start.x.toFixed(2)} ${start.y.toFixed(2)} A ${r} ${r} 0 ${largeArc} 1 ${end.x.toFixed(2)} ${end.y.toFixed(2)}`;
  }

  function addDaysIso(dateStr, deltaDays) {
    const parts = dateStr.split('-').map(Number);
    const dt = new Date(parts[0], parts[1] - 1, parts[2] + deltaDays);
    return `${dt.getFullYear()}-${pad2(dt.getMonth() + 1)}-${pad2(dt.getDate())}`;
  }

  async function apiFetch(url, options = {}) {
    const demo = window.OwletDemoEngine;
    if (demo && demo.isStaticHost()) {
      return demo.handle(url, options);
    }
    try {
      const res = await fetch(url, {
        headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
        ...options
      });
      if (!res.ok) {
        if (demo && (res.status === 404 || res.status === 405)) {
          return demo.handle(url, options);
        }
        let detail = `HTTP ${res.status}`;
        try {
          const body = await res.json();
          if (body && (body.detail || body.error)) {
            detail = body.detail || body.error;
          }
        } catch (_) {
          // ignore JSON parse errors
        }
        throw new Error(detail);
      }
      return res.json();
    } catch (err) {
      if (demo && err instanceof TypeError) {
        return demo.handle(url, options);
      }
      throw err;
    }
  }

  // =========================================================================
  // Theme Management
  // =========================================================================

  function applyTheme(theme) {
    const isLight = theme === 'light';
    dom.html.dataset.theme = isLight ? 'light' : 'dark';
    dom.metaThemeColor.setAttribute('content', isLight ? '#f7f5f0' : '#0e1522');
    dom.iconSun.classList.toggle('hidden', !isLight);
    dom.iconMoon.classList.toggle('hidden', isLight);
    try {
      localStorage.setItem('schlafkreis_theme', isLight ? 'light' : 'dark');
    } catch (_) {
      // ignore storage errors
    }
  }

  function initTheme() {
    let saved = 'dark';
    try {
      saved = localStorage.getItem('schlafkreis_theme') || 'dark';
    } catch (_) {
      saved = 'dark';
    }
    applyTheme(saved);
  }

  // =========================================================================
  // Live Status Strip
  // =========================================================================

  function renderLive(data) {
    appState.liveData = data;
    const state = data.state || 'offline';
    const meta = getStateMeta(state);

    dom.liveStateDot.className = `state-dot state-${state}`;
    dom.liveStateLabel.textContent = meta.label;

    let durSec = data.state_duration_sec;
    if ((durSec == null || Number.isNaN(durSec)) && data.state_since) {
      const sinceMs = new Date(data.state_since).getTime();
      if (!Number.isNaN(sinceMs)) {
        durSec = Math.max(0, (Date.now() - sinceMs) / 1000);
      }
    }
    const durText = formatDurationSec(durSec);
    dom.liveStateDuration.textContent = durText ? `· seit ${durText}` : '';

    dom.liveHr.textContent = data.heart_rate != null ? Math.round(data.heart_rate) : '--';
    dom.liveSpo2.textContent = data.oxygen != null ? Math.round(data.oxygen) : '--';
    dom.liveBattery.textContent = data.battery != null ? Math.round(data.battery) : '--';
    dom.liveChargingIcon.classList.toggle('hidden', !data.charging);

    dom.demoBadge.classList.toggle('hidden', !data.demo_mode);
    const isDisconnected = data.connected === false && !data.demo_mode;
    dom.connectionBadge.classList.toggle('hidden', !isDisconnected);

    dom.livePulseIndicator.classList.toggle('is-offline', state === 'offline' || isDisconnected);
    const updatedClock = data.timestamp ? formatTimeHHMM(data.timestamp) : formatTimeHHMM(new Date().toISOString());
    dom.liveUpdatedText.textContent = data.demo_mode
      ? `Demo-Daten · Stand ${updatedClock} Uhr`
      : `Live · aktualisiert ${updatedClock} Uhr`;

    // Alerts or connection issues
    const alertMessages = [];
    if (Array.isArray(data.alerts) && data.alerts.length > 0) {
      for (const a of data.alerts) {
        alertMessages.push(typeof a === 'string' ? a : (a.message || a.type || 'Hinweis aktiv'));
      }
    }
    if (data.sock_disconnected && state !== 'offline') {
      alertMessages.push('Socke hat aktuell keinen Kontakt zum Fuß.');
    }
    if (data.last_error) {
      alertMessages.push(`Verbindungshinweis: ${data.last_error}`);
    }

    if (alertMessages.length > 0) {
      dom.alertBannerText.textContent = alertMessages.join(' · ');
      dom.alertBanner.classList.remove('hidden');
      dom.alertBanner.classList.toggle('is-danger', Boolean(data.alerts && data.alerts.length > 0));
    } else {
      dom.alertBanner.classList.add('hidden');
    }
  }

  async function fetchLive() {
    try {
      const data = await apiFetch('/api/live');
      renderLive(data);
    } catch (err) {
      dom.liveUpdatedText.textContent = 'Server nicht erreichbar';
      dom.livePulseIndicator.classList.add('is-offline');
    }
  }

  // =========================================================================
  // Days & Window Data Loading
  // =========================================================================

  function updateNightModeButtonLabel(startHour, endHour) {
    const btn = dom.modeSwitch.querySelector('[data-mode="night"] .mode-sub');
    if (btn && startHour != null && endHour != null) {
      btn.textContent = `(${pad2(startHour)}–${pad2(endHour)} Uhr)`;
    }
  }

  async function fetchDays() {
    try {
      const days = await apiFetch(`/api/days?mode=${encodeURIComponent(appState.mode)}`);
      appState.days = Array.isArray(days) ? days : [];
      renderDayPicker();
      updateDateNavButtons();
    } catch (_) {
      appState.days = [];
    }
  }

  function renderDayPicker() {
    dom.dayPickerPopover.innerHTML = '';
    if (!appState.days.length) {
      const empty = document.createElement('div');
      empty.className = 'empty-state';
      empty.textContent = 'Keine gespeicherten Tage';
      dom.dayPickerPopover.appendChild(empty);
      return;
    }

    const activeDate = appState.date || (appState.windowData && appState.windowData.date);
    for (const day of appState.days) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = `day-picker-item${day.date === activeDate ? ' active' : ''}`;
      btn.setAttribute('role', 'option');
      btn.setAttribute('aria-selected', day.date === activeDate ? 'true' : 'false');

      const labelSpan = document.createElement('span');
      labelSpan.textContent = day.label || formatDateLabelFallback(appState.mode, day.date);

      const metaSpan = document.createElement('span');
      metaSpan.className = 'day-picker-meta mono';
      const sleepTxt = formatDurationMin(day.total_sleep_min);
      const wakeTxt = day.wake_count != null ? ` · ${day.wake_count}× wach` : '';
      metaSpan.textContent = `${sleepTxt}${wakeTxt}`;

      btn.appendChild(labelSpan);
      btn.appendChild(metaSpan);

      btn.addEventListener('click', () => {
        dom.dayPickerPopover.classList.add('hidden');
        selectDate(day.date);
      });

      dom.dayPickerPopover.appendChild(btn);
    }
  }

  function updateDateNavButtons() {
    const activeDate = appState.date || (appState.windowData && appState.windowData.date);
    if (!appState.days.length || !activeDate) {
      dom.prevDayBtn.disabled = false;
      dom.nextDayBtn.disabled = !appState.date;
      dom.todayBtn.classList.toggle('hidden', !appState.date);
      return;
    }

    // Days may be sorted newest-first or oldest-first; sort descending by ISO date for consistent indexing
    const sorted = [...appState.days].sort((a, b) => b.date.localeCompare(a.date));
    const idx = sorted.findIndex((d) => d.date === activeDate);
    const latestDate = sorted[0].date;

    dom.todayBtn.classList.toggle('hidden', activeDate === latestDate);
    dom.nextDayBtn.disabled = activeDate >= latestDate;
    dom.prevDayBtn.disabled = idx !== -1 && idx >= sorted.length - 1;
  }

  function navigateDay(delta) {
    const activeDate = appState.date || (appState.windowData && appState.windowData.date);
    if (!activeDate) return;

    if (appState.days.length > 0) {
      const sorted = [...appState.days].sort((a, b) => b.date.localeCompare(a.date));
      const idx = sorted.findIndex((d) => d.date === activeDate);
      if (idx !== -1) {
        const targetIdx = idx - delta; // delta -1 => older => idx + 1; delta +1 => newer => idx - 1
        if (targetIdx >= 0 && targetIdx < sorted.length) {
          selectDate(sorted[targetIdx].date);
          return;
        }
      }
    }

    selectDate(addDaysIso(activeDate, delta));
  }

  function selectDate(dateStr) {
    appState.date = dateStr;
    appState.selectedSegId = null;
    appState.chartZoom = 'all';
    appState.scrubOffsetMin = null;
    updateZoomControlsUI();
    fetchWindow();
  }

  async function fetchWindow({ preserveSelection = false } = {}) {
    if (appState.isLoadingWindow) return;
    appState.isLoadingWindow = true;

    try {
      const params = new URLSearchParams({ mode: appState.mode });
      if (appState.date) {
        params.set('date', appState.date);
      }
      const data = await apiFetch(`/api/window?${params.toString()}`);
      appState.windowData = data;
      if (!appState.date && data.date) {
        appState.date = data.date;
      }

      if (!preserveSelection) {
        appState.selectedSegId = null;
        appState.scrubOffsetMin = null;
      } else if (appState.selectedSegId != null) {
        const stillExists = findSegmentById(appState.selectedSegId);
        if (!stillExists) appState.selectedSegId = null;
      }

      if (data.mode === 'night' && data.night_start_hour != null && data.night_end_hour != null) {
        updateNightModeButtonLabel(data.night_start_hour, data.night_end_hour);
      }

      renderAllWindowViews();
      updateDateNavButtons();
      renderDayPicker();
    } catch (err) {
      dom.dateLabel.textContent = 'Fehler beim Laden';
      dom.wakeEventsList.innerHTML = `<div class="empty-state">Daten konnten nicht geladen werden (${err.message}).</div>`;
    } finally {
      appState.isLoadingWindow = false;
    }
  }

  function findSegmentById(id) {
    if (!appState.windowData || id == null) return null;
    const segs = appState.windowData.segments || [];
    const foundSeg = segs.find((s) => String(s.id) === String(id));
    if (foundSeg) return foundSeg;
    const wakes = appState.windowData.wake_events || [];
    const foundWake = wakes.find((w) => String(w.id) === String(id));
    if (foundWake) {
      return { ...foundWake, state: 'awake' };
    }
    return null;
  }

  function renderAllWindowViews() {
    const data = appState.windowData;
    if (!data) return;

    dom.dateLabel.textContent = data.label || formatDateLabelFallback(data.mode, data.date);

    const startLabel = formatOffsetAsClock(0, data);
    const endLabel = formatOffsetAsClock((data.window_hours || 15) * 60, data);
    dom.summaryWindowRange.textContent = `${startLabel} – ${endLabel}`;

    renderSleepCircle(data);
    renderCenterReadout(data);
    renderSummary(data);
    renderWakeEventsList(data);
    updateZoomControlsUI();
    renderDetailCharts(data);
  }

  // =========================================================================
  // Hero Interactive SVG Sleep Circle
  // =========================================================================

  function renderSleepCircle(data) {
    const svg = dom.sleepCircleSvg;
    svg.innerHTML = '';

    const cx = 210;
    const cy = 210;
    const R = 140;
    const baseStroke = 26;
    const selectedStroke = 34;
    const windowHours = data.window_hours || (data.mode === 'night' ? 15 : 24);
    const totalMin = windowHours * 60;
    const startHour = data.mode === 'night' ? (data.night_start_hour ?? 18) : 0;

    const minToDeg = (min) => (Math.max(0, Math.min(totalMin, min)) / totalMin) * 360;

    // 1. Subtle center backdrop disc
    svg.appendChild(createSvgEl('circle', {
      cx,
      cy,
      r: R - baseStroke / 2 - 8,
      fill: 'var(--ring-center-bg)'
    }));

    // 2. Base track circle
    svg.appendChild(createSvgEl('circle', {
      cx,
      cy,
      r: R,
      fill: 'none',
      stroke: 'var(--ring-track)',
      'stroke-width': baseStroke
    }));

    // 3. Hour Ticks & Perimeter Labels
    const ticksGroup = createSvgEl('g', { class: 'ring-ticks' });
    const labelStep = windowHours <= 16 ? 2 : 3;

    for (let h = 0; h < windowHours; h++) {
      const deg = (h / windowHours) * 360;
      const clockHour = (startHour + h) % 24;
      const isMajor = h === 0 || clockHour === 0 || (h % labelStep === 0);

      const pInner = polarToCartesian(cx, cy, R + baseStroke / 2 + 3, deg);
      const pOuter = polarToCartesian(cx, cy, R + baseStroke / 2 + (isMajor ? 10 : 6), deg);

      ticksGroup.appendChild(createSvgEl('line', {
        x1: pInner.x.toFixed(2),
        y1: pInner.y.toFixed(2),
        x2: pOuter.x.toFixed(2),
        y2: pOuter.y.toFixed(2),
        stroke: isMajor ? 'var(--ring-tick-major)' : 'var(--ring-tick)',
        'stroke-width': isMajor ? 1.6 : 1,
        'stroke-linecap': 'round'
      }));

      // Avoid crowding right before 12 o'clock if the last label is only 1h from top
      const tooCloseToTop = h > 0 && (windowHours - h) < 1.5 && windowHours > 12;
      if (isMajor && !tooCloseToTop) {
        const labelR = R + baseStroke / 2 + 23;
        const pos = polarToCartesian(cx, cy, labelR, deg);
        let text = windowHours <= 16 ? `${pad2(clockHour)}:00` : `${pad2(clockHour)}`;
        if (h === 0 && data.mode === 'night') {
          const endHour = (startHour + windowHours) % 24;
          text = `${pad2(startHour)}–${pad2(endHour)}`;
        } else if (clockHour === 0 && data.mode === 'night') {
          text = '00:00';
        }

        const lbl = createSvgEl('text', {
          x: pos.x.toFixed(2),
          y: pos.y.toFixed(2),
          'text-anchor': 'middle',
          'dominant-baseline': 'central',
          class: `ring-hour-label${(h === 0 || clockHour === 0) ? ' is-major' : ''}`
        });
        lbl.textContent = text;
        ticksGroup.appendChild(lbl);
      }
    }
    svg.appendChild(ticksGroup);

    // 4. Sleep State Arc Segments
    const segments = data.segments || [];
    const segGroup = createSvgEl('g', { class: 'ring-segments' });
    const hasSelection = appState.selectedSegId != null;

    for (const seg of segments) {
      const startMin = Number(seg.start_offset_min ?? 0);
      const endMin = Number(seg.end_offset_min ?? startMin);
      if (endMin <= startMin) continue;

      const startDeg = minToDeg(startMin);
      const endDeg = minToDeg(endMin);
      const isSelected = hasSelection && String(seg.id) === String(appState.selectedSegId);
      const meta = getStateMeta(seg.state);

      const path = createSvgEl('path', {
        d: describeArc(cx, cy, R, startDeg, endDeg),
        fill: 'none',
        stroke: meta.colorVar,
        'stroke-width': isSelected ? selectedStroke : baseStroke,
        'stroke-linecap': 'butt',
        class: `ring-arc${hasSelection && !isSelected ? ' dimmed' : ''}`,
        tabindex: '0',
        role: 'button',
        'aria-label': `${meta.label}, ${formatTimeHHMM(seg.start)} bis ${formatTimeHHMM(seg.end)}, ${formatDurationMin(seg.duration_min)}`
      });

      const handleSelect = (ev) => {
        ev.stopPropagation();
        toggleSegmentSelection(seg.id);
      };

      path.addEventListener('click', handleSelect);
      path.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter' || ev.key === ' ') {
          ev.preventDefault();
          handleSelect(ev);
        }
      });

      segGroup.appendChild(path);
    }
    svg.appendChild(segGroup);

    // 5. Automatic Wake-Up Markers with non-overlapping time labels
    const wakeEvents = data.wake_events || [];
    if (wakeEvents.length > 0) {
      const wakesGroup = createSvgEl('g', { class: 'ring-wake-markers' });

      const markers = wakeEvents.map((w) => {
        const startMin = Number(w.start_offset_min ?? 0);
        const endMin = Number(w.end_offset_min ?? startMin);
        const anchorDeg = minToDeg(startMin);
        const midDeg = minToDeg((startMin + endMin) / 2);
        return {
          wake: w,
          anchorDeg,
          midDeg,
          labelDeg: anchorDeg,
          labelOffsetR: 0
        };
      }).sort((a, b) => a.anchorDeg - b.anchorDeg);

      // Gentle angular collision avoidance so labels never overlap
      const minGapDeg = 22;
      for (let pass = 0; pass < 3; pass++) {
        for (let i = 1; i < markers.length; i++) {
          const diff = markers[i].labelDeg - markers[i - 1].labelDeg;
          if (diff < minGapDeg) {
            const push = (minGapDeg - diff) / 2;
            markers[i - 1].labelDeg = Math.max(0, markers[i - 1].labelDeg - push);
            markers[i].labelDeg = Math.min(358, markers[i].labelDeg + push);
          }
        }
      }

      for (const m of markers) {
        const w = m.wake;
        const isSelected = hasSelection && String(w.id) === String(appState.selectedSegId);
        const g = createSvgEl('g', {
          class: 'wake-marker-group',
          role: 'button',
          tabindex: '0',
          'aria-label': `Wachphase um ${formatTimeHHMM(w.start)}, ${formatDurationMin(w.duration_min)}`
        });

        const pinPos = polarToCartesian(cx, cy, R, m.anchorDeg);
        const outerEdge = polarToCartesian(cx, cy, R + baseStroke / 2 + 2, m.anchorDeg);
        const labelR = R - baseStroke / 2 - 19; // Place compact wake time just INSIDE the ring so it never collides with outer hour labels!
        const innerTickStart = polarToCartesian(cx, cy, R - baseStroke / 2 - 1, m.anchorDeg);
        const labelPos = polarToCartesian(cx, cy, labelR, m.labelDeg);

        // Subtle radial leader inside ring
        g.appendChild(createSvgEl('line', {
          x1: innerTickStart.x.toFixed(2),
          y1: innerTickStart.y.toFixed(2),
          x2: labelPos.x.toFixed(2),
          y2: labelPos.y.toFixed(2),
          stroke: 'var(--state-awake-hi)',
          'stroke-width': isSelected ? 1.8 : 1.1,
          opacity: isSelected ? 0.95 : 0.65
        }));

        // Crisp amber pin on the ring
        g.appendChild(createSvgEl('circle', {
          cx: pinPos.x.toFixed(2),
          cy: pinPos.y.toFixed(2),
          r: isSelected ? 6.5 : 5,
          fill: 'var(--wake-pin-bg)',
          stroke: 'var(--state-awake-hi)',
          'stroke-width': isSelected ? 3 : 2.4
        }));

        // Outer subtle highlight dot
        g.appendChild(createSvgEl('circle', {
          cx: outerEdge.x.toFixed(2),
          cy: outerEdge.y.toFixed(2),
          r: isSelected ? 3 : 2,
          fill: 'var(--state-awake-hi)'
        }));

        // Time badge inside ring
        const timeStr = formatTimeHHMM(w.start);
        const pillW = 38;
        const pillH = 16;
        g.appendChild(createSvgEl('rect', {
          x: (labelPos.x - pillW / 2).toFixed(2),
          y: (labelPos.y - pillH / 2).toFixed(2),
          width: pillW,
          height: pillH,
          rx: 6,
          fill: 'var(--wake-label-bg)',
          stroke: 'var(--state-awake)',
          'stroke-width': isSelected ? 1.5 : 0.9
        }));

        const txt = createSvgEl('text', {
          x: labelPos.x.toFixed(2),
          y: labelPos.y.toFixed(2),
          'text-anchor': 'middle',
          'dominant-baseline': 'central',
          class: 'wake-marker-label'
        });
        txt.textContent = timeStr;
        g.appendChild(txt);

        const selectWake = (ev) => {
          ev.stopPropagation();
          selectSegmentAndFocus(w.id, { focusChart: true });
        };
        g.addEventListener('click', selectWake);
        g.addEventListener('keydown', (ev) => {
          if (ev.key === 'Enter' || ev.key === ' ') {
            ev.preventDefault();
            selectWake(ev);
          }
        });

        wakesGroup.appendChild(g);
      }

      svg.appendChild(wakesGroup);
    }

    // 6. Current Time Live Needle (if now_offset_min is inside active window)
    if (data.now_offset_min != null && data.now_offset_min >= 0 && data.now_offset_min <= totalMin) {
      const nowDeg = minToDeg(data.now_offset_min);
      const innerPt = polarToCartesian(cx, cy, R - baseStroke / 2 - 5, nowDeg);
      const outerPt = polarToCartesian(cx, cy, R + baseStroke / 2 + 7, nowDeg);
      const nowGroup = createSvgEl('g', { class: 'ring-now-needle', 'pointer-events': 'none' });

      nowGroup.appendChild(createSvgEl('line', {
        x1: innerPt.x.toFixed(2),
        y1: innerPt.y.toFixed(2),
        x2: outerPt.x.toFixed(2),
        y2: outerPt.y.toFixed(2),
        stroke: 'var(--text-primary)',
        'stroke-width': 2.2,
        'stroke-linecap': 'round'
      }));

      nowGroup.appendChild(createSvgEl('circle', {
        cx: outerPt.x.toFixed(2),
        cy: outerPt.y.toFixed(2),
        r: 4,
        fill: 'var(--text-primary)',
        stroke: 'var(--bg-surface)',
        'stroke-width': 1.5
      }));

      svg.appendChild(nowGroup);
    }

    // Clicking empty SVG background clears selection
    svg.onclick = () => {
      if (appState.selectedSegId != null) {
        clearSegmentSelection();
      }
    };
  }

  function renderCenterReadout(data) {
    const selected = findSegmentById(appState.selectedSegId);
    if (selected) {
      const meta = getStateMeta(selected.state);
      dom.centerDefault.classList.add('hidden');
      dom.centerSelected.classList.remove('hidden');

      dom.selectedStateBadge.textContent = meta.label;
      dom.selectedStateBadge.className = `center-state-tag ${meta.tagClass}`;
      dom.selectedTimeRange.textContent = `${formatTimeHHMM(selected.start)} – ${formatTimeHHMM(selected.end)}`;
      dom.selectedDuration.textContent = formatDurationMin(selected.duration_min);

      const vitalsParts = [];
      if (selected.avg_hr != null) vitalsParts.push(`Ø ${Math.round(selected.avg_hr)} BPM`);
      if (selected.min_spo2 != null) vitalsParts.push(`Min. ${Math.round(selected.min_spo2)}% SpO₂`);
      else if (selected.avg_spo2 != null) vitalsParts.push(`Ø ${Math.round(selected.avg_spo2)}% SpO₂`);
      dom.selectedVitals.textContent = vitalsParts.join(' · ') || 'Keine Vitalwerte';
      return;
    }

    dom.centerSelected.classList.add('hidden');
    dom.centerDefault.classList.remove('hidden');

    const summary = data.summary || {};
    dom.centerTotalSleep.textContent = formatDurationMin(summary.total_sleep_min);

    const wakeCount = summary.wake_count ?? (data.wake_events ? data.wake_events.length : 0);
    if (wakeCount === 0) {
      dom.centerWakeCount.textContent = 'Durchgeschlafen';
      dom.centerWakeCount.className = 'center-pill pill-calm';
    } else {
      dom.centerWakeCount.textContent = `${wakeCount}× wach`;
      dom.centerWakeCount.className = 'center-pill pill-awake';
    }

    dom.centerLongestStretch.textContent = `Längste Phase: ${formatDurationMin(summary.longest_stretch_min)}`;
  }

  function toggleSegmentSelection(segId) {
    if (String(appState.selectedSegId) === String(segId)) {
      clearSegmentSelection();
    } else {
      selectSegmentAndFocus(segId, { focusChart: false });
    }
  }

  function selectSegmentAndFocus(segId, { focusChart = false } = {}) {
    appState.selectedSegId = segId;
    if (focusChart) {
      appState.chartZoom = 'selected';
    }
    if (appState.windowData) {
      renderSleepCircle(appState.windowData);
      renderCenterReadout(appState.windowData);
      renderWakeEventsList(appState.windowData);
      updateZoomControlsUI();
      renderDetailCharts(appState.windowData);
    }
  }

  function clearSegmentSelection() {
    appState.selectedSegId = null;
    if (appState.chartZoom === 'selected') {
      appState.chartZoom = 'all';
    }
    if (appState.windowData) {
      renderSleepCircle(appState.windowData);
      renderCenterReadout(appState.windowData);
      renderWakeEventsList(appState.windowData);
      updateZoomControlsUI();
      renderDetailCharts(appState.windowData);
    }
  }

  // =========================================================================
  // Summary & Wake Events List
  // =========================================================================

  function renderSummary(data) {
    const s = data.summary || {};
    dom.kpiDeepSleep.textContent = formatDurationMin(s.deep_sleep_min);
    dom.kpiLightSleep.textContent = formatDurationMin(s.light_sleep_min);
    dom.kpiAvgHr.textContent = s.avg_hr != null ? `${Math.round(s.avg_hr)} BPM` : '--';
    dom.kpiMinSpo2.textContent = s.min_spo2 != null ? `${Math.round(s.min_spo2)} %` : '--';

    const deep = Math.max(0, Number(s.deep_sleep_min || 0));
    const light = Math.max(0, Number(s.light_sleep_min || 0));
    const awake = Math.max(0, Number(s.awake_min || 0));
    const offline = Math.max(0, Number(s.offline_min || 0));
    const total = deep + light + awake + offline;

    if (total > 0) {
      dom.barDeep.style.width = `${(deep / total) * 100}%`;
      dom.barLight.style.width = `${(light / total) * 100}%`;
      dom.barAwake.style.width = `${(awake / total) * 100}%`;
      dom.barOffline.style.width = `${(offline / total) * 100}%`;
    } else {
      dom.barDeep.style.width = '0%';
      dom.barLight.style.width = '0%';
      dom.barAwake.style.width = '0%';
      dom.barOffline.style.width = '0%';
    }
  }

  function renderWakeEventsList(data) {
    const wakes = data.wake_events || [];
    dom.wakeCountBadge.textContent = String(wakes.length);
    dom.wakeEventsList.innerHTML = '';

    if (wakes.length === 0) {
      const empty = document.createElement('div');
      empty.className = 'empty-state';
      empty.textContent = 'Durchgeschlafen – keine Wachphasen in diesem Zeitraum erkannt.';
      dom.wakeEventsList.appendChild(empty);
      return;
    }

    for (const w of wakes) {
      const isSelected = appState.selectedSegId != null && String(w.id) === String(appState.selectedSegId);
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = `wake-item${isSelected ? ' active' : ''}`;
      btn.setAttribute('role', 'listitem');

      const top = document.createElement('div');
      top.className = 'wake-item-top';

      const timeSpan = document.createElement('span');
      timeSpan.className = 'wake-item-time mono';
      timeSpan.textContent = `${formatTimeHHMM(w.start)} – ${formatTimeHHMM(w.end)}`;

      const durSpan = document.createElement('span');
      durSpan.className = 'wake-item-duration mono';
      durSpan.textContent = formatDurationMin(w.duration_min);

      top.appendChild(timeSpan);
      top.appendChild(durSpan);

      const meta = document.createElement('div');
      meta.className = 'wake-item-meta mono';
      const parts = [];
      if (w.avg_hr != null) parts.push(`Puls ${Math.round(w.avg_hr)}`);
      if (w.min_spo2 != null) parts.push(`SpO₂ ${Math.round(w.min_spo2)}%`);
      if (w.max_movement != null) parts.push(`Bewegung ${Math.round(w.max_movement)}`);
      meta.textContent = parts.join(' · ') || 'Wachphase erkannt';

      btn.appendChild(top);
      btn.appendChild(meta);

      btn.addEventListener('click', () => {
        if (String(appState.selectedSegId) === String(w.id)) {
          clearSegmentSelection();
        } else {
          selectSegmentAndFocus(w.id, { focusChart: true });
        }
      });

      dom.wakeEventsList.appendChild(btn);
    }
  }

  // =========================================================================
  // Detail Curves (Interactive Multi-Track SVG Charts)
  // =========================================================================

  function updateZoomControlsUI() {
    const hasSelected = findSegmentById(appState.selectedSegId) != null;
    dom.zoomSelectedBtn.disabled = !hasSelected;
    if (!hasSelected && appState.chartZoom === 'selected') {
      appState.chartZoom = 'all';
    }

    dom.chartZoomControls.querySelectorAll('.segmented-btn').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.zoom === appState.chartZoom);
    });
  }

  function computeChartBounds(data) {
    const totalMin = (data.window_hours || 15) * 60;
    const series = data.timeseries || [];

    if (appState.chartZoom === 'selected') {
      const sel = findSegmentById(appState.selectedSegId);
      if (sel) {
        const pad = 35;
        let start = Math.max(0, Number(sel.start_offset_min ?? 0) - pad);
        let end = Math.min(totalMin, Number(sel.end_offset_min ?? start + 15) + pad);
        if (end - start < 40) {
          const center = (start + end) / 2;
          start = Math.max(0, center - 20);
          end = Math.min(totalMin, center + 20);
        }
        return { start, end };
      }
    }

    if (appState.chartZoom === 'recent3h') {
      let end = totalMin;
      if (data.now_offset_min != null && data.now_offset_min > 0 && data.now_offset_min <= totalMin) {
        end = data.now_offset_min;
      } else if (series.length > 0) {
        end = Number(series[series.length - 1].offset_min ?? totalMin);
      }
      const start = Math.max(0, end - 180);
      return { start, end: Math.max(start + 30, end) };
    }

    return { start: 0, end: totalMin };
  }

  function renderDetailCharts(data) {
    const bounds = computeChartBounds(data);
    appState.chartBounds = bounds;

    const series = (data.timeseries || []).filter(
      (pt) => pt.offset_min >= bounds.start && pt.offset_min <= bounds.end
    );
    const wakeEvents = data.wake_events || [];

    // Compute dynamic Y ranges
    const hrVals = series.map((p) => p.hr).filter((v) => v != null && v > 0);
    const hrMin = hrVals.length ? Math.max(60, Math.floor((Math.min(...hrVals) - 8) / 10) * 10) : 90;
    const hrMax = hrVals.length ? Math.min(210, Math.ceil((Math.max(...hrVals) + 8) / 10) * 10) : 170;
    dom.trackHrRange.textContent = hrVals.length ? `${hrMin}–${hrMax} BPM` : 'BPM';

    const spo2Vals = series.map((p) => p.spo2).filter((v) => v != null && v > 0);
    const spo2Min = spo2Vals.length ? Math.max(75, Math.min(90, Math.floor(Math.min(...spo2Vals) - 2))) : 90;
    const spo2Max = 100;
    dom.trackSpo2Range.textContent = spo2Vals.length ? `${spo2Min}–${spo2Max} %` : '%';

    const moveVals = series.map((p) => p.movement).filter((v) => v != null);
    const moveMax = moveVals.length ? Math.max(40, Math.ceil(Math.max(...moveVals) / 10) * 10) : 100;
    dom.trackMoveRange.textContent = `0–${moveMax}`;

    drawLineTrack(dom.chartHrSvg, {
      series,
      wakeEvents,
      bounds,
      key: 'hr',
      yMin: hrMin,
      yMax: hrMax,
      stroke: 'var(--chart-hr)',
      fill: 'var(--chart-hr-fill)',
      height: 100
    });

    drawLineTrack(dom.chartSpo2Svg, {
      series,
      wakeEvents,
      bounds,
      key: 'spo2',
      yMin: spo2Min,
      yMax: spo2Max,
      stroke: 'var(--chart-spo2)',
      fill: 'var(--chart-spo2-fill)',
      refLineY: 95,
      height: 100
    });

    drawBarTrack(dom.chartMoveSvg, {
      series,
      wakeEvents,
      bounds,
      key: 'movement',
      yMax: moveMax,
      fill: 'var(--chart-move)',
      height: 76
    });

    renderChartTimeAxis(bounds, data);
    renderScrubOverlay();
  }

  function drawWakeBands(svg, wakeEvents, bounds, width, height) {
    const span = Math.max(1, bounds.end - bounds.start);
    for (const w of wakeEvents) {
      const s = Math.max(bounds.start, Number(w.start_offset_min ?? 0));
      const e = Math.min(bounds.end, Number(w.end_offset_min ?? s));
      if (e <= s) continue;
      const x = ((s - bounds.start) / span) * width;
      const wPx = Math.max(2, ((e - s) / span) * width);
      svg.appendChild(createSvgEl('rect', {
        x: x.toFixed(2),
        y: 0,
        width: wPx.toFixed(2),
        height,
        fill: 'var(--chart-wake-band)'
      }));
    }
  }

  function drawLineTrack(svg, cfg) {
    const W = 600;
    const H = cfg.height;
    const padY = 8;
    const span = Math.max(1, cfg.bounds.end - cfg.bounds.start);
    const ySpan = Math.max(1, cfg.yMax - cfg.yMin);

    svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
    svg.innerHTML = '';

    // Horizontal gridlines
    for (let i = 1; i <= 3; i++) {
      const gy = (H / 4) * i;
      svg.appendChild(createSvgEl('line', {
        x1: 0,
        y1: gy,
        x2: W,
        y2: gy,
        stroke: 'var(--chart-grid)',
        'stroke-width': 1
      }));
    }

    // Wake phase amber bands
    drawWakeBands(svg, cfg.wakeEvents, cfg.bounds, W, H);

    // Optional reference line (e.g. 95% SpO2)
    if (cfg.refLineY != null && cfg.refLineY > cfg.yMin && cfg.refLineY < cfg.yMax) {
      const ry = padY + (1 - (cfg.refLineY - cfg.yMin) / ySpan) * (H - padY * 2);
      svg.appendChild(createSvgEl('line', {
        x1: 0,
        y1: ry.toFixed(1),
        x2: W,
        y2: ry.toFixed(1),
        stroke: 'var(--chart-spo2)',
        'stroke-width': 1,
        'stroke-dasharray': '4 4',
        opacity: 0.45
      }));
    }

    // Build contiguous polyline chunks (splitting on gaps > 10 min or null values)
    const chunks = [];
    let current = [];
    let lastMin = null;

    for (const pt of cfg.series) {
      const val = pt[cfg.key];
      if (val == null || val <= 0 || pt.state === 'offline') {
        if (current.length) {
          chunks.push(current);
          current = [];
        }
        lastMin = null;
        continue;
      }
      if (lastMin != null && pt.offset_min - lastMin > 10) {
        if (current.length) chunks.push(current);
        current = [];
      }
      const x = ((pt.offset_min - cfg.bounds.start) / span) * W;
      const clamped = Math.max(cfg.yMin, Math.min(cfg.yMax, val));
      const y = padY + (1 - (clamped - cfg.yMin) / ySpan) * (H - padY * 2);
      current.push({ x, y });
      lastMin = pt.offset_min;
    }
    if (current.length) chunks.push(current);

    for (const chunk of chunks) {
      if (chunk.length === 1) {
        svg.appendChild(createSvgEl('circle', {
          cx: chunk[0].x.toFixed(1),
          cy: chunk[0].y.toFixed(1),
          r: 2.2,
          fill: cfg.stroke
        }));
        continue;
      }

      const linePts = chunk.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ');
      const areaD = `M ${chunk[0].x.toFixed(1)} ${H} L ${chunk.map((p) => `${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(' L ')} L ${chunk[chunk.length - 1].x.toFixed(1)} ${H} Z`;

      svg.appendChild(createSvgEl('path', {
        d: areaD,
        fill: cfg.fill
      }));

      svg.appendChild(createSvgEl('polyline', {
        points: linePts,
        fill: 'none',
        stroke: cfg.stroke,
        'stroke-width': 2,
        'stroke-linejoin': 'round',
        'stroke-linecap': 'round'
      }));
    }

    // Scrubber layer placeholder
    svg.appendChild(createSvgEl('g', { class: 'scrub-layer' }));
  }

  function drawBarTrack(svg, cfg) {
    const W = 600;
    const H = cfg.height;
    const padTop = 6;
    const span = Math.max(1, cfg.bounds.end - cfg.bounds.start);

    svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
    svg.innerHTML = '';

    // Gridline
    svg.appendChild(createSvgEl('line', {
      x1: 0,
      y1: H / 2,
      x2: W,
      y2: H / 2,
      stroke: 'var(--chart-grid)',
      'stroke-width': 1
    }));

    drawWakeBands(svg, cfg.wakeEvents, cfg.bounds, W, H);

    const barW = Math.max(1.8, Math.min(6, (W / Math.max(20, cfg.series.length)) * 0.72));
    for (const pt of cfg.series) {
      const val = pt[cfg.key];
      if (val == null || val <= 0 || pt.state === 'offline') continue;
      const x = ((pt.offset_min - cfg.bounds.start) / span) * W;
      const ratio = Math.min(1, val / cfg.yMax);
      const barH = Math.max(2, ratio * (H - padTop));
      svg.appendChild(createSvgEl('rect', {
        x: (x - barW / 2).toFixed(1),
        y: (H - barH).toFixed(1),
        width: barW.toFixed(1),
        height: barH.toFixed(1),
        rx: 1,
        fill: cfg.fill,
        opacity: pt.state === 'awake' ? 0.95 : 0.65
      }));
    }

    svg.appendChild(createSvgEl('g', { class: 'scrub-layer' }));
  }

  function renderChartTimeAxis(bounds, data) {
    dom.chartTimeAxis.innerHTML = '';
    const ticks = 5;
    for (let i = 0; i <= ticks; i++) {
      const offset = bounds.start + ((bounds.end - bounds.start) * i) / ticks;
      const span = document.createElement('span');
      span.textContent = formatOffsetAsClock(offset, data);
      dom.chartTimeAxis.appendChild(span);
    }
  }

  function findNearestPoint(series, targetMin) {
    if (!series || series.length === 0) return null;
    let lo = 0;
    let hi = series.length - 1;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (series[mid].offset_min < targetMin) lo = mid + 1;
      else hi = mid;
    }
    if (lo > 0 && Math.abs(series[lo - 1].offset_min - targetMin) < Math.abs(series[lo].offset_min - targetMin)) {
      return series[lo - 1];
    }
    return series[lo];
  }

  function renderScrubOverlay() {
    const data = appState.windowData;
    const svgs = [dom.chartHrSvg, dom.chartSpo2Svg, dom.chartMoveSvg];

    for (const svg of svgs) {
      const layer = svg.querySelector('.scrub-layer');
      if (layer) layer.innerHTML = '';
    }

    if (!data || appState.scrubOffsetMin == null) {
      dom.chartReadout.innerHTML = '<span class="readout-placeholder">Kurve antippen oder fahren für genaue Minutenwerte</span>';
      return;
    }

    const { start, end } = appState.chartBounds;
    const span = Math.max(1, end - start);
    const pt = findNearestPoint(data.timeseries || [], appState.scrubOffsetMin);

    const activeOffset = pt ? pt.offset_min : appState.scrubOffsetMin;
    if (activeOffset < start || activeOffset > end) return;

    const x = ((activeOffset - start) / span) * 600;

    for (const svg of svgs) {
      const layer = svg.querySelector('.scrub-layer');
      if (!layer) continue;
      const vb = svg.getAttribute('viewBox');
      const h = vb ? Number(vb.split(' ')[3]) : 100;
      layer.appendChild(createSvgEl('line', {
        x1: x.toFixed(1),
        y1: 0,
        x2: x.toFixed(1),
        y2: h,
        stroke: 'var(--chart-cursor)',
        'stroke-width': 1.4
      }));
    }

    if (!pt) {
      dom.chartReadout.innerHTML = `<span class="mono">${formatOffsetAsClock(activeOffset, data)} Uhr</span><span class="readout-placeholder">Keine Messwerte</span>`;
      return;
    }

    const meta = getStateMeta(pt.state);
    const timeTxt = pt.t ? formatTimeHHMM(pt.t) : formatOffsetAsClock(pt.offset_min, data);
    const hrTxt = pt.hr != null ? `${Math.round(pt.hr)} BPM` : '--';
    const spo2Txt = pt.spo2 != null ? `${Math.round(pt.spo2)} %` : '--';
    const moveTxt = pt.movement != null ? `${Math.round(pt.movement)}` : '--';

    dom.chartReadout.innerHTML = `
      <div class="readout-items">
        <strong class="mono">${timeTxt} Uhr</strong>
        <span class="center-state-tag ${meta.tagClass}">${meta.label}</span>
      </div>
      <div class="readout-items mono">
        <span class="readout-kv">Puls <strong>${hrTxt}</strong></span>
        <span class="readout-kv">SpO₂ <strong>${spo2Txt}</strong></span>
        <span class="readout-kv">Bewegung <strong>${moveTxt}</strong></span>
      </div>
    `;
  }

  function handleChartPointer(ev, svgEl) {
    if (!appState.windowData) return;
    const rect = svgEl.getBoundingClientRect();
    if (!rect.width) return;
    const clientX = ev.touches ? ev.touches[0].clientX : ev.clientX;
    const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
    const { start, end } = appState.chartBounds;
    appState.scrubOffsetMin = start + ratio * (end - start);
    renderScrubOverlay();
  }

  function bindChartScrubbing() {
    const svgs = [dom.chartHrSvg, dom.chartSpo2Svg, dom.chartMoveSvg];
    for (const svg of svgs) {
      svg.addEventListener('pointermove', (ev) => {
        if (ev.pointerType === 'mouse' || ev.buttons > 0) {
          handleChartPointer(ev, svg);
        }
      });
      svg.addEventListener('pointerdown', (ev) => {
        handleChartPointer(ev, svg);
      });
      svg.addEventListener('touchstart', (ev) => {
        handleChartPointer(ev, svg);
      }, { passive: true });
      svg.addEventListener('touchmove', (ev) => {
        handleChartPointer(ev, svg);
      }, { passive: true });
    }

    dom.chartsStage.addEventListener('pointerleave', (ev) => {
      if (ev.pointerType === 'mouse') {
        appState.scrubOffsetMin = null;
        renderScrubOverlay();
      }
    });
  }

  // =========================================================================
  // Settings Modal
  // =========================================================================

  function setSettingsSourceUI(isDemo) {
    dom.settingsModeSwitch.querySelectorAll('.segmented-btn').forEach((btn) => {
      const active = (isDemo && btn.dataset.source === 'demo') || (!isDemo && btn.dataset.source === 'live');
      btn.classList.toggle('active', active);
    });
    dom.liveAccountFields.classList.toggle('hidden', isDemo);
    dom.demoActionsSection.classList.toggle('hidden', !isDemo);
  }

  function showSettingsStatus(message, isError = false) {
    dom.settingsStatus.textContent = message;
    dom.settingsStatus.className = `settings-status ${isError ? 'is-error' : 'is-ok'}`;
    dom.settingsStatus.classList.remove('hidden');
  }

  function hideSettingsStatus() {
    dom.settingsStatus.classList.add('hidden');
  }

  async function openSettingsModal() {
    hideSettingsStatus();
    dom.settingsModal.classList.remove('hidden');
    dom.settingPassword.value = '';

    try {
      const s = await apiFetch('/api/settings');
      appState.settings = s;
      const isDemo = s.demo_mode !== false;
      setSettingsSourceUI(isDemo);

      dom.settingEmail.value = s.owlet_email ?? s.email ?? '';
      const regionVal = (s.owlet_region ?? s.region ?? 'europe').toLowerCase();
      dom.settingRegion.value = regionVal === 'world' ? 'world' : 'europe';
      dom.settingPollInterval.value = s.poll_interval_sec ?? 15;
      dom.settingNightStart.value = s.night_start_hour ?? 18;
      dom.settingNightEnd.value = s.night_end_hour ?? 9;
    } catch (err) {
      showSettingsStatus(`Einstellungen konnten nicht geladen werden: ${err.message}`, true);
    }
  }

  function closeSettingsModal() {
    dom.settingsModal.classList.add('hidden');
  }

  async function handleSaveSettings(ev) {
    ev.preventDefault();
    hideSettingsStatus();

    const activeSourceBtn = dom.settingsModeSwitch.querySelector('.segmented-btn.active');
    const isDemo = !activeSourceBtn || activeSourceBtn.dataset.source === 'demo';

    const payload = {
      demo_mode: isDemo,
      owlet_email: dom.settingEmail.value.trim(),
      owlet_region: dom.settingRegion.value,
      poll_interval_sec: Math.max(5, Math.min(300, Number(dom.settingPollInterval.value) || 15)),
      night_start_hour: Math.max(12, Math.min(23, Number(dom.settingNightStart.value) || 18)),
      night_end_hour: Math.max(4, Math.min(13, Number(dom.settingNightEnd.value) || 9))
    };

    const rawPass = dom.settingPassword.value;
    if (rawPass && rawPass.trim().length > 0) {
      payload.owlet_password = rawPass;
    }

    dom.saveSettingsBtn.disabled = true;
    try {
      const saved = await apiFetch('/api/settings', {
        method: 'POST',
        body: JSON.stringify(payload)
      });
      updateNightModeButtonLabel(payload.night_start_hour, payload.night_end_hour);
      await Promise.all([fetchLive(), fetchDays(), fetchWindow()]);

      if (saved && saved.connection_test && saved.connection_test.ok === false) {
        const msg = saved.connection_test.message || saved.connection_test.error || 'Owlet-Verbindung fehlgeschlagen.';
        showSettingsStatus(`Gespeichert, aber Verbindung fehlgeschlagen: ${msg}`, true);
      } else {
        showSettingsStatus('Einstellungen gespeichert.', false);
        setTimeout(() => {
          closeSettingsModal();
        }, 500);
      }
    } catch (err) {
      showSettingsStatus(`Speichern fehlgeschlagen: ${err.message}`, true);
    } finally {
      dom.saveSettingsBtn.disabled = false;
    }
  }

  async function handleResetDemo() {
    hideSettingsStatus();
    dom.resetDemoBtn.disabled = true;
    dom.resetDemoBtn.textContent = 'Erzeuge Demo-Daten…';
    try {
      await apiFetch('/api/demo/reset', { method: 'POST' });
      appState.date = null;
      appState.selectedSegId = null;
      await Promise.all([fetchLive(), fetchDays(), fetchWindow()]);
      showSettingsStatus('Neue Demo-Daten wurden erzeugt.', false);
    } catch (err) {
      showSettingsStatus(`Fehler beim Zurücksetzen: ${err.message}`, true);
    } finally {
      dom.resetDemoBtn.disabled = false;
      dom.resetDemoBtn.textContent = 'Neue Demo-Daten erzeugen';
    }
  }

  // =========================================================================
  // Event Wiring & App Bootstrap
  // =========================================================================

  function bindEvents() {
    dom.themeToggle.addEventListener('click', () => {
      const next = dom.html.dataset.theme === 'light' ? 'dark' : 'light';
      applyTheme(next);
    });

    dom.refreshBtn.addEventListener('click', async () => {
      dom.refreshBtn.classList.add('spinning');
      try {
        await Promise.all([fetchLive(), fetchDays(), fetchWindow({ preserveSelection: true })]);
      } finally {
        setTimeout(() => dom.refreshBtn.classList.remove('spinning'), 350);
      }
    });

    dom.settingsBtn.addEventListener('click', openSettingsModal);
    dom.demoBadge.addEventListener('click', openSettingsModal);
    dom.closeSettingsBtn.addEventListener('click', closeSettingsModal);
    dom.cancelSettingsBtn.addEventListener('click', closeSettingsModal);
    dom.settingsModal.addEventListener('click', (ev) => {
      if (ev.target === dom.settingsModal) closeSettingsModal();
    });

    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape') {
        if (!dom.settingsModal.classList.contains('hidden')) closeSettingsModal();
        if (!dom.dayPickerPopover.classList.contains('hidden')) dom.dayPickerPopover.classList.add('hidden');
      }
    });

    dom.settingsModeSwitch.addEventListener('click', (ev) => {
      const btn = ev.target.closest('.segmented-btn');
      if (!btn) return;
      setSettingsSourceUI(btn.dataset.source === 'demo');
    });

    dom.settingsForm.addEventListener('submit', handleSaveSettings);
    dom.resetDemoBtn.addEventListener('click', handleResetDemo);

    // Mode switch (Nacht / 24h-Tag)
    dom.modeSwitch.addEventListener('click', (ev) => {
      const btn = ev.target.closest('.segmented-btn');
      if (!btn || !btn.dataset.mode || btn.dataset.mode === appState.mode) return;
      appState.mode = btn.dataset.mode;
      appState.date = null;
      appState.selectedSegId = null;
      appState.chartZoom = 'all';
      appState.scrubOffsetMin = null;

      dom.modeSwitch.querySelectorAll('.segmented-btn').forEach((b) => {
        const active = b.dataset.mode === appState.mode;
        b.classList.toggle('active', active);
        b.setAttribute('aria-selected', active ? 'true' : 'false');
      });

      dom.dayPickerPopover.classList.add('hidden');
      fetchDays();
      fetchWindow();
    });

    // Date navigation
    dom.prevDayBtn.addEventListener('click', () => navigateDay(-1));
    dom.nextDayBtn.addEventListener('click', () => navigateDay(1));
    dom.todayBtn.addEventListener('click', () => selectDate(null));

    dom.dateLabelBtn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      dom.dayPickerPopover.classList.toggle('hidden');
    });

    document.addEventListener('click', (ev) => {
      if (!dom.dayPickerPopover.classList.contains('hidden') &&
          !dom.dayPickerPopover.contains(ev.target) &&
          !dom.dateLabelBtn.contains(ev.target)) {
        dom.dayPickerPopover.classList.add('hidden');
      }
    });

    // Clear circle selection
    dom.clearSelectionBtn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      clearSegmentSelection();
    });

    // Chart zoom segmented switch
    dom.chartZoomControls.addEventListener('click', (ev) => {
      const btn = ev.target.closest('.segmented-btn');
      if (!btn || btn.disabled || !btn.dataset.zoom) return;
      appState.chartZoom = btn.dataset.zoom;
      appState.scrubOffsetMin = null;
      updateZoomControlsUI();
      if (appState.windowData) {
        renderDetailCharts(appState.windowData);
      }
    });

    bindChartScrubbing();
  }

  function registerServiceWorker() {
    if ('serviceWorker' in navigator) {
      window.addEventListener('load', () => {
        navigator.serviceWorker.register('./sw.js').catch(() => {
          // Non-critical if SW registration fails on HTTP non-localhost LAN IP
        });
      });
    }
  }

  async function init() {
    initTheme();
    bindEvents();
    registerServiceWorker();

    await Promise.all([fetchLive(), fetchDays(), fetchWindow()]);

    // Poll /api/live every 5 seconds
    appState.liveTimer = setInterval(fetchLive, 5000);

    // Gently refresh window every 60 seconds when viewing the latest date
    appState.windowTimer = setInterval(() => {
      const sorted = [...appState.days].sort((a, b) => b.date.localeCompare(a.date));
      const latestDate = sorted.length ? sorted[0].date : null;
      if (!appState.date || (latestDate && appState.date === latestDate)) {
        fetchWindow({ preserveSelection: true });
      }
    }, 60000);
  }

  init();
})();
