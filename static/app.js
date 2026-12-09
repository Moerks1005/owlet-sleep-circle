(() => {
  'use strict';

  const SVG_NS = 'http://www.w3.org/2000/svg';

  const NO_SOCK_WAKE_NOTE = 'Socke nicht angelegt – keine weiteren Daten verfügbar';

  const STATE_META = {
    deep: { label: 'Tiefschlaf', colorVar: 'var(--state-deep-hi)', tagClass: 'tag-deep' },
    light: { label: 'Leichter Schlaf', colorVar: 'var(--state-light-hi)', tagClass: 'tag-light' },
    awake: { label: 'Wachphase', colorVar: 'var(--state-awake-hi)', tagClass: 'tag-awake' },
    awake_nosock: { label: 'Wach (ohne Socke)', colorVar: 'var(--state-awake-nosock-hi)', tagClass: 'tag-awake-nosock' },
    offline: { label: 'Socke aus', colorVar: 'var(--state-offline)', tagClass: 'tag-offline' }
  };

  const MONTHS_DE = ['Jan.', 'Feb.', 'März', 'Apr.', 'Mai', 'Juni', 'Juli', 'Aug.', 'Sep.', 'Okt.', 'Nov.', 'Dez.'];
  const WEEKDAYS_DE = ['So.', 'Mo.', 'Di.', 'Mi.', 'Do.', 'Fr.', 'Sa.'];

  const appState = {
    activeTab: 'circle',    // 'circle' | 'dayplan' | 'phases' | 'charts'
    mode: 'night',          // 'night' | 'day24'
    date: null,             // YYYY-MM-DD or null for latest
    days: [],               // [{date, label, total_sleep_min, wake_count}]
    windowData: null,       // response from /api/window
    liveData: null,         // response from /api/live
    predictions: null,      // response from /api/predictions
    settings: null,         // response from /api/settings
    selectedSegId: null,    // id of selected segment (or wake event id)
    selectedPrediction: null, // {type: 'nap'|'bedtime', ...}
    ignoredWakesExpanded: false,
    editingNap: null,       // nap object when editing in Nap Modal
    editingPhase: null,     // segment object when editing in Phase Edit Modal
    llmDays: 14,            // selected days for LLM export
    llmIncludeNotes: true,  // whether to include manual nap notes in LLM export
    llmExportData: null,    // cached response from /api/export/llm
    llmTab: 'export',       // 'export' | 'import'
    aiProfile: null,        // response from /api/ai-profile
    chartZoom: 'all',       // 'all' | 'selected' | 'recent3h'
    scrubOffsetMin: null,   // active scrubber X position in minutes
    chartBounds: { start: 0, end: 900 },
    liveTimer: null,
    windowTimer: null,
    napTickTimer: null,
    isLoadingWindow: false,
    windowCache: new Map(), // `${mode}:${date}` -> { ts, data }
    windowAbortCtrl: null,
    predAbortCtrl: null,
    daysAbortCtrl: null,
    dirtyTabs: { phases: false, charts: false },
    lastLiveState: null,
    confirmedPendingEnd: null
  };

  // =========================================================================
  // DOM References
  // =========================================================================

  const dom = {
    html: document.documentElement,
    metaThemeColor: document.getElementById('meta-theme-color'),
    demoBadge: document.getElementById('demo-badge'),
    connectionBadge: document.getElementById('connection-badge'),
    llmExportBtn: document.getElementById('llm-export-btn'),
    refreshBtn: document.getElementById('refresh-btn'),
    themeToggle: document.getElementById('theme-toggle'),
    iconSun: document.getElementById('icon-sun'),
    iconMoon: document.getElementById('icon-moon'),
    settingsBtn: document.getElementById('settings-btn'),

    bottomNav: document.getElementById('bottom-nav'),
    tabPanels: document.querySelectorAll('[data-tab-panel]'),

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
    centerDismissWakeBtn: document.getElementById('center-dismiss-wake-btn'),
    centerMarkAwakeBtn: document.getElementById('center-mark-awake-btn'),
    centerPartialEditBtn: document.getElementById('center-partial-edit-btn'),
    centerSetNightStartBtn: document.getElementById('center-set-night-start-btn'),
    centerSetNightEndBtn: document.getElementById('center-set-night-end-btn'),
    centerEditNapBtn: document.getElementById('center-edit-nap-btn'),
    clearSelectionBtn: document.getElementById('clear-selection-btn'),
    legendPredict: document.getElementById('legend-predict'),
    nightBoundaryWrap: document.getElementById('night-boundary-wrap'),
    nightBoundaryToggle: document.getElementById('night-boundary-toggle'),
    nightBoundarySummary: document.getElementById('night-boundary-summary'),
    nightBoundaryMenu: document.getElementById('night-boundary-menu'),
    nbResetStartBtn: document.getElementById('nb-reset-start-btn'),
    nbResetEndBtn: document.getElementById('nb-reset-end-btn'),
    nbStartChips: document.getElementById('nb-start-chips'),
    nbEndChips: document.getElementById('nb-end-chips'),
    circleQuickStrip: document.getElementById('circle-quick-strip'),

    dayplanCard: document.getElementById('dayplan-card'),
    dayplanSourceMeta: document.getElementById('dayplan-source-meta'),
    dayplanWakeBadge: document.getElementById('dayplan-wake-badge'),
    napTimerBtn: document.getElementById('nap-timer-btn'),
    napTimerLabel: document.getElementById('nap-timer-label'),
    addNapBtn: document.getElementById('add-nap-btn'),
    recalculatePredictionsBtn: document.getElementById('recalculate-predictions-btn'),
    dayplanAiBanner: document.getElementById('dayplan-ai-banner'),
    dayplanCycleBanner: document.getElementById('dayplan-cycle-banner'),
    dayplanTimeline: document.getElementById('dayplan-timeline'),
    dayplanLlmBtn: document.getElementById('dayplan-llm-btn'),

    summaryWindowRange: document.getElementById('summary-window-range'),
    kpiDeepSleep: document.getElementById('kpi-deep-sleep'),
    kpiLightSleep: document.getElementById('kpi-light-sleep'),
    kpiAvgHr: document.getElementById('kpi-avg-hr'),
    kpiMinSpo2: document.getElementById('kpi-min-spo2'),
    barDeep: document.getElementById('bar-deep'),
    barLight: document.getElementById('bar-light'),
    barAwake: document.getElementById('bar-awake'),
    barAwakeNosock: document.getElementById('bar-awake-nosock'),
    barOffline: document.getElementById('bar-offline'),

    cycleSampleMeta: document.getElementById('cycle-sample-meta'),
    cycleAvgDeep: document.getElementById('cycle-avg-deep'),
    cycleAvgLight: document.getElementById('cycle-avg-light'),
    cycleAvgTotal: document.getElementById('cycle-avg-total'),
    cycleTransitions: document.getElementById('cycle-transitions'),
    cycleLiveBox: document.getElementById('cycle-live-box'),

    wakeCountBadge: document.getElementById('wake-count-badge'),
    wakeEventsList: document.getElementById('wake-events-list'),
    ignoredWakesSection: document.getElementById('ignored-wakes-section'),
    ignoredWakesToggle: document.getElementById('ignored-wakes-toggle'),
    ignoredWakesSummary: document.getElementById('ignored-wakes-summary'),
    ignoredWakesList: document.getElementById('ignored-wakes-list'),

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
    settingBirthdate: document.getElementById('setting-birthdate'),
    settingWakeSensitivity: document.getElementById('setting-wake-sensitivity'),
    settingWakeMinDur: document.getElementById('setting-wake-min-dur'),
    settingNightStart: document.getElementById('setting-night-start'),
    settingNightEnd: document.getElementById('setting-night-end'),
    resetDemoBtn: document.getElementById('reset-demo-btn'),
    clearDemoBtn: document.getElementById('clear-demo-btn'),
    saveSettingsBtn: document.getElementById('save-settings-btn'),
    settingsStatus: document.getElementById('settings-status'),

    napModal: document.getElementById('nap-modal'),
    napModalTitle: document.getElementById('nap-modal-title'),
    closeNapBtn: document.getElementById('close-nap-btn'),
    napForm: document.getElementById('nap-form'),
    napDate: document.getElementById('nap-date'),
    napStart: document.getElementById('nap-start'),
    napEnd: document.getElementById('nap-end'),
    napNote: document.getElementById('nap-note'),
    napQuickChips: document.getElementById('nap-quick-chips'),
    napModalStatus: document.getElementById('nap-modal-status'),
    deleteNapBtn: document.getElementById('delete-nap-btn'),
    cancelNapBtn: document.getElementById('cancel-nap-btn'),
    saveNapBtn: document.getElementById('save-nap-btn'),

    phaseEditModal: document.getElementById('phase-edit-modal'),
    closePhaseEditBtn: document.getElementById('close-phase-edit-btn'),
    cancelPhaseEditBtn: document.getElementById('cancel-phase-edit-btn'),
    phaseEditForm: document.getElementById('phase-edit-form'),
    phaseEditContext: document.getElementById('phase-edit-context'),
    phaseTargetSwitch: document.getElementById('phase-target-switch'),
    phaseEditStart: document.getElementById('phase-edit-start'),
    phaseEditEnd: document.getElementById('phase-edit-end'),
    phaseEditStatus: document.getElementById('phase-edit-status'),
    savePhaseEditBtn: document.getElementById('save-phase-edit-btn'),

    llmModal: document.getElementById('llm-modal'),
    closeLlmBtn: document.getElementById('close-llm-btn'),
    llmTabSwitch: document.getElementById('llm-tab-switch'),
    llmPanelExport: document.getElementById('llm-panel-export'),
    llmPanelImport: document.getElementById('llm-panel-import'),
    llmDaysSwitch: document.getElementById('llm-days-switch'),
    llmIncludeNotes: document.getElementById('llm-include-notes'),
    llmStatsBar: document.getElementById('llm-stats-bar'),
    llmPreviewText: document.getElementById('llm-preview-text'),
    llmModalStatus: document.getElementById('llm-modal-status'),
    llmCopyBtn: document.getElementById('llm-copy-btn'),
    llmOpenGeminiBtn: document.getElementById('llm-open-gemini-btn'),
    llmOpenClaudeBtn: document.getElementById('llm-open-claude-btn'),
    llmDownloadTxtBtn: document.getElementById('llm-download-txt-btn'),
    llmDownloadJsonBtn: document.getElementById('llm-download-json-btn'),
    aiProfileActiveCard: document.getElementById('ai-profile-active-card'),
    aiImportInput: document.getElementById('ai-import-input'),
    aiImportPreview: document.getElementById('ai-import-preview'),
    aiPreviewBtn: document.getElementById('ai-preview-btn'),
    aiApplyBtn: document.getElementById('ai-apply-btn')
  };

  // =========================================================================
  // Formatting & Utility Helpers
  // =========================================================================

  function pad2(n) {
    return String(Math.floor(Math.abs(n))).padStart(2, '0');
  }

  function escapeHtml(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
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

  function isNoSockWake(seg) {
    return Boolean(seg && seg.state === 'awake' && seg.sock_worn === false);
  }

  function getSegmentMeta(seg) {
    if (!seg) return STATE_META.offline;
    if (isNoSockWake(seg)) return STATE_META.awake_nosock;
    return getStateMeta(seg.state);
  }

  function inferWakePeriod(isoStr) {
    if (!isoStr) return 'night';
    const d = new Date(isoStr);
    if (Number.isNaN(d.getTime())) return 'night';
    const h = d.getHours();
    return (h >= 18 || h < 8) ? 'night' : 'day';
  }

  function getWakePeriod(item) {
    if (item && (item.wake_period === 'night' || item.wake_period === 'day')) {
      return item.wake_period;
    }
    return inferWakePeriod(item && item.start);
  }

  function getWakePeriodLabel(period) {
    return period === 'day' ? 'Wach am Tag' : 'Nächtliches Aufwachen';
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

  function formatDateIso(dt) {
    return `${dt.getFullYear()}-${pad2(dt.getMonth() + 1)}-${pad2(dt.getDate())}`;
  }

  function formatIsoLocal(dt) {
    return `${formatDateIso(dt)}T${pad2(dt.getHours())}:${pad2(dt.getMinutes())}:${pad2(dt.getSeconds())}`;
  }

  function formatCountdown(targetIso, allowOverdue = false) {
    if (!targetIso) return '';
    const t = new Date(targetIso).getTime();
    if (Number.isNaN(t)) return '';
    const diffMin = Math.round((t - Date.now()) / 60000);
    if (diffMin < -5) {
      return allowOverdue ? `überfällig (+${Math.abs(diffMin)} Min.)` : '';
    }
    if (diffMin <= 5) return 'jetzt fällig';
    return `in ${formatDurationMin(diffMin)}`;
  }

  function extractBedtimeInfo(pred) {
    if (!pred || !pred.predicted_bedtime) return null;
    const bt = pred.predicted_bedtime;
    if (typeof bt === 'string') {
      const d = new Date(bt);
      if (Number.isNaN(d.getTime())) return null;
      return { time: bt, offset_min: d.getHours() * 60 + d.getMinutes() };
    }
    const time = bt.time || bt.start || bt.iso || null;
    let offsetMin = bt.offset_min ?? bt.start_offset_min ?? null;
    if (offsetMin == null && time) {
      const d = new Date(time);
      if (!Number.isNaN(d.getTime())) {
        offsetMin = d.getHours() * 60 + d.getMinutes();
      }
    }
    return time ? { ...bt, time, offset_min: offsetMin } : null;
  }

  function getPredictionDate() {
    if (appState.mode === 'day24' && appState.date) {
      return appState.date;
    }
    return formatDateIso(new Date());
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

    // If live sleep state transitioned (e.g. sleep -> awake), refresh predictions gently
    if (appState.lastLiveState !== null && appState.lastLiveState !== state) {
      appState.confirmedPendingEnd = null;
      fetchPredictions();
    } else if (
      state === 'awake' &&
      appState.predictions &&
      appState.predictions.pending_sock_nap &&
      Number(data.state_duration_sec || 0) >= 600 &&
      appState.confirmedPendingEnd !== appState.predictions.pending_sock_nap.end
    ) {
      // Permanent wake-up (>= 10 min awake): trigger automatic recalculation immediately
      appState.confirmedPendingEnd = appState.predictions.pending_sock_nap.end;
      refreshAfterMutation({ preserveSelection: true });
    }
    appState.lastLiveState = state;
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
  // Days & Window Data Loading (with Client Cache & AbortController)
  // =========================================================================

  function clearClientCaches() {
    appState.windowCache.clear();
  }

  function updateNightModeButtonLabel(startHour, endHour) {
    const btn = dom.modeSwitch.querySelector('[data-mode="night"] .mode-sub');
    if (btn && startHour != null && endHour != null) {
      btn.textContent = `(${pad2(startHour)}–${pad2(endHour)} Uhr)`;
    }
  }

  async function fetchDays() {
    if (appState.daysAbortCtrl) {
      appState.daysAbortCtrl.abort();
    }
    const ctrl = new AbortController();
    appState.daysAbortCtrl = ctrl;
    try {
      const days = await apiFetch(`/api/days?mode=${encodeURIComponent(appState.mode)}`, {
        signal: ctrl.signal
      });
      if (ctrl.signal.aborted) return;
      appState.days = Array.isArray(days) ? days : [];
      renderDayPicker();
      updateDateNavButtons();
    } catch (err) {
      if (err && err.name === 'AbortError') return;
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
    appState.selectedPrediction = null;
    appState.chartZoom = 'all';
    appState.scrubOffsetMin = null;
    updateZoomControlsUI();
    fetchWindow();
    if (appState.mode === 'day24' || !appState.predictions) {
      fetchPredictions();
    }
  }

  function applyWindowData(data, { preserveSelection = false } = {}) {
    appState.windowData = data;
    if (!appState.date && data.date) {
      appState.date = data.date;
    }

    if (!preserveSelection) {
      appState.selectedSegId = null;
      appState.selectedPrediction = null;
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
  }

  async function fetchWindow({ preserveSelection = false, bypassCache = false } = {}) {
    const requestedMode = appState.mode;
    const requestedDate = appState.date;
    const todayIso = formatDateIso(new Date());
    const cacheKey = requestedDate ? `${requestedMode}:${requestedDate}` : null;

    // Instant render from client cache for historical dates
    if (!bypassCache && cacheKey && requestedDate < todayIso && appState.windowCache.has(cacheKey)) {
      const cached = appState.windowCache.get(cacheKey);
      if (Date.now() - cached.ts < 300000) {
        if (appState.windowAbortCtrl) {
          appState.windowAbortCtrl.abort();
          appState.windowAbortCtrl = null;
        }
        applyWindowData(cached.data, { preserveSelection });
        return;
      }
      appState.windowCache.delete(cacheKey);
    }

    if (appState.windowAbortCtrl) {
      appState.windowAbortCtrl.abort();
    }
    const ctrl = new AbortController();
    appState.windowAbortCtrl = ctrl;
    appState.isLoadingWindow = true;

    try {
      const params = new URLSearchParams({ mode: requestedMode });
      if (requestedDate) {
        params.set('date', requestedDate);
      }
      const data = await apiFetch(`/api/window?${params.toString()}`, { signal: ctrl.signal });
      if (ctrl.signal.aborted) return;

      // Store historical windows in client cache for 0ms repeat navigation
      if (data && data.date && data.date < todayIso) {
        const key = `${data.mode || requestedMode}:${data.date}`;
        if (appState.windowCache.size >= 30) {
          const oldest = appState.windowCache.keys().next().value;
          appState.windowCache.delete(oldest);
        }
        appState.windowCache.set(key, { ts: Date.now(), data });
      }

      applyWindowData(data, { preserveSelection });
    } catch (err) {
      if (err && err.name === 'AbortError') return;
      dom.dateLabel.textContent = 'Fehler beim Laden';
      dom.wakeEventsList.innerHTML = `<div class="empty-state">Daten konnten nicht geladen werden (${err.message}).</div>`;
    } finally {
      if (appState.windowAbortCtrl === ctrl) {
        appState.isLoadingWindow = false;
      }
    }
  }

  async function fetchPredictions({ force = false } = {}) {
    if (appState.predAbortCtrl) {
      appState.predAbortCtrl.abort();
    }
    const ctrl = new AbortController();
    appState.predAbortCtrl = ctrl;

    try {
      const targetDate = getPredictionDate();
      const url = force
        ? `/api/predictions/recalculate?date=${encodeURIComponent(targetDate)}`
        : `/api/predictions?date=${encodeURIComponent(targetDate)}`;
      const data = await apiFetch(url, {
        method: force ? 'POST' : 'GET',
        signal: ctrl.signal
      });
      if (ctrl.signal.aborted) return;
      appState.predictions = data;
      renderDayPlan();
      if (appState.windowData) {
        if (appState.activeTab === 'phases') {
          renderSummary(appState.windowData);
        } else {
          appState.dirtyTabs.phases = true;
        }
        if (appState.mode === 'day24' || appState.activeTab === 'circle') {
          renderSleepCircle(appState.windowData);
          renderCenterReadout(appState.windowData);
        }
      }
      return data;
    } catch (err) {
      if (err && err.name === 'AbortError') return null;
      appState.predictions = null;
      renderDayPlan();
      return null;
    }
  }

  async function recalculatePredictionsOnDemand() {
    const btn = dom.recalculatePredictionsBtn;
    if (btn) {
      btn.disabled = true;
      btn.classList.add('is-busy');
      btn.classList.remove('is-done');
      btn.textContent = '↻ Berechne…';
    }
    try {
      clearClientCaches();
      await Promise.all([
        fetchWindow({ preserveSelection: true, bypassCache: true }),
        fetchPredictions({ force: true })
      ]);
      fetchDays();
      if (btn) {
        btn.classList.remove('is-busy');
        btn.classList.add('is-done');
        btn.textContent = '✓ Neu berechnet';
        setTimeout(() => {
          btn.classList.remove('is-done');
          btn.textContent = '↻ Neu berechnen';
        }, 1800);
      }
    } catch (err) {
      if (btn) {
        btn.classList.remove('is-busy');
        btn.textContent = '↻ Neu berechnen';
      }
    } finally {
      if (btn) {
        btn.disabled = false;
      }
    }
  }

  async function refreshAfterMutation({ preserveSelection = false } = {}) {
    clearClientCaches();
    await Promise.all([
      fetchWindow({ preserveSelection, bypassCache: true }),
      fetchPredictions()
    ]);
    // Refresh /api/days lazily in the background so UI responds immediately
    fetchDays();
  }

  async function refreshAllData({ preserveSelection = false } = {}) {
    clearClientCaches();
    await Promise.all([
      fetchLive(),
      fetchWindow({ preserveSelection, bypassCache: true }),
      fetchPredictions()
    ]);
    fetchDays();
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
    renderNightBoundaryMenu(data);
    renderCenterReadout(data);

    // Lazy-render hidden tabs so day/mode switching stays instant
    if (appState.activeTab === 'phases') {
      renderSummary(data);
      renderWakeEventsList(data);
      appState.dirtyTabs.phases = false;
    } else {
      appState.dirtyTabs.phases = true;
    }

    if (appState.activeTab === 'charts') {
      updateZoomControlsUI();
      renderDetailCharts(data);
      appState.dirtyTabs.charts = false;
    } else {
      appState.dirtyTabs.charts = true;
    }
  }

  // =========================================================================
  // Tagesplan & Prognose Card (v0.2.0 + v0.3.2 Dynamic & AI Profile)
  // =========================================================================

  function renderSleepCycleBanner(container, sc, { showWhenAwake = false } = {}) {
    if (!container) return;
    if (!sc || (!sc.is_sleeping_with_sock && !showWhenAwake)) {
      container.classList.add('hidden');
      container.innerHTML = '';
      return;
    }

    if (!sc.is_sleeping_with_sock) {
      if (sc.avg_deep_min == null && sc.avg_light_min == null) {
        container.classList.add('hidden');
        container.innerHTML = '';
        return;
      }
      container.classList.remove('hidden');
      const dTxt = sc.avg_deep_min != null ? `${Math.round(sc.avg_deep_min)} Min.` : '--';
      const lTxt = sc.avg_light_min != null ? `${Math.round(sc.avg_light_min)} Min.` : '--';
      const cTxt = sc.avg_cycle_min != null ? `${Math.round(sc.avg_cycle_min)} Min.` : '--';
      container.innerHTML = `
        <div class="cycle-banner-top">
          <span class="cycle-banner-title">🔄 Schlafzyklen-Durchschnitt</span>
          <span class="cycle-step-chip mono">Zyklus ~${cTxt}</span>
        </div>
        <div class="cycle-banner-meta">
          Ø Tiefschlaf: <strong class="mono">${dTxt}</strong> · Ø Leichtschlaf: <strong class="mono">${lTxt}</strong>
          (Schläft aktuell nicht mit Socke)
        </div>
      `;
      return;
    }

    const risk = sc.wake_risk || 'low';
    const riskCls = risk === 'high' ? 'cycle-risk-high' : (risk === 'medium' ? 'cycle-risk-medium' : 'cycle-risk-low');
    const rem = sc.next_transition_in_min;
    const remTxt = rem != null
      ? (rem <= 0 ? 'jetzt fällig' : `in ${Math.round(rem)} Min.`)
      : '--';
    const nextAtTxt = sc.next_transition_at ? formatTimeHHMM(sc.next_transition_at) : '--:--';
    const curLabel = escapeHtml(sc.current_phase_label || 'Schlaf');
    const nextLabel = escapeHtml(sc.next_phase_label || 'Phasenwechsel');
    const elapsedTxt = sc.current_phase_elapsed_min != null ? `${Math.round(sc.current_phase_elapsed_min)} Min.` : '--';
    const expTxt = sc.expected_phase_duration_min != null ? `${Math.round(sc.expected_phase_duration_min)} Min.` : '--';

    const stepsHtml = Array.isArray(sc.upcoming_transitions) && sc.upcoming_transitions.length
      ? `<div class="cycle-upcoming-row">${sc.upcoming_transitions.map((t) => {
          const at = formatTimeHHMM(t.at);
          const toLbl = t.to_phase === 'light' ? 'Leichtschlaf' : 'Tiefschlaf';
          return `<span class="cycle-step-chip mono">ca. ${at} → ${toLbl}</span>`;
        }).join('')}</div>`
      : '';

    container.classList.remove('hidden');
    container.innerHTML = `
      <div class="cycle-banner-top">
        <span class="cycle-banner-title">🔄 Aktuell: ${curLabel} (${elapsedTxt} / ~${expTxt})</span>
        <span class="cycle-risk-pill ${riskCls}">Aufwachrisiko: ${escapeHtml(sc.wake_risk_label || risk)}</span>
      </div>
      <div class="cycle-banner-meta">
        Nächster Phasenwechsel zu <strong>${nextLabel}</strong>: <strong class="mono">ca. ${nextAtTxt} Uhr (${remTxt})</strong>
      </div>
      ${stepsHtml}
    `;
  }

  function renderDayPlan() {
    const pred = appState.predictions;
    if (!pred) {
      dom.dayplanWakeBadge.classList.add('hidden');
      dom.dayplanSourceMeta.textContent = '';
      if (dom.dayplanAiBanner) dom.dayplanAiBanner.classList.add('hidden');
      if (dom.dayplanCycleBanner) dom.dayplanCycleBanner.classList.add('hidden');
      dom.napTimerBtn.classList.remove('is-running');
      dom.napTimerLabel.textContent = 'Nickerchen starten';
      dom.dayplanTimeline.innerHTML = '<div class="empty-state">Prognose wird vorbereitet…</div>';
      return;
    }

    renderSleepCycleBanner(dom.dayplanCycleBanner, pred.sleep_cycles, { showWhenAwake: false });

    // Morning wake badge
    if (pred.morning_wake) {
      dom.dayplanWakeBadge.textContent = `Aufgewacht ${formatTimeHHMM(pred.morning_wake)}`;
      dom.dayplanWakeBadge.classList.remove('hidden');
    } else {
      dom.dayplanWakeBadge.classList.add('hidden');
    }

    // Meta line: age + AI/learned/age-based source
    const metaParts = [];
    if (pred.baby_age_months != null) {
      metaParts.push(`${Math.round(pred.baby_age_months * 10) / 10} Mon.`);
    }
    if (pred.source === 'ai_hybrid') {
      metaParts.push(`✨ KI-Profil + ${pred.learned_days} ${pred.learned_days === 1 ? 'Tag' : 'Tage'}`);
    } else if (pred.source === 'ai_profile') {
      metaParts.push('✨ KI-Profil');
    } else if (pred.source === 'hybrid' && pred.learned_days > 0) {
      metaParts.push(`Gelernt (${pred.learned_days} ${pred.learned_days === 1 ? 'Tag' : 'Tage'})`);
    } else {
      metaParts.push('Alters-Richtwert');
    }
    dom.dayplanSourceMeta.textContent = metaParts.join(' · ');

    // Active AI profile banner (summary / live decay weight / 14-day fade-out status)
    if (dom.dayplanAiBanner) {
      const aiMeta = pred.ai_profile;
      if (aiMeta && aiMeta.active && aiMeta.profile) {
        const p = aiMeta.profile;
        const pct = aiMeta.effective_weight_pct ?? 0;
        const fadedOut = Boolean(aiMeta.is_faded_out) || pct <= 0;
        dom.dayplanAiBanner.classList.remove('hidden');
        dom.dayplanAiBanner.classList.toggle('is-stale', fadedOut || Boolean(aiMeta.is_stale));
        const statusHtml = fadedOut
          ? '<span class="dayplan-ai-banner-stale">Ausgeschlichen (0 %) – neue KI-Analyse empfohlen</span>'
          : `<span class="mono" style="opacity:0.8">KI-Einfluss: ${pct} % (ab ≥ 15 Min. Abweichung)</span>`;
        dom.dayplanAiBanner.innerHTML = `
          <div class="dayplan-ai-banner-top">
            <span class="dayplan-ai-banner-title">✨ KI-Schlafprofil</span>
            ${statusHtml}
          </div>
          ${p.summary ? `<div class="ai-profile-summary">${escapeHtml(p.summary)}</div>` : ''}
        `;
      } else {
        dom.dayplanAiBanner.classList.add('hidden');
        dom.dayplanAiBanner.innerHTML = '';
      }
    }

    // Live nap timer button state
    const activeNap = pred.active_nap || null;
    if (activeNap) {
      const startMs = new Date(activeNap.start).getTime();
      const elapsedMin = !Number.isNaN(startMs)
        ? Math.max(1, Math.round((Date.now() - startMs) / 60000))
        : Math.max(1, Math.round(activeNap.duration_min || 1));
      dom.napTimerBtn.classList.add('is-running');
      dom.napTimerLabel.textContent = `Nickerchen läuft · ${elapsedMin} Min. · Stoppen`;
    } else {
      dom.napTimerBtn.classList.remove('is-running');
      dom.napTimerLabel.textContent = 'Nickerchen starten';
    }

    // Build vertical timeline
    dom.dayplanTimeline.innerHTML = '';
    const completed = pred.completed_naps || [];
    const upcoming = pred.predicted_naps || [];
    const bedtime = extractBedtimeInfo(pred);
    const todayStr = formatDateIso(new Date());
    const isToday = pred.date === todayStr;

    let napIndex = 0;

    // 1. Completed naps
    for (const nap of completed) {
      napIndex += 1;
      const isManual = Boolean(nap.is_manual || nap.source === 'manual' || nap.manual_nap_id != null || nap.nap_id != null);
      const row = document.createElement('div');
      row.className = `dayplan-row${isManual ? ' is-clickable' : ''}`;
      row.setAttribute('role', 'listitem');

      const left = document.createElement('div');
      left.className = 'dayplan-row-left';

      const icon = document.createElement('span');
      icon.className = 'dayplan-icon icon-done';
      icon.textContent = '✓';

      const info = document.createElement('div');
      info.className = 'dayplan-info';

      const title = document.createElement('span');
      title.className = 'dayplan-title';
      title.textContent = `${napIndex}. Nickerchen`;
      if (nap.note) {
        const chip = document.createElement('span');
        chip.className = 'dayplan-note-chip';
        chip.textContent = nap.note;
        title.appendChild(chip);
      } else if (!isManual) {
        const chip = document.createElement('span');
        chip.className = 'dayplan-note-chip';
        chip.textContent = 'Socke';
        title.appendChild(chip);
      }

      const time = document.createElement('span');
      time.className = 'dayplan-time mono';
      time.textContent = `${formatTimeHHMM(nap.start)} – ${formatTimeHHMM(nap.end)}`;

      info.appendChild(title);
      info.appendChild(time);
      left.appendChild(icon);
      left.appendChild(info);

      const right = document.createElement('div');
      right.className = 'dayplan-row-right';

      const dur = document.createElement('span');
      dur.className = 'dayplan-dur-pill mono';
      dur.textContent = formatDurationMin(nap.duration_min);
      right.appendChild(dur);

      if (isManual) {
        const editBtn = document.createElement('button');
        editBtn.type = 'button';
        editBtn.className = 'dayplan-edit-btn';
        editBtn.title = 'Nickerchen bearbeiten';
        editBtn.setAttribute('aria-label', 'Nickerchen bearbeiten');
        editBtn.innerHTML = '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>';
        editBtn.addEventListener('click', (ev) => {
          ev.stopPropagation();
          openNapModal(nap);
        });
        right.appendChild(editBtn);

        row.addEventListener('click', () => openNapModal(nap));
      }

      row.appendChild(left);
      row.appendChild(right);
      dom.dayplanTimeline.appendChild(row);
    }

    // 2. Active live nap
    if (activeNap) {
      napIndex += 1;
      const startMs = new Date(activeNap.start).getTime();
      const elapsedMin = !Number.isNaN(startMs)
        ? Math.max(1, Math.round((Date.now() - startMs) / 60000))
        : Math.max(1, Math.round(activeNap.duration_min || 1));

      const row = document.createElement('div');
      row.className = 'dayplan-row is-active is-clickable';
      row.setAttribute('role', 'listitem');

      const left = document.createElement('div');
      left.className = 'dayplan-row-left';

      const icon = document.createElement('span');
      icon.className = 'dayplan-icon icon-active';
      icon.textContent = '●';

      const info = document.createElement('div');
      info.className = 'dayplan-info';

      const title = document.createElement('span');
      title.className = 'dayplan-title';
      title.textContent = `${napIndex}. Nickerchen läuft`;
      if (activeNap.note) {
        const chip = document.createElement('span');
        chip.className = 'dayplan-note-chip';
        chip.textContent = activeNap.note;
        title.appendChild(chip);
      }

      const time = document.createElement('span');
      time.className = 'dayplan-time mono';
      time.textContent = `seit ${formatTimeHHMM(activeNap.start)} Uhr`;

      info.appendChild(title);
      info.appendChild(time);
      left.appendChild(icon);
      left.appendChild(info);

      const right = document.createElement('div');
      right.className = 'dayplan-row-right';

      const dur = document.createElement('span');
      dur.className = 'dayplan-dur-pill mono';
      dur.textContent = `${elapsedMin} Min.`;
      right.appendChild(dur);

      const editBtn = document.createElement('button');
      editBtn.type = 'button';
      editBtn.className = 'dayplan-edit-btn';
      editBtn.title = 'Laufendes Nickerchen bearbeiten';
      editBtn.setAttribute('aria-label', 'Laufendes Nickerchen bearbeiten');
      editBtn.innerHTML = '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>';
      editBtn.addEventListener('click', (ev) => {
        ev.stopPropagation();
        openNapModal(activeNap);
      });
      right.appendChild(editBtn);

      row.addEventListener('click', () => openNapModal(activeNap));
      row.appendChild(left);
      row.appendChild(right);
      dom.dayplanTimeline.appendChild(row);
    }

    // 3. Upcoming predicted naps
    for (const p of upcoming) {
      const num = p.nap_number ?? p.index ?? (++napIndex);
      const row = document.createElement('div');
      row.className = 'dayplan-row is-predicted';
      row.setAttribute('role', 'listitem');

      const left = document.createElement('div');
      left.className = 'dayplan-row-left';

      const icon = document.createElement('span');
      icon.className = 'dayplan-icon icon-predict';
      icon.textContent = String(num);

      const info = document.createElement('div');
      info.className = 'dayplan-info';

      const title = document.createElement('span');
      title.className = 'dayplan-title';
      title.textContent = `${num}. Nickerchen`;
      const pChip = document.createElement('span');
      pChip.className = 'dayplan-note-chip chip-predict';
      pChip.textContent = 'Prognose';
      title.appendChild(pChip);

      const time = document.createElement('span');
      time.className = 'dayplan-time mono';
      time.textContent = `ca. ${formatTimeHHMM(p.start)} – ${formatTimeHHMM(p.end)} · ${Math.round(p.duration_min)} Min.`;

      info.appendChild(title);
      info.appendChild(time);
      left.appendChild(icon);
      left.appendChild(info);

      const right = document.createElement('div');
      right.className = 'dayplan-row-right';

      const cd = isToday ? formatCountdown(p.start, true) : '';
      if (cd) {
        const isOverdue = Boolean(p.is_overdue) || cd.startsWith('überfällig');
        const cdBadge = document.createElement('span');
        cdBadge.className = `dayplan-countdown mono${isOverdue ? ' is-overdue' : ''}`;
        cdBadge.textContent = cd;
        right.appendChild(cdBadge);
      }

      row.appendChild(left);
      row.appendChild(right);
      dom.dayplanTimeline.appendChild(row);
    }

    // 4. Predicted bedtime
    if (bedtime) {
      const row = document.createElement('div');
      row.className = 'dayplan-row is-bedtime';
      row.setAttribute('role', 'listitem');

      const left = document.createElement('div');
      left.className = 'dayplan-row-left';

      const icon = document.createElement('span');
      icon.className = 'dayplan-icon icon-bedtime';
      icon.textContent = '🌙';

      const info = document.createElement('div');
      info.className = 'dayplan-info';

      const title = document.createElement('span');
      title.className = 'dayplan-title';
      title.textContent = 'Schlafenszeit';

      const time = document.createElement('span');
      time.className = 'dayplan-time mono';
      time.textContent = `ca. ${formatTimeHHMM(bedtime.time)} Uhr`;

      info.appendChild(title);
      info.appendChild(time);
      left.appendChild(icon);
      left.appendChild(info);

      const right = document.createElement('div');
      right.className = 'dayplan-row-right';

      const cd = isToday ? formatCountdown(bedtime.time) : '';
      if (cd) {
        const cdBadge = document.createElement('span');
        cdBadge.className = 'dayplan-countdown mono';
        cdBadge.textContent = cd;
        right.appendChild(cdBadge);
      }

      row.appendChild(left);
      row.appendChild(right);
      dom.dayplanTimeline.appendChild(row);
    }

    if (dom.dayplanTimeline.children.length === 0) {
      dom.dayplanTimeline.innerHTML = '<div class="empty-state">Noch keine Nickerchen für diesen Tag.</div>';
    }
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
    const hasSelection = appState.selectedSegId != null || appState.selectedPrediction != null;

    for (const seg of segments) {
      const startMin = Number(seg.start_offset_min ?? 0);
      const endMin = Number(seg.end_offset_min ?? startMin);
      if (endMin <= startMin) continue;

      const startDeg = minToDeg(startMin);
      const endDeg = minToDeg(endMin);
      const isSelected = appState.selectedSegId != null && String(seg.id) === String(appState.selectedSegId);
      const meta = getSegmentMeta(seg);
      const segLabel = seg.state === 'awake'
        ? `${getWakePeriodLabel(getWakePeriod(seg))}${isNoSockWake(seg) ? ' (ohne Socke)' : ''}`
        : meta.label;

      const path = createSvgEl('path', {
        d: describeArc(cx, cy, R, startDeg, endDeg),
        fill: 'none',
        stroke: meta.colorVar,
        'stroke-width': isSelected ? selectedStroke : baseStroke,
        'stroke-linecap': 'butt',
        class: `ring-arc${hasSelection && !isSelected ? ' dimmed' : ''}`,
        tabindex: '0',
        role: 'button',
        'aria-label': `${segLabel}, ${formatTimeHHMM(seg.start)} bis ${formatTimeHHMM(seg.end)}, ${formatDurationMin(seg.duration_min)}`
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

    // 4b. Predicted Naps (dashed arcs in 24h-Tag mode) & Bedtime Marker (both 24h & upcoming Night)
    let hasPredictionVisuals = false;
    const pred = appState.predictions;
    const quickChips = []; // {kind: 'wake'|'predict'|'bedtime', label, active, onClick}

    if (pred && data.mode === 'day24' && pred.date === data.date) {
      const predNaps = pred.predicted_naps || [];
      if (predNaps.length > 0) {
        hasPredictionVisuals = true;
        const predGroup = createSvgEl('g', { class: 'ring-predictions' });

        for (const p of predNaps) {
          const pStart = Number(p.start_offset_min ?? 0);
          const pEnd = Number(p.end_offset_min ?? pStart);
          if (pEnd <= pStart || pEnd > totalMin) continue;

          const startDeg = minToDeg(pStart);
          const endDeg = minToDeg(pEnd);
          const predNum = p.nap_number ?? p.index ?? 1;
          const isSelectedPred = appState.selectedPrediction &&
            appState.selectedPrediction.type === 'nap' &&
            (appState.selectedPrediction.nap_number ?? appState.selectedPrediction.index) === predNum;

          const onSelectPred = (ev) => {
            if (ev) ev.stopPropagation();
            selectPrediction({ type: 'nap', nap_number: predNum, ...p });
          };

          const arc = createSvgEl('path', {
            d: describeArc(cx, cy, R, startDeg, endDeg),
            fill: 'none',
            stroke: 'var(--state-predict)',
            'stroke-width': isSelectedPred ? 28 : 22,
            'stroke-dasharray': '6 5',
            'stroke-linecap': 'butt',
            opacity: isSelectedPred ? 0.95 : (hasSelection ? 0.42 : 0.78),
            class: 'predict-arc',
            tabindex: '0',
            role: 'button',
            'aria-label': `Prognose ${predNum}. Nickerchen, ca. ${formatTimeHHMM(p.start)} bis ${formatTimeHHMM(p.end)}`
          });

          arc.addEventListener('click', onSelectPred);
          arc.addEventListener('keydown', (ev) => {
            if (ev.key === 'Enter' || ev.key === ' ') {
              ev.preventDefault();
              onSelectPred(ev);
            }
          });
          predGroup.appendChild(arc);

          // Compact numbered badge centered directly ON the dashed arc (never collides with center text)
          const midDeg = (startDeg + endDeg) / 2;
          const badgePos = polarToCartesian(cx, cy, R, midDeg);
          const badgeG = createSvgEl('g', { class: 'predict-badge-group' });
          badgeG.appendChild(createSvgEl('circle', {
            cx: badgePos.x.toFixed(2),
            cy: badgePos.y.toFixed(2),
            r: isSelectedPred ? 10 : 8.5,
            fill: 'var(--wake-pin-bg)',
            stroke: 'var(--state-predict)',
            'stroke-width': isSelectedPred ? 2.2 : 1.6
          }));
          const numTxt = createSvgEl('text', {
            x: badgePos.x.toFixed(2),
            y: badgePos.y.toFixed(2),
            'text-anchor': 'middle',
            'dominant-baseline': 'central',
            class: 'predict-badge-num'
          });
          numTxt.textContent = String(predNum);
          badgeG.appendChild(numTxt);
          badgeG.addEventListener('click', onSelectPred);
          predGroup.appendChild(badgeG);

          quickChips.push({
            kind: 'predict',
            label: `${predNum}. ~${formatTimeHHMM(p.start)}`,
            active: isSelectedPred,
            onClick: onSelectPred
          });
        }
        svg.appendChild(predGroup);
      }
    }

    // Bedtime Marker (compact 🌙 badge directly ON the ring — zero overlap with center)
    const bedtime = extractBedtimeInfo(pred);
    if (bedtime && bedtime.time && data.window_start && data.window_end) {
      let btOffsetMin = null;
      if (data.mode === 'day24' && pred.date === data.date && bedtime.offset_min != null) {
        btOffsetMin = bedtime.offset_min;
      } else if (data.mode === 'night') {
        const winStartMs = new Date(data.window_start).getTime();
        const winEndMs = new Date(data.window_end).getTime();
        const btMs = new Date(bedtime.time).getTime();
        if (!Number.isNaN(btMs) && btMs >= winStartMs && btMs <= winEndMs) {
          btOffsetMin = (btMs - winStartMs) / 60000;
        }
      }

      if (btOffsetMin != null && btOffsetMin >= 0 && btOffsetMin <= totalMin) {
        hasPredictionVisuals = true;
        const btDeg = minToDeg(btOffsetMin);
        const btPin = polarToCartesian(cx, cy, R, btDeg);
        const isSelectedBt = appState.selectedPrediction && appState.selectedPrediction.type === 'bedtime';

        const onSelectBt = (ev) => {
          if (ev) ev.stopPropagation();
          selectPrediction({ type: 'bedtime', ...bedtime });
        };

        const btGroup = createSvgEl('g', {
          class: 'bedtime-marker-group',
          role: 'button',
          tabindex: '0',
          'aria-label': `Prognostizierte Schlafenszeit ca. ${formatTimeHHMM(bedtime.time)}`
        });

        btGroup.appendChild(createSvgEl('circle', {
          cx: btPin.x.toFixed(2),
          cy: btPin.y.toFixed(2),
          r: isSelectedBt ? 11.5 : 9.5,
          fill: 'var(--wake-pin-bg)',
          stroke: 'var(--state-bedtime)',
          'stroke-width': isSelectedBt ? 2.4 : 1.8
        }));

        const btIcon = createSvgEl('text', {
          x: btPin.x.toFixed(2),
          y: (btPin.y + 0.5).toFixed(2),
          'text-anchor': 'middle',
          'dominant-baseline': 'central',
          class: 'bedtime-pin-icon'
        });
        btIcon.textContent = '☾';
        btGroup.appendChild(btIcon);

        btGroup.addEventListener('click', onSelectBt);
        btGroup.addEventListener('keydown', (ev) => {
          if (ev.key === 'Enter' || ev.key === ' ') {
            ev.preventDefault();
            onSelectBt(ev);
          }
        });

        svg.appendChild(btGroup);

        quickChips.push({
          kind: 'bedtime',
          label: `☾ ~${formatTimeHHMM(bedtime.time)}`,
          active: isSelectedBt,
          onClick: onSelectBt
        });
      }
    }

    if (dom.legendPredict) {
      dom.legendPredict.classList.toggle('hidden', !(data.mode === 'day24' || hasPredictionVisuals));
    }

    // 5. Automatic Wake-Up Pins directly ON the ring (clean, zero inner-ring clutter)
    const wakeEvents = data.wake_events || [];
    if (wakeEvents.length > 0) {
      const wakesGroup = createSvgEl('g', { class: 'ring-wake-markers' });

      const sortedWakes = [...wakeEvents].sort(
        (a, b) => Number(a.start_offset_min ?? 0) - Number(b.start_offset_min ?? 0)
      );

      for (const w of sortedWakes) {
        const startMin = Number(w.start_offset_min ?? 0);
        const anchorDeg = minToDeg(startMin);
        const isSelected = appState.selectedSegId != null && String(w.id) === String(appState.selectedSegId);
        const noSock = w.sock_worn === false;
        const pinColor = noSock ? 'var(--state-awake-nosock-hi)' : 'var(--state-awake-hi)';
        const periodLabel = getWakePeriodLabel(getWakePeriod(w));

        const selectWake = (ev) => {
          if (ev) ev.stopPropagation();
          selectSegmentAndFocus(w.id, { focusChart: true });
        };

        const g = createSvgEl('g', {
          class: 'wake-marker-group',
          role: 'button',
          tabindex: '0',
          'aria-label': `${periodLabel}${noSock ? ' (ohne Socke)' : ''} um ${formatTimeHHMM(w.start)}, ${formatDurationMin(w.duration_min)}`
        });

        const pinPos = polarToCartesian(cx, cy, R, anchorDeg);
        const outerEdge = polarToCartesian(cx, cy, R + baseStroke / 2 + 2.5, anchorDeg);

        g.appendChild(createSvgEl('circle', {
          cx: pinPos.x.toFixed(2),
          cy: pinPos.y.toFixed(2),
          r: isSelected ? 7.5 : 5.5,
          fill: 'var(--wake-pin-bg)',
          stroke: pinColor,
          'stroke-width': isSelected ? 3 : 2.4
        }));

        g.appendChild(createSvgEl('circle', {
          cx: outerEdge.x.toFixed(2),
          cy: outerEdge.y.toFixed(2),
          r: isSelected ? 3 : 2,
          fill: pinColor
        }));

        g.addEventListener('click', selectWake);
        g.addEventListener('keydown', (ev) => {
          if (ev.key === 'Enter' || ev.key === ' ') {
            ev.preventDefault();
            selectWake(ev);
          }
        });

        wakesGroup.appendChild(g);

        quickChips.unshift({
          kind: noSock ? 'wake-nosock' : 'wake',
          label: formatTimeHHMM(w.start),
          active: isSelected,
          onClick: selectWake
        });
      }

      svg.appendChild(wakesGroup);
    }

    // Render clean wrapping quick-glance time strip right below the SVG ring
    if (dom.circleQuickStrip) {
      dom.circleQuickStrip.innerHTML = '';
      if (quickChips.length === 0) {
        dom.circleQuickStrip.classList.add('hidden');
      } else {
        dom.circleQuickStrip.classList.remove('hidden');
        // Order: wakes chronologically, then predicted naps, then bedtime
        const ordered = [
          ...quickChips.filter((c) => c.kind === 'wake' || c.kind === 'wake-nosock').reverse(),
          ...quickChips.filter((c) => c.kind === 'predict'),
          ...quickChips.filter((c) => c.kind === 'bedtime')
        ];
        for (const item of ordered) {
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.className = `quick-chip chip-${item.kind}${item.active ? ' is-active' : ''}`;
          btn.innerHTML = `<span class="quick-chip-dot" aria-hidden="true"></span><span class="mono">${item.label}</span>`;
          btn.addEventListener('click', item.onClick);
          dom.circleQuickStrip.appendChild(btn);
        }
      }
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
      if (appState.selectedSegId != null || appState.selectedPrediction != null) {
        clearSegmentSelection();
      }
    };
  }

  function renderCenterReadout(data) {
    // 1. Selected Prediction Arc or Bedtime Marker
    if (appState.selectedPrediction) {
      const p = appState.selectedPrediction;
      dom.centerDefault.classList.add('hidden');
      dom.centerSelected.classList.remove('hidden');
      dom.centerDismissWakeBtn.classList.add('hidden');
      dom.centerMarkAwakeBtn.classList.add('hidden');
      dom.centerPartialEditBtn.classList.add('hidden');
      if (dom.centerSetNightStartBtn) dom.centerSetNightStartBtn.classList.add('hidden');
      if (dom.centerSetNightEndBtn) dom.centerSetNightEndBtn.classList.add('hidden');
      dom.centerEditNapBtn.classList.add('hidden');

      dom.selectedStateBadge.className = 'center-state-tag tag-predict';
      if (p.type === 'bedtime') {
        dom.selectedStateBadge.textContent = 'Prognose · Schlafenszeit';
        dom.selectedTimeRange.textContent = `🌙 ca. ${formatTimeHHMM(p.time)}`;
        dom.selectedDuration.textContent = formatCountdown(p.time) || 'Bettzeit';
        dom.selectedVitals.textContent = 'Geschätzt aus Tagesverlauf';
      } else {
        dom.selectedStateBadge.textContent = `Prognose · ${p.nap_number}. Nickerchen`;
        dom.selectedTimeRange.textContent = `ca. ${formatTimeHHMM(p.start)} – ${formatTimeHHMM(p.end)}`;
        dom.selectedDuration.textContent = `ca. ${formatDurationMin(p.duration_min)}`;
        dom.selectedVitals.textContent = formatCountdown(p.start) || 'Geplantes Nickerchen';
      }
      return;
    }

    // 2. Selected Sleep/Wake Segment
    const selected = findSegmentById(appState.selectedSegId);
    if (selected) {
      const meta = getSegmentMeta(selected);
      const isManual = Boolean(selected.is_manual || selected.source === 'manual' || selected.manual_nap_id != null || selected.nap_id != null);
      const isSleep = selected.state === 'deep' || selected.state === 'light';
      const isAwake = selected.state === 'awake';
      const noSock = isNoSockWake(selected);
      const canPhaseEdit = !isManual && (isSleep || isAwake);

      dom.centerDefault.classList.add('hidden');
      dom.centerSelected.classList.remove('hidden');

      if (isManual) {
        dom.selectedStateBadge.textContent = 'Manuelles Nickerchen';
      } else if (isAwake) {
        dom.selectedStateBadge.textContent = getWakePeriodLabel(getWakePeriod(selected));
      } else {
        dom.selectedStateBadge.textContent = meta.label;
      }
      dom.selectedStateBadge.className = `center-state-tag ${meta.tagClass}`;
      dom.selectedTimeRange.textContent = `${formatTimeHHMM(selected.start)} – ${formatTimeHHMM(selected.end)}`;
      dom.selectedDuration.textContent = formatDurationMin(selected.duration_min);

      if (isManual) {
        dom.selectedVitals.textContent = selected.note ? `Notiz: ${selected.note}` : 'Manuell eingetragen';
      } else if (noSock) {
        dom.selectedVitals.textContent = selected.note || NO_SOCK_WAKE_NOTE;
      } else {
        const vitalsParts = [];
        if (selected.avg_hr != null) vitalsParts.push(`Ø ${Math.round(selected.avg_hr)} BPM`);
        if (selected.min_spo2 != null) vitalsParts.push(`Min. ${Math.round(selected.min_spo2)}% SpO₂`);
        else if (selected.avg_spo2 != null) vitalsParts.push(`Ø ${Math.round(selected.avg_spo2)}% SpO₂`);
        dom.selectedVitals.textContent = vitalsParts.join(' · ') || 'Keine Vitalwerte';
      }

      dom.centerDismissWakeBtn.classList.toggle('hidden', !isAwake);
      dom.centerMarkAwakeBtn.classList.toggle('hidden', !(isSleep && !isManual));
      dom.centerPartialEditBtn.classList.toggle('hidden', !canPhaseEdit);
      if (dom.centerSetNightStartBtn) dom.centerSetNightStartBtn.classList.toggle('hidden', !isSleep);
      if (dom.centerSetNightEndBtn) dom.centerSetNightEndBtn.classList.toggle('hidden', !isAwake);
      dom.centerEditNapBtn.classList.toggle('hidden', !isManual);
      return;
    }

    // 3. Default Summary View
    dom.centerSelected.classList.add('hidden');
    dom.centerDefault.classList.remove('hidden');

    const summary = data.summary || {};
    dom.centerTotalSleep.textContent = formatDurationMin(summary.total_sleep_min);

    const wakeEvents = data.wake_events || [];
    const nightCount = summary.night_wake_count ?? wakeEvents.filter((w) => getWakePeriod(w) === 'night').length;
    const dayCount = summary.day_wake_count ?? wakeEvents.filter((w) => getWakePeriod(w) === 'day').length;
    const totalWakes = summary.wake_count ?? wakeEvents.length;

    if (totalWakes === 0) {
      dom.centerWakeCount.textContent = 'Durchgeschlafen';
      dom.centerWakeCount.className = 'center-pill pill-calm';
    } else if (nightCount > 0 && dayCount > 0) {
      dom.centerWakeCount.textContent = `${nightCount}× nachts · ${dayCount}× tags`;
      dom.centerWakeCount.className = 'center-pill pill-awake';
    } else if (nightCount > 0) {
      dom.centerWakeCount.textContent = `${nightCount}× nachts wach`;
      dom.centerWakeCount.className = 'center-pill pill-awake';
    } else {
      dom.centerWakeCount.textContent = `${dayCount}× tags wach`;
      dom.centerWakeCount.className = 'center-pill pill-awake';
    }

    dom.centerLongestStretch.textContent = `Längste Phase: ${formatDurationMin(summary.longest_stretch_min)}`;
  }

  function selectPrediction(predObj) {
    appState.selectedSegId = null;
    appState.selectedPrediction = predObj;
    if (appState.windowData) {
      renderSleepCircle(appState.windowData);
      renderCenterReadout(appState.windowData);
      renderWakeEventsList(appState.windowData);
      updateZoomControlsUI();
    }
  }

  function toggleSegmentSelection(segId) {
    if (String(appState.selectedSegId) === String(segId)) {
      clearSegmentSelection();
    } else {
      selectSegmentAndFocus(segId, { focusChart: false });
    }
  }

  function selectSegmentAndFocus(segId, { focusChart = false } = {}) {
    appState.selectedPrediction = null;
    appState.selectedSegId = segId;
    if (focusChart) {
      appState.chartZoom = 'selected';
    }
    if (appState.windowData) {
      renderSleepCircle(appState.windowData);
      renderCenterReadout(appState.windowData);
      if (appState.activeTab === 'phases') {
        renderWakeEventsList(appState.windowData);
      } else {
        appState.dirtyTabs.phases = true;
      }
      if (appState.activeTab === 'charts') {
        updateZoomControlsUI();
        renderDetailCharts(appState.windowData);
      } else {
        appState.dirtyTabs.charts = true;
      }
    }
  }

  function clearSegmentSelection() {
    appState.selectedSegId = null;
    appState.selectedPrediction = null;
    if (appState.chartZoom === 'selected') {
      appState.chartZoom = 'all';
    }
    if (appState.windowData) {
      renderSleepCircle(appState.windowData);
      renderCenterReadout(appState.windowData);
      if (appState.activeTab === 'phases') {
        renderWakeEventsList(appState.windowData);
      } else {
        appState.dirtyTabs.phases = true;
      }
      if (appState.activeTab === 'charts') {
        updateZoomControlsUI();
        renderDetailCharts(appState.windowData);
      } else {
        appState.dirtyTabs.charts = true;
      }
    }
  }

  // =========================================================================
  // Summary, Wake Events List & False-Wake Dismiss / Restore
  // =========================================================================

  function renderSummary(data) {
    const s = data.summary || {};
    dom.kpiDeepSleep.textContent = formatDurationMin(s.deep_sleep_min);
    dom.kpiLightSleep.textContent = formatDurationMin(s.light_sleep_min);
    dom.kpiAvgHr.textContent = s.avg_hr != null ? `${Math.round(s.avg_hr)} BPM` : '--';
    dom.kpiMinSpo2.textContent = s.min_spo2 != null ? `${Math.round(s.min_spo2)} %` : '--';

    const deep = Math.max(0, Number(s.deep_sleep_min || 0));
    const light = Math.max(0, Number(s.light_sleep_min || 0));
    const awakeSock = Math.max(0, Number(s.awake_sock_min ?? s.awake_min ?? 0));
    const awakeNoSock = Math.max(0, Number(s.awake_no_sock_min || 0));
    const offline = Math.max(0, Number(s.offline_min || 0));
    const total = deep + light + awakeSock + awakeNoSock + offline;

    if (total > 0) {
      dom.barDeep.style.width = `${(deep / total) * 100}%`;
      dom.barLight.style.width = `${(light / total) * 100}%`;
      dom.barAwake.style.width = `${(awakeSock / total) * 100}%`;
      if (dom.barAwakeNosock) dom.barAwakeNosock.style.width = `${(awakeNoSock / total) * 100}%`;
      dom.barOffline.style.width = `${(offline / total) * 100}%`;
    } else {
      dom.barDeep.style.width = '0%';
      dom.barLight.style.width = '0%';
      dom.barAwake.style.width = '0%';
      if (dom.barAwakeNosock) dom.barAwakeNosock.style.width = '0%';
      dom.barOffline.style.width = '0%';
    }

    // Sleep Cycles (deep & light average durations + live next transition)
    const winCycles = data.sleep_cycles || {};
    const predCycles = (appState.predictions && appState.predictions.sleep_cycles) || {};
    const avgDeep = predCycles.avg_deep_min ?? winCycles.avg_deep_min;
    const avgLight = predCycles.avg_light_min ?? winCycles.avg_light_min;
    const avgTotal = predCycles.avg_cycle_min ?? winCycles.avg_cycle_min;
    const transitions = winCycles.transitions_count;

    if (dom.cycleAvgDeep) dom.cycleAvgDeep.textContent = avgDeep != null ? `${Math.round(avgDeep)} Min.` : '--';
    if (dom.cycleAvgLight) dom.cycleAvgLight.textContent = avgLight != null ? `${Math.round(avgLight)} Min.` : '--';
    if (dom.cycleAvgTotal) dom.cycleAvgTotal.textContent = avgTotal != null ? `${Math.round(avgTotal)} Min.` : '--';
    if (dom.cycleTransitions) dom.cycleTransitions.textContent = transitions != null ? `${transitions}×` : '--';
    if (dom.cycleSampleMeta) {
      const dCount = predCycles.deep_sample_count ?? winCycles.deep_phases_count ?? 0;
      const lCount = predCycles.light_sample_count ?? winCycles.light_phases_count ?? 0;
      dom.cycleSampleMeta.textContent = (dCount + lCount > 0)
        ? `${dCount} Tief · ${lCount} Leicht`
        : 'Tief- & Leichtschlaf';
    }
    if (dom.cycleLiveBox) {
      renderSleepCycleBanner(dom.cycleLiveBox, predCycles, { showWhenAwake: true });
    }
  }

  async function createPhaseOverride(startIso, endIso, targetState = 'light') {
    if (!startIso || !endIso) return;
    const target = targetState === 'awake' ? 'awake' : 'light';
    await apiFetch('/api/wake-overrides', {
      method: 'POST',
      body: JSON.stringify({
        start: startIso,
        end: endIso,
        target_state: target,
        override_state: target,
        reason: target === 'awake' ? 'missed_wake' : 'false_wake',
        note: target === 'awake' ? 'Als Wachphase markiert' : 'Als Schlaf markiert'
      })
    });
    appState.selectedSegId = null;
    await refreshAfterMutation({ preserveSelection: false });
  }

  async function dismissWakeEvent(wake) {
    if (!wake || !wake.start || !wake.end) return;
    try {
      await createPhaseOverride(wake.start, wake.end, 'light');
    } catch (err) {
      console.error('Fehler beim Entfernen der Wachphase:', err);
    }
  }

  async function markSleepAsAwake(seg) {
    if (!seg || !seg.start || !seg.end) return;
    try {
      await createPhaseOverride(seg.start, seg.end, 'awake');
    } catch (err) {
      console.error('Fehler beim Markieren als Wachphase:', err);
    }
  }

  async function restoreWakeOverride(overrideId) {
    if (overrideId == null) return;
    try {
      await apiFetch(`/api/wake-overrides/${encodeURIComponent(overrideId)}`, {
        method: 'DELETE'
      });
      await refreshAfterMutation({ preserveSelection: false });
    } catch (err) {
      console.error('Fehler beim Wiederherstellen der Korrektur:', err);
    }
  }

  // =========================================================================
  // Phase Edit Modal (Partial or Full Sleep <-> Wake Conversion)
  // =========================================================================

  function setPhaseTargetUI(targetState) {
    const target = targetState === 'light' ? 'light' : 'awake';
    dom.phaseTargetSwitch.querySelectorAll('.segmented-btn').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.target === target);
    });
  }

  function showPhaseEditStatus(message, isError = false) {
    dom.phaseEditStatus.textContent = message;
    dom.phaseEditStatus.className = `settings-status ${isError ? 'is-error' : 'is-ok'}`;
    dom.phaseEditStatus.classList.remove('hidden');
  }

  function hidePhaseEditStatus() {
    dom.phaseEditStatus.classList.add('hidden');
  }

  function openPhaseEditModal(seg, defaultTarget = null) {
    if (!seg || !seg.start || !seg.end) return;
    appState.editingPhase = seg;
    hidePhaseEditStatus();

    const meta = getStateMeta(seg.state);
    dom.phaseEditContext.textContent = `${meta.label} · ${formatTimeHHMM(seg.start)} – ${formatTimeHHMM(seg.end)} (${formatDurationMin(seg.duration_min)})`;

    const suggestedTarget = defaultTarget || (seg.state === 'awake' ? 'light' : 'awake');
    setPhaseTargetUI(suggestedTarget);

    dom.phaseEditStart.value = formatTimeHHMM(seg.start);
    dom.phaseEditEnd.value = formatTimeHHMM(seg.end);

    dom.phaseEditModal.classList.remove('hidden');
  }

  function closePhaseEditModal() {
    dom.phaseEditModal.classList.add('hidden');
    appState.editingPhase = null;
  }

  function resolveTimeOnSegment(hhmm, segStartDt, segEndDt) {
    const [h, m] = hhmm.split(':').map(Number);
    const candidates = [
      new Date(segStartDt.getFullYear(), segStartDt.getMonth(), segStartDt.getDate(), h, m, 0, 0),
      new Date(segEndDt.getFullYear(), segEndDt.getMonth(), segEndDt.getDate(), h, m, 0, 0),
      new Date(segStartDt.getFullYear(), segStartDt.getMonth(), segStartDt.getDate() + 1, h, m, 0, 0)
    ];

    const sMs = segStartDt.getTime();
    const eMs = segEndDt.getTime();

    // Prefer a candidate strictly within [segStart, segEnd]
    for (const c of candidates) {
      if (c.getTime() >= sMs && c.getTime() <= eMs) {
        return c;
      }
    }
    // Otherwise pick the candidate closest to the segment midpoint
    const midMs = (sMs + eMs) / 2;
    candidates.sort((a, b) => Math.abs(a.getTime() - midMs) - Math.abs(b.getTime() - midMs));
    return candidates[0];
  }

  async function handleSavePhaseEdit(ev) {
    ev.preventDefault();
    hidePhaseEditStatus();

    const seg = appState.editingPhase;
    if (!seg || !seg.start || !seg.end) return;

    const startVal = dom.phaseEditStart.value;
    const endVal = dom.phaseEditEnd.value;
    if (!startVal || !endVal) {
      showPhaseEditStatus('Bitte Start- und Endzeit eingeben.', true);
      return;
    }

    const segStartDt = new Date(seg.start);
    const segEndDt = new Date(seg.end);
    if (Number.isNaN(segStartDt.getTime()) || Number.isNaN(segEndDt.getTime())) {
      showPhaseEditStatus('Ungültiger Phasen-Zeitraum.', true);
      return;
    }

    const chosenStart = resolveTimeOnSegment(startVal, segStartDt, segEndDt);
    let chosenEnd = resolveTimeOnSegment(endVal, segStartDt, segEndDt);

    if (chosenEnd.getTime() <= chosenStart.getTime()) {
      // Handle midnight crossing (e.g. 23:45 -> 00:15)
      const nextDayEnd = new Date(chosenEnd.getTime() + 86400000);
      if (nextDayEnd.getTime() <= segEndDt.getTime() + 60000) {
        chosenEnd = nextDayEnd;
      }
    }

    if (chosenEnd.getTime() <= chosenStart.getTime()) {
      showPhaseEditStatus('Die Endzeit muss nach der Startzeit liegen.', true);
      return;
    }

    const activeBtn = dom.phaseTargetSwitch.querySelector('.segmented-btn.active');
    const targetState = activeBtn && activeBtn.dataset.target === 'light' ? 'light' : 'awake';

    dom.savePhaseEditBtn.disabled = true;
    try {
      await createPhaseOverride(
        formatIsoLocal(chosenStart),
        formatIsoLocal(chosenEnd),
        targetState
      );
      closePhaseEditModal();
    } catch (err) {
      showPhaseEditStatus(`Fehler beim Speichern: ${err.message}`, true);
    } finally {
      dom.savePhaseEditBtn.disabled = false;
    }
  }

  function renderWakeItemElement(w) {
    const isSelected = appState.selectedSegId != null && String(w.id) === String(appState.selectedSegId);
    const noSock = w.sock_worn === false;
    const item = document.createElement('div');
    item.className = `wake-item${noSock ? ' is-no-sock' : ''}${isSelected ? ' active' : ''}`;
    item.setAttribute('role', 'listitem');
    item.tabIndex = 0;

    const top = document.createElement('div');
    top.className = 'wake-item-top';

    const titleRow = document.createElement('div');
    titleRow.className = 'wake-item-title-row';

    const timeSpan = document.createElement('span');
    timeSpan.className = 'wake-item-time mono';
    timeSpan.textContent = `${formatTimeHHMM(w.start)} – ${formatTimeHHMM(w.end)}`;

    const srcBadge = document.createElement('span');
    srcBadge.className = `wake-source-badge ${noSock ? 'is-no-sock' : 'is-sock'}`;
    srcBadge.textContent = noSock ? 'Ohne Socke' : 'Mit Socke';

    titleRow.appendChild(timeSpan);
    titleRow.appendChild(srcBadge);

    const durSpan = document.createElement('span');
    durSpan.className = 'wake-item-duration mono';
    durSpan.textContent = formatDurationMin(w.duration_min);

    top.appendChild(titleRow);
    top.appendChild(durSpan);

    const footer = document.createElement('div');
    footer.className = 'wake-item-footer';

    const meta = document.createElement('div');
    if (noSock) {
      meta.className = 'wake-nosock-note';
      meta.textContent = w.note || NO_SOCK_WAKE_NOTE;
    } else {
      meta.className = 'wake-item-meta mono';
      const parts = [];
      if (w.avg_hr != null) parts.push(`Puls ${Math.round(w.avg_hr)}`);
      if (w.min_spo2 != null) parts.push(`SpO₂ ${Math.round(w.min_spo2)}%`);
      if (w.max_movement != null) parts.push(`Bewegung ${Math.round(w.max_movement)}`);
      meta.textContent = parts.join(' · ') || 'Wachphase erkannt';
    }

    const actions = document.createElement('div');
    actions.className = 'wake-item-actions';

    const morningBtn = document.createElement('button');
    morningBtn.type = 'button';
    morningBtn.className = 'wake-morning-btn';
    morningBtn.title = 'Beginn dieser Wachphase als Morgen-Aufwachen (Ende des Nachtschlafes) setzen';
    morningBtn.textContent = '☀️ Aufgestanden';
    morningBtn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      morningBtn.disabled = true;
      setNightBoundaryFromSegment('end', w.start);
    });

    const partialBtn = document.createElement('button');
    partialBtn.type = 'button';
    partialBtn.className = 'wake-partial-btn';
    partialBtn.title = 'Nur einen Teilbereich dieser Wachphase bearbeiten';
    partialBtn.textContent = 'Teilbereich…';
    partialBtn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      openPhaseEditModal({ ...w, state: 'awake' }, 'light');
    });

    const dismissBtn = document.createElement('button');
    dismissBtn.type = 'button';
    dismissBtn.className = 'wake-dismiss-btn';
    dismissBtn.title = 'Ganze Wachphase entfernen (als Schlaf werten)';
    dismissBtn.textContent = '✓ War Schlaf';
    dismissBtn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      dismissBtn.disabled = true;
      dismissWakeEvent(w);
    });

    actions.appendChild(morningBtn);
    actions.appendChild(partialBtn);
    actions.appendChild(dismissBtn);

    footer.appendChild(meta);
    footer.appendChild(actions);

    item.appendChild(top);
    item.appendChild(footer);

    const onToggle = () => {
      if (String(appState.selectedSegId) === String(w.id)) {
        clearSegmentSelection();
      } else {
        selectSegmentAndFocus(w.id, { focusChart: true });
      }
    };
    item.addEventListener('click', onToggle);
    item.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter' || ev.key === ' ') {
        ev.preventDefault();
        onToggle();
      }
    });

    return item;
  }

  function resolveNightDateForBoundary(kind, data) {
    const nb = (data && data.night_boundary) || {};
    if (data && data.mode === 'day24') {
      if (kind === 'end') {
        return nb.morning_night_date || (data.date ? addDaysIso(data.date, -1) : formatDateIso(new Date()));
      }
      return nb.evening_night_date || data.date || formatDateIso(new Date());
    }
    return nb.night_date || (data && data.date) || formatDateIso(new Date());
  }

  async function saveNightBoundary(nightDate, payload) {
    if (!nightDate) return;
    try {
      await apiFetch(`/api/night-boundaries/${encodeURIComponent(nightDate)}`, {
        method: 'PUT',
        body: JSON.stringify(payload)
      });
      await refreshAfterMutation({ preserveSelection: false });
    } catch (err) {
      console.error('Fehler beim Speichern der Nachtschlaf-Grenze:', err);
    }
  }

  async function setNightBoundaryFromSegment(kind, isoTimestamp) {
    const data = appState.windowData;
    if (!data || !isoTimestamp) return;
    const nightDate = resolveNightDateForBoundary(kind, data);
    const payload = kind === 'start' ? { start: isoTimestamp } : { end: isoTimestamp };
    await saveNightBoundary(nightDate, payload);
  }

  function renderNightBoundaryMenu(data) {
    if (!dom.nightBoundaryWrap) return;
    const nb = data && data.night_boundary;
    const hasCandidates = nb && (
      (nb.start_candidates && nb.start_candidates.length > 0) ||
      (nb.end_candidates && nb.end_candidates.length > 0) ||
      nb.start || nb.end
    );
    if (!hasCandidates) {
      dom.nightBoundaryWrap.classList.add('hidden');
      return;
    }

    dom.nightBoundaryWrap.classList.remove('hidden');
    const startTxt = nb.start ? formatTimeHHMM(nb.start) : '--:--';
    const endTxt = nb.end ? formatTimeHHMM(nb.end) : 'offen';
    const manualMark = (nb.start_is_manual || nb.end_is_manual) ? ' · angepasst' : '';
    if (data.mode === 'day24') {
      dom.nightBoundarySummary.textContent = `☀️ Aufgestanden ${endTxt} · 🌙 Nachtstart ${startTxt}${manualMark}`;
    } else {
      dom.nightBoundarySummary.textContent = `🌙 Nachtschlaf: ${startTxt} – ${endTxt}${manualMark}`;
    }

    if (dom.nbResetStartBtn) {
      dom.nbResetStartBtn.classList.toggle('hidden', !nb.start_is_manual);
    }
    if (dom.nbResetEndBtn) {
      dom.nbResetEndBtn.classList.toggle('hidden', !nb.end_is_manual);
    }

    // Start candidates (detected sleep episodes)
    if (dom.nbStartChips) {
      dom.nbStartChips.innerHTML = '';
      const starts = nb.start_candidates || [];
      if (starts.length === 0) {
        dom.nbStartChips.innerHTML = '<span class="nb-empty">Noch keine Schlafphase erkannt</span>';
      } else {
        const startNightDate = resolveNightDateForBoundary('start', data);
        for (const c of starts) {
          const isActive = nb.start && c.iso === nb.start;
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.className = `nb-chip mono${isActive ? ' is-active' : ''}`;
          btn.innerHTML = `<span>${c.label}</span><span class="nb-chip-sub">(${formatDurationMin(c.duration_min)})</span>`;
          btn.addEventListener('click', () => saveNightBoundary(startNightDate, { start: c.iso }));
          dom.nbStartChips.appendChild(btn);
        }
      }
    }

    // End candidates (detected wake phases)
    if (dom.nbEndChips) {
      dom.nbEndChips.innerHTML = '';
      const ends = nb.end_candidates || [];
      if (ends.length === 0) {
        dom.nbEndChips.innerHTML = '<span class="nb-empty">Noch keine Aufwachphase erkannt</span>';
      } else {
        const endNightDate = resolveNightDateForBoundary('end', data);
        for (const c of ends) {
          const isActive = nb.end && c.iso === nb.end;
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.className = `nb-chip mono${isActive ? ' is-active' : ''}`;
          btn.innerHTML = `<span>${c.label}</span><span class="nb-chip-sub">(${formatDurationMin(c.duration_min)})</span>`;
          btn.addEventListener('click', () => saveNightBoundary(endNightDate, { end: c.iso }));
          dom.nbEndChips.appendChild(btn);
        }
      }
    }
  }

  function renderWakeEventsList(data) {
    const wakes = data.wake_events || [];
    const wakeCount = (data.summary && data.summary.wake_count != null) ? data.summary.wake_count : wakes.length;
    dom.wakeCountBadge.textContent = String(wakeCount);
    dom.wakeEventsList.innerHTML = '';

    const nb = data.night_boundary || {};
    let nightRangeTxt = '';
    if (data.mode === 'night' && nb.start) {
      const s = formatTimeHHMM(nb.start);
      const e = nb.end ? formatTimeHHMM(nb.end) : 'offen';
      nightRangeTxt = ` (${s}–${e})`;
    } else if (data.mode === 'day24' && (nb.end || nb.start)) {
      const parts = [];
      if (nb.end) parts.push(`bis ${formatTimeHHMM(nb.end)}`);
      if (nb.start) parts.push(`ab ${formatTimeHHMM(nb.start)}`);
      if (parts.length) nightRangeTxt = ` (${parts.join(', ')})`;
    }

    if (wakes.length === 0) {
      const empty = document.createElement('div');
      empty.className = 'empty-state';
      empty.textContent = 'Durchgeschlafen – keine Wachphasen in diesem Zeitraum erkannt.';
      dom.wakeEventsList.appendChild(empty);
    } else {
      const nightWakes = wakes.filter((w) => getWakePeriod(w) === 'night');
      const dayWakes = wakes.filter((w) => getWakePeriod(w) === 'day');

      if (nightWakes.length > 0) {
        const hdr = document.createElement('div');
        hdr.className = 'wake-group-header';
        hdr.innerHTML = `<span>🌙 Nächtliches Aufwachen${nightRangeTxt}</span><span class="wake-group-count mono">${nightWakes.length}×</span>`;
        dom.wakeEventsList.appendChild(hdr);
        for (const w of nightWakes) {
          dom.wakeEventsList.appendChild(renderWakeItemElement(w));
        }
      }

      if (dayWakes.length > 0) {
        const hdr = document.createElement('div');
        hdr.className = 'wake-group-header';
        hdr.innerHTML = `<span>☀️ Wach am Tag</span><span class="wake-group-count mono">${dayWakes.length}×</span>`;
        dom.wakeEventsList.appendChild(hdr);
        for (const w of dayWakes) {
          dom.wakeEventsList.appendChild(renderWakeItemElement(w));
        }
      }
    }

    renderIgnoredWakes(data.ignored_wakes || []);
  }

  function renderIgnoredWakes(ignoredList) {
    if (!ignoredList || ignoredList.length === 0) {
      dom.ignoredWakesSection.classList.add('hidden');
      dom.ignoredWakesList.innerHTML = '';
      appState.ignoredWakesExpanded = false;
      return;
    }

    dom.ignoredWakesSection.classList.remove('hidden');
    const count = ignoredList.length;
    dom.ignoredWakesSummary.textContent = `${count} manuelle ${count === 1 ? 'Korrektur' : 'Korrekturen'} · Rückgängig`;
    dom.ignoredWakesToggle.setAttribute('aria-expanded', appState.ignoredWakesExpanded ? 'true' : 'false');
    dom.ignoredWakesList.classList.toggle('hidden', !appState.ignoredWakesExpanded);

    dom.ignoredWakesList.innerHTML = '';
    for (const iw of ignoredList) {
      const row = document.createElement('div');
      row.className = 'ignored-wake-row';

      const target = String(iw.target_state || iw.override_state || 'light').toLowerCase();
      const isMarkedAwake = target === 'awake';

      const infoWrap = document.createElement('div');
      infoWrap.className = 'override-row-info';

      const badge = document.createElement('span');
      badge.className = `override-dir-badge ${isMarkedAwake ? 'override-dir-awake' : 'override-dir-sleep'}`;
      badge.textContent = isMarkedAwake ? 'Schlaf → Wach' : 'Wach → Schlaf';

      const info = document.createElement('span');
      info.className = 'mono';
      const durTxt = iw.duration_min != null ? ` (${formatDurationMin(iw.duration_min)})` : '';
      info.textContent = `${formatTimeHHMM(iw.start)} – ${formatTimeHHMM(iw.end)}${durTxt}`;

      infoWrap.appendChild(badge);
      infoWrap.appendChild(info);

      const restoreBtn = document.createElement('button');
      restoreBtn.type = 'button';
      restoreBtn.className = 'ignored-restore-btn';
      restoreBtn.textContent = 'Rückgängig';
      const ovId = iw.override_id ?? iw.id;
      restoreBtn.addEventListener('click', () => {
        restoreBtn.disabled = true;
        restoreWakeOverride(ovId);
      });

      row.appendChild(infoWrap);
      row.appendChild(restoreBtn);
      dom.ignoredWakesList.appendChild(row);
    }
  }

  // =========================================================================
  // Live Nap Timer & Manual Nap Modal (Add / Edit / Delete)
  // =========================================================================

  async function handleNapTimerClick() {
    const activeNap = appState.predictions && appState.predictions.active_nap;
    dom.napTimerBtn.disabled = true;
    try {
      const nowIso = formatIsoLocal(new Date());
      if (activeNap) {
        const napId = activeNap.manual_nap_id ?? activeNap.nap_id ?? activeNap.id;
        await apiFetch(`/api/naps/${encodeURIComponent(napId)}`, {
          method: 'PUT',
          body: JSON.stringify({ end: nowIso })
        });
      } else {
        await apiFetch('/api/naps', {
          method: 'POST',
          body: JSON.stringify({ start: nowIso, end: null, note: '' })
        });
      }
      await refreshAfterMutation({ preserveSelection: false });
    } catch (err) {
      console.error('Fehler beim Nickerchen-Timer:', err);
    } finally {
      dom.napTimerBtn.disabled = false;
    }
  }

  function showNapStatus(msg, isError = true) {
    dom.napModalStatus.textContent = msg;
    dom.napModalStatus.className = `settings-status ${isError ? 'is-error' : 'is-ok'}`;
    dom.napModalStatus.classList.remove('hidden');
  }

  function hideNapStatus() {
    dom.napModalStatus.classList.add('hidden');
  }

  function syncQuickChipsUI() {
    const val = dom.napNote.value.trim().toLowerCase();
    dom.napQuickChips.querySelectorAll('.quick-chip').forEach((chip) => {
      chip.classList.toggle('active', chip.dataset.chip.toLowerCase() === val);
    });
  }

  function openNapModal(napToEdit = null) {
    hideNapStatus();
    appState.editingNap = napToEdit || null;

    if (napToEdit) {
      dom.napModalTitle.textContent = 'Nickerchen bearbeiten';
      const st = new Date(napToEdit.start);
      const en = napToEdit.end ? new Date(napToEdit.end) : null;
      dom.napDate.value = !Number.isNaN(st.getTime()) ? formatDateIso(st) : getPredictionDate();
      dom.napStart.value = !Number.isNaN(st.getTime()) ? `${pad2(st.getHours())}:${pad2(st.getMinutes())}` : '';
      dom.napEnd.value = (en && !Number.isNaN(en.getTime()) && !napToEdit.is_active)
        ? `${pad2(en.getHours())}:${pad2(en.getMinutes())}`
        : '';
      dom.napNote.value = napToEdit.note || '';
      dom.deleteNapBtn.classList.remove('hidden');
    } else {
      dom.napModalTitle.textContent = 'Nickerchen hinzufügen';
      const now = new Date();
      const startDef = new Date(now.getTime() - 45 * 60000);
      dom.napDate.value = getPredictionDate();
      dom.napStart.value = `${pad2(startDef.getHours())}:${pad2(startDef.getMinutes())}`;
      dom.napEnd.value = `${pad2(now.getHours())}:${pad2(now.getMinutes())}`;
      dom.napNote.value = '';
      dom.deleteNapBtn.classList.add('hidden');
    }

    syncQuickChipsUI();
    dom.napModal.classList.remove('hidden');
  }

  function closeNapModal() {
    dom.napModal.classList.add('hidden');
    appState.editingNap = null;
  }

  async function handleSaveNap(ev) {
    ev.preventDefault();
    hideNapStatus();

    const dateStr = dom.napDate.value;
    const startTime = dom.napStart.value;
    const endTime = dom.napEnd.value;
    const note = dom.napNote.value.trim();

    if (!dateStr || !startTime) {
      showNapStatus('Bitte Datum und Beginn angeben.');
      return;
    }

    const startIso = `${dateStr}T${startTime}:00`;
    let endIso = endTime ? `${dateStr}T${endTime}:00` : null;

    if (endIso && new Date(endIso) <= new Date(startIso)) {
      showNapStatus('Die Endzeit muss nach der Startzeit liegen.');
      return;
    }

    dom.saveNapBtn.disabled = true;
    try {
      if (appState.editingNap) {
        const napId = appState.editingNap.manual_nap_id ?? appState.editingNap.nap_id ?? appState.editingNap.id;
        await apiFetch(`/api/naps/${encodeURIComponent(napId)}`, {
          method: 'PUT',
          body: JSON.stringify({ start: startIso, end: endIso, note })
        });
      } else {
        await apiFetch('/api/naps', {
          method: 'POST',
          body: JSON.stringify({ start: startIso, end: endIso, note })
        });
      }
      closeNapModal();
      await refreshAfterMutation({ preserveSelection: false });
    } catch (err) {
      showNapStatus(`Speichern fehlgeschlagen: ${err.message}`);
    } finally {
      dom.saveNapBtn.disabled = false;
    }
  }

  async function handleDeleteNap() {
    if (!appState.editingNap) return;
    const napId = appState.editingNap.manual_nap_id ?? appState.editingNap.nap_id ?? appState.editingNap.id;
    dom.deleteNapBtn.disabled = true;
    try {
      await apiFetch(`/api/naps/${encodeURIComponent(napId)}`, {
        method: 'DELETE'
      });
      closeNapModal();
      await refreshAfterMutation({ preserveSelection: false });
    } catch (err) {
      showNapStatus(`Löschen fehlgeschlagen: ${err.message}`);
    } finally {
      dom.deleteNapBtn.disabled = false;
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
      const fill = w.sock_worn === false ? 'var(--chart-wake-nosock-band)' : 'var(--chart-wake-band)';
      svg.appendChild(createSvgEl('rect', {
        x: x.toFixed(2),
        y: 0,
        width: wPx.toFixed(2),
        height,
        fill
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
      dom.settingBirthdate.value = s.baby_birthdate || '';
      const sensVal = String(s.wake_sensitivity || 'balanced').toLowerCase();
      dom.settingWakeSensitivity.value = ['sensitive', 'balanced', 'strict'].includes(sensVal) ? sensVal : 'balanced';
      dom.settingWakeMinDur.value = s.wake_min_duration_min ?? 5;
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
      baby_birthdate: dom.settingBirthdate.value || null,
      wake_sensitivity: dom.settingWakeSensitivity.value || 'balanced',
      wake_min_duration_min: Math.max(1, Math.min(20, Number(dom.settingWakeMinDur.value) || 5)),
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
      await refreshAllData({ preserveSelection: false });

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

  function switchTab(tabName) {
    const valid = ['circle', 'dayplan', 'phases', 'charts'];
    const target = valid.includes(tabName) ? tabName : 'circle';
    appState.activeTab = target;

    dom.tabPanels.forEach((panel) => {
      const isActive = panel.dataset.tabPanel === target;
      panel.classList.toggle('hidden', !isActive);
      panel.classList.toggle('is-active', isActive);
    });

    if (dom.bottomNav) {
      dom.bottomNav.querySelectorAll('.bottom-nav-item').forEach((btn) => {
        const isActive = btn.dataset.tab === target;
        btn.classList.toggle('active', isActive);
        btn.setAttribute('aria-selected', isActive ? 'true' : 'false');
      });
    }

    if (target === 'phases' && appState.windowData && appState.dirtyTabs.phases) {
      renderSummary(appState.windowData);
      renderWakeEventsList(appState.windowData);
      appState.dirtyTabs.phases = false;
    }

    if (target === 'charts' && appState.windowData && appState.dirtyTabs.charts) {
      updateZoomControlsUI();
      renderDetailCharts(appState.windowData);
      appState.dirtyTabs.charts = false;
    }

    window.scrollTo({ top: 0, behavior: 'instant' });
  }

  async function handleResetDemo() {
    hideSettingsStatus();
    dom.resetDemoBtn.disabled = true;
    dom.resetDemoBtn.textContent = 'Erzeuge Demo-Daten…';
    try {
      await apiFetch('/api/demo/reset', { method: 'POST' });
      appState.date = null;
      appState.selectedSegId = null;
      appState.selectedPrediction = null;
      await refreshAllData({ preserveSelection: false });
      showSettingsStatus('Neue Demo-Daten wurden erzeugt.', false);
    } catch (err) {
      showSettingsStatus(`Fehler beim Zurücksetzen: ${err.message}`, true);
    } finally {
      dom.resetDemoBtn.disabled = false;
      dom.resetDemoBtn.textContent = 'Neue Demo-Daten erzeugen';
    }
  }

  async function handleClearDemo() {
    hideSettingsStatus();
    const ok = window.confirm(
      'Alle gespeicherten Demo-Daten löschen? Echte Owlet-Messwerte, Einstellungen, manuelle Nickerchen und Korrekturen bleiben erhalten.'
    );
    if (!ok) return;

    dom.clearDemoBtn.disabled = true;
    dom.clearDemoBtn.textContent = 'Lösche Demo-Daten…';
    try {
      await apiFetch('/api/demo/clear', { method: 'POST' });
      appState.date = null;
      appState.selectedSegId = null;
      appState.selectedPrediction = null;
      await refreshAllData({ preserveSelection: false });
      showSettingsStatus('Demo-Daten wurden gelöscht.', false);
    } catch (err) {
      showSettingsStatus(`Fehler beim Löschen: ${err.message}`, true);
    } finally {
      dom.clearDemoBtn.disabled = false;
      dom.clearDemoBtn.textContent = 'Demo-Daten löschen';
    }
  }

  // =========================================================================
  // Anonymized LLM Export & AI Profile Import Modal (Gemini / Claude, 100% Free)
  // =========================================================================

  function showLlmStatus(message, isError = false) {
    if (!dom.llmModalStatus) return;
    dom.llmModalStatus.textContent = message;
    dom.llmModalStatus.className = `settings-status ${isError ? 'is-error' : 'is-ok'}`;
    dom.llmModalStatus.classList.remove('hidden');
  }

  function hideLlmStatus() {
    if (dom.llmModalStatus) dom.llmModalStatus.classList.add('hidden');
  }

  async function copyTextToClipboard(text) {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
    // Fallback for plain HTTP LAN URLs (e.g. http://192.168.x.x:8080)
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.left = '-9999px';
    ta.style.top = '0';
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    let ok = false;
    try {
      ok = document.execCommand('copy');
    } finally {
      document.body.removeChild(ta);
    }
    return ok;
  }

  function triggerFileDownload(filename, content, mimeType) {
    const blob = new Blob([content], { type: mimeType });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function renderAiProfileCard(container, profile, { isPreview = false, meta = null } = {}) {
    if (!container || !profile) {
      if (container) {
        container.classList.add('hidden');
        container.innerHTML = '';
      }
      return;
    }

    const wwStr = (profile.wake_windows_min || []).map((w) => `${w}m`).join(' → ');
    const durStr = (profile.nap_durations_min || []).map((d) => `${d}m`).join(', ');
    const bedStr = `${profile.bedtime_earliest || '18:15'} – ${profile.bedtime_latest || '21:00'} Uhr`;

    let headerRight = '';
    if (isPreview) {
      headerRight = '<span class="dayplan-note-chip">Vorschau · gültig</span>';
    } else {
      const pct = meta ? (meta.effective_weight_pct ?? 0) : (profile.effective_weight_pct ?? 0);
      const fadedOut = Boolean((meta && meta.is_faded_out) || profile.is_faded_out || pct <= 0);
      const staleMark = fadedOut
        ? '<span class="dayplan-ai-banner-stale">Ausgeschlichen (0 %)</span>'
        : `<span class="mono" style="opacity:0.8">Einfluss: ${pct} %</span>`;
      headerRight = `
        <div style="display:flex;align-items:center;gap:8px;">
          ${staleMark}
          <button type="button" id="ai-delete-profile-btn" class="nb-reset-btn" title="KI-Profil entfernen und auf Standard zurücksetzen">Entfernen</button>
        </div>
      `;
    }

    const tipsHtml = Array.isArray(profile.tips) && profile.tips.length > 0
      ? `<ul class="ai-profile-tips">${profile.tips.map((t) => `<li>${escapeHtml(t)}</li>`).join('')}</ul>`
      : '';

    container.innerHTML = `
      <div class="ai-profile-header">
        <span class="ai-profile-title">${isPreview ? '✓ Erkannte KI-Parameter' : '✨ Aktives KI-Schlafprofil'}</span>
        ${headerRight}
      </div>
      <div class="ai-profile-grid">
        <div class="ai-profile-kv">
          <span class="ai-profile-kv-label">Wachfenster (Min.)</span>
          <span class="ai-profile-kv-val mono">${escapeHtml(wwStr)}</span>
        </div>
        <div class="ai-profile-kv">
          <span class="ai-profile-kv-label">Nickerchen-Dauer (${profile.nap_count}×)</span>
          <span class="ai-profile-kv-val mono">${escapeHtml(durStr)}</span>
        </div>
        <div class="ai-profile-kv">
          <span class="ai-profile-kv-label">Ziel-Bettzeitfenster</span>
          <span class="ai-profile-kv-val mono">${escapeHtml(bedStr)}</span>
        </div>
      </div>
      ${profile.summary ? `<div class="ai-profile-summary">${escapeHtml(profile.summary)}</div>` : ''}
      ${tipsHtml}
    `;
    container.classList.remove('hidden');

    if (!isPreview) {
      const delBtn = container.querySelector('#ai-delete-profile-btn');
      if (delBtn) {
        delBtn.addEventListener('click', handleDeleteAiProfile);
      }
    }
  }

  async function loadActiveAiProfile() {
    try {
      const data = await apiFetch('/api/ai-profile');
      appState.aiProfile = data;
      if (data && data.active && data.profile) {
        renderAiProfileCard(dom.aiProfileActiveCard, data.profile, { isPreview: false, meta: data });
      } else if (dom.aiProfileActiveCard) {
        dom.aiProfileActiveCard.classList.add('hidden');
        dom.aiProfileActiveCard.innerHTML = '';
      }
    } catch (_) {
      if (dom.aiProfileActiveCard) dom.aiProfileActiveCard.classList.add('hidden');
    }
  }

  async function handlePreviewAiProfile() {
    hideLlmStatus();
    const rawText = (dom.aiImportInput && dom.aiImportInput.value || '').trim();
    if (!rawText) {
      showLlmStatus('Bitte zuerst die KI-Antwort oder den JSON-Block einfügen.', true);
      return;
    }
    if (dom.aiPreviewBtn) dom.aiPreviewBtn.disabled = true;
    try {
      const res = await apiFetch('/api/ai-profile/preview', {
        method: 'POST',
        body: JSON.stringify({ raw_text: rawText })
      });
      renderAiProfileCard(dom.aiImportPreview, res.profile, { isPreview: true });
      showLlmStatus('JSON erfolgreich erkannt! Prüfe die Werte und klicke auf „Für Vorhersagen übernehmen“.', false);
    } catch (err) {
      if (dom.aiImportPreview) dom.aiImportPreview.classList.add('hidden');
      showLlmStatus(err.message || 'Konnte kein gültiges KI-Profil erkennen.', true);
    } finally {
      if (dom.aiPreviewBtn) dom.aiPreviewBtn.disabled = false;
    }
  }

  async function handleApplyAiProfile() {
    hideLlmStatus();
    const rawText = (dom.aiImportInput && dom.aiImportInput.value || '').trim();
    if (!rawText) {
      showLlmStatus('Bitte zuerst die KI-Antwort oder den JSON-Block einfügen.', true);
      return;
    }
    if (dom.aiApplyBtn) dom.aiApplyBtn.disabled = true;
    try {
      const res = await apiFetch('/api/ai-profile', {
        method: 'POST',
        body: JSON.stringify({ raw_text: rawText })
      });
      appState.aiProfile = res;
      if (res && res.profile) {
        renderAiProfileCard(dom.aiProfileActiveCard, res.profile, { isPreview: false, meta: res });
      }
      if (dom.aiImportPreview) dom.aiImportPreview.classList.add('hidden');
      if (dom.aiImportInput) dom.aiImportInput.value = '';
      clearClientCaches();
      await fetchPredictions();
      showLlmStatus('KI-Schlafprofil gespeichert! Die Nickerchen- & Bettzeit-Prognose nutzt ab sofort diese Werte.', false);
    } catch (err) {
      showLlmStatus(err.message || 'Import fehlgeschlagen.', true);
    } finally {
      if (dom.aiApplyBtn) dom.aiApplyBtn.disabled = false;
    }
  }

  async function handleDeleteAiProfile() {
    hideLlmStatus();
    try {
      await apiFetch('/api/ai-profile', { method: 'DELETE' });
      appState.aiProfile = { active: false, profile: null };
      if (dom.aiProfileActiveCard) {
        dom.aiProfileActiveCard.classList.add('hidden');
        dom.aiProfileActiveCard.innerHTML = '';
      }
      clearClientCaches();
      await fetchPredictions();
      showLlmStatus('KI-Profil entfernt. Die App nutzt wieder deine lokalen Daten & Alters-Richtwerte.', false);
    } catch (err) {
      showLlmStatus(`Entfernen fehlgeschlagen: ${err.message}`, true);
    }
  }

  function switchLlmTab(tabName) {
    const target = tabName === 'import' ? 'import' : 'export';
    appState.llmTab = target;
    hideLlmStatus();
    if (dom.llmTabSwitch) {
      dom.llmTabSwitch.querySelectorAll('.segmented-btn').forEach((btn) => {
        const active = btn.dataset.llmTab === target;
        btn.classList.toggle('active', active);
        btn.setAttribute('aria-selected', active ? 'true' : 'false');
      });
    }
    if (dom.llmPanelExport) dom.llmPanelExport.classList.toggle('hidden', target !== 'export');
    if (dom.llmPanelImport) dom.llmPanelImport.classList.toggle('hidden', target !== 'import');

    if (target === 'import') {
      loadActiveAiProfile();
    } else if (!appState.llmExportData) {
      loadLlmExport();
    }
  }

  async function loadLlmExport() {
    hideLlmStatus();
    if (!dom.llmPreviewText || !dom.llmStatsBar) return;

    dom.llmStatsBar.textContent = 'Erstelle anonymisierten Export…';
    dom.llmPreviewText.value = '';
    dom.llmCopyBtn.disabled = true;
    dom.llmOpenGeminiBtn.disabled = true;
    dom.llmOpenClaudeBtn.disabled = true;
    dom.llmDownloadTxtBtn.disabled = true;
    dom.llmDownloadJsonBtn.disabled = true;

    try {
      const params = new URLSearchParams({
        days: String(appState.llmDays),
        include_notes: appState.llmIncludeNotes ? 'true' : 'false'
      });
      const data = await apiFetch(`/api/export/llm?${params.toString()}`);
      appState.llmExportData = data;
      const st = data.stats || {};
      dom.llmPreviewText.value = data.prompt_markdown || '';
      dom.llmStatsBar.textContent =
        `${st.days_with_data ?? 0} Tage mit Daten · ${st.total_naps ?? 0} Nickerchen · ` +
        `${st.total_night_wakes ?? 0}× nachts wach · ca. ${st.approx_tokens ?? 0} Tokens`;

      const hasPrompt = Boolean(data.prompt_markdown);
      dom.llmCopyBtn.disabled = !hasPrompt;
      dom.llmOpenGeminiBtn.disabled = !hasPrompt;
      dom.llmOpenClaudeBtn.disabled = !hasPrompt;
      dom.llmDownloadTxtBtn.disabled = !hasPrompt;
      dom.llmDownloadJsonBtn.disabled = !data.anonymized_data;
    } catch (err) {
      dom.llmStatsBar.textContent = 'Export konnte nicht geladen werden.';
      showLlmStatus(`Fehler beim Erstellen des Exports: ${err.message}`, true);
    }
  }

  function openLlmModal(initialTab = 'export') {
    if (!dom.llmModal) return;
    if (dom.llmIncludeNotes) {
      dom.llmIncludeNotes.checked = appState.llmIncludeNotes;
    }
    if (dom.llmDaysSwitch) {
      dom.llmDaysSwitch.querySelectorAll('.segmented-btn').forEach((btn) => {
        btn.classList.toggle('active', Number(btn.dataset.days) === appState.llmDays);
      });
    }
    dom.llmModal.classList.remove('hidden');
    switchLlmTab(initialTab);
    if (initialTab === 'export') {
      loadLlmExport();
    }
  }

  function closeLlmModal() {
    if (dom.llmModal) dom.llmModal.classList.add('hidden');
  }

  async function handleCopyLlmPrompt(openUrl = null, targetName = '') {
    const text = (appState.llmExportData && appState.llmExportData.prompt_markdown) || dom.llmPreviewText.value;
    if (!text) return;
    try {
      const copied = await copyTextToClipboard(text);
      if (openUrl) {
        window.open(openUrl, '_blank', 'noopener,noreferrer');
        showLlmStatus(
          copied
            ? `Anonymisierter Prompt kopiert! Einfach in ${targetName} einfügen und danach die Antwort unter „KI-Analyse importieren“ einfügen.`
            : `${targetName} geöffnet. Falls Kopieren blockiert wurde, bitte Text oben manuell kopieren.`,
          !copied
        );
      } else {
        showLlmStatus(
          copied
            ? 'Anonymisierter Prompt in die Zwischenablage kopiert! Einfach in Gemini oder Claude einfügen.'
            : 'Automatisches Kopieren nicht möglich – bitte Text im Vorschaufeld markieren und kopieren.',
          !copied
        );
      }
    } catch (_) {
      if (openUrl) window.open(openUrl, '_blank', 'noopener,noreferrer');
      showLlmStatus('Bitte Text im Vorschaufeld markieren und manuell kopieren.', true);
    }
  }

  // =========================================================================
  // Event Wiring & App Bootstrap
  // =========================================================================

  function bindEvents() {
    // Bottom navigation tabs
    if (dom.bottomNav) {
      dom.bottomNav.addEventListener('click', (ev) => {
        const btn = ev.target.closest('.bottom-nav-item');
        if (!btn || !btn.dataset.tab) return;
        switchTab(btn.dataset.tab);
      });
    }

    dom.themeToggle.addEventListener('click', () => {
      const next = dom.html.dataset.theme === 'light' ? 'dark' : 'light';
      applyTheme(next);
    });

    if (dom.llmExportBtn) {
      dom.llmExportBtn.addEventListener('click', () => openLlmModal('export'));
    }
    if (dom.dayplanLlmBtn) {
      dom.dayplanLlmBtn.addEventListener('click', () => openLlmModal('export'));
    }
    if (dom.closeLlmBtn) {
      dom.closeLlmBtn.addEventListener('click', closeLlmModal);
    }
    if (dom.llmModal) {
      dom.llmModal.addEventListener('click', (ev) => {
        if (ev.target === dom.llmModal) closeLlmModal();
      });
    }
    if (dom.llmTabSwitch) {
      dom.llmTabSwitch.addEventListener('click', (ev) => {
        const btn = ev.target.closest('.segmented-btn');
        if (!btn || !btn.dataset.llmTab) return;
        switchLlmTab(btn.dataset.llmTab);
      });
    }
    if (dom.aiPreviewBtn) {
      dom.aiPreviewBtn.addEventListener('click', handlePreviewAiProfile);
    }
    if (dom.aiApplyBtn) {
      dom.aiApplyBtn.addEventListener('click', handleApplyAiProfile);
    }
    if (dom.llmDaysSwitch) {
      dom.llmDaysSwitch.addEventListener('click', (ev) => {
        const btn = ev.target.closest('.segmented-btn');
        if (!btn || btn.dataset.days == null) return;
        const nextDays = Number(btn.dataset.days);
        if (Number.isNaN(nextDays) || nextDays === appState.llmDays) return;
        appState.llmDays = nextDays;
        dom.llmDaysSwitch.querySelectorAll('.segmented-btn').forEach((b) => {
          b.classList.toggle('active', Number(b.dataset.days) === appState.llmDays);
        });
        loadLlmExport();
      });
    }
    if (dom.llmIncludeNotes) {
      dom.llmIncludeNotes.addEventListener('change', () => {
        appState.llmIncludeNotes = Boolean(dom.llmIncludeNotes.checked);
        loadLlmExport();
      });
    }
    if (dom.llmCopyBtn) {
      dom.llmCopyBtn.addEventListener('click', () => handleCopyLlmPrompt());
    }
    if (dom.llmOpenGeminiBtn) {
      dom.llmOpenGeminiBtn.addEventListener('click', () => handleCopyLlmPrompt('https://gemini.google.com/app', 'Gemini'));
    }
    if (dom.llmOpenClaudeBtn) {
      dom.llmOpenClaudeBtn.addEventListener('click', () => handleCopyLlmPrompt('https://claude.ai/new', 'Claude'));
    }
    if (dom.llmDownloadTxtBtn) {
      dom.llmDownloadTxtBtn.addEventListener('click', () => {
        const text = (appState.llmExportData && appState.llmExportData.prompt_markdown) || dom.llmPreviewText.value;
        if (!text) return;
        const stamp = formatDateIso(new Date());
        triggerFileDownload(`schlafanalyse-anonym-${stamp}.txt`, text, 'text/plain;charset=utf-8');
        showLlmStatus('Anonymisierter Prompt als .txt heruntergeladen.', false);
      });
    }
    if (dom.llmDownloadJsonBtn) {
      dom.llmDownloadJsonBtn.addEventListener('click', () => {
        const obj = appState.llmExportData && appState.llmExportData.anonymized_data;
        if (!obj) return;
        const stamp = formatDateIso(new Date());
        triggerFileDownload(`schlafdaten-anonym-${stamp}.json`, JSON.stringify(obj, null, 2), 'application/json;charset=utf-8');
        showLlmStatus('Anonymisierte Rohdaten als .json heruntergeladen.', false);
      });
    }

    dom.refreshBtn.addEventListener('click', async () => {
      dom.refreshBtn.classList.add('spinning');
      try {
        await refreshAllData({ preserveSelection: true });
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

    // Nap Modal & Live Timer events
    dom.napTimerBtn.addEventListener('click', handleNapTimerClick);
    dom.addNapBtn.addEventListener('click', () => openNapModal(null));
    if (dom.recalculatePredictionsBtn) {
      dom.recalculatePredictionsBtn.addEventListener('click', recalculatePredictionsOnDemand);
    }
    dom.closeNapBtn.addEventListener('click', closeNapModal);
    dom.cancelNapBtn.addEventListener('click', closeNapModal);
    dom.napModal.addEventListener('click', (ev) => {
      if (ev.target === dom.napModal) closeNapModal();
    });
    dom.napForm.addEventListener('submit', handleSaveNap);
    dom.deleteNapBtn.addEventListener('click', handleDeleteNap);

    dom.napQuickChips.addEventListener('click', (ev) => {
      const chip = ev.target.closest('.quick-chip');
      if (!chip || !chip.dataset.chip) return;
      if (dom.napNote.value.trim().toLowerCase() === chip.dataset.chip.toLowerCase()) {
        dom.napNote.value = '';
      } else {
        dom.napNote.value = chip.dataset.chip;
      }
      syncQuickChipsUI();
    });
    dom.napNote.addEventListener('input', syncQuickChipsUI);

    // Phase Edit Modal events (partial & sleep<->wake conversion)
    dom.closePhaseEditBtn.addEventListener('click', closePhaseEditModal);
    dom.cancelPhaseEditBtn.addEventListener('click', closePhaseEditModal);
    dom.phaseEditModal.addEventListener('click', (ev) => {
      if (ev.target === dom.phaseEditModal) closePhaseEditModal();
    });
    dom.phaseTargetSwitch.addEventListener('click', (ev) => {
      const btn = ev.target.closest('.segmented-btn');
      if (!btn || !btn.dataset.target) return;
      setPhaseTargetUI(btn.dataset.target);
    });
    dom.phaseEditForm.addEventListener('submit', handleSavePhaseEdit);

    // Ignored wakes / manual corrections collapsible toggle
    dom.ignoredWakesToggle.addEventListener('click', () => {
      appState.ignoredWakesExpanded = !appState.ignoredWakesExpanded;
      dom.ignoredWakesToggle.setAttribute('aria-expanded', appState.ignoredWakesExpanded ? 'true' : 'false');
      dom.ignoredWakesList.classList.toggle('hidden', !appState.ignoredWakesExpanded);
    });

    // Circle center action buttons
    dom.centerDismissWakeBtn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      const sel = findSegmentById(appState.selectedSegId);
      if (sel && sel.state === 'awake') {
        dismissWakeEvent(sel);
      }
    });

    dom.centerMarkAwakeBtn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      const sel = findSegmentById(appState.selectedSegId);
      if (sel && (sel.state === 'deep' || sel.state === 'light')) {
        markSleepAsAwake(sel);
      }
    });

    dom.centerPartialEditBtn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      const sel = findSegmentById(appState.selectedSegId);
      if (sel && (sel.state === 'awake' || sel.state === 'deep' || sel.state === 'light')) {
        openPhaseEditModal(sel);
      }
    });

    if (dom.centerSetNightStartBtn) {
      dom.centerSetNightStartBtn.addEventListener('click', (ev) => {
        ev.stopPropagation();
        const sel = findSegmentById(appState.selectedSegId);
        if (sel && (sel.state === 'deep' || sel.state === 'light') && sel.start) {
          setNightBoundaryFromSegment('start', sel.start);
        }
      });
    }

    if (dom.centerSetNightEndBtn) {
      dom.centerSetNightEndBtn.addEventListener('click', (ev) => {
        ev.stopPropagation();
        const sel = findSegmentById(appState.selectedSegId);
        if (sel && sel.state === 'awake' && sel.start) {
          setNightBoundaryFromSegment('end', sel.start);
        }
      });
    }

    if (dom.nightBoundaryToggle && dom.nightBoundaryMenu) {
      dom.nightBoundaryToggle.addEventListener('click', () => {
        const isHidden = dom.nightBoundaryMenu.classList.toggle('hidden');
        dom.nightBoundaryToggle.setAttribute('aria-expanded', isHidden ? 'false' : 'true');
      });
    }

    if (dom.nbResetStartBtn) {
      dom.nbResetStartBtn.addEventListener('click', () => {
        const nd = resolveNightDateForBoundary('start', appState.windowData);
        saveNightBoundary(nd, { start: null });
      });
    }

    if (dom.nbResetEndBtn) {
      dom.nbResetEndBtn.addEventListener('click', () => {
        const nd = resolveNightDateForBoundary('end', appState.windowData);
        saveNightBoundary(nd, { end: null });
      });
    }

    dom.centerEditNapBtn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      const sel = findSegmentById(appState.selectedSegId);
      if (sel && (sel.is_manual || sel.source === 'manual' || sel.manual_nap_id != null || sel.nap_id != null)) {
        openNapModal(sel);
      }
    });

    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape') {
        if (!dom.settingsModal.classList.contains('hidden')) closeSettingsModal();
        if (!dom.napModal.classList.contains('hidden')) closeNapModal();
        if (!dom.phaseEditModal.classList.contains('hidden')) closePhaseEditModal();
        if (dom.llmModal && !dom.llmModal.classList.contains('hidden')) closeLlmModal();
        if (dom.nightBoundaryMenu && !dom.nightBoundaryMenu.classList.contains('hidden')) {
          dom.nightBoundaryMenu.classList.add('hidden');
          if (dom.nightBoundaryToggle) dom.nightBoundaryToggle.setAttribute('aria-expanded', 'false');
        }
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
    dom.clearDemoBtn.addEventListener('click', handleClearDemo);

    // Mode switch (Nacht / 24h-Tag)
    dom.modeSwitch.addEventListener('click', (ev) => {
      const btn = ev.target.closest('.segmented-btn');
      if (!btn || !btn.dataset.mode || btn.dataset.mode === appState.mode) return;
      appState.mode = btn.dataset.mode;
      appState.date = null;
      appState.selectedSegId = null;
      appState.selectedPrediction = null;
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
      fetchPredictions();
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

    await refreshAllData({ preserveSelection: false });

    // Poll /api/live every 5 seconds
    appState.liveTimer = setInterval(fetchLive, 5000);

    // Refresh live nap timer readout & countdowns every 30 seconds
    appState.napTickTimer = setInterval(() => {
      if (appState.predictions) {
        renderDayPlan();
      }
    }, 30000);

    // Gently refresh window & predictions every 60 seconds when viewing the latest date
    appState.windowTimer = setInterval(() => {
      const sorted = [...appState.days].sort((a, b) => b.date.localeCompare(a.date));
      const latestDate = sorted.length ? sorted[0].date : null;
      if (!appState.date || (latestDate && appState.date === latestDate)) {
        fetchWindow({ preserveSelection: true });
        fetchPredictions();
      }
    }, 60000);
  }

  init();
})();
