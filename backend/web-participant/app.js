(() => {
  const STORAGE_KEY = 'mobilemarking.participant.pwa.v1';
  const MARKS_KEY = 'mobilemarking.participant.marks.v1';
  const TRACKS_KEY = 'mobilemarking.participant.tracks.v1';
  const $ = (id) => document.getElementById(id);

  const defaultState = () => ({
    serverURL: '', eventID: '', eventToken: '', eventName: '',
    participantID: '', bibNumber: 0, fullName: '', courseID: '',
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
  let scanRAF = 0;
  let watchID = null;
  let lastTrackAt = 0;

  function loadJSON(key, fallback) {
    try { return JSON.parse(localStorage.getItem(key) || '') || fallback; } catch { return fallback; }
  }
  function saveAll() {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    localStorage.setItem(MARKS_KEY, JSON.stringify(marks));
    localStorage.setItem(TRACKS_KEY, JSON.stringify(tracks));
  }
  function cleanURL(url) { return String(url || '').trim().replace(/\/+$/, ''); }
  function toast(msg) { const t = $('toast'); t.textContent = msg; t.classList.remove('hidden'); setTimeout(() => t.classList.add('hidden'), 3500); }
  function apiBase() { return `${state.serverURL}/api/events/${encodeURIComponent(state.eventID)}`; }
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
  function fmtDuration(sec) { sec = Math.max(0, Math.floor(sec || 0)); return `${String(Math.floor(sec/3600)).padStart(2,'0')}:${String(Math.floor(sec%3600/60)).padStart(2,'0')}:${String(sec%60).padStart(2,'0')}`; }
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
      saveAll();
    }
  }

  function show(screen) {
    document.querySelectorAll('.screen').forEach(s => s.classList.remove('active'));
    $(screen).classList.add('active');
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
    $('home-course').textContent = `Дистанция: ${state.courseID || 'не назначена'}`;
    $('home-start').textContent = state.startMode === 'PROTOCOL_START' ? `Старт по протоколу: ${state.plannedStartTime || 'не задан'}` : 'Режим старта: самостарт';
    $('home-sync-info').textContent = `Отметки: ${marks.length}, не отправлено: ${marks.filter(m => m.sync_status !== 'SYNCED').length}. GPS-точки: ${tracks.length}, не отправлено: ${tracks.filter(t => t.sync_status !== 'SYNCED').length}.`;
    $('mark-person').textContent = `№ ${state.bibNumber || '—'} — ${state.fullName || ''}`;
    $('last-mark').textContent = marks.length ? `Последняя отметка: КП ${marks[marks.length-1].cp_id} • ${marks[marks.length-1].sync_status}` : 'Последняя отметка: —';
    $('finish-time').textContent = `Время финиша: ${state.finishTime || '—'}`;
    $('finish-sync-info').textContent = `Неотправленных отметок: ${marks.filter(m => m.sync_status !== 'SYNCED').length}; GPS-точек: ${tracks.filter(t => t.sync_status !== 'SYNCED').length}`;
    $('journal-summary').textContent = `Отметок: ${marks.length}; GPS-точек: ${tracks.length}`;
    $('mark-time').textContent = fmtDuration(elapsedSeconds());
    renderJournal();
  }

  function renderJournal() {
    $('marks-list').innerHTML = marks.length ? marks.slice().reverse().map(m => `<div class="item"><strong>КП ${escapeHTML(m.cp_id)}</strong><div class="meta">${escapeHTML(m.timestamp_device)} • ${escapeHTML(m.mark_type)} • ${escapeHTML(m.sync_status)}</div></div>`).join('') : '<p class="muted">Отметок пока нет</p>';
    $('tracks-list').innerHTML = tracks.length ? tracks.slice(-20).reverse().map(t => `<div class="item"><strong>${Number(t.lat).toFixed(5)}, ${Number(t.lon).toFixed(5)}</strong><div class="meta">${escapeHTML(t.timestamp_device)} • ${escapeHTML(t.sync_status)} • ±${Math.round(t.accuracy_m || 0)} м</div></div>`).join('') : '<p class="muted">GPS-точек пока нет</p>';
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
      toast('Соревнование подключено');
      route();
    } catch (e) { toast('Ошибка QR соревнования: ' + e.message); }
  }
  async function manualConnect() {
    state.serverURL = cleanURL($('manual-server').value);
    state.eventID = $('manual-event').value.trim();
    state.eventToken = $('manual-token').value.trim();
    state.eventName = state.eventID;
    state.status = 'EVENT_CONNECTED';
    saveAll();
    try { await fetchEvent(); toast('Соревнование подключено'); } catch(e) { toast('Подключение сохранено, сервер недоступен: ' + e.message); }
    route();
  }
  async function findBib() {
    const bib = $('bib-input').value.trim();
    if (!bib) return toast('Введите номер');
    try {
      await syncTime();
      const data = await fetchJSON(`${apiBase()}/participants/by-bib/${encodeURIComponent(bib)}?token=${encodeURIComponent(state.eventToken)}`);
      if (!data.found || !data.participant) return toast('Участник не найден');
      applyParticipant(data.participant, data.course);
      toast('Участник найден'); route();
    } catch(e) { toast('Ошибка поиска: ' + e.message); }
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
      applyParticipant(data.participant, data.course);
      toast(`Регистрация выполнена. Номер: ${state.bibNumber}`); route();
    } catch(e) { toast('Ошибка регистрации: ' + e.message); }
  }
  function applyParticipant(p, course) {
    state.participantID = p.participant_id;
    state.bibNumber = Number(p.bib_number || 0);
    state.fullName = [p.last_name, p.first_name, p.middle_name || ''].join(' ').trim();
    state.courseID = p.course_id || '';
    state.plannedStartTime = p.planned_start_time || '';
    if (course && course.finish_cp_id) state.finishCpID = course.finish_cp_id;
    if (course && course.max_course_time_sec) state.maxCourseTimeSec = Number(course.max_course_time_sec);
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
    saveAll(); startGPS(); route();
  }

  function handleCPQR(raw) {
    try {
      if (state.status !== 'ON_COURSE' && state.status !== 'TIME_EXCEEDED') return toast('Сначала стартуйте');
      const cp = JSON.parse(raw);
      if (cp.type !== 'cp_mark' || !cp.cp_id) return toast('Это не QR КП');
      saveMark(cp, raw, 'QR');
    } catch(e) { toast('Ошибка QR КП: ' + e.message); }
  }
  function saveMark(cp, raw, markType) {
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
    if (String(cp.cp_id) === String(state.finishCpID)) {
      state.finishTime = mark.timestamp_device;
      state.status = 'FINISHED';
      stopGPS();
    }
    saveAll(); toast(`КП ${cp.cp_id} отмечен`); updateUI(); syncAll(true); route();
  }

  let lastPosition = null;
  function startGPS() {
    if (!navigator.geolocation) { $('gps-status').textContent = 'Геолокация недоступна'; return; }
    if (watchID !== null) return;
    $('gps-status').textContent = 'Запуск GPS...';
    watchID = navigator.geolocation.watchPosition(pos => {
      lastPosition = pos;
      const now = Date.now();
      if (now - lastTrackAt < 5000) {
        $('gps-status').textContent = `GPS: ±${Math.round(pos.coords.accuracy)} м, точек: ${tracks.length}`;
        return;
      }
      lastTrackAt = now;
      const t = trustedNow();
      tracks.push({
        track_point_id: crypto.randomUUID ? crypto.randomUUID() : 'trk_' + now + '_' + Math.random(),
        event_id: state.eventID, participant_id: state.participantID, bib_number: state.bibNumber,
        timestamp_device: iso(t.date), timestamp_phone_wall: iso(new Date()), time_source: t.source,
        lat: pos.coords.latitude, lon: pos.coords.longitude, accuracy_m: pos.coords.accuracy,
        speed_mps: pos.coords.speed, altitude_m: pos.coords.altitude, device_id: state.deviceID,
        sync_status: 'PENDING'
      });
      if (tracks.length > 5000) tracks = tracks.slice(-5000);
      saveAll();
      $('gps-status').textContent = `GPS: ±${Math.round(pos.coords.accuracy)} м, точек: ${tracks.length}`;
    }, err => {
      $('gps-status').textContent = 'GPS ошибка: ' + err.message;
    }, { enableHighAccuracy:true, maximumAge:5000, timeout:15000 });
  }
  function stopGPS() { if (watchID !== null) navigator.geolocation.clearWatch(watchID); watchID = null; }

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
    try {
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal:'environment' } }, audio:false });
      video.srcObject = stream;
      await video.play();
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
  function closeScanner() {
    cancelAnimationFrame(scanRAF);
    if (stream) stream.getTracks().forEach(t => t.stop());
    stream = null; $('scanner').classList.add('hidden');
  }

  function resetAll() { if (!confirm('Очистить локальные данные приложения?')) return; localStorage.removeItem(STORAGE_KEY); localStorage.removeItem(MARKS_KEY); localStorage.removeItem(TRACKS_KEY); state = defaultState(); marks=[]; tracks=[]; stopGPS(); route(); }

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
    if (state.status === 'ON_COURSE' || state.status === 'TIME_EXCEEDED') startGPS();
    const connectedByURL = await autoConnectFromURL();
    if (!connectedByURL) route();
  }
  init();
})();
