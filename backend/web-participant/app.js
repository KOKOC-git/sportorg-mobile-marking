(() => {
  const STORAGE_KEY = 'mobilemarking.participant.pwa.v1';
  const MARKS_KEY = 'mobilemarking.participant.marks.v1';
  const TRACKS_KEY = 'mobilemarking.participant.tracks.v1';
  const $ = (id) => document.getElementById(id);

  const defaultState = () => ({
    serverURL: '', eventID: '', eventToken: '', eventName: '',
    participantID: '', bibNumber: 0, fullName: '', courseID: '', courseName: '', courseType: 'ORDERED',
    courseControls: [], controlPointsMap: {},
    startMode: 'SELF_START', plannedStartTime: '', actualStartTime: '', finishTime: '',
    finishCpID: 'FINISH', maxCourseTimeSec: 7200, afterTimeoutBehavior: 'ACCEPT_WITH_LATE_FLAG',
    status: 'NOT_CONNECTED', deviceID: crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random(),
    serverEpochMsAtSync: 0, perfAtSync: 0, phoneEpochMsAtSync: 0
  });

  let state = loadJSON(STORAGE_KEY, defaultState());
  let marks = loadJSON(MARKS_KEY, []);
  let tracks = loadJSON(TRACKS_KEY, []);
  let scannerMode = '';
  let stream = null;
  let currentVideoTrack = null;
  let isTorchOn = false;
  let scanRAF = 0;
  let watchID = null;
  let lastTrackAt = 0;
  let wakeLockObj = null;
  let audioCtx = null;

  function loadJSON(key, fallback) {
    try { return JSON.parse(localStorage.getItem(key) || '') || fallback; } catch { return fallback; }
  }
  function saveAll() {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    localStorage.setItem(MARKS_KEY, JSON.stringify(marks));
    localStorage.setItem(TRACKS_KEY, JSON.stringify(tracks));
  }
  function cleanURL(url) { return String(url || '').trim().replace(/\/+$/, ''); }
  function toast(msg) {
    const t = $('toast');
    if (!t) return;
    t.textContent = msg;
    t.classList.remove('hidden');
    clearTimeout(t._timer);
    t._timer = setTimeout(() => t.classList.add('hidden'), 3500);
  }
  function apiBase() { return `${state.serverURL}/api/events/${encodeURIComponent(state.eventID)}`; }

  // Audio synthesis via Web Audio API (100% offline, no external audio files)
  function getAudioCtx() {
    if (!audioCtx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (AC) audioCtx = new AC();
    }
    return audioCtx;
  }
  function playTone(freq, durationMs, type = 'sine') {
    try {
      const ctx = getAudioCtx();
      if (!ctx) return;
      if (ctx.state === 'suspended') ctx.resume();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = type;
      osc.frequency.setValueAtTime(freq, ctx.currentTime);
      gain.gain.setValueAtTime(0.3, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + durationMs / 1000);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      osc.stop(ctx.currentTime + durationMs / 1000);
    } catch (e) {}
  }
  function playSuccessSound() {
    playTone(880, 80);
    setTimeout(() => playTone(1320, 140), 90);
  }
  function playFinishSound() {
    playTone(660, 100);
    setTimeout(() => playTone(880, 100), 110);
    setTimeout(() => playTone(1320, 280), 220);
  }
  function playWarningSound() {
    playTone(300, 240, 'sawtooth');
  }

  // Tactile Haptic Vibration
  function vibrate(pattern) {
    if ('vibrate' in navigator) {
      try { navigator.vibrate(pattern); } catch (e) {}
    }
  }

  // Screen Wake Lock API (keeps screen awake while running in forest)
  async function requestWakeLock() {
    if (!('wakeLock' in navigator)) return;
    try {
      if (!wakeLockObj) {
        wakeLockObj = await navigator.wakeLock.request('screen');
        const pill = $('wakelock-pill');
        if (pill) pill.style.display = 'inline-flex';
        wakeLockObj.addEventListener('release', () => {
          wakeLockObj = null;
          const p = $('wakelock-pill');
          if (p) p.style.display = 'none';
        });
      }
    } catch (e) {
      console.warn('Wake Lock request error:', e);
    }
  }
  function releaseWakeLock() {
    if (wakeLockObj) {
      wakeLockObj.release().catch(() => {});
      wakeLockObj = null;
    }
    const pill = $('wakelock-pill');
    if (pill) pill.style.display = 'none';
  }
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible' && (state.status === 'ON_COURSE' || state.status === 'TIME_EXCEEDED')) {
      requestWakeLock();
    }
  });

  function trustedNow() {
    if (state.serverEpochMsAtSync && state.perfAtSync) {
      const ms = state.serverEpochMsAtSync + (performance.now() - state.perfAtSync);
      const phoneMs = Date.now();
      return { date: new Date(ms), source: 'SERVER_SYNC', flag: Math.abs(phoneMs - ms) > 30000 ? 'DEVICE_TIME_MISMATCH' : '' };
    }
    return { date: new Date(), source: 'DEVICE_FALLBACK', flag: 'DEVICE_FALLBACK' };
  }
  function iso(d) { return d.toISOString(); }
  function parseTime(s) { const d = new Date(s); return Number.isNaN(d.getTime()) ? null : d; }
  function fmtDuration(sec) {
    sec = Math.max(0, Math.floor(sec || 0));
    return `${String(Math.floor(sec/3600)).padStart(2,'0')}:${String(Math.floor(sec%3600/60)).padStart(2,'0')}:${String(sec%60).padStart(2,'0')}`;
  }
  function elapsedSeconds() {
    const start = parseTime(state.actualStartTime) || parseTime(state.plannedStartTime);
    if (!start) return 0;
    return Math.max(0, Math.floor((trustedNow().date.getTime() - start.getTime()) / 1000));
  }

  async function fetchJSON(url, opts = {}) {
    const r = await fetch(url, opts);
    const text = await r.text();
    let data = {};
    try { data = text ? JSON.parse(text) : {}; } catch { data = { ok:false, message:text }; }
    if (!r.ok || data.ok === false) throw new Error(data.message || data.code || `HTTP ${r.status}`);
    return data;
  }
  async function syncTime() {
    if (!state.serverURL) return;
    const data = await fetchJSON(`${state.serverURL}/api/time`);
    state.serverEpochMsAtSync = Number(data.server_time_epoch_ms || Date.now());
    state.perfAtSync = performance.now();
    state.phoneEpochMsAtSync = Date.now();
    saveAll();
  }
  async function fetchEvent() {
    await syncTime();
    const data = await fetchJSON(`${apiBase()}?token=${encodeURIComponent(state.eventToken)}`);
    if (data.event) {
      state.eventName = data.event.event_name || state.eventName;
      state.startMode = data.event.start_mode || 'SELF_START';
      state.finishCpID = data.event.finish_cp_id || 'FINISH';
      state.maxCourseTimeSec = Number(data.event.max_course_time_sec || 7200);
      state.afterTimeoutBehavior = data.event.after_timeout_behavior || 'ACCEPT_WITH_LATE_FLAG';

      // Control points map
      state.controlPointsMap = {};
      (data.control_points || []).forEach(cp => {
        state.controlPointsMap[String(cp.cp_id)] = cp;
      });

      // Course and controls if participant already selected course
      if (data.courses && state.courseID) {
        const crs = data.courses.find(c => c.course_id === state.courseID);
        if (crs) {
          state.courseName = crs.course_name || crs.course_id;
          state.courseType = crs.course_type || 'ORDERED';
        }
      }
      if (data.course_controls && state.courseID) {
        const filtered = data.course_controls.filter(cc => cc.course_id === state.courseID);
        if (filtered.length) {
          state.courseControls = filtered.map(cc => {
            const cpInfo = state.controlPointsMap[String(cc.cp_id)] || {};
            return {
              sequence: cc.sequence,
              cp_id: String(cc.cp_id),
              cp_name: cpInfo.cp_name || cc.cp_name || '',
              score_points: cc.score_points,
              is_finish: Boolean(cc.is_finish || String(cc.cp_id) === String(state.finishCpID))
            };
          }).sort((a,b) => a.sequence - b.sequence);
        }
      }
      saveAll();
    }
  }

  function show(screen) {
    document.querySelectorAll('.screen').forEach(s => s.classList.remove('active'));
    const scEl = $(screen);
    if (scEl) scEl.classList.add('active');
    if (screen === 'screen-mark') {
      requestWakeLock();
    } else {
      releaseWakeLock();
    }
    updateUI();
  }
  function route() {
    if (!state.eventID) return show('screen-connect');
    if (!state.participantID) return show('screen-register');
    if (state.status === 'ON_COURSE' || state.status === 'TIME_EXCEEDED') return show('screen-mark');
    if (state.status === 'FINISHED') return show('screen-finish');
    show('screen-home');
  }

  function updateUI() {
    $('reg-event-title').textContent = state.eventName || state.eventID || 'Соревнование';
    $('home-event-title').textContent = state.eventName || 'Соревнование';
    $('home-bib').textContent = `№ ${state.bibNumber || '—'}`;
    $('home-name').textContent = state.fullName || '—';
    $('home-course').textContent = `Дистанция: ${state.courseName || state.courseID || 'не назначена'}`;
    $('home-start').textContent = state.startMode === 'PROTOCOL_START' ? `Старт по протоколу: ${state.plannedStartTime || 'не задан'}` : 'Режим старта: самостарт';
    $('home-sync-info').textContent = `Отметки: ${marks.length}, не отправлено: ${marks.filter(m => m.sync_status !== 'SYNCED').length}. GPS-точки: ${tracks.length}, не отправлено: ${tracks.filter(t => t.sync_status !== 'SYNCED').length}.`;

    $('mark-person').textContent = `№ ${state.bibNumber || '—'} · ${state.fullName || ''}`;
    $('mark-time').textContent = fmtDuration(elapsedSeconds());

    // Render course preview on home screen
    renderHomeCoursePreview();

    // Render active target and checklist on mark screen
    renderMarkChecklist();

    // Last mark label
    const lastMarkTextEl = $('last-mark-text');
    if (lastMarkTextEl) {
      if (marks.length) {
        const lm = marks[marks.length - 1];
        lastMarkTextEl.textContent = `КП ${lm.cp_id} (${lm.timestamp_device.slice(11,19)}) • ${lm.sync_status === 'SYNCED' ? '✓ На сервере' : '⏳ В очереди'}`;
      } else {
        lastMarkTextEl.textContent = 'пока нет';
      }
    }

    // Finish screen
    const finishResEl = $('finish-result-time');
    if (finishResEl) {
      const durSec = (state.finishTime && state.actualStartTime)
        ? Math.floor((parseTime(state.finishTime).getTime() - parseTime(state.actualStartTime).getTime()) / 1000)
        : elapsedSeconds();
      finishResEl.textContent = fmtDuration(durSec);
    }
    const finishTimeEl = $('finish-time');
    if (finishTimeEl) {
      finishTimeEl.textContent = `Время финиша: ${state.finishTime ? state.finishTime.slice(11,19) : '—'}`;
    }
    const finishStatsEl = $('finish-stats-row');
    if (finishStatsEl) {
      const punchedCount = new Set(marks.map(m => String(m.cp_id))).size;
      const totalControls = state.courseControls.length || marks.length;
      finishStatsEl.innerHTML = `
        <div class="finish-stat-box"><div class="val">${punchedCount} / ${totalControls}</div><div class="lbl">Взято КП</div></div>
        <div class="finish-stat-box"><div class="val">${tracks.length}</div><div class="lbl">GPS-точек</div></div>
        <div class="finish-stat-box"><div class="val">${state.status === 'FINISHED' ? 'OK' : state.status}</div><div class="lbl">Статус</div></div>
      `;
    }
    const finishSlipBtn = $('finish-slip-btn');
    if (finishSlipBtn && state.serverURL && state.eventID && state.participantID) {
      finishSlipBtn.href = `${state.serverURL}/public/${encodeURIComponent(state.eventID)}/split-slip/${encodeURIComponent(state.participantID)}`;
    }
    const finishResultsBtn = $('finish-results-btn');
    if (finishResultsBtn && state.serverURL && state.eventID) {
      finishResultsBtn.href = `${state.serverURL}/public/${encodeURIComponent(state.eventID)}`;
    }
    const finishSyncInfo = $('finish-sync-info');
    if (finishSyncInfo) {
      const unMarks = marks.filter(m => m.sync_status !== 'SYNCED').length;
      const unTracks = tracks.filter(t => t.sync_status !== 'SYNCED').length;
      if (unMarks === 0 && unTracks === 0) {
        finishSyncInfo.innerHTML = '<span style="color:#1b5e20;font-weight:700">✓ Все данные успешно отправлены на сервер</span>';
      } else {
        finishSyncInfo.textContent = `Неотправленных данных: отметок — ${unMarks}, GPS — ${unTracks}`;
      }
    }

    $('journal-summary').textContent = `Отметок: ${marks.length}; GPS-точек: ${tracks.length}`;
    renderJournal();
  }

  function renderHomeCoursePreview() {
    const listEl = $('home-controls-list');
    const detailsEl = $('home-course-details');
    if (!listEl || !detailsEl) return;
    const controls = state.courseControls || [];
    if (!controls.length) {
      detailsEl.textContent = state.courseID ? `Дистанция: ${state.courseName || state.courseID}. Список КП уточняется...` : 'Дистанция ещё не выбрана.';
      listEl.innerHTML = '';
      return;
    }
    const isChoice = state.courseType === 'CHOICE';
    detailsEl.textContent = `${state.courseName || state.courseID} • ${controls.length} КП • ${isChoice ? 'По выбору (рогейн)' : 'Заданное направление'}`;
    listEl.innerHTML = controls.map(c => {
      const code = c.is_finish ? 'ФИН' : c.cp_id;
      const scoreBadge = (isChoice && c.score_points) ? `<span class="pill-counter" style="font-size:11px">+${c.score_points} б.</span>` : '';
      return `
        <div class="check-item pending">
          <div class="check-item-left">
            <span class="check-status-icon">○</span>
            <span><b>#${c.sequence}</b> · КП ${escapeHTML(code)} ${c.cp_name ? `(${escapeHTML(c.cp_name)})` : ''}</span>
          </div>
          <div class="check-item-right">${scoreBadge}</div>
        </div>
      `;
    }).join('');
  }

  function renderMarkChecklist() {
    const targetBox = $('target-cp-box');
    const checklist = $('mark-checklist');
    const counter = $('checklist-counter');
    const titleEl = $('checklist-title');
    if (!checklist || !targetBox) return;

    const controls = state.courseControls || [];
    const punchedMap = new Map();
    marks.forEach(m => punchedMap.set(String(m.cp_id), m));

    const isChoice = state.courseType === 'CHOICE';
    if (titleEl) titleEl.textContent = isChoice ? 'КП по выбору' : 'Порядок прохождения КП';

    if (!controls.length) {
      targetBox.innerHTML = `
        <div class="target-badge">Дистанция активна</div>
        <div class="target-main"><span class="target-code">Отмечайте КП на призмах</span></div>
      `;
      checklist.innerHTML = '<p class="muted small" style="padding:10px">Список КП загрузится при синхронизации с сервером.</p>';
      if (counter) counter.textContent = `${punchedMap.size} КП`;
      return;
    }

    if (!isChoice) {
      // ORDERED: find first unpunched control in sequence
      const nextTarget = controls.find(c => !punchedMap.has(c.cp_id));
      const punchedOnCourse = controls.filter(c => punchedMap.has(c.cp_id)).length;
      if (counter) counter.textContent = `${punchedOnCourse} из ${controls.length}`;

      if (nextTarget) {
        const code = nextTarget.is_finish ? 'ФИН' : nextTarget.cp_id;
        targetBox.innerHTML = `
          <div class="target-badge">Следующий обязательный КП</div>
          <div class="target-main">
            <span class="target-num">#${nextTarget.sequence}</span>
            <span class="target-code">КП ${escapeHTML(code)}</span>
          </div>
          <div class="target-name">${escapeHTML(nextTarget.cp_name || (nextTarget.is_finish ? 'Судейский финиш' : ''))}</div>
        `;
      } else {
        targetBox.innerHTML = `
          <div class="target-badge">Все КП пройдены!</div>
          <div class="target-main"><span class="target-code">Двигайтесь на финиш!</span></div>
        `;
      }

      checklist.innerHTML = controls.map(c => {
        const punched = punchedMap.has(c.cp_id);
        const isCurrent = nextTarget && nextTarget.cp_id === c.cp_id;
        const mark = punchedMap.get(c.cp_id);
        const code = c.is_finish ? 'ФИН' : c.cp_id;
        const cls = punched ? 'punched' : (isCurrent ? 'current-target' : 'pending');
        const icon = punched ? '✓' : (isCurrent ? '➔' : '○');
        const rightText = mark ? mark.timestamp_device.slice(11,19) : (isCurrent ? 'ЦЕЛЬ' : '');
        return `
          <div class="check-item ${cls}">
            <div class="check-item-left">
              <span class="check-status-icon">${icon}</span>
              <span><b>#${c.sequence}</b> · КП ${escapeHTML(code)} ${c.cp_name ? `<small>(${escapeHTML(c.cp_name)})</small>` : ''}</span>
            </div>
            <div class="check-item-right">${rightText}</div>
          </div>
        `;
      }).join('');
    } else {
      // CHOICE / Rogaine
      let totalScore = 0;
      controls.forEach(c => {
        if (punchedMap.has(c.cp_id) && !c.is_finish) {
          totalScore += Number(c.score_points || 1);
        }
      });
      const punchedCount = controls.filter(c => punchedMap.has(c.cp_id)).length;
      if (counter) counter.textContent = `${totalScore} очков (${punchedCount}/${controls.length} КП)`;

      const timeRemSec = Math.max(0, state.maxCourseTimeSec - elapsedSeconds());
      targetBox.innerHTML = `
        <div class="target-badge">Дистанция по выбору</div>
        <div class="target-main">
          <span class="target-code">${totalScore} очков</span>
          <span class="target-score">(${punchedCount} КП)</span>
        </div>
        <div class="target-name">Контрольное время: ${fmtDuration(timeRemSec)}</div>
      `;

      checklist.innerHTML = controls.map(c => {
        const punched = punchedMap.has(c.cp_id);
        const mark = punchedMap.get(c.cp_id);
        const code = c.is_finish ? 'ФИН' : c.cp_id;
        const cls = punched ? 'punched' : 'pending';
        const icon = punched ? '✓' : '○';
        const scoreBadge = (!c.is_finish && c.score_points) ? `<span class="pill-counter" style="font-size:11px">+${c.score_points} б.</span>` : '';
        const rightText = mark ? `<span style="font-family:monospace">${mark.timestamp_device.slice(11,19)}</span>` : scoreBadge;
        return `
          <div class="check-item ${cls}">
            <div class="check-item-left">
              <span class="check-status-icon">${icon}</span>
              <span>КП ${escapeHTML(code)} ${c.cp_name ? `<small>(${escapeHTML(c.cp_name)})</small>` : ''}</span>
            </div>
            <div class="check-item-right">${rightText}</div>
          </div>
        `;
      }).join('');
    }
  }

  function renderJournal() {
    $('marks-list').innerHTML = marks.length ? marks.slice().reverse().map(m => `<div class="item"><strong>КП ${escapeHTML(m.cp_id)}</strong><div class="meta">${escapeHTML(m.timestamp_device)} • ${escapeHTML(m.mark_type)} • ${escapeHTML(m.sync_status === 'SYNCED' ? 'Отправлено' : 'В очереди')}</div></div>`).join('') : '<p class="muted">Отметок пока нет</p>';
    $('tracks-list').innerHTML = tracks.length ? tracks.slice(-20).reverse().map(t => `<div class="item"><strong>${Number(t.lat).toFixed(5)}, ${Number(t.lon).toFixed(5)}</strong><div class="meta">${escapeHTML(t.timestamp_device)} • ${escapeHTML(t.sync_status === 'SYNCED' ? 'Отправлено' : 'В очереди')} • ±${Math.round(t.accuracy_m || 0)} м</div></div>`).join('') : '<p class="muted">GPS-точек пока нет</p>';
  }
  function escapeHTML(s) { return String(s || '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }

  async function connectEventQR(raw) {
    try {
      const qr = JSON.parse(raw);
      if (qr.type !== 'event_connect') return toast('Это не QR соревнования');
      state.serverURL = cleanURL(qr.server_url);
      state.eventID = qr.event_id || '';
      state.eventToken = qr.event_token || '';
      state.eventName = qr.event_name || state.eventID;
      state.status = 'EVENT_CONNECTED';
      saveAll();
      await fetchEvent();
      playSuccessSound();
      vibrate([80, 40, 80]);
      toast('✓ Соревнование подключено');
      route();
    } catch (e) {
      playWarningSound();
      toast('Ошибка QR соревнования: ' + e.message);
    }
  }
  async function manualConnect() {
    state.serverURL = cleanURL($('manual-server').value);
    state.eventID = $('manual-event').value.trim();
    state.eventToken = $('manual-token').value.trim();
    state.eventName = state.eventID;
    state.status = 'EVENT_CONNECTED';
    saveAll();
    try {
      await fetchEvent();
      playSuccessSound();
      toast('Соревнование подключено');
    } catch(e) {
      toast('Подключение сохранено, сервер недоступен: ' + e.message);
    }
    route();
  }
  async function findBib() {
    const bib = $('bib-input').value.trim();
    if (!bib) return toast('Введите номер');
    try {
      await syncTime();
      const data = await fetchJSON(`${apiBase()}/participants/by-bib/${encodeURIComponent(bib)}?token=${encodeURIComponent(state.eventToken)}`);
      if (!data.found || !data.participant) return toast('Участник не найден');
      applyParticipant(data.participant, data.course, data.course_controls);
      playSuccessSound();
      vibrate([100, 50, 100]);
      toast(`Участник №${bib} найден!`);
      route();
    } catch(e) {
      playWarningSound();
      toast('Ошибка поиска: ' + e.message);
    }
  }
  async function selfRegister() {
    const body = {
      event_token: state.eventToken,
      last_name: $('self-last').value.trim(), first_name: $('self-first').value.trim(), middle_name: $('self-middle').value.trim(),
      birth_date: $('self-birth').value.trim(), gender: $('self-gender').value, group_name: $('self-group').value.trim(), registration_type: 'SELF_REGISTERED', device_id: state.deviceID
    };
    if (!body.last_name || !body.first_name) return toast('Введите фамилию и имя');
    try {
      await syncTime();
      const data = await fetchJSON(`${apiBase()}/participants/register`, { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body) });
      applyParticipant(data.participant, data.course, data.course_controls);
      playSuccessSound();
      vibrate([120, 60, 120]);
      toast(`Регистрация выполнена! Ваш номер: ${state.bibNumber}`);
      route();
    } catch(e) {
      playWarningSound();
      toast('Ошибка регистрации: ' + e.message);
    }
  }
  function applyParticipant(p, course, courseControls) {
    state.participantID = p.participant_id;
    state.bibNumber = Number(p.bib_number || 0);
    state.fullName = [p.last_name, p.first_name, p.middle_name || ''].join(' ').trim();
    state.courseID = p.course_id || '';
    state.plannedStartTime = p.planned_start_time || '';
    if (course) {
      state.courseName = course.course_name || course.course_id;
      state.courseType = course.course_type || 'ORDERED';
      if (course.finish_cp_id) state.finishCpID = course.finish_cp_id;
      if (course.max_course_time_sec) state.maxCourseTimeSec = Number(course.max_course_time_sec);
    }
    if (courseControls && courseControls.length) {
      state.courseControls = courseControls.map(cc => {
        const cpInfo = (state.controlPointsMap || {})[String(cc.cp_id)] || {};
        return {
          sequence: cc.sequence,
          cp_id: String(cc.cp_id),
          cp_name: cpInfo.cp_name || cc.cp_name || '',
          score_points: cc.score_points,
          is_finish: Boolean(cc.is_finish || String(cc.cp_id) === String(state.finishCpID))
        };
      }).sort((a,b) => a.sequence - b.sequence);
    }
    state.status = 'REGISTERED';
    saveAll();
  }
  async function startCourse() {
    try { await syncTime(); } catch {}
    if (state.startMode === 'PROTOCOL_START') {
      state.status = 'ON_COURSE';
    } else {
      state.actualStartTime = iso(trustedNow().date);
      state.status = 'ON_COURSE';
    }
    saveAll();
    startGPS();
    requestWakeLock();
    playSuccessSound();
    vibrate([150]);
    route();
  }

  function handleCPQR(raw) {
    try {
      if (state.status !== 'ON_COURSE' && state.status !== 'TIME_EXCEEDED') return toast('Сначала стартуйте');
      const cp = JSON.parse(raw);
      if (cp.type !== 'cp_mark' || !cp.cp_id) return toast('Это не QR КП');
      saveMark(cp, raw, 'QR');
    } catch(e) {
      playWarningSound();
      toast('Ошибка QR КП: ' + e.message);
    }
  }

  function saveMark(cp, raw, markType) {
    const isAlreadyPunched = marks.some(m => String(m.cp_id) === String(cp.cp_id));
    const isFinish = String(cp.cp_id) === String(state.finishCpID) || String(cp.cp_id).toUpperCase() === 'FINISH';

    const time = trustedNow();
    const mark = {
      mark_id: crypto.randomUUID ? crypto.randomUUID() : 'mark_' + Date.now() + '_' + Math.random(),
      event_id: state.eventID, participant_id: state.participantID, bib_number: state.bibNumber,
      cp_id: cp.cp_id, mark_type: markType, timestamp_device: iso(time.date), timestamp_phone_wall: iso(new Date()),
      time_source: time.source, client_time_flag: time.flag || '', device_id: state.deviceID,
      raw_tag_json: raw, sync_status: 'PENDING'
    };
    if (lastPosition) {
      mark.device_lat = lastPosition.coords.latitude;
      mark.device_lon = lastPosition.coords.longitude;
      mark.device_accuracy_m = lastPosition.coords.accuracy;
    }
    if (elapsedSeconds() > state.maxCourseTimeSec) {
      state.status = 'TIME_EXCEEDED';
      mark.client_time_flag = [mark.client_time_flag, 'LATE_MARK'].filter(Boolean).join(',');
    }
    marks.push(mark);

    if (isFinish) {
      state.finishTime = mark.timestamp_device;
      state.status = 'FINISHED';
      stopGPS();
      releaseWakeLock();
      playFinishSound();
      vibrate([150, 80, 200, 80, 300]);
      toast('🎉 ФИНИШ ОТМЕЧЕН!');
    } else if (isAlreadyPunched) {
      playWarningSound();
      vibrate(280);
      toast(`КП ${cp.cp_id} уже был отмечен ранее!`);
    } else {
      playSuccessSound();
      vibrate([100, 50, 100]);
      toast(`✓ КП ${cp.cp_id} отмечен!`);
    }

    saveAll();
    updateUI();
    syncAll(true);
    route();
  }

  let lastPosition = null;
  function updateGPSBadge(acc) {
    const badge = $('gps-accuracy-badge');
    if (!badge) return;
    badge.className = 'badge-pill';
    if (acc === null || acc === undefined) {
      badge.textContent = 'GPS: поиск...';
      return;
    }
    const m = Math.round(acc);
    badge.textContent = `GPS: ±${m} м`;
    if (m <= 8) badge.classList.add('good');
    else if (m <= 22) badge.classList.add('medium');
    else badge.classList.add('poor');
  }

  function startGPS() {
    if (!navigator.geolocation) {
      $('gps-status').textContent = 'Геолокация недоступна';
      updateGPSBadge(null);
      return;
    }
    if (watchID !== null) return;
    $('gps-status').textContent = 'Запуск GPS...';
    updateGPSBadge(null);
    watchID = navigator.geolocation.watchPosition(pos => {
      lastPosition = pos;
      const acc = pos.coords.accuracy;
      updateGPSBadge(acc);
      const now = Date.now();
      if (now - lastTrackAt < 5000) {
        $('gps-status').textContent = `GPS: ±${Math.round(acc)} м, точек: ${tracks.length}`;
        return;
      }
      lastTrackAt = now;
      const t = trustedNow();
      tracks.push({
        track_point_id: crypto.randomUUID ? crypto.randomUUID() : 'trk_' + now + '_' + Math.random(),
        event_id: state.eventID, participant_id: state.participantID, bib_number: state.bibNumber,
        timestamp_device: iso(t.date), timestamp_phone_wall: iso(new Date()), time_source: t.source,
        lat: pos.coords.latitude, lon: pos.coords.longitude, accuracy_m: acc,
        speed_mps: pos.coords.speed, altitude_m: pos.coords.altitude, device_id: state.deviceID,
        sync_status: 'PENDING'
      });
      if (tracks.length > 5000) tracks = tracks.slice(-5000);
      saveAll();
      $('gps-status').textContent = `GPS: ±${Math.round(acc)} м, точек: ${tracks.length}`;
    }, err => {
      $('gps-status').textContent = 'GPS ошибка: ' + err.message;
      updateGPSBadge(null);
    }, { enableHighAccuracy:true, maximumAge:5000, timeout:15000 });
  }
  function stopGPS() {
    if (watchID !== null) navigator.geolocation.clearWatch(watchID);
    watchID = null;
    updateGPSBadge(null);
  }

  async function syncAll(silent=false) {
    try { await syncTime(); } catch {}
    const pendingMarks = marks.filter(m => m.sync_status !== 'SYNCED');
    const pendingTracks = tracks.filter(t => t.sync_status !== 'SYNCED');
    let markOk = 0, trkOk = 0;
    try {
      if (pendingMarks.length) {
        const data = await fetchJSON(`${apiBase()}/marks/bulk`, { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({ event_token: state.eventToken, marks: pendingMarks }) });
        if (data.ok !== false) { const ids = new Set(pendingMarks.map(m=>m.mark_id)); marks = marks.map(m => ids.has(m.mark_id) ? {...m, sync_status:'SYNCED'} : m); markOk = ids.size; }
      }
      if (pendingTracks.length) {
        const data = await fetchJSON(`${apiBase()}/tracks/bulk`, { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({ event_token: state.eventToken, track_points: pendingTracks }) });
        if (data.ok !== false) { const ids = new Set(pendingTracks.map(t=>t.track_point_id)); tracks = tracks.map(t => ids.has(t.track_point_id) ? {...t, sync_status:'SYNCED'} : t); trkOk = ids.size; }
      }
      saveAll(); updateUI(); if (!silent) toast(`Синхронизировано: отметки ${markOk}, GPS ${trkOk}`);
    } catch(e) { if (!silent) toast('Синхронизация недоступна: ' + e.message); }
  }

  async function openScanner(mode) {
    scannerMode = mode;
    $('scanner-title').textContent = mode === 'EVENT' ? 'QR соревнования' : 'QR КП';
    $('scanner').classList.remove('hidden');
    const video = $('scanner-video');
    const canvas = $('scanner-canvas');
    const torchBtn = $('scanner-torch-btn');
    if (torchBtn) {
      torchBtn.style.display = 'none';
      torchBtn.textContent = '🔦';
      isTorchOn = false;
    }
    try {
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal:'environment' } }, audio:false });
      video.srcObject = stream;
      await video.play();

      const track = stream.getVideoTracks()[0];
      currentVideoTrack = track;
      if (track && track.getCapabilities) {
        const cap = track.getCapabilities();
        if (cap && cap.torch && torchBtn) {
          torchBtn.style.display = 'inline-block';
        }
      }

      const detector = 'BarcodeDetector' in window ? new BarcodeDetector({formats:['qr_code']}) : null;
      const tick = async () => {
        if (!stream) return;
        try {
          let code = '';
          if (detector) {
            const codes = await detector.detect(video);
            if (codes && codes[0]) code = codes[0].rawValue;
          } else if (window.jsQR && video.videoWidth) {
            canvas.width = video.videoWidth; canvas.height = video.videoHeight;
            const ctx = canvas.getContext('2d'); ctx.drawImage(video,0,0,canvas.width,canvas.height);
            const img = ctx.getImageData(0,0,canvas.width,canvas.height);
            const res = window.jsQR(img.data, img.width, img.height);
            if (res) code = res.data;
          }
          if (code) { closeScanner(); scannerMode === 'EVENT' ? connectEventQR(code) : handleCPQR(code); return; }
        } catch(e) {}
        scanRAF = requestAnimationFrame(tick);
      };
      tick();
    } catch(e) { closeScanner(); toast('Не удалось открыть камеру: ' + e.message); }
  }

  async function toggleTorch() {
    if (!currentVideoTrack) return;
    isTorchOn = !isTorchOn;
    try {
      await currentVideoTrack.applyConstraints({ advanced: [{ torch: isTorchOn }] });
      const torchBtn = $('scanner-torch-btn');
      if (torchBtn) torchBtn.textContent = isTorchOn ? '💡' : '🔦';
    } catch (e) {
      toast('Фонарик не поддерживается на этом устройстве');
    }
  }

  function closeScanner() {
    cancelAnimationFrame(scanRAF);
    if (currentVideoTrack && isTorchOn) {
      try { currentVideoTrack.applyConstraints({ advanced: [{ torch: false }] }); } catch (e) {}
      isTorchOn = false;
    }
    if (stream) stream.getTracks().forEach(t => t.stop());
    stream = null;
    currentVideoTrack = null;
    $('scanner').classList.add('hidden');
  }

  function resetAll() {
    if (!confirm('Очистить локальные данные приложения и выйти из соревнования?')) return;
    localStorage.removeItem(STORAGE_KEY);
    localStorage.removeItem(MARKS_KEY);
    localStorage.removeItem(TRACKS_KEY);
    state = defaultState();
    marks = [];
    tracks = [];
    stopGPS();
    releaseWakeLock();
    route();
  }

  async function autoConnectFromURL() {
    const params = new URLSearchParams(location.search);
    const eventID = params.get('event_id') || '';
    const token = params.get('event_token') || '';
    if (!eventID || !token) return false;

    const server = cleanURL(params.get('server_url') || location.origin);
    const eventName = params.get('event_name') || eventID;

    const same = state.serverURL === server && state.eventID === eventID && state.eventToken === token;
    state.serverURL = server;
    state.eventID = eventID;
    state.eventToken = token;
    state.eventName = eventName;
    state.status = state.participantID ? state.status : 'EVENT_CONNECTED';
    saveAll();

    try {
      await fetchEvent();
      toast(same ? 'PWA уже подключено к соревнованию' : 'PWA подключено к соревнованию');
    } catch(e) {
      toast('Подключение сохранено, сервер недоступен: ' + e.message);
    }

    history.replaceState({}, document.title, '/participant');
    route();
    return true;
  }

  document.addEventListener('click', e => {
    const a = e.target.closest('[data-action]'); if (!a) return;
    const action = a.dataset.action;
    if (action === 'scan-event') openScanner('EVENT');
    if (action === 'manual-connect') manualConnect();
    if (action === 'find-bib') findBib();
    if (action === 'show-self-register') $('self-register-card').classList.toggle('hidden');
    if (action === 'self-register') selfRegister();
    if (action === 'start-course') startCourse();
    if (action === 'scan-cp') openScanner('CP');
    if (action === 'close-scanner') closeScanner();
    if (action === 'toggle-torch') toggleTorch();
    if (action === 'sync-all') syncAll(false);
    if (action === 'restart-gps') { stopGPS(); startGPS(); }
    if (action === 'show-journal') show('screen-journal');
    if (action === 'route-back') route();
    if (action === 'reset-all') resetAll();
  });
  window.addEventListener('online', () => syncAll(true));
  setInterval(() => { if (state.status === 'ON_COURSE' || state.status === 'TIME_EXCEEDED') updateUI(); }, 1000);
  setInterval(() => { if (navigator.onLine) syncAll(true); }, 30000);
  async function init() {
    if ('serviceWorker' in navigator) navigator.serviceWorker.register('/participant/sw.js').catch(()=>{});
    if (state.status === 'ON_COURSE' || state.status === 'TIME_EXCEEDED') {
      startGPS();
      requestWakeLock();
    }
    const connectedByURL = await autoConnectFromURL();
    if (!connectedByURL) route();
  }
  init();
})();
